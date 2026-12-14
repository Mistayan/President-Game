# -*- coding: utf-8 -*-
"""Server-authoritative multiplayer session engine wrapping CardGame / PresidentGame."""
from __future__ import annotations

import logging
import random
import secrets
import time
from dataclasses import dataclass, field
from threading import RLock, Timer
from typing import Any, Callable, Dict, List, Optional, Set

from models.games.card_games.card import Card
from models.games.card_games.card_game import CardGame
from models.games.card_games.deck import Deck
from models.games.card_games.variances.president.president_game import PresidentGame
from models.games.card_games.variances.president.president_rankings import PresidentRank
from models.games.registry import get_variant_spec, validate_rules_payload
from models.players import AI, Human, Player
from rules import CardGameRules

logger = logging.getLogger(__name__)


class EngineError(Exception):
    """Base error with HTTP status code for authoritative engine rejections."""

    status_code = 400

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class AuthError(EngineError):
    status_code = 401


class ForbiddenError(EngineError):
    status_code = 403


class ConflictError(EngineError):
    status_code = 409


class ValidationError(EngineError):
    status_code = 400


def card_to_id(card: Card) -> str:
    return card.unicode_safe()


def card_to_dict(card: Card) -> dict[str, str]:
    return {
        "id": card_to_id(card),
        "rank": card.number,
        "suit": CardGameRules.COLORS[card.color],
        "symbol": card.color,
    }


def validate_player_name(name: Any) -> str:
    if not isinstance(name, str):
        raise ValidationError("Le nom du joueur doit être une chaîne de caractères")
    cleaned = " ".join(name.split())
    if not cleaned or len(cleaned) > 28:
        raise ValidationError("Le nom du joueur doit contenir entre 1 et 28 caractères")
    if any(ord(ch) < 32 or ch in ("/", "\\", "<", ">") for ch in cleaned):
        raise ValidationError("Le nom du joueur contient des caractères invalides")
    return cleaned


@dataclass
class SeatRecord:
    """Server-owned identity and connection record for a player seat."""

    player_id: str
    player: Player
    is_human: bool
    is_host: bool = False
    connected: bool = True
    token: Optional[str] = None
    ai_key: Optional[str] = None
    skip_reason: Optional[str] = None

    def verify_token(self, candidate: Optional[str]) -> bool:
        if not self.is_human or not self.token or not isinstance(candidate, str) or not candidate:
            return False
        return secrets.compare_digest(self.token, candidate)


@dataclass
class SpectatorRecord:
    """Server-owned spectator record (never holds cards or turn authority)."""

    player_id: str
    name: str
    token: str

    def verify_token(self, candidate: Optional[str]) -> bool:
        if not self.token or not isinstance(candidate, str) or not candidate:
            return False
        return secrets.compare_digest(self.token, candidate)


@dataclass
class PendingExchange:
    """Represents a mandatory post-game card transfer in President rematch."""

    from_player_id: str
    to_player_id: str
    to_name: str
    count: int
    rank_name: str


