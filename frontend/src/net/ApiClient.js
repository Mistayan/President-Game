/**
 * Authoritative HTTP + Server-Sent Events client.
 * Session credentials live in sessionStorage so multiple tabs act as distinct players.
 */

const SESSION_KEY = "card_arena_session_v1";

export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export class ApiClient {
  constructor(baseUrl = "", storage = globalThis.sessionStorage) {
    this.baseUrl = baseUrl;
    this.storage = storage || null;
    this.session = this._loadSession();
    this._eventSource = null;
    this._pollTimer = null;
    this._reconnectTimer = null;
    this._streamRoomId = null;
  }

  _loadSession() {
    if (!this.storage) return null;
    try {
      const raw = this.storage.getItem(SESSION_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (parsed && parsed.roomId && parsed.token) {
        return parsed;
      }
    } catch {
      return null;
    }
    return null;
  }

  _saveSession(session) {
    this.session = session;
    if (!this.storage) return;
    try {
      if (session) {
        this.storage.setItem(SESSION_KEY, JSON.stringify(session));
      } else {
        this.storage.removeItem(SESSION_KEY);
      }
    } catch {
      // Ignore storage quota errors
    }
  }

  clearSession() {
    this.disconnectStream();
    this._saveSession(null);
  }

  async _request(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
    }
    if (this.session?.token) {
      headers["X-Player-Token"] = this.session.token;
    }

    const res = await fetch(`${this.baseUrl}${path}`, {
      method: options.method || "GET",
      headers,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    });

    let payload = null;
    const ctype = res.headers.get("content-type") || "";
    if (ctype.includes("application/json")) {
      payload = await res.json();
    } else {
      const txt = await res.text();
      payload = txt ? { error: txt } : {};
    }

    if (!res.ok) {
      throw new ApiError(payload?.error || `Erreur HTTP ${res.status}`, res.status);
    }
    return payload;
  }

  async getCatalog() {
    return this._request("/api/catalog");
  }

  async listRooms() {
    return this._request("/api/rooms");
  }

  async createRoom({ playerName, gameType, aiCount, rules, roomName }) {
    const data = await this._request("/api/rooms", {
      method: "POST",
      body: { playerName, gameType, aiCount, rules, roomName },
    });
    this._saveSession({
      roomId: data.roomId,
      playerId: data.playerId,
      playerName: data.playerName,
      token: data.token,
      role: data.role,
    });
    return data;
  }

  async joinRoom(roomId, { playerName, spectate = false, token = null }) {
    const headers = {};
    if (token) headers["X-Player-Token"] = token;
    const data = await this._request(`/api/rooms/${encodeURIComponent(roomId)}/join`, {
      method: "POST",
      headers,
      body: { playerName, spectate, token },
    });
    this._saveSession({
      roomId: data.roomId,
      playerId: data.playerId,
      playerName: data.playerName,
      token: data.token,
      role: data.role,
    });
    return data;
  }

  async leaveRoom(roomId) {
    try {
      await this._request(`/api/rooms/${encodeURIComponent(roomId)}/leave`, {
        method: "POST",
        body: {},
      });
    } finally {
      this.clearSession();
    }
  }

  async getState(roomId) {
    return this._request(`/api/rooms/${encodeURIComponent(roomId)}/state`);
  }

  async configureRoom(roomId, patch) {
    return this._request(`/api/rooms/${encodeURIComponent(roomId)}/config`, {
      method: "POST",
      body: patch,
    });
  }

  async startGame(roomId, rematch = false) {
    return this._request(`/api/rooms/${encodeURIComponent(roomId)}/start`, {
      method: "POST",
      body: { rematch },
    });
  }

  async submitPlay(roomId, cardIds, expectedVersion) {
    return this._request(`/api/rooms/${encodeURIComponent(roomId)}/play`, {
      method: "POST",
      body: { cards: cardIds, expectedVersion },
    });
  }

  async submitFold(roomId, expectedVersion) {
    return this._request(`/api/rooms/${encodeURIComponent(roomId)}/fold`, {
      method: "POST",
      body: { expectedVersion },
    });
  }

  async submitGive(roomId, cardIds, expectedVersion) {
    return this._request(`/api/rooms/${encodeURIComponent(roomId)}/give`, {
      method: "POST",
      body: { cards: cardIds, expectedVersion },
    });
  }

  async sendChat(roomId, text) {
    return this._request(`/api/rooms/${encodeURIComponent(roomId)}/chat`, {
      method: "POST",
      body: { text },
    });
  }

  connectStream(roomId, { onState, onRoomClosed, onError }) {
    this.disconnectStream();
    this._streamRoomId = roomId;

    const tokenParam = this.session?.token
      ? `?token=${encodeURIComponent(this.session.token)}`
      : "";
    const url = `${this.baseUrl}/api/rooms/${encodeURIComponent(roomId)}/events${tokenParam}`;

    if (typeof EventSource === "undefined") {
      this._startFallbackPolling(roomId, onState, onError);
      return;
    }

    const es = new EventSource(url);
    this._eventSource = es;

    es.addEventListener("state", (ev) => {
      this._stopFallbackPolling();
      try {
        const snapshot = JSON.parse(ev.data);
        onState?.(snapshot);
      } catch {
        // Ignore malformed SSE chunk
      }
    });

    es.addEventListener("room_closed", () => {
      this.disconnectStream();
      onRoomClosed?.();
    });

    es.onerror = () => {
      // Browser EventSource retries automatically, but poll meanwhile as backup
      if (!this._pollTimer && this._streamRoomId === roomId) {
        this._startFallbackPolling(roomId, onState, onError);
      }
    };
  }

  _startFallbackPolling(roomId, onState, onError) {
    this._stopFallbackPolling();
    this._pollTimer = setInterval(async () => {
      if (this._streamRoomId !== roomId) return;
      try {
        const data = await this.getState(roomId);
        if (data?.state) onState?.(data.state);
      } catch (err) {
        onError?.(err);
      }
    }, 2000);
  }

  _stopFallbackPolling() {
    if (this._pollTimer) {
      clearInterval(this._pollTimer);
      this._pollTimer = null;
    }
  }

  disconnectStream() {
    this._streamRoomId = null;
    this._stopFallbackPolling();
    if (this._reconnectTimer) {
      clearTimeout(this._reconnectTimer);
      this._reconnectTimer = null;
    }
    if (this._eventSource) {
      this._eventSource.close();
      this._eventSource = null;
    }
  }
}
