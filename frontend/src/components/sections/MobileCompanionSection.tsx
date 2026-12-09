import { FormEvent, useCallback, useEffect, useState } from 'react';
import {
  Bell,
  CheckCircle2,
  Download,
  KeyRound,
  Lock,
  Phone,
  RefreshCw,
  ShieldAlert,
  Smartphone,
  Trash2,
  Unlink,
} from 'lucide-react';
import {
  clearStoredMobileCredentials,
  dispatchLocalHudNotification,
  getNotificationSupportStatus,
  getStoredMobileCredentials,
  getStoredServerUrl,
  isCapacitorNative,
  requestMobileNotificationPermission,
  setStoredMobileCredentials,
  setStoredServerUrl,
} from '../../platform/mobileBridge';
import { apiClient, ApiClientError } from '../../services/apiClient';
import type {
  MobilePairInitiateResponse,
  MobileTransportInfoResponse,
  PairedDeviceItem,
} from '../../types/api';
import type { NavSectionId } from '../../types/hud';
import { HudFrame } from '../hud/HudFrame';

interface MobileCompanionSectionProps {
  onNavigate: (section: NavSectionId) => void;
  onPairedChanged: () => void;
  canInstallPwa: boolean;
  onTriggerInstallPwa: () => Promise<void>;
}