class AuthoritativeCardSession:
    """Event-driven, lock-protected, server-authoritative card game session."""

    MAX_EVENTS = 200
    MAX_SPECTATORS = 20

    def __init__(
        self,
        room_id: str,
        room_name: str,
        host_name: str,
        game_type: str = "president",
        ai_count: int | None = None,
        rules_override: dict[str, Any] | None = None,
        ai_delay_ms: int = 650,
        save_games: bool = False,
        on_change: Optional[Callable[[str], None]] = None,
    ):
        self._lock = RLock()
        self.room_id = room_id
        self.room_name = validate_player_name(room_name or f"Salon {room_id}")
        self.ai_delay_ms = max(0, int(ai_delay_ms))
        self.save_games = save_games
        self._on_change = on_change
        self._notify_pending: bool = False
        self.last_activity: float = time.monotonic()
        self._timer: Optional[Timer] = None
        self._closed = False

        try:
            spec = get_variant_spec(game_type)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        self.game_type = spec.id
        self.spec = spec
        self.ai_count = (
            spec.default_ai if ai_count is None else self._validate_ai_count(ai_count, 1)
        )

        # Build lobby rules instance
        initial_total = max(spec.min_players, 1 + self.ai_count)
        self.rules = spec.rules_class(initial_total)
        if rules_override is not None:
            try:
                validate_rules_payload(self.game_type, rules_override, self.rules)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc

        self.phase: str = "LOBBY"  # LOBBY | EXCHANGE | PLAYING | GAME_OVER
        self.state_version: int = 1
        self._event_seq: int = 0
        self._events: list[dict[str, Any]] = []

        self.seats: list[SeatRecord] = []
        self.spectators: list[SpectatorRecord] = []

        self.game: Optional[CardGame] = None
        self.pile_groups: list[dict[str, Any]] = []
        self.current_player_idx: Optional[int] = None
        self.last_play_idx: Optional[int] = None
        self.turn_deadline: Optional[float] = None
        self.trick_number: int = 0
        self.last_winners_ladder: list[dict[str, Any]] = []
        self.previous_rank_names: dict[str, str] = {}
        self.pending_exchanges: dict[str, PendingExchange] = {}
        self.chat_timestamps: dict[str, list[float]] = {}

        # Register host
        clean_host = validate_player_name(host_name)
        host_player = Human(clean_host)
        host_token = secrets.token_urlsafe(32)
        host_seat = SeatRecord(
            player_id=f"p_{secrets.token_hex(6)}",
            player=host_player,
            is_human=True,
            is_host=True,
            connected=True,
            token=host_token,
        )
        self.seats.append(host_seat)
        self._sync_lobby_ai_seats()

        self._emit(
            "ROOM_CREATED",
            actor_id=host_seat.player_id,
            payload={
                "roomId": self.room_id,
                "roomName": self.room_name,
                "gameType": self.game_type,
                "hostName": clean_host,
            },
        )

    @property
    def host_seat(self) -> Optional[SeatRecord]:
        return next((s for s in self.seats if s.is_host), None)

    @property
    def host_token(self) -> Optional[str]:
        host = self.host_seat
        return host.token if host else None

    @property
    def host_id(self) -> Optional[str]:
        host = self.host_seat
        return host.player_id if host else None

    def _validate_ai_count(self, ai_count: Any, human_count: int) -> int:
        if isinstance(ai_count, bool) or not isinstance(ai_count, int):
            raise ValidationError("aiCount doit être un entier")
        max_ai = max(0, self.spec.max_players - max(1, human_count))
        if ai_count < 0 or ai_count > max_ai:
            raise ValidationError(f"aiCount doit être compris entre 0 et {max_ai}")
        return ai_count

    def _sync_lobby_ai_seats(self) -> None:
        """Keep AI seats aligned with ai_count and max_players while in LOBBY."""
        humans = [s for s in self.seats if s.is_human]
        existing_ais = [s for s in self.seats if not s.is_human]
        allowed_ai = min(self.ai_count, max(0, self.spec.max_players - len(humans)))
        self.ai_count = allowed_ai

        kept_ais = existing_ais[:allowed_ai]
        used_names = {s.player.name for s in humans} | {s.player.name for s in kept_ais}
        while len(kept_ais) < allowed_ai:
            ai_player = None
            for _ in range(20):
                candidate = AI()
                if candidate.name not in used_names:
                    ai_player = candidate
                    break
            if ai_player is None:
                bot_idx = len(kept_ais) + 1
                while f"Bot {bot_idx}" in used_names:
                    bot_idx += 1
                ai_player = AI(name=f"Bot {bot_idx}")
            used_names.add(ai_player.name)
            kept_ais.append(
                SeatRecord(
                    player_id=f"ai_{secrets.token_hex(5)}",
                    player=ai_player,
                    is_human=False,
                    is_host=False,
                    connected=True,
                )
            )
        self.seats = humans + kept_ais

    def _emit(
        self,
        event_type: str,
        actor_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
        private_for: Optional[Set[str]] = None,
        redacted_payload: Optional[dict[str, Any]] = None,
    ) -> None:
        self._event_seq += 1
        entry: dict[str, Any] = {
            "seq": self._event_seq,
            "type": event_type,
            "ts": round(time.time(), 3),
            "actorId": actor_id,
            "payload": payload or {},
        }
        if private_for is not None:
            entry["_privateFor"] = set(private_for)
            entry["_redactedPayload"] = redacted_payload or {}
        self._events.append(entry)
        if len(self._events) > self.MAX_EVENTS:
            self._events = self._events[-self.MAX_EVENTS :]

    def _bump(self) -> None:
        self.state_version += 1
        self.last_activity = time.monotonic()
        self._schedule_next_step_locked()
        self._notify_pending = True

    def _flush_notification(self) -> None:
        should_notify = False
        with self._lock:
            if self._notify_pending and not self._closed:
                self._notify_pending = False
                should_notify = True
            else:
                self._notify_pending = False
        if should_notify and self._on_change:
            self._on_change(self.room_id)

    def has_connected_humans_or_spectators(self) -> bool:
        with self._lock:
            return any(s.is_human and s.connected for s in self.seats) or bool(self.spectators)

    def is_abandoned_now(self) -> bool:
        with self._lock:
            if self.spectators:
                return False
            if self.phase == "LOBBY":
                return not any(s.is_human for s in self.seats)
            if self.phase == "GAME_OVER":
                return not any(s.is_human and s.connected for s in self.seats)
            return False

    def _cancel_timer_locked(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._notify_pending = False
            self._cancel_timer_locked()

    def _schedule_next_step_locked(self) -> None:
        self._cancel_timer_locked()
        if self._closed or self.phase not in ("PLAYING", "EXCHANGE"):
            return
        if self.ai_delay_ms == 0:
            return

        delay: Optional[float] = None
        if self.phase == "PLAYING" and self.current_player_idx is not None:
            seat = self.seats[self.current_player_idx]
            if not seat.is_human:
                delay = self.ai_delay_ms / 1000.0
            elif self.turn_deadline is not None:
                delay = max(0.05, self.turn_deadline - time.time())
        elif self.phase == "EXCHANGE" and self.pending_exchanges:
            if self.turn_deadline is not None:
                delay = max(0.05, self.turn_deadline - time.time())

        if delay is not None:
            timer = Timer(delay, self._on_timer)
            timer.daemon = True
            self._timer = timer
            timer.start()

    def _on_timer(self) -> None:
        try:
            with self._lock:
                if self._closed or self.phase not in ("PLAYING", "EXCHANGE"):
                    return
                if self.phase == "PLAYING" and self.current_player_idx is not None:
                    seat = self.seats[self.current_player_idx]
                    if not seat.is_human:
                        self._step_ai_turn_locked()
                    elif self.turn_deadline is not None and time.time() >= self.turn_deadline:
                        self._auto_resolve_human_timeout_locked(seat)
                elif self.phase == "EXCHANGE" and self.pending_exchanges:
                    if self.turn_deadline is not None and time.time() >= self.turn_deadline:
                        self._auto_resolve_exchanges_timeout_locked()
        finally:
            self._flush_notification()

    def _drive_ai_sync_locked(self) -> None:
        """When ai_delay_ms == 0, resolve consecutive AI turns synchronously."""
        if self.ai_delay_ms != 0:
            return
        guard = 0
        while (
            self.phase == "PLAYING"
            and self.current_player_idx is not None
            and not self.seats[self.current_player_idx].is_human
        ):
            guard += 1
            if guard > 500:
                raise RuntimeError("AI loop safety limit exceeded")
            self._step_ai_turn_locked()

    # ---------- Membership / Config / Start ----------

    def join(
        self, player_name: str, token: Optional[str] = None, as_spectator: bool = False
    ) -> dict[str, Any]:
        try:
            with self._lock:
                clean_name = validate_player_name(player_name)

                # Reconnect / idempotent join by existing seat name
                existing_seat = next((s for s in self.seats if s.player.name == clean_name), None)
                if existing_seat:
                    if existing_seat.is_human and existing_seat.verify_token(token):
                        was_disconnected = not existing_seat.connected
                        existing_seat.connected = True
                        current_host = self.host_seat
                        host_transferred = False
                        if not current_host or not current_host.connected:
                            for s in self.seats:
                                s.is_host = s.player_id == existing_seat.player_id
                            host_transferred = True
                        if was_disconnected or host_transferred:
                            payload: dict[str, Any] = {
                                "playerId": existing_seat.player_id,
                                "name": clean_name,
                            }
                            if host_transferred:
                                payload["newHostId"] = existing_seat.player_id
                                payload["newHostName"] = clean_name
                            self._emit(
                                "PLAYER_RECONNECTED",
                                actor_id=existing_seat.player_id,
                                payload=payload,
                            )
                            self._bump()
                        return {
                            "playerId": existing_seat.player_id,
                            "playerName": clean_name,
                            "token": existing_seat.token,
                            "role": "player",
                            "reconnected": True,
                        }
                    if existing_seat.is_human and not existing_seat.connected:
                        raise AuthError("Ce siège est réservé ; jeton de reconnexion requis")
                    raise ConflictError("Ce nom de joueur est déjà pris dans ce salon")

                existing_spec = next((sp for sp in self.spectators if sp.name == clean_name), None)
                if existing_spec:
                    if existing_spec.verify_token(token):
                        return {
                            "playerId": existing_spec.player_id,
                            "playerName": clean_name,
                            "token": existing_spec.token,
                            "role": "spectator",
                            "reconnected": True,
                        }
                    raise ConflictError("Ce nom de spectateur est déjà utilisé")

                if self.phase != "LOBBY" or as_spectator:
                    if len(self.spectators) >= self.MAX_SPECTATORS:
                        raise ConflictError("Nombre maximal de spectateurs atteint")
                    spec_rec = SpectatorRecord(
                        player_id=f"sp_{secrets.token_hex(6)}",
                        name=clean_name,
                        token=secrets.token_urlsafe(32),
                    )
                    self.spectators.append(spec_rec)
                    self._emit(
                        "PLAYER_JOINED",
                        actor_id=spec_rec.player_id,
                        payload={"playerId": spec_rec.player_id, "name": clean_name, "role": "spectator"},
                    )
                    self._bump()
                    return {
                        "playerId": spec_rec.player_id,
                        "playerName": clean_name,
                        "token": spec_rec.token,
                        "role": "spectator",
                        "reconnected": False,
                    }

                humans = [s for s in self.seats if s.is_human]
                if len(humans) >= self.spec.max_players:
                    raise ConflictError("Le salon est complet")

                new_player = Human(clean_name)
                new_seat = SeatRecord(
                    player_id=f"p_{secrets.token_hex(6)}",
                    player=new_player,
                    is_human=True,
                    is_host=False,
                    connected=True,
                    token=secrets.token_urlsafe(32),
                )
                self.seats.append(new_seat)
                self._sync_lobby_ai_seats()
                self._emit(
                    "PLAYER_JOINED",
                    actor_id=new_seat.player_id,
                    payload={"playerId": new_seat.player_id, "name": clean_name, "role": "player"},
                )
                self._bump()
                return {
                    "playerId": new_seat.player_id,
                    "playerName": clean_name,
                    "token": new_seat.token,
                    "role": "player",
                    "reconnected": False,
                }
        finally:
            self._flush_notification()

    def leave(self, token: Optional[str]) -> dict[str, Any]:
        try:
            with self._lock:
                actor = self._authenticate(token)
                if isinstance(actor, SpectatorRecord):
                    self.spectators = [sp for sp in self.spectators if sp.player_id != actor.player_id]
                    self._emit(
                        "PLAYER_LEFT",
                        actor_id=actor.player_id,
                        payload={"playerId": actor.player_id, "name": actor.name, "role": "spectator"},
                    )
                    self._bump()
                    return {"left": True, "role": "spectator"}

                seat = actor
                if self.phase == "LOBBY":
                    self.seats = [s for s in self.seats if s.player_id != seat.player_id]
                    if seat.is_host:
                        next_host = next((s for s in self.seats if s.is_human), None)
                        if next_host:
                            next_host.is_host = True
                    self._sync_lobby_ai_seats()
                    self._emit(
                        "PLAYER_LEFT",
                        actor_id=seat.player_id,
                        payload={
                            "playerId": seat.player_id,
                            "name": seat.player.name,
                            "role": "player",
                            "permanent": True,
                        },
                    )
                else:
                    seat.connected = False
                    payload: dict[str, Any] = {
                        "playerId": seat.player_id,
                        "name": seat.player.name,
                        "role": "player",
                        "permanent": False,
                    }
                    if seat.is_host:
                        next_host = next(
                            (
                                s
                                for s in self.seats
                                if s.is_human and s.connected and s.player_id != seat.player_id
                            ),
                            None,
                        )
                        if next_host:
                            seat.is_host = False
                            next_host.is_host = True
                            payload["newHostId"] = next_host.player_id
                            payload["newHostName"] = next_host.player.name
                    self._emit(
                        "PLAYER_LEFT",
                        actor_id=seat.player_id,
                        payload=payload,
                    )
                self._bump()
                return {"left": True, "role": "player"}
        finally:
            self._flush_notification()

    def configure(
        self,
        token: Optional[str],
        game_type: Optional[str] = None,
        ai_count: Optional[int] = None,
        rules: Optional[dict[str, Any]] = None,
        room_name: Optional[str] = None,
    ) -> dict[str, Any]:
        try:
            with self._lock:
                seat = self._require_host(token)
                if self.phase != "LOBBY":
                    raise ConflictError("Impossible de modifier la configuration pendant une partie")

                if room_name is not None:
                    self.room_name = validate_player_name(room_name)

                new_spec = self.spec
                if game_type is not None and game_type != self.game_type:
                    try:
                        new_spec = get_variant_spec(game_type)
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                    humans = [s for s in self.seats if s.is_human]
                    if len(humans) > new_spec.max_players:
                        raise ValidationError(
                            f"Trop de joueurs humains ({len(humans)}) pour {new_spec.name} (max {new_spec.max_players})"
                        )
                    self.spec = new_spec
                    self.game_type = new_spec.id
                    total = max(new_spec.min_players, len(humans))
                    self.rules = new_spec.rules_class(total)
                    if ai_count is None:
                        self.ai_count = min(new_spec.default_ai, max(0, new_spec.max_players - len(humans)))

                if ai_count is not None:
                    humans = [s for s in self.seats if s.is_human]
                    self.ai_count = self._validate_ai_count(ai_count, len(humans))

                if rules is not None:
                    try:
                        validate_rules_payload(self.game_type, rules, self.rules)
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc

                self._sync_lobby_ai_seats()
                self._emit(
                    "CONFIG_UPDATED",
                    actor_id=seat.player_id,
                    payload={
                        "gameType": self.game_type,
                        "aiCount": self.ai_count,
                        "rules": self.rules.to_json(),
                        "roomName": self.room_name,
                    },
                )
                self._bump()
                return self.get_view_for(token)
        finally:
            self._flush_notification()

    def start_game(self, token: Optional[str], rematch: bool = False) -> dict[str, Any]:
        try:
            with self._lock:
                host = self._require_host(token)
                if rematch:
                    if self.phase != "GAME_OVER":
                        raise ConflictError("Une revanche ne peut être lancée qu'après la fin d'une partie")
                elif self.phase != "LOBBY":
                    raise ConflictError("La partie est déjà en cours")

                # Remove disconnected human seats when launching a rematch/new round
                if rematch:
                    self.seats = [s for s in self.seats if (not s.is_human) or s.connected]
                    if not any(s.is_host for s in self.seats):
                        first_h = next((s for s in self.seats if s.is_human), None)
                        if first_h:
                            first_h.is_host = True

                self._sync_lobby_ai_seats()
                total_players = len(self.seats)
                if not (self.spec.min_players <= total_players <= self.spec.max_players):
                    raise ValidationError(
                        f"{self.spec.name} requiert entre {self.spec.min_players} et {self.spec.max_players} joueurs "
                        f"(actuellement {total_players})."
                    )

                # Instantiate underlying engine class cleanly without recreating players
                game = self.spec.game_class(0, total_players, save=self.save_games)
                # Replace placeholder AI instances with authoritative seat player objects
                game.players = [seat.player for seat in self.seats]
                game.game_rules = self.spec.rules_class(total_players)
                game.game_rules.update(self.rules)
                game.deck = Deck(game.game_rules)
                for seat in self.seats:
                    seat.player.reset()
                    seat.player.set_game(game)
                    seat.skip_reason = None
                    if not rematch:
                        seat.player.set_rank(None)

                self.game = game
                self.pile_groups = []
                self.last_play_idx = None
                self.pending_exchanges = {}
                self.trick_number = 1

                # Deal cards server-side
                game._free_pile()
                game.plays = []
                game._turn = 1
                game._run = True
                game.required_cards = 0
                game.deck.shuffle()
                game._distribute()
                for seat in self.seats:
                    seat.player.sort_hand(game.game_rules.values)

                if isinstance(game, PresidentGame) and game.game_rules.new_game_reset_revolution:
                    game._revolution = False
                    game.game_rules.values = list(CardGameRules.VALUES)
                    for seat in self.seats:
                        seat.player.sort_hand(game.game_rules.values)

                self._emit(
                    "GAME_STARTED",
                    actor_id=host.player_id,
                    payload={
                        "gameType": self.game_type,
                        "rematch": rematch,
                        "players": [
                            {"playerId": s.player_id, "name": s.player.name, "cardCount": len(s.player.hand)}
                            for s in self.seats
                        ],
                    },
                )
                self._emit(
                    "CARDS_DEALT",
                    payload={"counts": {s.player_id: len(s.player.hand) for s in self.seats}},
                )

                # Decide starting phase: EXCHANGE (President rematch with ranks) vs PLAYING
                if (
                    rematch
                    and isinstance(game, PresidentGame)
                    and self.spec.supports_exchanges
                    and self.last_winners_ladder
                ):
                    if self._setup_president_exchanges_locked():
                        self._bump()
                        self._drive_ai_sync_locked()
                        return self.get_view_for(token)

                self._begin_playing_phase_locked(starter_idx=self._pick_starting_player_locked(rematch=rematch))
                self._bump()
                self._drive_ai_sync_locked()
                return self.get_view_for(token)
        finally:
            self._flush_notification()

    def _pick_starting_player_locked(self, rematch: bool) -> int:
        assert self.game is not None
        if rematch and isinstance(self.game, PresidentGame):
            for idx, seat in enumerate(self.seats):
                if seat.player.rank and seat.player.rank.rank_name == "Troufion":
                    return idx
        if self.game.game_rules.queen_of_heart_start_first_game:
            queen_val = CardGameRules.VALUES[-4]  # "Q"
            heart_symbol = list(CardGameRules.COLORS)[0]  # "♥"
            for idx, seat in enumerate(self.seats):
                if any(c.number == queen_val and c.color == heart_symbol for c in seat.player.hand):
                    return idx
        return random.randint(0, len(self.seats) - 1)

    def _setup_president_exchanges_locked(self) -> bool:
        """Apply PresidentRank assignments and mandatory/voluntary exchanges."""
        assert isinstance(self.game, PresidentGame)
        total = len(self.seats)
        # Map previous finishing order (only seats still in game)
        ordered_names = [row["player"] for row in self.last_winners_ladder]
        active_in_order = [
            seat
            for name in ordered_names
            for seat in self.seats
            if seat.player.name == name
        ]
        # Any brand-new players join in middle if rank count matches
        if len(active_in_order) != total or total < 3:
            for seat in self.seats:
                seat.player.set_rank(None)
            return False

        for pos, seat in enumerate(active_in_order, start=1):
            PresidentRank(pos, seat.player, total)

        # Pair lowest -> highest (Troufion <-> President, Vice-Troufion <-> Vice-President)
        need_human_choice = False
        for i in range(total):
            giver = active_in_order[total - 1 - i]
            receiver = active_in_order[i]
            if not giver.player.rank or giver.player.rank.advantage == 0:
                continue
            adv = giver.player.rank.advantage
            count = abs(adv)
            if adv < 0:
                # Troufion / Vice-Troufion automatically surrenders strongest cards
                cards_given: list[Card] = []
                for _ in range(count):
                    best = max(giver.player.hand, key=self.game.card_power)
                    removed = giver.player.remove_from_hand(best)
                    if removed:
                        receiver.player.add_to_hand(removed)
                        cards_given.append(removed)
                receiver.player.sort_hand(self.game.game_rules.values)
                self._emit(
                    "CARDS_EXCHANGED",
                    actor_id=giver.player_id,
                    payload={
                        "fromId": giver.player_id,
                        "fromName": giver.player.name,
                        "toId": receiver.player_id,
                        "toName": receiver.player.name,
                        "count": len(cards_given),
                        "cards": [card_to_dict(c) for c in cards_given],
                        "automatic": True,
                    },
                    private_for={giver.player_id, receiver.player_id},
                    redacted_payload={
                        "fromId": giver.player_id,
                        "fromName": giver.player.name,
                        "toId": receiver.player_id,
                        "toName": receiver.player.name,
                        "count": len(cards_given),
                        "cards": None,
                        "automatic": True,
                    },
                )
            else:
                # President / Vice-President chooses `count` cards to give back
                if giver.is_human:
                    need_human_choice = True
                    self.pending_exchanges[giver.player_id] = PendingExchange(
                        from_player_id=giver.player_id,
                        to_player_id=receiver.player_id,
                        to_name=receiver.player.name,
                        count=count,
                        rank_name=giver.player.rank.rank_name,
                    )
                    self._emit(
                        "EXCHANGE_REQUIRED",
                        actor_id=giver.player_id,
                        payload={
                            "fromId": giver.player_id,
                            "toId": receiver.player_id,
                            "toName": receiver.player.name,
                            "count": count,
                            "rank": giver.player.rank.rank_name,
                        },
                    )
                else:
                    self._perform_ai_give_locked(giver, receiver, count)

        if need_human_choice:
            self.phase = "EXCHANGE"
            self.current_player_idx = None
            self.turn_deadline = time.time() + self.game.game_rules.turn_timeout_sec
            return True

        self._begin_playing_phase_locked(starter_idx=self._pick_starting_player_locked(rematch=True))
        return True

    def _perform_ai_give_locked(self, giver: SeatRecord, receiver: SeatRecord, count: int) -> None:
        assert self.game is not None
        cards_given: list[Card] = []
        for _ in range(count):
            weakest = min(giver.player.hand, key=self.game.card_power)
            removed = giver.player.remove_from_hand(weakest)
            if removed:
                receiver.player.add_to_hand(removed)
                cards_given.append(removed)
        receiver.player.sort_hand(self.game.game_rules.values)
        self._emit(
            "CARDS_EXCHANGED",
            actor_id=giver.player_id,
            payload={
                "fromId": giver.player_id,
                "fromName": giver.player.name,
                "toId": receiver.player_id,
                "toName": receiver.player.name,
                "count": len(cards_given),
                "cards": [card_to_dict(c) for c in cards_given],
                "automatic": True,
            },
            private_for={giver.player_id, receiver.player_id},
            redacted_payload={
                "fromId": giver.player_id,
                "fromName": giver.player.name,
                "toId": receiver.player_id,
                "toName": receiver.player.name,
                "count": len(cards_given),
                "cards": None,
                "automatic": True,
            },
        )

    def _begin_playing_phase_locked(self, starter_idx: int) -> None:
        assert self.game is not None
        self.phase = "PLAYING"
        self.current_player_idx = starter_idx
        self.last_play_idx = None
        self.game.next_player_index = starter_idx
        for seat in self.seats:
            seat.player.set_played(False)
            seat.player.set_fold(False)
            seat.player.is_action_required = False
            seat.skip_reason = None
        starter = self.seats[starter_idx]
        starter.player.is_action_required = True
        self.turn_deadline = (
            time.time() + self.game.game_rules.turn_timeout_sec
            if starter.is_human
            else None
        )

    # ---------- Gameplay Actions ----------

    def submit_give(
        self, token: Optional[str], card_ids: Any, expected_version: Optional[int] = None
    ) -> dict[str, Any]:
        try:
            with self._lock:
                seat = self._require_human_seat(token)
                self._check_version(expected_version)
                if self.phase != "EXCHANGE":
                    raise ConflictError("Aucun échange de cartes n'est en cours")
                pending = self.pending_exchanges.get(seat.player_id)
                if not pending:
                    raise ConflictError("Aucun échange attendu de votre part")

                cards = self._resolve_owned_cards(seat, card_ids)
                if len(cards) != pending.count:
                    raise ValidationError(f"Vous devez donner exactement {pending.count} carte(s)")

                receiver = next((s for s in self.seats if s.player_id == pending.to_player_id), None)
                if not receiver:
                    raise EngineError("Destinataire introuvable", 500)

                assert self.game is not None
                for card in cards:
                    self.game.player_give_to(seat.player, card, receiver.player)
                receiver.player.sort_hand(self.game.game_rules.values)
                del self.pending_exchanges[seat.player_id]

                self._emit(
                    "CARDS_EXCHANGED",
                    actor_id=seat.player_id,
                    payload={
                        "fromId": seat.player_id,
                        "fromName": seat.player.name,
                        "toId": receiver.player_id,
                        "toName": receiver.player.name,
                        "count": len(cards),
                        "cards": [card_to_dict(c) for c in cards],
                        "automatic": False,
                    },
                    private_for={seat.player_id, receiver.player_id},
                    redacted_payload={
                        "fromId": seat.player_id,
                        "fromName": seat.player.name,
                        "toId": receiver.player_id,
                        "toName": receiver.player.name,
                        "count": len(cards),
                        "cards": None,
                        "automatic": False,
                    },
                )

                if not self.pending_exchanges:
                    self._begin_playing_phase_locked(starter_idx=self._pick_starting_player_locked(rematch=True))

                self._bump()
                self._drive_ai_sync_locked()
                return self.get_view_for(token)
        finally:
            self._flush_notification()

    def submit_play(
        self, token: Optional[str], card_ids: Any, expected_version: Optional[int] = None
    ) -> dict[str, Any]:
        try:
            with self._lock:
                seat = self._require_human_seat(token)
                self._check_version(expected_version)
                self._require_active_turn(seat)
                cards = self._resolve_owned_cards(seat, card_ids)
                self._commit_play_locked(self.current_player_idx, seat, cards)
                self._bump()
                self._drive_ai_sync_locked()
                return self.get_view_for(token)
        finally:
            self._flush_notification()

    def submit_fold(
        self, token: Optional[str], expected_version: Optional[int] = None
    ) -> dict[str, Any]:
        try:
            with self._lock:
                seat = self._require_human_seat(token)
                self._check_version(expected_version)
                self._require_active_turn(seat)
                assert self.game is not None
                if not self.game.pile and self.game.required_cards == 0:
                    raise ValidationError("Impossible de passer votre tour en ouvrant un pli")
                self._commit_fold_locked(self.current_player_idx, seat)
                self._bump()
                self._drive_ai_sync_locked()
                return self.get_view_for(token)
        finally:
            self._flush_notification()

    def post_chat(self, token: Optional[str], text: Any) -> dict[str, Any]:
        try:
            with self._lock:
                actor = self._authenticate(token)
                if not isinstance(text, str):
                    raise ValidationError("Le message doit être une chaîne de caractères")
                cleaned = " ".join(text.split())
                if not cleaned or len(cleaned) > 200:
                    raise ValidationError("Le message doit contenir entre 1 et 200 caractères")
                if any(ord(ch) < 32 for ch in cleaned):
                    raise ValidationError("Le message contient des caractères interdits")

                now = time.time()
                timestamps = [t for t in self.chat_timestamps.get(actor.player_id, []) if now - t < 10.0]
                if len(timestamps) >= 6:
                    raise EngineError("Trop de messages envoyés, patientez un instant", 429)
                timestamps.append(now)
                self.chat_timestamps[actor.player_id] = timestamps

                actor_name = actor.name if isinstance(actor, SpectatorRecord) else actor.player.name
                self._emit(
                    "CHAT_MESSAGE",
                    actor_id=actor.player_id,
                    payload={
                        "senderId": actor.player_id,
                        "senderName": actor_name,
                        "text": cleaned,
                    },
                )
                self._bump()
                return {"sent": True}
        finally:
            self._flush_notification()

    def _resolve_owned_cards(self, seat: SeatRecord, card_ids: Any) -> list[Card]:
        assert self.game is not None
        if not isinstance(card_ids, list) or not card_ids:
            raise ValidationError("Vous devez sélectionner au moins une carte")
        if len(card_ids) > 12:
            raise ValidationError("Trop de cartes sélectionnées")

        resolved: list[Card] = []
        used_indices: set[int] = set()
        for raw_id in card_ids:
            if not isinstance(raw_id, str) or "," not in raw_id:
                raise ValidationError(f"Identifiant de carte invalide : {raw_id!r}")
            rank, suit_name = raw_id.split(",", 1)
            suit_symbol = Card.from_unicode(suit_name)
            if not suit_symbol:
                raise ValidationError(f"Couleur de carte inconnue : {suit_name!r}")

            found_idx = next(
                (
                    i
                    for i, owned in enumerate(seat.player.hand)
                    if i not in used_indices and owned.number == rank and owned.color == suit_symbol
                ),
                None,
            )
            if found_idx is None:
                raise ValidationError(f"Carte absente de votre main ou dupliquée : {raw_id}")
            card_obj = seat.player.hand[found_idx]
            if not self.game.valid_card(card_obj):
                raise ValidationError("Carte invalide pour cette partie")
            used_indices.add(found_idx)
            resolved.append(card_obj)
        return resolved

    def _commit_play_locked(self, seat_idx: int, seat: SeatRecord, cards: list[Card]) -> None:
        assert self.game is not None
        if len({c.number for c in cards}) != 1:
            raise ValidationError("Toutes les cartes jouées ensemble doivent avoir la même valeur")
        if self.game.required_cards and len(cards) != self.game.required_cards:
            raise ValidationError(
                f"Vous devez jouer exactement {self.game.required_cards} carte(s)"
            )
        if not all(self.game.card_can_be_played(c) for c in cards):
            raise ValidationError("Votre combinaison ne bat pas le pli actuel")

        # Validation succeeded: mutate state atomically
        for card in cards:
            removed = seat.player.remove_from_hand(card)
            if removed is None:
                raise EngineError("Incohérence de main serveur", 500)
            self.game.pile.append(removed)

        if self.game.required_cards == 0:
            self.game.required_cards = len(cards)

        seat.player.last_played = list(cards)
        seat.player.set_played(True)
        seat.player.is_action_required = False
        seat.skip_reason = None
        self.last_play_idx = seat_idx

        card_dicts = [card_to_dict(c) for c in cards]
        self.pile_groups.append(
            {
                "playerId": seat.player_id,
                "playerName": seat.player.name,
                "cards": card_dicts,
            }
        )
        self._emit(
            "CARDS_PLAYED",
            actor_id=seat.player_id,
            payload={
                "playerId": seat.player_id,
                "playerName": seat.player.name,
                "cards": card_dicts,
                "remainingCards": len(seat.player.hand),
            },
        )

        # Variant rules: Revolution (4 cards) & Ta-Gueule (exact match with previous group)
        if isinstance(self.game, PresidentGame):
            if len(cards) == 4 and self.game.game_rules.use_revolution:
                self.game.set_revolution()
                self._emit(
                    "REVOLUTION_TRIGGERED",
                    actor_id=seat.player_id,
                    payload={
                        "revolution": self.game.revolution,
                        "valuesOrder": list(self.game.game_rules.values),
                    },
                )
            if self.game.skip_next_player_rule_apply:
                skipped_idx = self._find_next_active_idx_locked(seat_idx)
                if skipped_idx is not None and skipped_idx != seat_idx:
                    skipped_seat = self.seats[skipped_idx]
                    skipped_seat.player.set_played(True)
                    skipped_seat.skip_reason = "TA_GUEULE"
                    self._emit(
                        "TA_GUEULE_TRIGGERED",
                        actor_id=seat.player_id,
                        payload={
                            "byId": seat.player_id,
                            "byName": seat.player.name,
                            "skippedId": skipped_seat.player_id,
                            "skippedName": skipped_seat.player.name,
                        },
                    )

        # Check player finish (winning or losing on best card)
        if len(seat.player.hand) == 0:
            lost = self.game.player_lost(seat.player)
            if not lost:
                self.game.set_win(seat.player, True)
            self._emit(
                "PLAYER_FINISHED",
                actor_id=seat.player_id,
                payload={
                    "playerId": seat.player_id,
                    "playerName": seat.player.name,
                    "won": not lost,
                    "position": len(self.game._winners) if not lost else len(self.seats),
                },
            )

        self._advance_after_action_locked(actor_idx=seat_idx, played_cards=True)

    def _commit_fold_locked(self, seat_idx: int, seat: SeatRecord) -> None:
        assert self.game is not None
        seat.player.set_fold(True)
        seat.player.set_played(True)
        seat.player.is_action_required = False
        seat.skip_reason = "FOLDED"
        self._emit(
            "PLAYER_FOLDED",
            actor_id=seat.player_id,
            payload={"playerId": seat.player_id, "playerName": seat.player.name},
        )
        self._advance_after_action_locked(actor_idx=seat_idx, played_cards=False)

    def _advance_after_action_locked(self, actor_idx: int, played_cards: bool) -> None:
        assert self.game is not None

        # Check game over
        if not self.game._run_condition:
            self._finish_game_locked()
            return

        # Best card closes the round immediately
        if played_cards and self.game.game_rules.playing_best_card_end_round and self.game.best_card_played:
            self._clear_round_locked(next_leader_idx=actor_idx, reason="best_card")
            return

        # Look for next active player (not folded, not played, not won)
        next_idx = self._find_next_active_idx_locked(actor_idx)
        if next_idx is None:
            # Sub-round finished: check whether trick closes or continues
            non_folded_alive = [
                i for i, s in enumerate(self.seats) if not s.player.won and not s.player.folded
            ]
            should_clear = False
            if self.game.everyone_folded or not non_folded_alive:
                should_clear = True
            elif (
                self.game.game_rules.wait_next_round_if_folded
                and len(non_folded_alive) == 1
                and non_folded_alive[0] == self.last_play_idx
            ):
                should_clear = True

            if should_clear:
                leader = self.last_play_idx if self.last_play_idx is not None else actor_idx
                self._clear_round_locked(next_leader_idx=leader, reason="folded")
                return

            # Continue current trick: reset played flags (and fold flags if fold_means_played is False)
            for s in self.seats:
                if not s.player.won:
                    if s.skip_reason == "TA_GUEULE":
                        # Preserve the one-turn Ta-Gueule skip across this sub-round boundary
                        s.player.set_played(True)
                        s.skip_reason = "TA_GUEULE_SKIPPED"
                    else:
                        s.player.set_played(False)
                        if not self.game.game_rules.wait_next_round_if_folded:
                            s.player.set_fold(False)
                        s.skip_reason = "FOLDED" if s.player.folded else None

            start_search = self.last_play_idx if self.last_play_idx is not None else actor_idx
            next_idx = self._find_next_active_idx_locked(start_search)
            if next_idx is None:
                # Everyone alive folded or won
                self._clear_round_locked(next_leader_idx=start_search, reason="folded")
                return

        self._activate_seat_locked(next_idx)

    def _clear_round_locked(self, next_leader_idx: int, reason: str) -> None:
        assert self.game is not None
        winner_seat = self.seats[self.last_play_idx] if self.last_play_idx is not None else self.seats[next_leader_idx]
        self.game._free_pile()
        self.pile_groups = []
        self.game.required_cards = 0
        self.trick_number += 1
        self.game._turn = self.trick_number

        for s in self.seats:
            s.player.set_played(False)
            s.player.set_fold(False)
            s.player.is_action_required = False
            s.skip_reason = None

        # Choose leader: prefer intended leader if still playing, else next non-won clockwise
        n = len(self.seats)
        chosen_leader = None
        for offset in range(n):
            candidate = (next_leader_idx + offset) % n
            if not self.seats[candidate].player.won and len(self.seats[candidate].player.hand) > 0:
                chosen_leader = candidate
                break

        if chosen_leader is None:
            self._finish_game_locked()
            return

        self._emit(
            "ROUND_CLEARED",
            actor_id=winner_seat.player_id,
            payload={
                "reason": reason,
                "winnerId": winner_seat.player_id,
                "winnerName": winner_seat.player.name,
                "nextLeaderId": self.seats[chosen_leader].player_id,
                "trickNumber": self.trick_number,
            },
        )
        self._activate_seat_locked(chosen_leader)

    def _activate_seat_locked(self, seat_idx: int) -> None:
        assert self.game is not None
        for s in self.seats:
            s.player.is_action_required = False
        self.current_player_idx = seat_idx
        self.game.next_player_index = seat_idx
        active_seat = self.seats[seat_idx]
        active_seat.player.is_action_required = True
        self.turn_deadline = (
            time.time() + self.game.game_rules.turn_timeout_sec
            if active_seat.is_human
            else None
        )

    def _find_next_active_idx_locked(self, from_idx: int) -> Optional[int]:
        n = len(self.seats)
        for offset in range(1, n + 1):
            idx = (from_idx + offset) % n
            if self.seats[idx].player.is_active:
                return idx
        return None

    def _finish_game_locked(self) -> None:
        assert self.game is not None
        for seat in self.seats:
            seat.player.is_action_required = False
            if not seat.player.won:
                self.game.set_win(seat.player, False)
        self.game._free_pile()
        self.pile_groups = []
        self.game._run = False
        self.phase = "GAME_OVER"
        self.current_player_idx = None
        self.turn_deadline = None

        ladder = self.game.winners()
        self.last_winners_ladder = ladder
        self.previous_rank_names = {
            row["player"]: row.get("grade") or f"#{row['rank']}" for row in ladder
        }
        if self.save_games:
            self.game.save_results(self.game.game_name)
        self._emit("GAME_OVER", payload={"winners": ladder})

    def _step_ai_turn_locked(self) -> None:
        assert self.game is not None and self.current_player_idx is not None
        seat_idx = self.current_player_idx
        seat = self.seats[seat_idx]
        player: AI = seat.player  # type: ignore[assignment]

        cards: list[Card] = player.play(self.game.required_cards)
        # AI._play_cli pops chosen cards from player.hand and may call set_fold();
        # restore hand & fold flag so _commit_* performs authoritative single-source mutation.
        for c in cards:
            player.add_to_hand(c)
        player.sort_hand(self.game.game_rules.values)
        player.set_fold(False)

        if cards:
            try:
                if (
                    len({c.number for c in cards}) == 1
                    and (self.game.required_cards == 0 or len(cards) == self.game.required_cards)
                    and all(self.game.card_can_be_played(c) for c in cards)
                ):
                    self._commit_play_locked(seat_idx, seat, cards)
                    self._bump()
                    return
            except EngineError:
                pass

        # Fallback: if pile is empty, AI MUST lead something valid (lowest card)
        if not self.game.pile and self.game.required_cards == 0 and player.hand:
            lowest = min(player.hand, key=self.game.card_power)
            self._commit_play_locked(seat_idx, seat, [lowest])
            self._bump()
            return

        self._commit_fold_locked(seat_idx, seat)
        self._bump()

    def _auto_resolve_human_timeout_locked(self, seat: SeatRecord) -> None:
        assert self.game is not None and self.current_player_idx is not None
        if not self.game.pile and self.game.required_cards == 0 and seat.player.hand:
            lowest = min(seat.player.hand, key=self.game.card_power)
            self._commit_play_locked(self.current_player_idx, seat, [lowest])
        else:
            self._commit_fold_locked(self.current_player_idx, seat)
        self._bump()

    def _auto_resolve_exchanges_timeout_locked(self) -> None:
        assert self.game is not None
        for player_id, pending in list(self.pending_exchanges.items()):
            giver = next((s for s in self.seats if s.player_id == player_id), None)
            receiver = next((s for s in self.seats if s.player_id == pending.to_player_id), None)
            if giver and receiver:
                self._perform_ai_give_locked(giver, receiver, pending.count)
            del self.pending_exchanges[player_id]
        if not self.pending_exchanges:
            self._begin_playing_phase_locked(starter_idx=self._pick_starting_player_locked(rematch=True))
        self._bump()

    # ---------- Auth & Sanitized State Projection ----------

    def _authenticate(self, token: Optional[str]) -> SeatRecord | SpectatorRecord:
        if not isinstance(token, str) or not token:
            raise AuthError("Jeton d'authentification manquant")
        for seat in self.seats:
            if seat.verify_token(token):
                return seat
        for sp in self.spectators:
            if sp.verify_token(token):
                return sp
        raise AuthError("Jeton d'authentification invalide")

    def _require_human_seat(self, token: Optional[str]) -> SeatRecord:
        actor = self._authenticate(token)
        if not isinstance(actor, SeatRecord) or not actor.is_human:
            raise ForbiddenError("Action réservée aux joueurs inscrits à la table")
        return actor

    def _require_host(self, token: Optional[str]) -> SeatRecord:
        seat = self._require_human_seat(token)
        if not seat.is_host:
            raise ForbiddenError("Seul l'hôte du salon peut effectuer cette action")
        return seat

    def _require_active_turn(self, seat: SeatRecord) -> None:
        if self.phase != "PLAYING" or self.current_player_idx is None:
            raise ConflictError("La partie n'est pas en phase de jeu")
        current = self.seats[self.current_player_idx]
        if current.player_id != seat.player_id:
            raise ConflictError("Ce n'est pas votre tour")

    def _check_version(self, expected_version: Optional[int]) -> None:
        if expected_version is None:
            return
        if isinstance(expected_version, bool) or not isinstance(expected_version, int):
            raise ValidationError("expectedVersion invalide")
        if expected_version != self.state_version:
            raise ConflictError("L'état du jeu a évolué, resynchronisation en cours")

    def _compute_legal_actions_locked(self, seat: Optional[SeatRecord]) -> dict[str, Any]:
        if not seat or not self.game:
            return {
                "isYourTurn": False,
                "canPlay": False,
                "canFold": False,
                "mustGiveCount": 0,
                "requiredCards": 0,
                "playableCardIds": [],
            }

        if self.phase == "EXCHANGE":
            pending = self.pending_exchanges.get(seat.player_id)
            return {
                "isYourTurn": pending is not None,
                "canPlay": False,
                "canFold": False,
                "mustGiveCount": pending.count if pending else 0,
                "giveToName": pending.to_name if pending else None,
                "requiredCards": 0,
                "playableCardIds": [card_to_id(c) for c in seat.player.hand] if pending else [],
            }

        if self.phase != "PLAYING" or self.current_player_idx is None:
            return {
                "isYourTurn": False,
                "canPlay": False,
                "canFold": False,
                "mustGiveCount": 0,
                "requiredCards": 0,
                "playableCardIds": [],
            }

        is_turn = self.seats[self.current_player_idx].player_id == seat.player_id
        if not is_turn:
            return {
                "isYourTurn": False,
                "canPlay": False,
                "canFold": False,
                "mustGiveCount": 0,
                "requiredCards": self.game.required_cards,
                "playableCardIds": [],
            }

        req = self.game.required_cards
        rank_counts: dict[str, int] = {}
        for c in seat.player.hand:
            rank_counts[c.number] = rank_counts.get(c.number, 0) + 1

        playable_ids: list[str] = []
        for c in seat.player.hand:
            if self.game.card_can_be_played(c) and (req == 0 or rank_counts.get(c.number, 0) >= req):
                playable_ids.append(card_to_id(c))

        return {
            "isYourTurn": True,
            "canPlay": len(playable_ids) > 0,
            "canFold": bool(self.game.pile) or req > 0,
            "mustGiveCount": 0,
            "requiredCards": req,
            "playableCardIds": playable_ids,
        }

    def get_summary(self) -> dict[str, Any]:
        with self._lock:
            humans = [s for s in self.seats if s.is_human]
            host = self.host_seat
            return {
                "roomId": self.room_id,
                "roomName": self.room_name,
                "gameType": self.game_type,
                "gameName": self.spec.name,
                "theme": self.spec.theme,
                "phase": self.phase,
                "playerCount": len(self.seats),
                "humanCount": len(humans),
                "maxPlayers": self.spec.max_players,
                "hostName": host.player.name if host else None,
                "canJoin": self.phase == "LOBBY" and len(humans) < self.spec.max_players,
            }

    def get_view_for(self, token: Optional[str] = None) -> dict[str, Any]:
        """Return a strictly sanitized, viewer-scoped snapshot of the room & table."""
        with self._lock:
            viewer_seat: Optional[SeatRecord] = None
            viewer_spec: Optional[SpectatorRecord] = None
            if isinstance(token, str) and token:
                viewer_seat = next((s for s in self.seats if s.verify_token(token)), None)
                if not viewer_seat:
                    viewer_spec = next((sp for sp in self.spectators if sp.verify_token(token)), None)

            viewer_id = (
                viewer_seat.player_id
                if viewer_seat
                else (viewer_spec.player_id if viewer_spec else None)
            )
            viewer_role = "player" if viewer_seat else ("spectator" if viewer_spec else "anonymous")
            viewer_name = (
                viewer_seat.player.name
                if viewer_seat
                else (viewer_spec.name if viewer_spec else None)
            )

            rules_obj = self.game.game_rules if self.game else self.rules
            revolution = bool(getattr(self.game, "revolution", False)) if self.game else False
            current_pid = (
                self.seats[self.current_player_idx].player_id
                if self.phase == "PLAYING" and self.current_player_idx is not None
                else None
            )

            players_public: list[dict[str, Any]] = []
            for idx, s in enumerate(self.seats):
                rank_name = (
                    s.player.rank.rank_name
                    if s.player.rank
                    else self.previous_rank_names.get(s.player.name)
                )
                players_public.append(
                    {
                        "playerId": s.player_id,
                        "name": s.player.name,
                        "seatIndex": idx,
                        "isHuman": s.is_human,
                        "isHost": s.is_host,
                        "connected": s.connected,
                        "cardCount": len(s.player.hand),
                        "folded": s.player.folded,
                        "played": s.player.played,
                        "won": s.player.won,
                        "rank": rank_name,
                        "skipReason": s.skip_reason,
                        "lastPlayed": [card_to_dict(c) for c in s.player.last_played],
                        "isCurrentTurn": current_pid == s.player_id,
                    }
                )

            # Filter private event details so opponents/spectators never see secret cards
            visible_events: list[dict[str, Any]] = []
            for ev in self._events:
                priv = ev.get("_privateFor")
                if priv is not None and viewer_id not in priv:
                    payload = ev.get("_redactedPayload", {})
                else:
                    payload = ev["payload"]
                visible_events.append(
                    {
                        "seq": ev["seq"],
                        "type": ev["type"],
                        "ts": ev["ts"],
                        "actorId": ev["actorId"],
                        "payload": payload,
                    }
                )

            pile_cards = [card_to_dict(c) for c in self.game.pile] if self.game else []
            self_section = {
                "playerId": viewer_id,
                "name": viewer_name,
                "role": viewer_role,
                "isHost": bool(viewer_seat and viewer_seat.is_host),
                "hand": [card_to_dict(c) for c in viewer_seat.player.hand] if viewer_seat else [],
                "legalActions": self._compute_legal_actions_locked(viewer_seat),
            }

            return {
                "roomId": self.room_id,
                "roomName": self.room_name,
                "gameType": self.game_type,
                "gameMeta": self.spec.to_json(),
                "phase": self.phase,
                "stateVersion": self.state_version,
                "aiCount": self.ai_count,
                "trickNumber": self.trick_number,
                "requiredCards": self.game.required_cards if self.game else 0,
                "revolution": revolution,
                "valuesOrder": list(rules_obj.values),
                "rules": rules_obj.to_json(),
                "currentPlayerId": current_pid,
                "turnDeadline": self.turn_deadline,
                "turnTimeoutSec": rules_obj.turn_timeout_sec,
                "pile": pile_cards,
                "pileGroups": list(self.pile_groups),
                "players": players_public,
                "spectators": [{"playerId": sp.player_id, "name": sp.name} for sp in self.spectators],
                "winners": list(self.last_winners_ladder),
                "self": self_section,
                "events": visible_events,
            }
