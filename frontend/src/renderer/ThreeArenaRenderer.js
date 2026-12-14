import * as T from "three";
import { describeCard } from "../engine/CardDescriptor.js";
import { RendererInterface } from "./RendererInterface.js";
import { ArenaAssets } from "./ArenaAssets.js";
import { seatLabel } from "./arenaArt.js";
import { arenaTheme, handLayout, seatLayout, tilt } from "./arenaLayout.js";
import { ArenaEffects } from "./ArenaEffects.js";

const sin = Math.sin(tilt);
const cos = Math.cos(tilt);

// The board lies on XY. Compensate for camera pitch so raised cards stay under the pointer.
function point(x, y, z) {
  return new T.Vector3(x, (y - z * sin) / cos, z);
}

export class ThreeArenaRenderer extends RendererInterface {
  assets = new ArenaAssets();
  board = new T.Group();
  scene = new T.Scene();
  camera = new T.OrthographicCamera(-1, 1, 1, -1, 1, 10000);
  ray = new T.Raycaster();
  pointer = new T.Vector2();
  listeners = new AbortController();
  hand = [];
  pile = [];
  seats = new Map();
  pending = [];
  target = new T.Color();
  selected = new Set();

  mount(container, callbacks = {}) {
    this.container = container;
    this.callbacks = callbacks;
    this.renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
    const canvas = this.renderer.domElement;
    canvas.style.touchAction = "none";
    canvas.style.display = "block";
    canvas.tabIndex = 0;
    canvas.setAttribute("aria-label", "Main de cartes. Flèches pour naviguer, espace pour sélectionner, entrée pour jouer.");
    container.replaceChildren(canvas);
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = T.PCFShadowMap;
    this.assets.init();
    this.decor = this.assets.table(this.scene);
    this.fx = new ArenaEffects(this.scene, this.assets);
    this.key = new T.DirectionalLight(0xffefd7, 2.15);
    this.key.position.set(-350, 520, 1050);
    this.key.castShadow = true;
    this.key.shadow.mapSize.set(2048, 2048);
    this.key.shadow.radius = 4;
    this.key.shadow.normalBias = 0.6;
    this.rim = new T.DirectionalLight(0x64ffcf, 1.15);
    this.rim.position.set(1, 1, 0.46);
    this.scene.add(this.board, this.key, this.rim, new T.HemisphereLight(0xfffaff, 0xfffffc, 1.94));
    this.setTheme("president");
    this.input(canvas);
    this.observer = new ResizeObserver(() => this.resize(container.clientWidth, container.clientHeight));
    this.observer.observe(container);
    for (const bar of document.querySelectorAll(".hud-topbar, .hud-dock")) this.observer.observe(bar);
    this.resize(container.clientWidth, container.clientHeight);
    this.frame(performance.now());
  }

  unmount() {
    cancelAnimationFrame(this.raf);
    this.observer?.disconnect();
    this.listeners.abort();
    this.fx?.clear();
    this.key?.shadow.dispose();
    this.assets.dispose();
    this.renderer?.dispose();
    this.renderer?.forceContextLoss();
    this.renderer?.domElement.remove();
    this.scene.clear();
    this.board.clear();
  }

  resize(width, height) {
    if (!width || !height) return;
    this.width = width;
    this.height = height;
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(width, height);
    this.layout();
  }

  layout() {
    const w = this.width;
    const h = this.height;
    const top = document.querySelector(".hud-topbar")?.offsetHeight || 56;
    const bottom = Math.max(76, document.querySelector(".hud-dock")?.offsetHeight || 0);
    const space = this.space = Math.max(100, h - top - bottom);
    Object.assign(this.camera, { left: -w / 2, right: w / 2, top: h / 2, bottom: -h / 2 });
    this.camera.updateProjectionMatrix();
    this.shift = (bottom - top) / 2;
    const radius = Math.max(w, h) * 0.72;
    const shadow = this.key.shadow.camera;
    Object.assign(shadow, { left: -radius, right: radius, top: radius, bottom: -radius, far: 4000 });
    shadow.updateProjectionMatrix();
    const { table, seal, backdrop } = this.decor;
    table.scale.set(w * 0.443, space * 0.453 / cos, space * 0.60);
    seal.position.z = 1;
    seal.scale.setScalar(Math.min(space * 0.56, w * 0.47));
    backdrop.scale.set(w * 1.35, h * 1.65, 1);
    this.size = Math.min(93, space * 0.139, w * 0.132);
    this.tray = point(w * 0.305, -space * 0.145, 8);
    this.rebuild();
  }

