import { FormEvent, useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  BellRing,
  BookOpen,
  CheckCircle2,
  Clock,
  KeyRound,
  MessageSquare,
  PhoneCall,
  Plus,
  RefreshCw,
  Send,
  ShieldCheck,
  Trash2,
  XCircle,
} from 'lucide-react';
import { apiClient, ApiClientError } from '../../services/apiClient';
import type {
  WhatsAppContactItem,
  WhatsAppMessageLogItem,
  WhatsAppScheduledItem,
  WhatsAppStatusResponse,
  WhatsAppVerifyConnectionResponse,
} from '../../types/api';
import { HudFrame } from '../hud/HudFrame';

export function WhatsAppSection() {
  const [status, setStatus] = useState<WhatsAppStatusResponse | null>(null);
  const [contacts, setContacts] = useState<WhatsAppContactItem[]>([]);
  const [schedules, setSchedules] = useState<WhatsAppScheduledItem[]>([]);
  const [messages, setMessages] = useState<WhatsAppMessageLogItem[]>([]);
  const [liveProbe, setLiveProbe] = useState<WhatsAppVerifyConnectionResponse | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [showGuide, setShowGuide] = useState(false);

  // Forms
  const [newPhone, setNewPhone] = useState('');
  const [newName, setNewName] = useState('');

  const [sendTarget, setSendTarget] = useState('');
  const [sendMode, setSendMode] = useState<'text' | 'template'>('text');
  const [textBody, setTextBody] = useState('');
  const [templateName, setTemplateName] = useState('jarvis_notification');
  const [templateLang, setTemplateLang] = useState('en_US');
  const [templateParam, setTemplateParam] = useState('');

  const [schedKind, setSchedKind] = useState<'reminder' | 'notification'>('reminder');
  const [schedTitle, setSchedTitle] = useState('System Check');
  const [schedMessage, setSchedMessage] = useState('Reminder: inspect host backups and telemetry.');
  const [schedDelayMinutes, setSchedDelayMinutes] = useState(5);
  const [schedRecurringMinutes, setSchedRecurringMinutes] = useState<string>('');
  const [schedUseTemplate, setSchedUseTemplate] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [statusRes, contactsRes, schedRes, msgRes] = await Promise.all([
        apiClient.getWhatsAppStatus(),
        apiClient.listWhatsAppContacts(),
        apiClient.listWhatsAppSchedules(50),
        apiClient.listWhatsAppMessages(40),
      ]);
      setStatus(statusRes);
      setContacts(contactsRes.contacts);
      setSchedules(schedRes.schedules);
      setMessages(msgRes.messages);
      if (statusRes.default_template_name) {
        setTemplateName((prev) => prev || statusRes.default_template_name);
      }
      if (!sendTarget && contactsRes.contacts.length > 0) {
        setSendTarget(contactsRes.contacts[0].wa_id);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to fetch WhatsApp Cloud API status.');
    }
  }, [sendTarget]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const runTask = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    setNotice(null);
    setErrorMsg(null);
    try {
      await fn();
      await loadAll();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.code}: ${err.message}`);
      } else if (err instanceof Error) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg('WhatsApp operation failed.');
      }
    } finally {
      setBusy(null);
    }
  };

  const handleAddContact = async (e: FormEvent) => {
    e.preventDefault();
    if (!newPhone.trim()) return;
    await runTask('add-contact', async () => {
      const saved = await apiClient.upsertWhatsAppContact({
        phone_number: newPhone.trim(),
        display_name: newName.trim() || null,
        approved: true,
        opted_in: true,
      });
      setNewPhone('');
      setNewName('');
      setSendTarget(saved.wa_id);
      setNotice(`Approved WhatsApp number ${saved.wa_id} added to allowlist.`);
    });
  };

  const handleSend = async (e: FormEvent) => {
    e.preventDefault();
    if (!sendTarget.trim()) return;
    await runTask('send', async () => {
      if (sendMode === 'text') {
        await apiClient.sendWhatsAppText(sendTarget.trim(), textBody);
        setTextBody('');
        setNotice(`Sent free-form WhatsApp message to ${sendTarget.trim()}.`);
      } else {
        await apiClient.sendWhatsAppTemplate({
          phone_number: sendTarget.trim(),
          template_name: templateName.trim(),
          language_code: templateLang.trim() || 'en_US',
          body_params: templateParam.trim() ? [templateParam.trim()] : [],
        });
        setTemplateParam('');
        setNotice(`Sent approved template '${templateName.trim()}' to ${sendTarget.trim()}.`);
      }
    });
  };

  const handleSchedule = async (e: FormEvent) => {
    e.preventDefault();
    if (!sendTarget.trim()) return;
    const recurring = schedRecurringMinutes.trim() ? Number(schedRecurringMinutes.trim()) : null;
    await runTask('schedule', async () => {
      await apiClient.createWhatsAppSchedule({
        phone_number: sendTarget.trim(),
        kind: schedKind,
        title: schedTitle.trim(),
        message: schedMessage.trim(),
        delay_minutes: schedDelayMinutes,
        cron_interval_minutes: recurring && recurring > 0 ? recurring : null,
        use_template: schedUseTemplate,
        template_name: schedUseTemplate ? templateName.trim() : null,
        template_language: templateLang.trim() || 'en_US',
      });
      setNotice(`Scheduled WhatsApp ${schedKind} '${schedTitle.trim()}' for ${sendTarget.trim()}.`);
    });
  };

  const operational = Boolean(status?.operational);

  return (
    <div className="space-y-6">
      {/* Status Banner */}
      <div
        className={`flex flex-wrap items-center justify-between gap-4 rounded-2xl border p-4 ${
          operational
            ? 'border-emerald-400/40 bg-emerald-950/25'
            : 'border-amber-400/45 bg-amber-950/25'
        }`}
      >
        <div className="flex items-center gap-3">
          <div
            className={`flex h-11 w-11 items-center justify-center rounded-xl border ${
              operational
                ? 'border-emerald-400/45 bg-emerald-500/15 text-emerald-300'
                : 'border-amber-400/45 bg-amber-500/15 text-amber-300'
            }`}
          >
            {operational ? <CheckCircle2 className="h-6 w-6" /> : <AlertTriangle className="h-6 w-6" />}
          </div>
          <div>
            <p className="font-mono text-[11px] uppercase tracking-[0.2em] text-cyan-300">
              OFFICIAL META WHATSAPP CLOUD API // GRAPH {status?.graph_version ?? 'v21.0'}
            </p>
            <h3 className="text-base font-semibold text-white">
              {operational
                ? 'Credentials Present — Ready for Webhook & Graph API Verification'
                : 'Not Operational — Meta Cloud API Credentials Required in .env'}
            </h3>
            {!operational && status && status.missing_env_vars.length > 0 && (
              <p className="mt-0.5 font-mono text-[11px] text-amber-200/90">
                Missing in .env: {status.missing_env_vars.join(', ')}
              </p>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowGuide((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/35 bg-slate-900/80 px-3 py-2 font-mono text-xs text-cyan-200 hover:bg-cyan-500/15"
          >
            <BookOpen className="h-3.5 w-3.5" />
            {showGuide ? 'Hide Setup Guide' : 'Meta Setup Guide'}
          </button>
          <button
            type="button"
            disabled={busy !== null}
            onClick={() =>
              void runTask('probe', async () => {
                const res = await apiClient.verifyWhatsAppConnection();
                setLiveProbe(res);
                setNotice(
                  `Verified Meta Cloud API phone ${res.display_phone_number ?? res.phone_number_id} (${res.verified_name ?? 'Connected'}).`
                );
              })
            }
            className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/50 bg-cyan-500/20 px-3.5 py-2 font-mono text-xs text-cyan-100 hover:bg-cyan-500/30 disabled:opacity-40"
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            Verify Meta Connection
          </button>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-500/25 bg-slate-900/75 px-3 py-2 font-mono text-xs text-cyan-300"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-400/35 bg-emerald-500/10 px-4 py-2.5 font-mono text-xs text-emerald-200">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-red-400/40 bg-red-500/15 px-4 py-2.5 font-mono text-xs text-red-200">
          {errorMsg}
        </div>
      )}

      {liveProbe && (
        <div className="rounded-xl border border-emerald-400/35 bg-slate-950/75 px-4 py-3 font-mono text-xs text-emerald-200">
          Live Meta Probe Verified: {liveProbe.verified_name ?? 'Business App'} • Phone:{' '}
          {liveProbe.display_phone_number ?? liveProbe.phone_number_id} • Quality:{' '}
          {liveProbe.quality_rating ?? 'N/A'}
        </div>
      )}

      {/* Detailed Setup Guide */}
      {showGuide && (
        <HudFrame tag="DOCUMENTATION // META CLOUD API" title="Official WhatsApp Cloud API Setup Guide">
          <ol className="list-decimal space-y-2 pl-5 text-xs leading-relaxed text-slate-300">
            <li>
              In <strong>Meta for Developers</strong>, create a Business App and add the{' '}
              <strong>WhatsApp</strong> product. Copy your <strong>Phone Number ID</strong> (
              <code>WHATSAPP_PHONE_NUMBER_ID</code>) and generate a System User permanent access token (
              <code>WHATSAPP_ACCESS_TOKEN</code>).
            </li>
            <li>
              From <strong>App Settings → Basic</strong>, copy your <strong>App Secret</strong> into{' '}
              <code>WHATSAPP_APP_SECRET</code> so JARVIS verifies every webhook request using{' '}
              <code>X-Hub-Signature-256</code>.
            </li>
            <li>
              Generate a strong random string for <code>WHATSAPP_VERIFY_TOKEN</code> and set{' '}
              <code>WHATSAPP_ALLOWED_NUMBERS</code> to your E.164 digits without <code>+</code> (e.g.{' '}
              <code>201001234567</code>).
            </li>
            <li>
              Expose your backend over HTTPS (reverse proxy, Cloudflare Tunnel, or ngrok) and set the Meta
              Webhook Callback URL to{' '}
              <code className="text-cyan-300">https://&lt;your-domain&gt;/api/v1/whatsapp/webhook</code>.
              Subscribe to the <code>messages</code> webhook field.
            </li>
            <li>
              <strong>Messaging Policy Compliance:</strong> Meta permits free-form text replies only within{' '}
              <strong>24 hours</strong> of the user&apos;s last inbound message. Proactive reminders or
              notifications outside the 24-hour window must use an approved Meta{' '}
              <strong>Message Template</strong> (e.g. <code>jarvis_notification</code>). Users can reply{' '}
              <code>STOP</code> to pause proactive notifications anytime.
            </li>
          </ol>
        </HudFrame>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Credential Matrix + Approved Contacts */}
        <div className="space-y-6 lg:col-span-5">
          <HudFrame tag="SECURITY MATRIX" title="Token & Policy Readiness">
            <div className="space-y-2 font-mono text-xs">
              {[
                { label: 'WHATSAPP_ACCESS_TOKEN', ok: status?.credentials.access_token_configured },
                { label: 'WHATSAPP_PHONE_NUMBER_ID', ok: status?.credentials.phone_number_id_configured },
                { label: 'WHATSAPP_VERIFY_TOKEN', ok: status?.credentials.verify_token_configured },
                { label: 'WHATSAPP_APP_SECRET (HMAC)', ok: status?.credentials.app_secret_configured },
              ].map((item) => (
                <div
                  key={item.label}
                  className="flex items-center justify-between rounded-lg border border-cyan-500/15 bg-slate-950/65 px-3 py-2"
                >
                  <span className="flex items-center gap-1.5 text-slate-300">
                    <KeyRound className="h-3.5 w-3.5 text-cyan-400" />
                    {item.label}
                  </span>
                  <span className={item.ok ? 'text-emerald-300' : 'text-amber-300'}>
                    {item.ok ? 'SET IN .ENV' : 'MISSING'}
                  </span>
                </div>
              ))}
              <div className="rounded-lg border border-cyan-500/15 bg-slate-950/65 px-3 py-2 text-[11px] text-slate-400">
                Webhook Endpoint: <code className="text-cyan-300">{status?.webhook_path ?? '/api/v1/whatsapp/webhook'}</code>
              </div>
            </div>
          </HudFrame>

          <HudFrame tag="ACCESS CONTROL" title={`Approved Numbers (${contacts.filter((c) => c.approved).length})`}>
            <form onSubmit={(e) => void handleAddContact(e)} className="mb-4 space-y-2">
              <div className="flex gap-2">
                <input
                  value={newPhone}
                  onChange={(e) => setNewPhone(e.target.value)}
                  placeholder="E.164 digits (e.g. 201001234567)"
                  className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                />
                <input
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="Label"
                  className="w-28 rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                />
              </div>
              <button
                type="submit"
                disabled={busy !== null}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-cyan-400/40 bg-cyan-500/15 px-3 py-2 font-mono text-xs text-cyan-100 hover:bg-cyan-500/25"
              >
                <Plus className="h-3.5 w-3.5" />
                Approve WhatsApp Number
              </button>
            </form>

            <div className="max-h-60 space-y-2 overflow-y-auto">
              {contacts.map((c) => (
                <div
                  key={c.wa_id}
                  className="flex items-center justify-between rounded-xl border border-cyan-500/15 bg-slate-950/60 p-2.5"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 font-mono text-xs text-slate-100">
                      <PhoneCall className="h-3.5 w-3.5 text-cyan-400" />
                      {c.wa_id}
                      {c.display_name && <span className="text-slate-400">({c.display_name})</span>}
                    </div>
                    <div className="mt-1 flex flex-wrap gap-1.5 font-mono text-[10px]">
                      <span
                        className={`rounded px-1.5 py-0.5 ${
                          c.within_24h_window
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : 'bg-amber-500/15 text-amber-300'
                        }`}
                      >
                        {c.within_24h_window ? '24h Window Open' : 'Outside 24h (Template Only)'}
                      </span>
                      {!c.opted_in && (
                        <span className="rounded bg-red-500/20 px-1.5 py-0.5 text-red-300">
                          OPTED OUT
                        </span>
                      )}
                    </div>
                  </div>
                  <button
                    type="button"
                    aria-label={`Remove ${c.wa_id}`}
                    onClick={() =>
                      void runTask(`del-${c.wa_id}`, async () => {
                        await apiClient.deleteWhatsAppContact(c.wa_id);
                      })
                    }
                    className="rounded-lg border border-red-400/30 bg-red-500/10 p-1.5 text-red-300 hover:bg-red-500/20"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
              {contacts.length === 0 && (
                <p className="font-mono text-xs text-slate-400">
                  No approved phone numbers configured yet.
                </p>
              )}
            </div>
          </HudFrame>
        </div>

        {/* Outgoing Message/Template & Reminders/Scheduler */}
        <div className="space-y-6 lg:col-span-7">
          <HudFrame tag="DISPATCH // 24H POLICY ENFORCED" title="Send WhatsApp Text or Approved Template">
            <form onSubmit={(e) => void handleSend(e)} className="space-y-3">
              <div className="grid gap-2 sm:grid-cols-2">
                <input
                  value={sendTarget}
                  onChange={(e) => setSendTarget(e.target.value)}
                  placeholder="Recipient E.164 digits"
                  className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                />
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setSendMode('text')}
                    className={`flex-1 rounded-xl border py-2 font-mono text-xs ${
                      sendMode === 'text'
                        ? 'border-cyan-400/50 bg-cyan-500/20 text-cyan-100'
                        : 'border-slate-700 bg-slate-900/60 text-slate-400'
                    }`}
                  >
                    Free-Form Text (24h)
                  </button>
                  <button
                    type="button"
                    onClick={() => setSendMode('template')}
                    className={`flex-1 rounded-xl border py-2 font-mono text-xs ${
                      sendMode === 'template'
                        ? 'border-cyan-400/50 bg-cyan-500/20 text-cyan-100'
                        : 'border-slate-700 bg-slate-900/60 text-slate-400'
                    }`}
                  >
                    Approved Template
                  </button>
                </div>
              </div>

              {sendMode === 'text' ? (
                <textarea
                  rows={2}
                  value={textBody}
                  onChange={(e) => setTextBody(e.target.value)}
                  placeholder="Message body (only permitted inside active 24-hour customer service window)..."
                  className="w-full rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                />
              ) : (
                <div className="grid gap-2 sm:grid-cols-3">
                  <input
                    value={templateName}
                    onChange={(e) => setTemplateName(e.target.value)}
                    placeholder="Template name"
                    className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                  />
                  <input
                    value={templateLang}
                    onChange={(e) => setTemplateLang(e.target.value)}
                    placeholder="Language (en_US)"
                    className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                  />
                  <input
                    value={templateParam}
                    onChange={(e) => setTemplateParam(e.target.value)}
                    placeholder="Body param {{1}}"
                    className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                  />
                </div>
              )}

              <button
                type="submit"
                disabled={busy !== null}
                className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/45 bg-cyan-500/20 px-4 py-2 font-mono text-xs font-medium text-cyan-100 hover:bg-cyan-500/30"
              >
                <Send className="h-3.5 w-3.5" />
                {sendMode === 'text' ? 'Send Text via Meta API' : 'Send Approved Template'}
              </button>
            </form>
          </HudFrame>

          <HudFrame
            tag="AUTOMATED SCHEDULER"
            title="Reminders & Scheduled Notifications"
            rightSlot={
              <button
                type="button"
                disabled={busy !== null}
                onClick={() =>
                  void runTask('process-due', async () => {
                    const res = await apiClient.processDueWhatsAppSchedules();
                    setNotice(`Scheduler sweep: ${res.dispatched} dispatched, ${res.failed} failed.`);
                  })
                }
                className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1 font-mono text-[11px] text-cyan-200 hover:bg-cyan-500/20"
              >
                <BellRing className="h-3 w-3" />
                Run Due Now
              </button>
            }
          >
            <form onSubmit={(e) => void handleSchedule(e)} className="mb-4 space-y-2.5">
              <div className="grid gap-2 sm:grid-cols-4">
                <select
                  value={schedKind}
                  onChange={(e) => setSchedKind(e.target.value as 'reminder' | 'notification')}
                  className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-2.5 py-2 font-mono text-xs text-slate-100"
                >
                  <option value="reminder">Reminder</option>
                  <option value="notification">Notification</option>
                </select>
                <input
                  value={schedTitle}
                  onChange={(e) => setSchedTitle(e.target.value)}
                  placeholder="Title"
                  className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100 sm:col-span-2"
                />
                <input
                  type="number"
                  min={0}
                  value={schedDelayMinutes}
                  onChange={(e) => setSchedDelayMinutes(Number(e.target.value))}
                  placeholder="Delay (min)"
                  title="Delay in minutes"
                  className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                />
              </div>

              <div className="grid gap-2 sm:grid-cols-3">
                <input
                  value={schedMessage}
                  onChange={(e) => setSchedMessage(e.target.value)}
                  placeholder="Reminder or notification text..."
                  className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100 sm:col-span-2"
                />
                <input
                  value={schedRecurringMinutes}
                  onChange={(e) => setSchedRecurringMinutes(e.target.value)}
                  placeholder="Repeat every N min (opt)"
                  className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="flex items-center gap-2 font-mono text-[11px] text-slate-300">
                  <input
                    type="checkbox"
                    checked={schedUseTemplate}
                    onChange={(e) => setSchedUseTemplate(e.target.checked)}
                    className="rounded border-cyan-500/40 bg-slate-900"
                  />
                  Always use approved Meta template (for outside 24h window)
                </label>
                <button
                  type="submit"
                  disabled={busy !== null}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/40 bg-cyan-500/15 px-3.5 py-1.5 font-mono text-xs text-cyan-100 hover:bg-cyan-500/25"
                >
                  <Clock className="h-3.5 w-3.5" />
                  Schedule {schedKind}
                </button>
              </div>
            </form>

            <div className="max-h-48 space-y-2 overflow-y-auto">
              {schedules.map((item) => (
                <div
                  key={item.id}
                  className="flex items-center justify-between gap-3 rounded-xl border border-cyan-500/15 bg-slate-950/60 p-2.5"
                >
                  <div className="min-w-0">
                    <div className="truncate font-mono text-xs font-semibold text-cyan-200">
                      [{item.kind}] {item.title} → {item.wa_id}
                    </div>
                    <div className="truncate font-mono text-[11px] text-slate-300">{item.message}</div>
                    <div className="mt-0.5 font-mono text-[10px] text-slate-400">
                      Next: {new Date(item.next_run_at).toLocaleString()} • Status:{' '}
                      <span className="text-cyan-300">{item.status}</span>
                      {item.last_error ? ` • ${item.last_error}` : ''}
                    </div>
                  </div>
                  {(item.status === 'pending' || item.status === 'active_recurring') && (
                    <button
                      type="button"
                      onClick={() =>
                        void runTask(`cancel-${item.id}`, async () => {
                          await apiClient.cancelWhatsAppSchedule(item.id);
                        })
                      }
                      className="shrink-0 rounded-lg border border-red-400/35 bg-red-500/10 p-1.5 text-red-200 hover:bg-red-500/20"
                    >
                      <XCircle className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              ))}
              {schedules.length === 0 && (
                <p className="font-mono text-xs text-slate-400">
                  No WhatsApp reminders or scheduled notifications queued.
                </p>
              )}
            </div>
          </HudFrame>
        </div>
      </div>

      {/* Audit Log */}
      <HudFrame tag="MESSAGE RELAY LOG // AUDIT" title="WhatsApp Activity & Policy Log">
        <div className="max-h-60 overflow-y-auto">
          <table className="w-full text-left font-mono text-xs">
            <thead>
              <tr className="border-b border-cyan-500/15 text-[10px] uppercase tracking-wider text-slate-400">
                <th className="py-2 pr-3">Dir</th>
                <th className="py-2 pr-3">Contact</th>
                <th className="py-2 pr-3">Type</th>
                <th className="py-2 pr-3">Body</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2">Time</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {messages.map((m) => (
                <tr key={m.id} className="hover:bg-cyan-500/5">
                  <td className="py-1.5 pr-3 text-cyan-300">{m.direction}</td>
                  <td className="py-1.5 pr-3 text-slate-200">{m.wa_id}</td>
                  <td className="py-1.5 pr-3 text-slate-400">{m.message_type}</td>
                  <td className="max-w-xs truncate py-1.5 pr-3 text-slate-200" title={m.error_message ?? m.body}>
                    <MessageSquare className="mr-1 inline h-3 w-3 text-cyan-400/70" />
                    {m.body}
                  </td>
                  <td className="py-1.5 pr-3">
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] ${
                        m.status === 'sent' || m.status === 'received'
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : m.status.startsWith('rejected')
                            ? 'bg-amber-500/20 text-amber-300'
                            : 'bg-red-500/20 text-red-300'
                      }`}
                    >
                      {m.status}
                    </span>
                  </td>
                  <td className="py-1.5 text-slate-500">
                    {new Date(m.created_at).toLocaleTimeString()}
                  </td>
                </tr>
              ))}
              {messages.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-4 text-center text-slate-400">
                    No WhatsApp messages logged yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </HudFrame>
    </div>
  );
}
