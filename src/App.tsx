import React from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { AppLayout } from '@/components/layout/AppLayout';
import { DashboardPage } from '@/pages/Dashboard/DashboardPage';
import { VirtualTryOnPage } from '@/pages/VirtualTryOn/VirtualTryOnPage';
import { ClothingLibraryPage } from '@/pages/ClothingLibrary/ClothingLibraryPage';
import { WardrobePage } from '@/pages/Wardrobe/WardrobePage';
import { SavedOutfitsPage } from '@/pages/SavedOutfits/SavedOutfitsPage';
import { CompareOutfitsPage } from '@/pages/CompareOutfits/CompareOutfitsPage';
import { ImportProductPage } from '@/pages/ImportProduct/ImportProductPage';
import { ProfilePage } from '@/pages/Profile/ProfilePage';
import { SettingsPage } from '@/pages/Settings/SettingsPage';

const ROUTE_TITLES: Record<string, string> = {
  '/': 'Dashboard',
  '/try-on': 'Virtual Try-On Workspace',
  '/library': 'Clothing Library',
  '/wardrobe': 'My Wardrobe',
  '/saved-outfits': 'Saved Outfits',
  '/compare': 'Compare Outfits',
  '/import': 'Import Product',
  '/profile': 'My Profile',
  '/settings': 'Settings',
};

function RoutedLayout({ children }: { children: React.ReactNode }) {
  const { pathname } = useLocation();
  const title = ROUTE_TITLES[pathname] || 'FitMirror';
  return <AppLayout pageTitle={title}>{children}</AppLayout>;
}

export function App() {
  return (
    <BrowserRouter>
      <RoutedLayout>
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/try-on" element={<VirtualTryOnPage />} />
          <Route path="/library" element={<ClothingLibraryPage />} />
          <Route path="/wardrobe" element={<WardrobePage />} />
          <Route path="/saved-outfits" element={<SavedOutfitsPage />} />
          <Route path="/compare" element={<CompareOutfitsPage />} />
          <Route path="/import" element={<ImportProductPage />} />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </RoutedLayout>
    </BrowserRouter>
  );
}

export default App;
