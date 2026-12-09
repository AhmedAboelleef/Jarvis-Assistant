import { useEffect, useState } from 'react';
import {
  Activity,
  CheckCircle2,
  Cpu,
  KeyRound,
  RefreshCw,
  ShieldCheck,
  Sliders,
  XCircle,
} from 'lucide-react';
import { apiClient } from '../../services/apiClient';
import type {
  AIConfigResponse,
  AIProviderId,
  AIProviderStatus,
  AIUsageSummary,
  MemorySettings,
  SystemInfoResponse,
} from '../../types/api';
import type { HudPreferences } from '../../types/hud';
import { HudFrame } from '../hud/HudFrame';

interface SettingsSectionProps {
  preferences: HudPreferences;
  onUpdatePreferences: (next: HudPreferences) => void;
  systemInfo: SystemInfoResponse | null;
  aiConfig: AIConfigResponse | null;
  onAiConfigUpdated: (next: AIConfigResponse) => void;
  usageSummary: AIUsageSummary | null;
  onRefreshUsage: () => void;
  memorySettings: MemorySettings | null;
  onMemorySettingsUpdated: (next: MemorySettings) => void;
}

const ALL_PROVIDERS: AIProviderId[] = ['gemini', 'groq', 'openrouter', 'ollama'];

export function SettingsSection({
  preferences,
  onUpdatePreferences,
  systemInfo,
  aiConfig,
  onAiConfigUpdated,
  usageSummary,
  onRefreshUsage,
  memorySettings,
  onMemorySettingsUpdated,
}: SettingsSectionProps) {
  const [selectedProvider, setSelectedProvider] = useState<AIProviderId>(
    aiConfig?.active_provider ?? 'gemini'
  );
  const [selectedModel, setSelectedModel] = useState<string>(aiConfig?.active_model ?? '');
  const [fallbackEnabled, setFallbackEnabled] = useState<boolean>(
    aiConfig?.fallback_enabled ?? true
  );
  const [fallbackOrder, setFallbackOrder] = useState<AIProviderId[]>(
    aiConfig?.fallback_providers ?? ['groq', 'openrouter', 'ollama']
  );
  const [temperature, setTemperature] = useState<number>(aiConfig?.temperature ?? 0.7);
  const [timeoutSeconds, setTimeoutSeconds] = useState<number>(aiConfig?.timeout_seconds ?? 30);
  const [maxRetries, setMaxRetries] = useState<number>(aiConfig?.max_retries ?? 2);

  const [saving, setSaving] = useState(false);
  const [saveNotice, setSaveNotice] = useState<string | null>(null);
  const [validationMap, setValidationMap] = useState<Record<string, AIProviderStatus>>({});
  const [validatingProvider, setValidatingProvider] = useState<string | null>(null);

  useEffect(() => {
    if (!aiConfig) return;
    setSelectedProvider(aiConfig.active_provider);
    setSelectedModel(aiConfig.active_model);
    setFallbackEnabled(aiConfig.fallback_enabled);
    setFallbackOrder(aiConfig.fallback_providers);
    setTemperature(aiConfig.temperature);
    setTimeoutSeconds(aiConfig.timeout_seconds);
    setMaxRetries(aiConfig.max_retries);
  }, [aiConfig]);

  const handleProviderChange = (providerId: AIProviderId) => {
    setSelectedProvider(providerId);
    const validated = validationMap[providerId];
    const staticInfo = aiConfig?.providers.find((p) => p.provider === providerId);
    const nextDefault = validated?.default_model || staticInfo?.default_model || '';
    if (nextDefault) {
      setSelectedModel(nextDefault);
    }
  };

  const toggleFallbackProvider = (pid: AIProviderId) => {
    setFallbackOrder((prev) =>
      prev.includes(pid) ? prev.filter((item) => item !== pid) : [...prev, pid]
    );
  };

  const handleSaveAiSettings = async () => {
    setSaving(true);
    setSaveNotice(null);
    try {
      const updated = await apiClient.updateAIConfig({
        active_provider: selectedProvider,
        active_model: selectedModel,
        fallback_enabled: fallbackEnabled,
        fallback_providers: fallbackOrder,
        temperature,
        timeout_seconds: timeoutSeconds,
        max_retries: maxRetries,
      });
      onAiConfigUpdated(updated);
      setSaveNotice('AI configuration saved to SQLite.');
    } catch (err) {
      setSaveNotice(err instanceof Error ? err.message : 'Failed to save AI settings');
    } finally {
      setSaving(false);
    }
  };

  const handleValidateProvider = async (providerId: AIProviderId) => {
    setValidatingProvider(providerId);
    try {
      const result = await apiClient.validateAIProvider(providerId);
      setValidationMap((prev) => ({ ...prev, [providerId]: result }));
      if (result.provider === selectedProvider && result.models && result.models.length > 0) {
        if (!result.models.includes(selectedModel)) {
          setSelectedModel(result.default_model || result.models[0]);
        }
      }
    } catch (err) {
      setValidationMap((prev) => ({
        ...prev,
        [providerId]: {
          provider: providerId,
          configured: false,
          valid: false,
          status: 'error',
          message: err instanceof Error ? err.message : 'Validation request failed',
          default_model: '',
          required_env_vars: [],
        },
      }));
    } finally {
      setValidatingProvider(null);
    }
  };

  const togglePref = (key: keyof HudPreferences) => {
    onUpdatePreferences({
      ...preferences,
      [key]: !preferences[key],
    });
  };

  const discoveredModels =
    validationMap[selectedProvider]?.models ??
    (selectedModel ? [selectedModel] : []);

  return (
    <div className="space-y-6">
      {/* AI Brain Configuration + Provider Validation */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="lg:col-span-6">
          <HudFrame tag="AI BRAIN // PROVIDER & MODEL" title="AI Engine Settings">
            <div className="space-y-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="block rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
                  <span className="font-mono text-[11px] text-cyan-300">Active Provider</span>
                  <select
                    aria-label="Active AI Provider"
                    value={selectedProvider}
                    onChange={(e) => handleProviderChange(e.target.value as AIProviderId)}
                    className="mt-2 w-full rounded-lg border border-cyan-500/25 bg-slate-900 px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-cyan-400"
                  >
                    <option value="gemini">Google Gemini</option>
                    <option value="groq">Groq</option>
                    <option value="openrouter">OpenRouter</option>
                    <option value="ollama">Ollama (Local)</option>
                  </select>
                </label>

                <label className="block rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
                  <span className="font-mono text-[11px] text-cyan-300">Active Model</span>
                  <input
                    aria-label="Active AI Model"
                    type="text"
                    list="jarvis-discovered-models"
                    value={selectedModel}
                    onChange={(e) => setSelectedModel(e.target.value)}
                    placeholder="Enter or pick model ID..."
                    className="mt-2 w-full rounded-lg border border-cyan-500/25 bg-slate-900 px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-cyan-400"
                  />
                  <datalist id="jarvis-discovered-models">
                    {discoveredModels.map((modelId) => (
                      <option key={modelId} value={modelId} />
                    ))}
                  </datalist>
                </label>
              </div>

              <div className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-semibold text-slate-100">
                    Automatic Provider Fallback
                  </span>
                  <button
                    type="button"
                    role="switch"
                    aria-label="Automatic Provider Fallback"
                    aria-checked={fallbackEnabled}
                    onClick={() => setFallbackEnabled((v) => !v)}
                    className={`rounded-full border px-3 py-1 font-mono text-[10px] font-semibold transition ${
                      fallbackEnabled
                        ? 'border-cyan-400 bg-cyan-500/20 text-cyan-200'
                        : 'border-slate-700 bg-slate-900 text-slate-400'
                    }`}
                  >
                    {fallbackEnabled ? 'ENABLED' : 'DISABLED'}
                  </button>
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  {ALL_PROVIDERS.filter((pid) => pid !== selectedProvider).map((pid) => {
                    const included = fallbackOrder.includes(pid);
                    return (
                      <button
                        key={pid}
                        type="button"
                        onClick={() => toggleFallbackProvider(pid)}
                        className={`rounded-lg border px-2.5 py-1 font-mono text-[10px] uppercase transition ${
                          included
                            ? 'border-cyan-400/60 bg-cyan-500/15 text-cyan-200'
                            : 'border-slate-700 bg-slate-900 text-slate-500'
                        }`}
                      >
                        {pid}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid grid-cols-3 gap-3">
                <label className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3">
                  <span className="font-mono text-[10px] text-slate-400">Temperature</span>
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    max="2"
                    value={temperature}
                    onChange={(e) => setTemperature(Number(e.target.value))}
                    className="mt-1 w-full rounded border border-cyan-500/25 bg-slate-900 px-2 py-1 font-mono text-xs text-slate-100"
                  />
                </label>
                <label className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3">
                  <span className="font-mono text-[10px] text-slate-400">Timeout (s)</span>
                  <input
                    type="number"
                    min="3"
                    max="180"
                    value={timeoutSeconds}
                    onChange={(e) => setTimeoutSeconds(Number(e.target.value))}
                    className="mt-1 w-full rounded border border-cyan-500/25 bg-slate-900 px-2 py-1 font-mono text-xs text-slate-100"
                  />
                </label>
                <label className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3">
                  <span className="font-mono text-[10px] text-slate-400">Retries</span>
                  <input
                    type="number"
                    min="0"
                    max="5"
                    value={maxRetries}
                    onChange={(e) => setMaxRetries(Number(e.target.value))}
                    className="mt-1 w-full rounded border border-cyan-500/25 bg-slate-900 px-2 py-1 font-mono text-xs text-slate-100"
                  />
                </label>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3">
                <button
                  type="button"
                  onClick={() => void handleSaveAiSettings()}
                  disabled={saving}
                  className="inline-flex items-center gap-2 rounded-xl bg-cyan-400 px-4 py-2 font-mono text-xs font-semibold text-slate-950 transition hover:bg-cyan-300 disabled:opacity-50"
                >
                  <Cpu className="h-4 w-4" />
                  {saving ? 'Saving...' : 'Save AI Settings'}
                </button>
                {saveNotice && (
                  <span className="font-mono text-xs text-cyan-300">{saveNotice}</span>
                )}
              </div>
            </div>
          </HudFrame>
        </div>

        {/* Provider Credential Status & Live Validation */}
        <div className="lg:col-span-6">
          <HudFrame tag="CREDENTIALS // LIVE VALIDATION" title="AI Provider Status">
            <div className="space-y-3">
              {(aiConfig?.providers ?? []).map((prov) => {
                const live = validationMap[prov.provider];
                const displayStatus = live ?? prov;
                const isReady = live ? live.valid : prov.configured;
                return (
                  <div
                    key={prov.provider}
                    className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        {isReady ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                        ) : (
                          <XCircle className="h-4 w-4 text-amber-400" />
                        )}
                        <span className="font-mono text-xs font-semibold uppercase text-slate-100">
                          {prov.display_name ?? prov.provider}
                        </span>
                        <span className="rounded border border-cyan-500/20 bg-slate-900 px-2 py-0.5 font-mono text-[10px] text-cyan-300">
                          {displayStatus.status}
                        </span>
                      </div>

                      <button
                        type="button"
                        onClick={() => void handleValidateProvider(prov.provider)}
                        disabled={validatingProvider === prov.provider}
                        className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-1 font-mono text-[10px] text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50"
                      >
                        <RefreshCw
                          className={`h-3 w-3 ${
                            validatingProvider === prov.provider ? 'animate-spin' : ''
                          }`}
                        />
                        Validate
                      </button>
                    </div>
                    <p className="mt-1.5 text-xs text-slate-400">{displayStatus.message}</p>
                    <p className="mt-1 flex items-center gap-1 font-mono text-[10px] text-slate-500">
                      <KeyRound className="h-3 w-3" />
                      Env: {prov.required_env_vars.join(', ')}
                    </p>
                  </div>
                );
              })}
            </div>
          </HudFrame>
        </div>
      </div>

      {/* Token Usage + HUD Preferences + Runtime Info */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="lg:col-span-4">
          <HudFrame
            tag="TELEMETRY // TOKENS"
            title="AI Usage Tracking"
            rightSlot={
              <button
                type="button"
                onClick={onRefreshUsage}
                className="font-mono text-[11px] text-cyan-300 hover:text-cyan-200"
              >
                Refresh
              </button>
            }
          >
            <dl className="grid grid-cols-2 gap-3 font-mono text-xs">
              <div className="rounded-xl border border-cyan-500/15 bg-slate-950/70 p-3">
                <dt className="text-[10px] text-slate-400">Requests</dt>
                <dd className="mt-1 text-base font-bold text-cyan-200">
                  {usageSummary?.total_requests ?? 0}
                </dd>
              </div>
              <div className="rounded-xl border border-cyan-500/15 bg-slate-950/70 p-3">
                <dt className="text-[10px] text-slate-400">Total Tokens</dt>
                <dd className="mt-1 text-base font-bold text-cyan-200">
                  {usageSummary?.total_tokens ?? 0}
                </dd>
              </div>
              <div className="rounded-xl border border-cyan-500/15 bg-slate-950/70 p-3">
                <dt className="text-[10px] text-slate-400">Prompt</dt>
                <dd className="mt-1 text-sm font-semibold text-slate-200">
                  {usageSummary?.total_prompt_tokens ?? 0}
                </dd>
              </div>
              <div className="rounded-xl border border-cyan-500/15 bg-slate-950/70 p-3">
                <dt className="text-[10px] text-slate-400">Completion</dt>
                <dd className="mt-1 text-sm font-semibold text-slate-200">
                  {usageSummary?.total_completion_tokens ?? 0}
                </dd>
              </div>
            </dl>
            {usageSummary && usageSummary.by_provider.length > 0 && (
              <ul className="mt-3 space-y-1.5 font-mono text-[11px]">
                {usageSummary.by_provider.map((row) => (
                  <li
                    key={row.provider}
                    className="flex items-center justify-between rounded-lg border border-cyan-500/15 bg-slate-950/60 px-3 py-1.5"
                  >
                    <span className="flex items-center gap-1.5 uppercase text-cyan-300">
                      <Activity className="h-3 w-3" />
                      {row.provider}
                    </span>
                    <span className="text-slate-300">
                      {row.requests} req · {row.total_tokens} tok
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </HudFrame>
        </div>

        <div className="lg:col-span-4">
          <HudFrame tag="VISUAL SHELL // PREFERENCES" title="HUD Interface Settings">
            <div className="space-y-3">
              {(
                [
                  {
                    key: 'scanlines',
                    label: 'Holographic Scanline Overlay',
                    desc: 'Subtle horizontal scanline texture across the HUD backdrop',
                  },
                  {
                    key: 'ambientGrid',
                    label: 'Technical Coordinate Grid',
                    desc: 'Background cyan spatial alignment matrix',
                  },
                  {
                    key: 'highGlow',
                    label: 'Enhanced Reactor Luminance',
                    desc: 'Boosts outer holographic aura around active telemetry',
                  },
                ] as const
              ).map((item) => {
                const enabled = preferences[item.key];
                return (
                  <div
                    key={item.key}
                    className="flex items-center justify-between gap-4 rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5"
                  >
                    <div>
                      <p className="font-mono text-xs font-semibold text-slate-100">{item.label}</p>
                      <p className="mt-0.5 text-[11px] text-slate-400">{item.desc}</p>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={enabled}
                      onClick={() => togglePref(item.key)}
                      className={`shrink-0 rounded-full border px-3 py-1 font-mono text-[10px] font-semibold transition ${
                        enabled
                          ? 'border-cyan-400 bg-cyan-500/20 text-cyan-200'
                          : 'border-slate-700 bg-slate-900 text-slate-400'
                      }`}
                    >
                      {enabled ? 'ON' : 'OFF'}
                    </button>
                  </div>
                );
              })}
            </div>
          </HudFrame>
        </div>

        <div className="lg:col-span-4">
          <HudFrame tag="RUNTIME & SECURITY // ENV" title="Environment & Security">
            <div className="space-y-3">
              <div className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-4">
                <div className="flex items-center gap-2 font-mono text-xs font-semibold text-cyan-200">
                  <Sliders className="h-4 w-4 text-cyan-400" />
                  Runtime Configuration
                </div>
                <dl className="mt-3 grid grid-cols-2 gap-2 font-mono text-xs">
                  <dt className="text-slate-400">App Name</dt>
                  <dd className="text-right text-slate-200">{systemInfo?.app_name ?? 'JARVIS'}</dd>
                  <dt className="text-slate-400">Environment</dt>
                  <dd className="text-right text-cyan-300">{systemInfo?.environment ?? 'unknown'}</dd>
                  <dt className="text-slate-400">Python</dt>
                  <dd className="text-right text-slate-200">{systemInfo?.python_version ?? '—'}</dd>
                  <dt className="text-slate-400">Platform</dt>
                  <dd className="text-right text-slate-200">{systemInfo?.platform ?? '—'}</dd>
                </dl>
              </div>

              <div className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-4">
                <div className="flex items-center gap-2 font-mono text-xs font-semibold text-cyan-200">
                  <ShieldCheck className="h-4 w-4 text-emerald-400" />
                  Secrets Hygiene
                </div>
                <p className="mt-2 text-xs text-slate-400">
                  Provider API keys are read strictly on the backend from{' '}
                  <code className="text-cyan-300">.env</code> and are never exposed to the browser.
                </p>
              </div>

              <div className="flex items-center justify-between gap-3 rounded-xl border border-cyan-500/20 bg-slate-950/70 p-4">
                <div>
                  <p className="font-mono text-xs font-semibold text-cyan-200">
                    Long-Term Memory Injection
                  </p>
                  <p className="mt-0.5 text-[11px] text-slate-400">
                    Retrieve preferences, approved facts &amp; project context before AI responses
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-label="Settings Long-Term Memory Toggle"
                  aria-checked={memorySettings?.memory_enabled ?? true}
                  onClick={() => {
                    void apiClient
                      .updateMemorySettings({
                        memory_enabled: !(memorySettings?.memory_enabled ?? true),
                      })
                      .then(onMemorySettingsUpdated);
                  }}
                  className={`shrink-0 rounded-full border px-3 py-1 font-mono text-[10px] font-semibold transition ${
                    (memorySettings?.memory_enabled ?? true)
                      ? 'border-cyan-400 bg-cyan-500/20 text-cyan-200'
                      : 'border-rose-500/50 bg-rose-500/15 text-rose-200'
                  }`}
                >
                  {(memorySettings?.memory_enabled ?? true) ? 'ENABLED' : 'DISABLED'}
                </button>
              </div>
            </div>
          </HudFrame>
        </div>
      </div>
    </div>
  );
}
