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

export default function ActivityRail({ onNavigate }) {
  const online = useOnlineState();
  const { connectionState, missions, brainSignals } = useCarvyBridge();
  const latestSignal = brainSignals[brainSignals.length - 1] ?? null;
  const activeMission =
    missions.find((mission) => mission.status === 'running') ??
    missions.find((mission) => mission.status === 'pending') ??
    null;
  const wsUrl = import.meta.env.VITE_WS_URL || 'ws://localhost:8001/ws';
  const tokenConfigured = (() => {
    try {
      return Boolean(
        import.meta.env.VITE_CARVY_AUTH_TOKEN ||
          localStorage.getItem('carvy_auth_token'),
      );
    } catch {
      return Boolean(import.meta.env.VITE_CARVY_AUTH_TOKEN);
    }
  })();

  return (
    <aside className="activity-rail" aria-label="System activity">
      <Panel className="rail-panel rail-activity">
        <SectionLabel side={<Activity size={14} />}>Activity</SectionLabel>
        <div className={`activity-empty ${latestSignal || activeMission ? 'has-data' : ''}`.trim()}>
          <span className="activity-scan" aria-hidden="true">
            <span />
            <span />
            <span />
          </span>
          <strong>
            {activeMission
              ? activeMission.objective || 'Active mission'
              : latestSignal
                ? `${latestSignal.region} / ${latestSignal.phase}`
                : 'No shared events'}
          </strong>
          <p>
            {activeMission
              ? `${activeMission.steps?.length ?? 0} steps recorded in the live mission registry.`
              : latestSignal
                ? latestSignal.summary
                : 'Mission and brain telemetry will appear here when the backend publishes a real event. Nothing is fabricated.'}
          </p>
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
            <dt>Interface</dt>
            <dd>carvy-os</dd>
          </div>
          <div>
            <dt>Network</dt>
            <dd className={online ? 'fact-ok' : 'fact-warn'}>
              {online ? 'Online' : 'Offline'}
            </dd>
          </div>
          <div>
            <dt>Bridge</dt>
            <dd className={connectionState === 'connected' ? 'fact-ok' : 'fact-warn'}>
              {connectionState === 'connected' ? 'Live' : 'Offline'}
            </dd>
          </div>
          <div>
            <dt>Endpoint</dt>
            <dd className="fact-mono" title={wsUrl}>
              {wsUrl.replace(/^wss?:\/\//, '')}
            </dd>
          </div>
          <div>
            <dt>Auth token</dt>
            <dd>{tokenConfigured ? 'Configured' : 'Not set'}</dd>
          </div>
        </dl>
        <p className="rail-note">
          Environment values are read from Vite variables and the current
          browser session only.
        </p>
      </Panel>

      <Panel className="rail-panel rail-security">
        <SectionLabel side={<ShieldCheck size={14} />}>Security posture</SectionLabel>
        <div className="security-line">
          <span className="security-indicator" aria-hidden="true" />
          <div>
            <strong>Authorization is backend-owned</strong>
            <p>
              This interface will display permission state and approvals; it will
              never grant capabilities on its own.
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