  setTheme(name, revolution = false) {
    this.theme = arenaTheme(name, revolution);
  }

  handleEvents(events, snapshot) {
    // GameStore emits events just before the matching perspective seats arrive.
    // Joining a running table delivers a history, not a simultaneous burst of plays.
    if (snapshot?.roomId !== this.state?.roomId && events.length > 1) return;
    this.pending.push(...events);
  }

  renderState(snapshot, selection = new Set(), seats = []) {
    const changedRoom = this.state?.roomId !== snapshot?.roomId;
    const changedDeck = this.state?.gameType !== snapshot?.gameType;
    if (changedRoom || changedDeck) {
      this.fx.clear();
      this.hover = undefined;
      this.pile = [];
      this.hand = [];
      this.assets.resetFaces();
    }
    this.state = snapshot;
    this.selected = selection;
    this.players = seats;
    this.idle = !snapshot || snapshot.phase === "LOBBY";
    this.setTheme(snapshot?.gameMeta?.theme, snapshot?.revolution);
    const key = JSON.stringify([snapshot?.phase, seats, snapshot?.self?.hand, snapshot?.self?.legalActions,
      snapshot?.pileGroups, snapshot?.pile, snapshot?.roomName, snapshot?.revolution, snapshot?.requiredCards]);
    if (changedRoom || changedDeck || this.keyState !== key || this.pending.length) {
      this.keyState = key;
      this.layout();
    }
  }

  rebuild() {
    const previous = { pile: this.pile, hand: this.hand };
    this.board.clear();
    this.hand = [];
    this.pile = [];
    this.seats.clear();
    this.beacon = undefined;
    const s = this.state;
    if (!s) return;
    const local = s.self?.role === "player";
    const opponents = this.players.slice(local ? 1 : 0);
    const slots = seatLayout(this.width, this.space, opponents.length);
    opponents.forEach((seat, i) => this.addSeat(seat, slots[i], i + 1, false));
    const hand = s.self?.hand || [];
    const positions = handLayout(this.width, this.space, hand.length);
    if (local && this.players.length) {
      this.addSeat(this.players[0], {
        x: 0, y: -this.space * (hand.length ? 0.099 : 0.34),
        badge: Math.min(169, this.space * 0.26, this.width * 0.46),
      }, 0, true);
    }
    const spec = s.gameMeta?.deckSpec;
    const legal = s.self?.legalActions || {};
    const playable = new Set(legal.playableCardIds || []);
    hand.forEach((raw, i) => {
      const desc = describeCard(raw, spec);
      const { x, y, z, angle, size } = positions[i];
      const live = s.phase === "PLAYING" && legal.isYourTurn;
      const lit = live && playable.has(desc.id);
      const mesh = this.assets.card(desc, live && !lit, lit);
      mesh.receiveShadow = false;
      const base = point(x, y, z);
      mesh.position.copy(base);
      mesh.scale.setScalar(size);
      mesh.rotation.set(tilt, 0, angle);
      const glow = new T.Mesh(this.assets.plane, this.assets.halo);
      glow.scale.set(1.9, 2.35, 1);
      glow.position.z = -0.02;
      mesh.add(glow);
      const outline = new T.Mesh(this.assets.cardGeometry, this.assets.gold);
      outline.scale.set(1.058, 1.04, 1);
      outline.position.z = -0.011;
      mesh.add(outline);
      mesh.userData = { id: desc.id, name: desc.ariaLabel, base, angle, lit, lift: 0, glow, outline };
      this.board.add(mesh);
      this.hand.push(mesh);
    });
    const groups = s.pileGroups?.length ? s.pileGroups : [{ cards: s.pile || [] }];
    const visible = groups.slice(-4);
    visible.forEach(({ cards }, g) => {
      cards.forEach((raw, i) => {
        const desc = describeCard(raw, spec);
        const mesh = this.assets.card(desc);
        const depth = visible.length - g - 1;
        const x = (i - (cards.length - 1) / 2) * this.size * 0.84;
        mesh.position.copy(point(x + Math.sin(depth * 2) * 12, this.space * 0.047 + depth * 4, 3 + this.pile.length * 1.65));
        mesh.scale.setScalar(this.size);
        mesh.rotation.z = Math.sin(depth * 2) * 0.22 + 0.026 * (i - 1);
        mesh.userData.id = desc.id;
        this.pile.push(mesh);
        this.board.add(mesh);
      });
    });
    this.centerInfo();
    this.fx.play(this.pending.splice(0), this, previous);
  }

