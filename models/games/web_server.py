# -*- coding: utf-8 -*-
"""Unified Flask web server for authoritative multiplayer APIs, SSE, and static frontend."""
from __future__ import annotations

import json
import mimetypes
import os
import queue
from typing import Any, Optional

from flask import Flask, Response, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.security import safe_join

from conf import BASEDIR
from models.games.authoritative_engine import EngineError
from models.games.registry import serialize_catalog
from models.games.room_manager import STREAM_SUPERSEDED, RoomManager

# Ensure Windows registry quirks never serve ES modules or stylesheets as text/plain
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


def resolve_frontend_dir() -> str:
    """Prefer built frontend/dist/ bundle (for Vite/Three.js) over raw frontend/."""
    dist_dir = os.path.join(BASEDIR, "frontend", "dist")
    if os.path.isfile(os.path.join(dist_dir, "index.html")):
        return dist_dir
    return os.path.join(BASEDIR, "frontend")


def _extract_token(allow_query: bool = False) -> Optional[str]:
    header_token = request.headers.get("X-Player-Token") or request.headers.get("token")
    if header_token:
        return header_token.strip()
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    if allow_query:
        q_token = request.args.get("token")
        if q_token:
            return q_token.strip()
    return None


def _parse_json_body(required: bool = True) -> dict[str, Any]:
    data = request.get_json(silent=True)
    if data is None:
        if not required and not request.data:
            return {}
        raise EngineError("Corps JSON invalide ou manquant", 400)
    if not isinstance(data, dict):
        raise EngineError("Le corps JSON doit être un objet", 400)
    return data


