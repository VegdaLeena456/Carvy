import { useMemo } from 'react';
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  BrainCircuit,
  CheckCircle2,
  Clock3,
  Cpu,
  Database,
  Gauge,
  ListChecks,
  MessageSquare,
  Radar,
  ShieldCheck,
  Sparkles,
  Wrench,
  XCircle,
} from 'lucide-react';
import { useCarvyBridge } from '../hooks/CarvyBridgeContext';
import VoiceOrb from './VoiceOrb';
import { ActionButton, Badge, Panel, SectionLabel } from './ui';

const ACTIVE_STATUSES = new Set(['pending', 'running']);
const FAILED_STATUSES = new Set(['failed', 'cancelled']);
const SIGNAL_CAP = 60;
const MISSION_CAP = 50;

const QUICK_COMMANDS = [
  {
    id: 'conversation',
    label: 'Start new task',
    detail: 'Open the live conversation channel',
    icon: MessageSquare,
  },
  {
    id: 'mission-control',
    label: 'Mission Control',
    detail: 'Inspect lifecycle and tool steps',
    icon: Radar,
  },
  {
    id: 'agent-brain',
    label: 'Agent Brain',
    detail: 'Watch reasoning and execution signals',
    icon: BrainCircuit,
  },
  {
    id: 'activity-logs',
    label: 'Activity Logs',
    detail: 'Review the session event stream',
    icon: Activity,
  },
];

function seconds(value) {
  const numeric = Number(value);
  return Number.isFinite(numeric) && numeric > 0 ? numeric : 0;
}

