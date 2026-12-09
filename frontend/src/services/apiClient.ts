import {
  getStoredMobileCredentials,
  getStoredServerUrl,
} from '../platform/mobileBridge';
import type {
  AIConfigResponse,
  AIProviderId,
  AIProviderStatus,
  AIUsageSummary,
  ApiErrorEnvelope,
  AuditionResponse,
  AutomationHistoryItem,
  AutomationStatusResponse,
  AutomationTaskItem,
  CompareVoicesResponse,
  ConversationDetail,
  ConversationHistoryMatch,
  ConversationSummary,
  CreateSystemEventInput,
  HealthResponse,
  MemoryCategory,
  MemoryItem,
  MemorySettings,
  MobilePairCompleteResponse,
  MobilePairInitiateResponse,
  MobileTransportInfoResponse,
  PairedDeviceItem,
  PCActionLogItem,
  PCAgentStatusResponse,
  PCConfirmationItem,
  PCFileReadResponse,
  PCFileSearchItem,
  PCProcessItem,
  PCSensitiveActionResponse,
  PCTelemetryResponse,
  PCWindowItem,
  SaveMemoryInput,
  SaveMemoryResponse,
  SystemEvent,
  SystemInfoResponse,
  TokenUsage,
  ToolEventItem,
  UpdateAIConfigInput,
  VoiceConverseResponse,
  VoiceSettings,
  WebResearchRecordItem,
  WebSearchStatusResponse,
  WhatsAppContactItem,
  WhatsAppMessageLogItem,
  WhatsAppScheduledItem,
  WhatsAppStatusResponse,
  WhatsAppVerifyConnectionResponse,
} from '../types/api';

const configuredBase = import.meta.env.VITE_API_BASE_URL?.trim() ?? '';
export const API_BASE_URL = configuredBase.replace(/\/+$/, '');

export function resolveApiBaseUrl(): string {
  return getStoredServerUrl() || API_BASE_URL;
}

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly code: string;

  constructor(message: string, status: number, code = 'API_ERROR') {
    super(message);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = code;
  }
}

export interface StreamChatRequest {
  message: string;
  conversation_id?: string | null;
  provider?: AIProviderId;
  model?: string;
}

export interface StreamMetaEvent {
  conversation_id: string;
  provider: string;
  model: string;
  fallback_used: boolean;
  attempted_providers: string[];
}

export interface StreamDoneEvent {
  conversation_id: string;
  message_id: number;
  provider: string;
  model: string;
  fallback_used: boolean;
  tool_events: ToolEventItem[];
  usage: TokenUsage;
  latency_ms: number;
}

export interface StreamErrorEvent {
  code: string;
  message: string;
  conversation_id?: string;
  configuration_required?: boolean;
  attempts?: Array<{ provider: string; model: string; error: string; code: string }>;
}