  centerInfo() {
    const s = this.state;
    const order = s.valuesOrder;
    const strength = order?.length ? "   ·   " + order[0] + " → " + order.at(-1) : "";
    const combo = s.requiredCards ? "Combo × " + s.requiredCards : "Ouverture libre";
    const title = this.idle ? s.roomName || s.roomId : s.phase === "EXCHANGE" ? "Échange"
      : (s.revolution ? "RÉVOLUTION  ·  " : "") + combo + strength;
    const label = this.assets.label(13, title, c => {
      c.fillStyle = "#ffdf9a";
      c.font = this.idle ? "bold 62px Georgia" : "bold 35px Segoe UI";
      c.shadowColor = "#000";
      c.shadowBlur = 8;
      c.fillText(title, 256, 76, 494);
    });
    const width = Math.min(this.width * 0.49, this.space * 0.46);
    label.scale.set(width, width * 152 / 512, 1);
    label.position.copy(point(0, this.pile.length ? this.space * 0.192 : this.space * 0.035, 18));
    this.board.add(label);
    if (!this.idle) {
      const tray = this.assets.card();
      tray.position.copy(this.tray);
      tray.scale.set(this.size * 0.57, this.size * 0.57, 700);
      tray.rotation.z = -0.18;
      this.board.add(tray);
    }
  }

  addSeat(seat, slot, index, local) {
    const { badge, x, y, angle } = slot;
    const active = seat.isCurrentTurn || this.state.currentPlayerId === seat.playerId;
    const ranks = this.state.gameMeta?.supportsRanks;
    const label = this.assets.label(index, JSON.stringify([seat, active, ranks]),
      c => seatLabel(c, seat, active, ranks));
    label.position.copy(point(x, y, 42));
    label.scale.set(badge, badge * 152 / 512, 1);
    label.material.opacity = seat.folded ? 0.65 : 1;
    this.board.add(label);
    if (active) {
      this.beacon = new T.Mesh(this.assets.plane, this.assets.halo);
      this.beacon.position.copy(point(x, y, 28));
      this.beacon.rotation.x = tilt;
      this.beacon.scale.set(badge * 1.85, badge, 1);
      this.board.add(this.beacon);
    }
    if (ranks && ["President", "Vice-President", "Troufion", "Vice-Troufion"].includes(seat.rank)) {
      const crown = seat.rank.endsWith("President");
      const material = crown ? seat.rank === "President" ? this.assets.gold : this.assets.silver : this.assets.iron;
      const emblem = new T.Mesh(crown ? this.assets.crown : this.assets.token, material);
      emblem.scale.setScalar(badge * 0.187);
      emblem.position.copy(point(x - badge * 0.39, y + badge * 0.192, 46));
      emblem.rotation.set(tilt, 0, 0.2);
      this.board.add(emblem);
    }
    const cards = [];
    const count = seat.cardCount;
    const origin = point(x, local ? -this.space * 0.36 : y, 50);
    this.seats.set(seat.playerId, { origin, cards, label });
    if (local) return;
    for (let i = 0; i < count; i++) {
      const t = (i - (count - 1) / 2) / Math.max(5, (count - 1) / 2);
      const mesh = this.assets.card();
      const dx = Math.sin(angle) * badge * 0.15;
      mesh.position.copy(point(x - dx + t * badge * 0.285, y - badge * (0.25 + 0.07 * t * t), 10 + i));
      mesh.rotation.z = -t * 0.39 - angle * 0.07;
      mesh.scale.setScalar(badge * 0.20);
      cards.push(mesh);
      this.board.add(mesh);
    }
  }

