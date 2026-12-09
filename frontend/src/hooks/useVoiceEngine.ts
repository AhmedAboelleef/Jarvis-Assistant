import { useCallback, useEffect, useRef, useState } from 'react';
import { apiClient, ApiClientError } from '../services/apiClient';
import type { VoiceConverseResponse, VoiceSettings } from '../types/api';
import type { AssistantState } from '../types/hud';

interface SpeechRecognitionAlternativeLike {
  transcript: string;
}

interface SpeechRecognitionResultLike {
  0: SpeechRecognitionAlternativeLike;
}

interface SpeechRecognitionEventLike {
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: { error?: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

function getSpeechRecognitionCtor(): SpeechRecognitionCtor | null {
  const win = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return win.SpeechRecognition ?? win.webkitSpeechRecognition ?? null;
}

interface UseVoiceEngineOptions {
  voiceSettings: VoiceSettings | null;
  assistantState: AssistantState;
  onStateChange: (next: AssistantState) => void;
  conversationId?: string | null;
  onConversationTurn?: (result: VoiceConverseResponse) => void;
}

const SPECTRUM_BANDS = 32;

function extractSpectrumBands(bins: Uint8Array, out: number[]): number {
  let total = 0;
  const step = Math.max(1, Math.floor(bins.length / SPECTRUM_BANDS));
  for (let i = 0; i < SPECTRUM_BANDS; i++) {
    let bandSum = 0;
    const start = i * step;
    const end = Math.min(bins.length, start + step);
    for (let j = start; j < end; j++) {
      bandSum += bins[j];
    }
    const avg = end > start ? bandSum / (end - start) : 0;
    out[i] = Math.min(1, avg / 210);
    total += avg;
  }
  const overall = bins.length > 0 ? total / bins.length : 0;
  return Math.min(100, Math.round((overall / 140) * 100));
}

export function useVoiceEngine({
  voiceSettings,
  assistantState,
  onStateChange,
  conversationId,
  onConversationTurn,
}: UseVoiceEngineOptions) {
  const [isRecording, setIsRecording] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [vadMonitoring, setVadMonitoring] = useState(false);
  const [audioLevel, setAudioLevel] = useState(0);
  const [playbackLevel, setPlaybackLevel] = useState(0);
  const [lastTranscript, setLastTranscript] = useState<string>('');
  const [lastResponse, setLastResponse] = useState<string>('');
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(
    conversationId ?? null
  );

  const audioSpectrumRef = useRef<number[]>(new Array(SPECTRUM_BANDS).fill(0));
  const lastUiLevelPushRef = useRef<number>(0);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const playbackCtxRef = useRef<AudioContext | null>(null);
  const playbackRafRef = useRef<number | null>(null);
  const rafRef = useRef<number | null>(null);
  const audioPlayerRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const requestAbortRef = useRef<AbortController | null>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const isSpeakingRef = useRef(false);
  const isRecordingRef = useRef(false);
  const silenceTimerRef = useRef<number | null>(null);

  useEffect(() => {
    if (conversationId !== undefined) {
      setActiveConversationId(conversationId);
    }
  }, [conversationId]);

  useEffect(() => {
    isSpeakingRef.current = isSpeaking;
  }, [isSpeaking]);

  useEffect(() => {
    isRecordingRef.current = isRecording;
  }, [isRecording]);

  const stopPlaybackAnalyser = useCallback(() => {
    if (playbackRafRef.current !== null) {
      cancelAnimationFrame(playbackRafRef.current);
      playbackRafRef.current = null;
    }
    if (playbackCtxRef.current) {
      void playbackCtxRef.current.close();
      playbackCtxRef.current = null;
    }
    audioSpectrumRef.current.fill(0);
    setPlaybackLevel(0);
  }, []);

  const stopSpeaking = useCallback(() => {
    requestAbortRef.current?.abort();
    requestAbortRef.current = null;
    stopPlaybackAnalyser();

    if (audioPlayerRef.current) {
      audioPlayerRef.current.pause();
      audioPlayerRef.current.src = '';
      audioPlayerRef.current = null;
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    setIsSpeaking(false);
    isSpeakingRef.current = false;
    if (!isRecordingRef.current) {
      onStateChange('IDLE');
    }
  }, [onStateChange, stopPlaybackAnalyser]);

  const playBase64Audio = useCallback(
    async (audioBase64: string, mimeType = 'audio/wav') => {
      stopPlaybackAnalyser();
      if (audioPlayerRef.current) {
        audioPlayerRef.current.pause();
        audioPlayerRef.current.src = '';
      }
      if (audioUrlRef.current) {
        URL.revokeObjectURL(audioUrlRef.current);
      }

      const byteChars = atob(audioBase64);
      const byteNums = new Uint8Array(byteChars.length);
      for (let i = 0; i < byteChars.length; i++) {
        byteNums[i] = byteChars.charCodeAt(i);
      }
      const blob = new Blob([byteNums], { type: mimeType });
      const url = URL.createObjectURL(blob);
      audioUrlRef.current = url;

      const audio = new Audio(url);
      audio.volume = voiceSettings?.volume ?? 0.9;
      audioPlayerRef.current = audio;

      setIsSpeaking(true);
      isSpeakingRef.current = true;
      onStateChange('SPEAKING');

      // Attach Web Audio AnalyserNode for real-time core & waveform synchronization
      if (typeof AudioContext !== 'undefined') {
        try {
          const ctx = new AudioContext();
          playbackCtxRef.current = ctx;
          const src = ctx.createMediaElementSource(audio);
          const analyser = ctx.createAnalyser();
          analyser.fftSize = 128;
          src.connect(analyser);
          analyser.connect(ctx.destination);
          const bins = new Uint8Array(analyser.frequencyBinCount);

          const pump = (now: number) => {
            if (!isSpeakingRef.current || !playbackCtxRef.current) return;
            analyser.getByteFrequencyData(bins);
            const nextLevel = extractSpectrumBands(bins, audioSpectrumRef.current);
            if (now - lastUiLevelPushRef.current >= 66) {
              lastUiLevelPushRef.current = now;
              setPlaybackLevel(nextLevel);
            }
            playbackRafRef.current = requestAnimationFrame(pump);
          };
          playbackRafRef.current = requestAnimationFrame(pump);
        } catch {
          // Graceful fallback if AudioContext media source is unavailable
        }
      }

      audio.onended = () => {
        stopPlaybackAnalyser();
        setIsSpeaking(false);
        isSpeakingRef.current = false;
        if (audioUrlRef.current) {
          URL.revokeObjectURL(audioUrlRef.current);
          audioUrlRef.current = null;
        }
        onStateChange('IDLE');
      };
      audio.onerror = () => {
        stopPlaybackAnalyser();
        setIsSpeaking(false);
        isSpeakingRef.current = false;
        onStateChange('IDLE');
      };

      try {
        await audio.play();
      } catch {
        stopPlaybackAnalyser();
        setIsSpeaking(false);
        isSpeakingRef.current = false;
        onStateChange('IDLE');
      }
    },
    [onStateChange, stopPlaybackAnalyser, voiceSettings?.volume]
  );

  const playResponseAudio = useCallback(
    async (result: VoiceConverseResponse) => {
      const volume = voiceSettings?.volume ?? 0.9;
      const speed = voiceSettings?.speech_speed ?? 0.95;

      // Browser SpeechSynthesis fallback when audio_base64 absent or browser_tts chosen
      if (!result.audio_base64) {
        if (
          typeof window !== 'undefined' &&
          'speechSynthesis' in window &&
          result.response_text.trim()
        ) {
          setIsSpeaking(true);
          isSpeakingRef.current = true;
          onStateChange('SPEAKING');
          const utter = new SpeechSynthesisUtterance(result.response_text);
          utter.volume = volume;
          utter.rate = speed;
          const voices = window.speechSynthesis.getVoices();
          const hasArabic = /[\u0600-\u06FF]/.test(result.response_text);
          const preferred = voices.find((v) =>
            hasArabic ? v.lang.toLowerCase().startsWith('ar') : v.lang.toLowerCase().includes('en-gb')
          );
          if (preferred) utter.voice = preferred;
          utter.onend = () => {
            setIsSpeaking(false);
            isSpeakingRef.current = false;
            onStateChange('IDLE');
          };
          utter.onerror = () => {
            setIsSpeaking(false);
            isSpeakingRef.current = false;
            onStateChange('IDLE');
          };
          window.speechSynthesis.speak(utter);
        } else {
          onStateChange('IDLE');
        }
        return;
      }

      await playBase64Audio(result.audio_base64, result.audio_mime_type ?? 'audio/wav');
    },
    [onStateChange, playBase64Audio, voiceSettings?.speech_speed, voiceSettings?.volume]
  );

  const handleTurnResult = useCallback(
    async (result: VoiceConverseResponse) => {
      setLastTranscript(result.transcript);
      setLastResponse(result.response_text);
      setActiveConversationId(result.conversation_id);
      if (result.tts_error) {
        setVoiceError(`TTS notice: ${result.tts_error}`);
      }
      onConversationTurn?.(result);
      await playResponseAudio(result);
    },
    [onConversationTurn, playResponseAudio]
  );

  const sendFallbackText = useCallback(
    async (text: string, sttEngine = 'text_fallback') => {
      const trimmed = text.trim();
      if (!trimmed) return;

      if (voiceSettings?.interruptible !== false && isSpeakingRef.current) {
        stopSpeaking();
      }

      setVoiceError(null);
      setLastTranscript(trimmed);
      onStateChange('THINKING');

      const controller = new AbortController();
      requestAbortRef.current = controller;

      try {
        const result = await apiClient.converseVoiceText(
          trimmed,
          activeConversationId,
          sttEngine,
          controller.signal
        );
        await handleTurnResult(result);
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          const msg =
            err instanceof ApiClientError
              ? err.message
              : err instanceof Error
                ? err.message
                : 'Voice conversation failed';
          setVoiceError(msg);
          onStateChange('ERROR');
        }
      } finally {
        requestAbortRef.current = null;
      }
    },
    [
      activeConversationId,
      handleTurnResult,
      onStateChange,
      stopSpeaking,
      voiceSettings?.interruptible,
    ]
  );

  const submitRecordedBlob = useCallback(
    async (blob: Blob) => {
      if (blob.size < 200) {
        onStateChange('IDLE');
        return;
      }
      onStateChange('THINKING');
      setVoiceError(null);
      const controller = new AbortController();
      requestAbortRef.current = controller;
      try {
        const result = await apiClient.converseVoiceAudio(
          blob,
          activeConversationId,
          voiceSettings?.language,
          controller.signal
        );
        await handleTurnResult(result);
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          const msg =
            err instanceof ApiClientError
              ? err.message
              : err instanceof Error
                ? err.message
                : 'Voice transcription or AI call failed';
          setVoiceError(msg);
          onStateChange('ERROR');
        }
      } finally {
        requestAbortRef.current = null;
      }
    },
    [activeConversationId, handleTurnResult, onStateChange, voiceSettings?.language]
  );

  const micAnalyserCtxRef = useRef<AudioContext | null>(null);
  const micAnalyserRafRef = useRef<number | null>(null);

  const stopMicAnalyser = useCallback(() => {
    if (micAnalyserRafRef.current !== null) {
      cancelAnimationFrame(micAnalyserRafRef.current);
      micAnalyserRafRef.current = null;
    }
    if (micAnalyserCtxRef.current) {
      void micAnalyserCtxRef.current.close();
      micAnalyserCtxRef.current = null;
    }
    if (!isSpeakingRef.current) {
      audioSpectrumRef.current.fill(0);
    }
  }, []);

  const startMicAnalyser = useCallback((stream: MediaStream) => {
    stopMicAnalyser();
    if (typeof AudioContext === 'undefined') return;
    try {
      const ctx = new AudioContext();
      micAnalyserCtxRef.current = ctx;
      const src = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 128;
      src.connect(analyser);
      const bins = new Uint8Array(analyser.frequencyBinCount);

      const pumpMic = (now: number) => {
        if (!isRecordingRef.current || !micAnalyserCtxRef.current) return;
        analyser.getByteFrequencyData(bins);
        const nextLevel = extractSpectrumBands(bins, audioSpectrumRef.current);
        if (now - lastUiLevelPushRef.current >= 66) {
          lastUiLevelPushRef.current = now;
          setAudioLevel(nextLevel);
        }
        micAnalyserRafRef.current = requestAnimationFrame(pumpMic);
      };
      micAnalyserRafRef.current = requestAnimationFrame(pumpMic);
    } catch {
      // Graceful fallback when AudioContext cannot attach to stream
    }
  }, [stopMicAnalyser]);

  const stopRecording = useCallback(() => {
    if (recognitionRef.current) {
      try {
        recognitionRef.current.stop();
      } catch {
        // Ignore stop errors
      }
      recognitionRef.current = null;
    }

    stopMicAnalyser();
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop();
    }
    setIsRecording(false);
    isRecordingRef.current = false;
    setAudioLevel(0);
  }, [stopMicAnalyser]);

