import { useMemo, useState } from 'react';
import {
  Activity,
  ArrowRight,
  BrainCircuit,
  CheckCircle2,
  Clock3,
  Download,
  FilterX,
  Search,
  ShieldCheck,
  Sparkles,
  Wrench,
  XCircle,
} from 'lucide-react';
import { useCarvyBridge } from '../hooks/CarvyBridgeContext';
import { ActionButton, Badge, Panel, SectionLabel } from './ui';

const FILTERS = [
  { id: 'all', label: 'All events' },
  { id: 'mission', label: 'Missions' },
  { id: 'tool', label: 'Tool steps' },
  { id: 'brain', label: 'Brain signals' },
  { id: 'error', label: 'Errors' },
];

const METRICS = [
  { id: 'events', label: 'Events', detail: 'Current bridge session' },
  { id: 'missions', label: 'Missions', detail: 'Observed task records' },
  { id: 'tools', label: 'Tool steps', detail: 'Dispatch and results' },
  { id: 'signals', label: 'Brain signals', detail: 'Region activity' },
];

const CATEGORY_META = {
  mission: { label: 'Mission', tone: 'cyan', icon: Sparkles },
  tool: { label: 'Tool', tone: 'amber', icon: Wrench },
  brain: { label: 'Brain', tone: 'cyan', icon: BrainCircuit },
  error: { label: 'Error', tone: 'danger', icon: XCircle },
};

function seconds(value) {
  const numeric = Number(value);
  return Number.isFinite(numeric) && numeric > 0 ? numeric : 0;
}

