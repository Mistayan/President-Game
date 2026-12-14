import { describeCard } from "../engine/CardDescriptor.js";
import { clearNode, el } from "../ui/dom.js";
import { RendererInterface } from "./RendererInterface.js";

const RANK_LABELS = {
  President: "👑 Président",
  "Vice-President": "🥈 Vice-Président",
  Neutre: "⚖️ Neutre",
  "Vice-Troufion": "🪨 Vice-Troufion",
  Troufion: "🪣 Troufion",
};

/**
 * Ergonomic 2.5D tabletop renderer implementing RendererInterface.
 */
export class Tabletop2DRenderer extends RendererInterface {
  constructor() {
    super();
    this._container = null;
    this._callbacks = {};
    this._root = null;
    this._opponentsLayer = null;
    this._centerZone = null;
    this._handZone = null;
    this._calloutEl = null;
    this._calloutTimer = null;
    this._theme = "president";
    this._revolution = false;
  }

  mount(containerEl, callbacks = {}) {
    this._container = containerEl;
    this._callbacks = callbacks;
    clearNode(containerEl);

    this._opponentsLayer = el("div", { className: "arena-opponents" });
    this._centerZone = el("div", { className: "arena-center" });
    this._handZone = el("div", { className: "arena-hand-dock" });
    this._calloutEl = el("div", { className: "arena-callout hidden", role: "status" });

    const felt = el(
      "div",
      { className: "arena-felt" },
      el("div", { className: "arena-felt-ring" }),
      this._opponentsLayer,
      this._centerZone,
      this._calloutEl
    );

    this._root = el(
      "div",
      { className: "tabletop-2d theme-president" },
      felt,
      this._handZone
    );
    containerEl.appendChild(this._root);
  }

  unmount() {
    if (this._calloutTimer) {
      clearTimeout(this._calloutTimer);
      this._calloutTimer = null;
    }
    if (this._container) {
      clearNode(this._container);
    }
    this._root = null;
    this._container = null;
  }

  setTheme(themeName = "president", isRevolution = false) {
    this._theme = themeName || "president";
    this._revolution = Boolean(isRevolution);
    if (!this._root) return;
    this._root.classList.toggle("theme-president", this._theme === "president");
    this._root.classList.toggle("theme-classic", this._theme !== "president");
    this._root.classList.toggle("is-revolution", this._revolution);
  }

  handleEvents(events) {
    if (!Array.isArray(events) || !this._calloutEl) return;
    for (const ev of events) {
      if (ev.type === "REVOLUTION_TRIGGERED") {
        this._showCallout(
          ev.payload?.revolution ? "RÉVOLUTION ! Ordre inversé" : "FIN DE RÉVOLUTION",
          "revolution"
        );
      } else if (ev.type === "TA_GUEULE_TRIGGERED") {
        this._showCallout(`TA GUEULE ! ${ev.payload?.skippedName || ""} passe`, "warning");
      } else if (ev.type === "ROUND_CLEARED") {
        this._showCallout(`Pli remporté par ${ev.payload?.winnerName || ""}`, "info");
      } else if (ev.type === "PLAYER_FINISHED") {
        const msg = ev.payload?.won
          ? `${ev.payload.playerName} a vidé sa main !`
          : `${ev.payload?.playerName} finit sur la plus forte carte !`;
        this._showCallout(msg, ev.payload?.won ? "victory" : "warning");
      }
    }
  }

  _showCallout(text, tone = "info") {
    if (!this._calloutEl) return;
    this._calloutEl.textContent = text;
    this._calloutEl.className = `arena-callout tone-${tone}`;
    if (this._calloutTimer) clearTimeout(this._calloutTimer);
    this._calloutTimer = setTimeout(() => {
      if (this._calloutEl) this._calloutEl.className = "arena-callout hidden";
    }, 2400);
  }

  renderState(snapshot, selectionSet = new Set(), perspectiveSeats = []) {
    if (!this._root) return;

    if (!snapshot) {
      this.setTheme("president", false);
      clearNode(this._opponentsLayer);
      clearNode(this._handZone);
      clearNode(this._centerZone);
      this._centerZone.appendChild(
        el(
          "div",
          { className: "arena-idle-emblem" },
          el("div", { className: "emblem-suits" }, "♠ ♥ ♣ ♦"),
          el("div", { className: "emblem-title" }, "CARD ARENA")
        )
      );
      return;
    }

    const theme = snapshot.gameMeta?.theme || "president";
    this.setTheme(theme, Boolean(snapshot.revolution));

    const deckSpec = snapshot.gameMeta?.deckSpec;
    const isSpectator = snapshot.self?.role !== "player";
    const opponents = isSpectator ? perspectiveSeats : perspectiveSeats.slice(1);
    const localSeat = !isSpectator ? perspectiveSeats[0] || null : null;

    this._renderOpponents(opponents, snapshot);
    this._renderCenterPile(snapshot, deckSpec);
    this._renderLocalHand(snapshot, localSeat, selectionSet, deckSpec);
  }

