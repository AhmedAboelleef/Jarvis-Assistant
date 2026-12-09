import type { ReactNode } from 'react';
import { motion } from 'framer-motion';

interface HudFrameProps {
  title?: string;
  tag?: string;
  rightSlot?: ReactNode;
  children: ReactNode;
  className?: string;
  delay?: number;
  alert?: boolean;
}

export function HudFrame({
  title,
  tag,
  rightSlot,
  children,
  className = '',
  delay = 0,
  alert = false,
}: HudFrameProps) {
  const borderClass = alert
    ? 'border-rose-500/40 shadow-hud-error'
    : 'border-cyan-500/25 shadow-hud-cyan';
  const cornerClass = alert ? 'border-rose-400' : 'border-cyan-400';

  return (
    <motion.section
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, delay }}
      className={`hud-panel relative rounded-2xl border p-5 ${borderClass} ${className}`}
    >
      {/* Technical HUD corner brackets */}
      <span
        aria-hidden="true"
        className={`pointer-events-none absolute left-0 top-0 h-3 w-3 rounded-tl-xl border-l-2 border-t-2 ${cornerClass}`}
      />
      <span
        aria-hidden="true"
        className={`pointer-events-none absolute right-0 top-0 h-3 w-3 rounded-tr-xl border-r-2 border-t-2 ${cornerClass}`}
      />
      <span
        aria-hidden="true"
        className={`pointer-events-none absolute bottom-0 left-0 h-3 w-3 rounded-bl-xl border-b-2 border-l-2 ${cornerClass}`}
      />
      <span
        aria-hidden="true"
        className={`pointer-events-none absolute bottom-0 right-0 h-3 w-3 rounded-br-xl border-b-2 border-r-2 ${cornerClass}`}
      />

      {(title || tag || rightSlot) && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-cyan-500/15 pb-3">
          <div className="min-w-0">
            {tag && (
              <p className="font-mono text-[10px] uppercase tracking-[0.22em] text-cyan-400/80">
                {tag}
              </p>
            )}
            {title && (
              <h2 className="truncate text-sm font-semibold uppercase tracking-[0.12em] text-slate-100 sm:text-base">
                {title}
              </h2>
            )}
          </div>
          {rightSlot && <div className="flex items-center gap-2">{rightSlot}</div>}
        </div>
      )}

      {children}
    </motion.section>
  );
}
