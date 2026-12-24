import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  CircleDashed,
  CornerDownLeft,
  Mic,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
  WifiOff,
  X,
} from 'lucide-react';
import { useCarvyBridge } from '../hooks/CarvyBridgeContext';
import CarvyCore from './CarvyCore';
import { ActionButton, Badge, Panel, SectionLabel } from './ui';

const CONNECTION_META = {
  connected: { label: 'Live bridge', tone: 'cyan' },
  connecting: { label: 'Connecting', tone: 'amber' },
  disconnected: { label: 'Bridge offline', tone: 'amber' },
  unauthorized: { label: 'Auth rejected', tone: 'danger' },
};

const EMPTY_COPY = {
  connecting: {
    kicker: 'Channel negotiation',
    title: 'Opening the live channel.',
    body: 'Carvy is attempting an authenticated WebSocket connection to the backend. Nothing is displayed until the channel is open.',
  },
  connected: {
    kicker: 'Channel standing by',
    title: 'The line is open.',
    body: 'Send a message below to begin. Replies stream token by token from the real backend; no local demo response is generated.',
  },
  disconnected: {
    kicker: 'Channel offline',
    title: 'Backend bridge unavailable.',
    body: 'Start the FastAPI backend on 127.0.0.1:8001. Reconnection retries automatically, and no simulated replies are produced while offline.',
  },
  unauthorized: {
    kicker: 'Channel rejected',
    title: 'Authentication failed.',
    body: 'The backend rejected this origin or token. Match CARVY_AUTH_TOKEN with VITE_CARVY_AUTH_TOKEN and allow the carvy-os origin.',
  },
};

function connectionMeta(state) {
  return CONNECTION_META[state] ?? CONNECTION_META.disconnected;
}

function coreStateFor(connectionState, status, authError) {
  if (authError || connectionState === 'unauthorized') return 'error';
  if (connectionState !== 'connected') return 'warning';
  if (status === 'thinking') return 'thinking';
  if (status === 'speaking') return 'speaking';
  return 'standby';
}

function MessageBubble({ message }) {
  const isError = message.role === 'error';
  const isAssistant = message.role === 'assistant';
  const label = isError ? 'Bridge fault' : isAssistant ? 'Carvy' : 'You';

  return (
    <article className={`conversation-message is-${message.role}`}>
      <div className="message-meta">
        <span>
          {isError ? <AlertTriangle size={12} aria-hidden="true" /> : null}
          {label}
        </span>
        <time>{message.timestamp}</time>
      </div>
      <div className="message-body">
        {message.content}
        {message.streaming ? <span className="message-caret" aria-hidden="true" /> : null}
      </div>
    </article>
  );
}

