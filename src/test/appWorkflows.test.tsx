import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthPage } from '@/pages/Auth/AuthPage';
import { GarmentCard } from '@/components/garments/GarmentCard';
import { TryOnCanvas } from '@/components/tryon/TryOnCanvas';
import { TryOnControlsPanel } from '@/components/tryon/TryOnControlsPanel';
import { SettingsPage } from '@/pages/Settings/SettingsPage';
import { CompareOutfitsPage } from '@/pages/CompareOutfits/CompareOutfitsPage';
import { useAppStore } from '@/store/useAppStore';
import type { Garment, PersonModel, SavedOutfit } from '@/types';
import type { TryOnJobOut } from '@/api/types';

function makeGarment(overrides: Partial<Garment> = {}): Garment {
  return {
    id: 'g-1',
    name: 'Classic Crisp Shirt',
    brand: 'FitMirror Catalog',
    category: 'upper_body',
    subcategory: 'Formal Shirts',
    color: 'White',
    colorHex: '#FFFFFF',
    pattern: 'Solid',
    sleeveType: 'Full Sleeve',
    price: 2499,
    material: 'Cotton',
    fit: 'Tailored',
    description: 'Clean formal shirt',
    source: 'Built-in',
    styleType: 'Formal',
    image: 'https://signed.example/shirt.png',
    isSystemCatalog: true,
    isTryonSupported: true,
    extractionStatus: 'ready',
    rejectionReason: null,
    garmentVersion: 1,
    ...overrides,
  };
}

function makePerson(overrides: Partial<PersonModel> = {}): PersonModel {
  return {
    id: 'p-1',
    name: 'My Studio Portrait',
    styleTag: 'Minimalist',
    isSampleModel: false,
    framingType: 'upper_body',
    validationStatus: 'ready',
    activeReprId: 'repr-1',
    rejectionCode: null,
    rejectionMessage: null,
    bodyType: 'self',
    skinTone: 'Medium',
    hairStyle: 'Short',
    heightCm: 175,
    pose: 'Front',
    description: 'Upper-body portrait',
    profileImage: 'https://signed.example/person.jpg',
    fullBodyImage: 'https://signed.example/person.jpg',
    previewImage: 'https://signed.example/person.jpg',
    measurements: { chest: '38', waist: '31', shoulder: '17' },
    createdAt: '2026-12-28T00:00:00Z',
    ...overrides,
  };
}

