import { useCallback, useEffect, useState } from 'react';
import {
  AlertOctagon,
  AppWindow,
  Camera,
  Check,
  FileText,
  FolderPlus,
  Gamepad2,
  Globe,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  Terminal,
  Trash2,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import { apiClient, ApiClientError } from '../../services/apiClient';
import type {
  PCActionLogItem,
  PCAgentStatusResponse,
  PCConfirmationItem,
  PCFileReadResponse,
  PCFileSearchItem,
  PCWindowItem,
} from '../../types/api';
import { HudFrame } from '../hud/HudFrame';
import { AutomationSchedulerPanel } from './AutomationSchedulerPanel';

interface AutomationSectionProps {
  pcStatus: PCAgentStatusResponse | null;
  onStatusChanged: () => void;
}

export function AutomationSection({ pcStatus, onStatusChanged }: AutomationSectionProps) {
  const [status, setStatus] = useState<PCAgentStatusResponse | null>(pcStatus);
  const [confirmations, setConfirmations] = useState<PCConfirmationItem[]>([]);
  const [logs, setLogs] = useState<PCActionLogItem[]>([]);
  const [windowsList, setWindowsList] = useState<PCWindowItem[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  // Inputs
  const [websiteInput, setWebsiteInput] = useState('https://github.com');
  const [selectedGameId, setSelectedGameId] = useState('');
  const [searchQuery, setSearchQuery] = useState('system_summary');
  const [searchResults, setSearchResults] = useState<PCFileSearchItem[]>([]);
  const [folderPath, setFolderPath] = useState('data/workspace_notes');
  const [docPath, setDocPath] = useState('scripts/approved/system_summary.py');
  const [docPreview, setDocPreview] = useState<PCFileReadResponse | null>(null);
  const [renameNewName, setRenameNewName] = useState('');
  const [psOutput, setPsOutput] = useState<string | null>(null);

  useEffect(() => {
    setStatus(pcStatus);
  }, [pcStatus]);

  const loadAgentState = useCallback(async () => {
    try {
      const [statusRes, confRes, logRes, winRes] = await Promise.all([
        apiClient.getPCStatus(),
        apiClient.listPCConfirmations('pending'),
        apiClient.listPCLogs(25),
        apiClient.listPCWindows(),
      ]);
      setStatus(statusRes);
      setConfirmations(confRes.confirmations);
      setLogs(logRes.logs);
      setWindowsList(winRes.windows);
      if (statusRes.configured_games.length > 0 && !selectedGameId) {
        setSelectedGameId(statusRes.configured_games[0].id);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to load PC Agent state.');
    }
  }, [selectedGameId]);

  useEffect(() => {
    void loadAgentState();
  }, [loadAgentState]);

  const runAction = async (key: string, fn: () => Promise<void>) => {
    setBusyAction(key);
    setErrorMsg(null);
    setNotice(null);
    try {
      await fn();
      await loadAgentState();
      onStatusChanged();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.code}: ${err.message}`);
      } else if (err instanceof Error) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg('Action failed.');
      }
    } finally {
      setBusyAction(null);
    }
  };

  const emergencyStopped = Boolean(status?.emergency_stopped);

  return (
    <div className="space-y-6">
      {/* Emergency STOP Banner */}
      <div
        className={`flex flex-wrap items-center justify-between gap-4 rounded-2xl border p-4 ${
          emergencyStopped
            ? 'border-red-500/60 bg-red-950/40 shadow-[0_0_25px_rgba(239,68,68,0.22)]'
            : 'border-cyan-500/25 bg-slate-950/75'
        }`}
      >
        <div className="flex items-center gap-3">
          <div
            className={`flex h-11 w-11 items-center justify-center rounded-xl border ${
              emergencyStopped
                ? 'border-red-400/50 bg-red-500/20 text-red-300'
                : 'border-cyan-400/35 bg-cyan-500/10 text-cyan-300'
            }`}
          >
            {emergencyStopped ? <AlertOctagon className="h-6 w-6" /> : <ShieldCheck className="h-6 w-6" />}
          </div>
          <div>
            <p className="font-mono text-xs uppercase tracking-[0.22em] text-cyan-300">
              LOCAL SECURITY GUARD // LOOPBACK + TOKEN AUTHENTICATED
            </p>
            <h3 className="text-base font-semibold text-white">
              {emergencyStopped
                ? `EMERGENCY STOP ACTIVE — ${status?.stop_reason ?? 'All PC actions halted'}`
                : 'Windows PC Agent Armed (Allowlist + Confirmation Gate)'}
            </h3>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadAgentState()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-500/30 bg-slate-900/80 px-3 py-2 font-mono text-xs text-cyan-200 hover:bg-cyan-500/15"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Sync
          </button>

          {emergencyStopped ? (
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() =>
                void runAction('resume', async () => {
                  await apiClient.emergencyResumePC();
                  setNotice('PC Agent resumed from Emergency STOP.');
                })
              }
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-400/50 bg-emerald-500/20 px-4 py-2 font-mono text-xs font-semibold text-emerald-200 hover:bg-emerald-500/30"
            >
              Resume Agent
            </button>
          ) : (
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() =>
                void runAction('stop', async () => {
                  await apiClient.emergencyStopPC('Operator activated HUD Emergency STOP');
                  setNotice('EMERGENCY STOP activated. All automated PC actions are halted.');
                })
              }
              className="inline-flex items-center gap-1.5 rounded-xl border border-red-400/60 bg-red-500/25 px-4 py-2 font-mono text-xs font-bold uppercase tracking-wider text-red-100 hover:bg-red-500/40"
            >
              <AlertOctagon className="h-4 w-4" />
              Emergency STOP
            </button>
          )}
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

      {/* Pending Confirmations */}
      <HudFrame
        tag="SENSITIVE ACTION GATE"
        title={`Pending Confirmations (${confirmations.length})`}
      >
        {confirmations.length === 0 ? (
          <p className="font-mono text-xs text-slate-400">
            No sensitive actions awaiting confirmation. Actions such as closing apps, renaming/deleting
            files, predefined PowerShell diagnostics, approved scripts, and screenshots require explicit
            approval here before executing.
          </p>
        ) : (
          <div className="space-y-2.5">
            {confirmations.map((item) => (
              <div
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-400/40 bg-amber-500/10 p-3"
              >
                <div>
                  <div className="font-mono text-xs font-semibold text-amber-200">
                    [{item.action}] {item.summary}
                  </div>
                  <div className="mt-0.5 font-mono text-[11px] text-slate-300">
                    Target: {item.target}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={emergencyStopped || busyAction !== null}
                    onClick={() =>
                      void runAction(`approve-${item.id}`, async () => {
                        const res = await apiClient.approvePCConfirmation(item.id);
                        if (res.result && typeof res.result.stdout === 'string') {
                          setPsOutput(res.result.stdout || '(no stdout)');
                        } else if (res.result) {
                          setPsOutput(JSON.stringify(res.result, null, 2));
                        }
                        setNotice(`Approved & executed ${item.action} on ${item.target}.`);
                      })
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-emerald-400/50 bg-emerald-500/20 px-3 py-1.5 font-mono text-xs text-emerald-200 hover:bg-emerald-500/30 disabled:opacity-40"
                  >
                    <Check className="h-3.5 w-3.5" />
                    Approve
                  </button>
                  <button
                    type="button"
                    disabled={busyAction !== null}
                    onClick={() =>
                      void runAction(`reject-${item.id}`, async () => {
                        await apiClient.rejectPCConfirmation(item.id);
                        setNotice(`Rejected ${item.action} on ${item.target}.`);
                      })
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-red-400/40 bg-red-500/15 px-3 py-1.5 font-mono text-xs text-red-200 hover:bg-red-500/25"
                  >
                    <X className="h-3.5 w-3.5" />
                    Reject
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </HudFrame>

      {/* Phase 10: Persistent APScheduler Automation Engine */}
      <AutomationSchedulerPanel />

      {/* Applications & Windows */}
      <div className="grid gap-6 lg:grid-cols-2">
        <HudFrame tag="ALLOWLISTED LAUNCHER" title="Applications, Websites & Games">
          <div className="space-y-4">
            <div>
              <p className="mb-2 font-mono text-[11px] uppercase tracking-wider text-slate-400">
                Allowlisted Applications (Open directly / Close queues confirmation)
              </p>
              <div className="grid gap-2 sm:grid-cols-2">
                {(status?.allowed_apps ?? []).map((app) => (
                  <div
                    key={app.id}
                    className="flex items-center justify-between rounded-xl border border-cyan-500/20 bg-slate-950/65 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="truncate text-xs font-medium text-slate-100">{app.label}</div>
                      <div className="font-mono text-[10px] text-slate-400">{app.executable}</div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={emergencyStopped || busyAction !== null}
                        onClick={() =>
                          void runAction(`open-${app.id}`, async () => {
                            await apiClient.openPCApp(app.id);
                            setNotice(`Launched ${app.label}.`);
                          })
                        }
                        className="rounded-lg border border-cyan-400/40 bg-cyan-500/15 px-2.5 py-1 font-mono text-[11px] text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-40"
                      >
                        Open
                      </button>
                      {app.id !== 'explorer' && (
                        <button
                          type="button"
                          disabled={emergencyStopped || busyAction !== null}
                          onClick={() =>
                            void runAction(`close-${app.id}`, async () => {
                              await apiClient.closePCApp(app.id);
                              setNotice(`Queued close confirmation for ${app.label}.`);
                            })
                          }
                          className="rounded-lg border border-amber-400/35 bg-amber-500/10 px-2 py-1 font-mono text-[11px] text-amber-200 hover:bg-amber-500/20 disabled:opacity-40"
                        >
                          Close
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="border-t border-cyan-500/15 pt-3">
              <label className="mb-1.5 flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-wider text-slate-400">
                <Globe className="h-3.5 w-3.5 text-cyan-400" />
                Open Allowlisted HTTPS Website
              </label>
              <div className="flex gap-2">
                <input
                  value={websiteInput}
                  onChange={(e) => setWebsiteInput(e.target.value)}
                  placeholder="https://github.com"
                  className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-cyan-400"
                />
                <button
                  type="button"
                  disabled={emergencyStopped || busyAction !== null}
                  onClick={() =>
                    void runAction('website', async () => {
                      await apiClient.openPCWebsite(websiteInput);
                      setNotice(`Opened ${websiteInput} in default browser.`);
                    })
                  }
                  className="rounded-xl border border-cyan-400/40 bg-cyan-500/20 px-4 py-2 font-mono text-xs text-cyan-200 hover:bg-cyan-500/30 disabled:opacity-40"
                >
                  Open URL
                </button>
              </div>
              <p className="mt-1 font-mono text-[10px] text-slate-500">
                Allowed domains: {(status?.allowed_domains ?? []).join(', ') || 'None'}
              </p>
            </div>

            <div className="border-t border-cyan-500/15 pt-3">
              <label className="mb-1.5 flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-wider text-slate-400">
                <Gamepad2 className="h-3.5 w-3.5 text-cyan-400" />
                Configured Games
              </label>
              {status && status.configured_games.length > 0 ? (
                <div className="flex gap-2">
                  <select
                    value={selectedGameId}
                    onChange={(e) => setSelectedGameId(e.target.value)}
                    className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                  >
                    {status.configured_games.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.name}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={emergencyStopped || busyAction !== null}
                    onClick={() =>
                      void runAction('game', async () => {
                        await apiClient.launchPCGame(selectedGameId);
                        setNotice(`Launched configured game '${selectedGameId}'.`);
                      })
                    }
                    className="rounded-xl border border-cyan-400/40 bg-cyan-500/20 px-4 py-2 font-mono text-xs text-cyan-200"
                  >
                    Launch
                  </button>
                </div>
              ) : (
                <p className="font-mono text-[11px] text-slate-400">
                  No games configured. Add entries to <code className="text-cyan-300">PC_CONFIGURED_GAMES_JSON</code> in <code className="text-cyan-300">.env</code> to enable.
                </p>
              )}
            </div>
          </div>
        </HudFrame>

        <HudFrame tag="DESKTOP WINDOW MANAGER" title="Switch Active Window">
          <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
            {windowsList.map((win) => (
              <div
                key={`${win.hwnd}-${win.pid}`}
                className="flex items-center justify-between gap-2 rounded-xl border border-cyan-500/15 bg-slate-950/65 px-3 py-2"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 truncate text-xs text-slate-100">
                    <AppWindow className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
                    <span className="truncate">{win.title}</span>
                  </div>
                  <div className="font-mono text-[10px] text-slate-400">
                    {win.process_name} • HWND {win.hwnd}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={emergencyStopped || busyAction !== null}
                  onClick={() =>
                    void runAction(`win-${win.hwnd}`, async () => {
                      await apiClient.switchPCWindow(String(win.hwnd));
                      setNotice(`Focused window '${win.title}'.`);
                    })
                  }
                  className="shrink-0 rounded-lg border border-cyan-400/35 bg-cyan-500/15 px-2.5 py-1 font-mono text-[11px] text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-40"
                >
                  Focus
                </button>
              </div>
            ))}
            {windowsList.length === 0 && (
              <p className="font-mono text-xs text-slate-400">No titled desktop windows enumerated.</p>
            )}
          </div>
        </HudFrame>
      </div>

      {/* File Management & Automation */}
      <div className="grid gap-6 lg:grid-cols-2">
        <HudFrame tag="SANDBOXED FILESYSTEM" title="Files & Documents">
          <div className="space-y-4">
            <div className="flex gap-2">
              <input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search file or folder name..."
                className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-cyan-400"
              />
              <button
                type="button"
                disabled={emergencyStopped || busyAction !== null}
                onClick={() =>
                  void runAction('search', async () => {
                    const res = await apiClient.searchPCFiles(searchQuery, 'all');
                    setSearchResults(res.items);
                    setNotice(`Found ${res.items.length} matching paths.`);
                  })
                }
                className="inline-flex items-center gap-1 rounded-xl border border-cyan-400/40 bg-cyan-500/20 px-3.5 py-2 font-mono text-xs text-cyan-200"
              >
                <Search className="h-3.5 w-3.5" />
                Search
              </button>
            </div>

            {searchResults.length > 0 && (
              <div className="max-h-32 space-y-1 overflow-y-auto rounded-xl border border-cyan-500/15 bg-slate-950/60 p-2">
                {searchResults.map((item) => (
                  <button
                    key={item.path}
                    type="button"
                    onClick={() => setDocPath(item.path)}
                    className="flex w-full items-center justify-between rounded-lg px-2 py-1 text-left font-mono text-[11px] text-slate-200 hover:bg-cyan-500/10"
                  >
                    <span className="truncate">{item.path}</span>
                    <span className="ml-2 shrink-0 text-cyan-400">{item.type}</span>
                  </button>
                ))}
              </div>
            )}

            <div className="flex gap-2">
              <input
                value={folderPath}
                onChange={(e) => setFolderPath(e.target.value)}
                placeholder="Relative or allowed folder path"
                className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
              />
              <button
                type="button"
                disabled={emergencyStopped || busyAction !== null}
                onClick={() =>
                  void runAction('mkdir', async () => {
                    const res = await apiClient.createPCFolder(folderPath);
                    setNotice(`Folder ready: ${res.path}`);
                  })
                }
                className="inline-flex items-center gap-1 rounded-xl border border-cyan-400/40 bg-cyan-500/15 px-3 py-2 font-mono text-xs text-cyan-200"
              >
                <FolderPlus className="h-3.5 w-3.5" />
                Create Folder
              </button>
            </div>

            <div className="space-y-2 border-t border-cyan-500/15 pt-3">
              <div className="flex gap-2">
                <input
                  value={docPath}
                  onChange={(e) => setDocPath(e.target.value)}
                  placeholder="Document path inside allowed dirs"
                  className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                />
                <button
                  type="button"
                  disabled={emergencyStopped || busyAction !== null}
                  onClick={() =>
                    void runAction('read', async () => {
                      const res = await apiClient.readPCDocument(docPath);
                      setDocPreview(res);
                    })
                  }
                  className="inline-flex items-center gap-1 rounded-xl border border-cyan-400/40 bg-cyan-500/15 px-3 py-2 font-mono text-xs text-cyan-200"
                >
                  <FileText className="h-3.5 w-3.5" />
                  Read
                </button>
                <button
                  type="button"
                  disabled={emergencyStopped || busyAction !== null}
                  onClick={() =>
                    void runAction('delete-req', async () => {
                      await apiClient.deletePCFile(docPath);
                      setNotice('Delete request queued in Pending Confirmations.');
                    })
                  }
                  className="inline-flex items-center gap-1 rounded-xl border border-red-400/35 bg-red-500/15 px-3 py-2 font-mono text-xs text-red-200"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Delete
                </button>
              </div>

              <div className="flex gap-2">
                <input
                  value={renameNewName}
                  onChange={(e) => setRenameNewName(e.target.value)}
                  placeholder="New filename for rename..."
                  className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-1.5 font-mono text-xs text-slate-100"
                />
                <button
                  type="button"
                  disabled={emergencyStopped || busyAction !== null || !renameNewName.trim()}
                  onClick={() =>
                    void runAction('rename-req', async () => {
                      await apiClient.renamePCFile(docPath, renameNewName.trim());
                      setNotice('Rename request queued in Pending Confirmations.');
                    })
                  }
                  className="rounded-xl border border-amber-400/40 bg-amber-500/15 px-3 py-1.5 font-mono text-xs text-amber-200 disabled:opacity-40"
                >
                  Queue Rename
                </button>
              </div>

              {docPreview && (
                <pre className="max-h-40 overflow-auto rounded-xl border border-cyan-500/20 bg-slate-950/90 p-3 font-mono text-[11px] text-cyan-100">
                  {docPreview.content}
                </pre>
              )}
            </div>
          </div>
        </HudFrame>

        <HudFrame tag="AUTOMATION // RESTRICTED" title="Volume, PowerShell, Scripts & Capture">
          <div className="space-y-4">
            {/* System Volume */}
            <div>
              <p className="mb-2 font-mono text-[11px] uppercase tracking-wider text-slate-400">
                Windows Master Audio
              </p>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={emergencyStopped || busyAction !== null}
                  onClick={() =>
                    void runAction('vol-down', async () => {
                      await apiClient.controlPCVolume('down', 2);
                      setNotice('Decreased Windows volume.');
                    })
                  }
                  className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/35 bg-cyan-500/10 px-3.5 py-2 font-mono text-xs text-cyan-200 hover:bg-cyan-500/20"
                >
                  <Volume2 className="h-3.5 w-3.5" />
                  Vol -
                </button>
                <button
                  type="button"
                  disabled={emergencyStopped || busyAction !== null}
                  onClick={() =>
                    void runAction('vol-up', async () => {
                      await apiClient.controlPCVolume('up', 2);
                      setNotice('Increased Windows volume.');
                    })
                  }
                  className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/35 bg-cyan-500/10 px-3.5 py-2 font-mono text-xs text-cyan-200 hover:bg-cyan-500/20"
                >
                  <Volume2 className="h-3.5 w-3.5" />
                  Vol +
                </button>
                <button
                  type="button"
                  disabled={emergencyStopped || busyAction !== null}
                  onClick={() =>
                    void runAction('vol-mute', async () => {
                      await apiClient.controlPCVolume('mute', 1);
                      setNotice('Toggled Windows audio mute.');
                    })
                  }
                  className="inline-flex items-center gap-1.5 rounded-xl border border-amber-400/35 bg-amber-500/10 px-3.5 py-2 font-mono text-xs text-amber-200 hover:bg-amber-500/20"
                >
                  <VolumeX className="h-3.5 w-3.5" />
                  Mute Toggle
                </button>
                <button
                  type="button"
                  disabled={emergencyStopped || busyAction !== null}
                  onClick={() =>
                    void runAction('screenshot', async () => {
                      await apiClient.requestPCScreenshot();
                      setNotice('Screenshot queued for explicit confirmation above.');
                    })
                  }
                  className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/40 bg-cyan-500/20 px-3.5 py-2 font-mono text-xs text-cyan-100 hover:bg-cyan-500/30"
                >
                  <Camera className="h-3.5 w-3.5" />
                  Queue Screenshot
                </button>
              </div>
            </div>

            {/* Predefined PowerShell */}
            <div className="border-t border-cyan-500/15 pt-3">
              <p className="mb-2 flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-wider text-slate-400">
                <Terminal className="h-3.5 w-3.5 text-cyan-400" />
                Predefined PowerShell Commands (Queues Confirmation)
              </p>
              <div className="flex flex-wrap gap-2">
                {(status?.predefined_powershell ?? []).map((cmd) => (
                  <button
                    key={cmd.id}
                    type="button"
                    title={cmd.description}
                    disabled={emergencyStopped || busyAction !== null}
                    onClick={() =>
                      void runAction(`ps-${cmd.id}`, async () => {
                        await apiClient.runPCPredefinedPowerShell(cmd.id);
                        setNotice(`Queued '${cmd.label}' in Pending Confirmations.`);
                      })
                    }
                    className="rounded-xl border border-cyan-500/25 bg-slate-950/75 px-3 py-1.5 font-mono text-[11px] text-cyan-200 hover:border-cyan-400/50 hover:bg-cyan-500/15 disabled:opacity-40"
                  >
                    {cmd.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Approved Scripts */}
            <div className="border-t border-cyan-500/15 pt-3">
              <p className="mb-2 font-mono text-[11px] uppercase tracking-wider text-slate-400">
                Approved Scripts (scripts/approved)
              </p>
              <div className="flex flex-wrap gap-2">
                {(status?.approved_scripts ?? []).map((script) => (
                  <button
                    key={script.name}
                    type="button"
                    disabled={emergencyStopped || busyAction !== null}
                    onClick={() =>
                      void runAction(`script-${script.name}`, async () => {
                        await apiClient.runPCApprovedScript(script.name);
                        setNotice(`Queued approved script '${script.name}' for confirmation.`);
                      })
                    }
                    className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/35 bg-cyan-500/15 px-3 py-1.5 font-mono text-xs text-cyan-100 hover:bg-cyan-500/25"
                  >
                    <Play className="h-3 w-3" />
                    {script.name}
                  </button>
                ))}
              </div>
            </div>

            {psOutput && (
              <pre className="max-h-36 overflow-auto rounded-xl border border-emerald-400/25 bg-slate-950/90 p-3 font-mono text-[11px] text-emerald-200">
                {psOutput}
              </pre>
            )}
          </div>
        </HudFrame>
      </div>

      {/* Audit Log */}
      <HudFrame tag="AUDIT TRAIL // IMMUTABLE" title="PC Agent Execution Log">
        <div className="max-h-64 overflow-y-auto">
          <table className="w-full text-left font-mono text-xs">
            <thead>
              <tr className="border-b border-cyan-500/15 text-[10px] uppercase tracking-wider text-slate-400">
                <th className="py-2 pr-3">ID</th>
                <th className="py-2 pr-3">Action</th>
                <th className="py-2 pr-3">Target</th>
                <th className="py-2 pr-3">Actor</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2">Time</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {logs.map((row) => (
                <tr key={row.id} className="hover:bg-cyan-500/5">
                  <td className="py-1.5 pr-3 text-slate-500">#{row.id}</td>
                  <td className="py-1.5 pr-3 text-cyan-200">{row.action}</td>
                  <td className="max-w-xs truncate py-1.5 pr-3 text-slate-300">{row.target}</td>
                  <td className="py-1.5 pr-3 text-slate-400">{row.actor}</td>
                  <td className="py-1.5 pr-3">
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] ${
                        row.status === 'executed'
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : row.status === 'pending_confirmation'
                            ? 'bg-amber-500/15 text-amber-300'
                            : 'bg-red-500/15 text-red-300'
                      }`}
                    >
                      {row.status}
                    </span>
                  </td>
                  <td className="py-1.5 text-slate-500">
                    {new Date(row.created_at).toLocaleTimeString()}
                  </td>
                </tr>
              ))}
              {logs.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-4 text-center text-slate-400">
                    No PC Agent actions logged yet.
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
