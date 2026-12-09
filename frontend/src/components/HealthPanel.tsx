import { Activity, Database, RefreshCw, Server } from 'lucide-react';
import type { HealthResponse, SystemInfoResponse } from '../types/api';
import { HudFrame } from './hud/HudFrame';
import { StatusBadge } from './StatusBadge';

interface HealthPanelProps {
  health: HealthResponse | null;
  systemInfo: SystemInfoResponse | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
}

export function HealthPanel({
  health,
  systemInfo,
  loading,
  error,
  onRefresh,
}: HealthPanelProps) {
  const statusVariant =
    error !== null
      ? 'error'
      : health?.status === 'healthy'
        ? 'healthy'
        : health?.status === 'degraded'
          ? 'warning'
          : 'neutral';

  const statusLabel =
    error !== null ? 'Backend Unreachable' : health ? `API ${health.status}` : 'Checking...';

  return (
    <HudFrame
      tag="LIVE DIAGNOSTICS // /API/V1/HEALTH"
      title="Backend & SQLite Core"
      alert={error !== null}
      rightSlot={
        <>
          <StatusBadge label={statusLabel} variant={statusVariant} />
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/30 bg-slate-950/70 px-3 py-1.5 font-mono text-xs font-medium text-cyan-200 transition hover:border-cyan-400 hover:bg-cyan-500/10 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </>
      }
    >
      {error && (
        <div className="mb-4 rounded-xl border border-rose-500/35 bg-rose-500/10 px-4 py-3 font-mono text-xs text-rose-200">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-4">
          <div className="flex items-center gap-2 font-mono text-[11px] text-slate-400">
            <Activity className="h-3.5 w-3.5 text-cyan-400" />
            Version &amp; Env
          </div>
          <p className="mt-2 font-mono text-base font-semibold text-slate-100">
            {health ? `v${health.version}` : '—'}
          </p>
          <p className="font-mono text-xs text-cyan-300/75">{health?.environment ?? 'unknown'}</p>
        </div>

        <div className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-4">
          <div className="flex items-center gap-2 font-mono text-[11px] text-slate-400">
            <Database className="h-3.5 w-3.5 text-emerald-400" />
            Database
          </div>
          <p className="mt-2 font-mono text-base font-semibold text-slate-100">
            {health ? `${health.database.dialect.toUpperCase()} (${health.database.status})` : '—'}
          </p>
          <p className="font-mono text-xs text-slate-400">
            {health ? `Latency: ${health.database.latency_ms} ms` : 'Waiting for check'}
          </p>
        </div>

        <div className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-4">
          <div className="flex items-center gap-2 font-mono text-[11px] text-slate-400">
            <Server className="h-3.5 w-3.5 text-sky-400" />
            Backend Uptime
          </div>
          <p className="mt-2 font-mono text-base font-semibold text-slate-100">
            {health ? `${health.uptime_seconds.toFixed(1)}s` : '—'}
          </p>
          <p className="font-mono text-xs text-slate-400">
            Active WS: {health ? health.websocket.active_connections : 0}
          </p>
        </div>

        <div className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-4">
          <div className="font-mono text-[11px] text-slate-400">Runtime Host</div>
          <p className="mt-2 font-mono text-base font-semibold text-slate-100">
            {systemInfo ? `Python ${systemInfo.python_version}` : '—'}
          </p>
          <p className="truncate font-mono text-xs text-slate-400">
            {systemInfo?.platform ?? 'Awaiting telemetry'}
          </p>
        </div>
      </div>
    </HudFrame>
  );
}