  input(canvas) {
    const on = (name, fn) => canvas.addEventListener(name, fn, { signal: this.listeners.signal });
    const pick = e => {
      const box = canvas.getBoundingClientRect();
      this.pointer.set(2 * (e.clientX - box.left) / box.width - 1, 1 - 2 * (e.clientY - box.top) / box.height);
      this.ray.setFromCamera(this.pointer, this.camera);
      const hit = this.ray.intersectObjects(this.hand, false).find(h => h.object.visible);
      return hit?.object.userData.id;
    };
    on("pointermove", e => {
      this.hover = pick(e);
      canvas.style.cursor = this.hover ? "pointer" : "";
    });
    on("pointerleave", () => { this.hover = undefined; });
    on("pointerdown", e => {
      if (!e.isPrimary || e.button !== 0) return;
      this.press = { id: pick(e), x: e.clientX, y: e.clientY };
      canvas.setPointerCapture(e.pointerId);
    });
    on("pointercancel", () => { this.press = undefined; });
    on("pointerup", e => {
      const start = this.press;
      if (!start?.id || !e.isPrimary) return;
      this.press = undefined;
      const id = start.id;
      if (start.y - e.clientY > this.space * 0.18 && this.state?.phase === "PLAYING" && this.selected.has(id)) {
        this.callbacks.onPlaySelected?.();
      } else if (Math.hypot(start.x - e.clientX, start.y - e.clientY) < 12) {
        if (this.lastId === id && e.timeStamp - this.lastTap < 350) {
          this.lastId = undefined;
          this.callbacks.onCardDoubleClick?.(id);
        } else {
          this.lastId = id;
          this.lastTap = e.timeStamp;
          this.callbacks.onCardToggle?.(id);
        }
      }
    });
    on("keydown", e => {
      if (!this.hand.length) return;
      let i = this.hand.findIndex(m => m.userData.id === this.hover);
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        i = T.MathUtils.clamp(i + (e.key === "ArrowRight" ? 1 : -1), 0, this.hand.length - 1);
        const data = this.hand[i].userData;
        this.hover = data.id;
        canvas.setAttribute("aria-label", data.name);
      } else if (this.hover && e.key === " ") this.callbacks.onCardToggle?.(this.hover);
      else if (this.hover && e.key === "Enter") this.callbacks.onCardDoubleClick?.(this.hover);
      else return;
      e.preventDefault();
    });
  }

  frame = now => {
    const dt = Math.min(0.08, (now - (this.lastFrame ?? now)) / 1000);
    this.lastFrame = now;
    const blend = 1 - Math.exp(-dt * 4);
    const a = this.assets;
    a.felt.color.lerp(this.target.set(this.theme.felt), blend);
    a.trim.color.lerp(this.target.set(this.theme.trim), blend);
    a.led.color.lerp(this.target.set(this.theme.light), blend);
    a.wash.color.copy(a.led.color);
    this.rim.color.copy(a.led.color);
    this.rim.intensity = this.theme.direction < 0 ? 2.4 : 1.15;
    a.chase.rotation.z += dt * this.theme.direction * 0.52;
    if (this.beacon) this.beacon.scale.y = this.beacon.scale.x * (0.53 + 0.12 * Math.sin(now / 310));
    for (let i = 0; i < this.hand.length; i++) {
      const mesh = this.hand[i];
      const data = mesh.userData;
      const selected = this.selected.has(data.id);
      const hover = this.hover === data.id;
      data.glow.visible = selected;
      data.outline.visible = selected || data.lit;
      mesh.material[2] = selected || data.lit ? a.gold : a.edge;
      const lift = (selected ? 0.22 : 0) + (hover ? 0.16 : 0);
      data.lift += (lift - data.lift) * (1 - Math.exp(-dt * 18));
      const amount = data.lift * mesh.scale.x;
      mesh.position.copy(data.base);
      mesh.position.z += amount * 1.55;
      mesh.position.y += amount * 0.25;
      mesh.rotation.y = -data.lift * 0.24;
      mesh.rotation.z = data.angle * (1 - data.lift);
    }
    this.fx.tick(now);
    const victory = Math.max(0, (this.fx.victory - now) / 2800);
    const orbit = this.idle ? 0.045 * Math.sin(now / 4900) : 0.055 * Math.sin(victory * Math.PI * 2);
    const shake = Math.max(0, (this.fx.shake - now) / 600);
    this.camera.position.set(3000 * orbit, -3000 * sin, 3000 * cos);
    this.camera.lookAt(0, 0, 0);
    this.camera.translateY(-this.shift + shake * 9 * Math.sin(now * 0.084));
    this.camera.translateX(shake * 12 * Math.cos(now * 0.061));
    this.renderer.render(this.scene, this.camera);
    this.raf = requestAnimationFrame(this.frame);
  };
}
