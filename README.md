# Card Arena — Le Jeu du Président

Plateforme de jeux de cartes multijoueur **serveur-autoritaire** avec rendu **3D temps réel (Three.js)** et repli automatique en **2.5D**, illustrée avec le **Président** (3 à 6 joueurs) et un **Jeu de Cartes Classique** générique (2 à 12 joueurs).

![Aperçu 3D de Card Arena — Mode Président](docs/images/arena-3d-preview.png)

---

## Lancer le serveur de jeu

### Prérequis
- **Python 3.9+** (testé avec Python 3.11)
- **Node.js 20+** (uniquement requis pour compiler ou modifier le frontend 3D Three.js + Vite ; sans build Vite, le serveur sert automatiquement l'interface 2.5D native)

### Installation et démarrage rapide

1. **Cloner le dépôt et installer le backend Python :**

```shell
git clone https://github.com/Mistayan/President-Game.git
cd President-Game
python -m venv venv
```

*Sous Windows (PowerShell) :*
```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

*Sous Linux / macOS :*
```shell
./venv/bin/python -m pip install -r requirements.txt
```

2. **Compiler l'interface graphique 3D (Three.js + Vite) :**

*Sous Windows (PowerShell — utilisez `npm.cmd` si l'exécution de scripts `.ps1` est restreinte) :*
```powershell
cd frontend
npm.cmd install
npm.cmd run build
cd ..
```

*Sous Linux / macOS :*
```shell
cd frontend && npm install && npm run build && cd ..
```

3. **Démarrer le serveur multijoueur :**

```powershell
# Windows
.\venv\Scripts\python.exe run_server.py
```

```shell
# Linux / macOS
./venv/bin/python run_server.py
```

Le serveur démarre par défaut sur **`http://localhost:5001`** (ou le premier port libre à partir de `5001`) et sert automatiquement le bundle `frontend/dist/` s'il existe, sinon `frontend/`.

### Jouer en multijoueur

Créez une table depuis le salon (choisissez **Président** ou **Jeu de Cartes Classique**, ajustez les IA et personnalisez les règles), puis partagez le **code de salon** ou le lien direct `/?room=<CODE>`.

#### 1. Sur le même poste
- Ouvrez `http://localhost:5001` dans votre navigateur et partagez `http://localhost:5001/?room=<CODE>`.
- Chaque onglet stocke sa session dans `sessionStorage` : vous pouvez donc incarner plusieurs joueurs en ouvrant plusieurs onglets sur le même ordinateur.

#### 2. En réseau local (LAN / même Wi-Fi)
`run_server.py` écoute par défaut sur toutes les interfaces (`0.0.0.0:5001`), ce qui le rend directement accessible aux appareils du même réseau.

1. **Récupérez votre adresse IP locale** (de type `192.168.x.x` ou `10.x.x.x`) :
   - **Windows (PowerShell / CMD) :**
     ```powershell
     ipconfig
     ```
     Repérez la ligne `Adresse IPv4` de votre carte Wi-Fi ou Ethernet active (ou directement via PowerShell : `(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -notmatch 'Loopback' -and $_.IPAddress -notlike '169.254.*' }).IPAddress`).
   - **macOS :**
     ```shell
     ipconfig getifaddr en0
     ```
   - **Linux :**
     ```shell
     hostname -I
     ```
2. **Ouvrez et partagez le lien réseau** : accédez vous-même au jeu via `http://<VOTRE_IP_LOCALE>:5001` (le bouton **Copier lien** dans la barre du haut reprendra ainsi automatiquement cette adresse IP) et envoyez `http://<VOTRE_IP_LOCALE>:5001/?room=<CODE>` aux autres joueurs.
3. **Pare-feu** : si vos amis n'arrivent pas à se connecter en LAN, autorisez le port TCP **`5001`** en entrée (ou Python/`waitress`) dans votre pare-feu local.

#### 3. En ligne via Cloudflare Tunnel (`cloudflared`)
Pour héberger une partie sur Internet **sans ouvrir de port sur votre box/routeur** et bénéficier automatiquement du **HTTPS** (compatible avec le flux temps réel SSE) :

- **Méthode rapide (sans compte Cloudflare) :**
  1. Installez [`cloudflared`](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/) :
     ```powershell
     # Windows (winget)
     winget install --id Cloudflare.cloudflared
     ```
     ```shell
     # macOS (Homebrew)
     brew install cloudflared
     ```
     *(Sous Linux, installez le paquet `cloudflared` via les dépôts Cloudflare ou le binaire officiel.)*
  2. Lancez d'abord le serveur de jeu (`.\venv\Scripts\python.exe run_server.py`), puis ouvrez un second terminal et exposez le port local :
     ```shell
     cloudflared tunnel --url http://localhost:5001
     ```
  3. Copiez l'adresse publique générée (de la forme `https://<sous-domaine>.trycloudflare.com`), ouvrez-la et partagez `https://<sous-domaine>.trycloudflare.com/?room=<CODE>` à vos joueurs (ou cliquez sur **Copier lien** depuis cette URL).

- **Méthode permanente (avec votre propre domaine Cloudflare) :**
  Authentifiez-vous une fois avec `cloudflared tunnel login`, créez un tunnel nommé (`cloudflared tunnel create card-arena`), associez un sous-domaine (`cloudflared tunnel route dns card-arena cartes.votredomaine.tld`), puis redirigez-le vers `http://localhost:5001` via `cloudflared tunnel run` (ou depuis le tableau de bord Cloudflare Zero Trust → *Networks → Tunnels*).

### Options du serveur & tests

```shell
# Exemples d'options pour run_server.py
venv/Scripts/python run_server.py --host 0.0.0.0 --port 5001 --ai-delay-ms 650
venv/Scripts/python run_server.py --save-games          # Enregistre les parties en base/JSON
venv/Scripts/python run_server.py --legacy-president    # Ancien serveur CLI historique
```

**Exécuter les suites de tests :**
```powershell
# Tests Python (moteur, règles, non-régression, autorité serveur, SSE)
.\venv\Scripts\python.exe -m unittest discover -s tests

# Tests JavaScript (store, descripteur, layout 3D, repli WebGL)
cd frontend ; npm.cmd test ; cd ..
```

### Autres modes (CLI historique & Docker)
- **Ancien client terminal (CLI)** : `py run_interface.py` (ou `py setup.py --interface`).
- **Docker Compose (serveur + MongoDB)** :
  ```shell
  docker compose up --force-recreate
  ```

---

## Détails techniques

### 1. Architecture serveur-autoritaire

Toutes les décisions de jeu et validations sont exécutées exclusivement côté serveur dans [models/games/authoritative_engine.py](models/games/authoritative_engine.py) (`AuthoritativeCardSession`) et [models/games/room_manager.py](models/games/room_manager.py) :

- **Source de vérité unique sous verrou (`threading.RLock`)** : le serveur gère l'état canonique (`LOBBY` → `EXCHANGE` → `PLAYING` → `GAME_OVER`), le mélange/distribution des 52 cartes et l'enchaînement des tours (avec minuterie automatique pour les IA et délai de tour côté serveur).
- **Authentification par jeton opaque** : chaque joueur reçoit un jeton unique (`secrets.token_urlsafe`) vérifié en temps constant via `secrets.compare_digest`, protégeant aussi les reconnexions sur les sièges déconnectés en cours de partie.
- **Anti-triche et anti-race (`stateVersion`)** : chaque requête `/play`, `/fold` ou `/give` vérifie l'appartenance des cartes en main, leur unicité, la présence dans le paquet de la partie, la compatibilité avec la pile et la hiérarchie active (y compris inversée sous Révolution), avant toute mutation atomique. Un `expectedVersion` obsolète est rejeté en `409 Conflict`.
- **Aucune fuite d'information cachée** : `get_view_for(token)` filtre chaque snapshot REST et chaque message SSE par destinataire (les mains adverses, l'ordre du paquet et les cartes échangées par d'autres joueurs sont systématiquement masqués).
- **Routes historiques durcies** : les routes Flask héritées de [models/games/game_template.py](models/games/game_template.py), [models/games/card_games/card_game.py](models/games/card_games/card_game.py) et [models/games/card_games/variances/president/president_game.py](models/games/card_games/variances/president/president_game.py) appliquent les mêmes garde-fous (jetons obligatoires, validation de bornes dans [rules.py](rules.py), état de Révolution isolé par instance).

### 2. Moteur générique multi-jeux

Le registre [models/games/registry.py](models/games/registry.py) expose dynamiquement les variantes disponibles via `GET /api/catalog` ainsi que le schéma de leurs règles (`rulesSchema`) et la définition du jeu de cartes (`deckSpec`) :

| Variante | Classe moteur | Joueurs | Particularités |
|---|---|---|---|
| `president` (**Président**) | `PresidentGame` | 3 à 6 | Rangs (Président, Vice, Neutre, Troufion), échanges inter-manches, Révolution (carré), règle Ta-Gueule |
| `card_game` (**Jeu de Cartes Classique**) | `CardGame` | 2 à 12 | Base générique de défausse par plis montants sans hiérarchie de rangs |

L'interface client génère automatiquement les cartes de sélection de jeu et les formulaires de règles à partir de `/api/catalog` : ajouter une nouvelle variante côté Python suffit pour la rendre jouable dans le salon et sur la table.

### 3. API HTTP & flux temps réel (SSE)

Hébergée par [models/games/web_server.py](models/games/web_server.py) :

| Méthode & Route | Rôle |
|---|---|
| `GET /api/health` | État du serveur et nombre de salons actifs |
| `GET /api/catalog` | Catalogue des jeux et schémas de règles configurables |
| `GET /api/rooms` / `POST /api/rooms` | Lister ou créer un salon multijoueur |
| `POST /api/rooms/<id>/join` / `leave` | Rejoindre (ou reconnecter avec jeton), observer ou quitter un salon |
| `POST /api/rooms/<id>/config` | Modifier variante, IA ou règles (hôte uniquement, en `LOBBY`) |
| `POST /api/rooms/<id>/start` | Démarrer la manche ou lancer une revanche (`rematch: true`) |
| `GET /api/rooms/<id>/state` | Snapshot sanitisé spécifique au joueur / spectateur |
| `GET /api/rooms/<id>/events` | Flux Server-Sent Events (`event: state`) sanitisé par client |
| `POST /api/rooms/<id>/play` / `fold` / `give` | Soumettre un coup, passer son tour ou effectuer un échange |
| `POST /api/rooms/<id>/chat` | Envoyer un message dans le chat de table (limité et sanitisé) |

### 4. Interface graphique JS & moteur de rendu 3D pluggable

- **Architecture découplée** : [ApiClient.js](frontend/src/net/ApiClient.js) et [GameStore.js](frontend/src/state/GameStore.js) gèrent la synchronisation serveur et les événements incrémentaux indépendamment du rendu.
- **Contrat de rendu** ([frontend/RENDERER_CONTRACT.md](frontend/RENDERER_CONTRACT.md)) : [RendererRegistry.js](frontend/src/renderer/RendererRegistry.js) sélectionne automatiquement [ThreeArenaRenderer.js](frontend/src/renderer/ThreeArenaRenderer.js) (Three.js / WebGL 2, priorité `100`) et bascule proprement sur [Tabletop2DRenderer.js](frontend/src/renderer/Tabletop2DRenderer.js) (2.5D, priorité `10`) si WebGL 2 est indisponible ou via le sélecteur dans le HUD.
- **Effets visuels 3D** : table PBR thématisée par jeu, cartes 3D recto-verso générées sur canvas haute netteté, main en éventail interactive par raycasting, sièges radiaux jusqu'à 12 joueurs, et animations sur distribution, lancer de plis, échanges, **Révolution**, **Ta-Gueule** et victoire.

---

### Règles du jeu du Président

- Ce jeu se joue de 3 à 6 joueurs (le mode **Jeu de Cartes Classique** accepte de 2 à 12 joueurs).
- L'ordre normal des cartes va du `3` (plus faible) au `2` (plus fort) : `3 < 4 < ... < 10 < J < Q < K < A < 2`.
- Lors de la première manche, le joueur possédant la **Dame de Cœur (`Q♥`)** commence.
- Le premier joueur d'un pli choisit une ou plusieurs cartes de même valeur ; les joueurs suivants doivent fournir le même nombre de cartes d'une valeur supérieure ou égale (ou passer).
- Poser la carte la plus forte (`2` en temps normal, `3` en Révolution) clôt immédiatement le pli (option configurable).
- **Révolution** : poser 4 cartes de même valeur inverse la hiérarchie des cartes pour la manche (ou jusqu'à un autre carré).
- **Ta-Gueule** *(optionnel)* : égaliser exactement le coup précédent fait sauter le tour du joueur suivant.
- Terminer sa main sur la carte la plus forte fait perdre la manche (*Troufion*) si la règle est active.
- En manche suivante, le **Troufion** donne ses meilleures cartes au **Président** (et le **Vice-Troufion** au **Vice-Président** à partir de 5 joueurs), qui choisissent en retour les cartes à rendre. Le **Troufion** entame la manche suivante.

---

### Historique de conception (Rush 1 → Rush 4)

#### Rush 1 — Cartes et Paquet
Générer un deck de 52 cartes et rédiger les méthodes de comparaison (`2 > A > K > Q > J > 10 > ... > 3`).

```mermaid
classDiagram
    Deck *-- Card
    Deck : +[Card] cards
```

#### Rush 2 — Modèle objet & variantes
```mermaid
classDiagram
    Database *-- Game
    Game <|-- CardGame
    GameRules *-- CardGame
    CardGame *-- Deck
    Deck *-- Card
    Game *-- Player
    Player <|-- AIPlayer
    Player <|-- HumanPlayer
    CardGame <|-- PresidentGame
    RankingRules *-- PresidentRankings
    PresidentRules *-- PresidentGame
    PresidentRankings *-- PresidentGame
```

#### Rush 3 — Protocole réseau et serveur Flask
```mermaid
classDiagram
    class Cli{
        StdIO (print / input)
    }
    class Server{
        +receive()
        +send_all()
    }
    class Interface{
        +update()
        +connect()
        +disconnect()
        +start()
    }
    Cli <--> Player
    Cli <--> Game
    Interface <-- Cli
    Server <|-- Game
    Response *-- Server
    Server *-- Interface
```

#### Rush 4 — Interface graphique & rendu 3D serveur-autoritaire
```mermaid
classDiagram
    ThreeArenaRenderer --|> RendererInterface
    Tabletop2DRenderer --|> RendererInterface
    RendererRegistry o-- RendererInterface
    HudOverlay --> ApiClient
    LobbyView --> ApiClient
    ApiClient <--> AuthoritativeWebServer
    AuthoritativeWebServer *-- RoomManager
    RoomManager *-- AuthoritativeCardSession
    AuthoritativeCardSession --> GameVariantSpec
```

#### Avancements :
- [x] Présence d'un fichier `requirements.txt`
- [x] Pertinence du fichier `README.md`
- [x] Gestion de GIT
- [x] Docstrings et nommage méthodes/classes/variables
- [x] Un joueur face à des IA et multijoueur humain temps réel
- [x] Génération des cartes et validation par tests unitaires (Python + JS)
- [x] Présentation CLI et serveur Web autoritaire + SSE
- [x] Présentation graphique aboutie (Arène 3D Three.js + repli 2.5D)
- [x] Fonctionnalités avancées du Président (Révolution, Ta-Gueule, échanges Président/Vice/Troufion)
