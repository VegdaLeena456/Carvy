import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowUp,
  ArrowUpRight,
  Check,
  Info,
  Mic,
  Square,
  WifiOff,
  X,
} from 'lucide-react';
import { useCarvyBridge } from '../hooks/CarvyBridgeContext';
import FlatVoiceWave from './FlatVoiceWave';

const ROUTE_COMMANDS = {
  '/command': 'command-center',
  '/home': 'command-center',
  '/conversation': 'conversation',
  '/chat': 'conversation',
  '/mini': 'mini',
  '/brain': 'agent-brain',
  '/mission': 'mission-control',
  '/missions': 'mission-control',
  '/workspace': 'agent-workspace',
  '/activity': 'activity-logs',
  '/logs': 'activity-logs',
  '/memory': 'memory',
  '/integrations': 'integrations',
  '/tools': 'integrations',
  '/voice': 'voice-studio',
  '/files': 'files',
  '/security': 'security',
  '/permissions': 'security',
  '/settings': 'settings',
};

const HELP_TEXT =
  'Ask Carvy anything, click the mic/wave to speak, or type /command (/mission, /brain, /conversation, /activity, /mini, /clear).';

const FEEDBACK_ICONS = {
  info: Info,
  ok: Check,
  warning: WifiOff,
  error: AlertTriangle,
};

