import { useCallback, useEffect, useRef, useState } from 'react';

const WS_URL = import.meta.env.VITE_WS_URL || 'ws://localhost:8001/ws';
const SESSION_STORAGE_KEY = 'carvy_session_id';
const DEFAULT_SHARED_SESSION_ID =
  (import.meta.env.VITE_CARVY_SESSION_ID || '').trim() || 'carvy-desktop-shared';
const SESSION_ID_RE = /^[A-Za-z0-9_-]{8,64}$/;

function getSessionId() {
  try {
    const existing = (localStorage.getItem(SESSION_STORAGE_KEY) || '').trim();
    if (SESSION_ID_RE.test(existing)) return existing;
    const safe = SESSION_ID_RE.test(DEFAULT_SHARED_SESSION_ID)
      ? DEFAULT_SHARED_SESSION_ID
      : 'carvy-desktop-shared';
    localStorage.setItem(SESSION_STORAGE_KEY, safe);
    return safe;
  } catch {
    return DEFAULT_SHARED_SESSION_ID;
  }
}

function getAuthToken() {
  try {
    return (
      import.meta.env.VITE_CARVY_AUTH_TOKEN ||
      localStorage.getItem('carvy_auth_token') ||
      ''
    ).trim();
  } catch {
    return (import.meta.env.VITE_CARVY_AUTH_TOKEN || '').trim();
  }
}

function buildWsUrl() {
  try {
    const url = new URL(WS_URL);
    const token = getAuthToken();
    const sessionId = getSessionId();
    if (token) url.searchParams.set('token', token);
    if (sessionId) url.searchParams.set('session_id', sessionId);
    return url.toString();
  } catch {
    return WS_URL;
  }
}

const DEFAULT_PERMISSIONS = {
  contextEnabled: true,
  readVisibleText: true,
  browserControl: true,
  apps: {
    vscode: true,
    browser: true,
    terminal: true,
  },
  customApps: [],
};

function loadLocalPermissions() {
  try {
    const raw = localStorage.getItem('carvy_permissions');
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return {
          ...DEFAULT_PERMISSIONS,
          ...parsed,
          apps: { ...DEFAULT_PERMISSIONS.apps, ...(parsed.apps || {}) },
          customApps: Array.isArray(parsed.customApps) ? parsed.customApps : [],
        };
      }
    }
  } catch {
    // ignore
  }
  return DEFAULT_PERMISSIONS;
}

