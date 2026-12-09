import { getStoredServerUrl } from '../platform/mobileBridge';
import type { WebSocketEnvelope } from '../types/api';

export type WsConnectionState = 'connecting' | 'connected' | 'disconnected' | 'error';

export interface ResolveWsOptions {
  storedBase?: string;
  configuredWsUrl?: string;
  configuredApiBaseUrl?: string;
  pageProtocol?: string;
  pageHost?: string;
}

function toWsEndpoint(httpOrWsUrl: string): string | null {
  try {
    const parsed = new URL(httpOrWsUrl);
    let wsProto = parsed.protocol;
    if (wsProto === 'https:') {
      wsProto = 'wss:';
    } else if (wsProto === 'http:') {
      wsProto = 'ws:';
    }
    if (wsProto !== 'ws:' && wsProto !== 'wss:') {
      return null;
    }
    const basePath = parsed.pathname.replace(/\/+$/, '');
    const wsPath = basePath.endsWith('/ws') ? basePath : `${basePath}/ws`;
    return `${wsProto}//${parsed.host}${wsPath}`;
  } catch {
    return null;
  }
}

export function resolveWsUrl(options: ResolveWsOptions = {}): string {
  const storedBase = options.storedBase ?? getStoredServerUrl();
  if (storedBase) {
    const resolved = toWsEndpoint(storedBase);
    if (resolved) {
      return resolved;
    }
  }

  const pageProtocol =
    options.pageProtocol ??
    (typeof window !== 'undefined' ? window.location.protocol : 'http:');
  const pageHost =
    options.pageHost ??
    (typeof window !== 'undefined' ? window.location.host : 'localhost:5173');

  const configured =
    options.configuredWsUrl ?? import.meta.env.VITE_WS_URL?.trim() ?? '';
  if (configured) {
    if (pageProtocol === 'https:' && configured.startsWith('ws://')) {
      return `wss://${configured.slice('ws://'.length)}`;
    }
    return configured;
  }

  const configuredApiBase =
    options.configuredApiBaseUrl ??
    import.meta.env.VITE_API_BASE_URL?.trim() ??
    '';
  if (configuredApiBase) {
    const resolved = toWsEndpoint(configuredApiBase);
    if (resolved) {
      return resolved;
    }
  }

  const protocol = pageProtocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${pageHost}/ws`;
}

export interface WsClientCallbacks {
  onStateChange: (state: WsConnectionState) => void;
  onMessage: (envelope: WebSocketEnvelope) => void;
}

export class JarvisWebSocketClient {
  private socket: WebSocket | null = null;
  private reconnectTimer: number | null = null;
  private manualClose = false;
  private readonly url: string;
  private readonly callbacks: WsClientCallbacks;

  constructor(callbacks: WsClientCallbacks, url = resolveWsUrl()) {
    this.callbacks = callbacks;
    this.url = url;
  }

  connect(): void {
    if (
      this.socket &&
      (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }

    this.manualClose = false;
    this.clearReconnectTimer();
    this.callbacks.onStateChange('connecting');

    try {
      const ws = new WebSocket(this.url);
      this.socket = ws;

      ws.onopen = () => {
        this.callbacks.onStateChange('connected');
      };

      ws.onmessage = (event: MessageEvent<string>) => {
        try {
          const parsed = JSON.parse(event.data) as WebSocketEnvelope;
          this.callbacks.onMessage(parsed);
        } catch {
          // Ignore malformed frames cleanly
        }
      };

      ws.onerror = () => {
        this.callbacks.onStateChange('error');
      };

      ws.onclose = () => {
        this.socket = null;
        this.callbacks.onStateChange('disconnected');
        if (!this.manualClose) {
          this.scheduleReconnect();
        }
      };
    } catch {
      this.callbacks.onStateChange('error');
      this.scheduleReconnect();
    }
  }

  disconnect(): void {
    this.manualClose = true;
    this.clearReconnectTimer();
    if (this.socket) {
      this.socket.close();
      this.socket = null;
    }
    this.callbacks.onStateChange('disconnected');
  }

  send(payload: Record<string, unknown>): boolean {
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return false;
    }
    this.socket.send(JSON.stringify(payload));
    return true;
  }

  private scheduleReconnect(): void {
    this.clearReconnectTimer();
    this.reconnectTimer = window.setTimeout(() => {
      this.connect();
    }, 3000);
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }
}
