# -*- coding: utf-8 -*-
"""
Created by: Mistayan
Project: President-Game
IDE: PyCharm
Creation-date: 11/20/22
"""
import argparse
import logging

import coloredlogs

from conf import ROOT_LOGGER
from models import PresidentGame
from models.games.web_server import create_app
from models.utils import GameFinder


def pick_port(preferred: int = 5001) -> int:
    finder = GameFinder(target="127.0.0.1", range=range(preferred, preferred + 20))
    if finder.availabilities:
        return finder.availabilities[0][1]
    return preferred


def serve_web(
    host: str = "0.0.0.0",
    port: int | None = None,
    ai_delay_ms: int = 650,
    save_games: bool = False,
    threads: int = 64,
):
    chosen_port = port or pick_port(5001)
    worker_threads = max(8, int(threads))
    app = create_app(ai_delay_ms=ai_delay_ms, save_games=save_games)
    ROOT_LOGGER.info("Starting Card Arena Web Server at http://localhost:%s", chosen_port)
    print(f"Card Arena running at http://localhost:{chosen_port}", flush=True)
    try:
        from waitress import serve

        serve(
            app,
            host=host,
            port=chosen_port,
            threads=worker_threads,
            channel_timeout=120,
        )
    except ImportError:
        app.run(host=host, port=chosen_port, threaded=True)
    finally:
        app.room_manager.shutdown()


def main():
    parser = argparse.ArgumentParser(description="Run Card Arena Multiplayer Server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--ai-delay-ms", type=int, default=650)
    parser.add_argument("--threads", type=int, default=64)
    parser.add_argument("--save-games", action="store_true")
    parser.add_argument(
        "--legacy-president",
        action="store_true",
        help="Run the legacy CLI-paired Flask PresidentGame server",
    )
    args = parser.parse_args()

    coloredlogs.install(level=logging.INFO)
    try:
        if args.legacy_president:
            PresidentGame().run_server()
        else:
            serve_web(
                host=args.host,
                port=args.port,
                ai_delay_ms=args.ai_delay_ms,
                save_games=args.save_games,
                threads=args.threads,
            )
    except KeyboardInterrupt:
        print("Server shutting down...")


if __name__ == "__main__":
    main()