describe('FitMirror integrated M1.6 UI workflows', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('enforces 18+ adult confirmation and 10-char password rules during registration', async () => {
    const registerSpy = vi.fn().mockResolvedValue(undefined);
    useAppStore.setState({ register: registerSpy, authNotice: null });

    const { container } = render(<AuthPage />);

    const modeButtons = screen.getAllByRole('button', { name: 'Create Account' });
    fireEvent.click(modeButtons[0]);

    fireEvent.change(screen.getByLabelText('Display Name'), { target: { value: 'Kavi' } });
    fireEvent.change(screen.getByLabelText('Email Address'), {
      target: { value: 'kavi@example.com' },
    });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'shortpw' } });

    const form = container.querySelector('form')!;
    fireEvent.submit(form);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Password must be between 10 and 128 characters.'
    );
    expect(registerSpy).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'StrongPassword#2026' },
    });
    fireEvent.submit(form);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'You must confirm you are 18 or older to register.'
    );
    expect(registerSpy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.submit(form);

    await waitFor(() => {
      expect(registerSpy).toHaveBeenCalledWith({
        email: 'kavi@example.com',
        password: 'StrongPassword#2026',
        displayName: 'Kavi',
        isAdultConfirmed: true,
      });
    });
  });

  it('displays server-authoritative garment eligibility badges including unsupported items', () => {
    const supported = makeGarment({ id: 'g-shirt', isTryonSupported: true, extractionStatus: 'ready' });
    const unsupported = makeGarment({
      id: 'g-blazer',
      name: 'Tailored Wool Blazer',
      category: 'outerwear',
      subcategory: 'Formal Blazers',
      isTryonSupported: false,
      extractionStatus: 'ready',
    });
    const rejected = makeGarment({
      id: 'g-bad',
      name: 'Blocked Item',
      isTryonSupported: false,
      extractionStatus: 'rejected',
    });

    render(
      <div>
        <GarmentCard garment={supported} />
        <GarmentCard garment={unsupported} />
        <GarmentCard garment={rejected} />
      </div>
    );

    expect(screen.getByText('V1 Try-On Eligible')).toBeInTheDocument();
    expect(screen.getByText('Unavailable for virtual try-on')).toBeInTheDocument();
    expect(screen.getByText('Rejected')).toBeInTheDocument();
  });

  it('renders TryOnCanvas with AI disclosure, cache hit, honest error notices, and disabled Post-V1 controls', () => {
    const person = makePerson();
    const upper = makeGarment();
    const failedJob: TryOnJobOut = {
      job_id: 'job-1',
      status: 'failed',
      cache_hit: false,
      force_regenerate: false,
      person_profile_id: 'p-1',
      person_repr_id: 'repr-1',
      garment_id: 'g-1',
      attempt_count: 1,
      provider: 'vertex_ai',
      model_version: 'virtual-try-on-001',
      duration_ms: null,
      queued_at: '2026-12-28T00:00:00Z',
      started_at: null,
      completed_at: '2026-12-28T00:00:05Z',
      error: {
        code: 'PROVIDER_UNCONFIGURED',
        message: 'Vertex AI credentials are not configured in this local environment.',
      },
      result: null,
    };

    const { rerender } = render(
      <div>
        <TryOnCanvas
          person={person}
          upperGarment={upper}
          activeJob={failedJob}
          isSubmitting={false}
          errorMsg={null}
          canGenerate={true}
          blockingReason={null}
          onGenerate={vi.fn()}
          onRegenerate={vi.fn()}
          onCancel={vi.fn()}
          onRefreshResultUrl={vi.fn(async () => null)}
        />
        <TryOnControlsPanel
          person={person}
          upperGarment={upper}
          lowerGarment={null}
          outerGarment={null}
          hasSaveableResult={false}
          onClearSlot={vi.fn()}
          onOpenSaveModal={vi.fn()}
          onAddAndCompare={vi.fn()}
        />
      </div>
    );

    expect(screen.getByText('AI-Generated Preview')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('PROVIDER_UNCONFIGURED');
    expect(screen.getByText('Advanced Styling Controls')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Shirt + Blazer' })).toBeDisabled();

    const succeededCacheJob: TryOnJobOut = {
      ...failedJob,
      status: 'succeeded',
      cache_hit: true,
      error: null,
      result: {
        id: 'res-1',
        job_id: 'job-1',
        person_profile_id: 'p-1',
        garment_id: 'g-1',
        width_px: 768,
        height_px: 1024,
        ai_disclosure_badge: 'AI-Generated Preview',
        provenance_status: 'c2pa_signed',
        moderation_status: 'passed',
        preview_url: { url: 'https://signed.example/result.jpg', expires_at: '2026-12-28T00:15:00Z' },
        expires_at: '2027-01-04T00:00:00Z',
        created_at: '2026-12-28T00:00:05Z',
      },
    };

    rerender(
      <TryOnCanvas
        person={person}
        upperGarment={upper}
        activeJob={succeededCacheJob}
        isSubmitting={false}
        errorMsg={null}
        canGenerate={true}
        blockingReason={null}
        onGenerate={vi.fn()}
        onRegenerate={vi.fn()}
        onCancel={vi.fn()}
        onRefreshResultUrl={vi.fn(async () => null)}
      />
    );

    expect(screen.getByText('Cache Hit')).toBeInTheDocument();
    expect(screen.getByText('c2pa_signed')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Download Export' })).toBeInTheDocument();
  });

  it('requires explicit acknowledgement and DELETE confirmation word before triggering account deletion', async () => {
    const deleteAccountSpy = vi.fn().mockResolvedValue(undefined);
    useAppStore.setState({
      deleteAccount: deleteAccountSpy,
      userMe: {
        id: 'u-1',
        email: 'user@example.com',
        display_name: 'Test User',
        role: 'user',
        account_status: 'active',
        is_adult_confirmed: true,
        counts: { saved_outfits_count: 0, wardrobe_count: 0, profiles_count: 0 },
        preferences: {
          theme: 'light',
          image_privacy_mode: 'private_signed',
          show_ai_badges: true,
          location: '',
          preferred_categories: ['upper_body'],
          preferred_styles: ['Casual'],
          updated_at: '2026-12-28T00:00:00Z',
        },
        created_at: '2026-12-28T00:00:00Z',
      },
    });

    render(<SettingsPage />);

    fireEvent.click(screen.getByRole('button', { name: 'Delete Account' }));
    const confirmBtn = screen.getByRole('button', { name: 'Confirm Permanent Deletion' });
    expect(confirmBtn).toBeDisabled();

    fireEvent.click(
      screen.getByLabelText(
        /I understand my account and private visual assets will be permanently deleted/i
      )
    );
    fireEvent.change(screen.getByLabelText(/Type DELETE to confirm/i), {
      target: { value: 'DELETE' },
    });
    expect(confirmBtn).toBeEnabled();

    fireEvent.click(confirmBtn);
    await waitFor(() => {
      expect(deleteAccountSpy).toHaveBeenCalledTimes(1);
    });
  });

  it('renders 1 to 3 owned outfits side by side in CompareOutfitsPage', async () => {
    const outfitA: SavedOutfit = {
      id: 'out-1',
      name: 'Monday Sharp',
      notes: 'Clean office look',
      personId: 'p-1',
      garmentIds: { upperId: 'g-1', lowerId: null, outerId: null },
      garmentSlots: [
        {
          slot: 'upper',
          garment_id: 'g-1',
          snapshot: { name: 'Classic Crisp Shirt', brand: 'FitMirror', price_inr: '2499.00' },
        },
      ],
      customization: {
        shirtSleeve: 'full',
        shirtTuck: 'tucked',
        blazerState: 'open',
        trouserStyle: 'tailored',
        trouserColorOverride: null,
        layerMode: 'shirt_only',
      },
      previewImage: 'https://signed.example/out-1.jpg',
      sourceResultId: 'res-1',
      aiDisclosureBadge: 'AI-Generated Preview',
      personMeta: {
        person_profile_id: 'p-1',
        name: 'My Studio Portrait',
        framing_type: 'upper_body',
        is_sample_model: false,
      },
      createdAt: '2026-12-28T00:00:00Z',
      updatedAt: '2026-12-28T00:00:00Z',
    };

    const loadCompareSpy = vi.fn().mockResolvedValue(undefined);
    useAppStore.setState({
      savedOutfits: [outfitA],
      compareOutfitIds: ['out-1'],
      compareOutfitsData: [outfitA],
      loadCompareOutfits: loadCompareSpy,
    });

    render(
      <MemoryRouter>
        <CompareOutfitsPage />
      </MemoryRouter>
    );

    expect(screen.getByText('Compare Outfits Side-by-Side (1/3)')).toBeInTheDocument();
    expect(screen.getAllByText('Monday Sharp').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Classic Crisp Shirt')).toBeInTheDocument();
    expect(screen.getByText('My Studio Portrait')).toBeInTheDocument();
  });
});