function formatClock(value) {
  const date = new Date(seconds(value) * 1000);
  if (!seconds(value) || Number.isNaN(date.getTime())) return 'No time';
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function statusLabel(status) {
  if (status === 'pending') return 'Pending';
  if (status === 'running') return 'Running';
  if (status === 'completed') return 'Completed';
  if (status === 'cancelled') return 'Cancelled';
  if (status === 'failed') return 'Failed';
  return 'Unknown';
}

function statusTone(status) {
  if (status === 'completed') return 'cyan';
  if (FAILED_STATUSES.has(status)) return 'danger';
  return 'amber';
}

function missionFilter(mission) {
  if (ACTIVE_STATUSES.has(mission.status)) return 'active';
  if (mission.status === 'completed') return 'completed';
  if (FAILED_STATUSES.has(mission.status)) return 'failed';
  return 'other';
}

function OverviewRow({ icon: Icon, label, value, tone }) {
  return (
    <div className={`dash-overview-row is-${tone}`.trim()}>
      <span className="dash-overview-icon">
        <Icon size={14} strokeWidth={1.7} aria-hidden="true" />
      </span>
      <span className="dash-overview-copy">
        <strong>{label}</strong>
        <small>{value}</small>
      </span>
      <span className="dash-overview-led" aria-hidden="true" />
    </div>
  );
}

function MetricRing({ percent, label, value, detail, tone = 'cyan' }) {
  const safe = Math.max(0, Math.min(100, Math.round(percent)));
  return (
    <div className={`dash-ring is-${tone}`.trim()}>
      <div
        className="dash-ring-face"
        style={{ '--ring-progress': `${safe}%` }}
        role="img"
        aria-label={`${label}: ${value}`}
      >
        <span>{value}</span>
      </div>
      <strong>{label}</strong>
      <small>{detail}</small>
    </div>
  );
}

function MiniEmpty({ title, detail, actionLabel, onAction }) {
  return (
    <div className="dash-mini-empty">
      <Sparkles size={20} aria-hidden="true" />
      <strong>{title}</strong>
      <p>{detail}</p>
      {actionLabel ? (
        <ActionButton onClick={onAction}>
          {actionLabel}
          <ArrowRight size={14} aria-hidden="true" />
        </ActionButton>
      ) : null}
    </div>
  );
}

export default function CommandCenter({ onNavigate }) {
  const {
    connectionState,
    status,
    voiceState,
    authError,
    extensionConnected,
    missions,
    brainSignals,
    telemetryAt,
    messages,
    permissions,
    startListening,
    stopListening,
    audioLevelRef,
    bandsRef,
  } = useCarvyBridge();
  const connected = connectionState === 'connected';
  const listening = voiceState === 'listening';

  const orbState =
    authError || connectionState === 'unauthorized'
      ? 'error'
      : listening
        ? 'listening'
        : status === 'thinking'
          ? 'thinking'
          : status === 'speaking'
            ? 'speaking'
            : 'idle';

  const orbLabel =
    orbState === 'error'
      ? 'Auth rejected'
      : orbState === 'listening'
        ? 'Listening'
        : orbState === 'thinking'
          ? 'Thinking'
          : orbState === 'speaking'
            ? 'Speaking'
            : connected
              ? 'Core ready'
              : 'Core standby';

  const activeMission =
    missions.find((mission) => mission.status === 'running') ??
    missions.find((mission) => mission.status === 'pending') ??
    null;
  const activeMissions = missions.filter((mission) => missionFilter(mission) === 'active');
  const completedCount = missions.filter(
    (mission) => missionFilter(mission) === 'completed',
  ).length;
  const failedCount = missions.filter(
    (mission) => missionFilter(mission) === 'failed',
  ).length;
  const toolSteps = missions.reduce(
    (total, mission) => total + (mission.steps?.length ?? 0),
    0,
  );
  const latestSignal = brainSignals[brainSignals.length - 1] ?? null;
  const signalPercent = (brainSignals.length / SIGNAL_CAP) * 100;
  const missionPercent = (missions.length / MISSION_CAP) * 100;
  const enabledPermCount = permissions
    ? ['contextEnabled', 'readWindowText', 'browserControl'].filter((k) =>
        Boolean(permissions[k]),
      ).length
    : 0;
  const bridgeStatusText =
    authError || connectionState === 'unauthorized'
      ? 'Auth rejected'
      : connected
        ? 'System operational'
        : connectionState === 'connecting'
          ? 'Connecting to bridge'
          : 'System bridge offline';

  const overviewItems = useMemo(
    () => [
      {
        icon: MessageSquare,
        label: 'AI Conversation',
        value:
          authError || connectionState === 'unauthorized'
            ? 'Auth rejected'
            : connected
              ? status === 'thinking'
                ? 'Live · Thinking'
                : status === 'speaking'
                  ? 'Live · Speaking'
                  : 'Live bridge'
              : connectionState === 'connecting'
                ? 'Connecting'
                : 'Offline',
        tone: connected ? 'cyan' : 'amber',
      },
      {
        icon: Radar,
        label: 'Mission Control',
        value: missions.length
          ? `${missions.length} tracked / ${activeMissions.length} active`
          : connected
            ? 'Ready for missions'
            : 'Offline',
        tone: missions.length ? 'cyan' : connected ? 'muted' : 'amber',
      },
      {
        icon: BrainCircuit,
        label: 'Agent Brain',
        value: brainSignals.length
          ? `${brainSignals.length} live signals`
          : connected
            ? 'Idle'
            : 'Offline',
        tone: brainSignals.length ? 'cyan' : connected ? 'muted' : 'amber',
      },
      {
        icon: Activity,
        label: 'Activity Logs',
        value: telemetryAt ? 'Streaming' : connected ? 'Idle' : 'Offline',
        tone: telemetryAt ? 'cyan' : connected ? 'muted' : 'amber',
      },
      {
        icon: Database,
        label: 'Session Memory',
        value: connected
          ? `${messages.length} session message${messages.length === 1 ? '' : 's'}`
          : 'Offline',
        tone: messages.length ? 'cyan' : connected ? 'muted' : 'amber',
      },
      {
        icon: Wrench,
        label: 'Tools & Integrations',
        value: extensionConnected ? 'Chrome extension ready' : 'Extension offline',
        tone: extensionConnected ? 'cyan' : 'amber',
      },
      {
        icon: ShieldCheck,
        label: 'Security',
        value: permissions
          ? `${enabledPermCount}/3 permissions active`
          : 'Backend-owned authorization',
        tone: permissions ? (enabledPermCount > 0 ? 'cyan' : 'amber') : 'muted',
      },
    ],
    [
      activeMissions.length,
      authError,
      brainSignals.length,
      connected,
      connectionState,
      enabledPermCount,
      extensionConnected,
      messages.length,
      missions.length,
      permissions,
      status,
      telemetryAt,
    ],
  );

  const timelineMission = activeMission ?? missions[0] ?? null;
  const timelineSteps = [...(timelineMission?.steps ?? [])].slice(-4).reverse();

  return (
    <div className="command-center">
      <div className="dashboard-strip" aria-label="System status">
        <span className={`dash-strip-led ${connected ? 'is-live' : 'is-offline'}`} />
        <strong>{bridgeStatusText}</strong>
        <i aria-hidden="true" />
        <span>{missions.length} missions</span>
        <i aria-hidden="true" />
        <span>{brainSignals.length} signals</span>
        <i aria-hidden="true" />
        <span>{toolSteps} tool steps</span>
        <i aria-hidden="true" />
        <span>{extensionConnected ? 'Extension ready' : 'Extension offline'}</span>
        <i aria-hidden="true" />
        <span>
          {permissions
            ? `${enabledPermCount}/3 permissions active`
            : 'Permissions pending'}
        </span>
      </div>

      <div className="dashboard-grid">
        <div className="dash-left">
          <Panel className="dash-overview-panel">
            <SectionLabel
              side={<Badge tone={connected ? 'cyan' : 'amber'}>{connected ? 'Online' : 'Offline'}</Badge>}
            >
              AI Core Overview
            </SectionLabel>
            <div className="dash-overview-list">
              {overviewItems.map((item) => (
                <OverviewRow key={item.label} {...item} />
              ))}
            </div>
          </Panel>

          <Panel className="dash-secure-panel">
            <SectionLabel side={<ShieldCheck size={14} />}>Secure Core</SectionLabel>
            <div className="dash-secure-body">
              <span className="dash-secure-mark">
                <ShieldCheck size={19} aria-hidden="true" />
              </span>
              <div>
                <strong>Authorization stays backend-owned</strong>
                <p>
                  Carvy OS can display permissions, missions and signals. It
                  cannot grant capabilities on its own.
                </p>
              </div>
            </div>
          </Panel>

          <Panel className="dash-quick-panel">
            <SectionLabel side="Navigate">Quick commands</SectionLabel>
            <div className="dash-quick-list">
              {QUICK_COMMANDS.map((command) => {
                const Icon = command.icon;
                return (
                  <button
                    key={command.id}
                    type="button"
                    className="dash-quick-command"
                    onClick={() => onNavigate(command.id)}
                  >
                    <span>
                      <Icon size={15} aria-hidden="true" />
                    </span>
                    <span>
                      <strong>{command.label}</strong>
                      <small>{command.detail}</small>
                    </span>
                    <ArrowUpRight size={14} aria-hidden="true" />
                  </button>
                );
              })}
            </div>
          </Panel>
        </div>

        <div className="dash-main">
          <Panel className="dash-core-panel">
            <div className="dash-core-head">
              <SectionLabel
                side={
                  <span className="dash-core-head-meta">
                    <Badge tone={connected ? 'cyan' : 'amber'}>
                      {connected ? 'Bridge live' : 'Bridge offline'}
                    </Badge>
                    <Badge tone={extensionConnected ? 'cyan' : 'amber'}>
                      {extensionConnected ? 'Extension ready' : 'No extension'}
                    </Badge>
                  </span>
                }
              >
                Carvy Core / Voice Orb
              </SectionLabel>
            </div>
            <div className="dash-core-stage">
              <VoiceOrb
                status={orbState}
                audioLevelRef={audioLevelRef}
                bandsRef={bandsRef}
                size={270}
                onClick={() => {
                  if (!connected) return;
                  if (listening) {
                    stopListening(false);
                  } else {
                    startListening();
                  }
                }}
              />
              <div className="dash-core-caption" aria-live="polite">
                <span>{orbLabel}</span>
                <small>
                  {connected
                    ? listening
                      ? 'Click orb to send voice'
                      : 'Click orb to speak'
                    : 'Start carvy_backend on :8001'}
                </small>
              </div>
            </div>
            <div className="dash-core-foot">
              <span>
                <Cpu size={13} aria-hidden="true" />
                {orbLabel}
              </span>
              <span>
                <Clock3 size={13} aria-hidden="true" />
                {telemetryAt
                  ? `Telemetry ${formatClock(telemetryAt / 1000)}`
                  : 'Awaiting telemetry'}
              </span>
              <span>
                <ListChecks size={13} aria-hidden="true" />
                {activeMission
                  ? activeMission.objective || 'Active mission'
                  : 'No active mission'}
              </span>
            </div>
          </Panel>

          <div className="dash-lower">
            <Panel className="dash-panel">
              <SectionLabel
                side={<Badge tone={activeMissions.length ? 'amber' : 'cyan'}>{activeMissions.length} active</Badge>}
              >
                Active missions
              </SectionLabel>
              {activeMissions.length ? (
                <div className="dash-mission-list">
                  {activeMissions.slice(0, 4).map((mission) => (
                    <button
                      key={mission.id}
                      type="button"
                      className="dash-mission"
                      onClick={() => onNavigate('mission-control')}
                    >
                      <span className="dash-mission-icon">
                        <Radar size={15} aria-hidden="true" />
                      </span>
                      <span className="dash-mission-copy">
                        <strong>{mission.objective || 'Untitled mission'}</strong>
                        <small>
                          {mission.intent || 'action'} /{' '}
                          {(mission.domains || []).join(', ') || 'no domain'} /{' '}
                          {mission.steps?.length ?? 0} steps
                        </small>
                      </span>
                      <Badge tone={statusTone(mission.status)}>
                        {statusLabel(mission.status)}
                      </Badge>
                    </button>
                  ))}
                </div>
              ) : (
                <MiniEmpty
                  title="No active missions"
                  detail="Tool-backed requests in AI Conversation create real missions. Nothing is simulated here."
                  actionLabel="Open conversation"
                  onAction={() => onNavigate('conversation')}
                />
              )}
              <div className="dash-panel-foot">
                <span>
                  <CheckCircle2 size={12} aria-hidden="true" />
                  {completedCount} completed
                </span>
                <span>
                  <XCircle size={12} aria-hidden="true" />
                  {failedCount} failed
                </span>
              </div>
            </Panel>

            <Panel className="dash-panel">
              <SectionLabel
                side={
                  timelineMission ? (
                    <Badge tone={statusTone(timelineMission.status)}>
                      {statusLabel(timelineMission.status)}
                    </Badge>
                  ) : (
                    <Badge tone="amber">Idle</Badge>
                  )
                }
              >
                Mission timeline
              </SectionLabel>
              {timelineMission && timelineSteps.length ? (
                <div className="dash-timeline">
                  {timelineSteps.map((step) => (
                    <div
                      key={`${timelineMission.id}-${step.index}`}
                      className={`dash-timeline-row is-${step.status}`.trim()}
                    >
                      <span className="dash-timeline-dot" aria-hidden="true" />
                      <span className="dash-timeline-copy">
                        <strong>{step.tool}</strong>
                        <small>
                          {step.status} / {step.resultChars || 0} chars
                        </small>
                      </span>
                      <span>{formatClock(step.startedAt)}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <MiniEmpty
                  title="No timeline events"
                  detail="Tool steps appear here as soon as a tracked mission runs."
                />
              )}
              <div className="dash-panel-foot">
                <span>
                  <Clock3 size={12} aria-hidden="true" />
                  {timelineMission
                    ? `Started ${formatClock(timelineMission.createdAt)}`
                    : 'No mission selected'}
                </span>
                <button
                  type="button"
                  className="dash-text-link"
                  onClick={() => onNavigate('mission-control')}
                >
                  Full schedule
                  <ArrowRight size={12} aria-hidden="true" />
                </button>
              </div>
            </Panel>

            <Panel className="dash-panel">
              <SectionLabel side={<Gauge size={14} />}>System monitor</SectionLabel>
              <div className="dash-ring-grid">
                <MetricRing
                  percent={connected ? 100 : 0}
                  label="Bridge"
                  value={connected ? '100%' : '0%'}
                  detail={connected ? 'Live' : 'Offline'}
                  tone={connected ? 'cyan' : 'amber'}
                />
                <MetricRing
                  percent={extensionConnected ? 100 : 0}
                  label="Extension"
                  value={extensionConnected ? '100%' : '0%'}
                  detail={extensionConnected ? 'Ready' : 'Offline'}
                  tone={extensionConnected ? 'cyan' : 'amber'}
                />
                <MetricRing
                  percent={signalPercent}
                  label="Signals"
                  value={`${brainSignals.length}/${SIGNAL_CAP}`}
                  detail={`${Math.round(signalPercent)}% buffer`}
                  tone={brainSignals.length ? 'cyan' : 'muted'}
                />
              </div>
              <div className="dash-monitor-bars">
                <div>
                  <span>Mission registry</span>
                  <strong>
                    {missions.length}/{MISSION_CAP}
                  </strong>
                  <i style={{ width: `${Math.max(2, missionPercent)}%` }} />
                </div>
                <div>
                  <span>Tool steps</span>
                  <strong>{toolSteps}</strong>
                  <i style={{ width: `${Math.min(100, toolSteps * 8)}%` }} />
                </div>
              </div>
            </Panel>

            <Panel className="dash-panel">
              <SectionLabel side={<Badge tone="amber">Session only</Badge>}>
                Session insights
              </SectionLabel>
              <div className="dash-insight-grid">
                <div>
                  <span>Messages</span>
                  <strong>{messages.length}</strong>
                </div>
                <div>
                  <span>Missions</span>
                  <strong>{missions.length}</strong>
                </div>
                <div>
                  <span>Signals</span>
                  <strong>{brainSignals.length}</strong>
                </div>
                <div>
                  <span>Tool steps</span>
                  <strong>{toolSteps}</strong>
                </div>
              </div>
              <div className="dash-signal-preview">
                <span className="dash-signal-preview-head">
                  <BrainCircuit size={13} aria-hidden="true" />
                  Latest signal
                </span>
                {latestSignal ? (
                  <>
                    <strong>
                      {latestSignal.region} / {latestSignal.phase}
                    </strong>
                    <p>{latestSignal.summary}</p>
                  </>
                ) : (
                  <p>No reasoning or execution signal has arrived.</p>
                )}
              </div>
              <p className="dash-panel-note">
                Long-term memory is not connected. These counts reset when the
                backend process restarts.
              </p>
            </Panel>
          </div>
        </div>
      </div>
    </div>
  );
}