export interface StreamChatCallbacks {
  onMeta?: (meta: StreamMetaEvent) => void;
  onTool?: (tool: ToolEventItem) => void;
  onDelta?: (delta: string) => void;
  onDone?: (done: StreamDoneEvent) => void;
  onError?: (err: StreamErrorEvent) => void;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${resolveApiBaseUrl()}${path}`;
  const response = await fetch(url, {
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  });

  if (!response.ok) {
    let message = `Request failed with status ${response.status}`;
    let code = 'HTTP_ERROR';
    try {
      const payload = (await response.json()) as ApiErrorEnvelope;
      if (payload.error?.message) {
        message = payload.error.message;
      }
      if (payload.error?.code) {
        code = payload.error.code;
      }
    } catch {
      // Ignore JSON parsing failure for non-JSON error responses
    }
    throw new ApiClientError(message, response.status, code);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

let cachedPcToken: string | null = null;

async function ensurePcToken(forceRefresh = false): Promise<string> {
  if (cachedPcToken && !forceRefresh) {
    return cachedPcToken;
  }
  const session = await requestJson<{ token: string }>('/api/v1/pc/session');
  cachedPcToken = session.token;
  return cachedPcToken;
}

async function requestPCJson<T>(path: string, init?: RequestInit): Promise<T> {
  const mobileCreds = getStoredMobileCredentials();
  if (mobileCreds.deviceToken) {
    return requestJson<T>(path, {
      ...init,
      headers: {
        'X-Jarvis-Device-Token': mobileCreds.deviceToken,
        ...(init?.headers ?? {}),
      },
    });
  }

  const token = await ensurePcToken(false);
  try {
    return await requestJson<T>(path, {
      ...init,
      headers: {
        'X-Jarvis-PC-Token': token,
        ...(init?.headers ?? {}),
      },
    });
  } catch (err) {
    if (err instanceof ApiClientError && err.status === 401) {
      const freshToken = await ensurePcToken(true);
      return requestJson<T>(path, {
        ...init,
        headers: {
          'X-Jarvis-PC-Token': freshToken,
          ...(init?.headers ?? {}),
        },
      });
    }
    throw err;
  }
}

function dispatchSseBlock(block: string, callbacks: StreamChatCallbacks): void {
  const lines = block.split(/\r?\n/);
  let eventName = 'message';
  const dataLines: string[] = [];

  for (const line of lines) {
    if (line.startsWith('event:')) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).trim());
    }
  }

  if (dataLines.length === 0) return;
  const rawJson = dataLines.join('\n');
  let payload: Record<string, unknown>;
  try {
    payload = JSON.parse(rawJson) as Record<string, unknown>;
  } catch {
    return;
  }

  if (eventName === 'meta') {
    callbacks.onMeta?.(payload as unknown as StreamMetaEvent);
  } else if (eventName === 'tool') {
    callbacks.onTool?.(payload as unknown as ToolEventItem);
  } else if (eventName === 'delta') {
    if (typeof payload.text === 'string') {
      callbacks.onDelta?.(payload.text);
    }
  } else if (eventName === 'done') {
    callbacks.onDone?.(payload as unknown as StreamDoneEvent);
  } else if (eventName === 'error') {
    callbacks.onError?.(payload as unknown as StreamErrorEvent);
  }
}

export const apiClient = {
  getHealth: (): Promise<HealthResponse> => requestJson<HealthResponse>('/api/v1/health'),
  getSystemInfo: (): Promise<SystemInfoResponse> =>
    requestJson<SystemInfoResponse>('/api/v1/system/info'),
  listEvents: (limit = 20): Promise<SystemEvent[]> =>
    requestJson<SystemEvent[]>(`/api/v1/system/events?limit=${encodeURIComponent(limit)}`),
  createEvent: (input: CreateSystemEventInput): Promise<SystemEvent> =>
    requestJson<SystemEvent>('/api/v1/system/events', {
      method: 'POST',
      body: JSON.stringify(input),
    }),

  // Phase 3 AI Brain APIs
  getAIConfig: (): Promise<AIConfigResponse> =>
    requestJson<AIConfigResponse>('/api/v1/ai/config'),
  updateAIConfig: (input: UpdateAIConfigInput): Promise<AIConfigResponse> =>
    requestJson<AIConfigResponse>('/api/v1/ai/config', {
      method: 'PUT',
      body: JSON.stringify(input),
    }),
  listAIProviders: (validate = false): Promise<AIProviderStatus[]> =>
    requestJson<AIProviderStatus[]>(`/api/v1/ai/providers?validate=${validate}`),
  validateAIProvider: (providerId: AIProviderId): Promise<AIProviderStatus> =>
    requestJson<AIProviderStatus>(`/api/v1/ai/providers/${providerId}/validate`, {
      method: 'POST',
    }),
  listConversations: (limit = 30): Promise<ConversationSummary[]> =>
    requestJson<ConversationSummary[]>(`/api/v1/ai/conversations?limit=${limit}`),
  createConversation: (title = 'New Session'): Promise<ConversationSummary> =>
    requestJson<ConversationSummary>('/api/v1/ai/conversations', {
      method: 'POST',
      body: JSON.stringify({ title }),
    }),
  getConversation: (conversationId: string): Promise<ConversationDetail> =>
    requestJson<ConversationDetail>(`/api/v1/ai/conversations/${conversationId}`),
  deleteConversation: (conversationId: string): Promise<void> =>
    requestJson<void>(`/api/v1/ai/conversations/${conversationId}`, {
      method: 'DELETE',
    }),
  getAIUsage: (limit = 20): Promise<AIUsageSummary> =>
    requestJson<AIUsageSummary>(`/api/v1/ai/usage?limit=${limit}`),

  // Phase 4 Memory APIs
  getMemorySettings: (): Promise<MemorySettings> =>
    requestJson<MemorySettings>('/api/v1/memory/settings'),
  updateMemorySettings: (input: Partial<Pick<MemorySettings, 'memory_enabled' | 'semantic_search_enabled' | 'max_context_items'>>): Promise<MemorySettings> =>
    requestJson<MemorySettings>('/api/v1/memory/settings', {
      method: 'PUT',
      body: JSON.stringify(input),
    }),
  listMemories: (category?: MemoryCategory, limit = 100): Promise<MemoryItem[]> => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (category) params.set('category', category);
    return requestJson<MemoryItem[]>(`/api/v1/memory?${params.toString()}`);
  },
  searchMemories: (query: string, category?: MemoryCategory, limit = 20): Promise<MemoryItem[]> => {
    const params = new URLSearchParams({ q: query, limit: String(limit) });
    if (category) params.set('category', category);
    return requestJson<MemoryItem[]>(`/api/v1/memory/search?${params.toString()}`);
  },
  saveMemory: (input: SaveMemoryInput): Promise<SaveMemoryResponse> =>
    requestJson<SaveMemoryResponse>('/api/v1/memory', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  updateMemory: (
    memoryId: number,
    input: Partial<SaveMemoryInput>
  ): Promise<MemoryItem> =>
    requestJson<MemoryItem>(`/api/v1/memory/${memoryId}`, {
      method: 'PUT',
      body: JSON.stringify(input),
    }),
  deleteMemory: (memoryId: number): Promise<void> =>
    requestJson<void>(`/api/v1/memory/${memoryId}`, {
      method: 'DELETE',
    }),
  searchConversationHistory: (query = '', limit = 15): Promise<ConversationHistoryMatch[]> => {
    const params = new URLSearchParams({ q: query, limit: String(limit) });
    return requestJson<ConversationHistoryMatch[]>(`/api/v1/memory/history?${params.toString()}`);
  },

  // Phase 5 Voice Engine APIs
  getVoiceSettings: (): Promise<VoiceSettings> =>
    requestJson<VoiceSettings>('/api/v1/voice/settings'),
  updateVoiceSettings: (
    input: Partial<
      Pick<
        VoiceSettings,
        | 'stt_engine'
        | 'tts_engine'
        | 'voice_id'
        | 'voice_profile'
        | 'language'
        | 'speech_speed'
        | 'pitch_semitones'
        | 'volume'
        | 'eq_enabled'
        | 'input_mode'
        | 'vad_sensitivity'
        | 'interruptible'
      >
    >
  ): Promise<VoiceSettings> =>
    requestJson<VoiceSettings>('/api/v1/voice/settings', {
      method: 'PUT',
      body: JSON.stringify(input),
    }),
  auditionVoice: (input: {
    engine: string;
    voice_id: string;
    text?: string;
    speed?: number;
    pitch_semitones?: number;
    eq_enabled?: boolean;
  }): Promise<AuditionResponse> =>
    requestJson<AuditionResponse>('/api/v1/voice/audition', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  compareVoices: (input: {
    candidates: { engine: string; voice_id: string }[];
    sentences?: string[];
    speed?: number;
    pitch_semitones?: number;
    eq_enabled?: boolean;
  }): Promise<CompareVoicesResponse> =>
    requestJson<CompareVoicesResponse>('/api/v1/voice/compare', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  async synthesizeSpeech(text: string): Promise<Blob> {
    const response = await fetch(`${resolveApiBaseUrl()}/api/v1/voice/synthesize`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    });
    if (!response.ok) {
      let message = `TTS synthesis failed (${response.status})`;
      try {
        const err = (await response.json()) as ApiErrorEnvelope;
        if (err.error?.message) message = err.error.message;
      } catch {
        // Ignore parse failure
      }
      throw new ApiClientError(message, response.status, 'TTS_ERROR');
    }
    return response.blob();
  },
  async converseVoiceAudio(
    audioBlob: Blob,
    conversationId?: string | null,
    language?: string,
    signal?: AbortSignal
  ): Promise<VoiceConverseResponse> {
    const form = new FormData();
    form.append('audio', audioBlob, 'speech.webm');
    if (conversationId) form.append('conversation_id', conversationId);
    if (language) form.append('language', language);

    const response = await fetch(`${resolveApiBaseUrl()}/api/v1/voice/converse`, {
      method: 'POST',
      body: form,
      signal,
    });
    if (!response.ok) {
      let message = `Voice request failed (${response.status})`;
      let code = 'VOICE_ERROR';
      try {
        const err = (await response.json()) as ApiErrorEnvelope;
        if (err.error?.message) message = err.error.message;
        if (err.error?.code) code = err.error.code;
      } catch {
        // Ignore parse failure
      }
      throw new ApiClientError(message, response.status, code);
    }
    return (await response.json()) as VoiceConverseResponse;
  },
  converseVoiceText: (
    text: string,
    conversationId?: string | null,
    sttEngine = 'text_fallback',
    signal?: AbortSignal
  ): Promise<VoiceConverseResponse> =>
    requestJson<VoiceConverseResponse>('/api/v1/voice/converse-text', {
      method: 'POST',
      body: JSON.stringify({
        text,
        conversation_id: conversationId ?? null,
        stt_engine: sttEngine,
      }),
      signal,
    }),

  async streamChat(
    payload: StreamChatRequest,
    callbacks: StreamChatCallbacks,
    signal?: AbortSignal
  ): Promise<void> {
    const response = await fetch(`${resolveApiBaseUrl()}/api/v1/ai/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal,
    });

    if (!response.ok) {
      let message = `Streaming request failed with status ${response.status}`;
      let code = 'HTTP_ERROR';
      try {
        const errBody = (await response.json()) as ApiErrorEnvelope;
        if (errBody.error?.message) message = errBody.error.message;
        if (errBody.error?.code) code = errBody.error.code;
      } catch {
        // Ignore parse failure
      }
      throw new ApiClientError(message, response.status, code);
    }

    if (!response.body) {
      const text = await response.text();
      for (const block of text.split(/\r?\n\r?\n/)) {
        if (block.trim()) dispatchSseBlock(block, callbacks);
      }
      return;
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() ?? '';
      for (const part of parts) {
        if (part.trim()) {
          dispatchSseBlock(part, callbacks);
        }
      }
    }

    if (buffer.trim()) {
      dispatchSseBlock(buffer, callbacks);
    }
  },

  // Phase 7: Authenticated Local Windows PC Agent APIs
  getPCStatus: (): Promise<PCAgentStatusResponse> =>
    requestPCJson<PCAgentStatusResponse>('/api/v1/pc/status'),
  emergencyStopPC: (reason = 'User triggered Emergency STOP'): Promise<{
    emergency_stopped: boolean;
    stop_reason: string | null;
    terminated_pids: number[];
  }> =>
    requestPCJson('/api/v1/pc/emergency-stop', {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  emergencyResumePC: (): Promise<{ emergency_stopped: boolean; stop_reason: string | null }> =>
    requestPCJson('/api/v1/pc/emergency-resume', { method: 'POST' }),
  getPCTelemetry: (includeProcesses = true, processLimit = 12): Promise<PCTelemetryResponse> =>
    requestPCJson<PCTelemetryResponse>(
      `/api/v1/pc/telemetry?include_processes=${includeProcesses}&process_limit=${processLimit}`
    ),
  getPCProcesses: (
    limit = 15,
    sortBy: 'cpu' | 'memory' = 'cpu'
  ): Promise<{ processes: PCProcessItem[] }> =>
    requestPCJson(`/api/v1/pc/processes?limit=${limit}&sort_by=${sortBy}`),
  openPCApp: (app_id: string): Promise<Record<string, unknown>> =>
    requestPCJson('/api/v1/pc/apps/open', {
      method: 'POST',
      body: JSON.stringify({ app_id }),
    }),
  closePCApp: (app_id: string): Promise<PCSensitiveActionResponse> =>
    requestPCJson('/api/v1/pc/apps/close', {
      method: 'POST',
      body: JSON.stringify({ app_id }),
    }),
  openPCWebsite: (url: string): Promise<{ url: string; hostname: string; opened: boolean }> =>
    requestPCJson('/api/v1/pc/apps/website', {
      method: 'POST',
      body: JSON.stringify({ url }),
    }),
  launchPCGame: (game_id: string): Promise<Record<string, unknown>> =>
    requestPCJson('/api/v1/pc/apps/game', {
      method: 'POST',
      body: JSON.stringify({ game_id }),
    }),
  listPCWindows: (): Promise<{ windows: PCWindowItem[] }> =>
    requestPCJson('/api/v1/pc/windows'),
  switchPCWindow: (target: string): Promise<PCWindowItem> =>
    requestPCJson('/api/v1/pc/windows/switch', {
      method: 'POST',
      body: JSON.stringify({ target }),
    }),
  searchPCFiles: (
    query: string,
    kind: 'all' | 'file' | 'folder' = 'all',
    directory?: string
  ): Promise<{ items: PCFileSearchItem[] }> =>
    requestPCJson('/api/v1/pc/files/search', {
      method: 'POST',
      body: JSON.stringify({ query, kind, directory: directory || null }),
    }),
  createPCFolder: (path: string): Promise<{ path: string; created: boolean }> =>
    requestPCJson('/api/v1/pc/files/mkdir', {
      method: 'POST',
      body: JSON.stringify({ path }),
    }),
  readPCDocument: (path: string): Promise<PCFileReadResponse> =>
    requestPCJson('/api/v1/pc/files/read', {
      method: 'POST',
      body: JSON.stringify({ path }),
    }),
  renamePCFile: (path: string, new_name: string): Promise<PCSensitiveActionResponse> =>
    requestPCJson('/api/v1/pc/files/rename', {
      method: 'POST',
      body: JSON.stringify({ path, new_name }),
    }),
  deletePCFile: (path: string): Promise<PCSensitiveActionResponse> =>
    requestPCJson('/api/v1/pc/files/delete', {
      method: 'POST',
      body: JSON.stringify({ path }),
    }),
  controlPCVolume: (action: 'up' | 'down' | 'mute', steps = 2): Promise<Record<string, unknown>> =>
    requestPCJson('/api/v1/pc/automation/volume', {
      method: 'POST',
      body: JSON.stringify({ action, steps }),
    }),
  runPCPredefinedPowerShell: (command_id: string): Promise<PCSensitiveActionResponse> =>
    requestPCJson('/api/v1/pc/automation/powershell', {
      method: 'POST',
      body: JSON.stringify({ command_id }),
    }),
  runPCApprovedScript: (script_name: string): Promise<PCSensitiveActionResponse> =>
    requestPCJson('/api/v1/pc/automation/script', {
      method: 'POST',
      body: JSON.stringify({ script_name }),
    }),
  requestPCScreenshot: (): Promise<PCSensitiveActionResponse> =>
    requestPCJson('/api/v1/pc/automation/screenshot', {
      method: 'POST',
    }),
  listPCConfirmations: (
    status: 'pending' | 'approved' | 'rejected' | 'all' = 'pending'
  ): Promise<{ confirmations: PCConfirmationItem[] }> =>
    requestPCJson(`/api/v1/pc/confirmations?status=${status}`),
  approvePCConfirmation: (confirmationId: string): Promise<PCSensitiveActionResponse> =>
    requestPCJson(`/api/v1/pc/confirmations/${confirmationId}/approve`, {
      method: 'POST',
    }),
  rejectPCConfirmation: (confirmationId: string): Promise<PCSensitiveActionResponse> =>
    requestPCJson(`/api/v1/pc/confirmations/${confirmationId}/reject`, {
      method: 'POST',
    }),
  listPCLogs: (limit = 40): Promise<{ logs: PCActionLogItem[] }> =>
    requestPCJson(`/api/v1/pc/logs?limit=${limit}`),

  // Phase 8: Official Meta WhatsApp Cloud APIs
  getWhatsAppStatus: (): Promise<WhatsAppStatusResponse> =>
    requestJson<WhatsAppStatusResponse>('/api/v1/whatsapp/status'),
  verifyWhatsAppConnection: (): Promise<WhatsAppVerifyConnectionResponse> =>
    requestJson<WhatsAppVerifyConnectionResponse>('/api/v1/whatsapp/verify-connection', {
      method: 'POST',
    }),
  listWhatsAppContacts: (): Promise<{ contacts: WhatsAppContactItem[] }> =>
    requestJson<{ contacts: WhatsAppContactItem[] }>('/api/v1/whatsapp/contacts'),
  upsertWhatsAppContact: (input: {
    phone_number: string;
    display_name?: string | null;
    approved: boolean;
    opted_in: boolean;
  }): Promise<WhatsAppContactItem> =>
    requestJson<WhatsAppContactItem>('/api/v1/whatsapp/contacts', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  deleteWhatsAppContact: (waId: string): Promise<{ deleted: boolean; wa_id: string }> =>
    requestJson(`/api/v1/whatsapp/contacts/${encodeURIComponent(waId)}`, {
      method: 'DELETE',
    }),
  sendWhatsAppText: (phone_number: string, body: string): Promise<WhatsAppMessageLogItem> =>
    requestJson<WhatsAppMessageLogItem>('/api/v1/whatsapp/send-text', {
      method: 'POST',
      body: JSON.stringify({ phone_number, body }),
    }),
  sendWhatsAppTemplate: (input: {
    phone_number: string;
    template_name: string;
    language_code: string;
    body_params: string[];
  }): Promise<WhatsAppMessageLogItem> =>
    requestJson<WhatsAppMessageLogItem>('/api/v1/whatsapp/send-template', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  listWhatsAppSchedules: (limit = 50): Promise<{ schedules: WhatsAppScheduledItem[] }> =>
    requestJson<{ schedules: WhatsAppScheduledItem[] }>(`/api/v1/whatsapp/schedules?limit=${limit}`),
  createWhatsAppSchedule: (input: {
    phone_number: string;
    kind: 'reminder' | 'notification';
    title: string;
    message: string;
    delay_minutes?: number;
    cron_interval_minutes?: number | null;
    use_template?: boolean;
    template_name?: string | null;
    template_language?: string;
  }): Promise<WhatsAppScheduledItem> =>
    requestJson<WhatsAppScheduledItem>('/api/v1/whatsapp/schedules', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  cancelWhatsAppSchedule: (itemId: string): Promise<WhatsAppScheduledItem> =>
    requestJson<WhatsAppScheduledItem>(`/api/v1/whatsapp/schedules/${itemId}`, {
      method: 'DELETE',
    }),
  processDueWhatsAppSchedules: (): Promise<{
    checked_at: string;
    dispatched: number;
    failed: number;
  }> =>
    requestJson('/api/v1/whatsapp/schedules/process-due', { method: 'POST' }),
  listWhatsAppMessages: (limit = 50): Promise<{ messages: WhatsAppMessageLogItem[] }> =>
    requestJson<{ messages: WhatsAppMessageLogItem[] }>(`/api/v1/whatsapp/messages?limit=${limit}`),

  // Phase 9: Mobile Companion Pairing & Device Authorization APIs
  getMobileInfo: (): Promise<MobileTransportInfoResponse> =>
    requestJson<MobileTransportInfoResponse>('/api/v1/mobile/info'),
  initiateMobilePairing: (input: {
    label?: string;
    can_monitor_pc?: boolean;
    can_control_pc?: boolean;
  }): Promise<MobilePairInitiateResponse> =>
    requestJson<MobilePairInitiateResponse>('/api/v1/mobile/pair/initiate', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  completeMobilePairing: (input: {
    pairing_code: string;
    device_name: string;
    platform?: string;
  }): Promise<MobilePairCompleteResponse> =>
    requestJson<MobilePairCompleteResponse>('/api/v1/mobile/pair/complete', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  getMobileDeviceProfile: (deviceToken?: string): Promise<{ authorized: boolean; device: PairedDeviceItem }> => {
    const token = deviceToken ?? getStoredMobileCredentials().deviceToken ?? '';
    return requestJson<{ authorized: boolean; device: PairedDeviceItem }>('/api/v1/mobile/me', {
      headers: {
        'X-Jarvis-Device-Token': token,
      },
    });
  },
  listPairedDevices: (): Promise<{ devices: PairedDeviceItem[] }> =>
    requestJson<{ devices: PairedDeviceItem[] }>('/api/v1/mobile/devices'),
  updatePairedDevice: (
    deviceId: string,
    input: { can_monitor_pc?: boolean; can_control_pc?: boolean; revoked?: boolean }
  ): Promise<PairedDeviceItem> =>
    requestJson<PairedDeviceItem>(`/api/v1/mobile/devices/${deviceId}`, {
      method: 'PATCH',
      body: JSON.stringify(input),
    }),
  deletePairedDevice: (deviceId: string): Promise<{ deleted: boolean; device_id: string }> =>
    requestJson(`/api/v1/mobile/devices/${deviceId}`, {
      method: 'DELETE',
    }),

  // Phase 10: Persistent Automation Engine APIs
  getAutomationStatus: (): Promise<AutomationStatusResponse> =>
    requestJson<AutomationStatusResponse>('/api/v1/automation/status'),
  parseNaturalAutomation: (input: {
    prompt: string;
    timezone?: string;
    auto_create?: boolean;
    delivery_channel?: 'hud' | 'whatsapp' | 'both';
    whatsapp_number?: string | null;
  }): Promise<{ parsed: Record<string, unknown>; created_task: AutomationTaskItem | null }> =>
    requestJson('/api/v1/automation/parse', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  listAutomationTasks: (status = 'all'): Promise<{ tasks: AutomationTaskItem[] }> =>
    requestJson<{ tasks: AutomationTaskItem[] }>(`/api/v1/automation/tasks?status=${status}`),
  createAutomationTask: (input: Record<string, unknown>): Promise<{ task: AutomationTaskItem }> =>
    requestJson('/api/v1/automation/tasks', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  runAutomationTaskNow: (taskId: string): Promise<{ task: AutomationTaskItem; history: AutomationHistoryItem }> =>
    requestJson(`/api/v1/automation/tasks/${taskId}/run`, { method: 'POST' }),
  confirmAutomationTask: (taskId: string): Promise<{ task: AutomationTaskItem; history: AutomationHistoryItem }> =>
    requestJson(`/api/v1/automation/tasks/${taskId}/confirm`, { method: 'POST' }),
  pauseAutomationTask: (taskId: string): Promise<{ task: AutomationTaskItem }> =>
    requestJson(`/api/v1/automation/tasks/${taskId}/pause`, { method: 'POST' }),
  resumeAutomationTask: (taskId: string): Promise<{ task: AutomationTaskItem }> =>
    requestJson(`/api/v1/automation/tasks/${taskId}/resume`, { method: 'POST' }),
  cancelAutomationTask: (taskId: string): Promise<{ task: AutomationTaskItem }> =>
    requestJson(`/api/v1/automation/tasks/${taskId}`, { method: 'DELETE' }),
  evaluateAutomationThresholds: (): Promise<{ evaluated: number; triggered: number }> =>
    requestJson('/api/v1/automation/thresholds/evaluate', { method: 'POST' }),
  listAutomationHistory: (limit = 50): Promise<{ history: AutomationHistoryItem[] }> =>
    requestJson<{ history: AutomationHistoryItem[] }>(`/api/v1/automation/history?limit=${limit}`),

  // Phase 11: Web Intelligence APIs
  getWebStatus: (): Promise<WebSearchStatusResponse> =>
    requestJson<WebSearchStatusResponse>('/api/v1/web/status'),
  updateWebConfig: (input: {
    active_provider?: string;
    fallback_enabled?: boolean;
    fallback_providers?: string[];
    max_results?: number;
  }): Promise<WebSearchStatusResponse> =>
    requestJson<WebSearchStatusResponse>('/api/v1/web/config', {
      method: 'PUT',
      body: JSON.stringify(input),
    }),
  searchWeb: (input: {
    query: string;
    freshness?: string;
    max_results?: number;
    provider?: string;
  }): Promise<WebResearchRecordItem> =>
    requestJson<WebResearchRecordItem>('/api/v1/web/search', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  summarizeWebpage: (url: string): Promise<WebResearchRecordItem> =>
    requestJson<WebResearchRecordItem>('/api/v1/web/summarize', {
      method: 'POST',
      body: JSON.stringify({ url }),
    }),
  researchWebQuestion: (input: {
    question: string;
    freshness?: string;
    max_results?: number;
    fetch_top_pages?: number;
  }): Promise<WebResearchRecordItem> =>
    requestJson<WebResearchRecordItem>('/api/v1/web/research', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  listWebHistory: (limit = 30): Promise<{ history: WebResearchRecordItem[] }> =>
    requestJson<{ history: WebResearchRecordItem[] }>(`/api/v1/web/history?limit=${limit}`),
};
