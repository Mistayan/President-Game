import * as T from "three";
import { describeCard } from "../engine/CardDescriptor.js";

const center = new T.Vector3(0, 0, 18);

export class ArenaEffects {
  jobs = [];
  shake = 0;
  victory = 0;

  constructor(scene, assets) {
    this.scene = scene;
    this.assets = assets;
    this.ring = assets.own(new T.RingGeometry(0.96, 1, 96));
    this.amber = assets.basic(0xffbf39);
    this.red = assets.basic(0xff4532);
  }

  clear() {
    for (const job of this.jobs) {
      job.mesh.removeFromParent();
      job.finish?.();
    }
    this.jobs.length = 0;
    this.victory = this.shake = 0;
  }

  animate(mesh, delay, duration, update, finish) {
    mesh.visible = false;
    this.scene.add(mesh);
    this.jobs.push({ mesh, start: performance.now() + delay, duration, update, finish });
  }

  tick(now) {
    for (let i = this.jobs.length - 1; i >= 0; i--) {
      const job = this.jobs[i];
      if (now < job.start) continue;
      const t = Math.min(1, (now - job.start) / job.duration);
      job.mesh.visible = true;
      job.update(t);
      if (t === 1) {
        job.mesh.removeFromParent();
        job.finish?.();
        this.jobs[i] = this.jobs[this.jobs.length - 1];
        this.jobs.pop();
      }
    }
  }

  flight(mesh, from, to, delay, duration, height, finish, settle = false) {
    const angle = mesh.rotation.z;
    this.animate(mesh, delay, duration, t => {
      const progress = settle ? Math.min(1, t / 0.8) : t;
      const bounce = settle && t > 0.8 ? Math.sin((t - 0.8) * Math.PI * 5) : 0;
      mesh.position.lerpVectors(from, to, progress);
      mesh.position.z += height * (4 * progress * (1 - progress) + bounce * 0.04);
      mesh.rotation.z = angle + (1 - progress) * 0.63;
      mesh.rotation.x = Math.sin(progress * Math.PI) * 0.55;
    }, finish);
  }

  ripple(origin, color, radius, delay = 0) {
    const mat = new T.MeshBasicMaterial({
      color, transparent: true, depthWrite: false, blending: T.AdditiveBlending,
    });
    const ring = new T.Mesh(this.ring, mat);
    ring.position.copy(origin);
    ring.position.z += 18;
    this.animate(ring, delay, 690, t => {
      ring.scale.setScalar(radius * (1 - (1 - t) ** 3));
      mat.opacity = 1 - t;
    }, () => mat.dispose());
  }

  burst(origin, count, radius, delay, ember = false) {
    for (let i = 0; i < count; i++) {
      const angle = Math.random() * Math.PI * 2;
      const r = radius * (0.25 + 0.75 * Math.random());
      const dx = Math.cos(angle) * r;
      const dy = Math.sin(angle) * r;
      const particle = new T.Mesh(this.assets.plane, ember && i % 2 ? this.red : this.amber);
      this.animate(particle, delay + i * 2, count > 20 ? 1450 : 405, t => {
        particle.position.copy(origin);
        particle.position.x += dx * t;
        particle.position.y += dy * t;
        particle.position.z += r * (ember ? t : 3 * t * (1 - t)) + 15;
        particle.rotation.z = angle + 8 * t;
        particle.scale.set(6 * (1 - t), (count > 20 ? 14 : 6) * (1 - t), 1);
      });
    }
  }

  play(events, arena, previous) {
    if (!events.length) return;
    const { seats, state, size, hand, pile, tray } = arena;
    const origin = id => seats.get(id)?.origin ?? center;
    let delay = 0;
    const clearing = [...previous.pile];
    for (const { type, actorId, payload: p = {} } of events) {
      const actor = origin(actorId || p.playerId);
      switch (type) {
        case "CARDS_DEALT": {
          let seatIndex = 0;
          for (const [id, seat] of seats) {
            const cards = id === state.self?.playerId ? hand : seat.cards;
            cards.forEach((card, i) => {
              const back = this.assets.card();
              back.scale.setScalar(size * 0.58);
              card.visible = false;
              this.flight(back, center, card.position.clone(), 12 * (seats.size * i + seatIndex),
                290, size, () => { card.visible = true; });
            });
            seatIndex++;
          }
          break;
        }
        case "CARDS_PLAYED": {
          p.cards.forEach((raw, i) => {
            const desc = describeCard(raw, state.gameMeta?.deckSpec);
            const target = pile.find(card => card.userData.id === desc.id);
            const start = previous.hand.find(card => card.userData.id === desc.id)?.position || actor;
            const mesh = this.assets.card(desc);
            mesh.scale.setScalar(size);
            const end = target?.position || new T.Vector3((i - (p.cards.length - 1) / 2) * size * 0.84, 0, 32 + i * 2);
            mesh.rotation.z = target?.rotation.z || 0;
            if (target) target.visible = false;
            else {
              const settled = mesh.clone();
              settled.position.copy(end);
              clearing.push(settled);
            }
            this.flight(mesh, start, end, i * 32, 325, size * 1.4, () => {
              if (target) target.visible = true;
            }, true);
          });
          delay = 325 + (p.cards.length - 1) * 32;
          this.burst(center, 12, size, delay - 65);
          break;
        }
        case "PLAYER_FOLDED":
          this.ripple(actor, 0x7fbed5, size * 1.4);
          break;
        case "ROUND_CLEARED":
          this.ripple(center, arena.theme.light, size * 4, delay);
          if (p.reason === "best_card") this.ripple(center, 0xffbd36, size * 5, delay + 135);
          clearing.forEach((mesh, i) => {
            const from = mesh.position.clone();
            this.flight(mesh, from, tray, delay + i * 9, 420, size * 0.7);
            mesh.visible = i < previous.pile.length;
          });
          clearing.length = 0;
          break;
        case "REVOLUTION_TRIGGERED":
          this.shake = performance.now() + 600;
          this.burst(center, 84, size * 5, 0, true);
          this.ripple(center, 0xff3128, size * 6);
          this.ripple(center, 0xffbf39, size * 4, 115);
          break;
        case "TA_GUEULE_TRIGGERED": {
          const end = origin(p.skippedId);
          const bolt = new T.Mesh(this.assets.plane, this.amber);
          bolt.scale.set(42, 5, 1);
          bolt.rotation.z = Math.atan2(end.y - actor.y, end.x - actor.x);
          this.animate(bolt, 0, 190, t => bolt.position.lerpVectors(actor, end, t));
          this.ripple(end, 0xff9d19, size * 2, 190);
          break;
        }
        case "CARDS_EXCHANGED":
          // Never consult exchanged faces, even for an authenticated participant.
          for (let i = 0; i < p.count; i++) {
            const from = origin(p.fromId);
            const to = origin(p.toId);
            const back = this.assets.card();
            back.scale.setScalar(size * 0.67);
            this.flight(back, from, to, i * 95, 690, size * 2);
            for (let j = 1; j <= 9; j++) {
              const dot = new T.Mesh(this.assets.plane, this.assets.halo);
              dot.scale.setScalar(28 - j * 2);
              this.flight(dot, from, to, i * 95 + j * 16, 690, size * 2);
            }
          }
          break;
        case "PLAYER_FINISHED":
        case "GAME_OVER":
          this.victory = performance.now() + 2800;
          this.burst(actor, 74, size * 4, 0);
          break;
      }
    }
  }
}
