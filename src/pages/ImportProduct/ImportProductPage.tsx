import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  CheckCircle2,
  Link2,
  Loader2,
  Sparkles,
  Upload,
} from 'lucide-react';
import { Garment, GarmentCategory, GarmentSubcategory, StyleType } from '@/types';
import { useAppStore } from '@/store/useAppStore';
import { computeFileSha256Base64, garmentsApi, uploadFileToPresignedS3 } from '@/api/endpoints';
import { ApiError } from '@/api/client';
import { mapGarmentFromApi } from '@/utils/mappers';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';

const SUBCATEGORIES_BY_CATEGORY: Record<GarmentCategory, GarmentSubcategory[]> = {
  upper_body: ['Formal Shirts', 'Casual Shirts', 'T-Shirts', 'Polo Shirts', 'Sweatshirts'],
  lower_body: ['Formal Trousers', 'Jeans', 'Chinos'],
  outerwear: ['Formal Blazers', 'Casual Blazers', 'Jackets'],
  other: ['Other'],
};

const ALLOWED_IMAGE_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);
const MIN_UPLOAD_BYTES = 1024;
const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;

export function ImportProductPage() {
  const navigate = useNavigate();
  const upsertGarmentInState = useAppStore((s) => s.upsertGarmentInState);
  const loadWardrobe = useAppStore((s) => s.loadWardrobe);
  const selectGarment = useAppStore((s) => s.selectGarment);

  // Step 1: SSRF-Safe URL inspection (optional)
  const [productUrl, setProductUrl] = useState('');
  const [urlResultMsg, setUrlResultMsg] = useState<string | null>(null);
  const [urlError, setUrlError] = useState<string | null>(null);
  const [importingUrl, setImportingUrl] = useState(false);
  const [draftGarmentId, setDraftGarmentId] = useState<string | null>(null);

  // Step 2: Direct S3 Upload + Extraction Status
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [localPreview, setLocalPreview] = useState<string | null>(null);
  const [cropBboxText, setCropBboxText] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadStep, setUploadStep] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [activeGarment, setActiveGarment] = useState<Garment | null>(null);

  // Step 3: Classification Review & Authoritative Confirmation
  const [name, setName] = useState('');
  const [brand, setBrand] = useState('');
  const [category, setCategory] = useState<GarmentCategory>('upper_body');
  const [subcategory, setSubcategory] = useState<GarmentSubcategory>('Casual Shirts');
  const [color, setColor] = useState('');
  const [colorHex, setColorHex] = useState('#4F6D9A');
  const [price, setPrice] = useState('');
  const [styleType, setStyleType] = useState<StyleType>('Smart Casual');
  const [addToWardrobe, setAddToWardrobe] = useState(true);
  const [confirmingClass, setConfirmingClass] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [confirmedGarment, setConfirmedGarment] = useState<Garment | null>(null);

  useEffect(() => {
    return () => {
      if (localPreview) URL.revokeObjectURL(localPreview);
    };
  }, [localPreview]);

  // Poll garment extraction if status === 'processing'
  useEffect(() => {
    if (!activeGarment || activeGarment.extractionStatus !== 'processing') return;
    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const fresh = mapGarmentFromApi(await garmentsApi.get(activeGarment.id));
          setActiveGarment(fresh);
          if (fresh.extractionStatus !== 'processing') {
            setName(fresh.name);
            setCategory(fresh.category);
            setSubcategory(fresh.subcategory);
            if (fresh.color) setColor(fresh.color);
          }
        } catch {
          // Stop polling silently on transient failure
        }
      })();
    }, 1500);
    return () => window.clearInterval(timer);
  }, [activeGarment]);

  const handleInspectUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    setUrlError(null);
    setUrlResultMsg(null);
    if (!productUrl.trim()) return;

    setImportingUrl(true);
    try {
      const res = await garmentsApi.importUrl({
        url: productUrl.trim(),
        name: name.trim() || null,
      });
      setDraftGarmentId(res.garment_id);
      if (res.suggested_name && !name.trim()) {
        setName(res.suggested_name);
      }
      setUrlResultMsg(
        `${res.platform}: ${res.message} (draft ${res.garment_id.slice(0, 8)} ready for image upload below).`
      );
    } catch (err) {
      if (err instanceof ApiError) {
        setUrlError(err.message);
      } else {
        setUrlError(err instanceof Error ? err.message : 'Failed to inspect product URL.');
      }
    } finally {
      setImportingUrl(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    setUploadError(null);
    if (!file) return;
    if (!ALLOWED_IMAGE_TYPES.has(file.type)) {
      setUploadError('Only JPEG, PNG, and WebP garment images are supported.');
      setSelectedFile(null);
      return;
    }
    if (file.size < MIN_UPLOAD_BYTES || file.size > MAX_UPLOAD_BYTES) {
      setUploadError('Image size must be between 1 KB and 15 MB.');
      setSelectedFile(null);
      return;
    }
    if (localPreview) URL.revokeObjectURL(localPreview);
    setSelectedFile(file);
    setLocalPreview(URL.createObjectURL(file));
  };

  const handleDirectUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFile) return;

    let parsedBbox: number[] | null = null;
    if (cropBboxText.trim()) {
      const parts = cropBboxText.split(',').map((s) => Number.parseFloat(s.trim()));
      if (
        parts.length !== 4 ||
        parts.some((n) => Number.isNaN(n) || n < 0 || n > 1) ||
        parts[0] >= parts[2] ||
        parts[1] >= parts[3]
      ) {
        setUploadError('crop_bbox must be four normalized coordinates [x1,y1,x2,y2] in 0..1.');
        return;
      }
      parsedBbox = parts;
    }

    setUploading(true);
    setUploadError(null);
    try {
      setUploadStep('Requesting 5-minute garment upload ticket...');
      const sha = await computeFileSha256Base64(selectedFile);
      const ticket = await garmentsApi.requestUploadUrl({
        draft_garment_id: draftGarmentId,
        name: name.trim() || selectedFile.name.replace(/\.[^.]+$/, ''),
        category,
        subcategory,
        content_type: selectedFile.type as 'image/jpeg' | 'image/png' | 'image/webp',
        byte_size: selectedFile.size,
        sha256_base64: sha,
      });

      setUploadStep('Uploading garment directly to private S3...');
      await uploadFileToPresignedS3(ticket.upload_url, ticket.required_headers, selectedFile);

      setUploadStep('Confirming upload & running sanitization pipeline...');
      await garmentsApi.confirmUpload(ticket.garment_id, {
        upload_id: ticket.upload_id,
        crop_bbox: parsedBbox,
      });

      const current = mapGarmentFromApi(await garmentsApi.get(ticket.garment_id));
      setActiveGarment(current);
      setConfirmedGarment(null);
      if (!name.trim()) setName(current.name);
      setUploadStep(null);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : 'Garment upload failed.');
      setUploadStep(null);
    } finally {
      setUploading(false);
    }
  };

  const handleConfirmClassification = async (e: React.FormEvent) => {
    if (!activeGarment) return;
    e.preventDefault();
    setConfirmError(null);
    setConfirmingClass(true);

    try {
      const updatedApi = await garmentsApi.confirmClassification(activeGarment.id, {
        name: name.trim() || activeGarment.name,
        category,
        subcategory,
        color: color.trim() || null,
        color_hex: colorHex || null,
        style_type: styleType,
        brand: brand.trim() || null,
        price_inr: price.trim() ? Number.parseFloat(price) : null,
        add_to_wardrobe: addToWardrobe,
      });
      const mapped = mapGarmentFromApi(updatedApi);
      setActiveGarment(mapped);
      setConfirmedGarment(mapped);
      upsertGarmentInState(mapped);
      if (addToWardrobe) {
        await loadWardrobe();
      }
    } catch (err) {
      setConfirmError(
        err instanceof Error ? err.message : 'Could not confirm garment classification.'
      );
    } finally {
      setConfirmingClass(false);
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="rounded-2xl border border-violet-200 bg-violet-50/70 p-4 dark:border-violet-800/60 dark:bg-violet-950/30">
        <h2 className="text-sm font-semibold text-violet-950 dark:text-violet-100">
          Garment Upload &amp; SSRF-Safe Product URL Import
        </h2>
        <p className="mt-1 text-xs text-violet-800/80 dark:text-violet-300/80">
          Paste a public HTTPS product link (Amazon, Flipkart, Myntra, or other) or upload a garment photo directly
          to private S3. The server authoritatively determines V1 upper-body try-on eligibility after review.
        </p>
      </div>

      {/* Step 1: URL Import */}
      <form
        onSubmit={handleInspectUrl}
        className="space-y-3 rounded-2xl border border-neutral-200 bg-white p-5 dark:border-neutral-800 dark:bg-neutral-900"
      >
        <div className="flex items-center gap-2 text-sm font-semibold text-neutral-900 dark:text-neutral-100">
          <Link2 className="h-4 w-4 text-violet-600" />
          Step 1 (Optional): Inspect Shopping Product URL
        </div>
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            type="url"
            value={productUrl}
            onChange={(e) => setProductUrl(e.target.value)}
            placeholder="https://www.myntra.com/shirts/..."
            className="flex-1 rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm text-neutral-900 focus:border-violet-500 focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
          />
          <button
            type="submit"
            disabled={importingUrl || !productUrl.trim()}
            className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-neutral-900 px-4 py-2 text-xs font-semibold text-white hover:bg-neutral-800 disabled:opacity-50 dark:bg-neutral-100 dark:text-neutral-900"
          >
            {importingUrl ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
            {importingUrl ? 'Checking URL...' : 'Inspect URL'}
          </button>
        </div>
        {urlResultMsg && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs text-amber-900 dark:border-amber-800/60 dark:bg-amber-950/30 dark:text-amber-200">
            {urlResultMsg}
          </div>
        )}
        {urlError && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs text-rose-700">
            {urlError}
          </div>
        )}
      </form>

      {/* Step 2: Direct Upload to S3 */}
      <form
        onSubmit={handleDirectUpload}
        className="grid grid-cols-1 gap-6 rounded-2xl border border-neutral-200 bg-white p-5 md:grid-cols-2 dark:border-neutral-800 dark:bg-neutral-900"
      >
        <div className="space-y-3">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-neutral-900 dark:text-neutral-100">
            <Upload className="h-4 w-4 text-violet-600" />
            Step 2: Upload Garment Image to Private S3
          </h3>
          <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-neutral-300 bg-neutral-50 p-6 text-center hover:border-violet-400 dark:border-neutral-700 dark:bg-neutral-800/40">
            <Upload className="h-6 w-6 text-neutral-400" />
            <span className="text-xs font-semibold text-neutral-700 dark:text-neutral-200">
              {selectedFile ? selectedFile.name : 'Choose garment image (JPEG, PNG, WebP · 1 KB–15 MB)'}
            </span>
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              onChange={handleFileChange}
              className="hidden"
            />
          </label>
          <div>
            <label className="mb-1 block text-[11px] font-medium text-neutral-500">
              Optional Normalized Crop Box (x1,y1,x2,y2 in 0..1)
            </label>
            <input
              type="text"
              value={cropBboxText}
              onChange={(e) => setCropBboxText(e.target.value)}
              placeholder="e.g. 0.1, 0.1, 0.9, 0.9"
              className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-1.5 text-xs dark:border-neutral-700 dark:bg-neutral-800"
            />
          </div>
          {uploadStep && (
            <div className="flex items-center gap-2 rounded-xl border border-violet-200 bg-violet-50 px-3 py-2 text-xs text-violet-800">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              {uploadStep}
            </div>
          )}
          {uploadError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {uploadError}
            </div>
          )}
          <button
            type="submit"
            disabled={uploading || !selectedFile}
            className="w-full rounded-xl bg-violet-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
          >
            {uploading ? 'Uploading...' : 'Upload & Start Sanitization'}
          </button>
        </div>

        <div className="flex flex-col items-center justify-center rounded-2xl border border-neutral-100 bg-neutral-50 p-4 dark:border-neutral-800 dark:bg-neutral-800/40">
          <ImageWithFallback
            src={activeGarment?.image || localPreview || ''}
            alt="Garment preview"
            className="max-h-56 w-full object-contain"
          />
          {activeGarment && (
            <div className="mt-3 text-center text-xs">
              <span className="font-semibold text-neutral-800 dark:text-neutral-200">
                Extraction Status: {activeGarment.extractionStatus}
              </span>
              {activeGarment.rejectionReason && (
                <p className="mt-1 flex items-center justify-center gap-1 text-rose-600">
                  <AlertCircle className="h-3.5 w-3.5" />
                  {activeGarment.rejectionReason}
                </p>
              )}
            </div>
          )}
        </div>
      </form>

      {/* Step 3: Classification Review & Confirmation */}
      {activeGarment && activeGarment.extractionStatus !== 'rejected' && (
        <form
          onSubmit={handleConfirmClassification}
          className="space-y-4 rounded-2xl border border-neutral-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-100 pb-3 dark:border-neutral-800">
            <div>
              <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                Step 3: Review &amp; Confirm Classification
              </h3>
              <p className="text-xs text-neutral-500 dark:text-neutral-400">
                Confirm garment category and attributes. Only V1 upper-body tops (T-Shirts, Formal/Casual Shirts,
                Polo Shirts, Sweatshirts) are eligible for V1 try-on; other items can be stored in My Wardrobe.
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Garment Name
              </label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs dark:border-neutral-700 dark:bg-neutral-800"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Category
              </label>
              <select
                value={category}
                onChange={(e) => {
                  const next = e.target.value as GarmentCategory;
                  setCategory(next);
                  setSubcategory(SUBCATEGORIES_BY_CATEGORY[next][0]);
                }}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs dark:border-neutral-700 dark:bg-neutral-800"
              >
                <option value="upper_body">Upper Body</option>
                <option value="lower_body">Lower Body (Wardrobe Only)</option>
                <option value="outerwear">Outerwear (Wardrobe Only)</option>
                <option value="other">Other (Wardrobe Only)</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Subcategory
              </label>
              <select
                value={subcategory}
                onChange={(e) => setSubcategory(e.target.value)}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs dark:border-neutral-700 dark:bg-neutral-800"
              >
                {SUBCATEGORIES_BY_CATEGORY[category].map((sub) => (
                  <option key={sub} value={sub}>
                    {sub}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Color Name
              </label>
              <input
                type="text"
                value={color}
                onChange={(e) => setColor(e.target.value)}
                placeholder="e.g. Indigo"
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs dark:border-neutral-700 dark:bg-neutral-800"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Brand
              </label>
              <input
                type="text"
                value={brand}
                onChange={(e) => setBrand(e.target.value)}
                placeholder="Optional brand"
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs dark:border-neutral-700 dark:bg-neutral-800"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Price (INR)
              </label>
              <input
                type="number"
                min={0}
                value={price}
                onChange={(e) => setPrice(e.target.value)}
                placeholder="1499"
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs dark:border-neutral-700 dark:bg-neutral-800"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-neutral-100 pt-3 dark:border-neutral-800">
            <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-neutral-700 dark:text-neutral-300">
              <input
                type="checkbox"
                checked={addToWardrobe}
                onChange={(e) => setAddToWardrobe(e.target.checked)}
                className="h-4 w-4 accent-violet-600"
              />
              Add garment to My Wardrobe upon confirmation
            </label>

            <div className="flex items-center gap-2">
              <select
                value={styleType}
                onChange={(e) => setStyleType(e.target.value as StyleType)}
                className="rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs dark:border-neutral-700 dark:bg-neutral-800"
              >
                <option value="Smart Casual">Smart Casual</option>
                <option value="Formal">Formal</option>
                <option value="Casual">Casual</option>
                <option value="Minimalist">Minimalist</option>
                <option value="Streetwear">Streetwear</option>
                <option value="Business">Business</option>
              </select>
              <input
                type="color"
                value={colorHex}
                onChange={(e) => setColorHex(e.target.value)}
                className="h-9 w-9 cursor-pointer rounded-lg border border-neutral-200 p-0.5"
                title="Garment swatch hex"
              />
              <button
                type="submit"
                disabled={confirmingClass || activeGarment.extractionStatus === 'processing'}
                className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
              >
                <CheckCircle2 className="h-4 w-4" />
                {confirmingClass ? 'Confirming...' : 'Confirm Classification'}
              </button>
            </div>
          </div>

          {confirmError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {confirmError}
            </div>
          )}

          {confirmedGarment && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-xs dark:border-emerald-900 dark:bg-emerald-950/30">
              <div>
                <p className="font-semibold text-emerald-950 dark:text-emerald-100">
                  &ldquo;{confirmedGarment.name}&rdquo; confirmed as{' '}
                  {confirmedGarment.isTryonSupported
                    ? 'V1 Virtual Try-On Eligible'
                    : 'Wardrobe-Only (Unavailable for virtual try-on)'}
                  .
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  selectGarment(confirmedGarment);
                  navigate(confirmedGarment.isTryonSupported ? '/try-on' : '/wardrobe');
                }}
                className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-700 px-3.5 py-2 font-semibold text-white hover:bg-emerald-800"
              >
                <Sparkles className="h-3.5 w-3.5" />
                {confirmedGarment.isTryonSupported ? 'Open in Try-On Studio' : 'View in My Wardrobe'}
              </button>
            </div>
          )}
        </form>
      )}
    </div>
  );
}
