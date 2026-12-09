export interface DatabaseHealth {
  status: string;
  dialect: string;
  latency_ms: number;
}

export interface WebSocketHealth {
  active_connections: number;
}

export interface HealthResponse {
  status: 'healthy' | 'degraded';
  app_name: string;
  version: string;
  environment: string;
  deployment_mode?: string;
  uptime_seconds: number;
  timestamp: string;
  database: DatabaseHealth;
  websocket: WebSocketHealth;
}

export interface SystemInfoResponse {
  app_name: string;
  version: string;
  environment: string;
  python_version: string;
  platform: string;
  uptime_seconds: number;
  active_ws_clients: number;
  timestamp: string;
}

export interface SystemEvent {
  id: number;
  event_type: string;
  source: string;
  message: string;
  metadata: Record<string, unknown> | null;
  created_at: string;
}

export interface CreateSystemEventInput {
  event_type: string;
  source?: string;
  message: string;
  metadata?: Record<string, unknown>;
}

export interface WebSocketEnvelope<T = Record<string, unknown>> {
  type: string;
  data: T;
  timestamp: string;
}

export interface ApiErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    details?: unknown;
  };
  timestamp?: string;
}

export type AIProviderId = 'gemini' | 'groq' | 'openrouter' | 'ollama';

export interface AIProviderStatus {
  provider: AIProviderId;
  display_name?: string;
  requires_api_key?: boolean;
  configured: boolean;
  valid?: boolean;
  status: string;
  message: string;
  default_model: string;
  required_env_vars: string[];
  models?: string[];
}

export interface AIConfigResponse {
  active_provider: AIProviderId;
  active_model: string;
  fallback_enabled: boolean;
  fallback_providers: AIProviderId[];
  temperature: number;
  max_tokens: number;
  timeout_seconds: number;
  max_retries: number;
  updated_at: string;
  providers: AIProviderStatus[];
}

export interface UpdateAIConfigInput {
  active_provider?: AIProviderId;
  active_model?: string;
  fallback_enabled?: boolean;
  fallback_providers?: AIProviderId[];
  temperature?: number;
  max_tokens?: number;
  timeout_seconds?: number;
  max_retries?: number;
}

export interface TokenUsage {
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
}

export interface ToolEventItem {
  name: string;
  arguments: Record<string, unknown>;
  output: string;
}

