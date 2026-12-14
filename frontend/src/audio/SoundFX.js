/**
 * Lightweight Web Audio synthesizer for card table sound effects (zero external assets).
 */

export class SoundFX {
  constructor() {
    this._ctx = null;
    this.muted = false;
  }

  _ensureCtx() {
    if (this.muted) return null;
    const Ctor = globalThis.AudioContext || globalThis.webkitAudioContext;
    if (!Ctor) return null;
    if (!this._ctx) {
      try {
        this._ctx = new Ctor();
      } catch {
        return null;
      }
    }
    if (this._ctx.state === "suspended") {
      this._ctx.resume().catch(() => {});
    }
    return this._ctx;
  }

  _tone(freq, duration = 0.09, type = "sine", gainPeak = 0.07, delay = 0) {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const now = ctx.currentTime + delay;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, now);
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(gainPeak, now + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + duration);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + duration + 0.02);
  }

  playSelect() {
    this._tone(540, 0.05, "triangle", 0.04);
  }

  handleEvents(events) {
    if (this.muted || !Array.isArray(events)) return;
    for (const ev of events) {
      switch (ev.type) {
        case "CARDS_PLAYED":
          this._tone(320, 0.08, "triangle", 0.07);
          this._tone(480, 0.08, "sine", 0.05, 0.04);
          break;
        case "PLAYER_FOLDED":
          this._tone(210, 0.09, "sine", 0.045);
          break;
        case "ROUND_CLEARED":
          this._tone(440, 0.1, "triangle", 0.06);
          this._tone(660, 0.14, "triangle", 0.06, 0.07);
          break;
        case "REVOLUTION_TRIGGERED":
          this._tone(160, 0.28, "sawtooth", 0.07);
          this._tone(110, 0.35, "sawtooth", 0.08, 0.12);
          break;
        case "TA_GUEULE_TRIGGERED":
          this._tone(280, 0.12, "square", 0.05);
          break;
        case "GAME_OVER":
          this._tone(523.25, 0.14, "triangle", 0.07);
          this._tone(659.25, 0.14, "triangle", 0.07, 0.1);
          this._tone(783.99, 0.24, "triangle", 0.08, 0.2);
          break;
        default:
          break;
      }
    }
  }
}
