import { useEffect, useState } from 'react';
import { Radio, RotateCcw, Save, Settings2 } from 'lucide-react';
import { useCarvyBridge } from '../hooks/CarvyBridgeContext';
import { ActionButton, Badge, Panel, SectionLabel } from './ui';

const FALLBACK_VOICES = [
  { id: 'en-GB-RyanNeural', label: 'Ryan (British, male)' },
];

const EMPTY_DRAFT = {
  provider: 'auto',
  openrouterModel: '',
  ollamaModel: '',
  voice: 'en-GB-RyanNeural',
};

function draftFromRuntime(runtime) {
  return {
    provider: runtime?.provider || 'auto',
    openrouterModel: runtime?.openrouterModel || '',
    ollamaModel: runtime?.ollamaModel || '',
    voice: runtime?.voice || 'en-GB-RyanNeural',
  };
}

export default function SettingsWorkspace({ onNavigate }) {
  const { connectionState, runtime, updateRuntime } =
    useCarvyBridge() || {};
  const connected = connectionState === 'connected';
  const [draft, setDraft] = useState(EMPTY_DRAFT);
  const [notice, setNotice] = useState('');

  useEffect(() => {
    if (!runtime) return;
    setDraft(draftFromRuntime(runtime));
  }, [
    runtime?.provider,
    runtime?.openrouterModel,
    runtime?.ollamaModel,
    runtime?.voice,
  ]);

  const updateField = (field) => (event) => {
    setDraft((current) => ({ ...current, [field]: event.target.value }));
    setNotice('');
  };

  const handleSubmit = (event) => {
    event.preventDefault();
    const ok = updateRuntime?.({
      provider: draft.provider,
      openrouterModel: draft.openrouterModel,
      ollamaModel: draft.ollamaModel.trim(),
      voice: draft.voice,
    });
    setNotice(
      ok
        ? 'Settings sent to the backend.'
        : 'Settings were not saved because the bridge is offline.',
    );
  };

  const handleReset = () => {
    setDraft(draftFromRuntime(runtime));
    setNotice('');
  };

  const openRouterModels = runtime?.openrouterModels || [];
  const voices =
    runtime?.voices && runtime.voices.length ? runtime.voices : FALLBACK_VOICES;
  const providerOrder = runtime?.providerOrder || [];
  const activeModel =
    runtime?.activeProvider && runtime?.activeModel
      ? `${runtime.activeProvider} · ${runtime.activeModel}`
      : 'No request yet';
  const providerLabel =
    draft.provider === 'auto'
      ? 'Auto (fallback chain)'
      : draft.provider === 'openrouter'
        ? 'OpenRouter (cloud)'
        : 'Ollama (local)';

  const needsSelectedOpenRouterOption =
    draft.openrouterModel &&
    !openRouterModels.includes(draft.openrouterModel);
  const needsSelectedVoiceOption =
    draft.voice && !voices.some((voice) => voice.id === draft.voice);

  return (
    <div className="module-page settings-page" data-module="settings">
      <header className="module-header">
        <div className="module-heading">
          <span className="module-icon" aria-hidden="true">
            <Settings2 size={24} />
          </span>
          <div>
            <div className="eyebrow">
              <span className="eyebrow-line" aria-hidden="true" />
              System configuration
            </div>
            <h2>
              Settings <em>Deck.</em>
            </h2>
            <p>
              Choose which AI provider and model Carvy uses, set the voice for
              spoken replies, and inspect the live fallback chain reported by the
              backend bridge.
            </p>
          </div>
        </div>
        <Badge tone={connected ? 'cyan' : 'amber'}>
          {connected ? 'Bridge live' : 'Bridge offline'}
        </Badge>
      </header>

      {!connected ? (
        <div className="settings-offline" role="status">
          The conversation bridge is offline. Start the Carvy backend to load
          and save provider, model and voice settings.
        </div>
      ) : null}

      <div className="settings-layout">
        <Panel className="settings-panel">
          <SectionLabel
            side={
              <span className="settings-panel-side">
                {runtime ? 'Live preferences' : 'Waiting for backend'}
              </span>
            }
          >
            AI provider, model &amp; voice
          </SectionLabel>

          <div className="runtime-active-card">
            <span className="runtime-active-icon" aria-hidden="true">
              <Radio size={16} />
            </span>
            <div>
              <small>Active model</small>
              <strong title={runtime?.activeReason || ''}>{activeModel}</strong>
              {runtime?.activeFallback ? (
                <p>
                  Fallback used
                  {runtime.activeReason ? `: ${runtime.activeReason}` : ''}
                </p>
              ) : (
                <p>
                  {runtime?.activeProvider
                    ? 'Answering from the primary configured provider.'
                    : 'The active model appears after the first model call.'}
                </p>
              )}
            </div>
          </div>

          <form className="runtime-settings-form" onSubmit={handleSubmit}>
            <label className="settings-field">
              <span>Provider</span>
              <small>
                Auto follows the backend fallback order. OpenRouter falls back
                to local Ollama if every cloud model fails. Local restricts
                requests to Ollama only.
              </small>
              <select
                value={draft.provider}
                onChange={updateField('provider')}
                disabled={!runtime}
              >
                <option value="auto">Auto (fallback chain)</option>
                <option value="openrouter">OpenRouter (cloud)</option>
                <option value="ollama">Ollama (local)</option>
              </select>
            </label>

            <label className="settings-field">
              <span>OpenRouter model</span>
              <small>
                Pick the cloud model to try first. Remaining configured models
                are still attempted automatically before falling back to local.
              </small>
              <select
                value={draft.openrouterModel}
                onChange={updateField('openrouterModel')}
                disabled={!runtime}
              >
                <option value="">Auto (try all models in order)</option>
                {needsSelectedOpenRouterOption ? (
                  <option value={draft.openrouterModel}>
                    {draft.openrouterModel}
                  </option>
                ) : null}
                {openRouterModels.map((model) => (
                  <option key={model} value={model}>
                    {model}
                  </option>
                ))}
              </select>
            </label>

            {runtime && runtime.openrouterConfigured === false ? (
              <p className="settings-warning">
                OpenRouter is not configured. Add OPENROUTER_API_KEY to the
                backend .env file to enable cloud models.
              </p>
            ) : null}

            <label className="settings-field">
              <span>Local Ollama model</span>
              <small>
                Leave blank to use the backend OLLAMA_MODEL value. Changing this
                overrides the local model for chat requests.
              </small>
              <input
                type="text"
                value={draft.ollamaModel}
                placeholder={runtime?.ollamaModelDefault || 'OLLAMA_MODEL'}
                onChange={updateField('ollamaModel')}
                disabled={!runtime}
                spellCheck="false"
              />
            </label>

            <label className="settings-field">
              <span>Carvy voice</span>
              <small>
                Select the spoken voice used for Carvy&apos;s text-to-speech
                replies. Changes apply to the next spoken answer.
              </small>
              <select
                value={draft.voice}
                onChange={updateField('voice')}
                disabled={!runtime}
              >
                {needsSelectedVoiceOption ? (
                  <option value={draft.voice}>{draft.voice}</option>
                ) : null}
                {voices.map((voice) => (
                  <option key={voice.id} value={voice.id}>
                    {voice.label || voice.id}
                  </option>
                ))}
              </select>
            </label>

            <div className="runtime-settings-actions">
              <ActionButton
                type="submit"
                variant="primary"
                disabled={!runtime || !updateRuntime}
              >
                <Save size={15} aria-hidden="true" />
                Apply settings
              </ActionButton>
              <ActionButton type="button" onClick={handleReset} disabled={!runtime}>
                <RotateCcw size={15} aria-hidden="true" />
                Reset fields
              </ActionButton>
              {notice ? (
                <span className="settings-notice" role="status">
                  {notice}
                </span>
              ) : null}
            </div>
          </form>
        </Panel>

        <div className="settings-side">
          <Panel className="settings-summary">
            <SectionLabel>Runtime summary</SectionLabel>
            <dl className="settings-facts">
              <div>
                <dt>Preferred provider</dt>
                <dd>{runtime ? providerLabel : 'Waiting for backend'}</dd>
              </div>
              <div>
                <dt>Active model</dt>
                <dd>{activeModel}</dd>
              </div>
              <div>
                <dt>Fallback order</dt>
                <dd>
                  {providerOrder.length
                    ? providerOrder.join(' → ')
                    : 'Not reported yet'}
                </dd>
              </div>
              <div>
                <dt>OpenRouter access</dt>
                <dd>
                  {!runtime
                    ? 'Not reported yet'
                    : runtime.openrouterConfigured
                      ? 'Configured'
                      : 'Missing API key'}
                </dd>
              </div>
              <div>
                <dt>Default local model</dt>
                <dd>{runtime?.ollamaModelDefault || 'Not reported yet'}</dd>
              </div>
              <div>
                <dt>Selected voice</dt>
                <dd>
                  {runtime
                    ? voices.find((voice) => voice.id === runtime.voice)?.label ||
                      runtime.voice
                    : 'Not reported yet'}
                </dd>
              </div>
            </dl>
          </Panel>

          <Panel className="settings-summary">
            <SectionLabel
              side={
                <span className="settings-panel-side">
                  {openRouterModels.length} configured
                </span>
              }
            >
              OpenRouter fallback models
            </SectionLabel>
            {openRouterModels.length ? (
              <ol className="settings-model-list">
                {openRouterModels.map((model, index) => (
                  <li
                    key={model}
                    className={
                      model === runtime?.openrouterModel
                        ? 'is-preferred'
                        : ''
                    }
                  >
                    <span>{String(index + 1).padStart(2, '0')}</span>
                    <code>{model}</code>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="settings-empty-copy">
                No OpenRouter models are configured for this backend.
              </p>
            )}
          </Panel>

          <Panel className="settings-summary">
            <SectionLabel>Tips</SectionLabel>
            <ul className="settings-tips">
              <li>
                Ask Carvy: &ldquo;switch to OpenRouter&rdquo;, &ldquo;use local
                model&rdquo;, or &ldquo;switch to model
                meta/muse-ember-1.1:free&rdquo;.
              </li>
              <li>
                If one OpenRouter model fails or is rate-limited, Carvy
                automatically tries the next model and then local Ollama.
              </li>
              <li>
                <button
                  type="button"
                  className="settings-link"
                  onClick={() => onNavigate?.('conversation')}
                >
                  Open Conversation Workspace
                </button>{' '}
                to test the selected model and voice.
              </li>
            </ul>
          </Panel>
        </div>
      </div>
    </div>
  );
}
