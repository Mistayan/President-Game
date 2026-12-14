/**
 * Pure reactive state store for Card Arena (zero DOM dependencies).
 */

export class GameStore {
  constructor(initialRendererId = "2d") {
    this.catalog = [];
    this.rooms = [];
    this.session = null;
    this.state = null;
    this.selection = new Set();
    this.rendererId = initialRendererId;
    this.error = null;
    this.lastEventSeq = 0;
    this.muted = false;

    this._listeners = new Set();
    this._eventListeners = new Set();
  }

  subscribe(fn) {
    this._listeners.add(fn);
    return () => this._listeners.delete(fn);
  }

  subscribeEvents(fn) {
    this._eventListeners.add(fn);
    return () => this._eventListeners.delete(fn);
  }

  _notify() {
    for (const fn of this._listeners) {
      fn(this);
    }
  }

  setCatalog(games) {
    this.catalog = Array.isArray(games) ? games : [];
    this._notify();
  }

  setRooms(rooms) {
    this.rooms = Array.isArray(rooms) ? rooms : [];
    this._notify();
  }

  setSession(session) {
    this.session = session || null;
    if (!session) {
      this.state = null;
      this.selection.clear();
      this.lastEventSeq = 0;
    }
    this._notify();
  }

  setRendererId(id) {
    if (this.rendererId === id) return;
    this.rendererId = id;
    this._notify();
  }

  setMuted(muted) {
    this.muted = Boolean(muted);
    this._notify();
  }

  setError(message) {
    this.error = message || null;
    this._notify();
  }

  clearSelection() {
    if (this.selection.size === 0) return;
    this.selection.clear();
    this._notify();
  }

  /**
   * Apply a server-authoritative snapshot, ignoring stale stateVersion updates.
   * @param {object} nextState
   * @returns {boolean} true if applied
   */
  applyState(nextState) {
    if (!nextState || typeof nextState !== "object") return false;
    if (
      this.state &&
      this.state.roomId === nextState.roomId &&
      typeof nextState.stateVersion === "number" &&
      nextState.stateVersion < this.state.stateVersion
    ) {
      return false;
    }

    const prevPhase = this.state?.phase;
    const prevRoomId = this.state?.roomId;
    this.state = nextState;

    if (prevRoomId !== nextState.roomId) {
      this.lastEventSeq = 0;
      this.selection.clear();
    }

    // Prune cards no longer in player's hand, or reset selection on phase change
    const handIds = new Set((nextState.self?.hand || []).map((c) => c.id));
    if (prevPhase !== nextState.phase) {
      this.selection.clear();
    } else {
      for (const id of [...this.selection]) {
        if (!handIds.has(id)) {
          this.selection.delete(id);
        }
      }
    }

    // Extract strictly unseen incremental events for animations & SFX
    const incomingEvents = Array.isArray(nextState.events) ? nextState.events : [];
    const newEvents = incomingEvents.filter((ev) => ev.seq > this.lastEventSeq);
    if (newEvents.length > 0) {
      this.lastEventSeq = newEvents[newEvents.length - 1].seq;
      for (const fn of this._eventListeners) {
        fn(newEvents, nextState);
      }
    }

    this._notify();
    return true;
  }

  /**
   * Rotate seats clockwise so local player always sits at index 0 (bottom-center).
   * Spectators / anonymous viewers receive seat 0..N-1 in server order.
   */
  getPerspectiveSeats() {
    const players = this.state?.players || [];
    if (!players.length) return [];
    const selfId = this.state?.self?.playerId;
    const selfIndex = players.findIndex((p) => p.playerId === selfId);
    if (selfIndex <= 0) return [...players];
    return [...players.slice(selfIndex), ...players.slice(0, selfIndex)];
  }

  /**
   * Smart client-side selection helper (server still validates every play authoritatively).
   */
  toggleCardSelection(cardId) {
    const state = this.state;
    if (!state) return;
    const hand = state.self?.hand || [];
    const targetCard = hand.find((c) => c.id === cardId);
    if (!targetCard) return;

    if (this.selection.has(cardId)) {
      this.selection.delete(cardId);
      this._notify();
      return;
    }

    const legal = state.self?.legalActions || {};

    if (state.phase === "EXCHANGE") {
      const limit = legal.mustGiveCount || 0;
      if (limit <= 0) return;
      if (this.selection.size >= limit) {
        const first = this.selection.values().next().value;
        this.selection.delete(first);
      }
      this.selection.add(cardId);
      this._notify();
      return;
    }

    if (state.phase === "PLAYING") {
      // Switch rank automatically when picking a card of another rank
      const selectedCards = hand.filter((c) => this.selection.has(c.id));
      if (selectedCards.length > 0 && selectedCards[0].rank !== targetCard.rank) {
        this.selection.clear();
      }

      const maxPick = legal.requiredCards > 0 ? legal.requiredCards : 4;
      if (this.selection.size >= maxPick) {
        const first = this.selection.values().next().value;
        this.selection.delete(first);
      }
      this.selection.add(cardId);
      this._notify();
    }
  }

  getSelectedCardIds() {
    return [...this.selection];
  }

  /**
   * Visual affordance check matching server legalActions hints.
   */
  getSelectionValidity() {
    const state = this.state;
    if (!state) return { ready: false, reason: "" };
    const legal = state.self?.legalActions || {};
    const selected = this.getSelectedCardIds();

    if (state.phase === "EXCHANGE") {
      if (!legal.mustGiveCount) return { ready: false, reason: "" };
      if (selected.length !== legal.mustGiveCount) {
        return {
          ready: false,
          reason: `Sélectionnez ${legal.mustGiveCount} carte(s)`,
        };
      }
      return { ready: true, reason: "Prêt pour l'échange" };
    }

    if (state.phase === "PLAYING") {
      if (!legal.isYourTurn) return { ready: false, reason: "Attendez votre tour" };
      if (selected.length === 0) return { ready: false, reason: "Choisissez des cartes" };

      const hand = state.self?.hand || [];
      const chosen = hand.filter((c) => this.selection.has(c.id));
      const sameRank = chosen.every((c) => c.rank === chosen[0].rank);
      if (!sameRank) return { ready: false, reason: "Même valeur requise" };

      if (legal.requiredCards > 0 && chosen.length !== legal.requiredCards) {
        return {
          ready: false,
          reason: `${legal.requiredCards} carte(s) requise(s)`,
        };
      }

      const playableSet = new Set(legal.playableCardIds || []);
      if (!chosen.every((c) => playableSet.has(c.id))) {
        return { ready: false, reason: "Trop faible pour le pli" };
      }
      return { ready: true, reason: `Jouer ${chosen.length} × ${chosen[0].rank}` };
    }

    return { ready: false, reason: "" };
  }
}
