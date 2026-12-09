export type AssistantState =
  | 'IDLE'
  | 'LISTENING'
  | 'THINKING'
  | 'SPEAKING'
  | 'EXECUTING'
  | 'ERROR';

export type NavSectionId =
  | 'dashboard'
  | 'conversation'
  | 'monitoring'
  | 'memory'
  | 'whatsapp'
  | 'voice'
  | 'automation'
  | 'web'
  | 'logs'
  | 'mobile'
  | 'settings';

export interface NavSectionItem {
  id: NavSectionId;
  code: string;
  label: string;
  shortLabel: string;
  subtitle: string;
}

export const HUD_SECTIONS: NavSectionItem[] = [
  {
    id: 'dashboard',
    code: '01',
    label: 'Main Dashboard',
    shortLabel: 'Core HUD',
    subtitle: 'Central AI core, live telemetry & command status',
  },
  {
    id: 'conversation',
    code: '02',
    label: 'AI Conversation',
    shortLabel: 'Comms',
    subtitle: 'Neural dialogue interface & context stream',
  },
  {
    id: 'monitoring',
    code: '03',
    label: 'System Monitoring',
    shortLabel: 'Systems',
    subtitle: 'Compute diagnostics, backend health & WebSocket link',
  },
  {
    id: 'memory',
    code: '04',
    label: 'Memory',
    shortLabel: 'Memory',
    subtitle: 'Long-term recall, knowledge nodes & context index',
  },
  {
    id: 'whatsapp',
    code: '05',
    label: 'WhatsApp',
    shortLabel: 'WhatsApp',
    subtitle: 'External messaging bridge & session relay',
  },
  {
    id: 'voice',
    code: '06',
    label: 'Voice Settings',
    shortLabel: 'Voice',
    subtitle: 'Acoustic profile, wake-word & speech calibration',
  },
  {
    id: 'automation',
    code: '07',
    label: 'Automation',
    shortLabel: 'Auto',
    subtitle: 'Autonomous routines, schedules & trigger matrix',
  },
  {
    id: 'web',
    code: '08',
    label: 'Web Intelligence',
    shortLabel: 'Web',
    subtitle: 'Live search, webpage summaries & grounded research',
  },
  {
    id: 'logs',
    code: '09',
    label: 'Activity Logs',
    shortLabel: 'Logs',
    subtitle: 'SQLite audit trail & real-time WebSocket frames',
  },
  {
    id: 'mobile',
    code: '10',
    label: 'Mobile Companion',
    shortLabel: 'Mobile',
    subtitle: 'Android PWA, HTTPS device pairing & Capacitor bridge',
  },
  {
    id: 'settings',
    code: '11',
    label: 'Settings',
    shortLabel: 'Config',
    subtitle: 'HUD preferences, environment & module readiness',
  },
];

export const ASSISTANT_STATES: AssistantState[] = [
  'IDLE',
  'LISTENING',
  'THINKING',
  'SPEAKING',
  'EXECUTING',
  'ERROR',
];

export interface StateVisualConfig {
  label: string;
  description: string;
  primaryHex: string;
  secondaryHex: string;
  badgeClass: string;
  ringDurationSec: number;
}

export const STATE_VISUALS: Record<AssistantState, StateVisualConfig> = {
  IDLE: {
    label: 'STANDBY // IDLE',
    description: 'Core nominal. Awaiting voice or command input.',
    primaryHex: '#22d3ee',
    secondaryHex: '#0ea5e9',
    badgeClass: 'border-cyan-400/40 bg-cyan-500/10 text-cyan-300',
    ringDurationSec: 26,
  },
  LISTENING: {
    label: 'AUDIO INPUT // LISTENING',
    description: 'Acoustic aperture open. Sampling vocal frequencies.',
    primaryHex: '#00e5ff',
    secondaryHex: '#38bdf8',
    badgeClass: 'border-sky-300/60 bg-sky-400/15 text-sky-200',
    ringDurationSec: 12,
  },
  THINKING: {
    label: 'SYNTHESIS // THINKING',
    description: 'High-frequency reasoning rings active.',
    primaryHex: '#60a5fa',
    secondaryHex: '#22d3ee',
    badgeClass: 'border-blue-400/60 bg-blue-500/15 text-blue-200',
    ringDurationSec: 6,
  },
  SPEAKING: {
    label: 'VOCAL OUT // SPEAKING',
    description: 'Harmonic carrier waveform modulating output.',
    primaryHex: '#2dd4bf',
    secondaryHex: '#00e5ff',
    badgeClass: 'border-teal-400/60 bg-teal-500/15 text-teal-200',
    ringDurationSec: 10,
  },
  EXECUTING: {
    label: 'ACTION // EXECUTING',
    description: 'Precision task telemetry locked and running.',
    primaryHex: '#38bdf8',
    secondaryHex: '#818cf8',
    badgeClass: 'border-indigo-400/60 bg-indigo-500/15 text-indigo-200',
    ringDurationSec: 8,
  },
  ERROR: {
    label: 'ALERT // ERROR',
    description: 'Anomaly detected. Diagnostic attention required.',
    primaryHex: '#fb7185',
    secondaryHex: '#f59e0b',
    badgeClass: 'border-rose-500/60 bg-rose-500/15 text-rose-200',
    ringDurationSec: 18,
  },
};

export interface HudPreferences {
  scanlines: boolean;
  ambientGrid: boolean;
  highGlow: boolean;
}
