# -*- coding: utf-8 -*-
"""Thread-safe room directory and viewer-scoped SSE fan-out manager."""
from __future__ import annotations

import queue
import secrets
import time
from dataclasses import dataclass
from threading import RLock
from typing import Any, Dict, Optional

from models.games.authoritative_engine import (
    AuthoritativeCardSession,
    ConflictError,
    EngineError,
)

# Sentinel queued on superseded same-token SSE connections so they exit quietly
STREAM_SUPERSEDED = object()


@dataclass
class Subscriber:
    sub_id: str
    token: Optional[str]
    queue: "queue.Queue[Any]"


class RoomManager:
    """Manages multiple concurrent authoritative card-game rooms."""

    _ROOM_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

    def __init__(
        self,
        ai_delay_ms: int = 650,
        save_games: bool = False,
        max_rooms: int = 32,
        max_subscribers_per_room: int = 24,
        max_total_subscribers: int = 48,
        idle_ttl_sec: float = 1800.0,
        abandoned_ttl_sec: float = 300.0,
    ):
        self._lock = RLock()
        self.ai_delay_ms = max(0, int(ai_delay_ms))
        self.save_games = save_games
        self.max_rooms = max_rooms
        self.max_subscribers_per_room = max(1, int(max_subscribers_per_room))
        self.max_total_subscribers = max(1, int(max_total_subscribers))
        self.idle_ttl_sec = max(0.01, float(idle_ttl_sec))
        self.abandoned_ttl_sec = max(0.01, float(abandoned_ttl_sec))
        self._rooms: Dict[str, AuthoritativeCardSession] = {}
        self._subscribers: Dict[str, Dict[str, Subscriber]] = {}

    def _new_room_id(self) -> str:
        for _ in range(32):
            code = "".join(secrets.choice(self._ROOM_ALPHABET) for _ in range(6))
            if code not in self._rooms:
                return code
        return secrets.token_hex(4).upper()

    def prune_stale_rooms(self) -> int:
        now = time.monotonic()
        to_close: list[AuthoritativeCardSession] = []
        with self._lock:
            for room_id, room in list(self._rooms.items()):
                idle_elapsed = now - room.last_activity
                is_idle = idle_elapsed >= self.idle_ttl_sec
                is_abandoned = (
                    not room.has_connected_humans_or_spectators()
                    and idle_elapsed >= self.abandoned_ttl_sec
                )
                if is_idle or is_abandoned:
                    detached = self._detach_room_locked(room_id)
                    if detached:
                        to_close.append(detached)
        for room in to_close:
            room.close()
        return len(to_close)

    def create_room(
        self,
        host_name: str,
        game_type: str = "president",
        ai_count: Optional[int] = None,
        rules: Optional[dict[str, Any]] = None,
        room_name: Optional[str] = None,
    ) -> tuple[AuthoritativeCardSession, dict[str, Any]]:
        self.prune_stale_rooms()
        with self._lock:
            if len(self._rooms) >= self.max_rooms:
                raise ConflictError("Nombre maximal de salons actifs atteint")
            room_id = self._new_room_id()
            session = AuthoritativeCardSession(
                room_id=room_id,
                room_name=room_name or f"Table {room_id}",
                host_name=host_name,
                game_type=game_type,
                ai_count=ai_count,
                rules_override=rules,
                ai_delay_ms=self.ai_delay_ms,
                save_games=self.save_games,
                on_change=self._notify_room,
            )
            self._rooms[room_id] = session
            self._subscribers[room_id] = {}
            host = session.host_seat
            assert host is not None
            auth_info = {
                "roomId": room_id,
                "playerId": host.player_id,
                "playerName": host.player.name,
                "token": host.token,
                "role": "player",
            }
            return session, auth_info

    def get_room(self, room_id: str) -> AuthoritativeCardSession:
        if not isinstance(room_id, str):
            raise EngineError("Identifiant de salon invalide", 400)
        normalized = room_id.strip().upper()
        with self._lock:
            room = self._rooms.get(normalized)
            if not room:
                raise EngineError("Salon introuvable", 404)
            return room

    def list_rooms(self) -> list[dict[str, Any]]:
        self.prune_stale_rooms()
        with self._lock:
            sessions = list(self._rooms.values())
        return [s.get_summary() for s in sessions]

    def leave_room(self, room_id: str, token: Optional[str]) -> dict[str, Any]:
        room = self.get_room(room_id)
        result = room.leave(token)
        closed_room: Optional[AuthoritativeCardSession] = None
        with self._lock:
            if room.room_id in self._rooms and room.is_abandoned_now():
                closed_room = self._detach_room_locked(room.room_id)
        if closed_room:
            closed_room.close()
        return result

    def _detach_room_locked(self, room_id: str) -> Optional[AuthoritativeCardSession]:
        room = self._rooms.pop(room_id, None)
        subs = self._subscribers.pop(room_id, {})
        for sub in subs.values():
            self._enqueue_marker(sub, None)
        return room

    def subscribe(self, room_id: str, token: Optional[str] = None) -> Subscriber:
        room = self.get_room(room_id)
        sub = Subscriber(
            sub_id=secrets.token_hex(8),
            token=token,
            queue=queue.Queue(maxsize=32),
        )
        with self._lock:
            room_subs = self._subscribers.get(room.room_id)
            if room_subs is None:
                raise EngineError("Salon introuvable", 404)
            if isinstance(token, str) and token:
                for sid, existing in list(room_subs.items()):
                    if existing.token and secrets.compare_digest(existing.token, token):
                        room_subs.pop(sid, None)
                        self._enqueue_marker(existing, STREAM_SUPERSEDED)
            total_subs = sum(len(smap) for smap in self._subscribers.values())
            if (
                len(room_subs) >= self.max_subscribers_per_room
                or total_subs >= self.max_total_subscribers
            ):
                raise EngineError("Trop de connexions temps réel actives", 503)
            room_subs[sub.sub_id] = sub
        # Seed initial snapshot immediately outside locks
        self._push_to_sub(room, sub)
        return sub

    def unsubscribe(self, room_id: str, sub_id: str) -> None:
        normalized = room_id.strip().upper()
        with self._lock:
            subs = self._subscribers.get(normalized)
            if subs:
                subs.pop(sub_id, None)

    def _notify_room(self, room_id: str) -> None:
        with self._lock:
            room = self._rooms.get(room_id)
            subs = list(self._subscribers.get(room_id, {}).values())
        if not room or not subs:
            return
        for sub in subs:
            self._push_to_sub(room, sub)

    @staticmethod
    def _enqueue_marker(sub: Subscriber, item: Any) -> None:
        try:
            sub.queue.put_nowait(item)
        except queue.Full:
            try:
                sub.queue.get_nowait()
            except queue.Empty:
                pass
            try:
                sub.queue.put_nowait(item)
            except queue.Full:
                pass

    @classmethod
    def _push_to_sub(cls, room: AuthoritativeCardSession, sub: Subscriber) -> None:
        view = room.get_view_for(sub.token)
        cls._enqueue_marker(sub, view)

    def shutdown(self) -> None:
        with self._lock:
            to_close = [
                room
                for room_id in list(self._rooms.keys())
                if (room := self._detach_room_locked(room_id)) is not None
            ]
        for room in to_close:
            room.close()
