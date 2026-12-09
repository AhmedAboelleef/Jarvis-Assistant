import { useCallback, useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { HudSidebar } from './components/hud/HudSidebar';
import { TopTelemetryBar } from './components/hud/TopTelemetryBar';
import { ActivityLogsSection } from './components/sections/ActivityLogsSection';
import { AutomationSection } from './components/sections/AutomationSection';
import { ConversationSection } from './components/sections/ConversationSection';
import { MainDashboardSection } from './components/sections/MainDashboardSection';
import { MemorySection } from './components/sections/MemorySection';
import { MobileCompanionSection } from './components/sections/MobileCompanionSection';
import { SettingsSection } from './components/sections/SettingsSection';
import { SystemMonitoringSection } from './components/sections/SystemMonitoringSection';
import { VoiceSettingsSection } from './components/sections/VoiceSettingsSection';
import { WebIntelligenceSection } from './components/sections/WebIntelligenceSection';
import { WhatsAppSection } from './components/sections/WhatsAppSection';
import { dispatchLocalHudNotification } from './platform/mobileBridge';
import { useClock } from './hooks/useClock';
import { useVoiceEngine } from './hooks/useVoiceEngine';
import { useWebSocket } from './hooks/useWebSocket';
import { apiClient, ApiClientError } from './services/apiClient';
import type {
  AIConfigResponse,
  AIUsageSummary,
  HealthResponse,
  MemorySettings,
  PCAgentStatusResponse,
  PCTelemetryResponse,
  SystemEvent,
  SystemInfoResponse,
  VoiceSettings,
} from './types/api';
import {
  HUD_SECTIONS,
  type AssistantState,
  type HudPreferences,
  type NavSectionId,
} from './types/hud';

export function App() {
  const [activeSection, setActiveSection] = useState<NavSectionId>('dashboard');
  const [assistantState, setAssistantState] = useState<AssistantState>('IDLE');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [preferences, setPreferences] = useState<HudPreferences>({
    scanlines: true,
    ambientGrid: true,
    highGlow: true,
  });

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [systemInfo, setSystemInfo] = useState<SystemInfoResponse | null>(null);
  const [events, setEvents] = useState<SystemEvent[]>([]);
  const [aiConfig, setAiConfig] = useState<AIConfigResponse | null>(null);
  const [usageSummary, setUsageSummary] = useState<AIUsageSummary | null>(null);
  const [memorySettings, setMemorySettings] = useState<MemorySettings | null>(null);
  const [voiceSettings, setVoiceSettings] = useState<VoiceSettings | null>(null);
  const [pcTelemetry, setPcTelemetry] = useState<PCTelemetryResponse | null>(null);
  const [pcStatus, setPcStatus] = useState<PCAgentStatusResponse | null>(null);
  const [deferredInstallPrompt, setDeferredInstallPrompt] = useState<{
    prompt: () => Promise<void>;
    userChoice: Promise<{ outcome: string }>;
  } | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [submittingEvent, setSubmittingEvent] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const clock = useClock();

  const handleIncomingSystemEvent = useCallback((incoming: SystemEvent) => {
    setEvents((prev) => {
      if (prev.some((item) => item.id === incoming.id)) {
        return prev;
      }
      return [incoming, ...prev.slice(0, 19)];
    });
    if (
      incoming.event_type.startsWith('pc.') ||
      incoming.event_type.startsWith('whatsapp.') ||
      incoming.event_type.startsWith('mobile.')
    ) {
      void dispatchLocalHudNotification(`JARVIS // ${incoming.source.toUpperCase()}`, incoming.message);
    }
  }, []);

  const {
    connectionState,
    clientId,
    activeClients,
    logs,
    sendPing,
    sendBroadcast,
    reconnect,
    disconnect,
  } = useWebSocket({
    onSystemEvent: handleIncomingSystemEvent,
  });

  const loadUsage = useCallback(async () => {
    try {
      const usageRes = await apiClient.getAIUsage(20);
      setUsageSummary(usageRes);
    } catch {
      // Ignore usage fetch failures when backend is unavailable
    }
  }, []);

  const loadPcAgent = useCallback(async () => {
    try {
      const [teleRes, statusRes] = await Promise.all([
        apiClient.getPCTelemetry(true, 15),
        apiClient.getPCStatus(),
      ]);
      setPcTelemetry(teleRes);
      setPcStatus(statusRes);
    } catch {
      // Non-fatal if PC telemetry is temporarily unavailable
    }
  }, []);

  const loadDiagnostics = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [healthRes, infoRes, eventsRes, aiCfgRes, usageRes, memSettingsRes, voiceCfgRes] =
        await Promise.all([
          apiClient.getHealth(),
          apiClient.getSystemInfo(),
          apiClient.listEvents(20),
          apiClient.getAIConfig(),
          apiClient.getAIUsage(20),
          apiClient.getMemorySettings(),
          apiClient.getVoiceSettings(),
        ]);
      setHealth(healthRes);
      setSystemInfo(infoRes);
      setEvents(eventsRes);
      setAiConfig(aiCfgRes);
      setUsageSummary(usageRes);
      setMemorySettings(memSettingsRes);
      setVoiceSettings(voiceCfgRes);
      void loadPcAgent();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setError(`${err.code}: ${err.message}`);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError('Unable to reach JARVIS backend');
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDiagnostics();
  }, [loadDiagnostics]);

  useEffect(() => {
    const handler = (e: Event) => {
      e.preventDefault();
      setDeferredInstallPrompt(
        e as unknown as { prompt: () => Promise<void>; userChoice: Promise<{ outcome: string }> }
      );
    };
    window.addEventListener('beforeinstallprompt', handler);
    return () => window.removeEventListener('beforeinstallprompt', handler);
  }, []);

  const handleTriggerInstallPwa = useCallback(async () => {
    if (!deferredInstallPrompt) return;
    await deferredInstallPrompt.prompt();
    await deferredInstallPrompt.userChoice;
    setDeferredInstallPrompt(null);
  }, [deferredInstallPrompt]);

  useEffect(() => {
    if (activeSection !== 'dashboard' && activeSection !== 'monitoring') {
      return;
    }
    const timer = window.setInterval(() => {
      void loadPcAgent();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [activeSection, loadPcAgent]);

  const handleCreateEvent = useCallback(async (message: string) => {
    setSubmittingEvent(true);
    setError(null);
    try {
      const created = await apiClient.createEvent({
        event_type: 'ui.diagnostic',
        source: 'frontend',
        message,
      });
      setEvents((prev) => {
        if (prev.some((item) => item.id === created.id)) {
          return prev;
        }
        return [created, ...prev.slice(0, 19)];
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create event');
    } finally {
      setSubmittingEvent(false);
    }
  }, []);

  const voiceEngine = useVoiceEngine({
    voiceSettings,
    assistantState,
    onStateChange: setAssistantState,
    onConversationTurn: () => void loadUsage(),
  });

  // Global Spacebar Push-to-Talk shortcut when not typing in form fields
  useEffect(() => {
    if (voiceSettings?.input_mode !== 'push_to_talk') return;

    const isInputFocused = (target: EventTarget | null) => {
      if (!(target instanceof HTMLElement)) return false;
      const tag = target.tagName;
      return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
    };

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.code === 'Space' && !e.repeat && !isInputFocused(e.target)) {
        e.preventDefault();
        void voiceEngine.startRecording();
      }
    };
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.code === 'Space' && voiceEngine.isRecording && !isInputFocused(e.target)) {
        e.preventDefault();
        voiceEngine.stopRecording();
      }
    };

    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('keyup', onKeyUp);
    };
  }, [voiceEngine, voiceSettings?.input_mode]);

  const handleToggleMic = useCallback(() => {
    voiceEngine.toggleMic();
  }, [voiceEngine]);

  const activeMeta =
    HUD_SECTIONS.find((section) => section.id === activeSection) ?? HUD_SECTIONS[0];

  return (
    <div className="hud-backdrop relative min-h-screen text-slate-100">
      {/* Holographic Ambient Grid & Scanlines */}
      {preferences.ambientGrid && (
        <div aria-hidden="true" className="hud-grid pointer-events-none fixed inset-0 z-0" />
      )}
      {preferences.scanlines && (
        <div
          aria-hidden="true"
          className="hud-scanlines pointer-events-none fixed inset-0 z-0 opacity-60"
        />
      )}
      {preferences.highGlow && (
        <div
          aria-hidden="true"
          className="pointer-events-none fixed left-1/2 top-24 z-0 h-96 w-96 -translate-x-1/2 rounded-full bg-cyan-500/10 blur-3xl"
        />
      )}

      <div className="relative z-10 flex min-h-screen flex-col">
        <TopTelemetryBar
          clock={clock}
          assistantState={assistantState}
          backendHealthy={health?.status === 'healthy' && error === null}
          wsState={connectionState}
          onOpenMobileMenu={() => setMobileMenuOpen(true)}
        />

        <div className="flex flex-1 flex-col lg:flex-row">
          <HudSidebar
            activeSection={activeSection}
            onSelectSection={setActiveSection}
            mobileOpen={mobileMenuOpen}
            onCloseMobile={() => setMobileMenuOpen(false)}
          />

          <main className="flex-1 px-4 py-6 pb-24 sm:px-6 lg:px-8 lg:pb-8">
            <div className="mx-auto max-w-7xl">
              {/* Section Header Bar */}
              <div className="mb-6 flex flex-wrap items-end justify-between gap-3 border-b border-cyan-500/15 pb-4">
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-[0.28em] text-cyan-400">
                    MODULE {activeMeta.code} // ACTIVE
                  </p>
                  <h2 className="mt-1 text-xl font-bold tracking-wide text-white sm:text-2xl">
                    {activeMeta.label}
                  </h2>
                  <p className="mt-0.5 text-xs text-slate-400">{activeMeta.subtitle}</p>
                </div>

                <span className="rounded-lg border border-cyan-500/25 bg-slate-950/75 px-3 py-1.5 font-mono text-[11px] text-cyan-300">
                  SYS // PHASE 11 WEB INTEL
                </span>
              </div>

              <AnimatePresence mode="wait">
                <motion.div
                  key={activeSection}
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  transition={{ duration: 0.2 }}
                >
                  {activeSection === 'dashboard' && (
                    <MainDashboardSection
                      assistantState={assistantState}
                      onStateChange={setAssistantState}
                      onToggleMic={handleToggleMic}
                      clock={clock}
                      health={health}
                      backendError={error}
                      wsState={connectionState}
                      events={events}
                      aiConfig={aiConfig}
                      isSpeaking={voiceEngine.isSpeaking}
                      audioLevel={voiceEngine.audioLevel}
                      audioSpectrumRef={voiceEngine.audioSpectrumRef}
                      lastTranscript={voiceEngine.lastTranscript}
                      lastVoiceResponse={voiceEngine.lastResponse}
                      voiceError={voiceEngine.voiceError}
                      onStopSpeaking={voiceEngine.stopSpeaking}
                      onSendFallbackText={voiceEngine.sendFallbackText}
                      onNavigate={setActiveSection}
                      pcTelemetry={pcTelemetry}
                    />
                  )}

                  {activeSection === 'conversation' && (
                    <ConversationSection
                      assistantState={assistantState}
                      onStateChange={setAssistantState}
                      aiConfig={aiConfig}
                      onNavigate={setActiveSection}
                      onUsageChanged={() => void loadUsage()}
                      isRecording={voiceEngine.isRecording}
                      isSpeaking={voiceEngine.isSpeaking}
                      onToggleMic={handleToggleMic}
                      onStopSpeaking={voiceEngine.stopSpeaking}
                    />
                  )}

                  {activeSection === 'monitoring' && (
                    <SystemMonitoringSection
                      health={health}
                      systemInfo={systemInfo}
                      loading={loading}
                      error={error}
                      onRefresh={() => void loadDiagnostics()}
                      wsState={connectionState}
                      clientId={clientId}
                      activeClients={activeClients}
                      wsLogs={logs}
                      onPing={sendPing}
                      onBroadcast={sendBroadcast}
                      onReconnect={reconnect}
                      onDisconnect={disconnect}
                      pcTelemetry={pcTelemetry}
                      onRefreshTelemetry={() => void loadPcAgent()}
                    />
                  )}

                  {activeSection === 'memory' && (
                    <MemorySection
                      memorySettings={memorySettings}
                      onMemorySettingsUpdated={setMemorySettings}
                    />
                  )}

                  {activeSection === 'whatsapp' && <WhatsAppSection />}

                  {activeSection === 'voice' && (
                    <VoiceSettingsSection
                      assistantState={assistantState}
                      onStateChange={setAssistantState}
                      voiceSettings={voiceSettings}
                      onVoiceSettingsUpdated={setVoiceSettings}
                      isRecording={voiceEngine.isRecording}
                      isSpeaking={voiceEngine.isSpeaking}
                      vadMonitoring={voiceEngine.vadMonitoring}
                      audioLevel={voiceEngine.audioLevel}
                      lastTranscript={voiceEngine.lastTranscript}
                      lastResponse={voiceEngine.lastResponse}
                      voiceError={voiceEngine.voiceError}
                      onStartRecording={voiceEngine.startRecording}
                      onStopRecording={voiceEngine.stopRecording}
                      onStopSpeaking={voiceEngine.stopSpeaking}
                      onPlayBase64Audio={voiceEngine.playBase64Audio}
                      onToggleVad={voiceEngine.toggleVadMonitoring}
                      onSendFallbackText={voiceEngine.sendFallbackText}
                    />
                  )}

                  {activeSection === 'automation' && (
                    <AutomationSection
                      pcStatus={pcStatus}
                      onStatusChanged={() => void loadPcAgent()}
                    />
                  )}

                  {activeSection === 'web' && <WebIntelligenceSection />}

                  {activeSection === 'logs' && (
                    <ActivityLogsSection
                      events={events}
                      submittingEvent={submittingEvent}
                      onCreateEvent={handleCreateEvent}
                      wsState={connectionState}
                      clientId={clientId}
                      activeClients={activeClients}
                      wsLogs={logs}
                      onPing={sendPing}
                      onBroadcast={sendBroadcast}
                      onReconnect={reconnect}
                      onDisconnect={disconnect}
                    />
                  )}

                  {activeSection === 'mobile' && (
                    <MobileCompanionSection
                      onNavigate={setActiveSection}
                      onPairedChanged={() => void loadPcAgent()}
                      canInstallPwa={deferredInstallPrompt !== null}
                      onTriggerInstallPwa={handleTriggerInstallPwa}
                    />
                  )}

                  {activeSection === 'settings' && (
                    <SettingsSection
                      preferences={preferences}
                      onUpdatePreferences={setPreferences}
                      systemInfo={systemInfo}
                      aiConfig={aiConfig}
                      onAiConfigUpdated={setAiConfig}
                      usageSummary={usageSummary}
                      onRefreshUsage={() => void loadUsage()}
                      memorySettings={memorySettings}
                      onMemorySettingsUpdated={setMemorySettings}
                    />
                  )}
                </motion.div>
              </AnimatePresence>
            </div>
          </main>
        </div>

        {/* Mobile Bottom Thumb Dock (Android PWA & Small Viewports) */}
        <nav
          aria-label="Mobile Quick Navigation"
          className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-cyan-500/25 bg-slate-950/95 px-2 py-1.5 backdrop-blur-xl lg:hidden"
        >
          {(
            [
              ['dashboard', 'Core'],
              ['conversation', 'Chat'],
              ['monitoring', 'Monitor'],
              ['automation', 'Control'],
              ['mobile', 'Pair'],
            ] as const
          ).map(([id, label]) => {
            const active = activeSection === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setActiveSection(id)}
                className={`rounded-xl py-2 font-mono text-[11px] transition ${
                  active
                    ? 'bg-cyan-500/20 font-semibold text-cyan-200'
                    : 'text-slate-400 hover:text-cyan-200'
                }`}
              >
                {label}
              </button>
            );
          })}
        </nav>
      </div>
    </div>
  );
}

export default App;
