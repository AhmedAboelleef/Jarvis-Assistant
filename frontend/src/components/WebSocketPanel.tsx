import { FormEvent, useState } from 'react';
import { PlugZap, Radio, Send, Unplug } from 'lucide-react';
import type { WsLogEntry } from '../hooks/useWebSocket';
import type { WsConnectionState } from '../services/wsClient';
import { HudFrame } from './hud/HudFrame';
import { StatusBadge } from './StatusBadge';

interface WebSocketPanelProps {
  connectionState: WsConnectionState;
  clientId: string | null;
  activeClients: number;
  logs: WsLogEntry[];
  onPing: () => boolean;
  onBroadcast: (message: string) => boolean;
  onReconnect: () => void;
  onDisconnect: () => void;
}

export function WebSocketPanel({
  connectionState,
  clientId,
  activeClients,
  logs,
  onPing,
  onBroadcast,
  onReconnect,
  onDisconnect,
}: WebSocketPanelProps) {
  const [message, setMessage] = useState('');

  const badgeVariant =
    connectionState === 'connected'
      ? 'healthy'
      : connectionState === 'connecting'
        ? 'warning'
        : connectionState === 'error'
          ? 'error'
          : 'neutral';

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (onBroadcast(message)) {
      setMessage('');
    }
  };

  return (
    <HudFrame
      tag={`REAL-TIME BUS // PEERS: ${activeClients}`}
      title="WebSocket Channel"
      rightSlot={<StatusBadge label={`WS ${connectionState}`} variant={badgeVariant} />}
      delay={0.05}
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 font-mono text-xs text-slate-400">
        <span className="flex items-center gap-1.5">
          <Radio className="h-3.5 w-3.5 text-cyan-400" />
          Client ID: <span className="text-cyan-200">{clientId ?? 'unassigned'}</span>
        </span>
      </div>

      <div className="mb-4 flex flex-wrap gap-2">
        <button
          type="button"
          onClick={onPing}
          disabled={connectionState !== 'connected'}
          className="rounded-lg border border-cyan-400/40 bg-cyan-500/10 px-3 py-1.5 font-mono text-xs font-medium text-cyan-200 transition hover:bg-cyan-500/20 disabled:opacity-40"
        >
          Send Ping
        </button>

        {connectionState === 'connected' ? (
          <button
            type="button"
            onClick={onDisconnect}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900/80 px-3 py-1.5 font-mono text-xs font-medium text-slate-300 transition hover:border-rose-500/40 hover:text-rose-300"
          >
            <Unplug className="h-3.5 w-3.5" />
            Disconnect
          </button>
        ) : (
          <button
            type="button"
            onClick={onReconnect}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900/80 px-3 py-1.5 font-mono text-xs font-medium text-slate-300 transition hover:border-cyan-400/40 hover:text-cyan-200"
          >
            <PlugZap className="h-3.5 w-3.5" />
            Reconnect
          </button>
        )}
      </div>

      <form onSubmit={handleSubmit} className="mb-4 flex gap-2">
        <input
          type="text"
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="Broadcast a real-time frame..."
          className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/85 px-3.5 py-2 text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-400"
        />
        <button
          type="submit"
          disabled={connectionState !== 'connected' || !message.trim()}
          className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-400 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-cyan-300 disabled:opacity-40"
        >
          <Send className="h-4 w-4" />
          Send
        </button>
      </form>

      <div className="h-56 overflow-y-auto rounded-xl border border-cyan-500/20 bg-slate-950/85 p-3 font-mono text-xs">
        {logs.length === 0 ? (
          <p className="text-slate-500">No WebSocket frames received yet.</p>
        ) : (
          <ul className="space-y-2">
            {logs.map((entry) => (
              <li
                key={entry.id}
                className="rounded-lg border border-cyan-500/15 bg-slate-900/60 px-3 py-2"
              >
                <div className="flex items-center justify-between text-[11px] text-slate-400">
                  <span className={entry.direction === 'out' ? 'text-cyan-300' : 'text-sky-300'}>
                    {entry.direction === 'out' ? 'OUT →' : 'IN ←'} {entry.type}
                  </span>
                  <span>{new Date(entry.timestamp).toLocaleTimeString()}</span>
                </div>
                <p className="mt-1 break-all text-slate-300">{entry.summary}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </HudFrame>
  );
}