export function useWebSocket({ audioLevelRef, bandsRef }) {
  const [connectionState, setConnectionState] = useState('connecting');
  const [status, setStatus] = useState('idle'); // idle | listening | thinking | speaking
  const [messages, setMessages] = useState([]);
  const [permissions, setPermissions] = useState(loadLocalPermissions);
  const [runtime, setRuntime] = useState(null);
  const [contextPreview, setContextPreview] = useState(null);
  const [approvals, setApprovals] = useState([]);

  const permissionsRef = useRef(permissions);
  useEffect(() => {
    permissionsRef.current = permissions;
  }, [permissions]);

  const wsRef = useRef(null);
  const reconnectTimerRef = useRef(null);
  const audioCtxRef = useRef(null);
  const analyserRafRef = useRef(null);
  const activeAudioSourceRef = useRef(null);
  const streamingMsgIdRef = useRef(null);
  const demoTimersRef = useRef({ start: null, interval: null, end: null });
  const playbackGenRef = useRef(0);
  const ignoreStreamRef = useRef(false);
  const isUnmountedRef = useRef(false);

  const cancelDemoResponse = useCallback(() => {
    const timers = demoTimersRef.current;
    if (timers.start) {
      clearTimeout(timers.start);
      timers.start = null;
    }
    if (timers.interval) {
      clearInterval(timers.interval);
      timers.interval = null;
    }
    if (timers.end) {
      clearTimeout(timers.end);
      timers.end = null;
    }
  }, []);

  const stopOutputAnalyser = useCallback(() => {
    if (analyserRafRef.current) {
      cancelAnimationFrame(analyserRafRef.current);
      analyserRafRef.current = null;
    }
    if (audioLevelRef) audioLevelRef.current = 0;
    if (bandsRef) bandsRef.current = [0, 0, 0, 0];
  }, [audioLevelRef, bandsRef]);

  const stopAudioPlayback = useCallback(() => {
    playbackGenRef.current += 1;
    cancelDemoResponse();
    if (activeAudioSourceRef.current) {
      try {
        activeAudioSourceRef.current.onended = null;
        activeAudioSourceRef.current.stop();
      } catch {
        // ignore
      }
      activeAudioSourceRef.current = null;
    }
    stopOutputAnalyser();
    setStatus('idle');
  }, [cancelDemoResponse, stopOutputAnalyser]);

  const playBase64Audio = useCallback(
    async (base64Data, mimeType = 'audio/mp3') => {
      const gen = ++playbackGenRef.current;
      try {
        const binary = atob(base64Data);
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) {
          bytes[i] = binary.charCodeAt(i);
        }

        const AudioContextClass = window.AudioContext || window.webkitAudioContext;
        if (!audioCtxRef.current) {
          audioCtxRef.current = new AudioContextClass();
        }
        const ctx = audioCtxRef.current;
        if (ctx.state === 'suspended') {
          await ctx.resume();
        }
        if (gen !== playbackGenRef.current || isUnmountedRef.current) return;

        const audioBuffer = await ctx.decodeAudioData(bytes.buffer.slice(0));
        if (gen !== playbackGenRef.current || isUnmountedRef.current) return;

        const source = ctx.createBufferSource();
        source.buffer = audioBuffer;

        const analyser = ctx.createAnalyser();
        analyser.fftSize = 128;
        const dataArray = new Uint8Array(analyser.frequencyBinCount);

        source.connect(analyser);
        analyser.connect(ctx.destination);

        if (activeAudioSourceRef.current) {
          try {
            activeAudioSourceRef.current.onended = null;
            activeAudioSourceRef.current.stop();
          } catch {
            // ignore
          }
        }
        activeAudioSourceRef.current = source;

        setStatus('speaking');

        const pump = () => {
          if (gen !== playbackGenRef.current || isUnmountedRef.current) return;
          analyser.getByteFrequencyData(dataArray);
          let sum = 0;
          for (let i = 0; i < dataArray.length; i++) sum += dataArray[i];
          const avg = sum / (dataArray.length * 255);
          if (audioLevelRef) audioLevelRef.current = Math.min(1, avg * 2.2);

          if (bandsRef) {
            const slice = Math.floor(dataArray.length / 4);
            const bands = [0, 1, 2, 3].map((b) => {
              let bSum = 0;
              for (let j = b * slice; j < (b + 1) * slice; j++) {
                bSum += dataArray[j];
              }
              return Math.min(1, (bSum / (slice * 255)) * 2.4);
            });
            bandsRef.current = bands;
          }
          analyserRafRef.current = requestAnimationFrame(pump);
        };

        source.onended = () => {
          if (activeAudioSourceRef.current === source) {
            activeAudioSourceRef.current = null;
          }
          stopOutputAnalyser();
          if (gen === playbackGenRef.current) {
            setStatus('idle');
          }
        };

        source.start(0);
        pump();
      } catch (err) {
        console.warn('Audio playback error:', err);
        stopOutputAnalyser();
        if (gen === playbackGenRef.current) {
          setStatus('idle');
        }
      }
    },
    [audioLevelRef, bandsRef, stopOutputAnalyser]
  );

  const appendToken = useCallback((piece) => {
    let targetId = streamingMsgIdRef.current;
    if (!targetId) {
      targetId = `ai-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      streamingMsgIdRef.current = targetId;
      const timestamp = new Date().toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit',
      });
      setMessages((prev) => [
        ...prev,
        {
          id: targetId,
          role: 'assistant',
          content: piece,
          streaming: true,
          timestamp,
        },
      ]);
      return;
    }

    setMessages((prev) =>
      prev.map((m) =>
        m.id === targetId ? { ...m, content: m.content + piece } : m
      )
    );
  }, []);

  const finishStream = useCallback(() => {
    const targetId = streamingMsgIdRef.current;
    if (targetId) {
      setMessages((prev) =>
        prev.map((m) => (m.id === targetId ? { ...m, streaming: false } : m))
      );
      streamingMsgIdRef.current = null;
    }
  }, []);

  const appendErrorMessage = useCallback((text) => {
    setMessages((prev) => [
      ...prev,
      {
        id: `err-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        role: 'assistant',
        content: text || 'An error occurred.',
        isError: true,
        timestamp: new Date().toLocaleTimeString([], {
          hour: '2-digit',
          minute: '2-digit',
        }),
      },
    ]);
  }, []);

  const runDemoResponse = useCallback(
    (userText) => {
      cancelDemoResponse();
      setStatus('thinking');
      const demoReply =
        `Carvy HUD is online in Demo Mode (backend not connected on ${WS_URL}). ` +
        `I received: "${userText}". Start FastAPI on port 8001 to connect your live Whisper, Ollama, and MCP tools.`;

      demoTimersRef.current.start = setTimeout(() => {
        demoTimersRef.current.start = null;
        setStatus('speaking');
        const words = demoReply.split(' ');
        let idx = 0;
        demoTimersRef.current.interval = setInterval(() => {
          if (idx < words.length) {
            appendToken((idx === 0 ? '' : ' ') + words[idx]);
            idx += 1;
          } else {
            clearInterval(demoTimersRef.current.interval);
            demoTimersRef.current.interval = null;
            finishStream();
            demoTimersRef.current.end = setTimeout(() => {
              demoTimersRef.current.end = null;
              setStatus('idle');
            }, 900);
          }
        }, 48);
      }, 650);
    },
    [appendToken, cancelDemoResponse, finishStream]
  );

  const connect = useCallback(() => {
    if (isUnmountedRef.current) return;
    if (
      wsRef.current &&
      (wsRef.current.readyState === WebSocket.OPEN ||
        wsRef.current.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }

    setConnectionState('connecting');
    try {
      const ws = new WebSocket(buildWsUrl());
      wsRef.current = ws;

      ws.onopen = () => {
        if (isUnmountedRef.current) {
          ws.close();
          return;
        }
        setConnectionState('connected');
      };

      ws.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data);
          switch (payload.type) {
            case 'status':
              if (!ignoreStreamRef.current) {
                setStatus(payload.status || 'idle');
              }
              break;
            case 'transcript':
              if (payload.text && !ignoreStreamRef.current) {
                setMessages((prev) => [
                  ...prev,
                  {
                    id: `user-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
                    role: 'user',
                    content: payload.text,
                    timestamp: new Date().toLocaleTimeString([], {
                      hour: '2-digit',
                      minute: '2-digit',
                    }),
                  },
                ]);
              }
              break;
            case 'token':
              if (payload.content && !ignoreStreamRef.current) {
                appendToken(payload.content);
              }
              break;
            case 'approval_request': {
              if (!payload.requestId) break;
              const requestId = String(payload.requestId);
              setApprovals((prev) => [
                ...prev.filter((item) => item.requestId !== requestId),
                {
                  requestId,
                  tool: String(payload.tool || 'tool'),
                  source: String(payload.source || 'local'),
                  reason: String(payload.reason || ''),
                  argumentKeys: Array.isArray(payload.argumentKeys)
                    ? payload.argumentKeys.map((key) => String(key))
                    : [],
                  arguments:
                    payload.arguments &&
                    typeof payload.arguments === 'object' &&
                    !Array.isArray(payload.arguments)
                      ? payload.arguments
                      : null,
                  receivedAt: Date.now(),
                },
              ]);
              break;
            }
            case 'done': {
              if (ignoreStreamRef.current) {
                ignoreStreamRef.current = false;
              } else {
                const hadContent = Boolean(streamingMsgIdRef.current);
                // Fallback: if streaming tokens were lost, render the final
                // reply included in the done payload instead of showing a
                // misleading "model offline" error.
                if (!hadContent && payload.text) {
                  appendToken(payload.text);
                }
                finishStream();
                setStatus((prev) => (prev === 'speaking' ? prev : 'idle'));
                if (!hadContent && !payload.text) {
                  appendErrorMessage(
                    'No response was received from the model. The AI endpoint may be offline, unreachable, or timed out.'
                  );
                }
              }
              setApprovals([]);
              break;
            }
            case 'history_snapshot': {
              const restored = Array.isArray(payload.messages)
                ? payload.messages
                    .filter(
                      (m) =>
                        (m?.role === 'user' || m?.role === 'assistant') &&
                        typeof m.content === 'string'
                    )
                    .map((m, idx) => ({
                      id: `history-${idx}-${Date.now()}`,
                      role: m.role,
                      content: m.content,
                      timestamp: 'Earlier',
                    }))
                : [];
              streamingMsgIdRef.current = null;
              setMessages(restored);
              setStatus('idle');
              break;
            }
            case 'history_cleared':
              ignoreStreamRef.current = false;
              streamingMsgIdRef.current = null;
              setApprovals([]);
              setMessages([]);
              setStatus('idle');
              break;
            case 'audio':
              if (payload.data && !ignoreStreamRef.current) {
                playBase64Audio(payload.data, payload.mimeType);
              }
              break;
            case 'settings':
              if (payload.permissions) {
                setPermissions(payload.permissions);
                permissionsRef.current = payload.permissions;
                try {
                  localStorage.setItem('carvy_permissions', JSON.stringify(payload.permissions));
                } catch {
                  // ignore
                }
              }
              if (payload.runtime && typeof payload.runtime === 'object') {
                setRuntime(payload.runtime);
              }
              break;
            case 'provider_status':
              if (payload.provider || payload.model) {
                setRuntime((prev) => ({
                  ...(prev || {}),
                  activeProvider: String(payload.provider || ''),
                  activeModel: String(payload.model || ''),
                  activeFallback: Boolean(payload.fallback),
                  activeReason: String(payload.reason || ''),
                }));
              }
              break;
            case 'context_preview':
              setContextPreview(payload.context || null);
              break;
            case 'error':
              if (ignoreStreamRef.current) {
                ignoreStreamRef.current = false;
              } else {
                finishStream();
                setStatus('idle');
                appendErrorMessage(payload.message || 'An error occurred.');
              }
              setApprovals([]);
              break;
            default:
              break;
          }
        } catch (err) {
          console.error('Malformed WS payload:', err);
        }
      };

      ws.onerror = () => {
        if (!isUnmountedRef.current) {
          setConnectionState('disconnected');
        }
      };

      ws.onclose = (event) => {
        if (wsRef.current === ws) {
          wsRef.current = null;
        }
        if (isUnmountedRef.current) return;
        finishStream();
        setApprovals([]);
        setStatus((prev) => (prev === 'speaking' ? prev : 'idle'));
        setConnectionState('disconnected');
        if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
        if (event.code === 1008) {
          appendErrorMessage(
            'Authentication failed. Set CARVY_AUTH_TOKEN on the backend and VITE_CARVY_AUTH_TOKEN on the frontend.'
          );
          return;
        }
        reconnectTimerRef.current = setTimeout(connect, 3500);
      };
    } catch {
      if (!isUnmountedRef.current) {
        setConnectionState('disconnected');
      }
    }
  }, [appendErrorMessage, appendToken, finishStream, playBase64Audio]);

  useEffect(() => {
    isUnmountedRef.current = false;
    connect();
    return () => {
      isUnmountedRef.current = true;
      cancelDemoResponse();
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      if (wsRef.current) {
        const wsToClose = wsRef.current;
        wsRef.current = null;
        if (wsToClose.readyState === WebSocket.OPEN) {
          wsToClose.close();
        }
        // If CONNECTING, ws.onopen checks isUnmountedRef.current and closes cleanly
      }
      if (activeAudioSourceRef.current) {
        try {
          activeAudioSourceRef.current.onended = null;
          activeAudioSourceRef.current.stop();
        } catch {
          // ignore
        }
        activeAudioSourceRef.current = null;
      }
      if (audioCtxRef.current) {
        audioCtxRef.current.close().catch(() => {});
        audioCtxRef.current = null;
      }
      stopOutputAnalyser();
    };
  }, [cancelDemoResponse, connect, stopOutputAnalyser]);

  const sendText = useCallback(
    (text) => {
      const trimmed = text.trim();
      if (!trimmed) return;

      ignoreStreamRef.current = false;
      stopAudioPlayback();

      setMessages((prev) => [
        ...prev,
        {
          id: `user-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          role: 'user',
          content: trimmed,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        },
      ]);

      streamingMsgIdRef.current = null;

      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        setStatus('thinking');
        wsRef.current.send(
          JSON.stringify({
            type: 'text',
            text: trimmed,
          })
        );
      } else {
        runDemoResponse(trimmed);
      }
    },
    [stopAudioPlayback, runDemoResponse]
  );

  const sendAudio = useCallback((base64Audio, mimeType) => {
    ignoreStreamRef.current = false;
    stopAudioPlayback();
    streamingMsgIdRef.current = null;
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      setStatus('thinking');
      wsRef.current.send(
        JSON.stringify({
          type: 'audio',
          data: base64Audio,
          mimeType,
        })
      );
    } else {
      setMessages((prev) => [
        ...prev,
        {
          id: `user-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          role: 'user',
          content: '🎤 [Voice clip captured in Demo Mode]',
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        },
      ]);
      runDemoResponse('Voice input');
    }
  }, [stopAudioPlayback, runDemoResponse]);

  const cancelActiveTurn = useCallback(() => {
    ignoreStreamRef.current = true;
    finishStream();
    stopAudioPlayback();
  }, [finishStream, stopAudioPlayback]);

  const clearMessages = useCallback(() => {
    ignoreStreamRef.current = true;
    streamingMsgIdRef.current = null;
    setApprovals([]);
    setMessages([]);
    stopAudioPlayback();
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'clear' }));
    }
  }, [stopAudioPlayback]);

  const updatePermissions = useCallback((nextPerms) => {
    setPermissions(nextPerms);
    permissionsRef.current = nextPerms;
    try {
      localStorage.setItem('carvy_permissions', JSON.stringify(nextPerms));
    } catch {
      // ignore
    }
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({ type: 'settings', permissions: nextPerms })
      );
    }
  }, []);

  const updateRuntime = useCallback((patch) => {
    if (!patch || typeof patch !== 'object' || Array.isArray(patch)) {
      return false;
    }
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      appendErrorMessage(
        'The bridge is offline. Provider, model and voice settings were not saved.'
      );
      return false;
    }
    try {
      ws.send(JSON.stringify({ type: 'settings', runtime: patch }));
    } catch {
      appendErrorMessage('Failed to send the runtime settings update.');
      return false;
    }
    setRuntime((prev) => ({ ...(prev || {}), ...patch }));
    return true;
  }, [appendErrorMessage]);

  const requestContextPreview = useCallback(() => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'preview_context' }));
    } else {
      setContextPreview({
        permitted: false,
        reason: 'Backend WebSocket is not connected (Demo Mode).',
      });
    }
  }, []);

  const respondToApproval = useCallback(
    (requestId, approved, reason = '') => {
      const trimmedId = String(requestId || '').trim();
      if (!trimmedId) return false;
      const ws = wsRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        appendErrorMessage(
          'The bridge is offline. The approval decision was not sent.'
        );
        return false;
      }
      const decision = approved === true;
      try {
        ws.send(
          JSON.stringify({
            type: 'approval_response',
            requestId: trimmedId,
            approved: decision,
            reason:
              reason || (decision ? 'Approved by user.' : 'Rejected by user.'),
          })
        );
      } catch {
        appendErrorMessage('Failed to send the approval decision.');
        return false;
      }
      setApprovals((prev) =>
        prev.filter((item) => item.requestId !== trimmedId)
      );
      return true;
    },
    [appendErrorMessage]
  );

  return {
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
  };
}
