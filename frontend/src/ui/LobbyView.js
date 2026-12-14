import { clearNode, el } from "./dom.js";

/**
 * Lobby screen: generic game catalog selector, dynamic rules builder, and multiplayer room browser.
 */
export class LobbyView {
  constructor(container, { onCreateRoom, onJoinRoom, onRefreshRooms, initialRoomCode = "" }) {
    this.container = container;
    this.onCreateRoom = onCreateRoom;
    this.onJoinRoom = onJoinRoom;
    this.onRefreshRooms = onRefreshRooms;

    this.selectedGameId = "president";
    this.playerName = "";
    this.roomName = "";
    this.joinCode = initialRoomCode || "";
    this.aiCount = 3;
    this.rulesDraft = {};
    this._catalog = [];
    this._rooms = [];
    this._mounted = false;

    this._root = null;
    this._variantsContainer = null;
    this._rulesContainer = null;
    this._roomsContainer = null;
    this._aiInput = null;
    this._aiLabel = null;
  }

  _buildIfNeeded() {
    if (this._mounted) return;
    this._mounted = true;

    const nameInput = el("input", {
      type: "text",
      className: "input-field",
      placeholder: "Votre pseudo (ex: Mistayan)",
      maxlength: "28",
      value: this.playerName,
      onInput: (e) => {
        this.playerName = e.target.value;
      },
    });

    const roomInput = el("input", {
      type: "text",
      className: "input-field",
      placeholder: "Nom de la table (optionnel)",
      maxlength: "28",
      value: this.roomName,
      onInput: (e) => {
        this.roomName = e.target.value;
      },
    });

    this._aiLabel = el("span", { className: "field-value-pill" }, String(this.aiCount));
    this._aiInput = el("input", {
      type: "range",
      min: "0",
      max: "5",
      value: String(this.aiCount),
      onInput: (e) => {
        this.aiCount = Number(e.target.value);
        this._aiLabel.textContent = String(this.aiCount);
      },
    });

    this._variantsContainer = el("div", { className: "variants-grid" });
    this._rulesContainer = el("div", { className: "rules-grid" });
    this._roomsContainer = el("div", { className: "rooms-list" });

    const joinInput = el("input", {
      type: "text",
      className: "input-field code-input",
      placeholder: "CODE (ex: A7K2M9)",
      maxlength: "10",
      value: this.joinCode,
      onInput: (e) => {
        this.joinCode = e.target.value.toUpperCase();
        e.target.value = this.joinCode;
      },
    });

    const createBtn = el(
      "button",
      {
        type: "button",
        className: "btn btn-primary btn-lg",
        onClick: () =>
          this.onCreateRoom({
            playerName: this.playerName.trim() || "Joueur",
            roomName: this.roomName.trim() || undefined,
            gameType: this.selectedGameId,
            aiCount: this.aiCount,
            rules: { ...this.rulesDraft },
          }),
      },
      "Créer la table & Entrer"
    );

    const joinBtn = el(
      "button",
      {
        type: "button",
        className: "btn btn-accent",
        onClick: () =>
          this.onJoinRoom({
            roomId: this.joinCode.trim(),
            playerName: this.playerName.trim() || "Joueur",
            spectate: false,
          }),
      },
      "Rejoindre"
    );

    const spectateBtn = el(
      "button",
      {
        type: "button",
        className: "btn btn-ghost",
        onClick: () =>
          this.onJoinRoom({
            roomId: this.joinCode.trim(),
            playerName: this.playerName.trim() || "Spectateur",
            spectate: true,
          }),
      },
      "Observer"
    );

    this._root = el(
      "div",
      { className: "lobby-overlay" },
      el(
        "div",
        { className: "lobby-panel" },
        el(
          "header",
          { className: "lobby-hero" },
          el(
            "div",
            null,
            el("div", { className: "hero-kicker" }, "MOTEUR SERVEUR-AUTORITAIRE MULTIJOUEUR"),
            el("h1", { className: "hero-title" }, "Card Arena"),
            el(
              "p",
              { className: "hero-sub" },
              "Plateforme de jeux de cartes extensible — chaque coup et chaque règle sont arbitrés côté serveur."
            )
          )
        ),
        el(
          "div",
          { className: "lobby-columns" },
          el(
            "section",
            { className: "lobby-card" },
            el("h2", { className: "section-title" }, "1. Identité & Type de jeu"),
            el("label", { className: "field-label" }, "Votre pseudo", nameInput),
            el("label", { className: "field-label" }, "Nom du salon", roomInput),
            el("div", { className: "field-label" }, "Choisir un jeu", this._variantsContainer),
            el(
              "div",
              { className: "field-row" },
              el("span", { className: "field-label-inline" }, "Joueurs IA initiaux"),
              this._aiInput,
              this._aiLabel
            ),
            el(
              "details",
              { className: "rules-accordion" },
              el("summary", null, "Personnaliser les règles de la table"),
              this._rulesContainer
            ),
            el("div", { className: "lobby-actions" }, createBtn)
          ),
          el(
            "section",
            { className: "lobby-card" },
            el(
              "div",
              { className: "section-head-row" },
              el("h2", { className: "section-title" }, "2. Rejoindre une table"),
              el(
                "button",
                {
                  type: "button",
                  className: "btn btn-ghost btn-sm",
                  onClick: () => this.onRefreshRooms(),
                },
                "Actualiser"
              )
            ),
            el("div", { className: "join-code-bar" }, joinInput, joinBtn, spectateBtn),
            el("div", { className: "rooms-subhead" }, "Salons actifs sur le serveur"),
            this._roomsContainer
          )
        )
      )
    );

    this.container.appendChild(this._root);
  }