  const cleanupStreams = useCallback(() => {
    stopMicAnalyser();
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (silenceTimerRef.current !== null) {
      window.clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
    mediaStreamRef.current?.getTracks().forEach((t) => t.stop());
    mediaStreamRef.current = null;
    if (audioCtxRef.current) {
      void audioCtxRef.current.close();
      audioCtxRef.current = null;
    }
    setVadMonitoring(false);
    setAudioLevel(0);
  }, [stopMicAnalyser]);

  const startRecording = useCallback(async () => {
    if (voiceSettings?.interruptible !== false && isSpeakingRef.current) {
      stopSpeaking();
    }

    setVoiceError(null);

    // Optional Browser SpeechRecognition mode
    if (voiceSettings?.stt_engine === 'browser_speech') {
      const Ctor = getSpeechRecognitionCtor();
      if (!Ctor) {
        setVoiceError(
          'Browser SpeechRecognition is unavailable in this browser. Use text fallback or select Groq/Whisper STT.'
        );
        onStateChange('ERROR');
        return;
      }
      const rec = new Ctor();
      const lang = voiceSettings.language;
      rec.lang = lang === 'ar-EG' ? 'ar-EG' : lang === 'ar' ? 'ar-SA' : 'en-GB';
      rec.interimResults = false;
      rec.maxAlternatives = 1;
      recognitionRef.current = rec;
      setIsRecording(true);
      isRecordingRef.current = true;
      onStateChange('LISTENING');

      rec.onresult = (ev) => {
        const transcript = ev.results[0]?.[0]?.transcript ?? '';
        setIsRecording(false);
        isRecordingRef.current = false;
        if (transcript.trim()) {
          void sendFallbackText(transcript, 'browser_speech');
        } else {
          onStateChange('IDLE');
        }
      };
      rec.onerror = (ev) => {
        setIsRecording(false);
        isRecordingRef.current = false;
        setVoiceError(`Browser speech error: ${ev.error ?? 'unknown'}`);
        onStateChange('ERROR');
      };
      rec.onend = () => {
        setIsRecording(false);
        isRecordingRef.current = false;
      };
      rec.start();
      return;
    }

    if (
      typeof navigator === 'undefined' ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === 'undefined'
    ) {
      setVoiceError('Microphone capture is unavailable in this environment. Use fallback text input.');
      onStateChange('ERROR');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;
      chunksRef.current = [];

      const recorder = new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };

      recorder.onstop = () => {
        stopMicAnalyser();
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' });
        chunksRef.current = [];
        if (!vadMonitoring) {
          stream.getTracks().forEach((t) => t.stop());
          mediaStreamRef.current = null;
        }
        void submitRecordedBlob(blob);
      };

      recorder.start();
      setIsRecording(true);
      isRecordingRef.current = true;
      startMicAnalyser(stream);
      onStateChange('LISTENING');
    } catch (err) {
      setVoiceError(
        err instanceof Error
          ? `Microphone permission denied or unavailable: ${err.message}`
          : 'Microphone unavailable. Use fallback text input.'
      );
      onStateChange('ERROR');
    }
  }, [
    onStateChange,
    sendFallbackText,
    stopSpeaking,
    submitRecordedBlob,
    vadMonitoring,
    voiceSettings?.interruptible,
    voiceSettings?.language,
    voiceSettings?.stt_engine,
  ]);

