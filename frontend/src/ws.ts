export interface JarvisSocket {
  send(data: Record<string, unknown>): void;
  onMessage(handler: (msg: Record<string, unknown>) => void): void;
  onConnectionChange(handler: (connected: boolean) => void): void;
  close(): void;
  isConnected(): boolean;
}

export function createSocket(): JarvisSocket {
  const WS_URL = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/voice`;

  let ws: WebSocket | null = null;
  let connected = false;
  let reconnectDelay = 1000;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let closed = false;

  const messageHandlers: Array<(msg: Record<string, unknown>) => void> = [];
  const connHandlers: Array<(c: boolean) => void> = [];

  function notifyConn(state: boolean) {
    if (state !== connected) {
      connected = state;
      connHandlers.forEach(h => h(state));
    }
  }

  function connect() {
    if (closed) return;
    ws = new WebSocket(WS_URL);

    ws.addEventListener("open", () => {
      reconnectDelay = 1000;
      notifyConn(true);
    });

    ws.addEventListener("message", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        messageHandlers.forEach(h => h(msg));
      } catch {}
    });

    ws.addEventListener("close", () => {
      notifyConn(false);
      if (!closed) {
        reconnectTimer = setTimeout(() => {
          reconnectDelay = Math.min(reconnectDelay * 2, 30000);
          connect();
        }, reconnectDelay);
      }
    });

    ws.addEventListener("error", () => {
      ws?.close();
    });
  }

  connect();

  return {
    send(data) {
      if (ws?.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify(data));
      }
    },
    onMessage(handler) {
      messageHandlers.push(handler);
    },
    onConnectionChange(handler) {
      connHandlers.push(handler);
    },
    close() {
      closed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    },
    isConnected() {
      return connected;
    },
  };
}
