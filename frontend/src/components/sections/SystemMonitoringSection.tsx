import { useState } from 'react';
import { Cpu, HardDrive, Network, RefreshCw, Thermometer } from 'lucide-react';
import type { WsLogEntry } from '../../hooks/useWebSocket';
import type { WsConnectionState } from '../../services/wsClient';
import type { HealthResponse, PCTelemetryResponse, SystemInfoResponse } from '../../types/api';
import { HealthPanel } from '../HealthPanel';
import { WebSocketPanel } from '../WebSocketPanel';
import { HudFrame } from '../hud/HudFrame';
import { MetricGauge } from '../hud/MetricGauge';

interface SystemMonitoringSectionProps {
  health: HealthResponse | null;
  systemInfo: SystemInfoResponse | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  wsState: WsConnectionState;
  clientId: string | null;
  activeClients: number;
  wsLogs: WsLogEntry[];
  onPing: () => boolean;
  onBroadcast: (msg: string) => boolean;
  onReconnect: () => void;
  onDisconnect: () => void;
  pcTelemetry: PCTelemetryResponse | null;
  onRefreshTelemetry: () => void;
}

export function SystemMonitoringSection({
  health,
  systemInfo,
  loading,
  error,
  onRefresh,
  wsState,
  clientId,
  activeClients,
  wsLogs,
  onPing,
  onBroadcast,
  onReconnect,
  onDisconnect,
  pcTelemetry,
  onRefreshTelemetry,
}: SystemMonitoringSectionProps) {
  const [sortBy, setSortBy] = useState<'cpu' | 'memory'>('cpu');

  const sortedProcesses = [...(pcTelemetry?.processes ?? [])].sort((a, b) =>
    sortBy === 'memory' ? b.memory_mb - a.memory_mb : b.cpu_percent - a.cpu_percent
  );

  const uptimeHours = pcTelemetry ? Math.floor(pcTelemetry.uptime_seconds / 3600) : 0;
  const uptimeMinutes = pcTelemetry ? Math.floor((pcTelemetry.uptime_seconds % 3600) / 60) : 0;

  return (
    <div className="space-y-6">
      <div className="grid gap-6 xl:grid-cols-12">
        <div className="xl:col-span-7">
          <HealthPanel
            health={health}
            systemInfo={systemInfo}
            loading={loading}
            error={error}
            onRefresh={() => {
              onRefresh();
              onRefreshTelemetry();
            }}
          />
        </div>

        <div className="xl:col-span-5">
          <HudFrame
            tag="HOST SENSOR ARRAY // LIVE"
            title="Live Compute Telemetry"
            rightSlot={
              <button
                type="button"
                onClick={onRefreshTelemetry}
                className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1 font-mono text-[11px] text-cyan-200 hover:bg-cyan-500/20"
              >
                <RefreshCw className="h-3 w-3" />
                Sample
              </button>
            }
          >
            <div className="space-y-3">
              <MetricGauge
                label="CPU Core Cluster"
                code="CPU"
                valuePercent={pcTelemetry ? pcTelemetry.cpu.percent : null}
                specText={
                  pcTelemetry
                    ? `${pcTelemetry.cpu.physical_cores} Physical / ${pcTelemetry.cpu.logical_cores} Logical${pcTelemetry.cpu.frequency_mhz ? ` • ${Math.round(pcTelemetry.cpu.frequency_mhz)} MHz` : ''}`
                    : 'Waiting for psutil telemetry'
                }
                statusNote={
                  pcTelemetry
                    ? `UPTIME ${uptimeHours}h ${uptimeMinutes}m • ${pcTelemetry.hostname}`
                    : 'HOST // CONNECTING'
                }
              />
              <MetricGauge
                label="GPU Compute Engine"
                code="GPU"
                valuePercent={
                  pcTelemetry?.gpu.available
                    ? (pcTelemetry.gpu.utilization_percent ?? null)
                    : null
                }
                specText={
                  pcTelemetry?.gpu.available
                    ? `${pcTelemetry.gpu.name ?? 'NVIDIA GPU'}`
                    : pcTelemetry?.gpu.message ?? 'No NVIDIA telemetry exposed'
                }
                statusNote={
                  pcTelemetry?.gpu.available
                    ? `VRAM ${pcTelemetry.gpu.memory_used_mb ?? 0}/${pcTelemetry.gpu.memory_total_mb ?? 0} MB • ${pcTelemetry.gpu.temperature_c ?? '--'}°C`
                    : 'GPU // STANDBY'
                }
              />
              <MetricGauge
                label="System Memory"
                code="RAM"
                valuePercent={pcTelemetry ? pcTelemetry.memory.percent : null}
                specText={
                  pcTelemetry
                    ? `${pcTelemetry.memory.used_gb} GB used of ${pcTelemetry.memory.total_gb} GB`
                    : 'Waiting for psutil memory telemetry'
                }
                statusNote={
                  pcTelemetry
                    ? `${pcTelemetry.memory.available_gb} GB free`
                    : 'RAM // CONNECTING'
                }
              />
            </div>
          </HudFrame>
        </div>
      </div>

      {/* Disks, Network & Temperatures */}
      <div className="grid gap-6 lg:grid-cols-3">
        <HudFrame tag="STORAGE VOLUMES" title="Disk Partitions">
          <div className="space-y-3">
            {(pcTelemetry?.disks ?? []).map((disk) => (
              <div
                key={disk.mountpoint}
                className="rounded-xl border border-cyan-500/15 bg-slate-950/60 p-3"
              >
                <div className="flex items-center justify-between font-mono text-xs">
                  <span className="flex items-center gap-1.5 font-semibold text-cyan-200">
                    <HardDrive className="h-3.5 w-3.5 text-cyan-400" />
                    {disk.mountpoint} ({disk.fstype})
                  </span>
                  <span className="text-cyan-300">{disk.percent}%</span>
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-sky-500 to-cyan-300"
                    style={{ width: `${Math.min(100, disk.percent)}%` }}
                  />
                </div>
                <p className="mt-1.5 font-mono text-[10px] text-slate-400">
                  {disk.used_gb} GB used / {disk.total_gb} GB ({disk.free_gb} GB free)
                </p>
              </div>
            ))}
            {(!pcTelemetry || pcTelemetry.disks.length === 0) && (
              <p className="font-mono text-xs text-slate-400">No disk telemetry loaded yet.</p>
            )}
          </div>
        </HudFrame>

        <HudFrame tag="NIC INTERFACES" title="Network Status">
          {pcTelemetry ? (
            <div className="space-y-3">
              <div className="flex items-center justify-between rounded-xl border border-cyan-500/15 bg-slate-950/60 p-3 font-mono text-xs">
                <span className="flex items-center gap-2 text-slate-300">
                  <Network className="h-4 w-4 text-cyan-400" />
                  Link Status
                </span>
                <span
                  className={
                    pcTelemetry.network.connected ? 'text-emerald-300' : 'text-amber-300'
                  }
                >
                  {pcTelemetry.network.connected ? 'CONNECTED' : 'OFFLINE'}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2 font-mono text-xs">
                <div className="rounded-lg border border-cyan-500/15 bg-slate-950/60 p-2.5">
                  <div className="text-[10px] text-slate-400">TX SENT</div>
                  <div className="mt-1 text-cyan-200">{pcTelemetry.network.bytes_sent_mb} MB</div>
                </div>
                <div className="rounded-lg border border-cyan-500/15 bg-slate-950/60 p-2.5">
                  <div className="text-[10px] text-slate-400">RX RECV</div>
                  <div className="mt-1 text-cyan-200">{pcTelemetry.network.bytes_recv_mb} MB</div>
                </div>
              </div>
              <div className="space-y-1.5">
                {pcTelemetry.network.active_interfaces.slice(0, 4).map((nic) => (
                  <div
                    key={nic.name}
                    className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/50 px-2.5 py-1.5 font-mono text-[11px]"
                  >
                    <span className="truncate text-slate-300">{nic.name}</span>
                    <span className="text-cyan-300">
                      {nic.speed_mbps > 0 ? `${nic.speed_mbps} Mbps` : 'UP'}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <p className="font-mono text-xs text-slate-400">Waiting for network telemetry...</p>
          )}
        </HudFrame>

        <HudFrame tag="THERMAL SENSORS" title="Temperatures">
          {pcTelemetry?.temperatures.available ? (
            <div className="space-y-2.5">
              {pcTelemetry.temperatures.sensors.map((sensor, idx) => (
                <div
                  key={`${sensor.sensor}-${sensor.label}-${idx}`}
                  className="flex items-center justify-between rounded-xl border border-cyan-500/15 bg-slate-950/60 p-3 font-mono text-xs"
                >
                  <div>
                    <div className="flex items-center gap-1.5 text-slate-200">
                      <Thermometer className="h-3.5 w-3.5 text-cyan-400" />
                      {sensor.label}
                    </div>
                    <div className="text-[10px] text-slate-500">{sensor.sensor}</div>
                  </div>
                  <span className="text-sm font-semibold text-cyan-300">
                    {sensor.current_c}°C
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <div className="rounded-xl border border-cyan-500/15 bg-slate-950/60 p-4 font-mono text-xs text-slate-400">
              {pcTelemetry?.temperatures.message ??
                'Hardware thermal sensors are not exposed by Windows/drivers on this host.'}
            </div>
          )}
        </HudFrame>
      </div>

      {/* Running Processes Table */}
      <HudFrame
        tag="PROCESS MONITOR // PSUTIL"
        title="Running Processes"
        rightSlot={
          <div className="flex items-center gap-2 font-mono text-[11px]">
            <button
              type="button"
              onClick={() => setSortBy('cpu')}
              className={`rounded-lg border px-2.5 py-1 ${
                sortBy === 'cpu'
                  ? 'border-cyan-400/50 bg-cyan-500/20 text-cyan-200'
                  : 'border-slate-700 bg-slate-900/60 text-slate-400'
              }`}
            >
              Sort CPU
            </button>
            <button
              type="button"
              onClick={() => setSortBy('memory')}
              className={`rounded-lg border px-2.5 py-1 ${
                sortBy === 'memory'
                  ? 'border-cyan-400/50 bg-cyan-500/20 text-cyan-200'
                  : 'border-slate-700 bg-slate-900/60 text-slate-400'
              }`}
            >
              Sort RAM
            </button>
          </div>
        }
      >
        <div className="overflow-x-auto">
          <table className="w-full text-left font-mono text-xs">
            <thead>
              <tr className="border-b border-cyan-500/15 text-[10px] uppercase tracking-wider text-slate-400">
                <th className="py-2 pr-4">PID</th>
                <th className="py-2 pr-4">Process</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2 pr-4">CPU %</th>
                <th className="py-2">RAM (MB)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {sortedProcesses.map((proc) => (
                <tr key={proc.pid} className="hover:bg-cyan-500/5">
                  <td className="py-2 pr-4 text-slate-400">{proc.pid}</td>
                  <td className="flex items-center gap-1.5 py-2 pr-4 text-slate-200">
                    <Cpu className="h-3 w-3 text-cyan-400/70" />
                    {proc.name}
                  </td>
                  <td className="py-2 pr-4 text-slate-400">{proc.status}</td>
                  <td className="py-2 pr-4 text-cyan-300">{proc.cpu_percent.toFixed(1)}%</td>
                  <td className="py-2 text-sky-300">{proc.memory_mb.toFixed(1)} MB</td>
                </tr>
              ))}
              {sortedProcesses.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-4 text-center text-slate-400">
                    No running processes sampled yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </HudFrame>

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
  );
}