export interface ConversationSummary {
  id: string;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ChatMessageItem {
  id: number;
  role: 'system' | 'user' | 'assistant' | 'tool';
  content: string;
  provider?: string | null;
  model?: string | null;
  tool_events?: ToolEventItem[];
  usage?: TokenUsage;
  created_at: string;
}

export interface ConversationDetail {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  messages: ChatMessageItem[];
}

export interface AIUsageSummary {
  total_requests: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_tokens: number;
  by_provider: {
    provider: string;
    requests: number;
    total_tokens: number;
  }[];
  recent: {
    id: number;
    conversation_id: string | null;
    provider: string;
    model: string;
    prompt_tokens: number | null;
    completion_tokens: number | null;
    total_tokens: number | null;
    latency_ms: number;
    status: string;
    error_message: string | null;
    created_at: string;
  }[];
}

export type MemoryCategory = 'preference' | 'fact' | 'project' | 'conversation';

export interface MemoryItem {
  id: number;
  category: MemoryCategory;
  memory_key: string | null;
  content: string;
  tags: string[];
  source: string;
  approved: boolean;
  importance: number;
  access_count: number;
  last_accessed_at: string | null;
  created_at: string;
  updated_at: string;
  relevance_score?: number;
}

export interface MemorySettings {
  memory_enabled: boolean;
  semantic_search_enabled: boolean;
  max_context_items: number;
  vector_index_count: number;
  updated_at: string;
}

export interface SaveMemoryInput {
  category: MemoryCategory;
  content: string;
  memory_key?: string;
  tags?: string[];
  source?: string;
  approved?: boolean;
  importance?: number;
}

export interface SaveMemoryResponse {
  action: 'created' | 'updated' | 'deduplicated';
  deduplicated: boolean;
  memory: MemoryItem;
}

export interface ConversationHistoryMatch {
  id: number;
  conversation_id: string;
  role: string;
  content: string;
  created_at: string;
}

export type STTEngineId = 'faster_whisper' | 'groq_whisper' | 'openai_whisper' | 'browser_speech';
export type TTSEngineId =
  | 'kokoro'
  | 'elevenlabs'
  | 'google_tts'
  | 'edge_tts'
  | 'openai_tts'
  | 'piper'
  | 'browser_tts';
export type VoiceProfileId = 'jarvis_british_male' | 'tactical_baritone' | 'egyptian_arabic_male';

export interface VoiceEngineStatus {
  engine: string;
  kind: 'stt' | 'tts';
  display_name: string;
  available: boolean;
  local: boolean;
  status: string;
  message: string;
  required_setup: string[];
  supports_pitch?: boolean;
  supports_ssml?: boolean;
}

export interface VoiceCatalogOption {
  voice_id: string;
  engine: TTSEngineId;
  display_name: string;
  accent: string;
  gender: string;
  tone: string;
  language: string;
  local: boolean;
  requires_api_key: boolean;
  available: boolean;
  status: string;
  status_message: string;
  required_setup: string[];
  supports_pitch: boolean;
  supports_ssml: boolean;
}

export interface VoiceProfileMeta {
  id: VoiceProfileId;
  label: string;
  description: string;
}

export interface VoiceSettings {
  stt_engine: STTEngineId;
  tts_engine: TTSEngineId;
  voice_id: string;
  voice_profile: VoiceProfileId;
  language: string;
  speech_speed: number;
  pitch_semitones: number;
  volume: number;
  eq_enabled: boolean;
  input_mode: 'push_to_talk' | 'vad';
  vad_sensitivity: number;
  interruptible: boolean;
  updated_at: string;
  engines: {
    stt: VoiceEngineStatus[];
    tts: VoiceEngineStatus[];
  };
  catalog?: VoiceCatalogOption[];
  audition_sample_text?: string;
  benchmark_sentences?: string[];
  profiles: VoiceProfileMeta[];
}

export interface AuditionResponse {
  engine: string;
  voice_id: string;
  sample_text: string;
  mime_type: string;
  audio_base64: string;
  duration_seconds: number | null;
  sample_rate: number | null;
  dsp_applied: boolean;
  latency_ms: number | null;
}

export interface CompareCandidateResult {
  engine: string;
  voice_id: string;
  available: boolean;
  error: string | null;
  avg_latency_ms: number | null;
  samples: AuditionResponse[];
}

export interface CompareVoicesResponse {
  sentences: string[];
  candidates: CompareCandidateResult[];
}

export interface VoiceConverseResponse {
  transcript: string;
  stt_engine: string;
  detected_language: string | null;
  conversation_id: string;
  message_id: number;
  response_text: string;
  ai_provider: string;
  ai_model: string;
  tool_events: ToolEventItem[];
  usage: TokenUsage;
  tts_engine: string | null;
  voice_name: string | null;
  audio_base64: string | null;
  audio_mime_type: string | null;
  tts_error: string | null;
}

// Phase 7: Windows PC Agent Types
export interface PCAllowedApp {
  id: string;
  label: string;
  executable: string;
  category: string;
  safe_tier: string;
}

export interface PCConfiguredGame {
  id: string;
  name: string;
  target: string;
}

export interface PCPredefinedPowerShell {
  id: string;
  label: string;
  description: string;
}

export interface PCApprovedScript {
  name: string;
  extension: string;
  path: string;
}

export interface PCAgentStatusResponse {
  emergency_stopped: boolean;
  stop_reason: string | null;
  updated_at: string;
  cloud_mode?: boolean;
  pc_control_available?: boolean;
  token_ephemeral: boolean;
  allowed_apps: PCAllowedApp[];
  configured_games: PCConfiguredGame[];
  allowed_domains: string[];
  allowed_dirs: string[];
  predefined_powershell: PCPredefinedPowerShell[];
  approved_scripts: PCApprovedScript[];
  pending_confirmations_count: number;
  total_logs_count: number;
}

export interface PCProcessItem {
  pid: number;
  name: string;
  status: string;
  cpu_percent: number;
  memory_mb: number;
}

export interface PCDiskItem {
  device: string;
  mountpoint: string;
  fstype: string;
  total_gb: number;
  used_gb: number;
  free_gb: number;
  percent: number;
}

export interface PCTemperatureSensor {
  sensor: string;
  label: string;
  current_c: number;
  high_c: number | null;
}

export interface PCTelemetryResponse {
  captured_at: string;
  hostname: string;
  os: string;
  uptime_seconds: number;
  emergency_stopped: boolean;
  cpu: {
    percent: number;
    logical_cores: number;
    physical_cores: number;
    frequency_mhz: number | null;
  };
  memory: {
    percent: number;
    used_gb: number;
    available_gb: number;
    total_gb: number;
  };
  gpu: {
    available: boolean;
    name?: string;
    utilization_percent?: number | null;
    memory_used_mb?: number | null;
    memory_total_mb?: number | null;
    memory_percent?: number | null;
    temperature_c?: number | null;
    message?: string;
  };
  disks: PCDiskItem[];
  network: {
    connected: boolean;
    bytes_sent_mb: number;
    bytes_recv_mb: number;
    packets_sent: number;
    packets_recv: number;
    active_interfaces: Array<{ name: string; is_up: boolean; speed_mbps: number }>;
  };
  temperatures: {
    available: boolean;
    sensors: PCTemperatureSensor[];
    message: string | null;
  };
  processes: PCProcessItem[];
}

export interface PCWindowItem {
  hwnd: number;
  title: string;
  pid: number;
  process_name: string;
}

export interface PCFileSearchItem {
  name: string;
  path: string;
  type: 'file' | 'folder';
  extension?: string;
}

export interface PCFileReadResponse {
  path: string;
  name: string;
  size_bytes: number;
  truncated: boolean;
  content: string;
}

export interface PCConfirmationItem {
  id: string;
  action: string;
  category: string;
  target: string;
  params: Record<string, unknown>;
  summary: string;
  status: 'pending' | 'approved' | 'rejected';
  created_at: string;
  resolved_at: string | null;
}

export interface PCSensitiveActionResponse {
  status: 'pending_confirmation' | 'executed' | 'rejected';
  confirmation: PCConfirmationItem;
  result?: Record<string, unknown>;
}

export interface PCActionLogItem {
  id: number;
  action: string;
  category: string;
  target: string;
  status: string;
  actor: string;
  requires_confirmation: boolean;
  details: Record<string, unknown> | null;
  created_at: string;
}

// Phase 8: Official Meta WhatsApp Cloud API Types
export interface WhatsAppCredentialFlags {
  enabled: boolean;
  access_token_configured: boolean;
  phone_number_id_configured: boolean;
  verify_token_configured: boolean;
  app_secret_configured: boolean;
  business_account_id_configured: boolean;
}

export interface WhatsAppStatusResponse {
  operational: boolean;
  graph_version: string;
  webhook_path: string;
  default_template_name: string;
  default_template_language: string;
  credentials: WhatsAppCredentialFlags;
  missing_env_vars: string[];
  approved_contacts_count: number;
  total_contacts_count: number;
  pending_schedules_count: number;
  total_messages_count: number;
}

export interface WhatsAppVerifyConnectionResponse {
  connected: boolean;
  graph_version: string;
  phone_number_id: string;
  display_phone_number: string | null;
  verified_name: string | null;
  quality_rating: string | null;
}

export interface WhatsAppContactItem {
  wa_id: string;
  display_name: string | null;
  approved: boolean;
  opted_in: boolean;
  conversation_id: string | null;
  within_24h_window: boolean;
  window_expires_at: string | null;
  last_inbound_at: string | null;
  updated_at: string;
}

export interface WhatsAppMessageLogItem {
  id: number;
  wa_message_id: string | null;
  wa_id: string;
  direction: 'inbound' | 'outbound';
  message_type: string;
  body: string;
  template_name: string | null;
  status: string;
  ai_provider: string | null;
  error_message: string | null;
  created_at: string;
}

export interface WhatsAppScheduledItem {
  id: string;
  wa_id: string;
  kind: 'reminder' | 'notification';
  title: string;
  message: string;
  use_template: boolean;
  template_name: string | null;
  template_language: string;
  cron_interval_minutes: number | null;
  next_run_at: string;
  last_run_at: string | null;
  status: string;
  last_error: string | null;
  created_at: string;
}

// Phase 9: Mobile Companion & Device Pairing Types
export interface MobileTransportInfoResponse {
  require_https_remote: boolean;
  request_is_loopback: boolean;
  request_protocol: string;
  secure_transport_ok: boolean;
  public_base_url: string | null;
  pwa_manifest_path: string;
  capacitor_compatible: boolean;
}

export interface MobilePairInitiateResponse {
  pairing_id: string;
  pairing_code: string;
  expires_at: string;
  ttl_seconds: number;
  can_monitor_pc: boolean;
  can_control_pc: boolean;
  pairing_url: string | null;
}

export interface PairedDeviceItem {
  id: string;
  device_name: string;
  platform: string;
  token_prefix: string;
  can_monitor_pc: boolean;
  can_control_pc: boolean;
  revoked: boolean;
  last_ip: string | null;
  last_seen_at: string | null;
  created_at: string;
}

export interface MobilePairCompleteResponse {
  device: PairedDeviceItem;
  device_token: string;
  header: string;
}

// Phase 10: Persistent Automation Engine Types
export interface AutomationStatusResponse {
  scheduler_running: boolean;
  default_timezone: string;
  default_cpu_temp_threshold: number;
  threshold_poll_seconds: number;
  active_count: number;
  awaiting_confirmation_count: number;
  total_tasks: number;
}

export interface AutomationTaskItem {
  id: string;
  title: string;
  description: string | null;
  natural_command: string | null;
  kind: string;
  trigger_type: string;
  timezone: string;
  run_at: string | null;
  cron_expr: string | null;
  interval_minutes: number | null;
  condition_metric: string | null;
  condition_operator: string;
  condition_threshold: number | null;
  cooldown_minutes: number;
  action_type: string;
  action_params: Record<string, unknown>;
  delivery_channel: string;
  whatsapp_number: string | null;
  requires_confirmation: boolean;
  status: string;
  next_run_at: string | null;
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
  run_count: number;
  created_at: string;
  updated_at: string;
}

export interface AutomationHistoryItem {
  id: number;
  task_id: string;
  task_title: string;
  trigger_source: string;
  status: string;
  summary: string;
  details: Record<string, unknown> | null;
  delivered_channels: string | null;
  executed_at: string;
}

// Phase 11: Web Intelligence Types
export interface WebSearchProviderStatus {
  id: string;
  display_name: string;
  configured: boolean;
  requires_api_key: boolean;
  required_env_vars: string[];
  status: 'configured' | 'missing_credentials';
}

export interface WebSearchStatusResponse {
  operational: boolean;
  active_provider: string;
  fallback_enabled: boolean;
  fallback_providers: string[];
  max_results: number;
  providers: WebSearchProviderStatus[];
  message: string;
}

export interface WebSearchSourceItem {
  title: string;
  url: string;
  domain: string;
  snippet: string;
  published_at: string | null;
  score?: number | null;
}

export interface WebRetrievedFact {
  fact: string;
  source_title: string;
  source_url: string;
  published_at: string | null;
}

export interface WebResearchRecordItem {
  id: number;
  query: string;
  mode: 'search' | 'summarize' | 'research';
  provider: string | null;
  freshness: string;
  retrieved_facts: WebRetrievedFact[];
  ai_reasoning: string | null;
  unverified_information: string[];
  sources: WebSearchSourceItem[];
  status: string;
  error_message: string | null;
  latency_ms: number;
  created_at: string;
}
