import { useEffect, useState } from 'react';
import { Activity, ArrowUpRight, Radio, ShieldCheck } from 'lucide-react';
import { useCarvyBridge } from '../hooks/CarvyBridgeContext';
import { ActionButton, Panel, SectionLabel } from './ui';

function useOnlineState() {
  const [online, setOnline] = useState(() =>
    typeof navigator === 'undefined' ? true : navigator.onLine,
  );

  useEffect(() => {
    const sync = () => setOnline(navigator.onLine);
    window.addEventListener('online', sync);
    window.addEventListener('offline', sync);
    return () => {
      window.removeEventListener('online', sync);
      window.removeEventListener('offline', sync);
    };
  }, []);

  return online;
}

function formatClock(epochSeconds) {
  const num = Number(epochSeconds);
  if (!Number.isFinite(num) || num <= 0) return '';
  const date = new Date(num * 1000);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

export default function ActivityRail({ onNavigate }) {
  const online = useOnlineState();
  const {
    connectionState,
    status,
    authError,
    extensionConnected,
    permissions,
    missions,
    brainSignals,
    endpoint,
    tokenConfigured,
  } = useCarvyBridge();

  const connected = connectionState === 'connected';
  const latestSignal = brainSignals[brainSignals.length - 1] ?? null;
  const activeMission =
    missions.find((mission) => mission.status === 'running') ??
    missions.find((mission) => mission.status === 'pending') ??
    null;
  const latestMission = activeMission ?? missions[0] ?? null;

  const bridgeLabel = authError || connectionState === 'unauthorized'
    ? 'Auth rejected'
    : connected
      ? status === 'thinking'
        ? 'Live · Thinking'
        : status === 'speaking'
          ? 'Live · Speaking'
          : 'Live'
      : connectionState === 'connecting'
        ? 'Connecting'
        : 'Offline';

  const enabledPermCount = permissions
    ? ['contextEnabled', 'readWindowText', 'browserControl'].filter((k) =>
        Boolean(permissions[k]),
      ).length
    : 0;

  const activityTitle = activeMission
    ? activeMission.objective || 'Active mission'
    : latestSignal
      ? `${latestSignal.region} · ${latestSignal.phase}`
      : latestMission
        ? latestMission.objective || `Mission ${latestMission.status}`
        : connected
          ? 'Bridge live · Awaiting events'
          : 'Bridge offline';

  const activityDetail = activeMission
    ? `${activeMission.steps?.length ?? 0} tool step(s) in flight (${activeMission.status}).`
    : latestSignal
      ? `${latestSignal.summary}${latestSignal.receivedAt ? ` (${formatClock(latestSignal.receivedAt)})` : ''}`
      : latestMission
        ? `Last mission ${latestMission.status} with ${latestMission.steps?.length ?? 0} tool step(s)${latestMission.createdAt ? ` at ${formatClock(latestMission.createdAt)}` : ''}.`
        : 'Real mission and neural events from carvy_backend appear here as they happen.';

  return (
    <aside className="activity-rail" aria-label="System activity">
      <Panel className="rail-panel rail-activity">
        <SectionLabel side={<Activity size={14} />}>Activity</SectionLabel>
        <div
          className={`activity-empty ${latestSignal || latestMission ? 'has-data' : ''}`.trim()}
        >
          <span className="activity-scan" aria-hidden="true">
            <span />
            <span />
            <span />
          </span>
          <strong>{activityTitle}</strong>
          <p>{activityDetail}</p>
        </div>
        <ActionButton
          className="rail-link"
          onClick={() => onNavigate('activity-logs')}
        >
          Open activity logs
          <ArrowUpRight size={15} aria-hidden="true" />
        </ActionButton>
      </Panel>

      <Panel className="rail-panel">
        <SectionLabel side={<Radio size={14} />}>Environment</SectionLabel>
        <dl className="system-facts">
          <div>
            <dt>Bridge</dt>
            <dd className={connected ? 'fact-ok' : 'fact-warn'}>
              {bridgeLabel}
            </dd>
          </div>
          <div>
            <dt>Extension</dt>
            <dd className={extensionConnected ? 'fact-ok' : 'fact-warn'}>
              {extensionConnected ? 'Connected' : 'Disconnected'}
            </dd>
          </div>
          <div>
            <dt>Network</dt>
            <dd className={online ? 'fact-ok' : 'fact-warn'}>
              {online ? 'Online' : 'Offline'}
            </dd>
          </div>
          <div>
            <dt>Permissions</dt>
            <dd className={enabledPermCount > 0 ? 'fact-ok' : 'fact-warn'}>
              {permissions
                ? `${enabledPermCount}/3 active`
                : connected
                  ? 'Loading'
                  : 'Unavailable'}
            </dd>
          </div>
          <div>
            <dt>Endpoint</dt>
            <dd className="fact-mono" title={endpoint}>
              {endpoint.replace(/^wss?:\/\//, '')}
            </dd>
          </div>
          <div>
            <dt>Auth token</dt>
            <dd>{tokenConfigured ? 'Configured' : 'Not set'}</dd>
          </div>
        </dl>
        <p className="rail-note">
          Live status from carvy_backend WebSocket, Chrome extension bridge, and saved permissions.
        </p>
      </Panel>

      <Panel className="rail-panel rail-security">
        <SectionLabel side={<ShieldCheck size={14} />}>Security posture</SectionLabel>
        <div className="security-line">
          <span className="security-indicator" aria-hidden="true" />
          <div>
            <strong>Backend-owned authorization</strong>
            <p>
              {permissions
                ? `Context: ${permissions.contextEnabled ? 'On' : 'Off'} · Window text: ${permissions.readWindowText ? 'On' : 'Off'} · Browser: ${permissions.browserControl ? 'On' : 'Off'}`
                : 'Permissions and tool approvals are enforced exclusively by carvy_backend.'}
            </p>
          </div>
        </div>
        <ActionButton
          className="rail-link"
          onClick={() => onNavigate('security')}
        >
          Inspect security center
          <ArrowUpRight size={15} aria-hidden="true" />
        </ActionButton>
      </Panel>
    </aside>
  );
}
