import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ExternalLink,
  Mic,
  Send,
  ShieldCheck,
  Square,
  Trash2,
  WifiOff,
  X,
} from 'lucide-react';
import { useCarvyBridge } from '../hooks/CarvyBridgeContext';
import VoiceOrb from './VoiceOrb';
import { ActionButton, Badge } from './ui';

function orbState({ authError, connectionState, status, voiceState }) {
  if (authError || connectionState === 'unauthorized') return 'error';
  if (connectionState !== 'connected') return 'idle';
  if (voiceState === 'listening') return 'listening';
  if (status === 'thinking') return 'thinking';
  if (status === 'speaking') return 'speaking';
  return 'idle';
}

function statusCopy({ authError, connectionState, status, voiceState }) {
  if (authError) return 'Authentication failed';
  if (connectionState === 'connecting') return 'Connecting…';
  if (connectionState !== 'connected') return 'Bridge offline';
  if (voiceState === 'listening') return 'Listening… speak now';
  if (status === 'thinking') return 'Thinking…';
  if (status === 'speaking') return 'Speaking…';
  return 'Standby';
}

export default function CarvyMini({ onNavigate }) {
  const {
    connectionState,
    status,
    voiceState,
    messages,
    extensionConnected,
    authError,
    localNotice,
    approvals,
    sendText,
    startListening,
    stopListening,
    cancelListening,
    clearConversation,
    setLocalNotice,
    audioLevelRef,
    bandsRef,
    sessionId,
    maxTextChars,
  } = useCarvyBridge();
  const [draft, setDraft] = useState('');
  const transcriptRef = useRef(null);
  const inputRef = useRef(null);

  const connected = connectionState === 'connected';
  const listening = voiceState === 'listening';
  const thinking = status === 'thinking';
  const orb = orbState({ authError, connectionState, status, voiceState });
  const statusLabel = statusCopy({ authError, connectionState, status, voiceState });

  useEffect(() => {
    const transcript = transcriptRef.current;
    if (transcript) transcript.scrollTop = transcript.scrollHeight;
  }, [messages, thinking, status]);

  useEffect(() => {
    const onKeyDown = (event) => {
      if (event.key === 'Escape' && listening) {
        event.preventDefault();
        cancelListening();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [cancelListening, listening]);

  const toggleListening = () => {
    if (listening) {
      stopListening(false);
    } else {
      startListening();
    }
  };

  const openMain = () => {
    if (window.opener && !window.opener.closed) {
      try {
        window.opener.focus();
        window.close();
        return;
      } catch {
        // Fall back to navigating this window.
      }
    }
    onNavigate('command-center');
  };

  const submit = (event) => {
    event.preventDefault();
    if (sendText(draft)) {
      setDraft('');
      inputRef.current?.focus();
    }
  };

  const onDraftChange = (event) => {
    setDraft(event.target.value);
    if (localNotice) setLocalNotice(null);
  };

  return (
    <div className="mini-shell">
      <div className="ambient-layer" aria-hidden="true">
        <span className="ambient-glow glow-one" />
        <span className="ambient-glow glow-two" />
        <span className="ambient-grid" />
        <span className="ambient-scan" />
      </div>

      <header className="mini-head">
        <div className="mini-brand">
          <span className="brand-mark" aria-hidden="true">
            <span className="brand-mark-core" />
          </span>
          <div>
            <strong>CARVY MINI</strong>
            <small>
              <span
                className={`mini-led ${connected ? 'is-live' : ''}`.trim()}
                aria-hidden="true"
              />
              {statusLabel}
            </small>
          </div>
        </div>
        <button
          type="button"
          className="mini-open-os"
          onClick={openMain}
          title="Open full Carvy OS"
        >
          <ExternalLink size={14} aria-hidden="true" />
          <span>Carvy OS</span>
        </button>
      </header>

      <section className="mini-stage" aria-label="Carvy voice interface">
        <div className="mini-orb-wrap">
          <VoiceOrb
            status={orb}
            size={214}
            audioLevelRef={audioLevelRef}
            bandsRef={bandsRef}
            onClick={toggleListening}
          />
        </div>

        <div className="mini-status">
          <Badge tone={connected ? 'cyan' : 'amber'}>
            {connected ? 'Live session' : connectionState === 'connecting' ? 'Connecting' : 'Offline'}
          </Badge>
          {listening ? (
            <div className="mini-listen-controls">
              <button
                type="button"
                className="mini-voice-button is-primary"
                onClick={() => stopListening(false)}
              >
                <Square size={14} aria-hidden="true" />
                Send voice
              </button>
              <button
                type="button"
                className="mini-voice-button"
                onClick={cancelListening}
              >
                <X size={14} aria-hidden="true" />
                Cancel
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="mini-voice-button"
              onClick={toggleListening}
              disabled={!connected || thinking}
            >
              <Mic size={14} aria-hidden="true" />
              {thinking ? 'Waiting for reply' : 'Tap orb or press to speak'}
            </button>
          )}
        </div>
      </section>

      {authError ? (
        <div className="mini-banner is-error" role="alert">
          <ShieldCheck size={15} aria-hidden="true" />
          <span>Authentication rejected. Match the frontend and backend tokens.</span>
        </div>
      ) : !connected ? (
        <div className="mini-banner" role="status">
          <WifiOff size={15} aria-hidden="true" />
          <span>Bridge offline. Reconnecting automatically; no simulated replies.</span>
        </div>
      ) : null}

      {approvals.length ? (
        <div className="mini-banner is-approval" role="alert">
          <ShieldCheck size={15} aria-hidden="true" />
          <span>
            {approvals.length === 1
              ? `${approvals[0].tool} needs your approval.`
              : `${approvals.length} tools need your approval.`}
          </span>
          <button
            type="button"
            className="mini-banner-action"
            onClick={() => onNavigate('mission-control')}
          >
            Review
          </button>
        </div>
      ) : null}

      <section className="mini-transcript" ref={transcriptRef} aria-live="polite">
        {!messages.length ? (
          <div className="mini-empty">
            <strong>Shared conversation</strong>
            <p>
              Tap the orb to talk or type below. Carvy OS and Carvy Mini stay in
              the same live session on this device.
            </p>
          </div>
        ) : (
          messages.slice(-12).map((message) => (
            <article
              key={message.id}
              className={`mini-message is-${message.role}`}
            >
              <span className="mini-message-role">
                {message.role === 'error'
                  ? 'Bridge fault'
                  : message.role === 'assistant'
                    ? 'Carvy'
                    : 'You'}
              </span>
              <p>
                {message.content}
                {message.streaming ? <span className="message-caret" aria-hidden="true" /> : null}
              </p>
            </article>
          ))
        )}
        {thinking ? (
          <div className="mini-thinking" role="status">
            <span className="typing-dots" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            Carvy is working…
          </div>
        ) : null}
      </section>

      {localNotice ? (
        <div className="mini-banner is-warn" role="status">
          <AlertTriangle size={14} aria-hidden="true" />
          <span>{localNotice}</span>
        </div>
      ) : null}

      <form className="mini-composer" onSubmit={submit}>
        <textarea
          ref={inputRef}
          value={draft}
          onChange={onDraftChange}
          rows={1}
          maxLength={maxTextChars}
          placeholder={connected ? 'Message Carvy…' : 'Bridge offline'}
          aria-label="Message Carvy Mini"
          disabled={authError}
          onKeyDown={(event) => {
            if (
              event.key === 'Enter' &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault();
              submit(event);
            }
          }}
        />
        <button
          type="button"
          className="mini-composer-icon"
          onClick={toggleListening}
          disabled={!connected || thinking}
          aria-label={listening ? 'Stop voice capture' : 'Start voice capture'}
          title={listening ? 'Stop voice capture' : 'Start voice capture'}
        >
          <Mic size={17} aria-hidden="true" />
        </button>
        <ActionButton
          variant="primary"
          type="submit"
          className="mini-send"
          aria-label="Send message"
          disabled={!connected || thinking || listening || !draft.trim()}
        >
          <Send size={15} aria-hidden="true" />
        </ActionButton>
      </form>

      <footer className="mini-foot">
        <span>
          {extensionConnected ? 'Browser linked' : 'Browser not linked'} · Session{' '}
          {sessionId ? sessionId.slice(0, 8) : '—'}
        </span>
        <button
          type="button"
          className="mini-clear"
          onClick={clearConversation}
          disabled={!messages.length || thinking}
        >
          <Trash2 size={13} aria-hidden="true" />
          New session
        </button>
      </footer>
    </div>
  );
}
