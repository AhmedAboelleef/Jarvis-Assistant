import { useState } from 'react';
import type { WsLogEntry } from '../../hooks/useWebSocket';
import type { WsConnectionState } from '../../services/wsClient';
import type { SystemEvent } from '../../types/api';
import { SystemEventsPanel } from '../SystemEventsPanel';
import { WebSocketPanel } from '../WebSocketPanel';
import { HudFrame } from '../hud/HudFrame';

interface ActivityLogsSectionProps {
  events: SystemEvent[];
  submittingEvent: boolean;
  onCreateEvent: (message: string) => Promise<void>;
  wsState: WsConnectionState;
  clientId: string | null;
  activeClients: number;
  wsLogs: WsLogEntry[];
  onPing: () => boolean;
  onBroadcast: (message: string) => boolean;
  onReconnect: () => void;
  onDisconnect: () => void;
}

export function ActivityLogsSection({
  events,
  submittingEvent,
  onCreateEvent,
  wsState,
  clientId,
  activeClients,
  wsLogs,
  onPing,
  onBroadcast,
  onReconnect,
  onDisconnect,
}: ActivityLogsSectionProps) {
  const [sourceFilter, setSourceFilter] = useState<'all' | 'backend' | 'frontend'>('all');

  const filteredEvents = events.filter(
    (evt) => sourceFilter === 'all' || evt.source.toLowerCase() === sourceFilter
  );

  return (
    <div className="space-y-6">
      <HudFrame
        tag="LOG FILTERS // SQLITE"
        title="Audit Trail Filter"
        rightSlot={
          <div className="flex gap-1.5">
            {(['all', 'backend', 'frontend'] as const).map((src) => (
              <button
                key={src}
                type="button"
                onClick={() => setSourceFilter(src)}
                className={`rounded-lg border px-2.5 py-1 font-mono text-[10px] uppercase transition ${
                  sourceFilter === src
                    ? 'border-cyan-400 bg-cyan-500/20 text-cyan-200'
                    : 'border-cyan-500/20 text-slate-400 hover:text-cyan-200'
                }`}
              >
                {src}
              </button>
            ))}
          </div>
        }
      >
        <p className="font-mono text-xs text-slate-400">
          Showing <span className="text-cyan-300">{filteredEvents.length}</span> persisted SQLite
          events (filter: <span className="text-cyan-300">{sourceFilter}</span>) and live
          WebSocket frame stream.
        </p>
      </HudFrame>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <SystemEventsPanel
          events={filteredEvents}
          submitting={submittingEvent}
          onCreateEvent={onCreateEvent}
        />

        <WebSocketPanel
          connectionState={wsState}
          clientId={clientId}
          activeClients={activeClients}
          logs={wsLogs}
          onPing={onPing}
          onBroadcast={onBroadcast}
          onReconnect={onReconnect}
          onDisconnect={onDisconnect}
        />
      </div>
    </div>
  );
}
