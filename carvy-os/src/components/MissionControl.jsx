import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  CircleDashed,
  Clock3,
  ListFilter,
  Loader2,
  Radar,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Wrench,
  XCircle,
} from 'lucide-react';
import { useCarvyBridge } from '../hooks/CarvyBridgeContext';
import { ActionButton, Badge, Panel, SectionLabel } from './ui';

const FILTERS = [
  { id: 'all', label: 'All missions' },
  { id: 'active', label: 'Active' },
  { id: 'approval', label: 'Awaiting approval' },
  { id: 'completed', label: 'Completed' },
  { id: 'failed', label: 'Failed' },
];

const METRICS = [
  { id: 'active', label: 'Active', detail: 'Pending or running' },
  { id: 'approval', label: 'Approval', detail: 'Backend gates' },
  { id: 'completed', label: 'Completed', detail: 'Verified outcomes' },
  { id: 'failed', label: 'Failed', detail: 'Recovery queue' },
];

const LIFECYCLE = [
  {
    id: 'intake',
    label: 'Intake',
    description: 'Objective captured and scoped to one session.',
  },
  {
    id: 'plan',
    label: 'Plan',
    description: 'Intent and tool route validated before execution.',
  },
  {
    id: 'approve',
    label: 'Approve',
    description: 'Sensitive capabilities require backend authorization.',
  },
  {
    id: 'execute',
    label: 'Execute',
    description: 'Validated steps run with bounded task state.',
  },
  {
    id: 'verify',
    label: 'Verify',
    description: 'Every result is checked before it is accepted.',
  },
  {
    id: 'resolve',
    label: 'Resolve',
    description: 'Completion, failure and recovery are recorded.',
  },
];

const ACTIVE_STATUSES = new Set(['pending', 'running']);
const FAILED_STATUSES = new Set(['failed', 'cancelled']);

function filterKey(mission) {
  if (mission.status === 'waiting_for_approval') return 'approval';
  if (ACTIVE_STATUSES.has(mission.status)) return 'active';
  if (mission.status === 'completed') return 'completed';
  if (FAILED_STATUSES.has(mission.status)) return 'failed';
  return 'all';
}

function statusTone(status) {
  if (status === 'completed') return 'cyan';
  if (status === 'failed' || status === 'cancelled') return 'danger';
  return 'amber';
}

function statusLabel(status) {
  if (status === 'pending') return 'Pending';
  if (status === 'running') return 'Running';
  if (status === 'waiting_for_approval') return 'Awaiting approval';
  if (status === 'completed') return 'Completed';
  if (status === 'cancelled') return 'Cancelled';
  if (status === 'failed') return 'Failed';
  return 'Unknown';
}