  _renderOpponents(opponents, snapshot) {
    clearNode(this._opponentsLayer);
    const count = opponents.length;
    opponents.forEach((seat, index) => {
      const ratio = count === 1 ? 0.5 : index / (count - 1);
      // Fan opponents gracefully along the upper elliptical arc (165 deg -> 15 deg)
      const angleDeg = count === 1 ? 90 : 162 - ratio * 144;
      const rad = (angleDeg * Math.PI) / 180;
      const xPct = 50 - Math.cos(rad) * 41;
      const yPct = 46 - Math.sin(rad) * 34;

      const cardBacksCount = Math.min(9, Math.max(0, seat.cardCount || 0));
      const backs = [];
      for (let i = 0; i < cardBacksCount; i++) {
        const offset = i - (cardBacksCount - 1) / 2;
        backs.push(
          el("span", {
            className: "mini-card-back",
            style: {
              transform: `translateX(${offset * 7}px) rotate(${offset * 4}deg)`,
            },
          })
        );
      }

      const statusChips = [];
      if (!seat.connected && seat.isHuman) {
        statusChips.push(el("span", { className: "seat-chip chip-warn" }, "Hors ligne"));
      } else if (seat.won) {
        statusChips.push(el("span", { className: "seat-chip chip-done" }, "Fini"));
      } else if (seat.skipReason === "TA_GUEULE" || seat.skipReason === "TA_GUEULE_SKIPPED") {
        statusChips.push(el("span", { className: "seat-chip chip-warn" }, "Ta Gueule"));
      } else if (seat.folded) {
        statusChips.push(el("span", { className: "seat-chip chip-muted" }, "Passé"));
      }

      const rankText = seat.rank ? RANK_LABELS[seat.rank] || seat.rank : null;
      const seatClasses = [
        "opponent-seat",
        seat.isCurrentTurn ? "is-turn" : "",
        seat.folded ? "is-folded" : "",
        seat.won ? "is-won" : "",
      ]
        .filter(Boolean)
        .join(" ");

      const seatEl = el(
        "div",
        {
          className: seatClasses,
          style: { left: `${xPct}%`, top: `${yPct}%` },
        },
        el(
          "div",
          { className: "seat-card" },
          el(
            "div",
            { className: "seat-header" },
            el("span", { className: "seat-avatar" }, (seat.name || "?").slice(0, 1).toUpperCase()),
            el(
              "div",
              { className: "seat-meta" },
              el("div", { className: "seat-name" }, seat.name),
              el(
                "div",
                { className: "seat-sub" },
                seat.isHuman ? (seat.isHost ? "Hôte" : "Joueur") : "IA",
                rankText ? ` • ${rankText}` : ""
              )
            ),
            el("span", { className: "seat-count-badge" }, String(seat.cardCount ?? 0))
          ),
          backs.length > 0 ? el("div", { className: "seat-backs" }, backs) : null,
          statusChips.length > 0 ? el("div", { className: "seat-chips" }, statusChips) : null
        )
      );

      this._opponentsLayer.appendChild(seatEl);
    });
  }

  _renderCenterPile(snapshot, deckSpec) {
    clearNode(this._centerZone);

    if (snapshot.phase === "LOBBY") {
      this._centerZone.appendChild(
        el(
          "div",
          { className: "arena-lobby-banner" },
          el("div", { className: "lobby-badge" }, snapshot.gameMeta?.name || "Jeu de Cartes"),
          el("div", { className: "lobby-room-title" }, snapshot.roomName || snapshot.roomId),
          el(
            "div",
            { className: "lobby-sub" },
            `${snapshot.players?.length || 0} / ${snapshot.gameMeta?.maxPlayers || 6} joueurs à la table`
          )
        )
      );
      return;
    }

    const orderList = snapshot.valuesOrder || [];
    const orderStr =
      orderList.length >= 2
        ? `${orderList[0]} → ${orderList[orderList.length - 1]}`
        : "";

    const infoPill = el(
      "div",
      { className: "pile-meta-bar" },
      el(
        "span",
        { className: "meta-pill" },
        snapshot.requiredCards > 0
          ? `Combo requis : ${snapshot.requiredCards}`
          : "Ouverture libre"
      ),
      orderStr
        ? el(
            "span",
            { className: `meta-pill ${snapshot.revolution ? "pill-rev" : ""}` },
            snapshot.revolution ? `RÉVOLUTION (${orderStr})` : `Force : ${orderStr}`
          )
        : null
    );

    const groups = snapshot.pileGroups || [];
    const visibleGroups = groups.slice(-4);
    const pileStack = el("div", { className: "pile-stack" });

    if (visibleGroups.length === 0) {
      pileStack.appendChild(
        el(
          "div",
          { className: "pile-empty" },
          snapshot.phase === "EXCHANGE" ? "Phase d'échange" : "Tapis libre — posez pour ouvrir"
        )
      );
    } else {
      visibleGroups.forEach((group, gIdx) => {
        const isTop = gIdx === visibleGroups.length - 1;
        const angle = ((gIdx % 3) - 1) * 5;
        const shiftY = (visibleGroups.length - 1 - gIdx) * -4;
        const groupRow = el(
          "div",
          {
            className: `pile-group ${isTop ? "is-top" : "is-under"}`,
            style: {
              transform: `translateY(${shiftY}px) rotate(${angle}deg)`,
              "z-index": String(gIdx + 1),
            },
          },
          ...(group.cards || []).map((rawCard) =>
            this._buildCardElement(describeCard(rawCard, deckSpec), { size: "md" })
          )
        );
        pileStack.appendChild(groupRow);
      });

      const lastGroup = visibleGroups[visibleGroups.length - 1];
      pileStack.appendChild(
        el("div", { className: "pile-owner-tag" }, `Dernier coup : ${lastGroup.playerName}`)
      );
    }

    this._centerZone.appendChild(infoPill);
    this._centerZone.appendChild(pileStack);
  }

