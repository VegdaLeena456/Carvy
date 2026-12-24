import { useEffect, useState } from 'react';
import {
  Command,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  PictureInPicture2,
  Search,
} from 'lucide-react';
import { useCarvyBridge } from '../hooks/CarvyBridgeContext';
import { Badge, IconButton } from './ui';

function SystemClock() {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  return (
    <time className="system-clock" dateTime={now.toISOString()}>
      {now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
      <span>{now.toLocaleDateString([], { weekday: 'short', day: '2-digit' })}</span>
    </time>
  );
}

export default function TopBar({
  page,
  collapsed,
  onToggleSidebar,
  onOpenMobile,
  onOpenPalette,
  onOpenMini,
}) {
  const { runtime } = useCarvyBridge();
  const activeModelLabel =
    runtime?.activeProvider && runtime?.activeModel
      ? `${runtime.activeProvider} · ${runtime.activeModel}`
      : '';

  return (
    <header className="topbar">
      <div className="topbar-leading">
        <IconButton
          label="Open navigation"
          className="mobile-menu-button"
          onClick={onOpenMobile}
        >
          <Menu size={19} />
        </IconButton>
        <IconButton
          label={collapsed ? 'Expand navigation' : 'Collapse navigation'}
          className="desktop-collapse-button"
          onClick={onToggleSidebar}
        >
          {collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
        </IconButton>
        <div className="page-identity">
          <div className="breadcrumb">
            <span>CARVY</span>
            <i aria-hidden="true">/</i>
            <span>{page.group}</span>
          </div>
          <h1>{page.label}</h1>
        </div>
      </div>

      <div className="topbar-actions">
        {activeModelLabel ? (
          <span
            className={`topbar-model-badge ${
              runtime.activeFallback ? 'is-fallback' : ''
            }`}
            title={
              runtime.activeReason
                ? `Active model (fallback: ${runtime.activeReason})`
                : 'Active AI provider and model'
            }
          >
            <span className="topbar-model-dot" aria-hidden="true" />
            <span className="topbar-model-label">{activeModelLabel}</span>
          </span>
        ) : null}
        <Badge tone="cyan">Stage 05</Badge>
        <SystemClock />
        <button
          type="button"
          className="palette-trigger mini-launch"
          onClick={onOpenMini}
          title="Open compact Carvy Mini in a shared session window"
        >
          <PictureInPicture2 size={16} aria-hidden="true" />
          <span>Carvy Mini</span>
        </button>
        <button type="button" className="palette-trigger" onClick={onOpenPalette}>
          <Search size={16} aria-hidden="true" />
          <span>Jump to module</span>
          <kbd>
            <Command size={12} aria-hidden="true" /> K
          </kbd>
        </button>
      </div>
    </header>
  );
}
