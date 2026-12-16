import { ArrowLeft, ArrowRight, CircleDashed, Layers3 } from 'lucide-react';
import { NAV_PAGES } from '../data/navigation';
import { ActionButton, Badge, Panel, SectionLabel } from './ui';

export default function ModuleScaffold({ page, onNavigate }) {
  const index = NAV_PAGES.findIndex((entry) => entry.id === page.id);
  const previous = NAV_PAGES[(index - 1 + NAV_PAGES.length) % NAV_PAGES.length];
  const next = NAV_PAGES[(index + 1) % NAV_PAGES.length];
  const Icon = page.icon;

  return (
    <div className="module-page" data-module={page.id}>
      <header className="module-header">
        <div className="module-heading">
          <span className="module-icon">
            <Icon size={26} strokeWidth={1.55} aria-hidden="true" />
          </span>
          <div>
            <div className="eyebrow">
              <span className="eyebrow-line" aria-hidden="true" />
              {page.group} system
            </div>
            <h2>{page.label}</h2>
            <p>{page.description}</p>
          </div>
        </div>
        <Badge tone="amber">{page.stage}</Badge>
      </header>

      <div className="module-layout">
        <Panel className="module-status-panel">
          <SectionLabel side={<CircleDashed size={14} />}>
            Module status
          </SectionLabel>
          <div className="module-stage-mark">
            <span>{page.stage}</span>
            <strong>{page.label}</strong>
            <small>
              This surface is wired into navigation and the shared design
              system. Its live controls will be added in the scheduled build
              stage.
            </small>
          </div>
          <p className="module-honesty">
            No sample missions, memories, integrations or permissions are shown
            here. Data will come only from the Carvy backend.
          </p>
          <ActionButton variant="primary" onClick={() => onNavigate('command-center')}>
            Return to command center
            <ArrowRight size={16} aria-hidden="true" />
          </ActionButton>
        </Panel>

        <Panel className="module-capabilities">
          <SectionLabel side={<Layers3 size={14} />}>
            Planned capability map
          </SectionLabel>
          <ol className="capability-list">
            {page.capabilities.map((capability, capabilityIndex) => (
              <li key={capability}>
                <span>{String(capabilityIndex + 1).padStart(2, '0')}</span>
                <strong>{capability}</strong>
              </li>
            ))}
          </ol>
        </Panel>
      </div>

      <div className="module-pager" aria-label="Module navigation">
        <ActionButton onClick={() => onNavigate(previous.id)}>
          <ArrowLeft size={15} aria-hidden="true" />
          {previous.label}
        </ActionButton>
        <span>
          {String(index + 1).padStart(2, '0')} / {String(NAV_PAGES.length).padStart(2, '0')}
        </span>
        <ActionButton onClick={() => onNavigate(next.id)}>
          {next.label}
          <ArrowRight size={15} aria-hidden="true" />
        </ActionButton>
      </div>
    </div>
  );
}
