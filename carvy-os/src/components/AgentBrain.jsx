import { useMemo, useState } from 'react';
import { useCarvyBridge } from '../hooks/CarvyBridgeContext';
import {
  ArrowRight,
  BrainCircuit,
  CircleDashed,
  Cpu,
  Eye,
  GitBranch,
  Layers3,
  ShieldCheck,
  Sparkles,
  Wrench,
} from 'lucide-react';
import { ActionButton, Badge, Panel, SectionLabel } from './ui';

const CORE = { x: 410, y: 258 };

const REGIONS = [
  {
    id: 'perception',
    label: 'Perception',
    kicker: 'Signal intake',
    color: '#5ee7ff',
    x: 138,
    y: 205,
    icon: Eye,
    description:
      'The intake edge for voice, typed prompts, active-window context and permitted browser state.',
    capabilities: [
      'Voice and text ingress',
      'Permitted desktop context',
      'Browser page state',
    ],
    nodes: [
      { x: -24, y: -13 },
      { x: 19, y: -19 },
      { x: 5, y: 22 },
    ],
  },
  {
    id: 'memory',
    label: 'Memory',
    kicker: 'Continuity',
    color: '#45f1cf',
    x: 678,
    y: 205,
    icon: Layers3,
    description:
      'Session continuity, rolling history and future long-term recall. Memory stays scoped until a record is explicitly retained.',
    capabilities: [
      'Rolling session history',
      'Retained knowledge',
      'Privacy boundaries',
    ],
    nodes: [
      { x: -20, y: -16 },
      { x: 23, y: -7 },
      { x: 2, y: 23 },
    ],
  },
  {
    id: 'reasoning',
    label: 'Reasoning',
    kicker: 'Intent and plan',
    color: '#aeb8ff',
    x: 410,
    y: 83,
    icon: GitBranch,
    description:
      'Intent classification, plan construction and independent validation before any tool is allowed to run.',
    capabilities: [
      'Intent classification',
      'Plan validation',
      'Step verification',
    ],
    nodes: [
      { x: -23, y: 2 },
      { x: 0, y: -20 },
      { x: 24, y: 4 },
    ],
  },
  {
    id: 'execution',
    label: 'Execution',
    kicker: 'Approved action',
    color: '#2f8cff',
    x: 578,
    y: 428,
    icon: Wrench,
    description:
      'Validated browser, GitHub and Notion steps. Every call carries its argument keys, result size and verification state.',
    capabilities: [
      'Tool dispatch',
      'Bounded task steps',
      'Result verification',
    ],
    nodes: [
      { x: -22, y: -10 },
      { x: 17, y: -18 },
      { x: 10, y: 21 },
    ],
  },
  {
    id: 'governance',
    label: 'Governance',
    kicker: 'Trust boundary',
    color: '#f5bf66',
    x: 242,
    y: 428,
    icon: ShieldCheck,
    description:
      'Backend-owned capability checks, approval gates, audit records and recovery policy. The interface never grants access itself.',
    capabilities: [
      'Capability checks',
      'Approval gates',
      'Audit and recovery',
    ],
    nodes: [
      { x: -21, y: -12 },
      { x: 18, y: -18 },
      { x: 1, y: 23 },
    ],
  },
];

const LINKS = [
  ['perception', 'reasoning'],
  ['reasoning', 'memory'],
  ['memory', 'execution'],
  ['execution', 'governance'],
  ['governance', 'perception'],
  ['reasoning', 'execution'],
  ['perception', 'memory'],
];

function regionById(id) {
  return REGIONS.find((region) => region.id === id) ?? REGIONS[0];
}

function connectionPath(from, to) {
  const midX = (from.x + to.x) / 2;
  const midY = (from.y + to.y) / 2;
  const bend = from.y === to.y ? 0 : 18;
  return `M ${from.x} ${from.y} Q ${midX} ${midY + bend} ${to.x} ${to.y}`;
}