function formatClock(value) {
  const date = new Date((Number(value) || 0) * 1000);
  if (Number.isNaN(date.getTime()) || !value) return 'No timestamp';
  return date.toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatStamp(value) {
  const date = new Date((Number(value) || 0) * 1000);
  if (Number.isNaN(date.getTime()) || !value) return 'No update';
  return date.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function lifecycleState(mission, stageId) {
  if (!mission) return 'idle';
  const status = mission.status;
  const hadApproval = Number(mission.approvalRequests) > 0;
  if (status === 'pending') {
    return stageId === 'intake' ? 'active' : 'idle';
  }
  if (status === 'waiting_for_approval') {
    if (stageId === 'intake' || stageId === 'plan') return 'done';
    if (stageId === 'approve') return 'active';
    return 'idle';
  }
  if (status === 'running') {
    if (stageId === 'intake' || stageId === 'plan') return 'done';
    if (stageId === 'approve') return hadApproval ? 'done' : 'skipped';
    if (stageId === 'execute') return 'active';
    return 'idle';
  }
  if (status === 'completed') {
    if (stageId === 'approve') return hadApproval ? 'done' : 'skipped';
    return 'done';
  }
  if (status === 'failed' || status === 'cancelled') {
    if (stageId === 'resolve') return 'failed';
    if (stageId === 'approve') return hadApproval ? 'done' : 'skipped';
    return 'done';
  }
  return 'idle';
}

function lifecycleText(mission, stageId) {
  const state = lifecycleState(mission, stageId);
  if (state === 'done') return 'Done';
  if (state === 'active') return 'Active';
  if (state === 'failed') return 'Failed';
  if (state === 'skipped') return 'Skipped';
  return 'Idle';
}

function MissionRadar({ live }) {
  return (
    <span className={`mission-radar ${live ? 'is-live' : ''}`} aria-hidden="true">
      <span className="mission-radar-ring ring-one" />
      <span className="mission-radar-ring ring-two" />
      <span className="mission-radar-sweep" />
      <span className="mission-radar-core" />
    </span>
  );
}

function StepRow({ step }) {
  const failed = step.status === 'failed' || step.status === 'skipped';
  return (
    <div className={`mission-step ${failed ? 'is-failed' : ''}`.trim()}>
      <span className="mission-step-tool">
        {failed ? <XCircle size={13} aria-hidden="true" /> : <Wrench size={13} aria-hidden="true" />}
        {step.tool}
      </span>
      <span className="mission-step-meta">
        {step.resultChars || 0} chars / {step.status}
      </span>
      {step.error ? <small>{step.error}</small> : null}
    </div>
  );
}

function ApprovalArguments({ request }) {
  const entries = request.arguments
    ? Object.entries(request.arguments)
    : [];
  if (entries.length) {
    return (
      <details className="mission-approval-args">
        <summary>Review arguments ({entries.length})</summary>
        <pre>{JSON.stringify(request.arguments, null, 2)}</pre>
      </details>
    );
  }
  if (request.argumentKeys?.length) {
    return (
      <div className="mission-approval-keys">
        {request.argumentKeys.join(', ')}
      </div>
    );
  }
  return null;
}

function ApprovalItem({ request, onRespond }) {
  return (
    <div className="mission-approval">
      <div className="mission-approval-head">
        <strong>{request.tool}</strong>
        <Badge tone="amber">{request.source || 'tool'}</Badge>
      </div>
      {request.reason ? (
        <p className="mission-approval-reason">{request.reason}</p>
      ) : null}
      <ApprovalArguments request={request} />
      <div className="mission-approval-actions">
        <ActionButton
          variant="primary"
          onClick={() => onRespond?.(request.requestId, true)}
          disabled={!onRespond}
        >
          <CheckCircle2 size={14} aria-hidden="true" />
          Approve
        </ActionButton>
        <ActionButton
          onClick={() => onRespond?.(request.requestId, false)}
          disabled={!onRespond}
        >
          <XCircle size={14} aria-hidden="true" />
          Reject
        </ActionButton>
      </div>
    </div>
  );
}

export default function MissionControl({ onNavigate }) {
  const {
    connectionState,
    missions,
    approvals = [],
    telemetryAt,
    respondToApproval,
  } = useCarvyBridge();
  const [filter, setFilter] = useState('all');
  const [selectedId, setSelectedId] = useState(null);
  const connected = connectionState === 'connected';

  const metrics = useMemo(() => {
    return {
      active: missions.filter((mission) => filterKey(mission) === 'active').length,
      approval: approvals.length,
      completed: missions.filter((mission) => filterKey(mission) === 'completed').length,
      failed: missions.filter((mission) => filterKey(mission) === 'failed').length,
    };
  }, [approvals, missions]);

  const filteredMissions = useMemo(() => {
    if (filter === 'all') return missions;
    return missions.filter((mission) => filterKey(mission) === filter);
  }, [filter, missions]);

  const selectedMission =
    filteredMissions.find((mission) => mission.id === selectedId) ??
    filteredMissions[0] ??
    null;
  const activeFilter = FILTERS.find((entry) => entry.id === filter) ?? FILTERS[0];
  const latestSteps = selectedMission?.steps ?? [];
  const live = connected && missions.length > 0;

  return (
    <div className="mission-page" data-module="mission-control">
      <header className="mission-head">
        <div>
          <div className="eyebrow">
            <span className="eyebrow-line" aria-hidden="true" />
            Operations deck
          </div>
          <h2>
            Mission <em>Control.</em>
          </h2>
          <p>
            A live surface for the task lifecycle: plans, approvals, tool
            steps, verification and recovery. Missions appear only when the
            backend task registry reports them.
          </p>
        </div>
        <div className="mission-head-actions">
          <Badge tone={connected ? 'cyan' : 'amber'}>
            {connected ? 'Registry live' : 'Registry offline'}
          </Badge>
          <ActionButton
            variant="primary"
            onClick={() => onNavigate('conversation')}
          >
            Start in conversation
            <ArrowRight size={16} aria-hidden="true" />
          </ActionButton>
        </div>
      </header>

      <div className="mission-metrics" aria-label="Mission metrics">
        {METRICS.map((metric) => (
          <Panel className="mission-metric" key={metric.id}>
            <span>{metric.label}</span>
            <strong aria-label={`${metric.label}: ${metrics[metric.id]}`}>
              {metrics[metric.id]}
            </strong>
            <small>{metric.detail}</small>
          </Panel>
        ))}
      </div>

      <div className="mission-layout">
        <Panel className="mission-registry">
          <SectionLabel
            side={
              <span className="mission-registry-count">
                {filteredMissions.length} returned
              </span>
            }
          >
            Mission registry
          </SectionLabel>

          <div className="mission-filters" role="group" aria-label="Filter missions">
            <ListFilter size={14} aria-hidden="true" />
            {FILTERS.map((entry) => (
              <button
                key={entry.id}
                type="button"
                className={filter === entry.id ? 'is-active' : ''}
                aria-pressed={filter === entry.id}
                onClick={() => setFilter(entry.id)}
              >
                {entry.label}
              </button>
            ))}
          </div>

          {filteredMissions.length ? (
            <div className="mission-list">
              {filteredMissions.map((mission) => {
                const isSelected = selectedMission?.id === mission.id;
                const stepCount = mission.steps?.length ?? 0;
                return (
                  <button
                    key={mission.id}
                    type="button"
                    className={`mission-card ${isSelected ? 'is-selected' : ''}`.trim()}
                    aria-pressed={isSelected}
                    onClick={() => setSelectedId(mission.id)}
                  >
                    <span className="mission-card-head">
                      <span className="mission-card-objective">
                        {mission.objective || 'Untitled mission'}
                      </span>
                      <Badge tone={statusTone(mission.status)}>
                        {statusLabel(mission.status)}
                      </Badge>
                    </span>
                    <span className="mission-card-meta">
                      <span>{mission.intent || 'action'}</span>
                      <span>
                        {(mission.domains || []).join(', ') || 'No tool domain'}
                      </span>
                      <span>
                        {stepCount} step{stepCount === 1 ? '' : 's'}
                      </span>
                      <span>{formatStamp(mission.updatedAt || mission.createdAt)}</span>
                    </span>
                    <span className="mission-card-progress" aria-hidden="true">
                      <i
                        style={{
                          width: `${
                            mission.status === 'completed'
                              ? 100
                              : Math.min(94, stepCount * 24)
                          }%`,
                        }}
                      />
                    </span>
                  </button>
                );
              })}
            </div>
          ) : (
            <div className="mission-empty">
              <MissionRadar live={live} />
              <div>
                <span>{activeFilter.label}</span>
                <h3>
                  {filter === 'approval'
                    ? 'No approval requests.'
                    : 'No missions have been dispatched.'}
                </h3>
                <p>
                  The registry is empty for this filter. Carvy will not invent
                  tasks, progress or completions here. Tool-backed requests in
                  AI Conversation create real mission records.
                </p>
                <div className="mission-empty-actions">
                  <ActionButton onClick={() => onNavigate('conversation')}>
                    Open AI Conversation
                    <ArrowRight size={15} aria-hidden="true" />
                  </ActionButton>
                  <span>
                    <CircleDashed size={13} aria-hidden="true" />
                    {connected ? 'Registry connected' : 'Registry bridge offline'}
                  </span>
                </div>
              </div>
            </div>
          )}

          <div className="mission-registry-foot">
            <span>
              <Clock3 size={13} aria-hidden="true" />
              {telemetryAt
                ? `Telemetry ${formatClock(telemetryAt / 1000)}`
                : 'No lifecycle timestamps'}
            </span>
            <span>
              <RotateCcw size={13} aria-hidden="true" />
              Recovery actions appear after a failure
            </span>
          </div>
        </Panel>

        <Panel className="mission-lifecycle">
          <SectionLabel side={<Badge tone="cyan">Model</Badge>}>
            Lifecycle gates
          </SectionLabel>
          <ol className="mission-lifecycle-list">
            {LIFECYCLE.map((stage, index) => {
              const state = lifecycleState(selectedMission, stage.id);
              return (
                <li key={stage.id} className={`is-${state}`}>
                  <span className="mission-step-index">
                    {String(index + 1).padStart(2, '0')}
                  </span>
                  <span className="mission-step-copy">
                    <strong>{stage.label}</strong>
                    <small>{stage.description}</small>
                  </span>
                  <span className="mission-step-state">
                    {lifecycleText(selectedMission, stage.id)}
                  </span>
                </li>
              );
            })}
          </ol>
          <p className="mission-note">
            Gates reflect the selected mission record. Approval activates only
            when the backend capability gate creates a real request.
          </p>
        </Panel>
      </div>

      <div className="mission-support">
        <Panel>
          <SectionLabel side={<ShieldCheck size={14} />}>
            Approval queue
          </SectionLabel>
          {approvals.length ? (
            <div className="mission-approval-list">
              {approvals.map((request) => (
                <ApprovalItem
                  key={request.requestId}
                  request={request}
                  onRespond={respondToApproval}
                />
              ))}
            </div>
          ) : (
            <div className="mission-support-empty">
              <strong>No approval requests.</strong>
              <p>
                Sensitive capabilities will pause here for explicit authorization.
                The interface will never grant access on its own.
              </p>
            </div>
          )}
        </Panel>

        <Panel>
          <SectionLabel side={<Wrench size={14} />}>
            Tool execution
          </SectionLabel>
          <div className={`mission-support-empty ${latestSteps.length ? 'has-data' : ''}`.trim()}>
            {latestSteps.length ? (
              <div className="mission-step-list">
                {latestSteps.map((step) => (
                  <StepRow key={`${step.index}-${step.tool}`} step={step} />
                ))}
              </div>
            ) : (
              <>
                <strong>No tool activity.</strong>
                <p>
                  Browser, GitHub and Notion steps will be listed with their
                  arguments, result size and verification state.
                </p>
              </>
            )}
          </div>
        </Panel>

        <Panel>
          <SectionLabel side={<Sparkles size={14} />}>
            Selected mission
          </SectionLabel>
          <div className="mission-support-empty">
            {selectedMission ? (
              <>
                <strong className="mission-selected-title">
                  {selectedMission.objective || 'Untitled mission'}
                </strong>
                <p>
                  {selectedMission.intent || 'action'} /{' '}
                  {(selectedMission.domains || []).join(', ') || 'no domain'} /{' '}
                  {formatStamp(selectedMission.updatedAt || selectedMission.createdAt)}
                </p>
                <span className={`mission-selected-state is-${selectedMission.status}`}>
                  {selectedMission.status === 'completed' ? (
                    <CheckCircle2 size={13} aria-hidden="true" />
                  ) : selectedMission.status === 'failed' ||
                    selectedMission.status === 'cancelled' ? (
                    <AlertTriangle size={13} aria-hidden="true" />
                  ) : (
                    <Loader2 size={13} aria-hidden="true" />
                  )}
                  {statusLabel(selectedMission.status)}
                </span>
                {selectedMission.pendingApprovalTool ? (
                  <p className="mission-approval-pending">
                    Waiting for approval: {selectedMission.pendingApprovalTool}
                  </p>
                ) : null}
              </>
            ) : (
              <>
                <strong>Start with a real objective.</strong>
                <p>
                  Describe a tool-backed task in AI Conversation. Mission
                  Control will pick up the lifecycle as soon as the backend
                  publishes it.
                </p>
                <ActionButton onClick={() => onNavigate('conversation')}>
                  Go to conversation
                  <Radar size={15} aria-hidden="true" />
                </ActionButton>
              </>
            )}
          </div>
        </Panel>
      </div>
    </div>
  );
}
