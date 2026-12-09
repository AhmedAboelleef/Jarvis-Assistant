import { Menu, Radio, Server } from 'lucide-react';
import type { ClockSnapshot } from '../../hooks/useClock';
import type { WsConnectionState } from '../../services/wsClient';
import { STATE_VISUALS, type AssistantState } from '../../types/hud';

interface TopTelemetryBarProps {
  clock: ClockSnapshot;
  assistantState: AssistantState;
  backendHealthy: boolean;
  wsState: WsConnectionState;
  onOpenMobileMenu: () => void;
}

export function TopTelemetryBar({
  clock,
  assistantState,
  backendHealthy,
  wsState,
  onOpenMobileMenu,
}: TopTelemetryBarProps) {
  const stateVisual = STATE_VISUALS[assistantState];

  return (
    <header className="sticky top-0 z-30 border-b border-cyan-500/20 bg-jarvis-void/85 px-4 py-3 backdrop-blur-xl sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onOpenMobileMenu}
            aria-label="Open navigation menu"
            className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-cyan-500/30 bg-slate-900/80 text-cyan-300 transition hover:bg-cyan-500/15 lg:hidden"
          >
            <Menu className="h-4 w-4" />
          </button>

          <div className="flex items-center gap-3">
            <div className="relative flex h-9 w-9 items-center justify-center rounded-full border border-cyan-400/50 bg-cyan-500/10 shadow-hud-cyan">
              <span className="h-2.5 w-2.5 rounded-full bg-cyan-300" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="font-mono text-sm font-bold tracking-[0.24em] text-white sm:text-base">
                  J.A.R.V.I.S.
                </h1>
                <span className="hidden rounded border border-cyan-500/30 bg-cyan-500/10 px-1.5 py-0.5 font-mono text-[9px] text-cyan-300 sm:inline-block">
                  MK-II HUD
                </span>
              </div>
              <p className="font-mono text-[10px] tracking-wider text-slate-400">
                INTEGRATED INTERFACE SYSTEM
              </p>
            </div>
          </div>
        </div>

        {/* Center/Right Live Telemetry & Clock */}
        <div className="flex flex-wrap items-center gap-2 sm:gap-3">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[10px] font-medium ${stateVisual.badgeClass}`}
          >
            <span
              className="h-1.5 w-1.5 rounded-full"
              style={{ backgroundColor: stateVisual.primaryHex }}
            />
            {assistantState}
          </span>

          <span
            className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[10px] sm:inline-flex ${
              backendHealthy
                ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300'
                : 'border-rose-500/35 bg-rose-500/10 text-rose-300'
            }`}
          >
            <Server className="h-3 w-3" />
            {backendHealthy ? 'CORE API' : 'API OFFLINE'}
          </span>

          <span
            className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[10px] md:inline-flex ${
              wsState === 'connected'
                ? 'border-cyan-500/35 bg-cyan-500/10 text-cyan-300'
                : 'border-slate-700 bg-slate-900/70 text-slate-400'
            }`}
          >
            <Radio className="h-3 w-3" />
            WS {wsState.toUpperCase()}
          </span>

          <div className="border-l border-cyan-500/20 pl-3 text-right font-mono">
            <div className="text-sm font-semibold tracking-widest text-cyan-200">
              {clock.timeText}
              <span className="ml-0.5 text-[11px] text-cyan-400/75">:{clock.secondsText}</span>
            </div>
            <div className="text-[10px] text-slate-400">
              {clock.dayText.slice(0, 3)} · {clock.dateText}
            </div>
          </div>
        </div>
      </div>
    </header>
  );
}
