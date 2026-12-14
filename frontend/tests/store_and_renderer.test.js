import assert from "node:assert/strict";
import test from "node:test";

import { describeCard } from "../src/engine/CardDescriptor.js";
import { RendererRegistry } from "../src/renderer/RendererRegistry.js";
import { GameStore } from "../src/state/GameStore.js";

function makeSnapshot(overrides = {}) {
  return {
    roomId: "ABC123",
    roomName: "Test Table",
    gameType: "president",
    phase: "PLAYING",
    stateVersion: 5,
    requiredCards: 0,
    revolution: false,
    valuesOrder: ["3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A", "2"],
    players: [
      { playerId: "p1", name: "Alice", seatIndex: 0, cardCount: 5, isCurrentTurn: false },
      { playerId: "p2", name: "Bob", seatIndex: 1, cardCount: 5, isCurrentTurn: true },
      { playerId: "ai1", name: "AI - Eve", seatIndex: 2, cardCount: 5, isCurrentTurn: false },
    ],
    self: {
      playerId: "p2",
      name: "Bob",
      role: "player",
      isHost: false,
      hand: [
        { id: "4,Heart", rank: "4", suit: "Heart", symbol: "♥" },
        { id: "4,Spade", rank: "4", suit: "Spade", symbol: "♠" },
        { id: "K,Square", rank: "K", suit: "Square", symbol: "♦" },
        { id: "2,Clover", rank: "2", suit: "Clover", symbol: "♣" },
      ],
      legalActions: {
        isYourTurn: true,
        canPlay: true,
        canFold: false,
        mustGiveCount: 0,
        requiredCards: 0,
        playableCardIds: ["4,Heart", "4,Spade", "K,Square", "2,Clover"],
      },
    },
    events: [
      { seq: 1, type: "ROOM_CREATED", payload: {} },
      { seq: 2, type: "CARDS_DEALT", payload: {} },
    ],
    ...overrides,
  };
}

test("CardDescriptor parses both string IDs and card objects", () => {
  const fromStr = describeCard("Q,Heart");
  assert.equal(fromStr.id, "Q,Heart");
  assert.equal(fromStr.rank, "Q");
  assert.equal(fromStr.symbol, "♥");
  assert.equal(fromStr.isRed, true);

  const fromObj = describeCard({ id: "10,Spade", rank: "10", suit: "Spade", symbol: "♠" });
  assert.equal(fromObj.displayLabel, "10♠");
  assert.equal(fromObj.isRed, false);
});

test("GameStore ignores stale stateVersion and dispatches only unseen events", () => {
  const store = new GameStore();
  const dispatched = [];
  store.subscribeEvents((events) => dispatched.push(...events.map((e) => e.seq)));

  assert.equal(store.applyState(makeSnapshot({ stateVersion: 5 })), true);
  assert.deepEqual(dispatched, [1, 2]);

  // Older stateVersion must be dropped
  assert.equal(store.applyState(makeSnapshot({ stateVersion: 4 })), false);
  assert.deepEqual(dispatched, [1, 2]);

  // Newer stateVersion emits only seq > 2
  assert.equal(
    store.applyState(
      makeSnapshot({
        stateVersion: 6,
        events: [
          { seq: 1, type: "ROOM_CREATED", payload: {} },
          { seq: 2, type: "CARDS_DEALT", payload: {} },
          { seq: 3, type: "CARDS_PLAYED", payload: {} },
        ],
      })
    ),
    true
  );
  assert.deepEqual(dispatched, [1, 2, 3]);
});

test("GameStore.getPerspectiveSeats rotates local player to seat 0 clockwise", () => {
  const store = new GameStore();
  store.applyState(makeSnapshot());
  const seats = store.getPerspectiveSeats();
  assert.deepEqual(
    seats.map((s) => s.name),
    ["Bob", "AI - Eve", "Alice"]
  );
});

test("GameStore smart card selection switches rank and respects requiredCards", () => {
  const store = new GameStore();
  store.applyState(makeSnapshot());

  store.toggleCardSelection("4,Heart");
  store.toggleCardSelection("4,Spade");
  assert.deepEqual(store.getSelectedCardIds(), ["4,Heart", "4,Spade"]);
  assert.equal(store.getSelectionValidity().ready, true);

  // Selecting a different rank resets previous rank selection automatically
  store.toggleCardSelection("K,Square");
  assert.deepEqual(store.getSelectedCardIds(), ["K,Square"]);
  assert.equal(store.getSelectionValidity().ready, true);
});

test("GameStore handles EXCHANGE selection cap", () => {
  const store = new GameStore();
  const base = makeSnapshot({ phase: "EXCHANGE" });
  base.self.legalActions = {
    isYourTurn: true,
    canPlay: false,
    canFold: false,
    mustGiveCount: 1,
    giveToName: "Alice",
    requiredCards: 0,
    playableCardIds: ["4,Heart", "4,Spade"],
  };
  store.applyState(base);

  store.toggleCardSelection("4,Heart");
  assert.deepEqual(store.getSelectedCardIds(), ["4,Heart"]);
  assert.equal(store.getSelectionValidity().ready, true);

  // Picking a second card when mustGiveCount === 1 replaces the first
  store.toggleCardSelection("4,Spade");
  assert.deepEqual(store.getSelectedCardIds(), ["4,Spade"]);
});

test("RendererRegistry prefers higher priority WebGL renderer when supported and falls back to 2d", () => {
  const regNoWebGL = new RendererRegistry(() => false);
  regNoWebGL.registerRenderer("2d", { label: "2D", create: () => ({ id: "2d" }), priority: 10 });
  regNoWebGL.registerRenderer("3d", {
    label: "3D",
    create: () => ({ id: "3d" }),
    requiresWebGL: true,
    priority: 100,
  });

  assert.equal(regNoWebGL.getDefaultRendererId(), "2d");
  assert.equal(regNoWebGL.createRenderer("3d").id, "2d");

  const regWithWebGL = new RendererRegistry(() => true);
  regWithWebGL.registerRenderer("2d", { label: "2D", create: () => ({ id: "2d" }), priority: 10 });
  regWithWebGL.registerRenderer("3d", {
    label: "3D",
    create: () => ({ id: "3d" }),
    requiresWebGL: true,
    priority: 100,
  });
  assert.equal(regWithWebGL.getDefaultRendererId(), "3d");
  assert.equal(regWithWebGL.createRenderer("3d").id, "3d");
});
