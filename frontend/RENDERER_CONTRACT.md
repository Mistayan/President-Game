# Card Arena — Renderer Contract for AstrA 3D Upgrade

Ce document décrit l'interface exacte que doit implémenter le moteur de rendu **3D épique** (Three.js + Vite) afin de se brancher de manière transparente sur le backend serveur-autoritaire et le HUD existant.

---

## 1. Architecture et Cycle de Vie

1. **Conteneur exclusif `#table-stage`**:
   - `#table-stage` (`position: fixed; inset: 0; z-index: 1`) appartient entièrement au `RendererInterface` actif.
   - `#hud-root` (`position: fixed; inset: 0; z-index: 10; pointer-events: none`) superpose la barre supérieure (~56 px), le dock d'actions en bas (~76 px), le tiroir latéral repliable (`Journal & Chat`, ~320 px) et les modales (`Règles`, `Podium`).
   - Le canvas WebGL doit donc placer les cartes en main dans le tiers inférieur (au-dessus du dock ~76 px) et les adversaires/pile dans la zone centrale visible.

2. **Enregistrement dans `RendererRegistry`** (`frontend/src/main.js` ou import dédié) :
   ```js
   import { rendererRegistry } from "./main.js";
   import { ThreeArenaRenderer } from "./renderer/ThreeArenaRenderer.js";

   rendererRegistry.registerRenderer("3d", {
     label: "Arène 3D (Three.js)",
     create: () => new ThreeArenaRenderer(),
     requiresWebGL: true,
     priority: 100, // > 10 (Tabletop2DRenderer) -> actif par défaut si WebGL disponible
   });
   ```
   - `RendererRegistry` détecte automatiquement WebGL (`hasWebGLSupport()`) et bascule proprement sur `"2d"` si WebGL est absent ou si `mount()` échoue.
   - L'utilisateur peut également basculer à chaud entre `"3d"` et `"2d"` depuis le sélecteur dans la barre supérieure.

3. **Serving Vite (`frontend/dist/`)** :
   - Le serveur Flask (`models/games/web_server.py` -> `resolve_frontend_dir()`) sert automatiquement `frontend/dist/` dès que `frontend/dist/index.html` existe, sinon `frontend/`.
   - Si vous introduisez Vite (`vite.config.js`), configurez `build.outDir = "dist"` et conservez le point d'entrée `index.html` + `src/main.js` ainsi que les tests Node (`npm.cmd test`).
   - Important sous Windows PowerShell : exécuter `npm.cmd run build` et `npm.cmd test` (jamais `npm` nu).

---

## 2. Interface `RendererInterface` (`frontend/src/renderer/RendererInterface.js`)

Votre classe `ThreeArenaRenderer extends RendererInterface` doit implémenter :

- `mount(containerEl, callbacks)` : monte le `<canvas>` WebGL, les lumières, le décor/table, le raycasting souris/tactile et la boucle `requestAnimationFrame`.
  - `callbacks` fournis par `main.js` :
    - `onCardToggle(cardId: string)` — clic sur une carte de la main locale
    - `onCardDoubleClick(cardId: string)` — double-clic sur une carte de la main locale
    - `onPlaySelected()` — raccourci optionnel (ex: glisser-déposer une carte vers la pile)
    - `onFold()`
    - `onConfirmGive()`
- `unmount()` : stoppe `requestAnimationFrame`, dispose géométries/matériaux/textures/renderer WebGL, retire les listeners et vide `containerEl`.
- `resize(width, height)` : met à jour `camera.aspect`, `updateProjectionMatrix()`, et `renderer.setSize(width, height)`.
- `renderState(snapshot, selectionSet, perspectiveSeats)` :
  - `snapshot` : peut être `null` en vue Lobby (afficher alors une scène d'ambiance / table vide tournant doucement !).
  - `selectionSet` : `Set<string>` des IDs de cartes sélectionnées localement (`"A,Heart"`).
  - `perspectiveSeats` : tableau `players` déjà pivoté dans le sens horaire avec le joueur local à l'index `0` (ou ordre serveur si spectateur).
- `handleEvents(events, snapshot)` : déclenche les animations et VFX one-shot pour chaque nouvel événement serveur (`CARDS_DEALT`, `CARDS_PLAYED`, `PLAYER_FOLDED`, `ROUND_CLEARED`, `REVOLUTION_TRIGGERED`, `TA_GUEULE_TRIGGERED`, `CARDS_EXCHANGED`, `PLAYER_FINISHED`, `GAME_OVER`).
- `setTheme(themeName, isRevolution)` : adapte l'ambiance/éclairage/tapis selon `snapshot.gameMeta.theme` (`"president"`, `"classic"`, ou tout futur jeu) et `snapshot.revolution`.

---

## 3. Format du `snapshot` Serveur (Sanitisé)

```json
{
  "roomId": "A7K2M9",
  "roomName": "Table Royale",
  "gameType": "president",
  "gameMeta": {
    "id": "president",
    "name": "Président",
    "theme": "president",
    "minPlayers": 3,
    "maxPlayers": 6,
    "supportsRanks": true,
    "supportsExchanges": true,
    "supportsRevolution": true,
    "deckSpec": {
      "suits": { "Heart": "♥", "Square": "♦", "Spade": "♠", "Clover": "♣" },
      "redSuits": ["Heart", "Square"],
      "defaultOrder": ["3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A", "2"]
    }
  },
  "phase": "LOBBY | EXCHANGE | PLAYING | GAME_OVER",
  "stateVersion": 14,
  "trickNumber": 3,
  "requiredCards": 2,
  "revolution": false,
  "valuesOrder": ["3", "4", "5", "...", "2"],
  "currentPlayerId": "p_abc123",
  "turnDeadline": 1765678912.4,
  "turnTimeoutSec": 45,
  "pile": [{ "id": "K,Heart", "rank": "K", "suit": "Heart", "symbol": "♥" }],
  "pileGroups": [
    {
      "playerId": "ai_123",
      "playerName": "AI - Claire",
      "cards": [{ "id": "K,Heart", "rank": "K", "suit": "Heart", "symbol": "♥" }]
    }
  ],
  "players": [
    {
      "playerId": "p_abc123",
      "name": "Alice",
      "seatIndex": 0,
      "isHuman": true,
      "isHost": true,
      "connected": true,
      "cardCount": 11,
      "folded": false,
      "played": false,
      "won": false,
      "rank": "President",
      "skipReason": null,
      "lastPlayed": [],
      "isCurrentTurn": true
    }
  ],
  "winners": [{ "player": "Alice", "rank": 1, "round": 8, "last_play": "2,Spade", "grade": "President" }],
  "self": {
    "playerId": "p_abc123",
    "name": "Alice",
    "role": "player",
    "isHost": true,
    "hand": [{ "id": "2,Spade", "rank": "2", "suit": "Spade", "symbol": "♠" }],
    "legalActions": {
      "isYourTurn": true,
      "canPlay": true,
      "canFold": true,
      "mustGiveCount": 0,
      "requiredCards": 2,
      "playableCardIds": ["2,Spade"]
    }
  },
  "events": [
    { "seq": 12, "type": "CARDS_PLAYED", "ts": 1765678901.2, "actorId": "ai_123", "payload": { "playerId": "ai_123", "playerName": "AI - Claire", "cards": [...], "remainingCards": 10 } }
  ]
}
```

**Règle d'or** : Le client reste purement visuel. Toutes les règles, validations de tour, échanges et distributions proviennent exclusivement du serveur Python (`/api/rooms/...`).
