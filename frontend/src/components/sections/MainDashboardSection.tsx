import { type MutableRefObject, FormEvent, useState } from 'react';
import {
  Activity,
  ArrowRight,
  Bell,
  Clock,
  MessageSquareText,
  Mic,
  Send,
  ShieldAlert,
  VolumeX,
} from 'lucide-react';
import type { ClockSnapshot } from '../../hooks/useClock';
import type { WsConnectionState } from '../../services/wsClient';
import type {
  AIConfigResponse,
  HealthResponse,
  PCTelemetryResponse,
  SystemEvent,
} from '../../types/api';
import {
  STATE_VISUALS,
  type AssistantState,
  type NavSectionId,
} from '../../types/hud';
import { HudFrame } from '../hud/HudFrame';
import { JarvisCore } from '../hud/JarvisCore';
import { MetricGauge } from '../hud/MetricGauge';

interface MainDashboardSectionProps {
  assistantState: AssistantState;
  onStateChange: (state: AssistantState) => void;
  onToggleMic: () => void;
  clock: ClockSnapshot;
  health: HealthResponse | null;
  backendError: string | null;
  wsState: WsConnectionState;
  events: SystemEvent[];
  aiConfig: AIConfigResponse | null;
  isSpeaking: boolean;
  audioLevel: number;
  audioSpectrumRef?: MutableRefObject<number[]>;
  lastTranscript: string;
  lastVoiceResponse: string;
  voiceError: string | null;
  onStopSpeaking: () => void;
  onSendFallbackText: (text: string) => Promise<void>;
  onNavigate: (section: NavSectionId) => void;
  pcTelemetry: PCTelemetryResponse | null;
}