  _renderLocalHand(snapshot, localSeat, selectionSet, deckSpec) {
    clearNode(this._handZone);
    const hand = snapshot.self?.hand || [];
    if (!hand.length) {
      if (localSeat) {
        this._handZone.appendChild(
          el(
            "div",
            { className: "hand-empty-pill" },
            localSeat.won ? "Vous avez terminé la manche !" : "Aucune carte en main"
          )
        );
      }
      return;
    }

    const legal = snapshot.self?.legalActions || {};
    const playableSet = new Set(legal.playableCardIds || []);
    const isMyTurn = Boolean(legal.isYourTurn);
    const total = hand.length;

    const localMeta = localSeat
      ? el(
          "div",
          { className: `local-seat-pill ${isMyTurn ? "is-turn" : ""}` },
          el("span", { className: "local-name" }, localSeat.name),
          localSeat.rank
            ? el("span", { className: "local-rank" }, RANK_LABELS[localSeat.rank] || localSeat.rank)
            : null,
          el("span", { className: "local-count" }, `${total} cartes`)
        )
      : null;

    const fan = el("div", { className: "hand-fan" });
    hand.forEach((rawCard, idx) => {
      const desc = describeCard(rawCard, deckSpec);
      const selected = selectionSet.has(desc.id);
      const playable = isMyTurn && playableSet.has(desc.id);
      const dimmed = isMyTurn && !playable && snapshot.phase === "PLAYING";

      const mid = (total - 1) / 2;
      const offset = idx - mid;
      const maxSpread = Math.min(34, total * 2.1);
      const angle = total > 1 ? (offset / mid) * (maxSpread / 2) : 0;
      const arcLift = Math.abs(offset) * 1.4;

      const cardBtn = this._buildCardElement(desc, {
        interactive: true,
        selected,
        playable,
        dimmed,
        style: {
          "--fan-angle": `${angle.toFixed(2)}deg`,
          "--fan-arc": `${arcLift.toFixed(1)}px`,
          "z-index": String(selected ? 100 + idx : idx + 1),
        },
        onClick: () => this._callbacks.onCardToggle?.(desc.id),
        onDblClick: () => this._callbacks.onCardDoubleClick?.(desc.id),
      });
      fan.appendChild(cardBtn);
    });

    if (localMeta) this._handZone.appendChild(localMeta);
    this._handZone.appendChild(fan);
  }

  _buildCardElement(desc, opts = {}) {
    const cls = [
      "playing-card",
      `suit-${desc.colorClass}`,
      opts.size === "md" ? "card-md" : "card-lg",
      opts.interactive ? "is-interactive" : "",
      opts.selected ? "is-selected" : "",
      opts.playable ? "is-playable" : "",
      opts.dimmed ? "is-dimmed" : "",
    ]
      .filter(Boolean)
      .join(" ");

    const tag = opts.interactive ? "button" : "div";
    return el(
      tag,
      {
        className: cls,
        type: opts.interactive ? "button" : undefined,
        style: opts.style,
        "aria-label": desc.ariaLabel,
        "aria-pressed": opts.interactive ? String(Boolean(opts.selected)) : undefined,
        onClick: opts.onClick,
        onDblClick: opts.onDblClick,
      },
      el(
        "span",
        { className: "card-corner top-left" },
        el("span", { className: "card-rank" }, desc.rank),
        el("span", { className: "card-suit" }, desc.symbol)
      ),
      el("span", { className: "card-center-pip" }, desc.symbol),
      el(
        "span",
        { className: "card-corner bottom-right" },
        el("span", { className: "card-rank" }, desc.rank),
        el("span", { className: "card-suit" }, desc.symbol)
      )
    );
  }
}
