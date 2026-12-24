import { useEffect, useRef } from 'react';
import { Sparkles } from 'lucide-react';
import ApprovalPrompt from './ApprovalPrompt';
import Message from './Message';

const QUICK_PROMPTS = [
  'What can you help me with?',
  'Search the latest AI news',
  'List my GitHub repositories',
  'Explain quantum computing simply',
];

export default function ChatWindow({
  messages,
  status,
  onQuickPrompt,
  approvals = [],
  onRespondApproval,
}) {
  const bottomRef = useRef(null);

  const lastMsg = messages[messages.length - 1];
  const showThinkingBubble =
    status === 'thinking' && (!lastMsg || lastMsg.role === 'user');
  const hasApprovals = approvals.length > 0;
  const isIdle = messages.length === 0 && !showThinkingBubble && !hasApprovals;

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, showThinkingBubble, approvals.length]);

  return (
    <div className="chat-scroll">
      {hasApprovals ? (
        <ApprovalPrompt
          approvals={approvals}
          onRespond={onRespondApproval}
        />
      ) : null}
      {isIdle ? (
        <div className="chat-empty">
          <h3>Carvy Neural Interface Ready</h3>
          <p>
            Tap the glowing orb or press the microphone to speak. You can also
            type commands below or use <strong>Ctrl+Space</strong> in overlay mode.
          </p>
          <div className="quick-prompts">
            {QUICK_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                className="quick-chip"
                onClick={() => onQuickPrompt?.(prompt)}
              >
                {prompt}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <>
          {messages.map((msg) => (
            <Message key={msg.id} message={msg} />
          ))}
          {showThinkingBubble && (
            <div className="msg-row assistant">
              <div className="msg-avatar assistant">
                <Sparkles size={14} />
              </div>
              <div className="msg-bubble thinking-bubble">
                <span>Thinking</span>
                <span className="thinking-dots">
                  <span />
                  <span />
                  <span />
                </span>
              </div>
            </div>
          )}
        </>
      )}
      <div ref={bottomRef} />
    </div>
  );
}
