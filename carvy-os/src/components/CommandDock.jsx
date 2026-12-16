import { useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Info,
  Mic,
  Send,
  Terminal,
  WifiOff,
} from 'lucide-react';
import { NAV_PAGES } from '../data/navigation';
import { ActionButton } from './ui';

const ROUTE_COMMANDS = {
  '/command': 'command-center',
  '/home': 'command-center',
  '/conversation': 'conversation',
  '/chat': 'conversation',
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

const HINT_COMMANDS = [
  '/conversation',
  '/mission',
  '/brain',
  '/memory',
  '/security',
];

const HELP_TEXT =
  'Route commands: /command, /conversation, /brain, /mission, /workspace, /activity, /memory, /integrations, /voice, /files, /security, /settings. Use /clear to reset this dock.';

const FEEDBACK_ICONS = {
  info: Info,
  ok: Check,
  warning: WifiOff,
  error: AlertTriangle,
};

function pageLabel(pageId) {
  return NAV_PAGES.find((page) => page.id === pageId)?.label ?? 'module';
}

export default function CommandDock({ onNavigate, onCoreState }) {
  const [value, setValue] = useState('');
  const [feedback, setFeedback] = useState(null);
  const inputRef = useRef(null);

  const setCore = (state) => onCoreState?.(state);

  const submit = (event) => {
    event.preventDefault();
    const command = value.trim();

    if (!command) {
      setFeedback({
        tone: 'warning',
        title: 'No command entered',
        text: 'Type a local route command such as /brain, or try /help.',
      });
      setCore('warning');
      inputRef.current?.focus();
      return;
    }

    if (command.startsWith('/')) {
      const name = command.split(/\s+/)[0].toLowerCase();

      if (name === '/help') {
        setFeedback({ tone: 'info', title: 'Local command help', text: HELP_TEXT });
        setCore('standby');
        return;
      }

      if (name === '/clear') {
        setValue('');
        setFeedback({
          tone: 'ok',
          title: 'Command dock cleared',
          text: 'Local input and feedback were reset. No backend request was made.',
        });
        setCore('standby');
        inputRef.current?.focus();
        return;
      }

      const pageId = ROUTE_COMMANDS[name];

      if (pageId) {
        setValue('');
        setFeedback({
          tone: 'ok',
          title: 'Local route accepted',
          text: `Opening ${pageLabel(pageId)}. This navigation runs in the browser only.`,
        });
        setCore('standby');
        onNavigate(pageId);
        return;
      }

      setFeedback({
        tone: 'error',
        title: 'Unknown local command',
        text: `${name} is not a known route. Type /help to inspect the local command list.`,
      });
      setCore('error');
      return;
    }

    setFeedback({
      tone: 'warning',
      title: 'Command dock is local only',
      text: 'This dock does not relay prompts. Use AI Conversation for the live backend channel; no agent request was sent.',
    });
    setCore('warning');
  };

  const handleChange = (event) => {
    setValue(event.target.value);
    if (feedback) setFeedback(null);
    setCore('standby');
  };

  const FeedbackIcon = feedback ? FEEDBACK_ICONS[feedback.tone] ?? Info : Info;

  return (
    <form className="command-dock" onSubmit={submit}>
      <div className="dock-head">
        <span className="dock-label">
          <Terminal size={13} aria-hidden="true" />
          Carvy command
        </span>
        <span className="dock-mode">
          <span className="dock-mode-led" aria-hidden="true" />
          Local mode
        </span>
      </div>

      <div className="dock-input-row">
        <span className="dock-prompt" aria-hidden="true">
          &gt;
        </span>
        <input
          ref={inputRef}
          value={value}
          onChange={handleChange}
          placeholder="Ask Carvy or type /command"
          aria-label="Carvy command input"
          aria-describedby="dock-hint"
          autoComplete="off"
          spellCheck="false"
        />
        <button
          type="button"
          className="dock-icon-button"
          aria-label="Voice input unavailable until the backend bridge is connected"
          title="Voice input unavailable until the backend bridge is connected"
          disabled
        >
          <Mic size={17} aria-hidden="true" />
        </button>
        <ActionButton
          variant="primary"
          type="submit"
          className="dock-send"
          aria-label="Run command"
        >
          <Send size={15} aria-hidden="true" />
          <span className="dock-send-label">Run</span>
        </ActionButton>
      </div>

      <div className="dock-hints" id="dock-hint">
        <span>Try</span>
        {HINT_COMMANDS.map((command) => (
          <button
            key={command}
            type="button"
            className="dock-hint"
            onClick={() => {
              setValue(`${command} `);
              setFeedback(null);
              setCore('standby');
              inputRef.current?.focus();
            }}
          >
            {command}
          </button>
        ))}
        <button
          type="button"
          className="dock-hint"
          onClick={() => {
            setValue('/help');
            setFeedback(null);
            setCore('standby');
            inputRef.current?.focus();
          }}
        >
          /help
        </button>
      </div>

      {feedback ? (
        <div
          className={`dock-feedback tone-${feedback.tone}`}
          role={feedback.tone === 'error' ? 'alert' : 'status'}
        >
          <FeedbackIcon size={15} aria-hidden="true" />
          <div>
            <strong>{feedback.title}</strong>
            <p>{feedback.text}</p>
          </div>
        </div>
      ) : null}
    </form>
  );
}