def create_app(
    ai_delay_ms: int = 650,
    save_games: bool = False,
    max_rooms: int = 32,
    max_subscribers_per_room: int = 24,
    max_total_subscribers: int = 48,
    idle_ttl_sec: float = 1800.0,
    abandoned_ttl_sec: float = 300.0,
) -> Flask:
    """Create the Flask application hosting multiplayer APIs and the JS frontend."""
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # 64 KiB payload guard
    app.config["JSON_AS_ASCII"] = False

    manager = RoomManager(
        ai_delay_ms=ai_delay_ms,
        save_games=save_games,
        max_rooms=max_rooms,
        max_subscribers_per_room=max_subscribers_per_room,
        max_total_subscribers=max_total_subscribers,
        idle_ttl_sec=idle_ttl_sec,
        abandoned_ttl_sec=abandoned_ttl_sec,
    )
    app.room_manager = manager  # type: ignore[attr-defined]
    dist_dir = os.path.normcase(os.path.abspath(os.path.join(BASEDIR, "frontend", "dist")))

    @app.after_request
    def add_security_headers(response: Response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.errorhandler(EngineError)
    def handle_engine_error(err: EngineError):
        return jsonify({"error": str(err)}), err.status_code

    @app.errorhandler(HTTPException)
    def handle_http_error(err: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"error": err.description or err.name}), err.code or 500
        return err

    @app.errorhandler(Exception)
    def handle_unexpected_error(err: Exception):
        app.logger.exception("Unhandled server error: %s", err)
        return jsonify({"error": "Erreur interne du serveur"}), 500

    # ---------- Static Frontend ----------

    @app.route("/", methods=["GET"])
    def serve_index():
        static_dir = resolve_frontend_dir()
        if not os.path.isfile(os.path.join(static_dir, "index.html")):
            return jsonify({"error": "Frontend introuvable"}), 404
        return send_from_directory(static_dir, "index.html")

    @app.route("/<path:asset_path>", methods=["GET"])
    def serve_asset(asset_path: str):
        norm_path = asset_path.replace("\\", "/")
        if norm_path.startswith("api/"):
            return jsonify({"error": "Route API introuvable"}), 404
        parts = norm_path.split("/")
        if any(part in ("", "..", ".") or part.startswith(".") for part in parts):
            return jsonify({"error": "Ressource introuvable"}), 404

        static_dir = resolve_frontend_dir()
        is_dist = os.path.normcase(os.path.abspath(static_dir)) == dist_dir
        if not is_dist:
            allowed_raw = (
                norm_path == "index.html"
                or norm_path.startswith(("src/", "styles/", "assets/"))
                or norm_path.startswith("favicon.")
            )
            if not allowed_raw:
                return jsonify({"error": "Ressource introuvable"}), 404

        target = safe_join(static_dir, *parts)
        if target and os.path.isfile(target):
            return send_from_directory(static_dir, norm_path)
        # SPA fallback only when serving built frontend/dist and no file extension requested
        if (
            is_dist
            and "." not in parts[-1]
            and not norm_path.startswith(("assets/",))
            and os.path.isfile(os.path.join(static_dir, "index.html"))
        ):
            return send_from_directory(static_dir, "index.html")
        return jsonify({"error": "Ressource introuvable"}), 404

    # ---------- Game & Lobby API ----------

    @app.route("/api/health", methods=["GET"])
    def api_health():
        return jsonify({"ok": True, "rooms": len(manager.list_rooms())})

    @app.route("/api/catalog", methods=["GET"])
    def api_catalog():
        return jsonify({"games": serialize_catalog()})

    @app.route("/api/rooms", methods=["GET"])
    def api_list_rooms():
        return jsonify({"rooms": manager.list_rooms()})

    @app.route("/api/rooms", methods=["POST"])
    def api_create_room():
        body = _parse_json_body(required=True)
        host_name = body.get("playerName")
        game_type = body.get("gameType", "president")
        ai_count = body.get("aiCount")
        rules = body.get("rules")
        room_name = body.get("roomName")
        session, auth_info = manager.create_room(
            host_name=host_name,
            game_type=game_type,
            ai_count=ai_count,
            rules=rules,
            room_name=room_name,
        )
        return jsonify({**auth_info, "state": session.get_view_for(auth_info["token"])}), 201

    @app.route("/api/rooms/<room_id>/join", methods=["POST"])
    def api_join_room(room_id: str):
        body = _parse_json_body(required=True)
        room = manager.get_room(room_id)
        token = _extract_token() or body.get("token")
        as_spectator = bool(body.get("spectate", False))
        auth_info = room.join(
            player_name=body.get("playerName"),
            token=token,
            as_spectator=as_spectator,
        )
        return jsonify(
            {
                "roomId": room.room_id,
                **auth_info,
                "state": room.get_view_for(auth_info["token"]),
            }
        )

    @app.route("/api/rooms/<room_id>/leave", methods=["POST"])
    def api_leave_room(room_id: str):
        _parse_json_body(required=False)
        token = _extract_token()
        result = manager.leave_room(room_id, token)
        return jsonify(result)

    @app.route("/api/rooms/<room_id>/config", methods=["POST"])
    def api_configure_room(room_id: str):
        body = _parse_json_body(required=True)
        room = manager.get_room(room_id)
        state = room.configure(
            token=_extract_token(),
            game_type=body.get("gameType"),
            ai_count=body.get("aiCount"),
            rules=body.get("rules"),
            room_name=body.get("roomName"),
        )
        return jsonify({"state": state})

    @app.route("/api/rooms/<room_id>/start", methods=["POST"])
    def api_start_room(room_id: str):
        body = _parse_json_body(required=False)
        room = manager.get_room(room_id)
        rematch = bool(body.get("rematch", False))
        state = room.start_game(token=_extract_token(), rematch=rematch)
        return jsonify({"state": state})

    @app.route("/api/rooms/<room_id>/state", methods=["GET"])
    def api_room_state(room_id: str):
        room = manager.get_room(room_id)
        return jsonify({"state": room.get_view_for(_extract_token())})

    @app.route("/api/rooms/<room_id>/play", methods=["POST"])
    def api_play(room_id: str):
        body = _parse_json_body(required=True)
        room = manager.get_room(room_id)
        state = room.submit_play(
            token=_extract_token(),
            card_ids=body.get("cards"),
            expected_version=body.get("expectedVersion"),
        )
        return jsonify({"state": state})

    @app.route("/api/rooms/<room_id>/fold", methods=["POST"])
    def api_fold(room_id: str):
        body = _parse_json_body(required=False)
        room = manager.get_room(room_id)
        state = room.submit_fold(
            token=_extract_token(),
            expected_version=body.get("expectedVersion"),
        )
        return jsonify({"state": state})

    @app.route("/api/rooms/<room_id>/give", methods=["POST"])
    def api_give(room_id: str):
        body = _parse_json_body(required=True)
        room = manager.get_room(room_id)
        state = room.submit_give(
            token=_extract_token(),
            card_ids=body.get("cards"),
            expected_version=body.get("expectedVersion"),
        )
        return jsonify({"state": state})

    @app.route("/api/rooms/<room_id>/chat", methods=["POST"])
    def api_chat(room_id: str):
        body = _parse_json_body(required=True)
        room = manager.get_room(room_id)
        result = room.post_chat(token=_extract_token(), text=body.get("text"))
        return jsonify(result)

    @app.route("/api/rooms/<room_id>/events", methods=["GET"])
    def api_events(room_id: str):
        token = _extract_token(allow_query=True)
        sub = manager.subscribe(room_id, token=token)

        def event_stream():
            try:
                while True:
                    try:
                        payload = sub.queue.get(timeout=15.0)
                    except queue.Empty:
                        yield ": keepalive\n\n"
                        continue
                    if payload is STREAM_SUPERSEDED:
                        break
                    if payload is None:
                        yield "event: room_closed\ndata: {}\n\n"
                        break
                    encoded = json.dumps(payload, ensure_ascii=False)
                    yield f"event: state\ndata: {encoded}\n\n"
            finally:
                manager.unsubscribe(room_id, sub.sub_id)

        return Response(
            event_stream(),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return app
