import { SoundFX } from "./audio/SoundFX.js";
import { ApiClient } from "./net/ApiClient.js";
import { RendererRegistry, hasWebGLSupport } from "./renderer/RendererRegistry.js";
import { Tabletop2DRenderer } from "./renderer/Tabletop2DRenderer.js";
import { GameStore } from "./state/GameStore.js";
import { HudOverlay } from "./ui/HudOverlay.js";
import { LobbyView } from "./ui/LobbyView.js";

// The HUD lists renderers on every notification. Probe the GPU once per page.
const webgl = hasWebGLSupport();
export const rendererRegistry = new RendererRegistry(() => webgl);
rendererRegistry.registerRenderer("2d", {
  label: "Tabletop 2.5D",
  create: () => new Tabletop2DRenderer(),
  requiresWebGL: false,
  priority: 10,
});

export async function bootstrapArena() {
  if (webgl) {
    try {
      const { ThreeArenaRenderer } = await import("./renderer/ThreeArenaRenderer.js");
      rendererRegistry.registerRenderer("3d", {
        label: "Arène 3D (Three.js)",
        create: () => new ThreeArenaRenderer(),
        requiresWebGL: true,
        priority: 100,
      });
    } catch (error) {
      // Flask can also serve the unbundled frontend before dependencies are built.
      console.warn("Arène 3D indisponible", error);
    }
  }
  const stageEl = document.getElementById("table-stage");
  const hudEl = document.getElementById("hud-root");
  if (!stageEl || !hudEl) return;

  const urlParams = new URLSearchParams(globalThis.location?.search || "");
  const inviteRoomCode = (urlParams.get("room") || "").trim().toUpperCase();

  const api = new ApiClient("");
  const store = new GameStore(rendererRegistry.getDefaultRendererId() || "2d");
  const sfx = new SoundFX();

  let activeRenderer = null;

  const rendererCallbacks = {
    onCardToggle: (cardId) => {
      sfx.playSelect();
      store.toggleCardSelection(cardId);
    },
    onCardDoubleClick: async (cardId) => {
      const state = store.state;
      if (!state || !store.session) return;
      if (state.phase === "PLAYING" && state.self?.legalActions?.isYourTurn) {
        if (!store.selection.has(cardId)) {
          store.toggleCardSelection(cardId);
        }
        const validity = store.getSelectionValidity();
        if (validity.ready) {
          await handlePlay(store.getSelectedCardIds());
        }
      }
    },
    onPlaySelected: () => handlePlay(store.getSelectedCardIds()),
    onFold: () => handleFold(),
    onConfirmGive: () => handleGive(store.getSelectedCardIds()),
  };

  function mountRenderer(requestedId) {
    if (activeRenderer) {
      activeRenderer.unmount();
      activeRenderer = null;
    }
    try {
      const resolved = rendererRegistry.createRenderer(requestedId);
      activeRenderer = resolved.instance;
      activeRenderer.mount(stageEl, rendererCallbacks);
      if (resolved.id !== store.rendererId) {
        store.rendererId = resolved.id;
      }
    } catch (error) {
      // Safe fallback to 2D renderer if a custom/3D renderer throws on mount
      console.warn("Retour au rendu 2D", error);
      activeRenderer?.unmount();
      const fallback = rendererRegistry.createRenderer("2d");
      activeRenderer = fallback.instance;
      activeRenderer.mount(stageEl, rendererCallbacks);
      store.setRendererId(fallback.id);
    }
    activeRenderer.resize(stageEl.clientWidth, stageEl.clientHeight);
    activeRenderer.renderState(store.state, store.selection, store.getPerspectiveSeats());
  }

  async function withErrorToast(fn) {
    try {
      await fn();
    } catch (err) {
      hudView.showToast(err?.message || "Erreur réseau");
    }
  }

  async function enterRoom(authResult, initialState) {
    store.setSession({
      roomId: authResult.roomId,
      playerId: authResult.playerId,
      playerName: authResult.playerName,
      token: authResult.token,
      role: authResult.role,
    });
    if (initialState) {
      store.applyState(initialState);
    }
    api.connectStream(authResult.roomId, {
      onState: (snap) => store.applyState(snap),
      onRoomClosed: () => {
        api.clearSession();
        store.setSession(null);
        hudView.showToast("Le salon a été fermé.");
        refreshRooms();
      },
      onError: () => {
        // Keep trying gracefully via reconnect/fallback
      },
    });
  }

  async function handlePlay(cardIds) {
    if (!store.session || !store.state) return;
    await withErrorToast(async () => {
      const res = await api.submitPlay(
        store.session.roomId,
        cardIds,
        store.state.stateVersion
      );
      store.clearSelection();
      if (res?.state) store.applyState(res.state);
    });
  }

  async function handleFold() {
    if (!store.session || !store.state) return;
    await withErrorToast(async () => {
      const res = await api.submitFold(store.session.roomId, store.state.stateVersion);
      store.clearSelection();
      if (res?.state) store.applyState(res.state);
    });
  }

  async function handleGive(cardIds) {
    if (!store.session || !store.state) return;
    await withErrorToast(async () => {
      const res = await api.submitGive(
        store.session.roomId,
        cardIds,
        store.state.stateVersion
      );
      store.clearSelection();
      if (res?.state) store.applyState(res.state);
    });
  }

  async function refreshRooms() {
    try {
      const data = await api.listRooms();
      store.setRooms(data.rooms || []);
    } catch {
      // Ignore transient refresh failure
    }
  }

  const lobbyContainer = document.createElement("div");
  const hudContainer = document.createElement("div");
  hudContainer.style.height = "100%";
  hudEl.appendChild(lobbyContainer);
  hudEl.appendChild(hudContainer);

  const lobbyView = new LobbyView(lobbyContainer, {
    initialRoomCode: inviteRoomCode,
    onCreateRoom: async (payload) => {
      await withErrorToast(async () => {
        const res = await api.createRoom(payload);
        await enterRoom(res, res.state);
      });
    },
    onJoinRoom: async ({ roomId, playerName, spectate }) => {
      if (!roomId) {
        hudView.showToast("Entrez un code de salon valide.");
        return;
      }
      await withErrorToast(async () => {
        const res = await api.joinRoom(roomId, { playerName, spectate });
        await enterRoom(res, res.state);
      });
    },
    onRefreshRooms: refreshRooms,
  });

  const hudView = new HudOverlay(hudContainer, {
    onLeave: async () => {
      if (store.session) {
        try {
          await api.leaveRoom(store.session.roomId);
        } catch {
          api.clearSession();
        }
      }
      store.setSession(null);
      await refreshRooms();
    },
    onStartGame: async (rematch) => {
      if (!store.session) return;
      await withErrorToast(async () => {
        const res = await api.startGame(store.session.roomId, rematch);
        if (res?.state) store.applyState(res.state);
      });
    },
    onConfigure: async (patch) => {
      if (!store.session) return;
      await withErrorToast(async () => {
        const res = await api.configureRoom(store.session.roomId, patch);
        if (res?.state) store.applyState(res.state);
      });
    },
    onPlay: handlePlay,
    onFold: handleFold,
    onGive: handleGive,
    onClearSelection: () => store.clearSelection(),
    onSendChat: async (text) => {
      if (!store.session) return;
      await withErrorToast(() => api.sendChat(store.session.roomId, text));
    },
    onToggleMute: () => {
      const nextMuted = !store.muted;
      sfx.muted = nextMuted;
      store.setMuted(nextMuted);
    },
    onRendererChange: (nextId) => {
      store.setRendererId(nextId);
      mountRenderer(nextId);
    },
    onCopyInvite: async (roomId) => {
      const inviteUrl = `${globalThis.location.origin}/?room=${encodeURIComponent(roomId)}`;
      try {
        await globalThis.navigator.clipboard.writeText(inviteUrl);
        hudView.showToast(`Lien copié : ${inviteUrl}`);
      } catch {
        hudView.showToast(`Code du salon : ${roomId}`);
      }
    },
  });

  store.subscribeEvents((events, snapshot) => {
    sfx.handleEvents(events);
    activeRenderer?.handleEvents(events, snapshot);
  });

  store.subscribe(() => {
    const inRoom = Boolean(store.session);
    lobbyView.render(store.catalog, store.rooms, !inRoom);
    hudView.render(store, rendererRegistry.listRenderers());
    activeRenderer?.renderState(store.state, store.selection, store.getPerspectiveSeats());
  });

  globalThis.addEventListener("resize", () => {
    activeRenderer?.resize(stageEl.clientWidth, stageEl.clientHeight);
  });

  mountRenderer(store.rendererId);

  try {
    const cat = await api.getCatalog();
    store.setCatalog(cat.games || []);
  } catch {
    hudView.showToast("Impossible de contacter le serveur.");
  }

  // Restore saved tab session cleanly if still valid on server
  if (api.session?.roomId && api.session?.token) {
    try {
      const rejoined = await api.joinRoom(api.session.roomId, {
        playerName: api.session.playerName,
        token: api.session.token,
        spectate: api.session.role === "spectator",
      });
      await enterRoom(rejoined, rejoined.state);
      return;
    } catch {
      api.clearSession();
    }
  }

  await refreshRooms();
  lobbyView.render(store.catalog, store.rooms, true);
}

if (typeof document !== "undefined") {
  bootstrapArena();
}