function formatSignalTime(value) {
  const date = new Date((Number(value) || 0) * 1000);
  if (Number.isNaN(date.getTime()) || !value) return 'No timestamp';
  return date.toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export default function AgentBrain({ onNavigate }) {
  const { connectionState, brainSignals } = useCarvyBridge();
  const [selectedId, setSelectedId] = useState('all');
  const selected = useMemo(
    () => (selectedId === 'all' ? null : regionById(selectedId)),
    [selectedId],
  );
  const latestSignal = brainSignals[brainSignals.length - 1] ?? null;
  const latestByRegion = useMemo(() => {
    const map = {};
    for (const signal of brainSignals) {
      if (signal?.region) map[signal.region] = signal;
    }
    return map;
  }, [brainSignals]);
  const selectedSignal =
    selectedId === 'all' ? latestSignal : latestByRegion[selectedId] ?? null;
  const connected = connectionState === 'connected';
  const live = connected && Boolean(latestSignal);
  const actionSignal =
    [latestByRegion.execution, latestByRegion.governance]
      .filter(Boolean)
      .sort((a, b) => (Number(a.receivedAt) || 0) - (Number(b.receivedAt) || 0))
      .at(-1) ?? null;

  const activeRegion = selected ?? {
    id: 'all',
    label: 'All regions',
    kicker: 'Constellation overview',
    color: '#5ee7ff',
    icon: BrainCircuit,
    description:
      'An abstract map of the Carvy intelligence loop. Regions are placeholders for observable backend events, not an anatomical model or a simulated thought stream.',
    capabilities: [
      'Five mapped regions',
      'Observable event routing',
      'No synthetic reasoning',
    ],
  };
  const ActiveIcon = activeRegion.icon;

  return (
    <div className="brain-page" data-module="agent-brain">
      <header className="brain-head">
        <div>
          <div className="eyebrow">
            <span className="eyebrow-line" aria-hidden="true" />
            Intelligence topology
          </div>
          <h2>
            Agent <em>Brain.</em>
          </h2>
          <p>
            An abstract constellation of perception, memory, reasoning,
            execution and governance. It will route only real backend events;
            no synthetic thought activity is drawn here.
          </p>
        </div>
        <div className="brain-head-actions">
          <Badge tone={live ? 'cyan' : 'amber'}>
            {live ? 'Signal live' : connected ? 'Signal idle' : 'Bridge offline'}
          </Badge>
          <ActionButton onClick={() => onNavigate('conversation')}>
            Open conversation
            <ArrowRight size={16} aria-hidden="true" />
          </ActionButton>
        </div>
      </header>

      <div className="brain-layout">
        <Panel className="brain-map-panel">
          <SectionLabel
            side={
              <span className={`brain-map-state ${live ? 'is-live' : ''}`.trim()}>
                {live ? <Sparkles size={13} aria-hidden="true" /> : <CircleDashed size={13} aria-hidden="true" />}
                {live
                  ? `${brainSignals.length} live signal${brainSignals.length === 1 ? '' : 's'}`
                  : 'No live telemetry'}
              </span>
            }
          >
            Neural constellation
          </SectionLabel>

          <div className="brain-viewport">
            <svg
              className="brain-map"
              viewBox="0 0 820 520"
              role="img"
              aria-label="Abstract constellation of five Carvy intelligence regions"
            >
              <defs>
                <radialGradient id="brain-core-glow" cx="50%" cy="45%" r="50%">
                  <stop offset="0%" stopColor="#e6fdff" />
                  <stop offset="28%" stopColor="#5ee7ff" />
                  <stop offset="62%" stopColor="#1b6cea" />
                  <stop offset="100%" stopColor="#041127" />
                </radialGradient>
                <radialGradient id="brain-aura" cx="50%" cy="50%" r="50%">
                  <stop offset="0%" stopColor="#5ee7ff" stopOpacity="0.14" />
                  <stop offset="100%" stopColor="#5ee7ff" stopOpacity="0" />
                </radialGradient>
              </defs>

              <circle
                className="brain-aura"
                cx={CORE.x}
                cy={CORE.y}
                r="228"
                fill="url(#brain-aura)"
              />
              <circle
                className="brain-orbit"
                cx={CORE.x}
                cy={CORE.y}
                r="184"
              />
              <circle
                className="brain-orbit is-inner"
                cx={CORE.x}
                cy={CORE.y}
                r="118"
              />

              {LINKS.map(([fromId, toId]) => {
                const from = regionById(fromId);
                const to = regionById(toId);
                return (
                  <path
                    key={`${fromId}-${toId}`}
                    className="brain-link"
                    d={connectionPath(from, to)}
                  />
                );
              })}

              {REGIONS.map((region) => (
                <line
                  key={`core-${region.id}`}
                  className="brain-core-link"
                  x1={CORE.x}
                  y1={CORE.y}
                  x2={region.x}
                  y2={region.y}
                />
              ))}

              <g className="brain-core" transform={`translate(${CORE.x} ${CORE.y})`}>
                <circle className="brain-core-ring" r="58" />
                <circle className="brain-core-ring is-dashed" r="44" />
                <circle className="brain-core-orb" r="22" fill="url(#brain-core-glow)" />
                <circle className="brain-core-dot" r="3" />
              </g>

              {REGIONS.map((region) => {
                const Icon = region.icon;
                const isSelected = selectedId === region.id;
                return (
                  <g
                    key={region.id}
                    className={`brain-region ${isSelected ? 'is-selected' : ''} ${
                      latestByRegion[region.id] ? 'is-live' : ''
                    } ${latestSignal?.region === region.id ? 'is-current' : ''}`.trim()}
                    style={{ '--region-color': region.color }}
                    role="button"
                    tabIndex="0"
                    aria-label={`Inspect ${region.label}`}
                    aria-pressed={isSelected}
                    onClick={() => setSelectedId(region.id)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        setSelectedId(region.id);
                      }
                    }}
                  >
                    <circle
                      className="brain-region-aura"
                      cx={region.x}
                      cy={region.y}
                      r="62"
                    />
                    <circle
                      className="brain-region-ring"
                      cx={region.x}
                      cy={region.y}
                      r="42"
                    />
                    {region.nodes.map((node, index) => (
                      <g
                        key={`${region.id}-${index}`}
                        transform={`translate(${region.x + node.x} ${region.y + node.y})`}
                      >
                        <circle className="brain-node-glow" r="10" />
                        <circle className="brain-node" r="3.2" />
                      </g>
                    ))}
                    <g
                      transform={`translate(${region.x - 9} ${region.y - 9})`}
                      className="brain-region-icon"
                    >
                      <Icon size={18} strokeWidth={1.5} />
                    </g>
                    <text
                      className="brain-region-label"
                      x={region.x}
                      y={region.y + 69}
                      textAnchor="middle"
                    >
                      {region.label}
                    </text>
                  </g>
                );
              })}
            </svg>

            <div className="brain-coordinate brain-coordinate-top">
              <span>CORE / 05</span>
              <strong>
                {latestSignal
                  ? `${latestSignal.region} / ${latestSignal.phase}`
                  : 'Idle constellation'}
              </strong>
            </div>
          </div>

          <div className="brain-map-foot">
            <span>
              <Cpu size={13} aria-hidden="true" />
              Abstract topology
            </span>
            <span>
              <Sparkles size={13} aria-hidden="true" />
              Select a region to inspect
            </span>
          </div>
        </Panel>

        <div className="brain-side">
          <Panel className="brain-inspector">
            <SectionLabel side={<Badge tone="cyan">Inspect</Badge>}>
              Region detail
            </SectionLabel>
            <div className="brain-inspector-head">
              <span
                className="brain-inspector-icon"
                style={{ '--region-color': activeRegion.color }}
              >
                <ActiveIcon size={22} strokeWidth={1.5} />
              </span>
              <div>
                <span>{activeRegion.kicker}</span>
                <strong>{activeRegion.label}</strong>
              </div>
            </div>
            <p className="brain-inspector-copy">{activeRegion.description}</p>
            <ul className="brain-capabilities">
              {activeRegion.capabilities.map((capability, index) => (
                <li key={capability}>
                  <span>{String(index + 1).padStart(2, '0')}</span>
                  {capability}
                </li>
              ))}
            </ul>
            <div className={`brain-inspector-state ${selectedSignal ? 'is-live' : ''}`.trim()}>
              <span className="brain-state-dot" aria-hidden="true" />
              <div>
                <strong>
                  {selectedSignal
                    ? `${selectedSignal.phase} / ${formatSignalTime(selectedSignal.receivedAt)}`
                    : 'No live events'}
                </strong>
                <small>
                  {selectedSignal
                    ? selectedSignal.summary
                    : 'This region is mapped, but no reasoning telemetry is attached.'}
                </small>
              </div>
            </div>
          </Panel>

          <Panel className="brain-region-panel">
            <SectionLabel side={<CircleDashed size={14} />}>
              Region index
            </SectionLabel>
            <div className="brain-region-list">
              <button
                type="button"
                className={selectedId === 'all' ? 'is-active' : ''}
                aria-pressed={selectedId === 'all'}
                onClick={() => setSelectedId('all')}
              >
                <BrainCircuit size={16} aria-hidden="true" />
                <span>
                  <strong>All regions</strong>
                  <small>Constellation overview</small>
                </span>
              </button>
              {REGIONS.map((region) => {
                const Icon = region.icon;
                return (
                  <button
                    key={region.id}
                    type="button"
                    className={selectedId === region.id ? 'is-active' : ''}
                    style={{ '--region-color': region.color }}
                    aria-pressed={selectedId === region.id}
                    onClick={() => setSelectedId(region.id)}
                  >
                    <Icon size={16} aria-hidden="true" />
                    <span>
                      <strong>{region.label}</strong>
                      <small>{region.kicker}</small>
                    </span>
                  </button>
                );
              })}
            </div>
          </Panel>
        </div>
      </div>

      <Panel className="brain-telemetry">
        <SectionLabel side={<Badge tone={live ? 'cyan' : 'amber'}>{live ? 'Live' : 'Standby'}</Badge>}>
          Live signal route
        </SectionLabel>
        <div className="brain-signal-grid">
          <div className={latestByRegion.perception ? 'is-live' : ''}>
            <span>01</span>
            <strong>Ingress</strong>
            <small>
              {latestByRegion.perception?.summary ||
                'No voice, text or context events.'}
            </small>
          </div>
          <div className={latestByRegion.reasoning ? 'is-live' : ''}>
            <span>02</span>
            <strong>Reasoning</strong>
            <small>
              {latestByRegion.reasoning?.summary ||
                'No intent, plan or verification events.'}
            </small>
          </div>
          <div className={actionSignal ? 'is-live' : ''}>
            <span>03</span>
            <strong>Action</strong>
            <small>
              {actionSignal?.summary || 'No tool, approval or recovery events.'}
            </small>
          </div>
        </div>
        <p className="brain-note">
          Signals are emitted by the backend task observer. Regions with no
          recorded event stay dark; ambient motion never implies agent activity.
        </p>
      </Panel>
    </div>
  );
}
