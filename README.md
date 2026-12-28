# FitMirror — Interactive Virtual Fashion Try-On Prototype (Phase 1)

**FitMirror** is a commercial fashion-tech SaaS frontend prototype built with **React**, **TypeScript**, **Vite**, **Tailwind CSS**, **React Router**, **Lucide React**, and **Zustand**.

This repository represents **Phase 1** of the platform: a fully interactive frontend experience featuring diverse studio fashion models, a 31-item sample garment catalog, pre-prepared outfit preview composites, outfit customization controls, wardrobe & saved-look management, side-by-side outfit comparison, simulated product importing, and LocalStorage persistence—architected so real AI try-on inference and backend services can be integrated cleanly in Phase 2.

---

## Tech Stack

- **Framework:** React 19 + TypeScript + Vite 6
- **Styling:** Tailwind CSS v4 (light studio theme default + dark atelier mode)
- **Routing:** React Router v7
- **State Management:** Zustand with LocalStorage persistence
- **Icons:** Lucide React
- **Assets:** Local static studio model portraits, pre-prepared studio outfit composites, and deterministic SVG garment flat-lay renders

---

## Installation & Running Locally

```bash
# 1. Install dependencies
npm install

# 2. Start the development server
npm run dev

# 3. Type-check and build for production
npm run build

# 4. Preview production bundle
npm run preview
```

---

## Project Structure

```text
src/
  assets/
    models/           # 4 diverse built-in sample model studio portraits
    outfits/          # 6 pre-prepared realistic studio outfit composite photos
  components/
    common/           # PrototypeBadge, Modal, EmptyState, ImageWithFallback
    garments/         # GarmentCard, GarmentDetailModal
    layout/           # AppLayout, Sidebar, TopBar
    outfits/          # OutfitCard
    person/           # PersonSelector
    tryon/            # TryOnCanvas, TryOnControlsPanel
  data/
    samplePeople.ts   # 4 diverse fashion models with measurements & poses
    sampleGarments.ts # 31 built-in garments across Upper, Lower & Outerwear
    sampleOutfits.ts  # 6 pre-prepared studio composites + default saved outfits
  pages/
    Dashboard/
    VirtualTryOn/
    ClothingLibrary/
    Wardrobe/
    SavedOutfits/
    CompareOutfits/
    ImportProduct/
    Profile/
    Settings/
  services/
    mockTryOnService.ts # ITryOnService abstraction (ready for Phase 2 API swap)
    wardrobeService.ts  # LocalStorage persistence for wardrobe & custom imports
    outfitService.ts    # LocalStorage persistence for saved outfits
  store/
    useAppStore.ts      # Central Zustand application state
  types/
    index.ts            # Shared TypeScript contracts
  utils/
    format.ts           # Currency, date, and relative-time helpers
    garmentVisuals.ts   # Deterministic flat-lay SVG product renderer
```

---

## Implemented Features (Phase 1)

- **Navigation & Theme System:** Responsive 8-route sidebar (`Dashboard`, `Virtual Try-On`, `Clothing Library`, `My Wardrobe`, `Saved Outfits`, `Compare Outfits`, `My Profile`, `Settings`), dedicated `Import Product` workflow, top search bar, prototype notification drawer, profile menu, and Light/Dark theme toggle.
- **Personalized Dashboard:** Welcome overview, active studio model switcher, LocalStorage counters, recently tried outfits, quick category cards, recently selected garments, and Getting Started guide.
- **Sample Person Management:** 4 diverse built-in studio fashion models (`Elena Vance`, `Marcus Sterling`, `Clara Lindqvist`, `Kenji Takahashi`) with measurements, descriptions, and active-model selection.
- **Virtual Try-On Workspace:** Three-column desktop studio (and responsive 3-tab mobile layout) with model & garment selector, center studio canvas (zoom `100%–150%`, `Original` vs `Current` toggle, reset button, simulated loading indicator, and pre-prepared look switcher), and right-hand outfit summary & customization controls.
- **Outfit Customization:** Interactive controls for shirt sleeves (`Full`, `Half`, `Folded`), tuck (`Tucked`, `Untucked`), blazer/outerwear state (`Open`, `Closed`, `Buttoned`, `Unbuttoned`), trouser silhouette (`Tailored`, `Slim`, `Relaxed`), trouser tone swatches, and layering mode (`Shirt Only`, `Shirt + Blazer`, `Shirt + Jacket`).
- **Built-in Clothing Library (31 Items):** Covers Formal Shirts, Casual Shirts, T-Shirts, Polo Shirts, Sweatshirts, Jackets, Blazers, Formal Trousers, Jeans, Chinos, Formal Blazers, and Casual Blazers with category, subcategory, style, and search filters plus detailed garment specification modals.
- **My Wardrobe & Saved Outfits:** Add/remove garments, filter by color/category/search, save customized looks with notes, rename outfits, delete outfits, and reopen any saved outfit directly in the Virtual Try-On workspace.
- **Compare Outfits:** Side-by-side comparison of 2–3 saved outfits showing previews, garment breakdowns, color swatches, customization settings, and sample prices, with slot replacement and removal.
- **Profile & Settings:** Editable profile details, preferred categories/styles, image privacy preferences, prototype badge visibility toggle, simulated latency control, and full LocalStorage reset.

---

## Simulated Features (Phase 1 Prototype)

- **AI Preview (`AI Preview: Simulated`):** Switching garments triggers a configurable simulated latency overlay and deterministically matches pre-prepared studio outfit composites when available, or displays an illustrative studio lookbook composition for arbitrary garment combinations.
- **Garment Detection (`Garment Detection: Sample Data`):** Product import supports local image file selection, source tagging (`Amazon`, `Flipkart`, `Myntra`, `Other`), quick sample presets, and simulated metadata auto-fill without scraping external websites.
- **Notifications:** Pre-populated interactive notification center stored in client state.

---

## Features Requiring Future AI / Backend Integration (Phase 2)

- **Virtual Try-On Model (`Virtual Try-On Model: Not Integrated`):** Replace `mockTryOnService.renderOutfit()` (`ITryOnService` in `src/services/mockTryOnService.ts`) with a real diffusion / virtual-try-on inference API supporting arbitrary garment-on-person synthesis, realistic sleeve folding, tucking, and fabric drape.
- **Person Processing (`Person Processing: Not Connected`):** User photo upload, pose/segmentation validation, body measurement estimation, and secure server-side image storage honoring the selected privacy policy.
- **Live Product Scraping & Detection:** Replace `simulateGarmentDetection()` with a backend metadata extractor and garment segmentation pipeline.
- **Authentication & Cloud Sync:** Replace LocalStorage persistence (`wardrobeService`, `outfitService`, `useAppStore`) with user accounts and database persistence.
