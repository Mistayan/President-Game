import { clearNode, el } from "./dom.js";

/**
 * Floating table HUD overlay: top bar, context-sensitive action dock,
 * rules drawer, collapsible chat/event feed, and game-over podium modal.
 */
export class HudOverlay {
  constructor(
    container,
    {
      onLeave,
      onStartGame,
      onConfigure,
      onPlay,
      onFold,
      onGive,
      onClearSelection,
      onSendChat,
      onToggleMute,
      onRendererChange,
      onCopyInvite,
    }
  ) {
    this.container = container;
    this.callbacks = {
      onLeave,
      onStartGame,
      onConfigure,
      onPlay,
      onFold,
      onGive,
      onClearSelection,
      onSendChat,
      onToggleMute,
      onRendererChange,
      onCopyInvite,
    };

    this._mounted = false;
    this._drawerOpen = false;
    this._rulesOpen = false;
    this._timerHandle = null;

    this._root = null;
    this._topBar = null;
    this._dock = null;
    this._drawer = null;
    this._feedList = null;
    this._modalLayer = null;
    this._toastEl = null;
    this._toastTimer = null;
    this._countdownBar = null;
    this._latestState = null;
  }

  _buildIfNeeded() {
    if (this._mounted) return;
    this._mounted = true;

    this._topBar = el("header", { className: "hud-topbar" });
    this._dock = el("footer", { className: "hud-dock" });
    this._feedList = el("div", { className: "feed-list" });
    this._modalLayer = el("div", { className: "hud-modal-layer hidden" });
    this._toastEl = el("div", { className: "hud-toast hidden", role: "alert" });

    const chatInput = el("input", {
      type: "text",
      className: "input-field input-sm",
      placeholder: "Envoyer un message...",
      maxlength: "200",
    });

    const chatForm = el(
      "form",
      {
        className: "chat-form",
        onSubmit: (e) => {
          e.preventDefault();
          const txt = chatInput.value.trim();
          if (!txt) return;
          chatInput.value = "";
          this.callbacks.onSendChat(txt);
        },
      },
      chatInput,
      el("button", { type: "submit", className: "btn btn-accent btn-sm" }, "Envoyer")
    );

    this._drawer = el(
      "aside",
      { className: "hud-drawer closed" },
      el(
        "div",
        { className: "drawer-head" },
        el("strong", null, "Journal & Chat"),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-ghost btn-sm",
            onClick: () => {
              this._drawerOpen = false;
              this._drawer.classList.add("closed");
            },
          },
          "Fermer"
        )
      ),
      this._feedList,
      chatForm
    );

    this._root = el(
      "div",
      { className: "hud-wrapper hidden" },
      this._topBar,
      this._toastEl,
      this._drawer,
      this._dock,
      this._modalLayer
    );

    this.container.appendChild(this._root);

    this._timerHandle = setInterval(() => this._refreshCountdown(), 250);
  }

  showToast(message) {
    this._buildIfNeeded();
    if (!message) {
      this._toastEl.classList.add("hidden");
      return;
    }
    this._toastEl.textContent = message;
    this._toastEl.classList.remove("hidden");
    if (this._toastTimer) clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => {
      if (this._toastEl) this._toastEl.classList.add("hidden");
    }, 3500);
  }

  render(store, availableRenderers) {
    this._buildIfNeeded();
    const state = store.state;
    this._latestState = state;

    if (!state) {
      this._root.classList.add("hidden");
      return;
    }
    this._root.classList.remove("hidden");

    this._renderTopBar(store, state, availableRenderers);
    this._renderDock(store, state);
    this._renderFeed(state);
    this._renderModal(store, state);
    this._refreshCountdown();
  }

  _renderTopBar(store, state, availableRenderers) {
    clearNode(this._topBar);

    const rendererSelect =
      availableRenderers.length > 1
        ? el(
            "select",
            {
              className: "select-pill",
              "aria-label": "Moteur de rendu",
              onChange: (e) => this.callbacks.onRendererChange(e.target.value),
            },
            ...availableRenderers.map((r) =>
              el(
                "option",
                { value: r.id, selected: r.id === store.rendererId },
                `Rendu : ${r.label}`
              )
            )
          )
        : null;

    this._topBar.appendChild(
      el(
        "div",
        { className: "topbar-group" },
        el("span", { className: "brand-pill" }, state.gameMeta?.name || state.gameType),
        el("span", { className: "room-pill" }, `Salon ${state.roomId}`),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-ghost btn-sm",
            onClick: () => this.callbacks.onCopyInvite(state.roomId),
          },
          "Copier lien"
        ),
        state.phase === "PLAYING"
          ? el("span", { className: "meta-chip" }, `Pli #${state.trickNumber}`)
          : null,
        state.revolution
          ? el("span", { className: "meta-chip chip-rev" }, "RÉVOLUTION")
          : null
      )
    );

    this._topBar.appendChild(
      el(
        "div",
        { className: "topbar-group" },
        rendererSelect,
        el(
          "button",
          {
            type: "button",
            className: "btn btn-ghost btn-sm",
            onClick: () => {
              this._rulesOpen = !this._rulesOpen;
              this._renderModal(store, state);
            },
          },
          "Règles"
        ),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-ghost btn-sm",
            onClick: () => {
              this._drawerOpen = !this._drawerOpen;
              this._drawer.classList.toggle("closed", !this._drawerOpen);
            },
          },
          "Journal & Chat"
        ),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-ghost btn-sm",
            onClick: () => this.callbacks.onToggleMute(),
          },
          store.muted ? "Son : OFF" : "Son : ON"
        ),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-danger btn-sm",
            onClick: () => this.callbacks.onLeave(),
          },
          "Quitter"
        )
      )
    );
  }

  _renderDock(store, state) {
    clearNode(this._dock);
    const isHost = Boolean(state.self?.isHost);
    const isSpectator = state.self?.role !== "player";
    const legal = state.self?.legalActions || {};

    if (state.phase === "LOBBY") {
      const total = state.players?.length || 0;
      const minP = state.gameMeta?.minPlayers || 2;
      const maxP = state.gameMeta?.maxPlayers || 6;
      const humansCount = (state.players || []).filter((p) => p.isHuman).length;
      const maxAi = Math.max(0, maxP - humansCount);

      const gameSelect = isHost
        ? el(
            "select",
            {
              className: "select-pill",
              onChange: (e) => this.callbacks.onConfigure({ gameType: e.target.value }),
            },
            ...(store.catalog || []).map((g) =>
              el("option", { value: g.id, selected: g.id === state.gameType }, g.name)
            )
          )
        : null;

      const aiPicker = isHost
        ? el(
            "label",
            { className: "dock-inline" },
            "IA :",
            el(
              "select",
              {
                className: "select-pill",
                onChange: (e) =>
                  this.callbacks.onConfigure({ aiCount: Number.parseInt(e.target.value, 10) }),
              },
              ...Array.from({ length: maxAi + 1 }, (_, i) =>
                el("option", { value: String(i), selected: i === state.aiCount }, String(i))
              )
            )
          )
        : null;

      this._dock.appendChild(
        el(
          "div",
          { className: "dock-bar" },
          el(
            "div",
            { className: "dock-status" },
            `${total}/${maxP} joueurs • En attente du lancement${
              total < minP ? ` (minimum ${minP})` : ""
            }`
          ),
          isHost
            ? el(
                "div",
                { className: "dock-controls" },
                gameSelect,
                aiPicker,
                el(
                  "button",
                  {
                    type: "button",
                    className: "btn btn-primary",
                    disabled: total < minP || total > maxP,
                    onClick: () => this.callbacks.onStartGame(false),
                  },
                  "Lancer la partie"
                )
              )
            : el("div", { className: "dock-hint" }, "L'hôte configure la partie...")
        )
      );
      return;
    }

    if (state.phase === "EXCHANGE") {
      const count = legal.mustGiveCount || 0;
      const validity = store.getSelectionValidity();
      this._dock.appendChild(
        el(
          "div",
          { className: "dock-bar" },
          el(
            "div",
            { className: "dock-status" },
            count > 0
              ? `Échange : sélectionnez ${count} carte(s) à donner à ${legal.giveToName}`
              : "Échange de cartes en cours entre les rangs..."
          ),
          count > 0
            ? el(
                "div",
                { className: "dock-controls" },
                el(
                  "button",
                  {
                    type: "button",
                    className: "btn btn-primary",
                    disabled: !validity.ready,
                    onClick: () => this.callbacks.onGive(store.getSelectedCardIds()),
                  },
                  `Confirmer (${store.selection.size}/${count})`
                )
              )
            : null
        )
      );
      return;
    }

    if (state.phase === "PLAYING") {
      if (isSpectator) {
        this._dock.appendChild(
          el(
            "div",
            { className: "dock-bar" },
            el("div", { className: "dock-status" }, "Mode spectateur — table en direct")
          )
        );
        return;
      }

      const activePlayer = (state.players || []).find((p) => p.isCurrentTurn);
      const validity = store.getSelectionValidity();
      this._countdownBar = el("div", { className: "turn-progress-fill" });

      this._dock.appendChild(
        el(
          "div",
          { className: "dock-bar" },
          el(
            "div",
            { className: "dock-status-col" },
            el(
              "div",
              { className: "dock-status" },
              legal.isYourTurn
                ? `À vous de jouer ! ${validity.reason ? `• ${validity.reason}` : ""}`
                : `Tour de ${activePlayer?.name || "..."}`
            ),
            el("div", { className: "turn-progress-track" }, this._countdownBar)
          ),
          el(
            "div",
            { className: "dock-controls" },
            el(
              "button",
              {
                type: "button",
                className: "btn btn-ghost",
                disabled: store.selection.size === 0,
                onClick: () => this.callbacks.onClearSelection(),
              },
              "Effacer"
            ),
            el(
              "button",
              {
                type: "button",
                className: "btn btn-accent",
                disabled: !legal.isYourTurn || !legal.canFold,
                onClick: () => this.callbacks.onFold(),
              },
              "Passer"
            ),
            el(
              "button",
              {
                type: "button",
                className: "btn btn-primary",
                disabled: !legal.isYourTurn || !validity.ready,
                onClick: () => this.callbacks.onPlay(store.getSelectedCardIds()),
              },
              store.selection.size > 0
                ? `Jouer (${store.selection.size})`
                : "Jouer"
            )
          )
        )
      );
      return;
    }

    if (state.phase === "GAME_OVER") {
      this._dock.appendChild(
        el(
          "div",
          { className: "dock-bar" },
          el("div", { className: "dock-status" }, "Manche terminée"),
          isHost
            ? el(
                "div",
                { className: "dock-controls" },
                el(
                  "button",
                  {
                    type: "button",
                    className: "btn btn-primary",
                    onClick: () => this.callbacks.onStartGame(true),
                  },
                  state.gameMeta?.supportsExchanges
                    ? "Revanche (avec échanges)"
                    : "Revanche"
                )
              )
            : el("div", { className: "dock-hint" }, "En attente de l'hôte pour la revanche...")
        )
      );
    }
  }

  _refreshCountdown() {
    if (!this._countdownBar || !this._latestState) return;
    const deadline = this._latestState.turnDeadline;
    const total = this._latestState.turnTimeoutSec || 45;
    if (!deadline || this._latestState.phase !== "PLAYING") {
      this._countdownBar.style.width = "0%";
      return;
    }
    const remaining = Math.max(0, deadline - Date.now() / 1000);
    const pct = Math.min(100, Math.max(0, (remaining / total) * 100));
    this._countdownBar.style.width = `${pct.toFixed(1)}%`;
    this._countdownBar.classList.toggle("is-urgent", remaining <= 8);
  }

  _renderFeed(state) {
    clearNode(this._feedList);
    const events = (state.events || []).slice(-35);
    for (const ev of events) {
      const formatted = this._formatEvent(ev);
      if (!formatted) continue;
      this._feedList.appendChild(
        el(
          "div",
          { className: `feed-item feed-${formatted.kind}` },
          formatted.sender
            ? el("strong", { className: "feed-sender" }, `${formatted.sender} : `)
            : null,
          formatted.text
        )
      );
    }
    this._feedList.scrollTop = this._feedList.scrollHeight;
  }

  _formatEvent(ev) {
    const p = ev.payload || {};
    switch (ev.type) {
      case "CHAT_MESSAGE":
        return { kind: "chat", sender: p.senderName, text: p.text };
      case "CARDS_PLAYED": {
        const label = (p.cards || []).map((c) => `${c.rank}${c.symbol}`).join(" ");
        return { kind: "play", text: `${p.playerName} joue ${label}` };
      }
      case "PLAYER_FOLDED":
        return { kind: "fold", text: `${p.playerName} passe.` };
      case "ROUND_CLEARED":
        return { kind: "round", text: `Pli remporté par ${p.winnerName}.` };
      case "REVOLUTION_TRIGGERED":
        return {
          kind: "rev",
          text: p.revolution ? "RÉVOLUTION ! Hiérarchie inversée." : "Fin de la Révolution !",
        };
      case "TA_GUEULE_TRIGGERED":
        return { kind: "warn", text: `TA GUEULE ! ${p.skippedName} saute son tour.` };
      case "CARDS_EXCHANGED":
        if (Array.isArray(p.cards) && p.cards.length > 0) {
          const cardsStr = p.cards.map((c) => `${c.rank}${c.symbol}`).join(" ");
          return {
            kind: "exchange",
            text: `${p.fromName} donne ${cardsStr} à ${p.toName}.`,
          };
        }
        return {
          kind: "exchange",
          text: `${p.fromName} échange ${p.count} carte(s) avec ${p.toName}.`,
        };
      case "PLAYER_FINISHED":
        return {
          kind: "victory",
          text: p.won
            ? `${p.playerName} termine #${p.position} !`
            : `${p.playerName} finit sur la plus forte carte et perd !`,
        };
      case "PLAYER_JOINED":
        return { kind: "sys", text: `${p.name} rejoint la table.` };
      case "PLAYER_LEFT":
        return { kind: "sys", text: `${p.name} quitte la table.` };
      case "PLAYER_RECONNECTED":
        return { kind: "sys", text: `${p.name} est de retour.` };
      default:
        return null;
    }
  }

  _renderModal(store, state) {
    clearNode(this._modalLayer);

    if (this._rulesOpen) {
      const schema = state.gameMeta?.rulesSchema || [];
      const editable = state.phase === "LOBBY" && Boolean(state.self?.isHost);
      const list = el("div", { className: "rules-modal-list" });
      for (const field of schema) {
        const val = state.rules?.[field.key];
        if (field.type === "boolean") {
          list.appendChild(
            el(
              "label",
              { className: "rule-toggle" },
              el("input", {
                type: "checkbox",
                checked: Boolean(val),
                disabled: !editable,
                onChange: (e) =>
                  this.callbacks.onConfigure({ rules: { [field.key]: e.target.checked } }),
              }),
              el(
                "span",
                { className: "rule-text" },
                el("strong", null, field.label),
                el("small", null, field.description)
              )
            )
          );
        } else if (field.type === "integer") {
          list.appendChild(
            el(
              "label",
              { className: "rule-number" },
              el(
                "span",
                { className: "rule-text" },
                el("strong", null, field.label),
                el("small", null, field.description)
              ),
              el("input", {
                type: "number",
                className: "input-field input-sm",
                min: String(field.min ?? 1),
                max: String(field.max ?? 300),
                value: String(val ?? field.default),
                disabled: !editable,
                onChange: (e) => {
                  const num = Number.parseInt(e.target.value, 10);
                  if (!Number.isNaN(num)) {
                    this.callbacks.onConfigure({ rules: { [field.key]: num } });
                  }
                },
              })
            )
          );
        }
      }

      this._modalLayer.classList.remove("hidden");
      this._modalLayer.appendChild(
        el(
          "div",
          { className: "modal-card" },
          el(
            "div",
            { className: "modal-head" },
            el("h3", null, `Règles — ${state.gameMeta?.name || state.gameType}`),
            el(
              "button",
              {
                type: "button",
                className: "btn btn-ghost btn-sm",
                onClick: () => {
                  this._rulesOpen = false;
                  this._renderModal(store, state);
                },
              },
              "Fermer"
            )
          ),
          !editable
            ? el("p", { className: "modal-note" }, "Lecture seule pendant la partie (modifiable par l'hôte en salon).")
            : null,
          list
        )
      );
      return;
    }

    if (state.phase === "GAME_OVER" && Array.isArray(state.winners) && state.winners.length > 0) {
      this._modalLayer.classList.remove("hidden");
      const rows = state.winners.map((w) =>
        el(
          "div",
          { className: `podium-row rank-${w.rank}` },
          el("span", { className: "podium-pos" }, `#${w.rank}`),
          el("span", { className: "podium-name" }, w.player),
          w.grade ? el("span", { className: "podium-grade" }, w.grade) : null,
          el("span", { className: "podium-meta" }, `Pli ${w.round || "-"}`)
        )
      );

      this._modalLayer.appendChild(
        el(
          "div",
          { className: "modal-card podium-card" },
          el("h3", { className: "podium-title" }, "Classement de la manche"),
          el("div", { className: "podium-list" }, rows),
          el(
            "div",
            { className: "modal-actions" },
            state.self?.isHost
              ? el(
                  "button",
                  {
                    type: "button",
                    className: "btn btn-primary",
                    onClick: () => this.callbacks.onStartGame(true),
                  },
                  state.gameMeta?.supportsExchanges
                    ? "Revanche (avec échanges)"
                    : "Revanche"
                )
              : el("span", { className: "dock-hint" }, "En attente de l'hôte..."),
            el(
              "button",
              {
                type: "button",
                className: "btn btn-danger",
                onClick: () => this.callbacks.onLeave(),
              },
              "Quitter la table"
            )
          )
        )
      );
      return;
    }

    this._modalLayer.classList.add("hidden");
  }
}
