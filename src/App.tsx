import React, { useEffect } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Loader2, Sparkles } from 'lucide-react';
import { AppLayout } from '@/components/layout/AppLayout';
import { AuthPage } from '@/pages/Auth/AuthPage';
import { DashboardPage } from '@/pages/Dashboard/DashboardPage';
import { VirtualTryOnPage } from '@/pages/VirtualTryOn/VirtualTryOnPage';
import { ClothingLibraryPage } from '@/pages/ClothingLibrary/ClothingLibraryPage';
import { WardrobePage } from '@/pages/Wardrobe/WardrobePage';
import { SavedOutfitsPage } from '@/pages/SavedOutfits/SavedOutfitsPage';
import { CompareOutfitsPage } from '@/pages/CompareOutfits/CompareOutfitsPage';
import { ImportProductPage } from '@/pages/ImportProduct/ImportProductPage';
import { ProfilePage } from '@/pages/Profile/ProfilePage';
import { SettingsPage } from '@/pages/Settings/SettingsPage';
import { useAppStore } from '@/store/useAppStore';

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
  const authStatus = useAppStore((s) => s.authStatus);
  const bootstrapSession = useAppStore((s) => s.bootstrapSession);

  useEffect(() => {
    void bootstrapSession();
  }, [bootstrapSession]);

  if (authStatus === 'checking') {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-neutral-50 text-neutral-700 dark:bg-neutral-950 dark:text-neutral-200">
        <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-violet-600 text-white shadow-sm">
          <Sparkles className="h-5 w-5" />
        </div>
        <div className="flex items-center gap-2 text-sm font-medium">
          <Loader2 className="h-4 w-4 animate-spin text-violet-600" />
          <span>Restoring FitMirror session...</span>
        </div>
      </div>
    );
  }

  if (authStatus === 'unauthenticated') {
    return <AuthPage />;
  }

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
