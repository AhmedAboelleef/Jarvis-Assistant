import { FormEvent, useState } from 'react';
import { Database, PlusCircle } from 'lucide-react';
import type { SystemEvent } from '../types/api';
import { HudFrame } from './hud/HudFrame';

interface SystemEventsPanelProps {
  events: SystemEvent[];
  submitting: boolean;
  onCreateEvent: (message: string) => Promise<void>;
}

export function SystemEventsPanel({
  events,
  submitting,
  onCreateEvent,
}: SystemEventsPanelProps) {
  const [message, setMessage] = useState('');

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const trimmed = message.trim();
    if (!trimmed) return;
    await onCreateEvent(trimmed);
    setMessage('');
  };

  return (
    <HudFrame
      tag="SQLITE AUDIT TRAIL // PERSISTED"
      title="System Events"
      rightSlot={
        <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-cyan-300">
          <Database className="h-3.5 w-3.5" />
          {events.length} entries
        </span>
      }
      delay={0.08}
    >
      <form onSubmit={handleSubmit} className="mb-4 flex gap-2">
        <input
          type="text"
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="Record a diagnostic event in SQLite..."
          className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/85 px-3.5 py-2 text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-cyan-400"
        />
        <button
          type="submit"
          disabled={submitting || !message.trim()}
          className="inline-flex items-center gap-1.5 rounded-xl bg-sky-400 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-300 disabled:opacity-40"
        >
          <PlusCircle className="h-4 w-4" />
          Log Event
        </button>
      </form>

      <div className="h-56 overflow-y-auto rounded-xl border border-cyan-500/20 bg-slate-950/85 p-3">
        {events.length === 0 ? (
          <p className="font-mono text-xs text-slate-500">No persisted system events found.</p>
        ) : (
          <ul className="space-y-2">
            {events.map((evt) => (
              <li
                key={evt.id}
                className="rounded-lg border border-cyan-500/15 bg-slate-900/60 px-3 py-2 text-xs"
              >
                <div className="flex items-center justify-between font-mono text-[11px] text-slate-400">
                  <span className="text-cyan-300">
                    #{evt.id} · {evt.event_type} ({evt.source})
                  </span>
                  <span>{new Date(evt.created_at).toLocaleTimeString()}</span>
                </div>
                <p className="mt-1 text-slate-200">{evt.message}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </HudFrame>
  );
}
