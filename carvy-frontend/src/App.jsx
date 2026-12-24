import { useCallback, useEffect, useRef, useState } from 'react';
import { Maximize2, Send } from 'lucide-react';
import ApprovalPrompt from './components/ApprovalPrompt';
import VoiceOrb from './components/VoiceOrb';
import StatusBar from './components/StatusBar';
import ChatWindow from './components/ChatWindow';
import MicButton from './components/MicButton';
import SettingsPanel from './components/SettingsPanel';
import { useWebSocket } from './hooks/useWebSocket';

export default function App() {
  const audioLevelRef = useRef(0);
  const bandsRef = useRef([0, 0, 0, 0]);

  const {
    connectionState,
    status,
    setStatus,
    messages,
    sendText,
    sendAudio,
    clearMessages,
    stopAudioPlayback,
    cancelActiveTurn,
    permissions,
    updatePermissions,
    runtime,
    updateRuntime,
    contextPreview,
    requestContextPreview,
    approvals,
    respondToApproval,
  } = useWebSocket({ audioLevelRef, bandsRef });

  const [inputText, setInputText] = useState('');
  const [isRecording, setIsRecording] = useState(false);
  // Default to compact Orb-only mode; ChatWindow is shown only when expanded
  const [compactMode, setCompactMode] = useState(true);
  // Compact mode uses one box: show the conversation, or click it to compose
  // the next message (which hides the previous answer).
  const [compactComposing, setCompactComposing] = useState(true);
  const [showSettings, setShowSettings] = useState(false);

  const mediaRecorderRef = useRef(null);
  const streamRef = useRef(null);
  const micCtxRef = useRef(null);
  const micRafRef = useRef(null);
  const chunksRef = useRef([]);
  const inputRef = useRef(null);
  const streamBoxRef = useRef(null);

  const dragStateRef = useRef({
    active: false,
    moved: false,
    startX: 0,
    startY: 0,
  });

  const isElectronOverlay = typeof window !== 'undefined' && Boolean(window.carvyOverlay);

  useEffect(() => {
    window.carvyOverlay?.setMode?.(compactMode);
  }, [compactMode]);

  const handleShellPointerDown = (e) => {
    if (!isElectronOverlay) return;
    if (e.button !== 0) return;
    if (e.target.closest('button, input, textarea, a, select, label, .drag-region, .compact-side')) return;

    dragStateRef.current = {
      active: true,
      moved: false,
      startX: e.screenX,
      startY: e.screenY,
    };

    window.carvyOverlay.startDrag?.();

    const onMove = (moveEvt) => {
      if (!dragStateRef.current.active) return;
      if (
        Math.abs(moveEvt.screenX - dragStateRef.current.startX) > 4 ||
        Math.abs(moveEvt.screenY - dragStateRef.current.startY) > 4
      ) {
        dragStateRef.current.moved = true;
      }
    };

    const onUp = () => {
      if (!dragStateRef.current.active) return;
      dragStateRef.current.active = false;
      window.carvyOverlay.endDrag?.();
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      window.removeEventListener('blur', onUp);
    };

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
    window.addEventListener('blur', onUp);
  };

  const stopMicAnalyser = useCallback(() => {
    if (micRafRef.current) {
      cancelAnimationFrame(micRafRef.current);
      micRafRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (micCtxRef.current) {
      micCtxRef.current.close().catch(() => {});
      micCtxRef.current = null;
    }
    audioLevelRef.current = 0;
    bandsRef.current = [0, 0, 0, 0];
  }, []);

  const stopRecording = useCallback(() => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop();
    }
    setIsRecording(false);
    stopMicAnalyser();
  }, [stopMicAnalyser]);

  const stopAll = useCallback(() => {
    if (isRecording) {
      // Cancel recording without sending if user hits Esc
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        mediaRecorderRef.current.onstop = null;
        mediaRecorderRef.current.stop();
      }
      setIsRecording(false);
      stopMicAnalyser();
    }
    cancelActiveTurn();
    setStatus('idle');
  }, [isRecording, stopMicAnalyser, cancelActiveTurn, setStatus]);

  const startRecording = useCallback(async () => {
    try {
      stopAudioPlayback();
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      streamRef.current = stream;

      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioContextClass();
      micCtxRef.current = ctx;

      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 128;
      analyser.smoothingTimeConstant = 0.72;
      source.connect(analyser);

      const dataArray = new Uint8Array(analyser.frequencyBinCount);
      const pump = () => {
        analyser.getByteFrequencyData(dataArray);
        let sum = 0;
        for (let i = 0; i < dataArray.length; i++) sum += dataArray[i];
        const avg = sum / (dataArray.length * 255);
        audioLevelRef.current = Math.min(1, avg * 2.8);

        const slice = Math.floor(dataArray.length / 4);
        bandsRef.current = [0, 1, 2, 3].map((b) => {
          let bSum = 0;
          for (let j = b * slice; j < (b + 1) * slice; j++) {
            bSum += dataArray[j];
          }
          return Math.min(1, (bSum / (slice * 255)) * 3.0);
        });

        micRafRef.current = requestAnimationFrame(pump);
      };
      pump();

      const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : 'audio/webm';
      const recorder = new MediaRecorder(stream, { mimeType });
      mediaRecorderRef.current = recorder;
      chunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) chunksRef.current.push(e.data);
      };

      recorder.onstop = () => {
        const blob = new Blob(chunksRef.current, { type: mimeType });
        if (blob.size === 0) {
          setStatus('idle');
          return;
        }
        const reader = new FileReader();
        reader.onloadend = () => {
          const result = reader.result;
          if (typeof result === 'string') {
            const base64 = result.split(',')[1];
            if (base64) {
              setCompactComposing(false);
              sendAudio(base64, mimeType);
              return;
            }
          }
          setStatus('idle');
        };
        reader.onerror = () => {
          setStatus('idle');
        };
        reader.readAsDataURL(blob);
      };

      recorder.start(250);
      setIsRecording(true);
      setStatus('listening');
    } catch (err) {
      console.warn('Microphone access denied or unavailable:', err);
      setIsRecording(false);
      stopMicAnalyser();
      setStatus('idle');
      inputRef.current?.focus();
    }
  }, [sendAudio, setStatus, stopAudioPlayback, stopMicAnalyser]);

  const toggleRecording = useCallback(() => {
    if (isRecording) {
      stopRecording();
    } else if (status === 'speaking' || status === 'thinking') {
      stopAll();
    } else {
      startRecording();
    }
  }, [isRecording, status, startRecording, stopRecording, stopAll]);

  const handleOrbClick = useCallback(() => {
    if (dragStateRef.current.moved) {
      dragStateRef.current.moved = false;
      return;
    }
    toggleRecording();
  }, [toggleRecording]);

  useEffect(() => {
    const globalHotkeys = new Set(window.carvyOverlay?.getRegisteredHotkeys?.() || []);

    const handleKeyDown = (e) => {
      const isCtrlSpace = (e.ctrlKey || e.metaKey) && e.code === 'Space';
      const isAltJ = e.altKey && e.key.toLowerCase() === 'j';

      if (isCtrlSpace) {
        if (globalHotkeys.has('CommandOrControl+Space')) return;
        e.preventDefault();
        toggleRecording();
      } else if (isAltJ) {
        if (globalHotkeys.has('Alt+J')) return;
        e.preventDefault();
        toggleRecording();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        setShowSettings(false);
        stopAll();
      }
    };
    window.addEventListener('keydown', handleKeyDown);

    let cleanupOverlay = null;
    if (window.carvyOverlay?.onActivate) {
      cleanupOverlay = window.carvyOverlay.onActivate(() => {
        inputRef.current?.focus();
      });
    }

    let cleanupToggleVoice = null;
    if (window.carvyOverlay?.onToggleVoice) {
      cleanupToggleVoice = window.carvyOverlay.onToggleVoice(() => {
        toggleRecording();
      });
    }

    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      cleanupOverlay?.();
      cleanupToggleVoice?.();
    };
  }, [toggleRecording, stopAll]);

  useEffect(() => {
    return () => {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        mediaRecorderRef.current.onstop = null;
        mediaRecorderRef.current.stop();
      }
      stopMicAnalyser();
      window.carvyOverlay?.endDrag?.();
    };
  }, [stopMicAnalyser]);

  const lastMessage = messages[messages.length - 1];
  const lastUserMsg = [...messages].reverse().find((m) => m.role === 'user');
  const lastAssistantMsg = [...messages].reverse().find((m) => m.role === 'assistant');

  const orbCaptionTitle =
    approvals.length
      ? 'Approval required'
      : status === 'listening'
        ? 'Listening...'
        : status === 'thinking'
          ? 'Thinking...'
          : status === 'speaking'
            ? 'Speaking...'
            : 'Tap orb or press Ctrl+Space';

  // Compact mode shows the latest exchange beside the orb: the user's line
  // first, then Carvy's streaming/final answer.
  const awaitingAnswer = status === 'thinking' && lastMessage?.role === 'user';
  const compactLines = [];
  if (compactMode && lastUserMsg) {
    compactLines.push({ role: 'user', text: `You: "${lastUserMsg.content}"` });
  }
  if (compactMode && !awaitingAnswer && lastAssistantMsg?.content) {
    compactLines.push({ role: 'assistant', text: lastAssistantMsg.content });
  }
  const streamText = compactLines.map((line) => line.text).join('\n');
  const isStreaming =
    Boolean(lastAssistantMsg?.streaming) || status === 'listening' || status === 'thinking';
  // One box only: the latest exchange stays visible after Carvy answers.
  // Clicking the box switches it to an input (hiding the old answer) so the
  // user can write the next message; submitting shows the new "You:" line,
  // then the new answer streams in as usual.
  const showCompactConversation =
    compactMode && compactLines.length > 0 && !compactComposing;

  useEffect(() => {
    if (streamBoxRef.current) {
      streamBoxRef.current.scrollTop = streamBoxRef.current.scrollHeight;
    }
  }, [streamText, showCompactConversation, isStreaming]);

  const beginCompactCompose = () => {
    setCompactComposing(true);
    requestAnimationFrame(() => inputRef.current?.focus());
  };

  const cancelCompactComposeIfEmpty = () => {
    if (!inputText.trim() && compactLines.length > 0) {
      setCompactComposing(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!inputText.trim()) return;
    if (isRecording) {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        mediaRecorderRef.current.onstop = null;
        mediaRecorderRef.current.stop();
      }
      setIsRecording(false);
      stopMicAnalyser();
    }
    sendText(inputText);
    setInputText('');
    setCompactComposing(false);
  };

  const handleClearChat = useCallback(() => {
    if (isRecording) {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        mediaRecorderRef.current.onstop = null;
        mediaRecorderRef.current.stop();
      }
      setIsRecording(false);
      stopMicAnalyser();
    }
    clearMessages();
    setCompactComposing(true);
  }, [isRecording, stopMicAnalyser, clearMessages]);

  return (
    <div className={`app-backdrop ${isElectronOverlay ? 'overlay-transparent' : ''}`}>
      <div
        className={`hud-shell ${compactMode ? 'compact-mode' : ''}`}
        onPointerDown={handleShellPointerDown}
      >
        {!compactMode && (
          <StatusBar
            status={status}
            connectionState={connectionState}
            runtime={runtime}
            compactMode={compactMode}
            showSettings={showSettings}
            onToggleSettings={() => setShowSettings((prev) => !prev)}
            onToggleCompact={() => {
              setShowSettings(false);
              setCompactMode((prev) => !prev);
            }}
            onClearChat={handleClearChat}
          />
        )}

        <main className="hud-body">
          <section className="orb-stage">
            <div className="orb-anchor">
              {compactMode && (
                <button
                  type="button"
                  className="icon-btn compact-expand-btn no-drag"
                  onClick={() => setCompactMode(false)}
                  title="Expand Chat HUD"
                  aria-label="Expand Chat HUD"
                >
                  <Maximize2 size={14} />
                </button>
              )}
              <VoiceOrb
                status={status}
                audioLevelRef={audioLevelRef}
                bandsRef={bandsRef}
                onClick={handleOrbClick}
                size={compactMode ? 195 : 210}
              />
            </div>

            {compactMode ? (
              <div
                className={`compact-side no-drag ${approvals.length ? 'has-approval' : ''}`.trim()}
              >
                {approvals.length ? (
                  <ApprovalPrompt
                    approvals={approvals}
                    onRespond={respondToApproval}
                    compact
                  />
                ) : null}
                {showCompactConversation ? (
                  <div
                    ref={streamBoxRef}
                    className="orb-stream-box compact-stream-box compact-clickable"
                    onClick={beginCompactCompose}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        beginCompactCompose();
                      }
                    }}
                    role="button"
                    tabIndex={0}
                    title="Click to write your next message"
                  >
                    {compactLines.map((line, index) => (
                      <div
                        key={`${line.role}-${index}`}
                        className={`compact-stream-line ${
                          line.role === 'user' ? 'compact-user-line' : ''
                        }`}
                      >
                        {line.text}
                      </div>
                    ))}
                    {isStreaming && <span className="typing-cursor" />}
                    {!isStreaming && (
                      <div className="compact-reply-hint">Click to reply</div>
                    )}
                  </div>
                ) : (
                  <form className="compact-input-form no-drag" onSubmit={handleSubmit}>
                    <div className="compact-compose-row">
                      <span className="compact-compose-label">You:</span>
                      <input
                        ref={inputRef}
                        id="carvy-compact-input"
                        name="compactPrompt"
                        type="text"
                        className="compact-text-input"
                        placeholder={
                          isRecording
                            ? 'Listening... or type here'
                            : 'Type & press Enter...'
                        }
                        value={inputText}
                        onChange={(e) => setInputText(e.target.value)}
                        onBlur={cancelCompactComposeIfEmpty}
                      />
                    </div>
                  </form>
                )}
              </div>
            ) : (
              <div className="orb-caption">
                <div className="orb-caption-title">{orbCaptionTitle}</div>
              </div>
            )}
          </section>

          {!compactMode && (
            <section className="chat-panel">
              {showSettings ? (
                <SettingsPanel
                  permissions={permissions}
                  onUpdatePermissions={updatePermissions}
                  runtime={runtime}
                  onUpdateRuntime={updateRuntime}
                  contextPreview={contextPreview}
                  onRequestPreview={requestContextPreview}
                  onClose={() => setShowSettings(false)}
                />
              ) : (
                <ChatWindow
                  messages={messages}
                  status={status}
                  onQuickPrompt={sendText}
                  approvals={approvals}
                  onRespondApproval={respondToApproval}
                />
              )}
            </section>
          )}
        </main>

        {!compactMode && (
          <form className="input-dock no-drag" onSubmit={handleSubmit}>
            <MicButton isRecording={isRecording} onToggle={toggleRecording} />

            <div className="text-input-wrap">
              <input
                ref={inputRef}
                id="carvy-chat-input"
                name="chatPrompt"
                type="text"
                className="text-input"
                placeholder={
                  isRecording
                    ? 'Listening... click mic or orb to send'
                    : 'Ask Carvy anything...'
                }
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
              />
              <button
                type="submit"
                className="send-btn"
                disabled={!inputText.trim()}
                title="Send message"
              >
                <Send size={15} />
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
