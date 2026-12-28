import elenaFormal from '@/assets/outfits/elena-formal.jpg';
import elenaCasual from '@/assets/outfits/elena-casual.jpg';
import claraOatmeal from '@/assets/outfits/clara-oatmeal.jpg';
import kenjiBomber from '@/assets/outfits/kenji-bomber.jpg';
import marcusFormal from '@/assets/outfits/marcus-formal.jpg';
import marcusHarrington from '@/assets/outfits/marcus-harrington.jpg';
import { OutfitCustomization, SavedOutfit, SelectedGarments } from '@/types';

export interface PrepreparedComposite {
  id: string;
  label: string;
  personId: string;
  garmentIds: SelectedGarments;
  customization: OutfitCustomization;
  previewImage: string;
}

export const PREPREPARED_COMPOSITES: PrepreparedComposite[] = [
  {
    id: 'comp-elena-formal',
    label: 'Boardroom Tailored Navy',
    personId: 'p-elena',
    garmentIds: {
      upperId: 'g-fs-01',
      lowerId: 'g-ft-01',
      outerId: 'g-fb-01',
    },
    customization: {
      shirtSleeve: 'full',
      shirtTuck: 'tucked',
      blazerState: 'open',
      trouserStyle: 'tailored',
      trouserColorOverride: null,
      layerMode: 'shirt_blazer',
    },
    previewImage: elenaFormal,
  },
  {
    id: 'comp-elena-casual',
    label: 'Riviera Linen & Camel',
    personId: 'p-elena',
    garmentIds: {
      upperId: 'g-cs-01',
      lowerId: 'g-ch-01',
      outerId: null,
    },
    customization: {
      shirtSleeve: 'folded',
      shirtTuck: 'untucked',
      blazerState: 'open',
      trouserStyle: 'tailored',
      trouserColorOverride: null,
      layerMode: 'shirt_only',
    },
    previewImage: elenaCasual,
  },
  {
    id: 'comp-marcus-formal',
    label: 'Savile Executive Peak',
    personId: 'p-marcus',
    garmentIds: {
      upperId: 'g-fs-02',
      lowerId: 'g-ft-01',
      outerId: 'g-fb-02',
    },
    customization: {
      shirtSleeve: 'full',
      shirtTuck: 'tucked',
      blazerState: 'buttoned',
      trouserStyle: 'tailored',
      trouserColorOverride: null,
      layerMode: 'shirt_blazer',
    },
    previewImage: marcusFormal,
  },
  {
    id: 'comp-marcus-harrington',
    label: 'Cognac Suede Heritage',
    personId: 'p-marcus',
    garmentIds: {
      upperId: 'g-ts-01',
      lowerId: 'g-jn-01',
      outerId: 'g-jk-02',
    },
    customization: {
      shirtSleeve: 'half',
      shirtTuck: 'untucked',
      blazerState: 'open',
      trouserStyle: 'relaxed',
      trouserColorOverride: null,
      layerMode: 'shirt_jacket',
    },
    previewImage: marcusHarrington,
  },
  {
    id: 'comp-clara-oatmeal',
    label: 'Nordic Oatmeal Herringbone',
    personId: 'p-clara',
    garmentIds: {
      upperId: 'g-ts-01',
      lowerId: 'g-ch-03',
      outerId: 'g-cb-01',
    },
    customization: {
      shirtSleeve: 'half',
      shirtTuck: 'tucked',
      blazerState: 'open',
      trouserStyle: 'relaxed',
      trouserColorOverride: null,
      layerMode: 'shirt_blazer',
    },
    previewImage: claraOatmeal,
  },
  {
    id: 'comp-kenji-bomber',
    label: 'Tokyo Technical Monochrome',
    personId: 'p-kenji',
    garmentIds: {
      upperId: 'g-ts-02',
      lowerId: 'g-jn-03',
      outerId: 'g-jk-01',
    },
    customization: {
      shirtSleeve: 'half',
      shirtTuck: 'untucked',
      blazerState: 'open',
      trouserStyle: 'slim',
      trouserColorOverride: null,
      layerMode: 'shirt_jacket',
    },
    previewImage: kenjiBomber,
  },
];

export const DEFAULT_SAVED_OUTFITS: SavedOutfit[] = [
  {
    id: 'outfit-1',
    name: 'Boardroom Tailored Navy',
    personId: 'p-elena',
    garmentIds: PREPREPARED_COMPOSITES[0].garmentIds,
    customization: PREPREPARED_COMPOSITES[0].customization,
    previewImage: elenaFormal,
    createdAt: '2026-12-08T10:30:00.000Z',
    updatedAt: '2026-12-08T10:30:00.000Z',
    isPrepreparedComposite: true,
    notes: 'Sharp formal look pairing Crisp Poplin with Midnight Navy Blazer.',
  },
  {
    id: 'outfit-2',
    name: 'Nordic Oatmeal Herringbone',
    personId: 'p-clara',
    garmentIds: PREPREPARED_COMPOSITES[4].garmentIds,
    customization: PREPREPARED_COMPOSITES[4].customization,
    previewImage: claraOatmeal,
    createdAt: '2026-12-09T14:15:00.000Z',
    updatedAt: '2026-12-09T14:15:00.000Z',
    isPrepreparedComposite: true,
    notes: 'Tonal stone chinos with relaxed oatmeal herringbone casual blazer.',
  },
  {
    id: 'outfit-3',
    name: 'Cognac Suede Heritage',
    personId: 'p-marcus',
    garmentIds: PREPREPARED_COMPOSITES[3].garmentIds,
    customization: PREPREPARED_COMPOSITES[3].customization,
    previewImage: marcusHarrington,
    createdAt: '2026-12-10T16:45:00.000Z',
    updatedAt: '2026-12-10T16:45:00.000Z',
    isPrepreparedComposite: true,
    notes: 'Weekend smart casual layering with raw Japanese selvedge denim.',
  },
  {
    id: 'outfit-4',
    name: 'Tokyo Technical Monochrome',
    personId: 'p-kenji',
    garmentIds: PREPREPARED_COMPOSITES[5].garmentIds,
    customization: PREPREPARED_COMPOSITES[5].customization,
    previewImage: kenjiBomber,
    createdAt: '2026-12-11T09:20:00.000Z',
    updatedAt: '2026-12-11T09:20:00.000Z',
    isPrepreparedComposite: true,
    notes: 'Matte slate technical bomber over heavyweight charcoal tee.',
  },
];
