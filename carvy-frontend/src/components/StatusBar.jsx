import { Maximize2, Minimize2, Settings, Trash2, Wifi, WifiOff } from 'lucide-react';

const STATUS_LABELS = {
  idle: 'Standby',
  listening: 'Listening',
  thinking: 'Thinking',
  speaking: 'Speaking',
};

export default function StatusBar({
  status,
  connectionState,
  runtime,
  compactMode,
  showSettings,
  onToggleSettings,
  onToggleCompact,
  onClearChat,
}) {
  const isConnected = connectionState === 'connected';
  const activeModelLabel =
    runtime?.activeProvider && runtime?.activeModel
      ? `${runtime.activeProvider} · ${runtime.activeModel}`
      : '';

  return (
    <header className="status-bar drag-region">
      <div className="brand-group">
        <span className="brand-title">CARVY</span>
        <span className={`state-pill ${status}`}>
          <span className="state-dot" />
          <span>{STATUS_LABELS[status] || 'Standby'}</span>
        </span>
      </div>

      <div className="status-actions no-drag">
        <span
          className={`conn-badge ${isConnected ? 'connected' : 'demo'}`}
          title={isConnected ? 'WebSocket Connected' : 'Demo Mode (Backend Offline)'}
        >
          {isConnected ? <Wifi size={12} /> : <WifiOff size={12} />}
          <span>{isConnected ? 'Live' : 'Demo'}</span>
        </span>

        {activeModelLabel ? (
          <span
            className={`model-badge ${runtime.activeFallback ? 'is-fallback' : ''}`}
            title={
              runtime.activeReason
                ? `Active model (fallback: ${runtime.activeReason})`
                : 'Active AI provider and model'
            }
          >
            {activeModelLabel}
          </span>
        ) : null}

        {!compactMode && (
          <span className="hotkey-chip" title="Toggle voice: Ctrl+Space or Alt+J | Stop: Esc">
            Ctrl+Space
          </span>
        )}

        <button
          type="button"
          className={`icon-btn ${showSettings ? 'active-btn' : ''}`}
          onClick={onToggleSettings}
          title="Context & App Permissions"
          aria-label="Settings"
        >
          <Settings size={14} />
        </button>

        <button
          type="button"
          className="icon-btn"
          onClick={onClearChat}
          title="Clear conversation"
          aria-label="Clear conversation"
        >
          <Trash2 size={14} />
        </button>

        <button
          type="button"
          className="icon-btn"
          onClick={onToggleCompact}
          title={compactMode ? 'Expand Chat HUD' : 'Compact Orb Mode'}
          aria-label={compactMode ? 'Expand Chat HUD' : 'Compact Orb Mode'}
        >
          {compactMode ? <Maximize2 size={14} /> : <Minimize2 size={14} />}
        </button>
      </div>
    </header>
  );
}
