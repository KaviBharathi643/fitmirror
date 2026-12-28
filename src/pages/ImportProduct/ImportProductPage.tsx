import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  CheckCircle2,
  Link2,
  PackagePlus,
  Sparkles,
  Upload,
  Wand2,
} from 'lucide-react';
import { Garment, GarmentCategory, GarmentSubcategory, ImportSource, StyleType } from '@/types';
import { useAppStore } from '@/store/useAppStore';
import { mockTryOnService } from '@/services/mockTryOnService';
import { createGarmentProductSvgDataUri } from '@/utils/garmentVisuals';
import { PrototypeBadge } from '@/components/common/PrototypeBadge';
import { ImageWithFallback } from '@/components/common/ImageWithFallback';

const SOURCES: ImportSource[] = ['Amazon', 'Flipkart', 'Myntra', 'Other'];

const SUBCATEGORIES_BY_CATEGORY: Record<GarmentCategory, GarmentSubcategory[]> = {
  upper_body: [
    'Formal Shirts',
    'Casual Shirts',
    'T-Shirts',
    'Polo Shirts',
    'Sweatshirts',
    'Jackets',
    'Blazers',
  ],
  lower_body: ['Formal Trousers', 'Jeans', 'Chinos'],
  outerwear: ['Formal Blazers', 'Casual Blazers', 'Jackets'],
};

const QUICK_SAMPLE_IMPORTS = [
  {
    label: 'Amazon Linen Shirt Sample',
    source: 'Amazon' as ImportSource,
    url: 'https://www.amazon.example/dp/B0FITMIRROR1',
    name: 'Classic Ivory Linen Shirt',
    brand: 'Nordic Loom',
    category: 'upper_body' as GarmentCategory,
    subcategory: 'Casual Shirts' as GarmentSubcategory,
    color: 'Ivory Cream',
    colorHex: '#F3EFE6',
    price: 74,
    styleType: 'Smart Casual' as StyleType,
  },
  {
    label: 'Myntra Indigo Blazer Sample',
    source: 'Myntra' as ImportSource,
    url: 'https://www.myntra.example/blazers/fitmirror-indigo',
    name: 'Tailored Cobalt Two-Button Blazer',
    brand: 'Maison Verre',
    category: 'outerwear' as GarmentCategory,
    subcategory: 'Casual Blazers' as GarmentSubcategory,
    color: 'Cobalt Navy',
    colorHex: '#1E3A8A',
    price: 230,
    styleType: 'Business' as StyleType,
  },
  {
    label: 'Flipkart Tapered Chinos Sample',
    source: 'Flipkart' as ImportSource,
    url: 'https://www.flipkart.example/chinos/fitmirror-khaki',
    name: 'Stretch Tapered Khaki Chinos',
    brand: 'Monolith Basics',
    category: 'lower_body' as GarmentCategory,
    subcategory: 'Chinos' as GarmentSubcategory,
    color: 'Warm Khaki',
    colorHex: '#B8A07E',
    price: 89,
    styleType: 'Casual' as StyleType,
  },
];

