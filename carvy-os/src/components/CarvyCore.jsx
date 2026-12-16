const CORE_STATES = {
  standby: {
    label: 'Standby',
    caption: 'CORE / STANDBY',
    detail: 'LOCAL SHELL',
  },
  listening: {
    label: 'Listening',
    caption: 'CORE / LISTENING',
    detail: 'VOICE INPUT',
  },
  thinking: {
    label: 'Thinking',
    caption: 'CORE / THINKING',
    detail: 'REASONING',
  },
  planning: {
    label: 'Planning',
    caption: 'CORE / PLANNING',
    detail: 'TASK GRAPH',
  },
  executing: {
    label: 'Executing',
    caption: 'CORE / EXECUTING',
    detail: 'TOOL ACTIVE',
  },
  speaking: {
    label: 'Speaking',
    caption: 'CORE / SPEAKING',
    detail: 'VOICE OUTPUT',
  },
  warning: {
    label: 'Attention',
    caption: 'CORE / ATTENTION',
    detail: 'BRIDGE OFFLINE',
  },
  error: {
    label: 'Fault',
    caption: 'CORE / FAULT',
    detail: 'LOCAL ISSUE',
  },
};

export default function CarvyCore({ state = 'standby', detail, compact = false }) {
  const core = CORE_STATES[state] ?? CORE_STATES.standby;

  return (
    <>
      <div
        className={`core-stage ${compact ? 'is-compact' : ''}`.trim()}
        data-state={state}
        role="img"
        aria-label={`Carvy Core visual, ${core.label.toLowerCase()} state`}
      >
        <div className="core-aura" />
        <div className="core-ring ring-outer" />
        <div className="core-ring ring-mid" />
        <div className="core-ring ring-inner" />
        <div className="core-axis axis-x" />
        <div className="core-axis axis-y" />
        <span className="core-node node-a" />
        <span className="core-node node-b" />
        <span className="core-node node-c" />
        <span className="core-node node-d" />
        <div className="core-orb">
          <span className="core-orb-shell" />
          <span className="core-orb-light" />
        </div>
        <div className="core-wave" aria-hidden="true">
          <span />
          <span />
          <span />
          <span />
          <span />
          <span />
          <span />
        </div>
        <div className="core-caption">
          <span>{core.caption}</span>
          <small>{detail ?? core.detail}</small>
        </div>
      </div>
      <span className="sr-only" aria-live="polite">
        Carvy Core state: {core.label}.
      </span>
    </>
  );
}
