import { useCallback, useEffect, useRef, useState } from 'react';

const WS_URL = import.meta.env.VITE_WS_URL || 'ws://localhost:8001/ws';
const MAX_TEXT_CHARS = 8000;
const RECONNECT_DELAY_MS = 3500;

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

function websocketUrl() {
  const token = authToken();
  if (!token) return WS_URL;
  try {
    const url = new URL(WS_URL);
    url.searchParams.set('token', token);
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
  const [messages, setMessages] = useState([]);
  const [permissions, setPermissions] = useState(null);
  const [extensionConnected, setExtensionConnected] = useState(false);
  const [authError, setAuthError] = useState(false);
  const [localNotice, setLocalNotice] = useState(null);
  const [missions, setMissions] = useState([]);
  const [brainSignals, setBrainSignals] = useState([]);
  const [telemetryAt, setTelemetryAt] = useState(null);

  const socketRef = useRef(null);
  const streamingIdRef = useRef(null);
  const pendingRef = useRef(false);
  const messageIdRef = useRef(0);

  const nextId = (prefix) => {
    messageIdRef.current += 1;
    return `${prefix}-${messageIdRef.current}`;
  };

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
          setStatus('idle');
          break;
        }
        case 'error': {
          finishStream();
          pendingRef.current = false;
          setStatus('idle');
          appendMessage({
            id: nextId('error'),
            role: 'error',
            content: payload.message || 'The backend reported an unknown error.',
            timestamp: timestamp(),
          });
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
        case 'settings': {
          setPermissions(payload.permissions || null);
          break;
        }
        case 'extension_status': {
          setExtensionConnected(Boolean(payload.connected));
          break;
        }
        case 'history_cleared': {
          setMessages([]);
          streamingIdRef.current = null;
          pendingRef.current = false;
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
            return next.sort(
              (a, b) => (Number(b.createdAt) || 0) - (Number(a.createdAt) || 0),
            );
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
    [appendMessage, finishStream],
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
        socket = new WebSocket(websocketUrl());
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
        finishStream();
        pendingRef.current = false;
        setStatus('idle');
        setConnectionState('disconnected');
        if (interrupted) {
          appendMessage({
            id: nextId('error'),
            role: 'error',
            content: 'The bridge closed before the reply finished. The partial response above is all that arrived.',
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
    };
  }, [appendMessage, applyServerEvent, finishStream]);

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
        setLocalNotice('The bridge failed while sending. The message may not have been delivered.');
        return false;
      }
    },
    [appendMessage],
  );

  const clearConversation = useCallback(() => {
    setMessages([]);
    setLocalNotice(null);
    streamingIdRef.current = null;
    pendingRef.current = false;
    setStatus('idle');
    const socket = socketRef.current;
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: 'clear' }));
    }
  }, []);

  return {
    connectionState,
    status,
    messages,
    permissions,
    extensionConnected,
    authError,
    localNotice,
    missions,
    brainSignals,
    telemetryAt,
    sendText,
    clearConversation,
    setLocalNotice,
    maxTextChars: MAX_TEXT_CHARS,
    endpoint: WS_URL,
    tokenConfigured: Boolean(authToken()),
  };
}
