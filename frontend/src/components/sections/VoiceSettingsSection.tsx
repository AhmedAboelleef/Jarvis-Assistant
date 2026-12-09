import { FormEvent, useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import {
  CheckCircle2,
  Cloud,
  Cpu,
  KeyRound,
  Mic,
  Play,
  Radio,
  Save,
  Send,
  Sliders,
  Sparkles,
  Square,
  VolumeX,
  XCircle,
} from 'lucide-react';
import { apiClient, ApiClientError } from '../../services/apiClient';
import type {
  CompareVoicesResponse,
  STTEngineId,
  TTSEngineId,
  VoiceCatalogOption,
  VoiceProfileId,
  VoiceSettings,
} from '../../types/api';
import type { AssistantState } from '../../types/hud';
import { HudFrame } from '../hud/HudFrame';

interface VoiceSettingsSectionProps {
  assistantState: AssistantState;
  onStateChange: (state: AssistantState) => void;
  voiceSettings: VoiceSettings | null;
  onVoiceSettingsUpdated: (next: VoiceSettings) => void;
  isRecording: boolean;
  isSpeaking: boolean;
  vadMonitoring: boolean;
  audioLevel: number;
  lastTranscript: string;
  lastResponse: string;
  voiceError: string | null;
  onStartRecording: () => Promise<void>;
  onStopRecording: () => void;
  onStopSpeaking: () => void;
  onPlayBase64Audio: (audioBase64: string, mimeType?: string) => Promise<void>;
  onToggleVad: () => Promise<void>;
  onSendFallbackText: (text: string) => Promise<void>;
}

const DEFAULT_AUDITION_SAMPLE = 'Good evening, sir. All systems are operating normally.';

export function VoiceSettingsSection({
  assistantState,
  voiceSettings,
  onVoiceSettingsUpdated,
  isRecording,
  isSpeaking,
  vadMonitoring,
  audioLevel,
  lastTranscript,
  lastResponse,
  voiceError,
  onStartRecording,
  onStopRecording,
  onStopSpeaking,
  onPlayBase64Audio,
  onToggleVad,
  onSendFallbackText,
}: VoiceSettingsSectionProps) {
  const [sttEngine, setSttEngine] = useState<STTEngineId>(
    voiceSettings?.stt_engine ?? 'faster_whisper'
  );
  const [ttsEngine, setTtsEngine] = useState<TTSEngineId>(
    voiceSettings?.tts_engine ?? 'kokoro'
  );
  const [voiceId, setVoiceId] = useState<string>(voiceSettings?.voice_id ?? 'bm_george');
  const [voiceProfile, setVoiceProfile] = useState<VoiceProfileId>(
    voiceSettings?.voice_profile ?? 'jarvis_british_male'
  );
  const [language, setLanguage] = useState<string>(voiceSettings?.language ?? 'auto');
  const [speed, setSpeed] = useState<number>(voiceSettings?.speech_speed ?? 0.95);
  const [pitchSemitones, setPitchSemitones] = useState<number>(
    voiceSettings?.pitch_semitones ?? -0.5
  );
  const [volume, setVolume] = useState<number>(voiceSettings?.volume ?? 0.9);
  const [eqEnabled, setEqEnabled] = useState<boolean>(voiceSettings?.eq_enabled ?? true);
  const [inputMode, setInputMode] = useState<'push_to_talk' | 'vad'>(
    voiceSettings?.input_mode ?? 'push_to_talk'
  );
  const [vadSensitivity, setVadSensitivity] = useState<number>(
    voiceSettings?.vad_sensitivity ?? 0.35
  );
  const [interruptible, setInterruptible] = useState<boolean>(
    voiceSettings?.interruptible ?? true
  );

  const [sampleText, setSampleText] = useState<string>(
    voiceSettings?.audition_sample_text ?? DEFAULT_AUDITION_SAMPLE
  );
  const [providerFilter, setProviderFilter] = useState<string>('all');
  const [previewingKey, setPreviewingKey] = useState<string | null>(null);
  const [studioNotice, setStudioNotice] = useState<string | null>(null);
  const [studioError, setStudioError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const [comparing, setComparing] = useState(false);
  const [comparison, setComparison] = useState<CompareVoicesResponse | null>(null);

  const [fallbackText, setFallbackText] = useState('');

  useEffect(() => {
    if (!voiceSettings) return;
    setSttEngine(voiceSettings.stt_engine);
    setTtsEngine(voiceSettings.tts_engine);
    setVoiceId(voiceSettings.voice_id);
    setVoiceProfile(voiceSettings.voice_profile);
    setLanguage(voiceSettings.language);
    setSpeed(voiceSettings.speech_speed);
    setPitchSemitones(voiceSettings.pitch_semitones);
    setVolume(voiceSettings.volume);
    setEqEnabled(voiceSettings.eq_enabled);
    setInputMode(voiceSettings.input_mode);
    setVadSensitivity(voiceSettings.vad_sensitivity);
    setInterruptible(voiceSettings.interruptible);
    if (voiceSettings.audition_sample_text) {
      setSampleText(voiceSettings.audition_sample_text);
    }
  }, [voiceSettings]);

  const catalog: VoiceCatalogOption[] = voiceSettings?.catalog ?? [];
  const filteredCatalog = catalog.filter(
    (item) => providerFilter === 'all' || item.engine === providerFilter
  );

  const handleSelectVoice = (option: VoiceCatalogOption) => {
    setTtsEngine(option.engine);
    setVoiceId(option.voice_id);
    setStudioError(null);
    setStudioNotice(`Selected ${option.display_name} (${option.engine}). Audition or save as JARVIS voice.`);
  };

  const handleAuditionVoice = async (engine: TTSEngineId, targetVoiceId: string) => {
    setStudioError(null);
    setStudioNotice(null);

    if (engine === 'browser_tts') {
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(sampleText);
        utter.volume = volume;
        utter.rate = speed;
        window.speechSynthesis.speak(utter);
        setStudioNotice('Playing preview via Browser SpeechSynthesis.');
      }
      return;
    }

    const key = `${engine}:${targetVoiceId}`;
    setPreviewingKey(key);
    try {
      const res = await apiClient.auditionVoice({
        engine,
        voice_id: targetVoiceId,
        text: sampleText,
        speed,
        pitch_semitones: pitchSemitones,
        eq_enabled: eqEnabled,
      });
      setStudioNotice(
        `Previewed ${res.voice_id} (${res.engine}) · ${res.duration_seconds ?? '?'}s · ${res.latency_ms ?? '?'}ms${res.dsp_applied ? ' · DSP Normalized' : ''}`
      );
      await onPlayBase64Audio(res.audio_base64, res.mime_type);
    } catch (err) {
      setStudioError(
        err instanceof ApiClientError
          ? err.message
          : err instanceof Error
            ? err.message
            : 'Voice preview failed'
      );
    } finally {
      setPreviewingKey(null);
    }
  };

  const handleSaveSettings = async () => {
    setSaving(true);
    setStudioNotice(null);
    setStudioError(null);
    try {
      const updated = await apiClient.updateVoiceSettings({
        stt_engine: sttEngine,
        tts_engine: ttsEngine,
        voice_id: voiceId,
        voice_profile: voiceProfile,
        language,
        speech_speed: speed,
        pitch_semitones: pitchSemitones,
        volume,
        eq_enabled: eqEnabled,
        input_mode: inputMode,
        vad_sensitivity: vadSensitivity,
        interruptible,
      });
      onVoiceSettingsUpdated(updated);
      setStudioNotice(`Saved permanent JARVIS voice: ${updated.voice_id} (${updated.tts_engine}).`);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : 'Failed to save voice settings');
    } finally {
      setSaving(false);
    }
  };

  const handleRun5SentenceComparison = async () => {
    setComparing(true);
    setStudioError(null);
    try {
      const res = await apiClient.compareVoices({
        candidates: [
          { engine: 'kokoro', voice_id: 'bm_george' },
          { engine: 'kokoro', voice_id: 'bm_lewis' },
          { engine: 'kokoro', voice_id: 'bf_emma' },
          { engine: 'kokoro', voice_id: 'bf_isabella' },
        ],
        speed,
        pitch_semitones: pitchSemitones,
        eq_enabled: eqEnabled,
      });
      setComparison(res);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : 'Comparison benchmark failed');
    } finally {
      setComparing(false);
    }
  };

  const handleFallbackSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const trimmed = fallbackText.trim();
    if (!trimmed) return;
    setFallbackText('');
    await onSendFallbackText(trimmed);
  };

  const activeEngineStatus = voiceSettings?.engines.tts.find((e) => e.engine === ttsEngine);
  const isWaveActive =
    isRecording || isSpeaking || assistantState === 'LISTENING' || assistantState === 'SPEAKING';

  return (
    <div className="space-y-6">
      {/* 1. Dedicated Voice Audition Studio */}
      <HudFrame
        tag="VOICE AUDITION STUDIO // LOCAL & PREMIUM NEURAL TTS"
        title="Voice Audition Studio"
        rightSlot={
          <div className="flex flex-wrap items-center gap-2">
            {isSpeaking && (
              <button
                type="button"
                onClick={onStopSpeaking}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-400/60 bg-rose-500/20 px-3 py-1.5 font-mono text-xs font-semibold text-rose-200 hover:bg-rose-500/30"
              >
                <Square className="h-3.5 w-3.5" />
                Stop Preview
              </button>
            )}
            <button
              type="button"
              onClick={() => void handleSaveSettings()}
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-400 px-3.5 py-1.5 font-mono text-xs font-semibold text-slate-950 transition hover:bg-cyan-300 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {saving ? 'Saving...' : 'Save Selected Voice'}
            </button>
          </div>
        }
      >
        <div className="space-y-5">
          {/* Unified Sample Text + Provider Filter */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <label className="block">
                <span className="font-mono text-[11px] uppercase tracking-wider text-cyan-300">
                  Unified Audition Sample Text (used for every voice preview)
                </span>
                <input
                  type="text"
                  aria-label="Unified Audition Sample Text"
                  value={sampleText}
                  onChange={(e) => setSampleText(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-cyan-500/25 bg-slate-950/85 px-3.5 py-2 text-xs text-slate-100 outline-none focus:border-cyan-400"
                />
              </label>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {(voiceSettings?.benchmark_sentences ?? [DEFAULT_AUDITION_SAMPLE]).map((sent, i) => (
                  <button
                    key={sent}
                    type="button"
                    onClick={() => setSampleText(sent)}
                    className={`rounded-md border px-2 py-0.5 font-mono text-[10px] transition ${
                      sampleText === sent
                        ? 'border-cyan-400 bg-cyan-500/20 text-cyan-200'
                        : 'border-cyan-500/20 bg-slate-950/60 text-slate-400 hover:text-cyan-200'
                    }`}
                  >
                    Sample {i + 1}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:col-span-5">
              <label className="block rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3">
                <span className="font-mono text-[11px] text-cyan-300">Voice Provider</span>
                <select
                  aria-label="TTS Engine"
                  value={ttsEngine}
                  onChange={(e) => {
                    const nextEng = e.target.value as TTSEngineId;
                    setTtsEngine(nextEng);
                    const first = catalog.find((c) => c.engine === nextEng);
                    if (first) setVoiceId(first.voice_id);
                  }}
                  className="mt-1.5 w-full rounded-lg border border-cyan-500/25 bg-slate-900 px-2.5 py-1.5 font-mono text-xs text-slate-100 outline-none focus:border-cyan-400"
                >
                  <option value="kokoro">Kokoro TTS (Local Cinematic)</option>
                  <option value="elevenlabs">ElevenLabs API (Premium)</option>
                  <option value="google_tts">Google Cloud TTS (SSML)</option>
                  <option value="edge_tts">Edge Neural TTS</option>
                  <option value="openai_tts">OpenAI Cloud TTS</option>
                  <option value="piper">Piper TTS (Lightweight Fallback)</option>
                  <option value="browser_tts">Browser SpeechSynthesis</option>
                </select>
              </label>

              <label className="block rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3">
                <span className="font-mono text-[11px] text-cyan-300">Filter Voice List</span>
                <select
                  aria-label="Filter Voice Provider"
                  value={providerFilter}
                  onChange={(e) => setProviderFilter(e.target.value)}
                  className="mt-1.5 w-full rounded-lg border border-cyan-500/25 bg-slate-900 px-2.5 py-1.5 font-mono text-xs text-slate-100 outline-none focus:border-cyan-400"
                >
                  <option value="all">All Providers ({catalog.length})</option>
                  <option value="kokoro">Kokoro (Local)</option>
                  <option value="edge_tts">Edge Neural</option>
                  <option value="elevenlabs">ElevenLabs (API)</option>
                  <option value="google_tts">Google Cloud (API)</option>
                  <option value="openai_tts">OpenAI (API)</option>
                  <option value="piper">Piper (Fallback)</option>
                </select>
              </label>
            </div>
          </div>

          {/* Speed, Pitch, Volume & Studio EQ Controls */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
              <div className="flex items-center justify-between font-mono text-xs">
                <span className="text-slate-200">Speech Speed</span>
                <span className="text-cyan-300">{speed.toFixed(2)}x</span>
              </div>
              <input
                aria-label="Speech Speed"
                type="range"
                min={0.6}
                max={1.5}
                step={0.05}
                value={speed}
                onChange={(e) => setSpeed(Number(e.target.value))}
                className="mt-2.5 w-full accent-cyan-400"
              />
            </div>

            <div className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
              <div className="flex items-center justify-between font-mono text-xs">
                <span className="text-slate-200">
                  Pitch{' '}
                  <span className="text-[10px] text-slate-400">
                    ({activeEngineStatus?.supports_pitch ? 'Supported' : 'Provider Fixed'})
                  </span>
                </span>
                <span className="text-cyan-300">{pitchSemitones.toFixed(1)} st</span>
              </div>
              <input
                aria-label="Voice Pitch"
                type="range"
                min={-4}
                max={4}
                step={0.5}
                value={pitchSemitones}
                onChange={(e) => setPitchSemitones(Number(e.target.value))}
                className="mt-2.5 w-full accent-cyan-400"
              />
            </div>

            <div className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
              <div className="flex items-center justify-between font-mono text-xs">
                <span className="text-slate-200">Output Volume</span>
                <span className="text-cyan-300">{Math.round(volume * 100)}%</span>
              </div>
              <input
                aria-label="Voice Volume"
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={volume}
                onChange={(e) => setVolume(Number(e.target.value))}
                className="mt-2.5 w-full accent-cyan-400"
              />
            </div>

            <div className="flex items-center justify-between rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
              <div>
                <span className="flex items-center gap-1.5 font-mono text-xs text-slate-200">
                  <Sliders className="h-3.5 w-3.5 text-cyan-400" />
                  Warm Studio EQ
                </span>
                <p className="mt-0.5 text-[10px] text-slate-400">Subtle DSP normalization</p>
              </div>
              <button
                type="button"
                role="switch"
                aria-label="Warm Studio EQ"
                aria-checked={eqEnabled}
                onClick={() => setEqEnabled((v) => !v)}
                className={`rounded-full border px-3 py-1 font-mono text-[10px] font-semibold transition ${
                  eqEnabled
                    ? 'border-cyan-400 bg-cyan-500/20 text-cyan-200'
                    : 'border-slate-700 bg-slate-900 text-slate-400'
                }`}
              >
                {eqEnabled ? 'ON' : 'OFF'}
              </button>
            </div>
          </div>

          {studioNotice && (
            <div className="rounded-xl border border-cyan-500/35 bg-cyan-500/10 px-4 py-2.5 font-mono text-xs text-cyan-200">
              {studioNotice}
            </div>
          )}
          {studioError && (
            <div
              role="alert"
              className="rounded-xl border border-rose-500/45 bg-rose-500/10 px-4 py-2.5 font-mono text-xs text-rose-200"
            >
              {studioError}
            </div>
          )}

          {/* Available Voice List */}
          <div
            role="list"
            aria-label="Available Voice Catalog"
            className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3"
          >
            {filteredCatalog.map((opt) => {
              const isSelected = opt.engine === ttsEngine && opt.voice_id === voiceId;
              const isPreviewing = previewingKey === `${opt.engine}:${opt.voice_id}`;
              return (
                <div
                  key={`${opt.engine}:${opt.voice_id}`}
                  role="listitem"
                  className={`flex flex-col justify-between rounded-xl border p-3.5 transition ${
                    isSelected
                      ? 'border-cyan-400 bg-cyan-500/12 shadow-hud-cyan'
                      : 'border-cyan-500/20 bg-slate-950/70 hover:border-cyan-500/40'
                  }`}
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <p className="text-xs font-semibold text-slate-100">{opt.display_name}</p>
                        <p className="font-mono text-[10px] text-cyan-300/85">
                          {opt.engine} · {opt.voice_id}
                        </p>
                      </div>
                      <span
                        className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[9px] uppercase ${
                          opt.local
                            ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300'
                            : 'border-sky-500/35 bg-sky-500/10 text-sky-300'
                        }`}
                      >
                        {opt.local ? <Cpu className="h-2.5 w-2.5" /> : <Cloud className="h-2.5 w-2.5" />}
                        {opt.local ? 'Local' : opt.requires_api_key ? 'External API' : 'Cloud'}
                      </span>
                    </div>

                    <p className="mt-2 text-[11px] text-slate-300">
                      {opt.accent} · {opt.gender} · {opt.tone}
                    </p>
                    <p className="mt-1 font-mono text-[10px] text-slate-400">
                      Status:{' '}
                      <span className={opt.available ? 'text-emerald-300' : 'text-amber-300'}>
                        {opt.status}
                      </span>
                    </p>
                  </div>

                  <div className="mt-3 flex items-center justify-between gap-2 border-t border-cyan-500/15 pt-2.5">
                    <button
                      type="button"
                      onClick={() => handleSelectVoice(opt)}
                      className={`rounded-lg border px-2.5 py-1 font-mono text-[10px] font-semibold transition ${
                        isSelected
                          ? 'border-cyan-400 bg-cyan-400 text-slate-950'
                          : 'border-cyan-500/30 text-cyan-200 hover:bg-cyan-500/15'
                      }`}
                    >
                      {isSelected ? 'Selected' : 'Select Voice'}
                    </button>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        aria-label={`Play preview ${opt.voice_id}`}
                        disabled={!opt.available || isPreviewing}
                        onClick={() => void handleAuditionVoice(opt.engine, opt.voice_id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/35 bg-cyan-500/15 px-2.5 py-1 font-mono text-[10px] text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-40"
                      >
                        <Play className="h-3 w-3" />
                        {isPreviewing ? 'Loading...' : 'Preview'}
                      </button>

                      {isSpeaking && (
                        <button
                          type="button"
                          aria-label={`Stop preview ${opt.voice_id}`}
                          onClick={onStopSpeaking}
                          className="inline-flex items-center rounded-lg border border-rose-400/50 bg-rose-500/20 p-1 text-rose-200"
                        >
                          <Square className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </HudFrame>

      {/* 2. Five-Sentence British Voice Benchmark Comparison */}
      <HudFrame
        tag="QUALITY BENCHMARK // 5 TEST SENTENCES"
        title="British Voice Candidate Comparison"
        rightSlot={
          <button
            type="button"
            onClick={() => void handleRun5SentenceComparison()}
            disabled={comparing}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-400/45 bg-cyan-500/15 px-3 py-1.5 font-mono text-xs font-semibold text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {comparing ? 'Generating 20 Clips...' : 'Run 5-Sentence Comparison'}
          </button>
        }
      >
        {!comparison ? (
          <p className="text-xs text-slate-400">
            Generate the same 5 cinematic test sentences across Kokoro British candidates (
            <code className="text-cyan-300">bm_george</code>,{' '}
            <code className="text-cyan-300">bm_lewis</code>,{' '}
            <code className="text-cyan-300">bf_emma</code>,{' '}
            <code className="text-cyan-300">bf_isabella</code>) to compare latency, clarity, and
            rhythm before choosing your permanent JARVIS voice.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {comparison.candidates.map((cand) => (
              <div
                key={`${cand.engine}:${cand.voice_id}`}
                className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-4 text-xs"
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono font-semibold text-cyan-200">
                    {cand.voice_id} ({cand.engine})
                  </span>
                  <span className="font-mono text-[10px] text-slate-400">
                    {cand.avg_latency_ms != null ? `Avg ${cand.avg_latency_ms}ms` : 'Unavailable'}
                  </span>
                </div>
                {cand.error ? (
                  <p className="mt-2 font-mono text-[11px] text-rose-300">{cand.error}</p>
                ) : (
                  <ul className="mt-2.5 space-y-1.5">
                    {cand.samples.map((samp, idx) => (
                      <li
                        key={idx}
                        className="flex items-center justify-between gap-2 rounded-lg border border-cyan-500/15 bg-slate-900/70 px-2.5 py-1.5"
                      >
                        <span className="truncate text-[11px] text-slate-300">
                          {idx + 1}. {samp.sample_text}
                        </span>
                        <button
                          type="button"
                          onClick={() => void onPlayBase64Audio(samp.audio_base64, samp.mime_type)}
                          className="inline-flex shrink-0 items-center gap-1 rounded border border-cyan-500/35 bg-cyan-500/15 px-2 py-0.5 font-mono text-[10px] text-cyan-200"
                        >
                          <Play className="h-2.5 w-2.5" />
                          {samp.duration_seconds ?? '?'}s
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        )}
      </HudFrame>

      {/* 3. Microphone, Speech Recognition (STT) & Interactive Voice Console */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="lg:col-span-6">
          <HudFrame tag="SPEECH RECOGNITION & INPUT // EN / AR / EGYPTIAN" title="STT & Mic Calibration">
            <div className="space-y-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="block rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
                  <span className="font-mono text-xs text-cyan-300">STT Engine</span>
                  <select
                    aria-label="STT Engine"
                    value={sttEngine}
                    onChange={(e) => setSttEngine(e.target.value as STTEngineId)}
                    className="mt-2 w-full rounded-lg border border-cyan-500/25 bg-slate-900 px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-cyan-400"
                  >
                    <option value="faster_whisper">Faster-Whisper (Local)</option>
                    <option value="groq_whisper">Groq Whisper API (EN/AR/EG)</option>
                    <option value="openai_whisper">OpenAI Whisper API</option>
                    <option value="browser_speech">Browser Web Speech API</option>
                  </select>
                </label>

                <label className="block rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
                  <span className="font-mono text-xs text-cyan-300">Language &amp; Dialect</span>
                  <select
                    aria-label="Voice Language"
                    value={language}
                    onChange={(e) => setLanguage(e.target.value)}
                    className="mt-2 w-full rounded-lg border border-cyan-500/25 bg-slate-900 px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-cyan-400"
                  >
                    <option value="auto">Auto (British EN + Arabic + مصري)</option>
                    <option value="en">English (British)</option>
                    <option value="ar-EG">Egyptian Arabic (العامية المصرية)</option>
                    <option value="ar">Modern Standard Arabic (العربية)</option>
                  </select>
                </label>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="flex items-center justify-between rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
                  <span className="font-mono text-xs text-slate-200">Input Mode</span>
                  <div className="flex gap-1.5">
                    {(['push_to_talk', 'vad'] as const).map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        onClick={() => setInputMode(mode)}
                        className={`rounded-lg border px-2.5 py-1 font-mono text-[10px] uppercase transition ${
                          inputMode === mode
                            ? 'border-cyan-400 bg-cyan-500/20 text-cyan-200'
                            : 'border-slate-700 text-slate-400'
                        }`}
                      >
                        {mode === 'push_to_talk' ? 'Push-to-Talk' : 'VAD'}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="flex items-center justify-between rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
                  <span className="font-mono text-xs text-slate-200">Interruptible Speech</span>
                  <button
                    type="button"
                    role="switch"
                    aria-label="Interruptible Speech"
                    aria-checked={interruptible}
                    onClick={() => setInterruptible((v) => !v)}
                    className={`rounded-full border px-3 py-1 font-mono text-[10px] font-semibold transition ${
                      interruptible
                        ? 'border-cyan-400 bg-cyan-500/20 text-cyan-200'
                        : 'border-slate-700 bg-slate-900 text-slate-400'
                    }`}
                  >
                    {interruptible ? 'ENABLED' : 'LOCKED'}
                  </button>
                </div>
              </div>

              <div className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5">
                <div className="flex items-center justify-between font-mono text-xs">
                  <span className="text-slate-200">VAD Sensitivity</span>
                  <span className="text-cyan-300">{Math.round(vadSensitivity * 100)}%</span>
                </div>
                <input
                  aria-label="VAD Sensitivity"
                  type="range"
                  min={0.1}
                  max={0.9}
                  step={0.05}
                  value={vadSensitivity}
                  onChange={(e) => setVadSensitivity(Number(e.target.value))}
                  className="mt-2.5 w-full accent-cyan-400"
                />
              </div>

              {/* Save Voice Settings button */}
              <button
                type="button"
                onClick={() => void handleSaveSettings()}
                disabled={saving}
                className="rounded-xl bg-cyan-400 px-4 py-2 font-mono text-xs font-semibold text-slate-950 transition hover:bg-cyan-300 disabled:opacity-50"
              >
                {saving ? 'Saving...' : 'Save Voice Settings'}
              </button>
            </div>
          </HudFrame>
        </div>

        {/* Live Voice Interaction & Fallback Console */}
        <div className="lg:col-span-6">
          <HudFrame tag="LIVE VOICE LOOP // PTT, VAD & FALLBACK" title="Voice Interaction Console">
            <div className="space-y-4">
              <div className="flex flex-col items-center justify-center rounded-xl border border-cyan-500/20 bg-slate-950/75 p-5">
                <div className="flex h-20 items-end gap-1.5">
                  {Array.from({ length: 16 }).map((_, idx) => {
                    const liveBar =
                      audioLevel > 0
                        ? Math.max(10, Math.min(72, audioLevel * (0.5 + (idx % 4) * 0.2)))
                        : 12 + (idx % 3) * 6;
                    return (
                      <motion.span
                        key={idx}
                        className="w-2 rounded-full bg-gradient-to-t from-sky-500 to-cyan-300"
                        animate={
                          isWaveActive
                            ? {
                                height: [14, 24 + ((idx * 17) % 52), 18],
                                opacity: [0.65, 1, 0.65],
                              }
                            : { height: liveBar, opacity: audioLevel > 0 ? 0.85 : 0.35 }
                        }
                        transition={{
                          duration: isWaveActive ? 0.6 + (idx % 4) * 0.12 : 0.2,
                          repeat: isWaveActive ? Infinity : 0,
                          ease: 'easeInOut',
                        }}
                      />
                    );
                  })}
                </div>

                <div className="mt-5 flex flex-wrap justify-center gap-2">
                  <button
                    type="button"
                    onPointerDown={() => void onStartRecording()}
                    onPointerUp={onStopRecording}
                    onPointerLeave={() => {
                      if (isRecording) onStopRecording();
                    }}
                    className={`inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2 font-mono text-xs font-semibold transition ${
                      isRecording
                        ? 'border-cyan-300 bg-cyan-400/25 text-cyan-100 shadow-hud-strong'
                        : 'border-cyan-400/45 bg-cyan-500/15 text-cyan-200 hover:bg-cyan-500/25'
                    }`}
                  >
                    <Mic className="h-4 w-4" />
                    {isRecording ? 'Release to Send' : 'Hold to Talk'}
                  </button>

                  <button
                    type="button"
                    onClick={() => void onToggleVad()}
                    className={`inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2 font-mono text-xs transition ${
                      vadMonitoring
                        ? 'border-emerald-400/60 bg-emerald-500/15 text-emerald-200'
                        : 'border-slate-700 bg-slate-900 text-slate-300 hover:text-cyan-200'
                    }`}
                  >
                    <Radio className="h-4 w-4" />
                    {vadMonitoring ? 'Stop VAD' : 'Start VAD'}
                  </button>

                  {isSpeaking && (
                    <button
                      type="button"
                      onClick={onStopSpeaking}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-rose-400/60 bg-rose-500/20 px-3.5 py-2 font-mono text-xs font-semibold text-rose-200 hover:bg-rose-500/30"
                    >
                      <VolumeX className="h-4 w-4" />
                      Interrupt Speech
                    </button>
                  )}
                </div>
              </div>

              {voiceError && (
                <div
                  role="alert"
                  className="rounded-xl border border-rose-500/45 bg-rose-500/10 px-3.5 py-2.5 font-mono text-xs text-rose-200"
                >
                  {voiceError}
                </div>
              )}

              {(lastTranscript || lastResponse) && (
                <div className="space-y-2 rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3.5 text-xs">
                  {lastTranscript && (
                    <div>
                      <span className="font-mono text-[10px] uppercase text-cyan-400">
                        Transcript:
                      </span>
                      <p dir="auto" className="mt-0.5 text-slate-200">
                        {lastTranscript}
                      </p>
                    </div>
                  )}
                  {lastResponse && (
                    <div>
                      <span className="font-mono text-[10px] uppercase text-sky-400">
                        JARVIS Spoken Reply:
                      </span>
                      <p dir="auto" className="mt-0.5 text-slate-100">
                        {lastResponse}
                      </p>
                    </div>
                  )}
                </div>
              )}

              <form onSubmit={handleFallbackSubmit} className="flex gap-2">
                <input
                  type="text"
                  value={fallbackText}
                  onChange={(e) => setFallbackText(e.target.value)}
                  placeholder="Fallback text input (AI responds & speaks)..."
                  className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/85 px-3.5 py-2 text-xs text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-400"
                />
                <button
                  type="submit"
                  disabled={!fallbackText.trim()}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-400 px-3.5 py-2 font-mono text-xs font-semibold text-slate-950 transition hover:bg-cyan-300 disabled:opacity-40"
                >
                  <Send className="h-3.5 w-3.5" />
                  Speak
                </button>
              </form>
            </div>
          </HudFrame>
        </div>
      </div>

      {/* 4. API & Local Engine Diagnostics */}
      <HudFrame tag="API CONFIGURATION // ENGINE STATUS" title="Voice Provider Credentials & Readiness">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {['tts', 'stt'].map((kind) => {
            const list =
              kind === 'tts'
                ? voiceSettings?.engines.tts ?? []
                : voiceSettings?.engines.stt ?? [];
            return (
              <div key={kind} className="space-y-2">
                <p className="font-mono text-xs uppercase tracking-wider text-cyan-300">
                  {kind === 'tts' ? 'Text-to-Speech Providers' : 'Speech-to-Text Providers'}
                </p>
                {list.map((eng) => (
                  <div
                    key={eng.engine}
                    className="rounded-xl border border-cyan-500/20 bg-slate-950/70 p-3 text-xs"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-2 font-mono font-semibold text-slate-100">
                        {eng.available ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                        ) : (
                          <XCircle className="h-4 w-4 text-amber-400" />
                        )}
                        {eng.display_name}
                      </span>
                      <span className="rounded border border-cyan-500/20 bg-slate-900 px-2 py-0.5 font-mono text-[10px] text-cyan-300">
                        {eng.local ? 'LOCAL' : 'API'} · {eng.status}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-slate-400">{eng.message}</p>
                    {eng.required_setup.length > 0 && (
                      <p className="mt-1 flex items-center gap-1 font-mono text-[10px] text-slate-500">
                        <KeyRound className="h-3 w-3" />
                        Config: {eng.required_setup.join(', ')}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      </HudFrame>
    </div>
  );
}