export function ImportProductPage() {
  const navigate = useNavigate();
  const addImportedGarment = useAppStore((s) => s.addImportedGarment);
  const selectGarment = useAppStore((s) => s.selectGarment);

  const [source, setSource] = useState<ImportSource>('Amazon');
  const [productUrl, setProductUrl] = useState('');
  const [uploadedPreview, setUploadedPreview] = useState<string | null>(null);
  const [name, setName] = useState('Imported Tailored Garment');
  const [brand, setBrand] = useState('Studio Select');
  const [category, setCategory] = useState<GarmentCategory>('upper_body');
  const [subcategory, setSubcategory] = useState<GarmentSubcategory>('Casual Shirts');
  const [color, setColor] = useState('Slate Blue');
  const [colorHex, setColorHex] = useState('#4F6D9A');
  const [price, setPrice] = useState(95);
  const [styleType, setStyleType] = useState<StyleType>('Smart Casual');
  const [material, setMaterial] = useState('100% Cotton Blend');
  const [isDetecting, setIsDetecting] = useState(false);
  const [importedSuccess, setImportedSuccess] = useState<Garment | null>(null);

  const effectivePreview =
    uploadedPreview ||
    createGarmentProductSvgDataUri({
      subcategory,
      colorHex,
      pattern: 'Solid',
    });

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        setUploadedPreview(reader.result);
      }
    };
    reader.readAsDataURL(file);
  };

  const handleCategoryChange = (nextCategory: GarmentCategory) => {
    setCategory(nextCategory);
    setSubcategory(SUBCATEGORIES_BY_CATEGORY[nextCategory][0]);
  };

  const handleSimulateDetect = async () => {
    setIsDetecting(true);
    const detected = await mockTryOnService.simulateGarmentDetection(
      productUrl || effectivePreview,
      source
    );
    if (detected.name) setName(detected.name);
    if (detected.brand) setBrand(detected.brand);
    if (detected.color) setColor(detected.color);
    if (detected.colorHex) setColorHex(detected.colorHex);
    if (detected.price) setPrice(detected.price);
    if (detected.material) setMaterial(detected.material);
    setIsDetecting(false);
  };

  const handleApplyQuickSample = (sample: (typeof QUICK_SAMPLE_IMPORTS)[number]) => {
    setSource(sample.source);
    setProductUrl(sample.url);
    setName(sample.name);
    setBrand(sample.brand);
    setCategory(sample.category);
    setSubcategory(sample.subcategory);
    setColor(sample.color);
    setColorHex(sample.colorHex);
    setPrice(sample.price);
    setStyleType(sample.styleType);
    setUploadedPreview(null);
    setImportedSuccess(null);
  };

  const handleConfirmImport = (e: React.FormEvent) => {
    e.preventDefault();
    const newGarment: Garment = {
      id: `g-imp-${Date.now()}`,
      name: name.trim() || 'Imported Garment',
      category,
      subcategory,
      image: effectivePreview,
      color,
      colorHex,
      pattern: 'Solid',
      sleeveType: category === 'lower_body' ? 'N/A' : 'Full Sleeve',
      styleType,
      price: Number(price) || 85,
      brand: brand.trim() || source,
      material: material.trim() || 'Cotton Blend',
      fit: 'Regular',
      description: `Simulated product import from ${source}${productUrl ? ` (${productUrl})` : ''}.`,
      source,
      sourceUrl: productUrl || undefined,
      isImported: true,
    };

    addImportedGarment(newGarment, true);
    setImportedSuccess(newGarment);
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Prototype Notice Banner */}
      <div className="flex flex-col justify-between gap-3 rounded-2xl border border-violet-200 bg-violet-50/70 p-4 sm:flex-row sm:items-center dark:border-violet-800/60 dark:bg-violet-950/30">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-violet-950 dark:text-violet-100">
              Product Import Workflow (Simulated Prototype)
            </h2>
            <PrototypeBadge type="garment_detection" />
          </div>
          <p className="mt-1 text-xs text-violet-800/80 dark:text-violet-300/80">
            External shopping websites are not scraped in Phase 1. Upload a local clothing image or use sample product metadata to test adding items into your wardrobe.
          </p>
        </div>
      </div>

      {/* Quick Simulation Presets */}
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400">
          Quick Sample Presets:
        </span>
        {QUICK_SAMPLE_IMPORTS.map((sample) => (
          <button
            key={sample.label}
            type="button"
            onClick={() => handleApplyQuickSample(sample)}
            className="rounded-full border border-neutral-200 bg-white px-3 py-1 text-xs font-medium text-neutral-700 transition hover:border-violet-400 hover:text-violet-700 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-300"
          >
            + {sample.label}
          </button>
        ))}
      </div>

      {importedSuccess && (
        <div className="flex flex-col justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 p-4 sm:flex-row sm:items-center dark:border-emerald-800 dark:bg-emerald-950/40">
          <div className="flex items-center gap-3">
            <CheckCircle2 className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
            <div>
              <p className="text-sm font-semibold text-emerald-950 dark:text-emerald-100">
                &ldquo;{importedSuccess.name}&rdquo; added to My Wardrobe &amp; Clothing Library!
              </p>
              <p className="text-xs text-emerald-800/80 dark:text-emerald-300">
                Persisted locally in your browser.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                selectGarment(importedSuccess);
                navigate('/try-on');
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-violet-700"
            >
              <Sparkles className="h-3.5 w-3.5" /> Try On Now
            </button>
            <button
              type="button"
              onClick={() => navigate('/wardrobe')}
              className="rounded-xl border border-emerald-300 bg-white px-3.5 py-2 text-xs font-semibold text-emerald-900 hover:bg-emerald-50 dark:border-emerald-700 dark:bg-neutral-900 dark:text-emerald-200"
            >
              View Wardrobe
            </button>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        {/* Left: Preview & Image Upload */}
        <div className="space-y-4 rounded-2xl border border-neutral-200 bg-white p-5 lg:col-span-2 dark:border-neutral-800 dark:bg-neutral-900">
          <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
            Garment Image Preview
          </h3>

          <div className="flex aspect-square items-center justify-center overflow-hidden rounded-2xl border border-neutral-100 bg-neutral-50 p-4 dark:border-neutral-800 dark:bg-neutral-800/50">
            <ImageWithFallback
              src={effectivePreview}
              alt={name}
              className="h-full w-full object-contain"
            />
          </div>

          <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-neutral-300 bg-neutral-50/70 p-4 text-center transition hover:border-violet-500 hover:bg-violet-50/30 dark:border-neutral-700 dark:bg-neutral-800/40">
            <Upload className="h-5 w-5 text-violet-600 dark:text-violet-400" />
            <span className="mt-1.5 text-xs font-semibold text-neutral-800 dark:text-neutral-200">
              Upload local clothing photo
            </span>
            <span className="mt-0.5 text-[11px] text-neutral-500 dark:text-neutral-400">
              PNG, JPG, or WEBP (stays in browser)
            </span>
            <input type="file" accept="image/*" onChange={handleFileChange} className="hidden" />
          </label>

          {uploadedPreview && (
            <button
              type="button"
              onClick={() => setUploadedPreview(null)}
              className="w-full rounded-xl border border-neutral-200 py-2 text-xs font-medium text-neutral-600 hover:bg-neutral-50 dark:border-neutral-700 dark:text-neutral-300"
            >
              Revert to Studio Garment Render
            </button>
          )}
        </div>

        {/* Right: Source, URL & Garment Metadata Form */}
        <form
          onSubmit={handleConfirmImport}
          className="space-y-4 rounded-2xl border border-neutral-200 bg-white p-6 lg:col-span-3 dark:border-neutral-800 dark:bg-neutral-900"
        >
          <div>
            <label className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
              Shopping Platform Source
            </label>
            <div className="grid grid-cols-4 gap-2">
              {SOURCES.map((src) => (
                <button
                  key={src}
                  type="button"
                  onClick={() => setSource(src)}
                  className={`rounded-xl border py-2 text-xs font-semibold transition ${
                    source === src
                      ? 'border-violet-600 bg-violet-600 text-white'
                      : 'border-neutral-200 bg-neutral-50 text-neutral-700 hover:border-neutral-300 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300'
                  }`}
                >
                  {src}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
              Product URL (Simulated Parse)
            </label>
            <div className="flex gap-2">
              <div className="relative flex-1">
                <Link2 className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-neutral-400" />
                <input
                  type="url"
                  value={productUrl}
                  onChange={(e) => setProductUrl(e.target.value)}
                  placeholder="https://www.amazon.com/dp/..."
                  className="w-full rounded-xl border border-neutral-200 bg-neutral-50 py-2 pr-3 pl-9 text-sm text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
                />
              </div>
              <button
                type="button"
                onClick={handleSimulateDetect}
                disabled={isDetecting}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-violet-200 bg-violet-50 px-3 py-2 text-xs font-semibold text-violet-700 transition hover:bg-violet-100 disabled:opacity-60 dark:border-violet-800 dark:bg-violet-950/40 dark:text-violet-300"
              >
                <Wand2 className="h-3.5 w-3.5" />
                {isDetecting ? 'Simulating...' : 'Simulate Auto-Fill'}
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 border-t border-neutral-100 pt-4 sm:grid-cols-2 dark:border-neutral-800">
            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Garment Name
              </label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Brand
              </label>
              <input
                type="text"
                required
                value={brand}
                onChange={(e) => setBrand(e.target.value)}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Category
              </label>
              <select
                value={category}
                onChange={(e) => handleCategoryChange(e.target.value as GarmentCategory)}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              >
                <option value="upper_body">Upper Body</option>
                <option value="lower_body">Lower Body</option>
                <option value="outerwear">Outerwear</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Subcategory
              </label>
              <select
                value={subcategory}
                onChange={(e) => setSubcategory(e.target.value as GarmentSubcategory)}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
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
                Color Label &amp; Swatch
              </label>
              <div className="flex items-center gap-2">
                <input
                  type="color"
                  value={colorHex}
                  onChange={(e) => setColorHex(e.target.value)}
                  className="h-9 w-11 cursor-pointer rounded-lg border border-neutral-200 bg-transparent p-0.5 dark:border-neutral-700"
                />
                <input
                  type="text"
                  value={color}
                  onChange={(e) => setColor(e.target.value)}
                  className="flex-1 rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Sample Price (USD)
              </label>
              <input
                type="number"
                min={1}
                value={price}
                onChange={(e) => setPrice(Number(e.target.value))}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Style Type
              </label>
              <select
                value={styleType}
                onChange={(e) => setStyleType(e.target.value as StyleType)}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              >
                <option value="Formal">Formal</option>
                <option value="Smart Casual">Smart Casual</option>
                <option value="Casual">Casual</option>
                <option value="Minimalist">Minimalist</option>
                <option value="Streetwear">Streetwear</option>
                <option value="Business">Business</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-neutral-700 dark:text-neutral-300">
                Material
              </label>
              <input
                type="text"
                value={material}
                onChange={(e) => setMaterial(e.target.value)}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>
          </div>

          <div className="flex justify-end pt-2">
            <button
              type="submit"
              className="inline-flex items-center gap-2 rounded-xl bg-violet-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-violet-700"
            >
              <PackagePlus className="h-4 w-4" />
              Confirm &amp; Add to Wardrobe
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
