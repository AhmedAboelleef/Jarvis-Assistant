import { getStoredServerUrl } from '../platform/mobileBridge';
import type { WebSocketEnvelope } from '../types/api';

export type WsConnectionState = 'connecting' | 'connected' | 'disconnected' | 'error';

export function resolveWsUrl(): string {
  const storedBase = getStoredServerUrl();
  if (storedBase) {
    try {
      const parsed = new URL(storedBase);
      const wsProto = parsed.protocol === 'https:' ? 'wss:' : 'ws:';
      return `${wsProto}//${parsed.host}/ws`;
    } catch {
      // Fallback below
    }
  }
  const configured = import.meta.env.VITE_WS_URL?.trim();
  if (configured) {
    return configured;
  }
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/ws`;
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
