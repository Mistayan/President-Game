import test from "node:test";
import assert from "node:assert/strict";
import { Object3D, Scene, Vector3 } from "three";
import { arenaTheme, handLayout, seatLayout, tilt } from "../src/renderer/arenaLayout.js";
import { ArenaAssets } from "../src/renderer/ArenaAssets.js";
import { ArenaEffects } from "../src/renderer/ArenaEffects.js";
import { RendererRegistry, hasWebGLSupport } from "../src/renderer/RendererRegistry.js";
import { ThreeArenaRenderer } from "../src/renderer/ThreeArenaRenderer.js";
import { Tabletop2DRenderer } from "../src/renderer/Tabletop2DRenderer.js";

test("hand stays above dock, with symmetric fan and room for corners", () => {
  for (const [w, h, count] of [[1350, 620, 18], [390, 520, 26], [740, 330, 1]]) {
    const fan = handLayout(w, h, count);
    assert.equal(fan.length, count);
    for (const { x, y, angle, size } of fan) {
      assert.ok(Math.abs(x) + size * (0.51 + Math.abs(angle) * 0.72) <= w / 2);
      assert.ok(y - size * 0.81 > -h / 2);
    }
    assert.equal(fan[0].x + fan.at(-1).x, 0);
    const depth = fan.map(({ y, z }) => (z - y * Math.sin(tilt)) / Math.cos(tilt));
    for (let i = 1; i < count; i++) {
      assert.ok(depth[i] - depth[i - 1] > fan[i].size * 0.014);
    }
  }
  assert.deepEqual(handLayout(800, 600, 0), []);
});

test("Classic spectator seats follow the upper arc, with room for badges", () => {
  const seats = seatLayout(1440, 710, 12);
  assert.equal(new Set(seats.map(s => s.x)).size, 12);
  assert.ok(seats.every(s => Math.abs(s.x) + s.badge / 2 < 720));
  assert.equal(seatLayout(800, 500, 1)[0].x, 0);
});

test("revolution reverses either palette, unknown variants use emerald", () => {
  assert.notEqual(arenaTheme("classic").felt, arenaTheme("president").felt);
  assert.equal(arenaTheme("custom"), arenaTheme("president"));
  for (const name of ["president", "classic"]) {
    assert.equal(arenaTheme(name, true).direction, -arenaTheme(name).direction);
  }
});

test("WebGL 1 only or denied context falls back to actual 2D renderer", () => {
  for (const context of [null, {}, "denied"]) {
    const doc = { createElement: () => ({ getContext(type) {
      if (context === "denied") throw new Error("blocked");
      return type === "webgl2" ? context : {};
    } }) };
    const registry = new RendererRegistry(() => hasWebGLSupport(doc));
    registry.registerRenderer("3d", { requiresWebGL: true, priority: 100, create: () => new ThreeArenaRenderer() });
    registry.registerRenderer("2d", { create: () => new Tabletop2DRenderer() });
    const supports = typeof context === "object" && context !== null;
    assert.equal(registry.getDefaultRendererId(), supports ? "3d" : "2d");
    assert.ok(registry.createRenderer("3d").instance instanceof (supports ? ThreeArenaRenderer : Tabletop2DRenderer));
  }
});

test("exchange animates only backs, and releases every flight and trail", () => {
  const scene = new Scene();
  const assets = new ArenaAssets();
  const effects = new ArenaEffects(scene, assets);
  const event = { type: "CARDS_EXCHANGED", payload: {
    fromId: "a", toId: "b", count: 2, get cards() { throw new Error("private"); },
  } };
  const seats = new Map([["a", { origin: new Vector3() }], ["b", { origin: new Vector3(200, 30, 0) }]]);
  effects.play([event], { seats, size: 80 }, { pile: [] });
  assert.equal(assets.faces.size, 0);
  assert.ok(scene.children.length >= 2);
  effects.tick(performance.now() + 2000);
  assert.equal(scene.children.length, 0);
  assets.dispose();
});

test("a best card can land and clear in one snapshot, including interrupted effects", () => {
  const scene = new Scene();
  const assets = new ArenaAssets();
  assets.card = () => new Object3D();
  const effects = new ArenaEffects(scene, assets);
  const actor = new Vector3(100, 140, 50);
  const arena = {
    size: 78, state: {}, theme: arenaTheme("president", true), pile: [], tray: new Vector3(),
    seats: new Map([["a", { origin: actor }]]),
  };
  const old = new Object3D();
  effects.play([
    { type: "CARDS_PLAYED", actorId: "a", payload: { cards: ["2,Heart"] } },
    { type: "ROUND_CLEARED", payload: { reason: "best_card" } },
  ], arena, { hand: [], pile: [old] });
  assert.ok(old.visible);
  effects.tick(performance.now() + 2000);
  assert.equal(scene.children.length, 0);
  effects.play([{ type: "REVOLUTION_TRIGGERED" }], arena, { pile: [] });
  assert.ok(scene.children.length > 0);
  effects.clear();
  assert.equal(scene.children.length, 0);
  assert.equal(effects.shake, 0);
  assets.dispose();
});