  _activeSpec() {
    return this._catalog.find((g) => g.id === this.selectedGameId) || this._catalog[0] || null;
  }

  _syncRulesDraft(spec, resetDefaults = false) {
    if (!spec) return;
    const next = {};
    for (const field of spec.rulesSchema || []) {
      if (!resetDefaults && field.key in this.rulesDraft) {
        next[field.key] = this.rulesDraft[field.key];
      } else {
        next[field.key] = field.default;
      }
    }
    this.rulesDraft = next;

    const maxAi = Math.max(0, (spec.maxPlayers || 6) - 1);
    if (resetDefaults) {
      this.aiCount = Math.min(spec.defaultAi ?? 3, maxAi);
    } else {
      this.aiCount = Math.min(this.aiCount, maxAi);
    }
    if (this._aiInput) {
      this._aiInput.max = String(maxAi);
      this._aiInput.value = String(this.aiCount);
      this._aiLabel.textContent = String(this.aiCount);
    }
  }

  render(catalog, rooms, visible) {
    if (!visible) {
      if (this._root) this._root.classList.add("hidden");
      return;
    }
    this._buildIfNeeded();
    this._root.classList.remove("hidden");

    const catalogChanged = this._catalog !== catalog;
    if (catalogChanged) {
      this._catalog = catalog || [];
      if (this._catalog.length && !this._catalog.some((g) => g.id === this.selectedGameId)) {
        this.selectedGameId = this._catalog[0].id;
      }
      this._syncRulesDraft(this._activeSpec(), Object.keys(this.rulesDraft).length === 0);
      this._renderVariants();
      this._renderRulesSchema();
    }

    this._rooms = rooms || [];
    this._renderRooms();
  }

  _renderVariants() {
    clearNode(this._variantsContainer);
    for (const spec of this._catalog) {
      const active = spec.id === this.selectedGameId;
      const card = el(
        "button",
        {
          type: "button",
          className: `variant-card ${active ? "is-active" : ""}`,
          onClick: () => {
            this.selectedGameId = spec.id;
            this._syncRulesDraft(spec, true);
            this._renderVariants();
            this._renderRulesSchema();
          },
        },
        el("div", { className: "variant-title" }, spec.name),
        el("div", { className: "variant-sub" }, spec.subtitle),
        el(
          "div",
          { className: "variant-meta" },
          `${spec.minPlayers}-${spec.maxPlayers} joueurs${
            spec.supportsRevolution ? " • Révolution" : ""
          }${spec.supportsRanks ? " • Rangs" : ""}`
        )
      );
      this._variantsContainer.appendChild(card);
    }
  }

  _renderRulesSchema() {
    clearNode(this._rulesContainer);
    const spec = this._activeSpec();
    if (!spec) return;

    for (const field of spec.rulesSchema || []) {
      if (field.type === "boolean") {
        const cb = el("input", {
          type: "checkbox",
          checked: Boolean(this.rulesDraft[field.key]),
          onChange: (e) => {
            this.rulesDraft[field.key] = e.target.checked;
          },
        });
        this._rulesContainer.appendChild(
          el(
            "label",
            { className: "rule-toggle", title: field.description },
            cb,
            el(
              "span",
              { className: "rule-text" },
              el("strong", null, field.label),
              el("small", null, field.description)
            )
          )
        );
      } else if (field.type === "integer") {
        const num = el("input", {
          type: "number",
          className: "input-field input-sm",
          min: String(field.min ?? 1),
          max: String(field.max ?? 300),
          value: String(this.rulesDraft[field.key] ?? field.default),
          onChange: (e) => {
            const parsed = Number.parseInt(e.target.value, 10);
            if (!Number.isNaN(parsed)) {
              const clamped = Math.max(
                field.min ?? 1,
                Math.min(field.max ?? 300, parsed)
              );
              this.rulesDraft[field.key] = clamped;
              e.target.value = String(clamped);
            }
          },
        });
        this._rulesContainer.appendChild(
          el(
            "label",
            { className: "rule-number", title: field.description },
            el(
              "span",
              { className: "rule-text" },
              el("strong", null, field.label),
              el("small", null, field.description)
            ),
            num
          )
        );
      }
    }
  }

  _renderRooms() {
    clearNode(this._roomsContainer);
    if (!this._rooms.length) {
      this._roomsContainer.appendChild(
        el("div", { className: "empty-rooms" }, "Aucune table active. Créez-en une à gauche !")
      );
      return;
    }

    for (const r of this._rooms) {
      const row = el(
        "div",
        { className: "room-row" },
        el(
          "div",
          { className: "room-info" },
          el(
            "div",
            { className: "room-name" },
            `${r.roomName} `,
            el("span", { className: "room-code-tag" }, r.roomId)
          ),
          el(
            "div",
            { className: "room-details" },
            `${r.gameName} • ${r.playerCount}/${r.maxPlayers} joueurs • ${
              r.phase === "LOBBY" ? "En attente" : "En cours"
            }`
          )
        ),
        el(
          "div",
          { className: "room-btns" },
          r.canJoin
            ? el(
                "button",
                {
                  type: "button",
                  className: "btn btn-accent btn-sm",
                  onClick: () =>
                    this.onJoinRoom({
                      roomId: r.roomId,
                      playerName: this.playerName.trim() || "Joueur",
                      spectate: false,
                    }),
                },
                "Rejoindre"
              )
            : null,
          el(
            "button",
            {
              type: "button",
              className: "btn btn-ghost btn-sm",
              onClick: () =>
                this.onJoinRoom({
                  roomId: r.roomId,
                  playerName: this.playerName.trim() || "Spectateur",
                  spectate: true,
                }),
            },
            "Observer"
          )
        )
      );
      this._roomsContainer.appendChild(row);
    }
  }
}
