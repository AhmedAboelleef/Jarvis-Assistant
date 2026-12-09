import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiClient, ApiClientError } from '../services/apiClient';
import { resolveWsUrl } from '../services/wsClient';

describe('apiClient', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('fetches health payload successfully', async () => {
    const mockHealth = {
      status: 'healthy',
      app_name: 'JARVIS',
      version: '0.1.0',
      environment: 'test',
      uptime_seconds: 12.5,
      timestamp: '2026-12-09T12:00:00Z',
      database: { status: 'connected', dialect: 'sqlite', latency_ms: 0.42 },
      websocket: { active_connections: 1 },
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify(mockHealth), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );

    const result = await apiClient.getHealth();
    expect(result.status).toBe('healthy');
    expect(result.database.dialect).toBe('sqlite');
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it('throws ApiClientError with structured backend message on HTTP errors', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: 'VALIDATION_ERROR',
            message: 'Request validation failed',
          },
        }),
        { status: 422, headers: { 'Content-Type': 'application/json' } }
      )
    );

    await expect(
      apiClient.createEvent({ event_type: '', message: '' })
    ).rejects.toMatchObject({
      name: 'ApiClientError',
      status: 422,
      code: 'VALIDATION_ERROR',
      message: 'Request validation failed',
    } satisfies Partial<ApiClientError>);
  });

  it('parses SSE streamChat meta, delta, and done events', async () => {
    const ssePayload = [
      'event: meta\ndata: {"conversation_id":"c1","provider":"groq","model":"llama-3.3-70b-versatile","fallback_used":false,"attempted_providers":["groq"]}',
      'event: delta\ndata: {"text":"Hello "}',
      'event: delta\ndata: {"text":"world."}',
      'event: done\ndata: {"conversation_id":"c1","message_id":10,"provider":"groq","model":"llama-3.3-70b-versatile","fallback_used":false,"tool_events":[],"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15},"latency_ms":12.5}',
      '',
    ].join('\n\n');

    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(ssePayload, {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      })
    );

    const deltas: string[] = [];
    let finishedModel = '';
    await apiClient.streamChat(
      { message: 'Hi' },
      {
        onDelta: (d) => deltas.push(d),
        onDone: (done) => {
          finishedModel = done.model;
        },
      }
    );

    expect(deltas.join('')).toBe('Hello world.');
    expect(finishedModel).toBe('llama-3.3-70b-versatile');
  });

  it('derives wss:// WebSocket URL from VITE_API_BASE_URL for Cloudflare Pages deployments', () => {
    expect(
      resolveWsUrl({
        storedBase: '',
        configuredWsUrl: '',
        configuredApiBaseUrl: 'https://jarvis-backend.onrender.com/',
        pageProtocol: 'https:',
        pageHost: 'jarvis-app.pages.dev',
      })
    ).toBe('wss://jarvis-backend.onrender.com/ws');

    expect(
      resolveWsUrl({
        storedBase: '',
        configuredWsUrl: 'ws://jarvis-backend.onrender.com/ws',
        configuredApiBaseUrl: '',
        pageProtocol: 'https:',
        pageHost: 'jarvis-app.pages.dev',
      })
    ).toBe('wss://jarvis-backend.onrender.com/ws');

    expect(
      resolveWsUrl({
        storedBase: 'https://paired.jarvis.local:8443/',
        configuredWsUrl: 'wss://ignored.example/ws',
        configuredApiBaseUrl: 'https://also-ignored.onrender.com',
        pageProtocol: 'https:',
        pageHost: 'jarvis-app.pages.dev',
      })
    ).toBe('wss://paired.jarvis.local:8443/ws');
  });
});
