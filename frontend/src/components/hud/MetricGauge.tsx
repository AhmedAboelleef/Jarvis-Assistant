import { motion } from 'framer-motion';

interface MetricGaugeProps {
  label: string;
  code: string;
  valuePercent?: number | null;
  placeholderPercent?: number;
  specText: string;
  statusNote?: string;
  badgeText?: string;
}

export function MetricGauge({
  label,
  code,
  valuePercent,
  placeholderPercent = 0,
  specText,
  statusNote = 'LIVE TELEMETRY // ACTIVE',
  badgeText = 'LIVE',
}: MetricGaugeProps) {
  const radius = 34;
  const circumference = 2 * Math.PI * radius;
  const resolved = valuePercent !== undefined ? valuePercent : placeholderPercent;
  const hasNumeric = typeof resolved === 'number' && !Number.isNaN(resolved);
  const clamped = hasNumeric ? Math.max(0, Math.min(100, resolved)) : 0;
  const strokeDashoffset = circumference - (clamped / 100) * circumference;

  return (
    <div className="relative flex items-center gap-4 rounded-xl border border-cyan-500/20 bg-slate-950/60 p-3.5">
      <div className="relative h-20 w-20 shrink-0">
        <svg viewBox="0 0 84 84" className="h-full w-full -rotate-90">
          <circle
            cx="42"
            cy="42"
            r={radius}
            fill="none"
            stroke="rgba(34, 211, 238, 0.14)"
            strokeWidth="5"
          />
          <motion.circle
            cx="42"
            cy="42"
            r={radius}
            fill="none"
            stroke="url(#gaugeGradient)"
            strokeWidth="5"
            strokeLinecap="round"
            strokeDasharray={circumference}
            initial={{ strokeDashoffset: circumference }}
            animate={{ strokeDashoffset }}
            transition={{ duration: 0.7, ease: 'easeOut' }}
          />
          <defs>
            <linearGradient id="gaugeGradient" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#0ea5e9" />
              <stop offset="100%" stopColor="#00e5ff" />
            </linearGradient>
          </defs>
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className="font-mono text-xs font-semibold text-cyan-300">
            {hasNumeric ? `${Math.round(clamped)}%` : '--%'}
          </span>
          <span className="font-mono text-[9px] text-slate-500">{code}</span>
        </div>
      </div>

      <div className="min-w-0 flex-1">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            {label}
          </span>
          <span className="rounded border border-cyan-500/25 bg-cyan-500/5 px-1.5 py-0.5 font-mono text-[9px] text-cyan-300/80">
            {hasNumeric ? badgeText : 'N/A'}
          </span>
        </div>
        <p className="mt-1 truncate font-mono text-[11px] text-slate-400">{specText}</p>
        <p className="mt-1 truncate font-mono text-[10px] tracking-wider text-cyan-500/70">
          {statusNote}
        </p>
      </div>
    </div>
  );
}
