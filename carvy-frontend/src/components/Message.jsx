import { Sparkles, User } from 'lucide-react';

export default function Message({ message }) {
  const isUser = message.role === 'user';

  return (
    <div className={`msg-row ${isUser ? 'user' : 'assistant'}`}>
      <div className={`msg-avatar ${isUser ? 'user' : 'assistant'}`}>
        {isUser ? <User size={14} /> : <Sparkles size={14} />}
      </div>

      <div className={`msg-bubble ${message.isError ? 'error' : ''}`}>
        <div>
          {message.content}
          {message.streaming && <span className="typing-cursor" />}
        </div>
        {message.timestamp && (
          <div className="msg-meta">{message.timestamp}</div>
        )}
      </div>
    </div>
  );
}
