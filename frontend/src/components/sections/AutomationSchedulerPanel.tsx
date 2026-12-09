import { FormEvent, useCallback, useEffect, useState } from 'react';
import {
  CalendarClock,
  Check,
  History,
  Pause,
  Play,
  RefreshCw,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { apiClient, ApiClientError } from '../../services/apiClient';
import type {
  AutomationHistoryItem,
  AutomationStatusResponse,
  AutomationTaskItem,
} from '../../types/api';
import { HudFrame } from '../hud/HudFrame';

const COMMON_TIMEZONES = [
  'Africa/Cairo',
  'UTC',
  'Europe/London',
  'America/New_York',
  'America/Los_Angeles',
  'Asia/Dubai',
  'Asia/Riyadh',
];

const QUICK_EXAMPLES = [
  'Remind me tomorrow at 9 AM.',
  'Send me a daily summary at 10 PM.',
  'Open Spotify when Windows starts.',
  'Notify me when CPU temperature exceeds 80.',
];

export function AutomationSchedulerPanel() {
  const [autoStatus, setAutoStatus] = useState<AutomationStatusResponse | null>(null);
  const [tasks, setTasks] = useState<AutomationTaskItem[]>([]);
  const [history, setHistory] = useState<AutomationHistoryItem[]>([]);
  const [promptInput, setPromptInput] = useState('');
  const [timezoneInput, setTimezoneInput] = useState('Africa/Cairo');
  const [channelInput, setChannelInput] = useState<'hud' | 'whatsapp' | 'both'>('hud');
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const loadAutomation = useCallback(async () => {
    try {
      const [statusRes, tasksRes, histRes] = await Promise.all([
        apiClient.getAutomationStatus(),
        apiClient.listAutomationTasks('all'),
        apiClient.listAutomationHistory(30),
      ]);
      setAutoStatus(statusRes);
      setTasks(tasksRes.tasks);
      setHistory(histRes.history);
      if (statusRes.default_timezone && timezoneInput === 'Africa/Cairo') {
        setTimezoneInput(statusRes.default_timezone);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to load automation engine.');
    }
  }, [timezoneInput]);

  useEffect(() => {
    void loadAutomation();
  }, [loadAutomation]);

  const runTask = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    setNotice(null);
    setErrorMsg(null);
    try {
      await fn();
      await loadAutomation();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.code}: ${err.message}`);
      } else if (err instanceof Error) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg('Automation operation failed.');
      }
    } finally {
      setBusy(null);
    }
  };

  const handleNaturalSchedule = async (e: FormEvent) => {
    e.preventDefault();
    if (!promptInput.trim()) return;
    await runTask('natural-schedule', async () => {
      const res = await apiClient.parseNaturalAutomation({
        prompt: promptInput.trim(),
        timezone: timezoneInput,
        auto_create: true,
        delivery_channel: channelInput,
      });
      setPromptInput('');
      setNotice(
        `Scheduled '${res.created_task?.title ?? 'Task'}' (${res.created_task?.trigger_type ?? 'date'} • ${res.created_task?.timezone ?? timezoneInput}).`
      );
    });
  };

  return (
    <div className="space-y-6">
      <HudFrame
        tag={`APSCHEDULER ENGINE // ${autoStatus?.scheduler_running ? 'RUNNING' : 'STANDBY'}`}
        title="Persistent Automation, Reminders & Daily Summaries"
        rightSlot={
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={busy !== null}
              onClick={() =>
                void runTask('eval-thresholds', async () => {
                  const res = await apiClient.evaluateAutomationThresholds();
                  setNotice(`Threshold sweep evaluated ${res.evaluated} rule(s), triggered ${res.triggered}.`);
                })
              }
              className="rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1 font-mono text-[11px] text-cyan-200 hover:bg-cyan-500/20"
            >
              Check Thresholds
            </button>
            <button
              type="button"
              onClick={() => void loadAutomation()}
              className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/30 bg-slate-900/80 px-2.5 py-1 font-mono text-[11px] text-cyan-200"
            >
              <RefreshCw className="h-3 w-3" />
              Refresh
            </button>
          </div>
        }
      >
        <div className="space-y-4">
          {notice && (
            <div className="rounded-xl border border-emerald-400/35 bg-emerald-500/10 px-3.5 py-2 font-mono text-xs text-emerald-200">
              {notice}
            </div>
          )}
          {errorMsg && (
            <div className="rounded-xl border border-red-400/40 bg-red-500/15 px-3.5 py-2 font-mono text-xs text-red-200">
              {errorMsg}
            </div>
          )}

          {/* Natural-Language Task Builder */}
          <form onSubmit={(e) => void handleNaturalSchedule(e)} className="space-y-2.5">
            <div className="grid gap-2 sm:grid-cols-12">
              <input
                value={promptInput}
                onChange={(e) => setPromptInput(e.target.value)}
                placeholder='Natural language command (e.g. "Remind me tomorrow at 9 AM.")...'
                className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-cyan-400 sm:col-span-6"
              />
              <select
                aria-label="Automation Timezone"
                value={timezoneInput}
                onChange={(e) => setTimezoneInput(e.target.value)}
                className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-2.5 py-2 font-mono text-xs text-slate-100 sm:col-span-3"
              >
                {COMMON_TIMEZONES.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>
              <select
                aria-label="Delivery Channel"
                value={channelInput}
                onChange={(e) => setChannelInput(e.target.value as 'hud' | 'whatsapp' | 'both')}
                className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-2.5 py-2 font-mono text-xs text-slate-100 sm:col-span-1"
              >
                <option value="hud">HUD</option>
                <option value="whatsapp">WhatsApp</option>
                <option value="both">Both</option>
              </select>
              <button
                type="submit"
                disabled={busy !== null}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-cyan-400/50 bg-cyan-500/20 px-3 py-2 font-mono text-xs font-semibold text-cyan-100 hover:bg-cyan-500/30 sm:col-span-2"
              >
                <Sparkles className="h-3.5 w-3.5" />
                Schedule
              </button>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {QUICK_EXAMPLES.map((ex) => (
                <button
                  key={ex}
                  type="button"
                  onClick={() => setPromptInput(ex)}
                  className="rounded-lg border border-cyan-500/20 bg-slate-950/60 px-2.5 py-1 font-mono text-[10px] text-cyan-300/90 hover:border-cyan-400/45 hover:bg-cyan-500/10"
                >
                  {ex}
                </button>
              ))}
            </div>
          </form>

          {/* Active & Scheduled Tasks List */}
          <div className="space-y-2">
            <p className="font-mono text-[11px] uppercase tracking-wider text-slate-400">
              Scheduled Tasks &amp; Rules ({tasks.length})
            </p>
            {tasks.map((task) => (
              <div
                key={task.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-cyan-500/20 bg-slate-950/65 p-3"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2 font-mono text-xs font-semibold text-slate-100">
                    <CalendarClock className="h-3.5 w-3.5 text-cyan-400" />
                    <span>{task.title}</span>
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] ${
                        task.status === 'active'
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : task.status === 'awaiting_confirmation'
                            ? 'bg-amber-500/20 text-amber-200'
                            : task.status === 'cancelled'
                              ? 'bg-slate-700/60 text-slate-400'
                              : 'bg-cyan-500/15 text-cyan-200'
                      }`}
                    >
                      {task.status}
                    </span>
                  </div>
                  <p className="mt-0.5 font-mono text-[10px] text-slate-400">
                    {task.kind} • Trigger: {task.trigger_type}
                    {task.cron_expr ? ` (${task.cron_expr})` : ''}
                    {task.interval_minutes ? ` (every ${task.interval_minutes}m)` : ''}
                    {task.condition_metric ? ` (${task.condition_metric} ${task.condition_operator} ${task.condition_threshold})` : ''}
                    {' • '}TZ: {task.timezone} • Channel: {task.delivery_channel} • Runs: {task.run_count}
                    {task.next_run_at ? ` • Next: ${new Date(task.next_run_at).toLocaleString()}` : ''}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  {task.status === 'awaiting_confirmation' && (
                    <button
                      type="button"
                      onClick={() =>
                        void runTask(`confirm-${task.id}`, async () => {
                          await apiClient.confirmAutomationTask(task.id);
                          setNotice(`Confirmed and executed '${task.title}'.`);
                        })
                      }
                      className="inline-flex items-center gap-1 rounded-lg border border-emerald-400/50 bg-emerald-500/20 px-2.5 py-1 font-mono text-[10px] text-emerald-200"
                    >
                      <Check className="h-3 w-3" />
                      Confirm Run
                    </button>
                  )}
                  {task.status === 'active' && (
                    <>
                      <button
                        type="button"
                        onClick={() =>
                          void runTask(`run-${task.id}`, async () => {
                            const res = await apiClient.runAutomationTaskNow(task.id);
                            setNotice(`Triggered '${task.title}' → ${res.history.status}`);
                          })
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-cyan-400/40 bg-cyan-500/15 px-2.5 py-1 font-mono text-[10px] text-cyan-200"
                      >
                        <Play className="h-3 w-3" />
                        Run Now
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          void runTask(`pause-${task.id}`, async () => {
                            await apiClient.pauseAutomationTask(task.id);
                          })
                        }
                        className="rounded-lg border border-amber-400/35 bg-amber-500/10 p-1.5 text-amber-200"
                        title="Pause task"
                      >
                        <Pause className="h-3 w-3" />
                      </button>
                    </>
                  )}
                  {task.status === 'paused' && (
                    <button
                      type="button"
                      onClick={() =>
                        void runTask(`resume-${task.id}`, async () => {
                          await apiClient.resumeAutomationTask(task.id);
                        })
                      }
                      className="rounded-lg border border-emerald-400/40 bg-emerald-500/15 px-2.5 py-1 font-mono text-[10px] text-emerald-200"
                    >
                      Resume
                    </button>
                  )}
                  {task.status !== 'cancelled' && (
                    <button
                      type="button"
                      aria-label={`Cancel ${task.title}`}
                      onClick={() =>
                        void runTask(`cancel-${task.id}`, async () => {
                          await apiClient.cancelAutomationTask(task.id);
                        })
                      }
                      className="rounded-lg border border-red-400/35 bg-red-500/10 p-1.5 text-red-200"
                      title="Cancel task"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  )}
                </div>
              </div>
            ))}
            {tasks.length === 0 && (
              <p className="font-mono text-xs text-slate-400">
                No scheduled tasks yet. Enter a natural-language instruction above to create one.
              </p>
            )}
          </div>

          {/* Automation History */}
          <div className="border-t border-cyan-500/15 pt-4">
            <p className="mb-2 flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-wider text-slate-400">
              <History className="h-3.5 w-3.5 text-cyan-400" />
              Automation Execution History ({history.length})
            </p>
            <div className="max-h-44 space-y-1.5 overflow-y-auto">
              {history.map((h) => (
                <div
                  key={h.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/55 px-3 py-1.5 font-mono text-[11px]"
                >
                  <div className="min-w-0 flex-1 truncate text-slate-200">
                    <span className="text-cyan-300">[{h.trigger_source}]</span> {h.task_title} —{' '}
                    {h.summary}
                  </div>
                  <div className="shrink-0 text-[10px] text-slate-400">
                    <span className="text-emerald-300">{h.status}</span> •{' '}
                    {new Date(h.executed_at).toLocaleTimeString()}
                  </div>
                </div>
              ))}
              {history.length === 0 && (
                <p className="font-mono text-xs text-slate-400">No automation runs recorded yet.</p>
              )}
            </div>
          </div>
        </div>
      </HudFrame>
    </div>
  );
}
