import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App';
import { ASSISTANT_STATES, HUD_SECTIONS } from '../types/hud';

class MockWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  static instances: MockWebSocket[] = [];

  public readyState = MockWebSocket.CONNECTING;
  public onopen: (() => void) | null = null;
  public onmessage: ((event: MessageEvent<string>) => void) | null = null;
  public onerror: (() => void) | null = null;
  public onclose: (() => void) | null = null;
  public sentMessages: string[] = [];

  constructor(public readonly url: string) {
    MockWebSocket.instances.push(this);
    queueMicrotask(() => {
      this.readyState = MockWebSocket.OPEN;
      this.onopen?.();
      this.onmessage?.(
        new MessageEvent('message', {
          data: JSON.stringify({
            type: 'system.welcome',
            data: { client_id: 'test-client-1', active_connections: 1 },
            timestamp: '2026-12-09T12:00:00Z',
          }),
        })
      );
    });
  }

  send(data: string) {
    this.sentMessages.push(data);
  }

  close() {
    this.readyState = MockWebSocket.CLOSED;
    this.onclose?.();
  }
}

class MockMediaRecorder {
  public state: 'inactive' | 'recording' = 'inactive';
  public mimeType = 'audio/webm';
  public ondataavailable: ((ev: { data: Blob }) => void) | null = null;
  public onstop: (() => void) | null = null;

  start() {
    this.state = 'recording';
  }

  stop() {
    this.state = 'inactive';
    this.ondataavailable?.({ data: new Blob(['mock'], { type: 'audio/webm' }) });
    this.onstop?.();
  }
}