function formatClock(value) {
  const date = new Date(seconds(value) * 1000);
  if (!seconds(value) || Number.isNaN(date.getTime())) return 'No time';
  return date.toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function formatStamp(value) {
  const date = new Date(seconds(value) * 1000);
  if (!seconds(value) || Number.isNaN(date.getTime())) return 'No timestamp';
  return date.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function buildEvents(missions, signals) {
  const events = [];
  const seen = new Set();

  const push = (event) => {
    if (!event.id || seen.has(event.id)) return;
    seen.add(event.id);
    events.push(event);
  };

  for (const mission of missions) {
    if (!mission?.id) continue;
    const objective = mission.objective || 'Untitled mission';
    const base = {
      missionId: mission.id,
      missionObjective: objective,
      intent: mission.intent || 'action',
    };
    const createdAt = seconds(mission.createdAt);
    if (createdAt) {
      push({
        ...base,
        id: `${mission.id}-created`,
        category: 'mission',
        title: 'Mission created',
        detail: `${base.intent} / ${(mission.domains || []).join(', ') || 'no tool domain'}`,
        at: createdAt,
      });
    }

    for (const step of mission.steps || []) {
      const tool = step.tool || 'tool';
      const startedAt = seconds(step.startedAt);
      if (startedAt) {
        push({
          ...base,
          id: `${mission.id}-step-${step.index}-started`,
          category: 'tool',
          title: `${tool} started`,
          detail: (step.argumentKeys || []).length
            ? `Arguments: ${(step.argumentKeys || []).join(', ')}`
            : 'No arguments reported',
          at: startedAt,
          stepIndex: step.index,
        });
      }

      const finishedAt = seconds(step.finishedAt);
      if (finishedAt) {
        const failed = step.status === 'failed' || step.status === 'skipped';
        push({
          ...base,
          id: `${mission.id}-step-${step.index}-finished`,
          category: failed ? 'error' : 'tool',
          title: failed ? `${tool} rejected` : `${tool} completed`,
          detail: failed
            ? step.error || 'Step did not complete'
            : `${step.resultChars || 0} result characters`,
          at: finishedAt,
          stepIndex: step.index,
        });
      }
    }

    const finishedAt = seconds(mission.finishedAt);
    if (finishedAt) {
      const failed = mission.status === 'failed' || mission.status === 'cancelled';
      push({
        ...base,
        id: `${mission.id}-${mission.status}`,
        category: failed ? 'error' : 'mission',
        title:
          mission.status === 'completed'
            ? 'Mission completed'
            : mission.status === 'cancelled'
              ? 'Mission cancelled'
              : 'Mission failed',
        detail: `${(mission.steps || []).length} recorded step(s)`,
        at: finishedAt,
      });
    }
  }

  for (const signal of signals) {
    if (!signal?.id) continue;
    push({
      id: signal.id,
      category: 'brain',
      title: `${signal.region || 'brain'} / ${signal.phase || 'signal'}`,
      detail: signal.summary || 'No signal summary',
      at: seconds(signal.receivedAt),
      missionId: signal.missionId || null,
      stepIndex: signal.stepIndex ?? null,
    });
  }

  return events.sort((left, right) => right.at - left.at);
}

function DownloadTrail({ events }) {
  const exportTrail = () => {
    const payload = {
      source: 'carvy-backend /ws telemetry',
      exportedAt: new Date().toISOString(),
      events,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], {
      type: 'application/json',
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = 'carvy-activity-trail.json';
    anchor.click();
    URL.revokeObjectURL(url);
  };

  return (
    <ActionButton onClick={exportTrail} disabled={!events.length}>
      <Download size={14} aria-hidden="true" />
      Export view
    </ActionButton>
  );
}

export default function ActivityLogs({ onNavigate }) {
  const { connectionState, missions, brainSignals, telemetryAt } = useCarvyBridge();
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [selectedId, setSelectedId] = useState(null);
  const connected = connectionState === 'connected';
  const events = useMemo(
    () => buildEvents(missions, brainSignals),
    [brainSignals, missions],
  );

  const metrics = useMemo(
    () => ({
      events: events.length,
      missions: missions.length,
      tools: events.filter((event) => event.category === 'tool').length,
      signals: brainSignals.length,
    }),
    [brainSignals.length, events, missions.length],
  );

  const filteredEvents = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return events.filter((event) => {
      if (filter !== 'all' && event.category !== filter) return false;
      if (!needle) return true;
      return [
        event.title,
        event.detail,
        event.intent,
        event.missionObjective,
        event.category,
      ]
        .filter(Boolean)
        .some((value) => String(value).toLowerCase().includes(needle));
    });
  }, [events, filter, search]);

  const selectedEvent =
    filteredEvents.find((event) => event.id === selectedId) ??
    filteredEvents[0] ??
    null;
  const activeFilter = FILTERS.find((entry) => entry.id === filter) ?? FILTERS[0];
  const errorCount = events.filter((event) => event.category === 'error').length;

  return (
    <div className="activity-page" data-module="activity-logs">
      <header className="activity-head">
        <div>
          <div className="eyebrow">
            <span className="eyebrow-line" aria-hidden="true" />
            Verifiable operations
          </div>
          <h2>
            Activity <em>Logs.</em>
          </h2>
          <p>
            A session-bounded stream built from the same mission and brain
            telemetry as Mission Control. No events are seeded, replayed from a
            database, or generated for display.
          </p>
        </div>
        <div className="activity-head-actions">
          <Badge tone={connected ? 'cyan' : 'amber'}>
            {connected ? 'Stream live' : 'Stream offline'}
          </Badge>
          <DownloadTrail events={filteredEvents} />
          <ActionButton onClick={() => onNavigate('mission-control')}>
            Open Mission Control
            <ArrowRight size={16} aria-hidden="true" />
          </ActionButton>
        </div>
      </header>

      <div className="activity-metrics" aria-label="Activity metrics">
        {METRICS.map((metric) => (
          <Panel className="activity-metric" key={metric.id}>
            <span>{metric.label}</span>
            <strong aria-label={`${metric.label}: ${metrics[metric.id]}`}>
              {metrics[metric.id]}
            </strong>
            <small>{metric.detail}</small>
          </Panel>
        ))}
      </div>

      <div className="activity-layout">
        <Panel className="activity-stream-panel">
          <SectionLabel
            side={
              <span className="activity-count">
                {filteredEvents.length} returned
              </span>
            }
          >
            Event stream
          </SectionLabel>

          <div className="activity-toolbar">
            <div className="activity-filters" role="group" aria-label="Filter events">
              {FILTERS.map((entry) => (
                <button
                  key={entry.id}
                  type="button"
                  className={filter === entry.id ? 'is-active' : ''}
                  aria-pressed={filter === entry.id}
                  onClick={() => setFilter(entry.id)}
                >
                  {entry.label}
                  {entry.id === 'error' && errorCount ? (
                    <span>{errorCount}</span>
                  ) : null}
                </button>
              ))}
            </div>
            <label className="activity-search">
              <Search size={14} aria-hidden="true" />
              <span className="sr-only">Search activity events</span>
              <input
                type="search"
                value={search}
                placeholder="Search events"
                aria-label="Search activity events"
                onChange={(event) => setSearch(event.target.value)}
              />
              {filter !== 'all' || search ? (
                <button
                  type="button"
                  aria-label="Clear activity filters"
                  onClick={() => {
                    setFilter('all');
                    setSearch('');
                  }}
                >
                  <FilterX size={13} aria-hidden="true" />
                </button>
              ) : null}
            </label>
          </div>

          {filteredEvents.length ? (
            <ol className="activity-list">
              {filteredEvents.map((event) => {
                const meta = CATEGORY_META[event.category] ?? CATEGORY_META.brain;
                const Icon = meta.icon;
                const isSelected = selectedEvent?.id === event.id;
                return (
                  <li key={event.id}>
                    <button
                      type="button"
                      className={`activity-row ${isSelected ? 'is-selected' : ''} is-${event.category}`.trim()}
                      aria-pressed={isSelected}
                      onClick={() => setSelectedId(event.id)}
                    >
                      <span className="activity-row-icon" aria-hidden="true">
                        <Icon size={14} />
                      </span>
                      <span className="activity-row-copy">
                        <span className="activity-row-head">
                          <strong>{event.title}</strong>
                          <Badge tone={meta.tone}>{meta.label}</Badge>
                        </span>
                        <small>{event.detail}</small>
                      </span>
                      <span className="activity-row-meta">
                        <span>{formatClock(event.at)}</span>
                        {event.missionObjective ? (
                          <em>{event.missionObjective}</em>
                        ) : null}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ol>
          ) : (
            <div className="activity-log-empty">
              <Activity size={30} aria-hidden="true" />
              <div>
                <span>{activeFilter.label}</span>
                <h3>
                  {events.length
                    ? 'No events match this view.'
                    : 'No activity has been recorded.'}
                </h3>
                <p>
                  {events.length
                    ? 'Adjust the filter or search to inspect the current bridge session.'
                    : 'Tool-backed requests in AI Conversation create mission, tool and brain events here. The stream resets when the backend process restarts.'}
                </p>
                <div className="activity-log-empty-actions">
                  <ActionButton onClick={() => onNavigate('conversation')}>
                    Open AI Conversation
                    <ArrowRight size={15} aria-hidden="true" />
                  </ActionButton>
                  <span>
                    <Clock3 size={13} aria-hidden="true" />
                    {connected ? 'Telemetry bridge connected' : 'Telemetry bridge offline'}
                  </span>
                </div>
              </div>
            </div>
          )}

          <div className="activity-foot">
            <span>
              <Clock3 size={13} aria-hidden="true" />
              {telemetryAt
                ? `Last telemetry ${formatClock(telemetryAt / 1000)}`
                : 'No telemetry received'}
            </span>
            <span>
              <ShieldCheck size={13} aria-hidden="true" />
              Bounded, in-memory backend session
            </span>
          </div>
        </Panel>

        <div className="activity-side">
          <Panel className="activity-detail">
            <SectionLabel
              side={
                selectedEvent ? (
                  <Badge tone={CATEGORY_META[selectedEvent.category]?.tone || 'cyan'}>
                    {CATEGORY_META[selectedEvent.category]?.label || 'Event'}
                  </Badge>
                ) : (
                  <Badge tone="amber">Idle</Badge>
                )
              }
            >
              Event detail
            </SectionLabel>
            {selectedEvent ? (
              <div className="activity-detail-body">
                <strong>{selectedEvent.title}</strong>
                <p>{selectedEvent.detail}</p>
                <dl>
                  <div>
                    <dt>Timestamp</dt>
                    <dd>{formatStamp(selectedEvent.at)}</dd>
                  </div>
                  <div>
                    <dt>Category</dt>
                    <dd>{CATEGORY_META[selectedEvent.category]?.label}</dd>
                  </div>
                  <div>
                    <dt>Mission</dt>
                    <dd>{selectedEvent.missionId || 'Not linked'}</dd>
                  </div>
                  {selectedEvent.missionObjective ? (
                    <div>
                      <dt>Objective</dt>
                      <dd>{selectedEvent.missionObjective}</dd>
                    </div>
                  ) : null}
                  {selectedEvent.stepIndex ? (
                    <div>
                      <dt>Step</dt>
                      <dd>{selectedEvent.stepIndex}</dd>
                    </div>
                  ) : null}
                </dl>
                <ActionButton onClick={() => onNavigate('mission-control')}>
                  Inspect mission lifecycle
                  <ArrowRight size={14} aria-hidden="true" />
                </ActionButton>
              </div>
            ) : (
              <div className="activity-detail-empty">
                <CheckCircle2 size={22} aria-hidden="true" />
                <strong>Select an event.</strong>
                <p>
                  Event timestamps, categories and mission links come directly
                  from the backend event payload.
                </p>
              </div>
            )}
          </Panel>

          <Panel className="activity-integrity">
            <SectionLabel side={<ShieldCheck size={14} />}>
              Source integrity
            </SectionLabel>
            <ul>
              <li>Mission records are created only for tool-backed turns.</li>
              <li>Brain signals map to backend reasoning and execution changes.</li>
              <li>Errors are shown verbatim from the task state.</li>
              <li>Nothing persists after the backend process stops.</li>
            </ul>
            <p>
              Export captures the currently filtered view as JSON for review.
              It is an inspection aid, not a tamper-proof audit store.
            </p>
          </Panel>
        </div>
      </div>
    </div>
  );
}

