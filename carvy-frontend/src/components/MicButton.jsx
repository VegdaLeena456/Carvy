import { Mic, Square } from 'lucide-react';

export default function MicButton({ isRecording, onToggle }) {
  return (
    <button
      type="button"
      className={`mic-btn ${isRecording ? 'recording' : ''}`}
      onClick={onToggle}
      title={isRecording ? 'Stop recording' : 'Start voice input'}
      aria-label={isRecording ? 'Stop recording' : 'Start voice input'}
    >
      {isRecording && <span className="mic-ring" />}
      {isRecording ? <Square size={17} fill="currentColor" /> : <Mic size={19} />}
    </button>
  );
}