export default function ConversationWorkspace({ onNavigate }) {
  const {
    connectionState,
    status,
    voiceState,
    messages,
    permissions,
    extensionConnected,
    authError,
    localNotice,
    approvals = [],
    sendText,
    startListening,
    stopListening,
    cancelListening,
    clearConversation,
    setLocalNotice,
    maxTextChars,
    endpoint,
    tokenConfigured,
  } = useCarvyBridge();
  const [draft, setDraft] = useState('');
  const textareaRef = useRef(null);
  const transcriptRef = useRef(null);

  const connected = connectionState === 'connected';
  const thinking = status === 'thinking';
  const listening = voiceState === 'listening';
  const connection = connectionMeta(authError ? 'unauthorized' : connectionState);
  const emptyCopy = EMPTY_COPY[authError ? 'unauthorized' : connectionState] ?? EMPTY_COPY.disconnected;
  const promptCount = messages.filter((message) => message.role === 'user').length;
  const coreState = coreStateFor(connectionState, status, authError);
  const contextState = permissions
    ? permissions.contextEnabled
      ? 'Permitted'
      : 'Blocked'
    : 'Unknown';
  const endpointLabel = endpoint.replace(/^wss?:\/\//, '');

  useEffect(() => {
    const transcript = transcriptRef.current;
    if (transcript) {
      transcript.scrollTop = transcript.scrollHeight;
    }
  }, [messages, thinking]);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = 'auto';
    textarea.style.height = `${Math.min(textarea.scrollHeight, 132)}px`;
  }, [draft]);

  const submit = (event) => {
    event.preventDefault();
    if (sendText(draft)) {
      setDraft('');
      textareaRef.current?.focus();
    }
  };

  const onDraftChange = (event) => {
    setDraft(event.target.value);
    if (localNotice) setLocalNotice(null);
  };

  const onKeyDown = (event) => {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) {
      return;
    }
    event.preventDefault();
    submit(event);
  };

  return (
    <div className="conversation-page">
      <header className="conversation-head">
        <div>
          <div className="eyebrow">
            <span className="eyebrow-line" aria-hidden="true" />
            Conversation channel
          </div>
          <h2>
            Direct line to <em>Carvy.</em>
          </h2>
          <p>
            Streaming text dialogue over the authenticated backend bridge.
            Replies, errors and agent state come from the live WebSocket session.
          </p>
        </div>
        <div className="conversation-head-actions">
          <Badge tone={connection.tone}>{connection.label}</Badge>
          <ActionButton
            onClick={clearConversation}
            disabled={!messages.length || thinking}
            title={
              thinking
                ? 'Wait for the in-flight reply before clearing'
                : messages.length
                  ? 'Clear the local session and backend history'
                  : 'No messages to clear'
            }
          >
            <Trash2 size={15} aria-hidden="true" />
            Clear session
          </ActionButton>
        </div>
      </header>

      <Panel className="conversation-panel">
        <div className="conversation-status-strip">
          <div>
            <span>Bridge</span>
            <strong className={connected ? 'is-live' : 'is-warn'}>
              {connected ? 'Connected' : connection.label}
            </strong>
          </div>
          <div>
            <span>Agent state</span>
            <strong>
              {listening
                ? 'Listening'
                : thinking
                  ? 'Thinking'
                  : status === 'speaking'
                    ? 'Speaking'
                    : 'Standby'}
            </strong>
          </div>
          <div>
            <span>Prompts</span>
            <strong>{promptCount}</strong>
          </div>
          <div>
            <span>Desktop context</span>
            <strong>{contextState}</strong>
          </div>
          <div>
            <span>Browser bridge</span>
            <strong>{extensionConnected ? 'Linked' : 'Not linked'}</strong>
          </div>
        </div>

        {authError ? (
          <div className="conversation-banner tone-error" role="alert">
            <ShieldCheck size={16} aria-hidden="true" />
            <div>
              <strong>Authentication rejected</strong>
              <p>
                Configure matching backend and frontend tokens, then reload. No
                reconnection storm is attempted after a policy rejection.
              </p>
            </div>
          </div>
        ) : !connected ? (
          <div className="conversation-banner tone-warning" role="status">
            <WifiOff size={16} aria-hidden="true" />
            <div>
              <strong>Bridge offline</strong>
              <p>
                Waiting for {endpointLabel}. Start the backend to open the live
                channel; reconnection is automatic.
              </p>
            </div>
          </div>
        ) : null}

        {approvals.length ? (
          <div
            className="conversation-banner tone-warning is-approval"
            role="alert"
          >
            <ShieldCheck size={16} aria-hidden="true" />
            <div>
              <strong>Approval required</strong>
              <p>
                {approvals[0].tool} is waiting for your decision
                {approvals.length > 1
                  ? ` (+${approvals.length - 1} more)`
                  : ''}
                .
              </p>
            </div>
            <ActionButton onClick={() => onNavigate('mission-control')}>
              Review in Mission Control
            </ActionButton>
          </div>
        ) : null}

        <div
          className={`conversation-transcript ${messages.length ? 'has-messages' : ''}`}
          ref={transcriptRef}
        >
          {!messages.length ? (
            <div className="conversation-empty">
              <CarvyCore compact state={coreState} />
              <div className="conversation-empty-copy">
                <span>{emptyCopy.kicker}</span>
                <h3>{emptyCopy.title}</h3>
                <p>{emptyCopy.body}</p>
                <div className="conversation-empty-meta">
                  <span>
                    <Sparkles size={13} aria-hidden="true" />
                    {connected ? 'Live backend session' : 'No simulation'}
                  </span>
                  <span>
                    <CornerDownLeft size={13} aria-hidden="true" />
                    Enter transmits
                  </span>
                </div>
                <ActionButton onClick={() => onNavigate('command-center')}>
                  Return to command center
                  <ArrowUpRight size={15} aria-hidden="true" />
                </ActionButton>
              </div>
            </div>
          ) : (
            messages.map((message) => (
              <MessageBubble key={message.id} message={message} />
            ))
          )}

          {thinking && messages.length ? (
            <div className="conversation-typing" role="status">
              <span className="typing-dots" aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
              Carvy is processing the request.
            </div>
          ) : null}
        </div>

        <form className="conversation-composer" onSubmit={submit}>
          <SectionLabel side={<CircleDashed size={13} />}>
            Message channel
          </SectionLabel>
          <div className={`composer-shell ${connected ? '' : 'is-offline'}`.trim()}>
            <textarea
              ref={textareaRef}
              value={draft}
              onChange={onDraftChange}
              onKeyDown={onKeyDown}
              rows={1}
              maxLength={maxTextChars}
              placeholder={
                connected
                  ? 'Ask Carvy anything, or give an instruction…'
                  : 'Bridge offline — drafts stay local until connected'
              }
              aria-label="Message Carvy"
              disabled={authError}
            />
            <div className="composer-actions">
              <button
                type="button"
                className={`dock-icon-button ${listening ? 'is-recording' : ''}`.trim()}
                aria-label={
                  listening
                    ? 'Stop and send voice recording'
                    : 'Record voice message'
                }
                title={
                  listening
                    ? 'Stop and send voice recording'
                    : 'Record voice message'
                }
                onClick={() => {
                  if (listening) {
                    stopListening(false);
                  } else {
                    startListening();
                  }
                }}
                disabled={!connected || thinking || authError}
              >
                {listening ? (
                  <Square size={14} aria-hidden="true" />
                ) : (
                  <Mic size={17} aria-hidden="true" />
                )}
              </button>
              <ActionButton
                variant="primary"
                type="submit"
                className="composer-send"
                aria-label="Transmit"
                disabled={!connected || !draft.trim() || thinking || listening}
              >
                <Send size={15} aria-hidden="true" />
                <span className="composer-send-label">Transmit</span>
              </ActionButton>
            </div>
          </div>

          {listening ? (
            <div className="voice-capture-bar" role="status">
              <span className="voice-capture-dot" aria-hidden="true" />
              <span>Recording voice… tap send to finish.</span>
              <div className="voice-capture-actions">
                <ActionButton
                  variant="primary"
                  type="button"
                  onClick={() => stopListening(false)}
                >
                  <Square size={13} aria-hidden="true" />
                  Send voice
                </ActionButton>
                <ActionButton type="button" onClick={cancelListening}>
                  <X size={13} aria-hidden="true" />
                  Cancel
                </ActionButton>
              </div>
            </div>
          ) : null}

          {localNotice ? (
            <div className="composer-notice" role="status">
              <AlertTriangle size={13} aria-hidden="true" />
              {localNotice}
            </div>
          ) : null}

          <div className="composer-foot">
            <span>
              {draft.length ? `${draft.length} / ${maxTextChars}` : 'Enter transmits · Shift+Enter adds a line'}
            </span>
            <span>
              {endpointLabel} · {tokenConfigured ? 'token configured' : 'loopback auth'}
            </span>
          </div>
        </form>
      </Panel>
    </div>
  );
}
