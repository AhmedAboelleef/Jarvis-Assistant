import { useCallback, useEffect, useRef, useState } from 'react';
import { JarvisWebSocketClient, type WsConnectionState } from '../services/wsClient';
import type { SystemEvent, WebSocketEnvelope } from '../types/api';

export interface WsLogEntry {
  id: string;
  direction: 'in' | 'out';
  type: string;
  summary: string;
  timestamp: string;
}

interface UseWebSocketOptions {
  onSystemEvent?: (event: SystemEvent) => void;
}

export function useWebSocket(options?: UseWebSocketOptions) {
  const [connectionState, setConnectionState] = useState<WsConnectionState>('disconnected');
  const [clientId, setClientId] = useState<string | null>(null);
  const [activeClients, setActiveClients] = useState<number>(0);
  const [logs, setLogs] = useState<WsLogEntry[]>([]);
  const clientRef = useRef<JarvisWebSocketClient | null>(null);
  const onSystemEventRef = useRef(options?.onSystemEvent);

  useEffect(() => {
    onSystemEventRef.current = options?.onSystemEvent;
  }, [options?.onSystemEvent]);

  const appendLog = useCallback((entry: Omit<WsLogEntry, 'id'>) => {
    setLogs((prev) => [
      {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        ...entry,
      },
      ...prev.slice(0, 29),
    ]);
  }, []);

  useEffect(() => {
    const client = new JarvisWebSocketClient({
      onStateChange: (nextState) => {
        setConnectionState(nextState);
      },
      onMessage: (envelope: WebSocketEnvelope) => {
        if (envelope.type === 'system.welcome') {
          const id = typeof envelope.data.client_id === 'string' ? envelope.data.client_id : null;
          const count =
            typeof envelope.data.active_connections === 'number'
              ? envelope.data.active_connections
              : 1;
          setClientId(id);
          setActiveClients(count);
        } else if (envelope.type === 'system.clients') {
          if (typeof envelope.data.active_connections === 'number') {
            setActiveClients(envelope.data.active_connections);
          }
        } else if (envelope.type === 'system.event' && onSystemEventRef.current) {
          onSystemEventRef.current(envelope.data as unknown as SystemEvent);
        }

        appendLog({
          direction: 'in',
          type: envelope.type,
          summary: JSON.stringify(envelope.data),
          timestamp: envelope.timestamp,
        });
      },
    });

    clientRef.current = client;
    client.connect();

    return () => {
      client.disconnect();
      clientRef.current = null;
    };
  }, [appendLog]);

  const sendPing = useCallback(() => {
    const ok = clientRef.current?.send({ type: 'ping' }) ?? false;
    if (ok) {
      appendLog({
        direction: 'out',
        type: 'ping',
        summary: '{"type":"ping"}',
        timestamp: new Date().toISOString(),
      });
    }
    return ok;
  }, [appendLog]);

  const sendBroadcast = useCallback(
    (message: string) => {
      const trimmed = message.trim();
      if (!trimmed) return false;
      const ok = clientRef.current?.send({ type: 'broadcast', message: trimmed }) ?? false;
      if (ok) {
        appendLog({
          direction: 'out',
          type: 'broadcast',
          summary: trimmed,
          timestamp: new Date().toISOString(),
        });
      }
      return ok;
    },
    [appendLog]
  );

  const reconnect = useCallback(() => {
    clientRef.current?.connect();
  }, []);

  const disconnect = useCallback(() => {
    clientRef.current?.disconnect();
  }, []);

  return {
    connectionState,
    clientId,
    activeClients,
    logs,
    sendPing,
    sendBroadcast,
    reconnect,
    disconnect,
  };
}