  // Voice Activity Detection (VAD) continuous monitoring loop
  const toggleVadMonitoring = useCallback(async () => {
    if (vadMonitoring) {
      stopRecording();
      cleanupStreams();
      onStateChange('IDLE');
      return;
    }

    if (
      typeof navigator === 'undefined' ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof AudioContext === 'undefined'
    ) {
      setVoiceError('Web Audio VAD is unavailable in this environment. Use Push-to-Talk or text fallback.');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;

      const ctx = new AudioContext();
      audioCtxRef.current = ctx;
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);

      const dataArray = new Uint8Array(analyser.frequencyBinCount);
      const freqArray = new Uint8Array(analyser.frequencyBinCount);
      setVadMonitoring(true);
      setVoiceError(null);

      const monitor = (now: number) => {
        if (!audioCtxRef.current) return;
        analyser.getByteTimeDomainData(dataArray);
        analyser.getByteFrequencyData(freqArray);
        extractSpectrumBands(freqArray, audioSpectrumRef.current);

        let sumSq = 0;
        for (let i = 0; i < dataArray.length; i++) {
          const centered = (dataArray[i] - 128) / 128;
          sumSq += centered * centered;
        }
        const rms = Math.sqrt(sumSq / dataArray.length) * 100;
        if (now - lastUiLevelPushRef.current >= 66) {
          lastUiLevelPushRef.current = now;
          setAudioLevel(Math.min(100, Math.round(rms * 3)));
        }

        const sens = voiceSettings?.vad_sensitivity ?? 0.35;
        const threshold = (1 - sens) * 28 + 3;

        if (rms >= threshold) {
          if (silenceTimerRef.current !== null) {
            window.clearTimeout(silenceTimerRef.current);
            silenceTimerRef.current = null;
          }
          if (isSpeakingRef.current && voiceSettings?.interruptible !== false) {
            stopSpeaking();
          }
          if (!isRecordingRef.current && typeof MediaRecorder !== 'undefined') {
            chunksRef.current = [];
            const recorder = new MediaRecorder(stream);
            mediaRecorderRef.current = recorder;
            recorder.ondataavailable = (ev) => {
              if (ev.data.size > 0) chunksRef.current.push(ev.data);
            };
            recorder.onstop = () => {
              const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' });
              chunksRef.current = [];
              void submitRecordedBlob(blob);
            };
            recorder.start();
            setIsRecording(true);
            isRecordingRef.current = true;
            onStateChange('LISTENING');
          }
        } else if (isRecordingRef.current && silenceTimerRef.current === null) {
          silenceTimerRef.current = window.setTimeout(() => {
            silenceTimerRef.current = null;
            if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
              mediaRecorderRef.current.stop();
              setIsRecording(false);
              isRecordingRef.current = false;
            }
          }, 1100);
        }

        rafRef.current = requestAnimationFrame(monitor);
      };

      rafRef.current = requestAnimationFrame(monitor);
    } catch (err) {
      setVoiceError(
        err instanceof Error ? `VAD microphone access failed: ${err.message}` : 'VAD failed'
      );
    }
  }, [
    cleanupStreams,
    onStateChange,
    stopRecording,
    stopSpeaking,
    submitRecordedBlob,
    vadMonitoring,
    voiceSettings?.interruptible,
    voiceSettings?.vad_sensitivity,
  ]);

  // Toggle mic button cleanly for click-to-talk / interrupt
  const toggleMic = useCallback(() => {
    if (assistantState === 'SPEAKING' && isSpeakingRef.current) {
      stopSpeaking();
      return;
    }
    if (isRecordingRef.current) {
      stopRecording();
    } else {
      void startRecording();
    }
  }, [assistantState, startRecording, stopRecording, stopSpeaking]);

  useEffect(() => {
    return () => {
      stopSpeaking();
      cleanupStreams();
    };
  }, [cleanupStreams, stopSpeaking]);

  return {
    isRecording,
    isSpeaking,
    vadMonitoring,
    audioLevel: isSpeaking ? playbackLevel : audioLevel,
    playbackLevel,
    audioSpectrumRef,
    lastTranscript,
    lastResponse,
    voiceError,
    activeConversationId,
    startRecording,
    stopRecording,
    stopSpeaking,
    toggleMic,
    toggleVadMonitoring,
    sendFallbackText,
    playBase64Audio,
    playResponseAudio,
  };
}
