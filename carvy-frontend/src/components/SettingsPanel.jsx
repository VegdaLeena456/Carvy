import { useState } from 'react';
import { Code2, Eye, Globe, Plus, ShieldCheck, Terminal, X } from 'lucide-react';

export default function SettingsPanel({
  permissions,
  onUpdatePermissions,
  contextPreview,
  onRequestPreview,
  onClose,
}) {
  const [customInput, setCustomInput] = useState('');

  const toggleRoot = (key) => {
    onUpdatePermissions({
      ...permissions,
      [key]: !permissions[key],
    });
  };

  const toggleApp = (appKey) => {
    onUpdatePermissions({
      ...permissions,
      apps: {
        ...permissions.apps,
        [appKey]: !permissions.apps?.[appKey],
      },
    });
  };

  const handleAddCustom = (e) => {
    e.preventDefault();
    const val = customInput.trim().toLowerCase();
    if (!val) return;
    const existing = permissions.customApps || [];
    if (!existing.includes(val)) {
      onUpdatePermissions({
        ...permissions,
        customApps: [...existing, val],
      });
    }
    setCustomInput('');
  };

  const removeCustom = (item) => {
    onUpdatePermissions({
      ...permissions,
      customApps: (permissions.customApps || []).filter((c) => c !== item),
    });
  };

  return (
    <div className="settings-panel">
      <div className="settings-header">
        <div className="settings-title-wrap">
          <ShieldCheck size={16} className="text-cyan" />
          <h3>Context &amp; App Permissions</h3>
        </div>
        <button
          type="button"
          className="icon-btn"
          onClick={onClose}
          title="Back to Chat"
        >
          <X size={14} />
        </button>
      </div>

      <div className="settings-scroll">
        <div className="setting-card">
          <div className="setting-row">
            <div>
              <div className="setting-label">Desktop Context Access</div>
              <div className="setting-desc">
                Allow Carvy to read your active permitted app when you ask a question
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.contextEnabled ? 'on' : ''}`}
              onClick={() => toggleRoot('contextEnabled')}
              aria-pressed={permissions.contextEnabled}
            >
              <span className="toggle-knob" />
            </button>
          </div>

          <div className="setting-row">
            <div>
              <div className="setting-label">Read Visible Window Text</div>
              <div className="setting-desc">
                Extract visible editor/browser text via Windows UI Automation (in addition to window title)
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.readVisibleText ? 'on' : ''}`}
              onClick={() => toggleRoot('readVisibleText')}
              disabled={!permissions.contextEnabled}
              aria-pressed={permissions.readVisibleText}
            >
              <span className="toggle-knob" />
            </button>
          </div>

          <div className="setting-row">
            <div>
              <div className="setting-label">Browser Control &amp; Automation</div>
              <div className="setting-desc">
                Allow Carvy to open websites, search YouTube, click buttons, type text, and read pages
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.browserControl !== false ? 'on' : ''}`}
              onClick={() => toggleRoot('browserControl')}
              aria-pressed={permissions.browserControl !== false}
            >
              <span className="toggle-knob" />
            </button>
          </div>
        </div>

        <div className="setting-section-title">Permitted Applications</div>
        <div className="setting-card">
          <div className="setting-row">
            <div className="setting-app-info">
              <Code2 size={16} />
              <div>
                <div className="setting-label">VS Code &amp; Code Editors</div>
                <div className="setting-desc">VS Code, Cursor, Antigravity, Windsurf</div>
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.apps?.vscode ? 'on' : ''}`}
              onClick={() => toggleApp('vscode')}
              disabled={!permissions.contextEnabled}
              aria-pressed={Boolean(permissions.apps?.vscode)}
              aria-label="Toggle VS Code and Code Editors"
            >
              <span className="toggle-knob" />
            </button>
          </div>

          <div className="setting-row">
            <div className="setting-app-info">
              <Globe size={16} />
              <div>
                <div className="setting-label">Web Browsers</div>
                <div className="setting-desc">Chrome, Edge, Firefox, Brave, Opera, Arc</div>
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.apps?.browser ? 'on' : ''}`}
              onClick={() => toggleApp('browser')}
              disabled={!permissions.contextEnabled}
              aria-pressed={Boolean(permissions.apps?.browser)}
              aria-label="Toggle Web Browsers"
            >
              <span className="toggle-knob" />
            </button>
          </div>

          <div className="setting-row">
            <div className="setting-app-info">
              <Terminal size={16} />
              <div>
                <div className="setting-label">Terminal &amp; PowerShell</div>
                <div className="setting-desc">Windows Terminal, PowerShell, CMD</div>
              </div>
            </div>
            <button
              type="button"
              className={`toggle-switch ${permissions.apps?.terminal ? 'on' : ''}`}
              onClick={() => toggleApp('terminal')}
              disabled={!permissions.contextEnabled}
              aria-pressed={Boolean(permissions.apps?.terminal)}
              aria-label="Toggle Terminal and PowerShell"
            >
              <span className="toggle-knob" />
            </button>
          </div>
        </div>

        <div className="setting-section-title">Custom Permitted Apps</div>
        <div className="setting-card">
          <form className="custom-app-form" onSubmit={handleAddCustom}>
            <input
              id="carvy-custom-app-input"
              name="customApp"
              type="text"
              className="custom-app-input"
              placeholder="App name or keyword (e.g. notepad, postman, excel)"
              value={customInput}
              onChange={(e) => setCustomInput(e.target.value)}
              disabled={!permissions.contextEnabled}
            />
            <button
              type="submit"
              className="custom-add-btn"
              disabled={!permissions.contextEnabled || !customInput.trim()}
            >
              <Plus size={14} />
              <span>Add</span>
            </button>
          </form>

          {(permissions.customApps || []).length > 0 && (
            <div className="custom-chips">
              {permissions.customApps.map((app) => (
                <span key={app} className="custom-chip">
                  {app}
                  <button
                    type="button"
                    className="custom-chip-del"
                    onClick={() => removeCustom(app)}
                    aria-label={`Remove ${app}`}
                  >
                    <X size={11} />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="setting-section-title">Live Context Preview</div>
        <div className="setting-card">
          <div className="preview-actions">
            <button
              type="button"
              className="preview-btn"
              onClick={onRequestPreview}
            >
              <Eye size={14} />
              <span>Preview Active Window</span>
            </button>
          </div>

          {contextPreview && (
            <div className="preview-result">
              <div className="preview-meta">
                <span>
                  Status:{' '}
                  <strong style={{ color: contextPreview.permitted ? '#34d399' : '#f87171' }}>
                    {contextPreview.permitted ? 'Permitted' : 'Blocked'}
                  </strong>
                </span>
                {contextPreview.app && <span>App: {contextPreview.app}</span>}
              </div>
              {contextPreview.title && (
                <div className="preview-title">Title: {contextPreview.title}</div>
              )}
              {contextPreview.activeFile && (
                <div className="preview-title">Open File: {contextPreview.activeFile}</div>
              )}
              {contextPreview.reason && (
                <div className="preview-reason">{contextPreview.reason}</div>
              )}
              {(contextPreview.activeFileContent || contextPreview.visibleText) && (
                <pre className="preview-text">
                  {contextPreview.activeFileContent || contextPreview.visibleText}
                </pre>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
