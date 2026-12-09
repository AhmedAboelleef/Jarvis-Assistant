import { motion } from 'framer-motion';

interface StatusBadgeProps {
  label: string;
  variant: 'healthy' | 'warning' | 'error' | 'neutral';
}

const VARIANT_CLASSES: Record<StatusBadgeProps['variant'], string> = {
  healthy: 'border-cyan-400/45 bg-cyan-500/10 text-cyan-200',
  warning: 'border-amber-400/45 bg-amber-500/10 text-amber-200',
  error: 'border-rose-500/50 bg-rose-500/10 text-rose-200',
  neutral: 'border-slate-700 bg-slate-900/70 text-slate-300',
};

const DOT_CLASSES: Record<StatusBadgeProps['variant'], string> = {
  healthy: 'bg-cyan-400',
  warning: 'bg-amber-400',
  error: 'bg-rose-400',
  neutral: 'bg-slate-400',
};

export function StatusBadge({ label, variant }: StatusBadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 font-mono text-[11px] font-medium ${VARIANT_CLASSES[variant]}`}
    >
      <motion.span
        className={`h-2 w-2 rounded-full ${DOT_CLASSES[variant]}`}
        animate={variant === 'healthy' ? { scale: [1, 1.35, 1], opacity: [0.75, 1, 0.75] } : {}}
        transition={{ duration: 2, repeat: Infinity, ease: 'easeInOut' }}
      />
      {label}
    </span>
  );
}
