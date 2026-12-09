import { motion, AnimatePresence } from 'framer-motion';
import {
  Activity,
  Bot,
  Cpu,
  Database,
  Globe,
  LayoutDashboard,
  MessageSquare,
  Mic,
  Settings,
  Smartphone,
  Terminal,
  X,
} from 'lucide-react';
import { HUD_SECTIONS, type NavSectionId } from '../../types/hud';

const SECTION_ICONS: Record<NavSectionId, typeof LayoutDashboard> = {
  dashboard: LayoutDashboard,
  conversation: Bot,
  monitoring: Cpu,
  memory: Database,
  whatsapp: MessageSquare,
  voice: Mic,
  automation: Activity,
  web: Globe,
  logs: Terminal,
  mobile: Smartphone,
  settings: Settings,
};

interface HudSidebarProps {
  activeSection: NavSectionId;
  onSelectSection: (section: NavSectionId) => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

export function HudSidebar({
  activeSection,
  onSelectSection,
  mobileOpen,
  onCloseMobile,
}: HudSidebarProps) {
  const handleSelect = (id: NavSectionId) => {
    onSelectSection(id);
    onCloseMobile();
  };

  return (
    <>
      {/* Desktop Holographic Left Rail */}
      <aside
        aria-label="Primary HUD Navigation"
        className="hidden w-64 shrink-0 flex-col border-r border-cyan-500/20 bg-slate-950/60 p-4 backdrop-blur-xl lg:flex"
      >
        <div className="mb-4 px-2">
          <p className="font-mono text-[10px] uppercase tracking-[0.26em] text-cyan-400/75">
            OS MODULES // {String(HUD_SECTIONS.length).padStart(2, '0')}
          </p>
        </div>

        <nav className="space-y-1.5">
          {HUD_SECTIONS.map((item) => {
            const Icon = SECTION_ICONS[item.id];
            const isActive = item.id === activeSection;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => handleSelect(item.id)}
                aria-current={isActive ? 'page' : undefined}
                className={`group relative flex w-full items-center gap-3 rounded-xl border px-3 py-2.5 text-left transition ${
                  isActive
                    ? 'border-cyan-400/50 bg-cyan-500/12 text-cyan-100 shadow-hud-cyan'
                    : 'border-transparent text-slate-400 hover:border-cyan-500/25 hover:bg-slate-900/60 hover:text-cyan-200'
                }`}
              >
                {isActive && (
                  <motion.span
                    layoutId="hud-active-indicator"
                    className="absolute left-0 top-2 bottom-2 w-1 rounded-r bg-cyan-400"
                    transition={{ type: 'spring', stiffness: 360, damping: 28 }}
                  />
                )}
                <Icon
                  className={`h-4 w-4 shrink-0 ${
                    isActive ? 'text-cyan-300' : 'text-slate-500 group-hover:text-cyan-400'
                  }`}
                />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-semibold tracking-wide">
                      {item.label}
                    </span>
                    <span className="font-mono text-[10px] text-cyan-500/70">{item.code}</span>
                  </div>
                </div>
              </button>
            );
          })}
        </nav>

        <div className="mt-auto rounded-xl border border-cyan-500/20 bg-slate-950/80 p-3 font-mono text-[10px] text-slate-400">
          <div className="flex items-center justify-between text-cyan-300">
            <span>HUD SHELL</span>
            <span>PHASE 2</span>
          </div>
          <p className="mt-1 text-slate-500">
            Visual OS interface active. AI inference engines deferred.
          </p>
        </div>
      </aside>

      {/* Mobile / Tablet Responsive Quick Strip */}
      <div className="border-b border-cyan-500/15 bg-slate-950/75 px-3 py-2 backdrop-blur lg:hidden">
        <nav
          aria-label="Quick Section Strip"
          className="flex items-center gap-1.5 overflow-x-auto pb-1"
        >
          {HUD_SECTIONS.map((item) => {
            const Icon = SECTION_ICONS[item.id];
            const isActive = item.id === activeSection;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => handleSelect(item.id)}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 font-mono text-[11px] transition ${
                  isActive
                    ? 'border-cyan-400/60 bg-cyan-500/15 text-cyan-200 shadow-hud-cyan'
                    : 'border-cyan-500/15 bg-slate-900/60 text-slate-400 hover:text-cyan-200'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{item.shortLabel}</span>
              </button>
            );
          })}
        </nav>
      </div>

      {/* Mobile Drawer Overlay */}
      <AnimatePresence>
        {mobileOpen && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 flex bg-slate-950/80 backdrop-blur-sm lg:hidden"
          >
            <motion.div
              initial={{ x: '-100%' }}
              animate={{ x: 0 }}
              exit={{ x: '-100%' }}
              transition={{ type: 'spring', stiffness: 320, damping: 32 }}
              className="flex h-full w-72 flex-col border-r border-cyan-500/30 bg-jarvis-navy p-4 shadow-hud-strong"
            >
              <div className="mb-4 flex items-center justify-between border-b border-cyan-500/20 pb-3">
                <div>
                  <p className="font-mono text-[10px] tracking-[0.24em] text-cyan-400">
                    NAVIGATION
                  </p>
                  <p className="text-sm font-bold text-white">J.A.R.V.I.S. OS</p>
                </div>
                <button
                  type="button"
                  onClick={onCloseMobile}
                  aria-label="Close navigation menu"
                  className="rounded-lg border border-cyan-500/30 p-1.5 text-cyan-300 hover:bg-cyan-500/15"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <nav aria-label="Mobile Drawer Navigation" className="space-y-1.5 overflow-y-auto">
                {HUD_SECTIONS.map((item) => {
                  const Icon = SECTION_ICONS[item.id];
                  const isActive = item.id === activeSection;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => handleSelect(item.id)}
                      className={`flex w-full items-center gap-3 rounded-xl border px-3 py-2.5 text-left transition ${
                        isActive
                          ? 'border-cyan-400/55 bg-cyan-500/15 text-cyan-100'
                          : 'border-transparent text-slate-400 hover:border-cyan-500/25 hover:text-cyan-200'
                      }`}
                    >
                      <Icon className="h-4 w-4 shrink-0 text-cyan-400" />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-semibold">{item.label}</span>
                          <span className="font-mono text-[10px] text-cyan-500/70">
                            {item.code}
                          </span>
                        </div>
                        <p className="truncate text-[10px] text-slate-500">{item.subtitle}</p>
                      </div>
                    </button>
                  );
                })}
              </nav>
            </motion.div>
            <button
              type="button"
              aria-label="Dismiss navigation overlay"
              className="flex-1"
              onClick={onCloseMobile}
            />
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
