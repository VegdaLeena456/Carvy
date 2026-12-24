import { useCallback, useEffect, useRef, useState } from 'react';

const WS_URL = import.meta.env.VITE_WS_URL || 'ws://localhost:8001/ws';
const MAX_TEXT_CHARS = 8000;
const RECONNECT_DELAY_MS = 3500;
const SESSION_STORAGE_KEY = 'carvy_session_id';
const DEFAULT_SHARED_SESSION_ID =
  (import.meta.env.VITE_CARVY_SESSION_ID || '').trim() || 'carvy-desktop-shared';
const MAX_AUDIO_RECORD_MS = 60000;
const MAX_AUDIO_BYTES = 8 * 1024 * 1024;
const SESSION_ID_RE = /^[A-Za-z0-9_-]{8,64}$/;

function authToken() {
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

function loadOrCreateSessionId() {
  try {
    const params = new URLSearchParams(window.location.search);
    const fromQuery = (params.get('session_id') || '').trim();
    if (SESSION_ID_RE.test(fromQuery)) return fromQuery;
  } catch {
    // Ignore URL errors.
  }
  return SESSION_ID_RE.test(DEFAULT_SHARED_SESSION_ID)
    ? DEFAULT_SHARED_SESSION_ID
    : 'carvy-desktop-shared';
}

function websocketUrl(sessionId) {
  try {
    const url = new URL(WS_URL);
    const token = authToken();
    if (token) url.searchParams.set('token', token);
    if (sessionId) url.searchParams.set('session_id', sessionId);
    return url.toString();
  } catch {
    return WS_URL;
  }
}

function timestamp() {
  return new Date().toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function useConversationBridge() {
  const [connectionState, setConnectionState] = useState('connecting');
  const [status, setStatus] = useState('idle');
  const [voiceState, setVoiceState] = useState('idle');
  const [messages, setMessages] = useState([]);
  const [permissions, setPermissions] = useState(null);
  const [runtime, setRuntime] = useState(null);
  const [extensionConnected, setExtensionConnected] = useState(false);
  const [authError, setAuthError] = useState(false);
  const [localNotice, setLocalNotice] = useState(null);
  const [missions, setMissions] = useState([]);
  const [brainSignals, setBrainSignals] = useState([]);
  const [approvals, setApprovals] = useState([]);
  const [telemetryAt, setTelemetryAt] = useState(null);

  const sessionIdRef = useRef(null);
  if (sessionIdRef.current === null) {
    sessionIdRef.current = loadOrCreateSessionId();
  }

  const socketRef = useRef(null);
  const streamingIdRef = useRef(null);
  const pendingRef = useRef(false);
  const messageIdRef = useRef(0);

  const audioLevelRef = useRef(0);
  const bandsRef = useRef([0, 0, 0, 0]);
  const audioCtxRef = useRef(null);
  const activeAudioSourceRef = useRef(null);
  const playbackRafRef = useRef(null);
  const playbackGenRef = useRef(0);

  const mediaRecorderRef = useRef(null);
  const mediaStreamRef = useRef(null);
  const mediaChunksRef = useRef([]);
  const recordingCancelledRef = useRef(false);
  const recordingTimerRef = useRef(null);
  const recordingContextRef = useRef(null);
  const recordingAnalyserRef = useRef(null);
  const recordingSourceRef = useRef(null);
  const recordingRafRef = useRef(null);
  const listeningRef = useRef(false);

  const nextId = useCallback((prefix) => {
    messageIdRef.current += 1;
    return `${prefix}-${messageIdRef.current}`;
  }, []);

  const appendMessage = useCallback((message) => {
    setMessages((current) => [...current, message]);
  }, []);

  const finishStream = useCallback(() => {
    const streamId = streamingIdRef.current;
    if (!streamId) return;
    setMessages((current) =>
      current.map((message) =>
        message.id === streamId ? { ...message, streaming: false } : message,
      ),
    );
    streamingIdRef.current = null;
  }, []);

  const startMeter = useCallback((analyser, rafRef) => {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    const data = new Uint8Array(analyser.frequencyBinCount);
    const pump = () => {
      analyser.getByteFrequencyData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i += 1) sum += data[i];
      audioLevelRef.current = Math.min(1, (sum / (data.length * 255)) * 2.2);
      const slice = Math.max(1, Math.floor(data.length / 4));
      const bands = [0, 1, 2, 3].map((band) => {
        let bandSum = 0;
        for (let j = band * slice; j < (band + 1) * slice; j += 1) {
          bandSum += data[j];
        }
        return Math.min(1, (bandSum / (slice * 255)) * 2.4);
      });
      bandsRef.current = bands;
      rafRef.current = requestAnimationFrame(pump);
    };
    pump();
  }, []);

  const stopMeter = useCallback((rafRef) => {
    if (rafRef?.current) {
      cancelAnimationFrame(rafRef.current);
      if (rafRef.current) rafRef.current = null;
    }
    audioLevelRef.current = 0;
    bandsRef.current = [0, 0, 0, 0];
  }, []);

  const stopPlaybackSource = useCallback(() => {
    if (playbackRafRef.current) {
      cancelAnimationFrame(playbackRafRef.current);
      playbackRafRef.current = null;
    }
    if (activeAudioSourceRef.current) {
      try {
        activeAudioSourceRef.current.onended = null;
        activeAudioSourceRef.current.stop();
      } catch {
        // Already stopped.
      }
      activeAudioSourceRef.current = null;
    }
    audioLevelRef.current = 0;
    bandsRef.current = [0, 0, 0, 0];
  }, []);

  const stopPlayback = useCallback(() => {
    playbackGenRef.current += 1;
    stopPlaybackSource();
    setStatus('idle');
  }, [stopPlaybackSource]);

  const playBase64Audio = useCallback(
    async (base64Data, mimeType = 'audio/mp3') => {
      const gen = ++playbackGenRef.current;
      stopPlaybackSource();
      try {
        const binary = atob(base64Data);
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i += 1) {
          bytes[i] = binary.charCodeAt(i);
        }

        const AudioContextClass =
          window.AudioContext || window.webkitAudioContext;
        if (!audioCtxRef.current) {
          audioCtxRef.current = new AudioContextClass();
        }
        const ctx = audioCtxRef.current;
        if (ctx.state === 'suspended') await ctx.resume();

        const audioBuffer = await ctx.decodeAudioData(bytes.buffer.slice(0));
        if (gen !== playbackGenRef.current) return;

        const source = ctx.createBufferSource();
        source.buffer = audioBuffer;
        void mimeType;
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        source.connect(analyser);
        analyser.connect(ctx.destination);

        activeAudioSourceRef.current = source;
        setStatus('speaking');
        startMeter(analyser, playbackRafRef);

        source.onended = () => {
          if (activeAudioSourceRef.current === source) {
            activeAudioSourceRef.current = null;
          }
          if (gen !== playbackGenRef.current) return;
          if (playbackRafRef.current) {
            cancelAnimationFrame(playbackRafRef.current);
            playbackRafRef.current = null;
          }
          audioLevelRef.current = 0;
          bandsRef.current = [0, 0, 0, 0];
          setStatus('idle');
        };
        source.start(0);
      } catch (error) {
        console.warn('Carvy audio playback failed:', error);
        if (gen === playbackGenRef.current) {
          stopMeter(playbackRafRef);
          setStatus('idle');
        }
      }
    },
    [startMeter, stopMeter, stopPlaybackSource],
  );

  const cleanupRecordingResources = useCallback(() => {
    if (recordingTimerRef.current) {
      window.clearTimeout(recordingTimerRef.current);
      recordingTimerRef.current = null;
    }
    if (recordingRafRef.current) {
      cancelAnimationFrame(recordingRafRef.current);
      recordingRafRef.current = null;
    }
    if (recordingSourceRef.current) {
      try {
        recordingSourceRef.current.disconnect();
      } catch {
        // Already disconnected.
      }
      recordingSourceRef.current = null;
    }
    recordingAnalyserRef.current = null;
    if (recordingContextRef.current) {
      recordingContextRef.current.close().catch(() => {});
      recordingContextRef.current = null;
    }
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((track) => track.stop());
      mediaStreamRef.current = null;
    }
    mediaRecorderRef.current = null;
    mediaChunksRef.current = [];
    listeningRef.current = false;
    audioLevelRef.current = 0;
    bandsRef.current = [0, 0, 0, 0];
  }, []);

  const sendAudio = useCallback((base64Audio, mimeType) => {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      setLocalNotice(
        'Conversation bridge is offline. The recording was not sent.',
      );
      return false;
    }
    if (pendingRef.current) {
      setLocalNotice('Wait for the current reply before speaking again.');
      return false;
    }
    setLocalNotice(null);
    pendingRef.current = true;
    streamingIdRef.current = null;
    setStatus('thinking');
    try {
      socket.send(
        JSON.stringify({
          type: 'audio',
          data: base64Audio,
          mimeType: mimeType || 'audio/webm',
        }),
      );
      return true;
    } catch {
      pendingRef.current = false;
      setStatus('idle');
      setLocalNotice('The bridge failed while sending the recording.');
      return false;
    }
  }, []);

  const stopListening = useCallback(
    (cancel = false) => {
      recordingCancelledRef.current = Boolean(cancel);
      if (recordingTimerRef.current) {
        window.clearTimeout(recordingTimerRef.current);
        recordingTimerRef.current = null;
      }
      const recorder = mediaRecorderRef.current;
      if (recorder && recorder.state !== 'inactive') {
        try {
          recorder.stop();
        } catch {
          cleanupRecordingResources();
          setVoiceState('idle');
        }
      } else {
        cleanupRecordingResources();
        setVoiceState('idle');
      }
    },
    [cleanupRecordingResources],
  );

  const startListening = useCallback(async () => {
    setLocalNotice(null);
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      setLocalNotice(
        'Conversation bridge is offline. Voice capture is unavailable until it reconnects.',
      );
      return false;
    }
    if (pendingRef.current) {
      setLocalNotice('Wait for the current reply before speaking again.');
      return false;
    }
    if (listeningRef.current) return true;
    if (
      !navigator.mediaDevices?.getUserMedia ||
      typeof window.MediaRecorder === 'undefined'
    ) {
      setLocalNotice('This browser does not support microphone recording.');
      return false;
    }

    recordingCancelledRef.current = false;
    mediaChunksRef.current = [];
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      mediaStreamRef.current = stream;

      const AudioContextClass =
        window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioContextClass();
      recordingContextRef.current = ctx;
      if (ctx.state === 'suspended') await ctx.resume();
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);
      recordingSourceRef.current = source;
      recordingAnalyserRef.current = analyser;
      startMeter(analyser, recordingRafRef);

      let recorder;
      try {
        const preferred = [
          'audio/webm;codecs=opus',
          'audio/webm',
          'audio/ogg;codecs=opus',
        ].find((type) => MediaRecorder.isTypeSupported(type));
        recorder = preferred
          ? new MediaRecorder(stream, { mimeType: preferred })
          : new MediaRecorder(stream);
      } catch {
        recorder = new MediaRecorder(stream);
      }
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (event) => {
        if (event.data?.size) mediaChunksRef.current.push(event.data);
      };
      recorder.onerror = () => {
        recordingCancelledRef.current = true;
        setLocalNotice('Microphone recording failed. Please try again.');
      };
      recorder.onstop = () => {
        const chunks = mediaChunksRef.current;
        const cancelled = recordingCancelledRef.current;
        const recordedType = recorder.mimeType || 'audio/webm';
        cleanupRecordingResources();
        setVoiceState('idle');
        if (cancelled || !chunks.length) return;

        const blob = new Blob(chunks, { type: recordedType });
        if (blob.size > MAX_AUDIO_BYTES) {
          setLocalNotice('The recording is too long. Keep clips under 60 seconds.');
          return;
        }
        const reader = new FileReader();
        reader.onerror = () => {
          setLocalNotice('The recording could not be read. Please try again.');
        };
        reader.onloadend = () => {
          const result = String(reader.result || '');
          const marker = result.indexOf(',');
          const base64 = marker >= 0 ? result.slice(marker + 1) : '';
          if (!base64) {
            setLocalNotice('The recording was empty. Please try again.');
            return;
          }
          sendAudio(base64, recordedType);
        };
        reader.readAsDataURL(blob);
      };

      recorder.start(250);
      listeningRef.current = true;
      setVoiceState('listening');
      recordingTimerRef.current = window.setTimeout(() => {
        stopListening(false);
      }, MAX_AUDIO_RECORD_MS);
      return true;
    } catch (error) {
      console.warn('Carvy microphone capture failed:', error);
      cleanupRecordingResources();
      setVoiceState('idle');
      setLocalNotice(
        'Microphone permission was blocked or no input device was available.',
      );
      return false;
    }
  }, [cleanupRecordingResources, sendAudio, startMeter, stopListening]);

  const cancelListening = useCallback(() => {
    stopListening(true);
  }, [stopListening]);

  const applyServerEvent = useCallback(
    (payload) => {
      switch (payload.type) {
        case 'status': {
          setStatus(payload.status || 'idle');
          if (payload.status === 'idle') {
            pendingRef.current = false;
          }
          break;
        }
        case 'token': {
          if (!payload.content) break;
          const streamId = streamingIdRef.current;
          if (!streamId) {
            const id = nextId('assistant');
            streamingIdRef.current = id;
            appendMessage({
              id,
              role: 'assistant',
              content: payload.content,
              streaming: true,
              timestamp: timestamp(),
            });
          } else {
            setMessages((current) =>
              current.map((message) =>
                message.id === streamId
                  ? { ...message, content: message.content + payload.content }
                  : message,
              ),
            );
          }
          break;
        }
        case 'done': {
          const hadStream = Boolean(streamingIdRef.current);
          if (!hadStream && payload.text) {
            appendMessage({
              id: nextId('assistant'),
              role: 'assistant',
              content: payload.text,
              streaming: false,
              timestamp: timestamp(),
            });
          }
          finishStream();
          pendingRef.current = false;
          setApprovals([]);
          setStatus('idle');
          break;
        }
        case 'error': {
          finishStream();
          pendingRef.current = false;
          setApprovals([]);
          setStatus('idle');
          appendMessage({
            id: nextId('error'),
            role: 'error',
            content: payload.message || 'The backend reported an unknown error.',
            timestamp: timestamp(),
          });
          break;
        }
        case 'approval_request': {
          if (!payload.requestId) break;
          const requestId = String(payload.requestId);
          const request = {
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
          };
          setApprovals((current) => [
            ...current.filter((item) => item.requestId !== requestId),
            request,
          ]);
          break;
        }
        case 'transcript': {
          if (payload.text) {
            appendMessage({
              id: nextId('user'),
              role: 'user',
              content: payload.text,
              timestamp: timestamp(),
            });
          }
          break;
        }
        case 'history_snapshot': {
          const restored = Array.isArray(payload.messages)
            ? payload.messages
                .filter(
                  (message) =>
                    (message?.role === 'user' ||
                      message?.role === 'assistant') &&
                    typeof message.content === 'string',
                )
                .map((message, index) => ({
                  id: `history-${index}-${Date.now()}`,
                  role: message.role,
                  content: message.content,
                  timestamp: 'Earlier',
                }))
            : [];
          streamingIdRef.current = null;
          pendingRef.current = false;
          setMessages(restored);
          setStatus('idle');
          break;
        }
        case 'audio': {
          if (payload.data) {
            playBase64Audio(payload.data, payload.mimeType);
          }
          break;
        }
        case 'settings': {
          setPermissions(payload.permissions || null);
          if (payload.runtime && typeof payload.runtime === 'object') {
            setRuntime(payload.runtime);
          }
          break;
        }
        case 'provider_status': {
          if (payload.provider || payload.model) {
            setRuntime((current) => ({
              ...(current || {}),
              activeProvider: String(payload.provider || ''),
              activeModel: String(payload.model || ''),
              activeFallback: Boolean(payload.fallback),
              activeReason: String(payload.reason || ''),
            }));
          }
          break;
        }
        case 'extension_status': {
          setExtensionConnected(Boolean(payload.connected));
          break;
        }
        case 'history_cleared': {
          setMessages([]);
          setApprovals([]);
          streamingIdRef.current = null;
          pendingRef.current = false;
          stopPlayback();
          setStatus('idle');
          break;
        }
        case 'mission_snapshot': {
          const next = Array.isArray(payload.missions) ? payload.missions : [];
          setMissions(next);
          setTelemetryAt(Date.now());
          break;
        }
        case 'mission_event': {
          if (!payload.mission?.id) break;
          setMissions((current) => {
            const next = [
              payload.mission,
              ...current.filter((mission) => mission.id !== payload.mission.id),
            ];
            return next
              .sort(
                (a, b) => (Number(b.createdAt) || 0) - (Number(a.createdAt) || 0),
              )
              .slice(0, 50);
          });
          setTelemetryAt(Date.now());
          break;
        }
        case 'brain_snapshot': {
          const next = Array.isArray(payload.signals) ? payload.signals : [];
          setBrainSignals(next.slice(-60));
          setTelemetryAt(Date.now());
          break;
        }
        case 'brain_event': {
          if (!payload.signal?.id) break;
          setBrainSignals((current) => [...current, payload.signal].slice(-60));
          setTelemetryAt(Date.now());
          break;
        }
        default:
          break;
      }
    },
    [
      appendMessage,
      finishStream,
      nextId,
      playBase64Audio,
      stopPlayback,
    ],
  );

  useEffect(() => {
    let disposed = false;
    let reconnectTimer = null;

    const connect = () => {
      if (disposed) return;
      setConnectionState('connecting');
      setAuthError(false);

      let socket;
      try {
        socket = new WebSocket(websocketUrl(sessionIdRef.current));
      } catch {
        setConnectionState('disconnected');
        reconnectTimer = window.setTimeout(connect, RECONNECT_DELAY_MS);
        return;
      }

      socketRef.current = socket;

      socket.onopen = () => {
        if (disposed) {
          socket.close();
          return;
        }
        setConnectionState('connected');
        setAuthError(false);
      };

      socket.onmessage = (event) => {
        if (disposed) return;
        try {
          const payload = JSON.parse(event.data);
          if (payload && typeof payload === 'object') applyServerEvent(payload);
        } catch {
          appendMessage({
            id: nextId('error'),
            role: 'error',
            content: 'The backend sent a malformed event.',
            timestamp: timestamp(),
          });
        }
      };

      socket.onerror = () => {
        if (!disposed) setConnectionState('disconnected');
      };

      socket.onclose = (event) => {
        if (socketRef.current === socket) socketRef.current = null;
        if (disposed) return;
        const interrupted = pendingRef.current;
        stopListening(true);
        stopPlayback();
        finishStream();
        pendingRef.current = false;
        setApprovals([]);
        setStatus('idle');
        setExtensionConnected(false);
        setConnectionState(event.code === 1008 ? 'unauthorized' : 'disconnected');
        if (interrupted) {
          appendMessage({
            id: nextId('error'),
            role: 'error',
            content:
              'The bridge closed before the reply finished. The partial response above is all that arrived.',
            timestamp: timestamp(),
          });
        }
        if (event.code === 1008) {
          setAuthError(true);
          return;
        }
        reconnectTimer = window.setTimeout(connect, RECONNECT_DELAY_MS);
      };
    };

    connect();

    return () => {
      disposed = true;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      const socket = socketRef.current;
      socketRef.current = null;
      if (socket) {
        socket.onopen = null;
        socket.onmessage = null;
        socket.onerror = null;
        socket.onclose = null;
        if (
          socket.readyState === WebSocket.OPEN ||
          socket.readyState === WebSocket.CONNECTING
        ) {
          socket.close();
        }
      }
      recordingCancelledRef.current = true;
      const recorder = mediaRecorderRef.current;
      if (recorder) {
        recorder.onstop = null;
        recorder.ondataavailable = null;
        if (recorder.state !== 'inactive') {
          try {
            recorder.stop();
          } catch {
            // Ignore cleanup errors.
          }
        }
      }
      cleanupRecordingResources();
      stopPlaybackSource();
      if (audioCtxRef.current) {
        audioCtxRef.current.close().catch(() => {});
        audioCtxRef.current = null;
      }
    };
  }, [
    appendMessage,
    applyServerEvent,
    cleanupRecordingResources,
    finishStream,
    nextId,
    stopListening,
    stopPlayback,
    stopPlaybackSource,
  ]);

  const sendText = useCallback(
    (text) => {
      const trimmed = text.trim();
      if (!trimmed) return false;
      if (trimmed.length > MAX_TEXT_CHARS) {
        setLocalNotice(
          `Message exceeds the ${MAX_TEXT_CHARS.toLocaleString()} character limit.`,
        );
        return false;
      }
      const socket = socketRef.current;
      if (!socket || socket.readyState !== WebSocket.OPEN) {
        setLocalNotice(
          'Conversation bridge is offline. Nothing was sent; no simulated reply was generated.',
        );
        return false;
      }
      if (listeningRef.current) {
        setLocalNotice('Stop the voice recording before sending text.');
        return false;
      }
      if (pendingRef.current) {
        setLocalNotice('Wait for the current reply or clear the conversation.');
        return false;
      }

      setLocalNotice(null);
      pendingRef.current = true;
      setStatus('thinking');
      appendMessage({
        id: nextId('user'),
        role: 'user',
        content: trimmed,
        timestamp: timestamp(),
      });

      try {
        socket.send(JSON.stringify({ type: 'text', text: trimmed }));
        return true;
      } catch {
        pendingRef.current = false;
        setStatus('idle');
        setLocalNotice(
          'The bridge failed while sending. The message may not have been delivered.',
        );
        return false;
      }
    },
    [appendMessage, nextId],
  );

  const respondToApproval = useCallback((requestId, approved, reason = '') => {
    const trimmedId = String(requestId || '').trim();
    if (!trimmedId) return false;
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      setLocalNotice(
        'Conversation bridge is offline. The approval decision was not sent.',
      );
      return false;
    }
    const decision = approved === true;
    try {
      socket.send(
        JSON.stringify({
          type: 'approval_response',
          requestId: trimmedId,
          approved: decision,
          reason:
            reason ||
            (decision
              ? 'Approved by user.'
              : 'Rejected by user.'),
        }),
      );
    } catch {
      setLocalNotice('The bridge failed while sending the approval decision.');
      return false;
    }
    setApprovals((current) =>
      current.filter((item) => item.requestId !== trimmedId),
    );
    return true;
  }, []);

  const updateRuntime = useCallback((patch) => {
    if (!patch || typeof patch !== 'object' || Array.isArray(patch)) {
      return false;
    }
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      setLocalNotice(
        'Conversation bridge is offline. Provider, model and voice settings were not saved.',
      );
      return false;
    }
    try {
      socket.send(JSON.stringify({ type: 'settings', runtime: patch }));
    } catch {
      setLocalNotice('The bridge failed while sending the runtime settings update.');
      return false;
    }
    setRuntime((current) => ({ ...(current || {}), ...patch }));
    return true;
  }, []);

  const clearConversation = useCallback(() => {
    stopListening(true);
    stopPlayback();
    setMessages([]);
    setApprovals([]);
    setLocalNotice(null);
    streamingIdRef.current = null;
    pendingRef.current = false;
    setStatus('idle');
    const socket = socketRef.current;
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: 'clear' }));
    }
  }, [stopListening, stopPlayback]);

  return {
    connectionState,
    status,
    voiceState,
    messages,
    permissions,
    runtime,
    updateRuntime,
    extensionConnected,
    authError,
    localNotice,
    missions,
    brainSignals,
    approvals,
    telemetryAt,
    sessionId: sessionIdRef.current,
    sendText,
    respondToApproval,
    startListening,
    stopListening,
    cancelListening,
    clearConversation,
    setLocalNotice,
    audioLevelRef,
    bandsRef,
    maxTextChars: MAX_TEXT_CHARS,
    endpoint: WS_URL,
    tokenConfigured: Boolean(authToken()),
  };
}
