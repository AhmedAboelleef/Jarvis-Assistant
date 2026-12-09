import { type MutableRefObject, useEffect, useRef } from 'react';
import { motion } from 'framer-motion';
import { Mic, MicOff } from 'lucide-react';
import {
  ASSISTANT_STATES,
  STATE_VISUALS,
  type AssistantState,
} from '../../types/hud';

interface JarvisCoreProps {
  state: AssistantState;
  onStateChange: (nextState: AssistantState) => void;
  onToggleMic: () => void;
  wsConnected: boolean;
  audioLevel?: number;
  audioSpectrumRef?: MutableRefObject<number[]>;
  compact?: boolean;
}

const LOGICAL_SIZE = 360;
const BAR_COUNT = 64;

export function JarvisCore({
  state,
  onStateChange,
  onToggleMic,
  wsConnected,
  audioLevel = 0,
  audioSpectrumRef,
  compact = false,
}: JarvisCoreProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const audioLevelRef = useRef<number>(audioLevel);
  const smoothedBarsRef = useRef<Float32Array>(new Float32Array(BAR_COUNT));
  const visual = STATE_VISUALS[state];
  const isListening = state === 'LISTENING';
  const isSpeaking = state === 'SPEAKING';
  const isExecuting = state === 'EXECUTING';
  const isThinking = state === 'THINKING';
  const isError = state === 'ERROR';

  useEffect(() => {
    audioLevelRef.current = audioLevel;
  }, [audioLevel]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    let ctx: CanvasRenderingContext2D | null = null;
    try {
      ctx = canvas.getContext('2d');
    } catch {
      ctx = null;
    }
    if (!ctx) return;

    // Cap DPR at 2 for crisp rendering without excessive GPU fill-rate on 4K displays
    const dpr = typeof window !== 'undefined' ? Math.min(window.devicePixelRatio || 1, 2) : 1;
    canvas.width = LOGICAL_SIZE * dpr;
    canvas.height = LOGICAL_SIZE * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const prefersReducedMotion =
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    let animationFrameId = 0;
    let tick = 0;
    let lastTimestamp = performance.now();

    const renderFrame = (now: number) => {
      if (!ctx) return;

      // Pause rendering work completely when tab is hidden to save CPU/GPU
      if (typeof document !== 'undefined' && document.hidden) {
        animationFrameId = window.requestAnimationFrame(renderFrame);
        return;
      }

      const dt = Math.min(0.05, Math.max(0.004, (now - lastTimestamp) / 1000));
      lastTimestamp = now;

      const cx = LOGICAL_SIZE / 2;
      const cy = LOGICAL_SIZE / 2;
      ctx.clearRect(0, 0, LOGICAL_SIZE, LOGICAL_SIZE);

      const speed =
        state === 'THINKING'
          ? 4.4
          : state === 'EXECUTING'
            ? 3.8
            : state === 'SPEAKING' || state === 'LISTENING'
              ? 3.2
              : state === 'ERROR'
                ? 3.6
                : 1.1;

      tick += (prefersReducedMotion ? 0.3 : 1) * speed * dt;

      const baseRadius = LOGICAL_SIZE * 0.285;
      const spectrum = audioSpectrumRef?.current;
      let spectrumPeak = 0;
      if (spectrum && spectrum.length > 0) {
        for (let s = 0; s < spectrum.length; s++) {
          if (spectrum[s] > spectrumPeak) spectrumPeak = spectrum[s];
        }
      }
      const hasLiveFft = spectrumPeak > 0.02;
      const smoothed = smoothedBarsRef.current;

      // 1. State-aware 64-band radial waveform / equalizer
      for (let i = 0; i < BAR_COUNT; i++) {
        const angle = (i / BAR_COUNT) * Math.PI * 2 - Math.PI / 2;
        const reactiveGain = audioLevelRef.current > 0 ? 1 + (audioLevelRef.current / 100) * 1.1 : 1;

        let targetAmp = 3;
        if (state === 'LISTENING' || state === 'SPEAKING') {
          if (hasLiveFft && spectrum) {
            // Mirror 32 FFT bins symmetrically around the circle for balanced HUD symmetry
            const binIndex = i < BAR_COUNT / 2 ? i : BAR_COUNT - 1 - i;
            const fftEnergy = spectrum[binIndex % spectrum.length] ?? 0;
            const harmonic = Math.abs(Math.sin(tick * 2.2 + i * 0.3)) * (state === 'SPEAKING' ? 5 : 3);
            targetAmp = 4 + fftEnergy * (state === 'SPEAKING' ? 30 : 26) + harmonic;
          } else {
            targetAmp =
              state === 'SPEAKING'
                ? (6 + Math.abs(Math.sin(tick * 2.4 + i * 0.35) * Math.cos(tick + i * 0.2)) * 18) *
                  reactiveGain
                : (5 + Math.abs(Math.sin(tick * 2.1 + i * 0.45)) * 14) * reactiveGain;
          }
        } else if (state === 'THINKING') {
          targetAmp = 4 + Math.abs(Math.sin(tick * 3.0 + i * 0.65)) * 13;
        } else if (state === 'EXECUTING') {
          const pulseWave = Math.sin(angle - tick * 2.5) > 0.72 ? 15 : 4;
          targetAmp = i % 4 === 0 ? Math.max(10, pulseWave) : 3 + Math.abs(Math.sin(tick + i * 0.25)) * 6;
        } else if (state === 'ERROR') {
          targetAmp = i % 2 === 0 ? 4 + Math.abs(Math.sin(tick * 4.2 + i * 0.5)) * 14 : 2;
        } else {
          // IDLE: gentle slow breathing wave
          const breathe = 0.5 + 0.5 * Math.sin(tick * 1.1);
          targetAmp = 2.5 + breathe * 3.5 + Math.abs(Math.sin(tick * 0.7 + i * 0.2)) * 2.5;
        }

        // Smooth rise/fall interpolation so bars glide organically
        smoothed[i] = smoothed[i] * 0.68 + targetAmp * 0.32;
        const amp = smoothed[i];

        const innerOffset = state === 'SPEAKING' ? Math.min(6, amp * 0.22) : 0;
        const x1 = cx + Math.cos(angle) * (baseRadius - innerOffset);
        const y1 = cy + Math.sin(angle) * (baseRadius - innerOffset);
        const x2 = cx + Math.cos(angle) * (baseRadius + amp);
        const y2 = cy + Math.sin(angle) * (baseRadius + amp);

        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.strokeStyle = i % 8 === 0 ? visual.secondaryHex : visual.primaryHex;
        ctx.globalAlpha = state === 'IDLE' ? 0.45 : hasLiveFft ? 0.92 : 0.78;
        ctx.lineWidth = i % 4 === 0 ? 2.4 : 1.7;
        ctx.stroke();
      }

      // 2. Orbiting glowing particles (fast two-pass halo instead of expensive shadowBlur)
      const particleCount =
        state === 'THINKING' || state === 'EXECUTING' ? 16 : state === 'SPEAKING' ? 12 : 8;
      const orbitRadius = LOGICAL_SIZE * 0.415;

      for (let p = 0; p < particleCount; p++) {
        const dir = p % 2 === 0 ? 0.65 : -0.45;
        const pAngle = tick * dir + (p * Math.PI * 2) / particleCount;
        const radialWobble =
          state === 'SPEAKING' || state === 'LISTENING'
            ? Math.sin(tick * 2 + p) * (2 + (audioLevelRef.current / 100) * 6)
            : 0;
        const px = cx + Math.cos(pAngle) * (orbitRadius + radialWobble);
        const py = cy + Math.sin(pAngle) * (orbitRadius + radialWobble);
        const coreR = p % 3 === 0 ? 2.3 : 1.5;
        const color = p % 2 === 0 ? visual.primaryHex : visual.secondaryHex;

        // Soft outer halo
        ctx.beginPath();
        ctx.arc(px, py, coreR * 2.6, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.globalAlpha = 0.18;
        ctx.fill();

        // Crisp glowing core
        ctx.beginPath();
        ctx.arc(px, py, coreR, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.globalAlpha = 0.88;
        ctx.fill();
      }

      ctx.globalAlpha = 1;
      if (!prefersReducedMotion) {
        animationFrameId = window.requestAnimationFrame(renderFrame);
      }
    };

    animationFrameId = window.requestAnimationFrame(renderFrame);
    return () => window.cancelAnimationFrame(animationFrameId);
  }, [audioSpectrumRef, state, visual.primaryHex, visual.secondaryHex]);

  const sizeClass = compact
    ? 'h-60 w-60 sm:h-72 sm:w-72'
    : 'h-72 w-72 sm:h-88 sm:w-88 md:h-[360px] md:w-[360px]';

  const statusTag = isSpeaking
    ? audioLevel > 0
      ? 'FFT // VOCAL SYNC'
      : 'VOICE // ACTIVE'
    : isListening
      ? audioLevel > 0
        ? 'MIC // WAVEFORM'
        : 'AUDIO // READY'
      : isThinking
        ? 'PROC // RINGS'
        : isExecuting
          ? 'EXEC // PROGRESS'
          : isError
            ? 'WARN // FAULT'
            : 'IDLE // BREATHE';

  return (
    <div className="flex flex-col items-center justify-center">
      {/* Core holographic container */}
      <div
        data-testid="jarvis-core"
        data-state={state}
        data-audio-level={audioLevel}
        className={`relative flex items-center justify-center ${sizeClass}`}
      >
        {/* Ambient radial core glow (breathing in IDLE, reactive in LISTENING/SPEAKING) */}
        <motion.div
          aria-hidden="true"
          className="pointer-events-none absolute inset-6 rounded-full blur-2xl"
          style={{
            willChange: 'transform, opacity',
            background: `radial-gradient(circle, ${visual.primaryHex}55 0%, ${visual.secondaryHex}18 55%, transparent 75%)`,
          }}
          animate={{
            opacity:
              state === 'IDLE'
                ? [0.18, 0.38, 0.18]
                : state === 'ERROR'
                  ? [0.35, 0.78, 0.35]
                  : [0.38, 0.72, 0.38],
            scale:
              isListening || isSpeaking
                ? [0.97, 1.05 + (audioLevel / 100) * 0.16, 0.97]
                : state === 'IDLE'
                  ? [0.95, 1.04, 0.95]
                  : [0.98, 1.03, 0.98],
          }}
          transition={{
            duration: state === 'IDLE' ? 4.4 : state === 'ERROR' ? 0.9 : 1.5,
            repeat: Infinity,
            ease: 'easeInOut',
          }}
        />

        {/* Listening Acoustic Sonar Pulse Rings */}
        {isListening && (
          <motion.div
            aria-hidden="true"
            className="pointer-events-none absolute inset-4 rounded-full border border-cyan-300/40"
            style={{ willChange: 'transform, opacity' }}
            animate={{ scale: [0.78, 1.08], opacity: [0.65, 0] }}
            transition={{ duration: 1.4, repeat: Infinity, ease: 'easeOut' }}
          />
        )}

        {/* Dynamic Canvas particle & FFT waveform halo */}
        <canvas
          ref={canvasRef}
          width={LOGICAL_SIZE}
          height={LOGICAL_SIZE}
          className="pointer-events-none absolute inset-0 h-full w-full"
        />

        {/* Multi-layered concentric SVG rotating rings & HUD indicators */}
        <svg viewBox="0 0 360 360" className="h-full w-full overflow-visible">
          <defs>
            <radialGradient id="corePlasma" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor={visual.primaryHex} stopOpacity="0.45" />
              <stop offset="65%" stopColor={visual.secondaryHex} stopOpacity="0.14" />
              <stop offset="100%" stopColor="#02050d" stopOpacity="0" />
            </radialGradient>
          </defs>

          {/* Ring 1: Static azimuth degree scale & technical callouts */}
          <circle
            cx="180"
            cy="180"
            r="169"
            fill="none"
            stroke={visual.primaryHex}
            strokeOpacity="0.18"
            strokeWidth="1"
            strokeDasharray="2 6"
          />
          <text x="180" y="9" textAnchor="middle" fill={visual.primaryHex} fillOpacity="0.6" fontSize="8.5" fontFamily="monospace">
            000°
          </text>
          <text x="352" y="183" textAnchor="end" fill={visual.primaryHex} fillOpacity="0.6" fontSize="8.5" fontFamily="monospace">
            090°
          </text>
          <text x="180" y="357" textAnchor="middle" fill={visual.primaryHex} fillOpacity="0.6" fontSize="8.5" fontFamily="monospace">
            180°
          </text>
          <text x="8" y="183" textAnchor="start" fill={visual.primaryHex} fillOpacity="0.6" fontSize="8.5" fontFamily="monospace">
            270°
          </text>

          {/* Ring 2: Outer segmented rotating ring + HUD marker */}
          <motion.g
            style={{ originX: '180px', originY: '180px', willChange: 'transform' }}
            animate={{ rotate: 360 }}
            transition={{ duration: visual.ringDurationSec, repeat: Infinity, ease: 'linear' }}
          >
            <circle
              cx="180"
              cy="180"
              r="154"
              fill="none"
              stroke={visual.primaryHex}
              strokeOpacity="0.46"
              strokeWidth="2"
              strokeDasharray="52 18 16 18 86 24"
            />
            <circle
              cx="180"
              cy="180"
              r="145"
              fill="none"
              stroke={visual.secondaryHex}
              strokeOpacity="0.3"
              strokeWidth="1"
              strokeDasharray="4 10"
            />
            <circle cx="180" cy="26" r="2.6" fill={visual.primaryHex} fillOpacity="0.9" />
          </motion.g>

          {/* Ring 3: Counter-rotating technical telemetry ring */}
          <motion.g
            style={{ originX: '180px', originY: '180px', willChange: 'transform' }}
            animate={{ rotate: -360 }}
            transition={{ duration: visual.ringDurationSec * 0.65, repeat: Infinity, ease: 'linear' }}
          >
            <circle
              cx="180"
              cy="180"
              r="134"
              fill="none"
              stroke={visual.secondaryHex}
              strokeOpacity="0.65"
              strokeWidth="2.4"
              strokeDasharray="34 24 12 24"
            />
            <circle
              cx="180"
              cy="180"
              r="124"
              fill="none"
              stroke={visual.primaryHex}
              strokeOpacity="0.35"
              strokeWidth="1.2"
              strokeDasharray="1 7"
            />
          </motion.g>

          {/* Ring 4: EXECUTING Progress Ring / THINKING Processing Sweep */}
          {isExecuting && (
            <motion.circle
              cx="180"
              cy="180"
              r="112"
              fill="none"
              stroke={visual.primaryHex}
              strokeWidth="3.5"
              strokeLinecap="round"
              strokeDasharray={2 * Math.PI * 112}
              style={{ originX: '180px', originY: '180px', rotate: -90 }}
              animate={{
                strokeDashoffset: [2 * Math.PI * 112 * 0.85, 2 * Math.PI * 112 * 0.1, 2 * Math.PI * 112 * 0.85],
                rotate: [-90, 270],
              }}
              transition={{ duration: 2.4, repeat: Infinity, ease: 'easeInOut' }}
            />
          )}

          {isThinking && (
            <motion.circle
              cx="180"
              cy="180"
              r="112"
              fill="none"
              stroke={visual.primaryHex}
              strokeOpacity="0.85"
              strokeWidth="2.5"
              strokeDasharray="70 160"
              style={{ originX: '180px', originY: '180px', willChange: 'transform' }}
              animate={{ rotate: 360 }}
              transition={{ duration: 1.6, repeat: Infinity, ease: 'linear' }}
            />
          )}

          {/* Ring 5: Fast inner harmonic lock ring + diagonal reticle markers */}
          <motion.g
            style={{ originX: '180px', originY: '180px', willChange: 'transform' }}
            animate={{ rotate: isError ? [-6, 6, -6] : 360 }}
            transition={{
              duration: isError ? 0.5 : Math.max(2.6, visual.ringDurationSec * 0.38),
              repeat: Infinity,
              ease: isError ? 'easeInOut' : 'linear',
            }}
          >
            <circle
              cx="180"
              cy="180"
              r="88"
              fill="none"
              stroke={visual.primaryHex}
              strokeOpacity="0.72"
              strokeWidth="2"
              strokeDasharray="24 14 8 14"
            />
            <line x1="114" y1="114" x2="124" y2="124" stroke={visual.secondaryHex} strokeWidth="1.8" />
            <line x1="246" y1="114" x2="236" y2="124" stroke={visual.secondaryHex} strokeWidth="1.8" />
            <line x1="114" y1="246" x2="124" y2="236" stroke={visual.secondaryHex} strokeWidth="1.8" />
            <line x1="246" y1="246" x2="236" y2="236" stroke={visual.secondaryHex} strokeWidth="1.8" />
          </motion.g>

          {/* Inner plasma core */}
          <circle cx="180" cy="180" r="70" fill="url(#corePlasma)" />
          <circle
            cx="180"
            cy="180"
            r="61"
            fill="rgba(2, 8, 22, 0.78)"
            stroke={visual.primaryHex}
            strokeOpacity={isError ? '0.85' : '0.58'}
            strokeWidth={isError ? '2.2' : '1.5'}
          />
        </svg>

        {/* Center Interactive HUD Core Readout + Mic Toggle */}
        <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
          <span className="font-mono text-[9.5px] uppercase tracking-[0.26em] text-cyan-300/75">
            {statusTag}
          </span>
          <span
            className="mt-1 font-mono text-sm font-bold tracking-[0.18em] sm:text-base"
            style={{ color: visual.primaryHex }}
          >
            {state}
          </span>

          <button
            type="button"
            onClick={onToggleMic}
            aria-label={isListening ? 'Stop Listening' : 'Activate Microphone'}
            className={`mt-2.5 flex h-12 w-12 items-center justify-center rounded-full border transition-all ${
              isListening
                ? 'border-cyan-300 bg-cyan-400/25 text-cyan-100 shadow-hud-strong'
                : isError
                  ? 'border-rose-400/70 bg-rose-500/20 text-rose-200 hover:bg-rose-500/30'
                  : 'border-cyan-500/50 bg-slate-950/85 text-cyan-300 hover:border-cyan-300 hover:bg-cyan-500/20'
            }`}
          >
            {isListening ? <Mic className="h-5 w-5 animate-pulse" /> : <MicOff className="h-5 w-5" />}
          </button>

          <span className="mt-2 font-mono text-[9.5px] text-slate-400">
            {wsConnected ? 'LINK // ONLINE' : 'LINK // STANDBY'}
          </span>
        </div>
      </div>

      {/* State description + Interactive UI state selector */}
      <div className="mt-4 w-full max-w-lg text-center">
        <div className="mb-2 flex items-center justify-center gap-2">
          <span
            className={`inline-flex items-center rounded-full border px-3 py-1 font-mono text-[11px] font-medium tracking-wider ${visual.badgeClass}`}
          >
            {visual.label}
          </span>
        </div>
        <p className="text-xs text-slate-400">{visual.description}</p>

        <div
          role="group"
          aria-label="Assistant UI States"
          className="mt-4 flex flex-wrap items-center justify-center gap-1.5"
        >
          {ASSISTANT_STATES.map((candidate) => {
            const active = candidate === state;
            return (
              <button
                key={candidate}
                type="button"
                onClick={() => onStateChange(candidate)}
                aria-pressed={active}
                className={`rounded-lg border px-2.5 py-1 font-mono text-[10px] font-medium tracking-wider transition ${
                  active
                    ? 'border-cyan-400 bg-cyan-400/20 text-cyan-200 shadow-hud-cyan'
                    : 'border-cyan-500/20 bg-slate-950/70 text-slate-400 hover:border-cyan-500/45 hover:text-cyan-200'
                }`}
              >
                {candidate}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