export function MainDashboardSection({
  assistantState,
  onStateChange,
  onToggleMic,
  clock,
  health,
  backendError,
  wsState,
  events,
  aiConfig,
  isSpeaking,
  audioLevel,
  audioSpectrumRef,
  lastTranscript,
  lastVoiceResponse,
  voiceError,
  onStopSpeaking,
  onSendFallbackText,
  onNavigate,
  pcTelemetry,
}: MainDashboardSectionProps) {
  const [quickPrompt, setQuickPrompt] = useState('');
  const stateVisual = STATE_VISUALS[assistantState];

  const handleQuickSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const trimmed = quickPrompt.trim();
    if (!trimmed) return;
    setQuickPrompt('');
    await onSendFallbackText(trimmed);
  };

  const notifications = [
    {
      id: 'api',
      level: backendError ? 'error' : 'info',
      title: backendError ? 'Core API Unreachable' : 'Core API Online',
      detail: backendError
        ? backendError
        : health
          ? `SQLite ${health.database.status} (${health.database.latency_ms} ms)`
          : 'Verifying backend health...',
    },
    {
      id: 'ws',
      level: wsState === 'connected' ? 'info' : 'warn',
      title: `WebSocket ${wsState.toUpperCase()}`,
      detail:
        wsState === 'connected'
          ? 'Real-time event channel synchronized.'
          : 'Waiting for WebSocket transport.',
    },
    ...(assistantState === 'ERROR'
      ? [
          {
            id: 'state-error',
            level: 'error',
            title: 'Assistant State: ERROR',
            detail: 'Error HUD visual state active. Switch to IDLE or check diagnostics.',
          },
        ]
      : []),
  ];

  return (
    <div className="space-y-6">
      {/* Primary 3-column HUD Matrix */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {/* Left Telemetry Column: Assistant Status, Hardware Placeholders, Notifications */}
        <div className="space-y-6 xl:col-span-4">
          <HudFrame
            tag="CORE STATUS // TELEMETRY"
            title="Assistant Status"
            alert={assistantState === 'ERROR'}
          >
            <div className="flex items-center justify-between gap-3">
              <div>
                <p
                  className="font-mono text-xl font-bold tracking-widest"
                  style={{ color: stateVisual.primaryHex }}
                >
                  {assistantState}
                </p>
                <p className="mt-1 text-xs text-slate-400">{stateVisual.description}</p>
              </div>
              <div className="flex items-center gap-2">
                {isSpeaking && (
                  <button
                    type="button"
                    onClick={onStopSpeaking}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-rose-400/55 bg-rose-500/20 px-3 py-2 font-mono text-xs font-semibold text-rose-200 hover:bg-rose-500/30"
                  >
                    <VolumeX className="h-4 w-4" />
                    Interrupt
                  </button>
                )}
                <button
                  type="button"
                  onClick={onToggleMic}
                  className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 font-mono text-xs font-semibold transition ${
                    assistantState === 'LISTENING'
                      ? 'border-cyan-300 bg-cyan-400/20 text-cyan-100 shadow-hud-cyan'
                      : 'border-cyan-500/35 bg-slate-950/75 text-cyan-300 hover:border-cyan-400'
                  }`}
                >
                  <Mic className="h-4 w-4" />
                  {assistantState === 'LISTENING' ? 'Mute Mic' : 'Voice Input'}
                </button>
              </div>
            </div>
          </HudFrame>

          <HudFrame
            tag={pcTelemetry ? 'HARDWARE MATRIX // LIVE' : 'HARDWARE MATRIX // STANDBY'}
            title="Compute Telemetry"
            rightSlot={
              <button
                type="button"
                onClick={() => onNavigate('monitoring')}
                className="inline-flex items-center gap-1 font-mono text-[11px] text-cyan-300 hover:text-cyan-200"
              >
                Details <ArrowRight className="h-3 w-3" />
              </button>
            }
          >
            <div className="space-y-3">
              <MetricGauge
                label="CPU Utilization"
                code="CPU"
                valuePercent={pcTelemetry ? pcTelemetry.cpu.percent : null}
                specText={
                  pcTelemetry
                    ? `${pcTelemetry.cpu.physical_cores}C/${pcTelemetry.cpu.logical_cores}T${pcTelemetry.cpu.frequency_mhz ? ` • ${Math.round(pcTelemetry.cpu.frequency_mhz)} MHz` : ''}`
                    : 'Awaiting local PC telemetry...'
                }
                statusNote={
                  pcTelemetry
                    ? `${pcTelemetry.hostname} • ${pcTelemetry.os}`
                    : 'PSUTIL // CONNECTING'
                }
                badgeText="LIVE"
              />
              <MetricGauge
                label="GPU Compute"
                code="GPU"
                valuePercent={
                  pcTelemetry?.gpu.available
                    ? (pcTelemetry.gpu.utilization_percent ?? null)
                    : null
                }
                specText={
                  pcTelemetry?.gpu.available
                    ? `${pcTelemetry.gpu.name ?? 'NVIDIA GPU'}${pcTelemetry.gpu.temperature_c !== null && pcTelemetry.gpu.temperature_c !== undefined ? ` • ${pcTelemetry.gpu.temperature_c}°C` : ''}`
                    : pcTelemetry?.gpu.message ?? 'GPU sensor unavailable'
                }
                statusNote={
                  pcTelemetry?.gpu.available && pcTelemetry.gpu.memory_total_mb
                    ? `VRAM ${pcTelemetry.gpu.memory_used_mb ?? 0} / ${pcTelemetry.gpu.memory_total_mb} MB`
                    : 'NVIDIA-SMI // STANDBY'
                }
                badgeText="LIVE"
              />
              <MetricGauge
                label="RAM Allocation"
                code="RAM"
                valuePercent={pcTelemetry ? pcTelemetry.memory.percent : null}
                specText={
                  pcTelemetry
                    ? `${pcTelemetry.memory.used_gb} GB / ${pcTelemetry.memory.total_gb} GB`
                    : 'Awaiting memory telemetry...'
                }
                statusNote={
                  pcTelemetry
                    ? `${pcTelemetry.memory.available_gb} GB Available`
                    : 'VIRTUAL MEMORY // STANDBY'
                }
                badgeText="LIVE"
              />
            </div>
          </HudFrame>

          <HudFrame tag="SYSTEM ALERTS // LIVE" title="Notifications">
            <ul className="space-y-2.5">
              {notifications.map((note) => (
                <li
                  key={note.id}
                  className={`flex items-start gap-3 rounded-xl border px-3.5 py-2.5 text-xs ${
                    note.level === 'error'
                      ? 'border-rose-500/40 bg-rose-500/10 text-rose-200'
                      : note.level === 'warn'
                        ? 'border-amber-500/35 bg-amber-500/10 text-amber-200'
                        : 'border-cyan-500/20 bg-slate-950/65 text-slate-200'
                  }`}
                >
                  {note.level === 'error' ? (
                    <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  ) : (
                    <Bell className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" />
                  )}
                  <div className="min-w-0">
                    <p className="font-mono font-semibold">{note.title}</p>
                    <p className="mt-0.5 text-[11px] opacity-85">{note.detail}</p>
                  </div>
                </li>
              ))}
            </ul>
          </HudFrame>
        </div>

        {/* Center Hero Column: Large Animated Circular AI Core */}
        <div className="xl:col-span-4">
          <HudFrame
            tag="NEURAL REACTOR // MK-II"
            title="Central AI Core"
            alert={assistantState === 'ERROR'}
            className="flex h-full flex-col justify-center"
          >
            <JarvisCore
              state={assistantState}
              onStateChange={onStateChange}
              onToggleMic={onToggleMic}
              wsConnected={wsState === 'connected'}
              audioLevel={audioLevel}
              audioSpectrumRef={audioSpectrumRef}
            />
          </HudFrame>
        </div>

        {/* Right Telemetry Column: Date/Time, Conversation Preview, Recent Activity */}
        <div className="space-y-6 xl:col-span-4">
          <HudFrame tag="CHRONOMETRY // LOCAL & UTC" title="Date & Time">
            <div className="flex items-center justify-between gap-4 rounded-xl border border-cyan-500/20 bg-slate-950/70 p-4">
              <div>
                <p className="font-mono text-3xl font-bold tracking-widest text-cyan-200">
                  {clock.timeText}
                  <span className="ml-1 text-lg text-cyan-400">:{clock.secondsText}</span>
                </p>
                <p className="mt-1 font-mono text-xs tracking-wider text-slate-300">
                  {clock.dayText} · {clock.dateText}
                </p>
              </div>
              <div className="text-right font-mono">
                <Clock className="ml-auto h-5 w-5 text-cyan-400" />
                <p className="mt-2 text-xs text-cyan-300/80">{clock.utcText}</p>
              </div>
            </div>
          </HudFrame>

          <HudFrame
            tag="NEURAL DIALOGUE // PREVIEW"
            title="Conversation Preview"
            rightSlot={
              <button
                type="button"
                onClick={() => onNavigate('conversation')}
                className="inline-flex items-center gap-1 font-mono text-[11px] text-cyan-300 hover:text-cyan-200"
              >
                Open Comms <ArrowRight className="h-3 w-3" />
              </button>
            }
          >
            <div className="space-y-3 rounded-xl border border-cyan-500/20 bg-slate-950/70 p-4">
              <div className="flex items-center justify-between gap-2 font-mono text-xs text-cyan-300">
                <span className="flex items-center gap-2">
                  <MessageSquareText className="h-4 w-4" />
                  <span>
                    {aiConfig
                      ? `${aiConfig.active_provider.toUpperCase()} // ${aiConfig.active_model}`
                      : 'AI Brain Standby'}
                  </span>
                </span>
              </div>

              {voiceError && (
                <p className="font-mono text-[11px] text-rose-300">{voiceError}</p>
              )}

              {lastVoiceResponse ? (
                <div className="space-y-1 text-xs">
                  {lastTranscript && (
                    <p dir="auto" className="truncate text-slate-400">
                      You: {lastTranscript}
                    </p>
                  )}
                  <p dir="auto" className="line-clamp-3 text-slate-200">
                    JARVIS: {lastVoiceResponse}
                  </p>
                </div>
              ) : (
                <p className="text-xs leading-relaxed text-slate-400">
                  {aiConfig
                    ? aiConfig.providers.find((p) => p.provider === aiConfig.active_provider)
                        ?.configured
                      ? 'Primary AI provider configured. Speak via mic or type a fallback prompt below.'
                      : `Primary provider (${aiConfig.active_provider}) needs credentials in .env, or fallback will try configured providers.`
                    : 'Connecting to JARVIS AI Brain service...'}
                </p>
              )}

              <form onSubmit={handleQuickSubmit} className="flex gap-2 pt-1">
                <input
                  type="text"
                  value={quickPrompt}
                  onChange={(e) => setQuickPrompt(e.target.value)}
                  placeholder="Text fallback / voice command..."
                  className="flex-1 rounded-lg border border-cyan-500/25 bg-slate-900/90 px-3 py-1.5 text-xs text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-400"
                />
                <button
                  type="submit"
                  disabled={!quickPrompt.trim()}
                  aria-label="Send Quick Voice Prompt"
                  className="inline-flex items-center gap-1 rounded-lg bg-cyan-400 px-3 py-1.5 font-mono text-[11px] font-semibold text-slate-950 transition hover:bg-cyan-300 disabled:opacity-40"
                >
                  <Send className="h-3.5 w-3.5" />
                </button>
              </form>
            </div>
          </HudFrame>

          <HudFrame
            tag="SQLITE TELEMETRY // RECENT"
            title="Recent Activity"
            rightSlot={
              <button
                type="button"
                onClick={() => onNavigate('logs')}
                className="inline-flex items-center gap-1 font-mono text-[11px] text-cyan-300 hover:text-cyan-200"
              >
                All Logs <ArrowRight className="h-3 w-3" />
              </button>
            }
          >
            {events.length === 0 ? (
              <p className="font-mono text-xs text-slate-500">No recent SQLite activity recorded.</p>
            ) : (
              <ul className="space-y-2">
                {events.slice(0, 4).map((evt) => (
                  <li
                    key={evt.id}
                    className="flex items-start gap-2.5 rounded-xl border border-cyan-500/15 bg-slate-950/65 px-3 py-2 text-xs"
                  >
                    <Activity className="mt-0.5 h-3.5 w-3.5 shrink-0 text-cyan-400" />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2 font-mono text-[10px] text-slate-400">
                        <span className="truncate text-cyan-300">{evt.event_type}</span>
                        <span>{new Date(evt.created_at).toLocaleTimeString()}</span>
                      </div>
                      <p className="mt-0.5 truncate text-slate-200">{evt.message}</p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </HudFrame>
        </div>
      </div>
    </div>
  );
}