describe('App Phase 2 HUD', () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket);
    vi.stubGlobal('MediaRecorder', MockMediaRecorder);
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockResolvedValue({
          getTracks: () => [{ stop: vi.fn() }],
        }),
      },
    });

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/health')) {
        return new Response(
          JSON.stringify({
            status: 'healthy',
            app_name: 'JARVIS',
            version: '0.1.0',
            environment: 'development',
            uptime_seconds: 5.2,
            timestamp: '2026-12-09T12:00:00Z',
            database: { status: 'connected', dialect: 'sqlite', latency_ms: 0.35 },
            websocket: { active_connections: 1 },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/system/info')) {
        return new Response(
          JSON.stringify({
            app_name: 'JARVIS',
            version: '0.1.0',
            environment: 'development',
            python_version: '3.15.0',
            platform: 'Windows 11',
            uptime_seconds: 5.2,
            active_ws_clients: 1,
            timestamp: '2026-12-09T12:00:00Z',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/system/events') && (!init || init.method === undefined)) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              event_type: 'system.startup',
              source: 'backend',
              message: 'JARVIS v0.1.0 started',
              metadata: null,
              created_at: '2026-12-09T12:00:00Z',
            },
          ]),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/system/events') && init?.method === 'POST') {
        return new Response(
          JSON.stringify({
            id: 2,
            event_type: 'ui.diagnostic',
            source: 'frontend',
            message: 'Manual check',
            metadata: null,
            created_at: '2026-12-09T12:01:00Z',
          }),
          { status: 201, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/ai/config') && (!init || init.method === undefined)) {
        return new Response(
          JSON.stringify({
            active_provider: 'gemini',
            active_model: 'gemini-2.5-flash',
            fallback_enabled: true,
            fallback_providers: ['groq', 'openrouter', 'ollama'],
            temperature: 0.7,
            max_tokens: 2048,
            timeout_seconds: 30,
            max_retries: 2,
            updated_at: '2026-12-09T12:00:00Z',
            providers: [
              {
                provider: 'gemini',
                display_name: 'Google Gemini',
                requires_api_key: true,
                configured: false,
                default_model: 'gemini-2.5-flash',
                required_env_vars: ['GEMINI_API_KEY'],
                status: 'missing_credentials',
                message: 'Set GEMINI_API_KEY in .env to enable Google Gemini.',
              },
              {
                provider: 'groq',
                display_name: 'Groq',
                requires_api_key: true,
                configured: false,
                default_model: 'llama-3.3-70b-versatile',
                required_env_vars: ['GROQ_API_KEY'],
                status: 'missing_credentials',
                message: 'Set GROQ_API_KEY in .env to enable Groq.',
              },
              {
                provider: 'openrouter',
                display_name: 'OpenRouter',
                requires_api_key: true,
                configured: false,
                default_model: 'meta-llama/llama-3.3-70b-instruct',
                required_env_vars: ['OPENROUTER_API_KEY'],
                status: 'missing_credentials',
                message: 'Set OPENROUTER_API_KEY in .env to enable OpenRouter.',
              },
              {
                provider: 'ollama',
                display_name: 'Ollama (Local)',
                requires_api_key: false,
                configured: true,
                default_model: 'llama3.2',
                required_env_vars: ['OLLAMA_BASE_URL'],
                status: 'configured',
                message: 'Ollama (Local) credentials/URL configured.',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/ai/config') && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            active_provider: body.active_provider ?? 'groq',
            active_model: body.active_model ?? 'llama-3.3-70b-versatile',
            fallback_enabled: body.fallback_enabled ?? true,
            fallback_providers: body.fallback_providers ?? ['openrouter', 'ollama'],
            temperature: body.temperature ?? 0.7,
            max_tokens: 2048,
            timeout_seconds: body.timeout_seconds ?? 30,
            max_retries: body.max_retries ?? 2,
            updated_at: '2026-12-09T12:05:00Z',
            providers: [],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/ai/providers/') && url.endsWith('/validate')) {
        return new Response(
          JSON.stringify({
            provider: 'gemini',
            configured: false,
            valid: false,
            status: 'missing_credentials',
            message: 'Set GEMINI_API_KEY in .env to enable Google Gemini.',
            required_env_vars: ['GEMINI_API_KEY'],
            models: ['gemini-2.5-flash'],
            default_model: 'gemini-2.5-flash',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/ai/conversations')) {
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }

      if (url.includes('/api/v1/ai/usage')) {
        return new Response(
          JSON.stringify({
            total_requests: 1,
            total_prompt_tokens: 20,
            total_completion_tokens: 10,
            total_tokens: 30,
            by_provider: [{ provider: 'groq', requests: 1, total_tokens: 30 }],
            recent: [],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/ai/chat/stream')) {
        const sse = [
          'event: meta\ndata: {"conversation_id":"conv-1","provider":"groq","model":"llama-3.3-70b-versatile","fallback_used":false,"attempted_providers":["groq"]}',
          'event: delta\ndata: {"text":"أهلاً بك يا فندم. الأنظمة تعمل بكفاءة."}',
          'event: done\ndata: {"conversation_id":"conv-1","message_id":9,"provider":"groq","model":"llama-3.3-70b-versatile","fallback_used":false,"tool_events":[],"usage":{"prompt_tokens":12,"completion_tokens":8,"total_tokens":20},"latency_ms":15.0}',
          '',
        ].join('\n\n');
        return new Response(sse, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        });
      }

      if (url.endsWith('/api/v1/memory/settings') && (!init || init.method === undefined)) {
        return new Response(
          JSON.stringify({
            memory_enabled: true,
            semantic_search_enabled: true,
            max_context_items: 6,
            vector_index_count: 1,
            updated_at: '2026-12-09T12:00:00Z',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/memory/settings') && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            memory_enabled: body.memory_enabled ?? true,
            semantic_search_enabled: body.semantic_search_enabled ?? true,
            max_context_items: body.max_context_items ?? 6,
            vector_index_count: 1,
            updated_at: '2026-12-09T12:05:00Z',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/memory') && (!init || init.method === undefined)) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              category: 'preference',
              memory_key: 'language',
              content: 'User speaks English and Egyptian Arabic.',
              tags: ['language'],
              source: 'user',
              approved: true,
              importance: 8,
              access_count: 2,
              last_accessed_at: null,
              created_at: '2026-12-09T12:00:00Z',
              updated_at: '2026-12-09T12:00:00Z',
            },
          ]),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/memory') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            action: 'created',
            deduplicated: false,
            memory: {
              id: 2,
              category: body.category,
              memory_key: body.memory_key ?? null,
              content: body.content,
              tags: [],
              source: 'user',
              approved: true,
              importance: body.importance ?? 5,
              access_count: 0,
              last_accessed_at: null,
              created_at: '2026-12-09T12:01:00Z',
              updated_at: '2026-12-09T12:01:00Z',
            },
          }),
          { status: 201, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/memory/') && init?.method === 'DELETE') {
        return new Response(null, { status: 204 });
      }

      if (url.endsWith('/api/v1/voice/settings') && (!init || init.method === undefined)) {
        return new Response(
          JSON.stringify({
            stt_engine: 'faster_whisper',
            tts_engine: 'kokoro',
            voice_id: 'bm_george',
            voice_profile: 'jarvis_british_male',
            language: 'auto',
            speech_speed: 0.95,
            pitch_semitones: -0.5,
            volume: 0.9,
            eq_enabled: true,
            input_mode: 'push_to_talk',
            vad_sensitivity: 0.35,
            interruptible: true,
            updated_at: '2026-12-09T12:00:00Z',
            audition_sample_text: 'Good evening, sir. All systems are operating normally.',
            benchmark_sentences: [
              'Good evening, sir. All systems are operating normally.',
              'Certainly. Opening your requested application.',
            ],
            engines: {
              stt: [
                {
                  engine: 'faster_whisper',
                  kind: 'stt',
                  display_name: 'Faster-Whisper (Local)',
                  available: false,
                  local: true,
                  status: 'unavailable',
                  message: 'Not installed on Python 3.15',
                  required_setup: [],
                },
              ],
              tts: [
                {
                  engine: 'kokoro',
                  kind: 'tts',
                  display_name: 'Kokoro TTS (Local Cinematic)',
                  available: true,
                  local: true,
                  status: 'ready',
                  message: 'Kokoro v1.0 ONNX ready locally.',
                  required_setup: [],
                  supports_pitch: false,
                  supports_ssml: false,
                },
              ],
            },
            catalog: [
              {
                voice_id: 'bm_george',
                engine: 'kokoro',
                display_name: 'George (British Male)',
                accent: 'British (RP)',
                gender: 'Male',
                tone: 'Mature, warm, refined',
                language: 'en-GB',
                local: true,
                requires_api_key: false,
                available: true,
                status: 'ready',
                status_message: 'Ready',
                required_setup: [],
                supports_pitch: false,
                supports_ssml: false,
              },
              {
                voice_id: 'bm_lewis',
                engine: 'kokoro',
                display_name: 'Lewis (British Male)',
                accent: 'British (RP)',
                gender: 'Male',
                tone: 'Deep, calm, authoritative',
                language: 'en-GB',
                local: true,
                requires_api_key: false,
                available: true,
                status: 'ready',
                status_message: 'Ready',
                required_setup: [],
                supports_pitch: false,
                supports_ssml: false,
              },
            ],
            profiles: [
              {
                id: 'jarvis_british_male',
                label: 'JARVIS British Baritone (Original)',
                description: 'Sophisticated British male voice.',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/voice/settings') && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body));
        return new Response(
          JSON.stringify({
            stt_engine: body.stt_engine ?? 'groq_whisper',
            tts_engine: body.tts_engine ?? 'kokoro',
            voice_id: body.voice_id ?? 'bm_george',
            voice_profile: body.voice_profile ?? 'jarvis_british_male',
            language: body.language ?? 'auto',
            speech_speed: body.speech_speed ?? 0.95,
            pitch_semitones: body.pitch_semitones ?? -0.5,
            volume: body.volume ?? 0.9,
            eq_enabled: body.eq_enabled ?? true,
            input_mode: body.input_mode ?? 'push_to_talk',
            vad_sensitivity: body.vad_sensitivity ?? 0.35,
            interruptible: body.interruptible ?? true,
            updated_at: '2026-12-09T12:05:00Z',
            engines: { stt: [], tts: [] },
            catalog: [
              {
                voice_id: 'bm_george',
                engine: 'kokoro',
                display_name: 'George (British Male)',
                accent: 'British (RP)',
                gender: 'Male',
                tone: 'Mature, warm, refined',
                language: 'en-GB',
                local: true,
                requires_api_key: false,
                available: true,
                status: 'ready',
                status_message: 'Ready',
                required_setup: [],
                supports_pitch: false,
                supports_ssml: false,
              },
            ],
            profiles: [],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/voice/audition')) {
        return new Response(
          JSON.stringify({
            engine: 'kokoro',
            voice_id: 'bm_george',
            sample_text: 'Good evening, sir. All systems are operating normally.',
            mime_type: 'audio/wav',
            audio_base64: 'UklGRg==',
            duration_seconds: 2.8,
            sample_rate: 24000,
            dsp_applied: true,
            latency_ms: 180.5,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/voice/compare')) {
        return new Response(
          JSON.stringify({
            sentences: ['Good evening, sir. All systems are operating normally.'],
            candidates: [
              {
                engine: 'kokoro',
                voice_id: 'bm_george',
                available: true,
                error: null,
                avg_latency_ms: 210.0,
                samples: [
                  {
                    engine: 'kokoro',
                    voice_id: 'bm_george',
                    sample_text: 'Good evening, sir. All systems are operating normally.',
                    mime_type: 'audio/wav',
                    audio_base64: 'UklGRg==',
                    duration_seconds: 2.8,
                    sample_rate: 24000,
                    dsp_applied: true,
                    latency_ms: 210.0,
                  },
                ],
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/voice/converse-text')) {
        const body = JSON.parse(String(init?.body ?? '{}'));
        return new Response(
          JSON.stringify({
            transcript: body.text,
            stt_engine: 'text_fallback',
            detected_language: 'en',
            conversation_id: 'voice-conv-1',
            message_id: 22,
            response_text: 'Good evening, sir. All systems are online.',
            ai_provider: 'groq',
            ai_model: 'llama-3.3-70b-versatile',
            tool_events: [],
            usage: { prompt_tokens: 15, completion_tokens: 9, total_tokens: 24 },
            tts_engine: 'edge_tts',
            voice_name: 'en-GB-RyanNeural',
            audio_base64: null,
            audio_mime_type: null,
            tts_error: null,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/pc/session')) {
        return new Response(
          JSON.stringify({
            token: 'local-test-pc-token',
            header: 'X-Jarvis-PC-Token',
            ephemeral: true,
            transport: 'loopback_only',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/pc/status')) {
        return new Response(
          JSON.stringify({
            emergency_stopped: false,
            stop_reason: null,
            updated_at: '2026-12-09T12:00:00Z',
            token_ephemeral: true,
            allowed_apps: [
              {
                id: 'notepad',
                label: 'Notepad',
                executable: 'notepad.exe',
                category: 'utility',
                safe_tier: 'primary_safe',
              },
              {
                id: 'calculator',
                label: 'Calculator',
                executable: 'calc.exe',
                category: 'utility',
                safe_tier: 'primary_safe',
              },
            ],
            configured_games: [],
            allowed_domains: ['github.com', 'docs.python.org'],
            allowed_dirs: ['F:/Jarvis/data'],
            predefined_powershell: [
              {
                id: 'windows_version',
                label: 'Windows OS Build',
                description: 'Report Windows edition, version, and build.',
              },
            ],
            approved_scripts: [
              {
                name: 'system_summary.py',
                extension: '.py',
                path: 'F:/Jarvis/scripts/approved/system_summary.py',
              },
            ],
            pending_confirmations_count: 1,
            total_logs_count: 1,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/pc/telemetry')) {
        return new Response(
          JSON.stringify({
            captured_at: '2026-12-09T12:00:00Z',
            hostname: 'JARVIS-WIN11',
            os: 'Windows 11',
            uptime_seconds: 7200,
            emergency_stopped: false,
            cpu: { percent: 24.5, logical_cores: 16, physical_cores: 8, frequency_mhz: 3800 },
            memory: { percent: 41.2, used_gb: 13.2, available_gb: 18.8, total_gb: 32.0 },
            gpu: {
              available: true,
              name: 'NVIDIA RTX 4070',
              utilization_percent: 14.0,
              memory_used_mb: 1200,
              memory_total_mb: 12288,
              memory_percent: 9.8,
              temperature_c: 42.0,
            },
            disks: [
              {
                device: 'C:\\',
                mountpoint: 'C:\\',
                fstype: 'NTFS',
                total_gb: 500,
                used_gb: 210,
                free_gb: 290,
                percent: 42.0,
              },
            ],
            network: {
              connected: true,
              bytes_sent_mb: 48.2,
              bytes_recv_mb: 192.6,
              packets_sent: 1000,
              packets_recv: 2500,
              active_interfaces: [{ name: 'Ethernet', is_up: true, speed_mbps: 1000 }],
            },
            temperatures: {
              available: true,
              sensors: [{ sensor: 'nvidia-smi', label: 'NVIDIA RTX 4070', current_c: 42.0, high_c: null }],
              message: null,
            },
            processes: [{ pid: 4012, name: 'python.exe', status: 'running', cpu_percent: 5.4, memory_mb: 98.2 }],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/pc/confirmations?status=')) {
        return new Response(
          JSON.stringify({
            confirmations: [
              {
                id: 'conf-1',
                action: 'delete_file',
                category: 'files',
                target: 'F:/Jarvis/data/temp.txt',
                params: {},
                summary: "Permanently delete file 'F:/Jarvis/data/temp.txt'",
                status: 'pending',
                created_at: '2026-12-09T12:00:00Z',
                resolved_at: null,
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/pc/windows')) {
        return new Response(
          JSON.stringify({
            windows: [{ hwnd: 101, title: 'JARVIS Studio', pid: 4012, process_name: 'Code.exe' }],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/pc/logs')) {
        return new Response(
          JSON.stringify({
            logs: [
              {
                id: 1,
                action: 'open_app',
                category: 'apps',
                target: 'notepad',
                status: 'executed',
                actor: 'user',
                requires_confirmation: false,
                details: { pid: 9912 },
                created_at: '2026-12-09T12:00:00Z',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/pc/apps/open')) {
        return new Response(
          JSON.stringify({ app_id: 'notepad', label: 'Notepad', executable: 'notepad.exe', pid: 9912 }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/pc/emergency-stop')) {
        return new Response(
          JSON.stringify({ emergency_stopped: true, stop_reason: 'Operator activated HUD Emergency STOP', terminated_pids: [] }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/whatsapp/status')) {
        return new Response(
          JSON.stringify({
            operational: false,
            graph_version: 'v21.0',
            webhook_path: '/api/v1/whatsapp/webhook',
            default_template_name: 'jarvis_notification',
            default_template_language: 'en_US',
            credentials: {
              enabled: true,
              access_token_configured: false,
              phone_number_id_configured: false,
              verify_token_configured: false,
              app_secret_configured: false,
              business_account_id_configured: false,
            },
            missing_env_vars: [
              'WHATSAPP_ACCESS_TOKEN',
              'WHATSAPP_PHONE_NUMBER_ID',
              'WHATSAPP_VERIFY_TOKEN',
              'WHATSAPP_APP_SECRET',
            ],
            approved_contacts_count: 1,
            total_contacts_count: 1,
            pending_schedules_count: 1,
            total_messages_count: 0,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/whatsapp/contacts')) {
        return new Response(
          JSON.stringify({
            contacts: [
              {
                wa_id: '201001234567',
                display_name: 'Ahmed',
                approved: true,
                opted_in: true,
                conversation_id: 'conv-wa-1',
                within_24h_window: false,
                window_expires_at: null,
                last_inbound_at: null,
                updated_at: '2026-12-09T12:00:00Z',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/whatsapp/schedules')) {
        return new Response(
          JSON.stringify({
            schedules: [
              {
                id: 'sched-1',
                wa_id: '201001234567',
                kind: 'reminder',
                title: 'System Check',
                message: 'Inspect telemetry',
                use_template: true,
                template_name: 'jarvis_notification',
                template_language: 'en_US',
                cron_interval_minutes: null,
                next_run_at: '2026-12-09T13:00:00Z',
                last_run_at: null,
                status: 'pending',
                last_error: null,
                created_at: '2026-12-09T12:00:00Z',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/whatsapp/messages')) {
        return new Response(JSON.stringify({ messages: [] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }

      if (url.endsWith('/api/v1/mobile/info')) {
        return new Response(
          JSON.stringify({
            require_https_remote: true,
            request_is_loopback: true,
            request_protocol: 'http',
            secure_transport_ok: true,
            public_base_url: 'https://jarvis.example.com',
            pwa_manifest_path: '/manifest.webmanifest',
            capacitor_compatible: true,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/mobile/devices')) {
        return new Response(
          JSON.stringify({
            devices: [
              {
                id: 'dev-1',
                device_name: 'Pixel 9 Pro',
                platform: 'android_pwa',
                token_prefix: 'jmob_abc123',
                can_monitor_pc: true,
                can_control_pc: false,
                revoked: false,
                last_ip: '203.0.113.10',
                last_seen_at: '2026-12-09T12:00:00Z',
                created_at: '2026-12-09T11:00:00Z',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/mobile/pair/initiate')) {
        return new Response(
          JSON.stringify({
            pairing_id: 'pair-1',
            pairing_code: 'ABCD-2345',
            expires_at: '2026-12-09T12:05:00Z',
            ttl_seconds: 300,
            can_monitor_pc: true,
            can_control_pc: true,
            pairing_url: 'https://jarvis.example.com/?pair=ABCD-2345',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/automation/status')) {
        return new Response(
          JSON.stringify({
            scheduler_running: true,
            default_timezone: 'Africa/Cairo',
            default_cpu_temp_threshold: 80,
            threshold_poll_seconds: 30,
            active_count: 1,
            awaiting_confirmation_count: 0,
            total_tasks: 1,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/automation/tasks') && (!init || init.method === undefined)) {
        return new Response(
          JSON.stringify({
            tasks: [
              {
                id: 'auto-1',
                title: 'Daily Summary (22:00 Africa/Cairo)',
                description: 'Send me a daily summary at 10 PM.',
                natural_command: 'Send me a daily summary at 10 PM.',
                kind: 'daily_summary',
                trigger_type: 'cron',
                timezone: 'Africa/Cairo',
                run_at: null,
                cron_expr: '0 22 * * *',
                interval_minutes: null,
                condition_metric: null,
                condition_operator: 'gt',
                condition_threshold: null,
                cooldown_minutes: 15,
                action_type: 'daily_summary',
                action_params: {},
                delivery_channel: 'both',
                whatsapp_number: null,
                requires_confirmation: false,
                status: 'active',
                next_run_at: '2026-12-09T20:00:00Z',
                last_run_at: null,
                last_status: null,
                last_error: null,
                run_count: 0,
                created_at: '2026-12-09T12:00:00Z',
                updated_at: '2026-12-09T12:00:00Z',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/automation/history')) {
        return new Response(
          JSON.stringify({
            history: [
              {
                id: 1,
                task_id: 'auto-1',
                task_title: 'Daily Summary (22:00 Africa/Cairo)',
                trigger_source: 'manual',
                status: 'executed',
                summary: 'JARVIS Daily Summary — Host JARVIS-WIN11: CPU 24.5%, RAM 41.2%.',
                details: null,
                delivered_channels: 'hud',
                executed_at: '2026-12-09T12:00:00Z',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/automation/parse')) {
        return new Response(
          JSON.stringify({
            parsed: { title: 'Reminder: Remind me tomorrow at 9 AM.', trigger_type: 'date' },
            created_task: {
              id: 'auto-2',
              title: 'Reminder: Remind me tomorrow at 9 AM.',
              trigger_type: 'date',
              timezone: 'Africa/Cairo',
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.endsWith('/api/v1/web/status')) {
        return new Response(
          JSON.stringify({
            operational: false,
            active_provider: 'tavily',
            fallback_enabled: true,
            fallback_providers: ['brave', 'serper', 'searxng'],
            max_results: 5,
            providers: [
              {
                id: 'tavily',
                display_name: 'Tavily Search API',
                configured: false,
                requires_api_key: true,
                required_env_vars: ['TAVILY_API_KEY'],
                status: 'missing_credentials',
              },
            ],
            message: 'Web search is unavailable: no active or fallback search provider is configured in .env.',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      if (url.includes('/api/v1/web/history')) {
        return new Response(JSON.stringify({ history: [] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }

      if (url.endsWith('/api/v1/web/search')) {
        return new Response(
          JSON.stringify({
            error: {
              code: 'WEB_SEARCH_UNAVAILABLE',
              message: 'Web search is unavailable because no configured search provider is ready.',
            },
          }),
          { status: 503, headers: { 'Content-Type': 'application/json' } }
        );
      }

      return new Response('{}', { status: 404 });
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('renders Main Dashboard widgets and live Phase 1 telemetry', async () => {
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText(/JARVIS v0.1.0 started/i)).toBeInTheDocument();
      expect(screen.getByText(/WS CONNECTED/i)).toBeInTheDocument();
    });

    expect(screen.getByTestId('jarvis-core')).toHaveAttribute('data-state', 'IDLE');
    expect(screen.getByText(/Assistant Status/i)).toBeInTheDocument();
    expect(screen.getByText(/Conversation Preview/i)).toBeInTheDocument();
    expect(screen.getByText(/CPU Utilization/i)).toBeInTheDocument();
    expect(screen.getByText(/GPU Compute/i)).toBeInTheDocument();
    expect(screen.getByText(/RAM Allocation/i)).toBeInTheDocument();
    expect(screen.getByText(/Date & Time/i)).toBeInTheDocument();
    expect(screen.getByText(/Notifications/i)).toBeInTheDocument();
    expect(screen.getByText(/Recent Activity/i)).toBeInTheDocument();
  });

  it('switches across all 6 UI states and toggles microphone listening', async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByText(/WS CONNECTED/i)).toBeInTheDocument();
    });

    const core = screen.getByTestId('jarvis-core');
    const stateGroup = screen.getByRole('group', { name: /Assistant UI States/i });

    for (const nextState of ASSISTANT_STATES) {
      fireEvent.click(within(stateGroup).getByRole('button', { name: nextState }));
      expect(core).toHaveAttribute('data-state', nextState);
    }

    fireEvent.click(screen.getByRole('button', { name: /Activate Microphone/i }));
    await waitFor(() => {
      expect(core).toHaveAttribute('data-state', 'LISTENING');
    });

    fireEvent.click(screen.getByRole('button', { name: /Stop Listening/i }));
    await waitFor(() => {
      expect(core).toHaveAttribute('data-state', 'IDLE');
    });
  });

  it('navigates cleanly across all 11 HUD sections and preserves Phase 1 controls', async () => {
    render(<App />);

    const sidebar = screen.getByRole('complementary', { name: /Primary HUD Navigation/i });

    for (const section of HUD_SECTIONS) {
      fireEvent.click(
        within(sidebar).getByRole('button', { name: new RegExp(`^${section.label}\\b`, 'i') })
      );
      await waitFor(() => {
        expect(screen.getByRole('heading', { name: section.label, level: 2 })).toBeInTheDocument();
      });
    }

    // Verify System Monitoring preserves Phase 1 HealthPanel + WebSocket ping
    fireEvent.click(within(sidebar).getByRole('button', { name: /System Monitoring/i }));
    await waitFor(() => {
      expect(screen.getByText(/SQLITE \(connected\)/i)).toBeInTheDocument();
      expect(screen.getByText(/Python 3.15.0/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Send Ping/i }));
    expect(MockWebSocket.instances[0]?.sentMessages).toContain('{"type":"ping"}');
  });

  it('supports responsive mobile drawer navigation', async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByText(/WS CONNECTED/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Open navigation menu/i }));
    const drawerNav = await screen.findByRole('navigation', { name: /Mobile Drawer Navigation/i });

    fireEvent.click(within(drawerNav).getByRole('button', { name: /WhatsApp/i }));
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'WhatsApp', level: 2 })).toBeInTheDocument();
      expect(
        screen.queryByRole('navigation', { name: /Mobile Drawer Navigation/i })
      ).not.toBeInTheDocument();
    });
  });

  it('streams real AI conversation responses and updates AI settings', async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByText(/WS CONNECTED/i)).toBeInTheDocument();
    });

    const sidebar = screen.getByRole('complementary', { name: /Primary HUD Navigation/i });
    fireEvent.click(within(sidebar).getByRole('button', { name: /^AI Conversation\b/i }));

    const input = await screen.findByPlaceholderText(/Message JARVIS/i);
    fireEvent.change(input, { target: { value: 'ازيك يا جارفيس؟' } });
    fireEvent.click(screen.getByRole('button', { name: /Send/i }));

    await waitFor(() => {
      expect(screen.getByText(/أهلاً بك يا فندم/i)).toBeInTheDocument();
    });

    fireEvent.click(within(sidebar).getByRole('button', { name: /^Settings\b/i }));
    const providerSelect = await screen.findByLabelText(/Active AI Provider/i);
    fireEvent.change(providerSelect, { target: { value: 'groq' } });
    fireEvent.click(screen.getByRole('button', { name: /Save AI Settings/i }));

    await waitFor(() => {
      expect(screen.getByText(/AI configuration saved to SQLite/i)).toBeInTheDocument();
    });
  });

  it('manages long-term memories and memory toggle in Memory HUD section', async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByText(/WS CONNECTED/i)).toBeInTheDocument();
    });

    const sidebar = screen.getByRole('complementary', { name: /Primary HUD Navigation/i });
    fireEvent.click(within(sidebar).getByRole('button', { name: /^Memory\b/i }));

    await waitFor(() => {
      expect(screen.getByText(/User speaks English and Egyptian Arabic/i)).toBeInTheDocument();
    });

    const contentInput = screen.getByPlaceholderText(/User prefers concise answers/i);
    fireEvent.change(contentInput, { target: { value: 'Project backend runs on FastAPI' } });
    fireEvent.click(screen.getByRole('button', { name: /Save Memory/i }));

    await waitFor(() => {
      expect(screen.getByText(/Memory saved to SQLite and indexed/i)).toBeInTheDocument();
    });

    const memSwitch = screen.getByRole('switch', { name: /Enable Long-Term Memory/i });
    fireEvent.click(memSwitch);
    await waitFor(() => {
      expect(screen.getByText(/Long-term memory disabled/i)).toBeInTheDocument();
    });
  });

  it('configures Voice Settings and executes fallback text voice conversation', async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByText(/WS CONNECTED/i)).toBeInTheDocument();
    });

    const sidebar = screen.getByRole('complementary', { name: /Primary HUD Navigation/i });
    fireEvent.click(within(sidebar).getByRole('button', { name: /^Voice Settings\b/i }));

    const sttSelect = await screen.findByLabelText(/STT Engine/i);
    fireEvent.change(sttSelect, { target: { value: 'groq_whisper' } });
    fireEvent.click(screen.getByRole('button', { name: /Save Selected Voice/i }));

    await waitFor(() => {
      expect(screen.getByText(/Saved permanent JARVIS voice/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Play preview bm_george/i }));
    await waitFor(() => {
      expect(screen.getByText(/Previewed bm_george \(kokoro\)/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Run 5-Sentence Comparison/i }));
    await waitFor(() => {
      expect(screen.getByText(/Avg 210ms/i)).toBeInTheDocument();
    });

    const fallbackInput = screen.getByPlaceholderText(/Fallback text input/i);
    fireEvent.change(fallbackInput, { target: { value: 'Status check' } });
    fireEvent.click(screen.getByRole('button', { name: /^Speak$/i }));

    await waitFor(() => {
      expect(screen.getByText(/Good evening, sir\. All systems are online\./i)).toBeInTheDocument();
    });
  });

  it('displays live PC telemetry and PC Agent Control Center with Emergency STOP', async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByText(/JARVIS-WIN11/i)).toBeInTheDocument();
    });

    const sidebar = screen.getByRole('complementary', { name: /Primary HUD Navigation/i });
    fireEvent.click(within(sidebar).getByRole('button', { name: /^System Monitoring\b/i }));

    await waitFor(() => {
      expect(screen.getAllByText(/NVIDIA RTX 4070/i).length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText(/python\.exe/i)).toBeInTheDocument();
    });

    fireEvent.click(within(sidebar).getByRole('button', { name: /^Automation\b/i }));

    await waitFor(() => {
      expect(screen.getByText(/Pending Confirmations \(1\)/i)).toBeInTheDocument();
      expect(screen.getAllByText(/Notepad/i).length).toBeGreaterThanOrEqual(1);
    });

    fireEvent.click(screen.getByRole('button', { name: /Emergency STOP/i }));
    await waitFor(() => {
      expect(screen.getByText(/EMERGENCY STOP activated/i)).toBeInTheDocument();
    });
  });

  it('displays official WhatsApp Cloud API credential status, contacts, schedules, and setup guide', async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByText(/WS CONNECTED/i)).toBeInTheDocument();
    });

    const sidebar = screen.getByRole('complementary', { name: /Primary HUD Navigation/i });
    fireEvent.click(within(sidebar).getByRole('button', { name: /^WhatsApp\b/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/Not Operational — Meta Cloud API Credentials Required in \.env/i)
      ).toBeInTheDocument();
      expect(screen.getAllByText(/201001234567/).length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText(/Outside 24h \(Template Only\)/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Meta Setup Guide/i }));
    expect(screen.getByText(/Official WhatsApp Cloud API Setup Guide/i)).toBeInTheDocument();
  });

  it('supports Android PWA Mobile Companion pairing, device authorization list, and bottom dock', async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByText(/WS CONNECTED/i)).toBeInTheDocument();
    });

    const bottomDock = screen.getByRole('navigation', { name: /Mobile Quick Navigation/i });
    fireEvent.click(within(bottomDock).getByRole('button', { name: /^Pair$/i }));

    await waitFor(() => {
      expect(screen.getByText(/Pixel 9 Pro/i)).toBeInTheDocument();
      expect(screen.getByText(/Install PWA on Android \(Capacitor-Ready\)/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Generate One-Time Pairing Code/i }));
    await waitFor(() => {
      expect(screen.getByText('ABCD-2345')).toBeInTheDocument();
    });
  });

  it('supports natural-language APScheduler tasks and execution history in Automation HUD', async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByText(/WS CONNECTED/i)).toBeInTheDocument();
    });

    const sidebar = screen.getByRole('complementary', { name: /Primary HUD Navigation/i });
    fireEvent.click(within(sidebar).getByRole('button', { name: /^Automation\b/i }));

    await waitFor(() => {
      expect(screen.getByText(/APSCHEDULER ENGINE \/\/ RUNNING/i)).toBeInTheDocument();
      expect(screen.getAllByText(/Daily Summary \(22:00 Africa\/Cairo\)/i).length).toBeGreaterThanOrEqual(1);
    });

    const nlInput = screen.getByPlaceholderText(/Natural language command/i);
    fireEvent.change(nlInput, { target: { value: 'Remind me tomorrow at 9 AM.' } });
    fireEvent.click(screen.getByRole('button', { name: /^Schedule$/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/Scheduled 'Reminder: Remind me tomorrow at 9 AM\.'/i)
      ).toBeInTheDocument();
    });
  });

  it('shows Web Search unavailable state clearly in Web Intelligence HUD when no provider configured', async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByText(/WS CONNECTED/i)).toBeInTheDocument();
    });

    const sidebar = screen.getByRole('complementary', { name: /Primary HUD Navigation/i });
    fireEvent.click(within(sidebar).getByRole('button', { name: /^Web Intelligence\b/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/Web Search Unavailable — Configure a Search Provider in \.env/i)
      ).toBeInTheDocument();
    });

    const searchInput = screen.getByPlaceholderText(/Search the internet for recent information/i);
    fireEvent.change(searchInput, { target: { value: 'FastAPI release' } });
    fireEvent.click(screen.getByRole('button', { name: /^Search$/i }));

    await waitFor(() => {
      expect(screen.getByText(/WEB_SEARCH_UNAVAILABLE/i)).toBeInTheDocument();
    });
  });
});