export function MobileCompanionSection({
  onNavigate,
  onPairedChanged,
  canInstallPwa,
  onTriggerInstallPwa,
}: MobileCompanionSectionProps) {
  const [transport, setTransport] = useState<MobileTransportInfoResponse | null>(null);
  const [devices, setDevices] = useState<PairedDeviceItem[]>([]);
  const [activePairing, setActivePairing] = useState<MobilePairInitiateResponse | null>(null);
  const [localCreds, setLocalCreds] = useState(() => getStoredMobileCredentials());
  const [verifiedDevice, setVerifiedDevice] = useState<PairedDeviceItem | null>(null);
  const [serverUrlInput, setServerUrlInput] = useState(() => getStoredServerUrl());
  const [notifPermission, setNotifPermission] = useState<NotificationPermission | 'unsupported'>(() =>
    getNotificationSupportStatus()
  );

  // Desktop pairing initiation options
  const [pairLabel, setPairLabel] = useState('Android Companion');
  const [allowMonitor, setAllowMonitor] = useState(true);
  const [allowControl, setAllowControl] = useState(true);

  // Mobile pairing completion form
  const [pairingCodeInput, setPairingCodeInput] = useState(() => {
    try {
      const params = new URLSearchParams(window.location.search);
      return params.get('pair')?.trim() ?? '';
    } catch {
      return '';
    }
  });
  const [deviceNameInput, setDeviceNameInput] = useState('Android PWA');

  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const loadMobileState = useCallback(async () => {
    try {
      const info = await apiClient.getMobileInfo();
      setTransport(info);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to reach Mobile Companion API.');
    }

    const stored = getStoredMobileCredentials();
    setLocalCreds(stored);
    if (stored.deviceToken) {
      try {
        const profile = await apiClient.getMobileDeviceProfile(stored.deviceToken);
        setVerifiedDevice(profile.device);
      } catch {
        setVerifiedDevice(null);
      }
    } else {
      setVerifiedDevice(null);
    }

    // Load paired devices list if running on localhost desktop admin
    try {
      const devRes = await apiClient.listPairedDevices();
      setDevices(devRes.devices);
    } catch {
      // Remote non-loopback devices will get 403 on host admin device list (expected)
    }
  }, []);

  useEffect(() => {
    void loadMobileState();
  }, [loadMobileState]);

  const runAction = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    setNotice(null);
    setErrorMsg(null);
    try {
      await fn();
      await loadMobileState();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`${err.code}: ${err.message}`);
      } else if (err instanceof Error) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg('Operation failed.');
      }
    } finally {
      setBusy(null);
    }
  };

  const handleCompletePairing = async (e: FormEvent) => {
    e.preventDefault();
    if (!pairingCodeInput.trim()) return;
    await runAction('pair-complete', async () => {
      const res = await apiClient.completeMobilePairing({
        pairing_code: pairingCodeInput.trim(),
        device_name: deviceNameInput.trim() || 'Android PWA',
        platform: isCapacitorNative() ? 'capacitor_android' : 'android_pwa',
      });
      setStoredMobileCredentials({
        deviceId: res.device.id,
        deviceName: res.device.device_name,
        deviceToken: res.device_token,
      });
      setPairingCodeInput('');
      setVerifiedDevice(res.device);
      setNotice(
        `Device '${res.device.device_name}' paired and authorized! PC telemetry & actions now authenticate via device token.`
      );
      onPairedChanged();
    });
  };

  return (
    <div className="space-y-6">
      {/* Transport & Security Banner */}
      <div
        className={`flex flex-wrap items-center justify-between gap-4 rounded-2xl border p-4 ${
          transport?.secure_transport_ok !== false
            ? 'border-cyan-500/30 bg-slate-950/75'
            : 'border-red-500/50 bg-red-950/30'
        }`}
      >
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-cyan-400/40 bg-cyan-500/15 text-cyan-300">
            <Lock className="h-5 w-5" />
          </div>
          <div>
            <p className="font-mono text-[11px] uppercase tracking-[0.2em] text-cyan-300">
              ANDROID PWA &amp; CAPACITOR-READY BRIDGE // {transport?.request_protocol?.toUpperCase() ?? 'HTTPS'}
            </p>
            <h3 className="text-base font-semibold text-white">
              {verifiedDevice
                ? `Authorized Device: ${verifiedDevice.device_name} (${verifiedDevice.platform})`
                : transport?.request_is_loopback
                  ? 'Desktop Host Mode — Pair & Manage Android Devices'
                  : 'Remote Mobile Mode — Pair with Desktop Host Code'}
            </h3>
            <p className="mt-0.5 font-mono text-[11px] text-slate-400">
              {transport?.secure_transport_ok === false
                ? 'Insecure remote HTTP detected. Switch to HTTPS so remote pairing and PC controls are permitted.'
                : 'Same SQLite database, AI Brain, Memory, Voice & authenticated PC Agent shared across Desktop and Android.'}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {canInstallPwa && (
            <button
              type="button"
              onClick={() => void onTriggerInstallPwa()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-400/45 bg-emerald-500/20 px-3.5 py-2 font-mono text-xs font-semibold text-emerald-200 hover:bg-emerald-500/30"
            >
              <Download className="h-3.5 w-3.5" />
              Install PWA
            </button>
          )}
          <button
            type="button"
            onClick={() => void loadMobileState()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-500/30 bg-slate-900/80 px-3 py-2 font-mono text-xs text-cyan-200"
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

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Pair This Mobile Device + Remote Endpoint */}
        <div className="space-y-6 lg:col-span-6">
          <HudFrame tag="THIS DEVICE // AUTHENTICATION" title="Pair Android / Mobile Device">
            {verifiedDevice ? (
              <div className="space-y-3">
                <div className="rounded-xl border border-emerald-400/35 bg-emerald-500/10 p-3.5">
                  <div className="flex items-center gap-2 font-mono text-xs font-semibold text-emerald-200">
                    <CheckCircle2 className="h-4 w-4" />
                    Device Authorized ({verifiedDevice.token_prefix}…)
                  </div>
                  <p className="mt-1 font-mono text-[11px] text-slate-300">
                    Permissions: Monitor PC ({verifiedDevice.can_monitor_pc ? 'Allowed' : 'No'}) •
                    Control PC ({verifiedDevice.can_control_pc ? 'Allowed' : 'Read-Only'})
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    clearStoredMobileCredentials();
                    setLocalCreds({ deviceId: null, deviceName: null, deviceToken: null });
                    setVerifiedDevice(null);
                    setNotice('Unpaired local browser token.');
                    onPairedChanged();
                  }}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-red-400/40 bg-red-500/15 px-3.5 py-2 font-mono text-xs text-red-200 hover:bg-red-500/25"
                >
                  <Unlink className="h-3.5 w-3.5" />
                  Unpair This Device
                </button>
              </div>
            ) : (
              <form onSubmit={(e) => void handleCompletePairing(e)} className="space-y-3">
                {localCreds.deviceToken && (
                  <div className="flex items-center gap-2 rounded-xl border border-amber-400/40 bg-amber-500/10 p-2.5 font-mono text-[11px] text-amber-200">
                    <ShieldAlert className="h-4 w-4 shrink-0" />
                    Stored token could not be verified (possibly revoked). Pair again with a fresh code.
                  </div>
                )}
                <div className="grid gap-2 sm:grid-cols-2">
                  <input
                    value={pairingCodeInput}
                    onChange={(e) => setPairingCodeInput(e.target.value)}
                    placeholder="Pairing Code (e.g. ABCD-1234)"
                    className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs uppercase text-slate-100"
                  />
                  <input
                    value={deviceNameInput}
                    onChange={(e) => setDeviceNameInput(e.target.value)}
                    placeholder="Device Name (e.g. Pixel 9)"
                    className="rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                  />
                </div>
                <button
                  type="submit"
                  disabled={busy !== null}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/45 bg-cyan-500/20 px-4 py-2 font-mono text-xs font-semibold text-cyan-100 hover:bg-cyan-500/30"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  Authorize This Device
                </button>
              </form>
            )}

            {/* Capacitor / Remote HTTPS Server Override */}
            <div className="mt-4 border-t border-cyan-500/15 pt-4">
              <label className="mb-1.5 block font-mono text-[11px] uppercase tracking-wider text-slate-400">
                Remote HTTPS Backend URL (Optional / Capacitor Native Override)
              </label>
              <div className="flex gap-2">
                <input
                  value={serverUrlInput}
                  onChange={(e) => setServerUrlInput(e.target.value)}
                  placeholder="https://jarvis.yourdomain.com (blank = same origin)"
                  className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                />
                <button
                  type="button"
                  onClick={() => {
                    setStoredServerUrl(serverUrlInput);
                    setNotice(
                      serverUrlInput.trim()
                        ? `Updated remote backend URL to ${serverUrlInput.trim()}`
                        : 'Reset backend target to same-origin PWA host.'
                    );
                  }}
                  className="rounded-xl border border-cyan-400/40 bg-cyan-500/15 px-3 py-2 font-mono text-xs text-cyan-200"
                >
                  Apply
                </button>
              </div>
            </div>
          </HudFrame>

          {/* Notifications & Mobile Quick Actions */}
          <HudFrame tag="PUSH & PWA CAPABILITIES" title="Android Notifications & Shortcuts">
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-cyan-500/20 bg-slate-950/65 p-3">
                <div className="font-mono text-xs">
                  <div className="flex items-center gap-1.5 text-slate-200">
                    <Bell className="h-3.5 w-3.5 text-cyan-400" />
                    Browser Notifications: <span className="text-cyan-300">{notifPermission}</span>
                  </div>
                </div>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={async () => {
                      const res = await requestMobileNotificationPermission();
                      setNotifPermission(res);
                    }}
                    className="rounded-lg border border-cyan-400/40 bg-cyan-500/15 px-2.5 py-1 font-mono text-[11px] text-cyan-200"
                  >
                    Enable Alerts
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      const ok = await dispatchLocalHudNotification(
                        'J.A.R.V.I.S. Alert',
                        'Mobile Companion notifications are active.'
                      );
                      setNotice(
                        ok
                          ? 'Dispatched test notification.'
                          : 'Notifications are not permitted or unsupported in this browser.'
                      );
                    }}
                    className="rounded-lg border border-cyan-500/25 bg-slate-900/75 px-2.5 py-1 font-mono text-[11px] text-slate-200"
                  >
                    Test Alert
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {(
                  [
                    ['conversation', 'AI Chat'],
                    ['voice', 'Voice Studio'],
                    ['memory', 'Memory Vault'],
                    ['monitoring', 'PC Telemetry'],
                    ['automation', 'PC Control'],
                    ['whatsapp', 'WhatsApp'],
                  ] as const
                ).map(([sec, title]) => (
                  <button
                    key={sec}
                    type="button"
                    onClick={() => onNavigate(sec)}
                    className="rounded-xl border border-cyan-500/20 bg-slate-950/70 px-3 py-2 text-left font-mono text-xs text-cyan-200 hover:border-cyan-400/50 hover:bg-cyan-500/10"
                  >
                    {title}
                  </button>
                ))}
              </div>
            </div>
          </HudFrame>
        </div>

        {/* Desktop Host Pairing Issuer + Authorized Devices List */}
        <div className="space-y-6 lg:col-span-6">
          <HudFrame tag="DESKTOP HOST ADMIN // LOCALHOST ONLY" title="Authorize Android Device">
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-3">
                <input
                  value={pairLabel}
                  onChange={(e) => setPairLabel(e.target.value)}
                  placeholder="Preset device label"
                  className="flex-1 rounded-xl border border-cyan-500/25 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-100"
                />
                <label className="flex items-center gap-1.5 font-mono text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={allowMonitor}
                    onChange={(e) => setAllowMonitor(e.target.checked)}
                  />
                  Monitor PC
                </label>
                <label className="flex items-center gap-1.5 font-mono text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={allowControl}
                    onChange={(e) => setAllowControl(e.target.checked)}
                  />
                  Control PC
                </label>
              </div>

              <button
                type="button"
                disabled={busy !== null}
                onClick={() =>
                  void runAction('initiate', async () => {
                    const code = await apiClient.initiateMobilePairing({
                      label: pairLabel,
                      can_monitor_pc: allowMonitor,
                      can_control_pc: allowControl,
                    });
                    setActivePairing(code);
                    setNotice('One-time pairing code generated. Enter it on your Android PWA.');
                  })
                }
                className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/50 bg-cyan-500/20 px-4 py-2 font-mono text-xs font-semibold text-cyan-100 hover:bg-cyan-500/30"
              >
                <Smartphone className="h-3.5 w-3.5" />
                Generate One-Time Pairing Code
              </button>

              {activePairing && (
                <div className="rounded-xl border border-cyan-400/45 bg-cyan-500/10 p-4 text-center">
                  <p className="font-mono text-[10px] uppercase tracking-[0.24em] text-cyan-300">
                    SINGLE-USE PAIRING CODE (EXPIRES IN {activePairing.ttl_seconds}s)
                  </p>
                  <p className="mt-1 font-mono text-2xl font-bold tracking-[0.25em] text-white">
                    {activePairing.pairing_code}
                  </p>
                  {activePairing.pairing_url && (
                    <p className="mt-2 truncate font-mono text-[11px] text-cyan-200">
                      {activePairing.pairing_url}
                    </p>
                  )}
                </div>
              )}
            </div>

            <div className="mt-5 space-y-2 border-t border-cyan-500/15 pt-4">
              <p className="font-mono text-[11px] uppercase tracking-wider text-slate-400">
                Paired Devices ({devices.length})
              </p>
              {devices.map((dev) => (
                <div
                  key={dev.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-cyan-500/15 bg-slate-950/65 p-3"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 font-mono text-xs font-semibold text-slate-100">
                      <Phone className="h-3.5 w-3.5 text-cyan-400" />
                      {dev.device_name}
                      <span className="text-[10px] text-cyan-400">({dev.platform})</span>
                    </div>
                    <div className="mt-0.5 font-mono text-[10px] text-slate-400">
                      {dev.token_prefix}… • Monitor: {dev.can_monitor_pc ? 'Yes' : 'No'} • Control:{' '}
                      {dev.can_control_pc ? 'Yes' : 'No'} • Status:{' '}
                      <span className={dev.revoked ? 'text-red-300' : 'text-emerald-300'}>
                        {dev.revoked ? 'REVOKED' : 'ACTIVE'}
                      </span>
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() =>
                        void runAction(`toggle-ctrl-${dev.id}`, async () => {
                          await apiClient.updatePairedDevice(dev.id, {
                            can_control_pc: !dev.can_control_pc,
                          });
                        })
                      }
                      className="rounded-lg border border-cyan-400/35 bg-cyan-500/10 px-2 py-1 font-mono text-[10px] text-cyan-200"
                    >
                      {dev.can_control_pc ? 'Set Read-Only' : 'Allow Control'}
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void runAction(`revoke-${dev.id}`, async () => {
                          await apiClient.updatePairedDevice(dev.id, { revoked: !dev.revoked });
                        })
                      }
                      className="rounded-lg border border-amber-400/35 bg-amber-500/10 px-2 py-1 font-mono text-[10px] text-amber-200"
                    >
                      {dev.revoked ? 'Restore' : 'Revoke'}
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete ${dev.device_name}`}
                      onClick={() =>
                        void runAction(`del-${dev.id}`, async () => {
                          await apiClient.deletePairedDevice(dev.id);
                        })
                      }
                      className="rounded-lg border border-red-400/35 bg-red-500/10 p-1.5 text-red-200"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              ))}
              {devices.length === 0 && (
                <p className="font-mono text-xs text-slate-400">
                  No Android or mobile companion devices paired yet.
                </p>
              )}
            </div>
          </HudFrame>

          <HudFrame tag="INSTALL & ARCHITECTURE" title="Install PWA on Android (Capacitor-Ready)">
            <ol className="list-decimal space-y-1.5 pl-5 text-xs leading-relaxed text-slate-300">
              <li>
                Serve JARVIS over <strong>HTTPS</strong> (reverse proxy, Cloudflare Tunnel, or Tailscale
                HTTPS) pointing to your Windows host.
              </li>
              <li>
                Open the HTTPS URL in <strong>Chrome for Android</strong>, tap{' '}
                <strong>Menu → Add to Home screen / Install app</strong> (or tap{' '}
                <strong>Install PWA</strong> above).
              </li>
              <li>
                On desktop, click <strong>Generate One-Time Pairing Code</strong>, then enter it on
                Android under <strong>Mobile Companion</strong> to issue a revocable{' '}
                <code>X-Jarvis-Device-Token</code>.
              </li>
              <li>
                All platform storage, HTTPS endpoint overrides, and notification APIs live in{' '}
                <code className="text-cyan-300">frontend/src/platform/mobileBridge.ts</code> for
                drop-in Capacitor Android packaging.
              </li>
            </ol>
          </HudFrame>
        </div>
      </div>
    </div>
  );
}