export default function CommandDock({ onNavigate, onCoreState }) {
  const {
    connectionState,
    status,
    voiceState,
    authError,
    localNotice,
    messages,
    sendText,
    startListening,
    stopListening,
    cancelListening,
    setLocalNotice,
    audioLevelRef,
    bandsRef,
  } = useCarvyBridge();

  const [value, setValue] = useState('');
  const [feedback, setFeedback] = useState(null);
  const inputRef = useRef(null);

  const connected = connectionState === 'connected';
  const listening = voiceState === 'listening';
  const thinking = status === 'thinking';
  const speaking = status === 'speaking';

  const waveStatus =
    authError || connectionState === 'unauthorized'
      ? 'error'
      : listening
        ? 'listening'
        : thinking
          ? 'thinking'
          : speaking
            ? 'speaking'
            : 'idle';

  const setCore = (state) => onCoreState?.(state);

  useEffect(() => {
    if (!listening) return undefined;
    const onKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        cancelListening();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [cancelListening, listening]);

  const toggleMic = () => {
    if (!connected || (thinking && !listening)) return;
    if (listening) {
      stopListening(false);
    } else {
      setFeedback(null);
      startListening();
    }
  };

  const submit = (event) => {
    event.preventDefault();
    const command = value.trim();

    if (!command) {
      inputRef.current?.focus();
      return;
    }

    if (command.startsWith('/')) {
      const name = command.split(/\s+/)[0].toLowerCase();

      if (name === '/help') {
        setFeedback({ tone: 'info', title: 'Command help', text: HELP_TEXT });
        setCore('standby');
        return;
      }

      if (name === '/clear') {
        setValue('');
        setLocalNotice?.(null);
        setFeedback(null);
        setCore('standby');
        inputRef.current?.focus();
        return;
      }

      const pageId = ROUTE_COMMANDS[name];

      if (pageId) {
        setValue('');
        setFeedback(null);
        setCore('standby');
        onNavigate(pageId);
        return;
      }

      setFeedback({
        tone: 'error',
        title: 'Unknown route command',
        text: `${name} is not a known route. Type /help for available commands.`,
      });
      setCore('error');
      return;
    }

    if (!connected) {
      setFeedback({
        tone: 'warning',
        title: 'Bridge offline',
        text: 'Start carvy_backend on ws://localhost:8001/ws to send prompts.',
      });
      setCore('warning');
      return;
    }

    if (sendText(command)) {
      setValue('');
      setFeedback({
        tone: 'info',
        title: 'Sent to Carvy',
        text: 'Streaming live response.',
        actionLabel: 'Open chat',
        actionPage: 'conversation',
      });
      setCore('thinking');
      inputRef.current?.focus();
    }
  };

  const handleChange = (event) => {
    setValue(event.target.value);
    if (feedback) setFeedback(null);
    if (localNotice) setLocalNotice(null);
    setCore('standby');
  };

  const latestAssistant = [...messages]
    .reverse()
    .find((msg) => msg.role === 'assistant' && msg.content);

  const activeFeedback = localNotice
    ? { tone: 'warning', title: 'Voice / bridge notice', text: localNotice }
    : feedback;

  const FeedbackIcon = activeFeedback
    ? FEEDBACK_ICONS[activeFeedback.tone] ?? Info
    : Info;

  const statusText = authError
    ? 'Auth rejected'
    : listening
      ? 'Listening…'
      : thinking
        ? 'Thinking…'
        : speaking
          ? 'Speaking…'
          : connected
            ? 'Live'
            : connectionState === 'connecting'
              ? 'Connecting'
              : 'Offline';

  return (
    <div className="dock-cluster">
      {activeFeedback ? (
        <div
          className={`dock-feedback dock-toast tone-${activeFeedback.tone}`}
          role={activeFeedback.tone === 'error' ? 'alert' : 'status'}
        >
          <FeedbackIcon size={15} aria-hidden="true" />
          <div className="dock-toast-copy">
            <strong>{activeFeedback.title}</strong>
            <p>
              {activeFeedback.actionPage && latestAssistant
                ? latestAssistant.content.slice(0, 120) +
                  (latestAssistant.content.length > 120 ? '…' : '')
                : activeFeedback.text}
            </p>
          </div>
          {activeFeedback.actionPage ? (
            <button
              type="button"
              className="dock-feedback-link"
              onClick={() => onNavigate(activeFeedback.actionPage)}
            >
              {activeFeedback.actionLabel}
              <ArrowUpRight size={13} aria-hidden="true" />
            </button>
          ) : null}
          <button
            type="button"
            className="dock-toast-close"
            aria-label="Dismiss notice"
            onClick={() => {
              setFeedback(null);
              setLocalNotice?.(null);
            }}
          >
            <X size={13} aria-hidden="true" />
          </button>
        </div>
      ) : null}

      <div className="dock-center-bar">
        <div className="dock-wave-beside">
          <FlatVoiceWave
            status={waveStatus}
            audioLevelRef={audioLevelRef}
            bandsRef={bandsRef}
            width={116}
            height={38}
            onClick={toggleMic}
            disabled={!connected || (thinking && !listening)}
            title={
              !connected
                ? 'Bridge offline'
                : listening
                  ? 'Listening — click to send voice'
                  : 'Click to speak to Carvy'
            }
          />
          <span
            className={`dock-status-pill is-${waveStatus} ${connected ? 'is-connected' : 'is-disconnected'}`.trim()}
          >
            <i aria-hidden="true" />
            {statusText}
          </span>
        </div>

        <form
          className={`dock-mini-pill ${listening ? 'is-listening' : ''}`.trim()}
          onSubmit={submit}
        >
          <input
            ref={inputRef}
            value={value}
            onChange={handleChange}
            placeholder={
              listening
                ? 'Listening… press Esc to cancel'
                : connected
                  ? 'Ask Carvy anything…'
                  : 'Bridge offline — type /command'
            }
            aria-label="Talk to Carvy or enter command"
            autoComplete="off"
            spellCheck="false"
          />

          <button
            type="button"
            className={`dock-mic-btn ${listening ? 'is-listening' : ''}`.trim()}
            onClick={toggleMic}
            disabled={!connected || (thinking && !listening)}
            aria-label={
              !connected
                ? 'Voice input unavailable while bridge is offline'
                : listening
                  ? 'Stop listening and send voice'
                  : 'Speak to Carvy'
            }
            title={
              !connected
                ? 'Bridge offline'
                : listening
                  ? 'Stop listening'
                  : 'Speak to Carvy'
            }
          >
            {listening ? <Square size={15} aria-hidden="true" /> : <Mic size={17} aria-hidden="true" />}
          </button>

          <button
            type="submit"
            className="dock-arrow-submit"
            aria-label="Submit message"
            title="Submit"
            disabled={(thinking && !value.trim().startsWith('/')) || !value.trim()}
          >
            <ArrowUp size={18} strokeWidth={2.4} aria-hidden="true" />
          </button>
        </form>
      </div>
    </div>
  );
}
