import { NavLink } from 'react-router-dom';
import {
  LayoutDashboard,
  Sparkles,
  Shirt,
  Bookmark,
  Layers,
  Columns3,
  User,
  Settings,
  PlusCircle,
  X,
} from 'lucide-react';
import { useAppStore } from '@/store/useAppStore';

interface SidebarProps {
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

const NAV_ITEMS = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/try-on', label: 'Virtual Try-On', icon: Sparkles, badge: 'Studio' },
  { to: '/library', label: 'Clothing Library', icon: Shirt },
  { to: '/wardrobe', label: 'My Wardrobe', icon: Bookmark },
  { to: '/saved-outfits', label: 'Saved Outfits', icon: Layers },
  { to: '/compare', label: 'Compare Outfits', icon: Columns3 },
  { to: '/profile', label: 'My Profile', icon: User },
  { to: '/settings', label: 'Settings', icon: Settings },
];

export function Sidebar({ mobileOpen, onCloseMobile }: SidebarProps) {
  const savedOutfitsCount = useAppStore((s) => s.savedOutfits.length);
  const wardrobeCount = useAppStore((s) => s.wardrobeIds.length);
  const compareCount = useAppStore((s) => s.compareOutfitIds.length);

  const getCountBadge = (path: string) => {
    if (path === '/wardrobe') return wardrobeCount;
    if (path === '/saved-outfits') return savedOutfitsCount;
    if (path === '/compare') return compareCount;
    return null;
  };

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between border-r border-neutral-200 bg-white px-3.5 py-5 dark:border-neutral-800 dark:bg-neutral-950">
      <div>
        {/* Brand Header */}
        <div className="mb-6 flex items-center justify-between px-2.5">
          <NavLink to="/" onClick={onCloseMobile} className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-violet-600 text-white shadow-sm">
              <Sparkles className="h-4.5 w-4.5" />
            </div>
            <div>
              <span className="block text-base font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
                FitMirror
              </span>
              <span className="block text-[10px] font-medium uppercase tracking-widest text-neutral-400">
                Studio Phase 1
              </span>
            </div>
          </NavLink>
          <button
            type="button"
            onClick={onCloseMobile}
            className="rounded-lg p-1.5 text-neutral-400 hover:bg-neutral-100 lg:hidden dark:hover:bg-neutral-800"
            aria-label="Close sidebar"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Primary 8 Navigation Items */}
        <nav className="space-y-1" aria-label="Main navigation">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const count = getCountBadge(item.to);
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/'}
                onClick={onCloseMobile}
                className={({ isActive }) =>
                  `group flex items-center justify-between rounded-xl px-3 py-2.5 text-sm font-medium transition-all ${
                    isActive
                      ? 'bg-violet-50 text-violet-700 dark:bg-violet-950/50 dark:text-violet-300'
                      : 'text-neutral-600 hover:bg-neutral-100/80 hover:text-neutral-900 dark:text-neutral-400 dark:hover:bg-neutral-900 dark:hover:text-neutral-100'
                  }`
                }
              >
                <span className="flex items-center gap-3">
                  <Icon className="h-4.5 w-4.5 shrink-0" />
                  <span>{item.label}</span>
                </span>
                {item.badge && (
                  <span className="rounded-full bg-violet-600 px-2 py-0.5 text-[10px] font-semibold text-white">
                    {item.badge}
                  </span>
                )}
                {count !== null && count > 0 && (
                  <span className="rounded-full bg-neutral-100 px-2 py-0.5 text-[11px] font-semibold text-neutral-600 dark:bg-neutral-800 dark:text-neutral-300">
                    {count}
                  </span>
                )}
              </NavLink>
            );
          })}
        </nav>

        {/* Product Import Shortcut */}
        <div className="mt-5 border-t border-neutral-100 pt-4 dark:border-neutral-800/80">
          <NavLink
            to="/import"
            onClick={onCloseMobile}
            className={({ isActive }) =>
              `flex items-center gap-2.5 rounded-xl border px-3 py-2.5 text-sm font-medium transition ${
                isActive
                  ? 'border-violet-600 bg-violet-600 text-white'
                  : 'border-dashed border-neutral-300 text-neutral-700 hover:border-violet-400 hover:bg-violet-50/40 hover:text-violet-700 dark:border-neutral-700 dark:text-neutral-300 dark:hover:border-violet-600 dark:hover:bg-violet-950/30'
              }`
            }
          >
            <PlusCircle className="h-4.5 w-4.5 shrink-0" />
            <span>Import Product</span>
          </NavLink>
        </div>
      </div>

      {/* Prototype Status Footer */}
      <div className="mt-6 rounded-xl border border-neutral-200/80 bg-neutral-50 p-3 dark:border-neutral-800 dark:bg-neutral-900/70">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-violet-500" />
          <span className="text-xs font-semibold text-neutral-800 dark:text-neutral-200">
            Interactive Prototype
          </span>
        </div>
        <p className="mt-1 text-[11px] leading-relaxed text-neutral-500 dark:text-neutral-400">
          Simulated try-on &amp; local persistence. Real AI inference connects in Phase 2.
        </p>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop persistent sidebar */}
      <aside className="hidden w-64 shrink-0 lg:block">{sidebarContent}</aside>

      {/* Mobile slide-over sidebar */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-neutral-950/40 backdrop-blur-xs"
            onClick={onCloseMobile}
          />
          <div className="relative z-10 h-full w-72 max-w-[85vw]">{sidebarContent}</div>
        </div>
      )}
    </>
  );
}
