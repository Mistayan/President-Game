# -*- coding: utf-8 -*-
"""Comprehensive integration & anti-cheat tests for authoritative multiplayer server."""
from __future__ import annotations

import json
import os
import threading
import time
import unittest
from collections import defaultdict
from unittest.mock import patch

from conf import BASEDIR
from models.games.authoritative_engine import AuthoritativeCardSession
from models.games.card_games.card import Card
from models.games.web_server import create_app


def _pick_legal_combo(state: dict) -> list[str]:
    """Choose a valid card combo from state['self'] using only public client info."""
    hand = state["self"]["hand"]
    legal = set(state["self"]["legalActions"]["playableCardIds"])
    req = state["self"]["legalActions"]["requiredCards"]
    values_order = state["valuesOrder"]

    by_rank = defaultdict(list)
    for card in hand:
        if card["id"] in legal:
            by_rank[card["rank"]].append(card["id"])

    sorted_ranks = sorted(
        by_rank.keys(),
        key=lambda r: values_order.index(r) if r in values_order else 999,
    )
    for rank in sorted_ranks:
        ids = by_rank[rank]
        if req == 0:
            return [ids[0]]
        if len(ids) >= req:
            return ids[:req]
    return []


class TestMultiplayerAuthoritative(unittest.TestCase):
    """Verify full multiplayer flows, isolation, concurrency, and anti-cheat rules."""

    def setUp(self):
        self.app = create_app(ai_delay_ms=0, save_games=False, max_rooms=16)
        self.client = self.app.test_client()

    def tearDown(self):
        self.app.room_manager.shutdown()

    def _headers(self, token: str) -> dict[str, str]:
        return {"X-Player-Token": token}

    def _play_match_to_completion(
        self, room_id: str, human_tokens: dict[str, str], client=None
    ) -> dict:
        c = client or self.client
        guard = 0
        latest_state = None
        while guard < 500:
            guard += 1
            for name, tok in human_tokens.items():
                res = c.get(f"/api/rooms/{room_id}/state", headers=self._headers(tok))
                self.assertEqual(res.status_code, 200)
                st = res.get_json()["state"]
                latest_state = st
                if st["phase"] == "GAME_OVER":
                    return st
                legal = st["self"]["legalActions"]
                if st["phase"] == "EXCHANGE" and legal["mustGiveCount"] > 0:
                    cnt = legal["mustGiveCount"]
                    give_ids = [card["id"] for card in st["self"]["hand"][:cnt]]
                    g = c.post(
                        f"/api/rooms/{room_id}/give",
                        headers=self._headers(tok),
                        json={"cards": give_ids, "expectedVersion": st["stateVersion"]},
                    )
                    self.assertEqual(g.status_code, 200, g.get_json())
                    break
                if st["phase"] == "PLAYING" and legal["isYourTurn"]:
                    combo = _pick_legal_combo(st)
                    if combo:
                        p = c.post(
                            f"/api/rooms/{room_id}/play",
                            headers=self._headers(tok),
                            json={"cards": combo, "expectedVersion": st["stateVersion"]},
                        )
                        self.assertEqual(p.status_code, 200, p.get_json())
                    else:
                        f = c.post(
                            f"/api/rooms/{room_id}/fold",
                            headers=self._headers(tok),
                            json={"expectedVersion": st["stateVersion"]},
                        )
                        self.assertEqual(f.status_code, 200, f.get_json())
                    break
        self.fail(f"Game did not finish within 500 turns: phase={latest_state and latest_state['phase']}")

    def test_catalog_exposes_president_and_generic_card_game(self):
        res = self.client.get("/api/catalog")
        self.assertEqual(res.status_code, 200)
        games = {g["id"]: g for g in res.get_json()["games"]}
        self.assertIn("president", games)
        self.assertIn("card_game", games)
        self.assertEqual(games["president"]["minPlayers"], 3)
        self.assertEqual(games["president"]["maxPlayers"], 6)
        self.assertEqual(games["card_game"]["minPlayers"], 2)
        self.assertEqual(games["card_game"]["maxPlayers"], 12)
        self.assertTrue(len(games["president"]["rulesSchema"]) >= 6)

    def test_full_president_multiplayer_match_and_rematch_exchange(self):
        # Create room with Alice (host) + 1 AI, then Bob joins -> 3 players total
        create = self.client.post(
            "/api/rooms",
            json={"playerName": "Alice", "gameType": "president", "aiCount": 1},
        )
        self.assertEqual(create.status_code, 201)
        room_id = create.get_json()["roomId"]
        tok_alice = create.get_json()["token"]

        join_bob = self.client.post(f"/api/rooms/{room_id}/join", json={"playerName": "Bob"})
        self.assertEqual(join_bob.status_code, 200)
        tok_bob = join_bob.get_json()["token"]

        # Host configures valid rules
        cfg = self.client.post(
            f"/api/rooms/{room_id}/config",
            headers=self._headers(tok_alice),
            json={"rules": {"use_ta_gueule": True, "turn_timeout_sec": 30}},
        )
        self.assertEqual(cfg.status_code, 200)

        start = self.client.post(
            f"/api/rooms/{room_id}/start",
            headers=self._headers(tok_alice),
            json={},
        )
        self.assertEqual(start.status_code, 200)

        final_state = self._play_match_to_completion(room_id, {"Alice": tok_alice, "Bob": tok_bob})
        self.assertEqual(final_state["phase"], "GAME_OVER")
        self.assertEqual(len(final_state["winners"]), 3)
        grades = {row["grade"] for row in final_state["winners"]}
        self.assertEqual(grades, {"President", "Neutre", "Troufion"})

        # Rematch: verify exchanges work (and if a human is President, EXCHANGE phase activates)
        rematch = self.client.post(
            f"/api/rooms/{room_id}/start",
            headers=self._headers(tok_alice),
            json={"rematch": True},
        )
        self.assertEqual(rematch.status_code, 200)
        rematch_state = rematch.get_json()["state"]
        self.assertIn(rematch_state["phase"], ("EXCHANGE", "PLAYING"))

        if rematch_state["phase"] == "EXCHANGE":
            # Verify card-exchange privacy: Neutre/spectator must NOT see card faces in CARDS_EXCHANGED
            spec = self.client.post(
                f"/api/rooms/{room_id}/join", json={"playerName": "Watcher", "spectate": True}
            )
            tok_spec = spec.get_json()["token"]
            spec_view = self.client.get(
                f"/api/rooms/{room_id}/state", headers=self._headers(tok_spec)
            ).get_json()["state"]
            exch_events = [e for e in spec_view["events"] if e["type"] == "CARDS_EXCHANGED"]
            self.assertTrue(len(exch_events) >= 1)
            for ev in exch_events:
                self.assertIsNone(ev["payload"]["cards"])

        final_rematch = self._play_match_to_completion(room_id, {"Alice": tok_alice, "Bob": tok_bob})
        self.assertEqual(final_rematch["phase"], "GAME_OVER")

    def test_human_president_exchange_phase_and_privacy(self):
        create = self.client.post(
            "/api/rooms",
            json={"playerName": "Alice", "gameType": "president", "aiCount": 1},
        )
        room_id = create.get_json()["roomId"]
        tok_alice = create.get_json()["token"]
        tok_bob = self.client.post(f"/api/rooms/{room_id}/join", json={"playerName": "Bob"}).get_json()["token"]
        tok_spec = self.client.post(
            f"/api/rooms/{room_id}/join", json={"playerName": "Spec", "spectate": True}
        ).get_json()["token"]
        self.client.post(f"/api/rooms/{room_id}/start", headers=self._headers(tok_alice), json={})

        # Deterministically set Alice=President, Bob=Neutre, AI=Troufion and trigger GAME_OVER -> rematch
        room = self.app.room_manager.get_room(room_id)
        with room._lock:
            ai_name = next(s.player.name for s in room.seats if not s.is_human)
            room.phase = "GAME_OVER"
            room.game._run = False
            room.last_winners_ladder = [
                {"player": "Alice", "rank": 1, "round": 5, "last_play": "Q,Heart", "grade": "President"},
                {"player": "Bob", "rank": 2, "round": 6, "last_play": "K,Spade", "grade": "Neutre"},
                {"player": ai_name, "rank": 3, "round": 6, "last_play": "3,Clover", "grade": "Troufion"},
            ]

        rematch = self.client.post(
            f"/api/rooms/{room_id}/start",
            headers=self._headers(tok_alice),
            json={"rematch": True},
        )
        self.assertEqual(rematch.status_code, 200)
        st_alice = rematch.get_json()["state"]
        self.assertEqual(st_alice["phase"], "EXCHANGE")
        self.assertEqual(st_alice["self"]["legalActions"]["mustGiveCount"], 1)

        # Bob cannot submit /give when no exchange is pending for him
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/give",
                headers=self._headers(tok_bob),
                json={"cards": [st_alice["self"]["hand"][0]["id"]]},
            ).status_code,
            409,
        )

        # Privacy check: Alice sees Troufion->President exchanged card; Bob & Spec see cards: None!
        st_bob = self.client.get(f"/api/rooms/{room_id}/state", headers=self._headers(tok_bob)).get_json()["state"]
        st_spec = self.client.get(f"/api/rooms/{room_id}/state", headers=self._headers(tok_spec)).get_json()["state"]
        alice_ex = [e for e in st_alice["events"] if e["type"] == "CARDS_EXCHANGED"][-1]
        bob_ex = [e for e in st_bob["events"] if e["type"] == "CARDS_EXCHANGED"][-1]
        spec_ex = [e for e in st_spec["events"] if e["type"] == "CARDS_EXCHANGED"][-1]
        self.assertIsInstance(alice_ex["payload"]["cards"], list)
        self.assertIsNone(bob_ex["payload"]["cards"])
        self.assertIsNone(spec_ex["payload"]["cards"])

        # Alice must give exactly 1 card -> wrong count (2) rejected with 400
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/give",
                headers=self._headers(tok_alice),
                json={"cards": [st_alice["self"]["hand"][0]["id"], st_alice["self"]["hand"][1]["id"]]},
            ).status_code,
            400,
        )

        # Valid 1-card give transitions to PLAYING with Troufion starting
        give_ok = self.client.post(
            f"/api/rooms/{room_id}/give",
            headers=self._headers(tok_alice),
            json={"cards": [st_alice["self"]["hand"][0]["id"]]},
        )
        self.assertEqual(give_ok.status_code, 200)
        after = give_ok.get_json()["state"]
        self.assertEqual(after["phase"], "PLAYING")

    def test_full_generic_card_game_multiplayer_match(self):
        create = self.client.post(
            "/api/rooms",
            json={"playerName": "Alice", "gameType": "card_game", "aiCount": 1},
        )
        self.assertEqual(create.status_code, 201)
        room_id = create.get_json()["roomId"]
        tok_alice = create.get_json()["token"]

        join_bob = self.client.post(f"/api/rooms/{room_id}/join", json={"playerName": "Bob"})
        tok_bob = join_bob.get_json()["token"]

        start = self.client.post(
            f"/api/rooms/{room_id}/start", headers=self._headers(tok_alice), json={}
        )
        self.assertEqual(start.status_code, 200)

        final_state = self._play_match_to_completion(room_id, {"Alice": tok_alice, "Bob": tok_bob})
        self.assertEqual(final_state["phase"], "GAME_OVER")
        self.assertEqual(len(final_state["winners"]), 3)

    def test_anti_cheat_matrix_and_info_leak_protection(self):
        create = self.client.post(
            "/api/rooms",
            json={"playerName": "Alice", "gameType": "president", "aiCount": 0},
        )
        room_id = create.get_json()["roomId"]
        tok_alice = create.get_json()["token"]
        tok_bob = self.client.post(f"/api/rooms/{room_id}/join", json={"playerName": "Bob"}).get_json()["token"]
        tok_charlie = self.client.post(f"/api/rooms/{room_id}/join", json={"playerName": "Charlie"}).get_json()["token"]
        tok_spec = self.client.post(
            f"/api/rooms/{room_id}/join", json={"playerName": "Spec", "spectate": True}
        ).get_json()["token"]

        # Non-host cannot config or start
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/config",
                headers=self._headers(tok_bob),
                json={"aiCount": 1},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/start",
                headers=self._headers(tok_bob),
                json={},
            ).status_code,
            403,
        )

        # Invalid rule bounds and unknown game type rejected
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/config",
                headers=self._headers(tok_alice),
                json={"rules": {"turn_timeout_sec": -5}},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/config",
                headers=self._headers(tok_alice),
                json={"rules": {"use_revolution": "yes"}},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/config",
                headers=self._headers(tok_alice),
                json={"gameType": "nonexistent_game"},
            ).status_code,
            400,
        )

        # Start game
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/start",
                headers=self._headers(tok_alice),
                json={},
            ).status_code,
            200,
        )

        # Config during PLAYING rejected with 409
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/config",
                headers=self._headers(tok_alice),
                json={"rules": {"use_ta_gueule": True}},
            ).status_code,
            409,
        )

        room = self.app.room_manager.get_room(room_id)
        tokens_map = {"Alice": tok_alice, "Bob": tok_bob, "Charlie": tok_charlie}
        states = {
            name: self.client.get(f"/api/rooms/{room_id}/state", headers=self._headers(tok)).get_json()["state"]
            for name, tok in tokens_map.items()
        }
        st_spec = self.client.get(f"/api/rooms/{room_id}/state", headers=self._headers(tok_spec)).get_json()["state"]
        st_anon = self.client.get(f"/api/rooms/{room_id}/state").get_json()["state"]

        # Info-leak check: no opponent hands, no tokens, spectator/anon hands empty
        self.assertEqual(st_spec["self"]["hand"], [])
        self.assertEqual(st_anon["self"]["hand"], [])
        self.assertNotEqual(states["Alice"]["self"]["hand"], states["Bob"]["self"]["hand"])
        for view in (*states.values(), st_spec, st_anon):
            serialized = json.dumps(view)
            for tok in tokens_map.values():
                self.assertNotIn(tok, serialized)
            for p in view["players"]:
                self.assertNotIn("hand", p)

        active_name = next(n for n, s in states.items() if s["self"]["legalActions"]["isYourTurn"])
        passive_name = next(n for n in states if n != active_name)
        active_tok = tokens_map[active_name]
        passive_tok = tokens_map[passive_name]
        active_state = states[active_name]
        active_hand = active_state["self"]["hand"]
        passive_hand = states[passive_name]["self"]["hand"]
        ver = active_state["stateVersion"]

        # Missing or wrong token rejected
        self.assertEqual(
            self.client.post(f"/api/rooms/{room_id}/play", json={"cards": [active_hand[0]["id"]]}).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/play",
                headers=self._headers("wrong-token"),
                json={"cards": [active_hand[0]["id"]]},
            ).status_code,
            401,
        )

        # Out-of-turn player rejected
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/play",
                headers=self._headers(passive_tok),
                json={"cards": [passive_hand[0]["id"]]},
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/fold",
                headers=self._headers(passive_tok),
                json={},
            ).status_code,
            409,
        )

        # Fold on empty pile rejected
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/fold",
                headers=self._headers(active_tok),
                json={},
            ).status_code,
            400,
        )

        # Duplicate card ID rejected without mutating hand
        dup_id = active_hand[0]["id"]
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/play",
                headers=self._headers(active_tok),
                json={"cards": [dup_id, dup_id]},
            ).status_code,
            400,
        )

        # Card not in hand rejected without mutating hand
        foreign_id = passive_hand[0]["id"]
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/play",
                headers=self._headers(active_tok),
                json={"cards": [foreign_id]},
            ).status_code,
            400,
        )

        # Mixed-rank combo rejected
        first_rank = active_hand[0]["rank"]
        diff_card = next(c for c in active_hand if c["rank"] != first_rank)
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/play",
                headers=self._headers(active_tok),
                json={"cards": [active_hand[0]["id"], diff_card["id"]]},
            ).status_code,
            400,
        )

        # Stale expectedVersion rejected
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/play",
                headers=self._headers(active_tok),
                json={"cards": [active_hand[0]["id"]], "expectedVersion": ver - 1},
            ).status_code,
            409,
        )

        # Confirm version and hand untouched after all failed cheat attempts!
        check = self.client.get(f"/api/rooms/{room_id}/state", headers=self._headers(active_tok)).get_json()["state"]
        self.assertEqual(check["stateVersion"], ver)
        self.assertEqual(len(check["self"]["hand"]), len(active_hand))

        # Test Revolution enforcement & weaker card rejection directly on session
        with room._lock:
            assert room.game is not None
            room.game.set_revolution()
            eight = next(c for c in room.game.deck.cards if c.number == "8")
            room.game.pile.append(eight)
            room.game.required_cards = 1
            active_seat = room.seats[room.current_player_idx]
            active_seat.player.hand = [
                next(c for c in room.game.deck.cards if c.number == "K"),
                next(c for c in room.game.deck.cards if c.number == "7"),
            ]
        # Playing K against 8 during Revolution MUST be rejected (400)!
        bad_rev = self.client.post(
            f"/api/rooms/{room_id}/play",
            headers=self._headers(active_tok),
            json={"cards": [next(f"K,{suit}" for suit in ("Heart", "Square", "Spade", "Clover") if any(c.number == "K" and c.color == Card.from_unicode(suit) for c in active_seat.player.hand))]},
        )
        self.assertEqual(bad_rev.status_code, 400)

        # Disconnect & token-gated reconnect
        victim_name = "Bob"
        self.assertEqual(
            self.client.post(f"/api/rooms/{room_id}/leave", headers=self._headers(tok_bob), json={}).status_code,
            200,
        )
        # Attacker cannot steal Bob's seat without token
        hijack = self.client.post(f"/api/rooms/{room_id}/join", json={"playerName": victim_name})
        self.assertEqual(hijack.status_code, 401)
        # Bob reconnects with his token
        rejoin = self.client.post(
            f"/api/rooms/{room_id}/join",
            headers=self._headers(tok_bob),
            json={"playerName": victim_name},
        )
        self.assertEqual(rejoin.status_code, 200)
        self.assertTrue(rejoin.get_json()["reconnected"])

    def test_concurrent_play_race_allows_exactly_one_success(self):
        create = self.client.post(
            "/api/rooms",
            json={"playerName": "Alice", "gameType": "card_game", "aiCount": 0},
        )
        room_id = create.get_json()["roomId"]
        tok_alice = create.get_json()["token"]
        tok_bob = self.client.post(f"/api/rooms/{room_id}/join", json={"playerName": "Bob"}).get_json()["token"]
        self.client.post(f"/api/rooms/{room_id}/start", headers=self._headers(tok_alice), json={})

        st_alice = self.client.get(f"/api/rooms/{room_id}/state", headers=self._headers(tok_alice)).get_json()["state"]
        tok = tok_alice if st_alice["self"]["legalActions"]["isYourTurn"] else tok_bob
        st = self.client.get(f"/api/rooms/{room_id}/state", headers=self._headers(tok)).get_json()["state"]
        combo = _pick_legal_combo(st)
        self.assertTrue(combo)
        ver = st["stateVersion"]

        results = []
        barrier = threading.Barrier(2)

        def submit():
            c = self.app.test_client()
            barrier.wait()
            r = c.post(
                f"/api/rooms/{room_id}/play",
                headers=self._headers(tok),
                json={"cards": combo, "expectedVersion": ver},
            )
            results.append(r.status_code)

        t1 = threading.Thread(target=submit)
        t2 = threading.Thread(target=submit)
        t1.start()
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)

        self.assertEqual(sorted(results), [200, 409])
        room = self.app.room_manager.get_room(room_id)
        with room._lock:
            assert room.game is not None
            total_cards = sum(len(s.player.hand) for s in room.seats) + len(room.game.pile) + sum(
                len(p) for p in room.game.plays
            )
            self.assertEqual(total_cards, 52)

    def test_sse_stream_and_chat_endpoints(self):
        create = self.client.post(
            "/api/rooms",
            json={"playerName": "Alice", "gameType": "president", "aiCount": 2},
        )
        room_id = create.get_json()["roomId"]
        tok_alice = create.get_json()["token"]
        self.client.post(f"/api/rooms/{room_id}/start", headers=self._headers(tok_alice), json={})

        # Chat validation & emission
        self.assertEqual(
            self.client.post(f"/api/rooms/{room_id}/chat", json={"text": "hello"}).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/chat",
                headers=self._headers(tok_alice),
                json={"text": "   "},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/chat",
                headers=self._headers(tok_alice),
                json={"text": "x" * 201},
            ).status_code,
            400,
        )
        ok_chat = self.client.post(
            f"/api/rooms/{room_id}/chat",
            headers=self._headers(tok_alice),
            json={"text": "Bonne partie !"},
        )
        self.assertEqual(ok_chat.status_code, 200)

        # SSE stream pushes initial sanitized viewer snapshot
        sse_res = self.client.get(f"/api/rooms/{room_id}/events?token={tok_alice}")
        self.assertEqual(sse_res.status_code, 200)
        self.assertIn("text/event-stream", sse_res.content_type)
        self.assertNotIn("Connection", sse_res.headers)
        first_chunk = next(sse_res.response).decode("utf-8")
        sse_res.close()
        self.assertIn("event: state", first_chunk)
        data_line = next(line for line in first_chunk.splitlines() if line.startswith("data: "))
        snapshot = json.loads(data_line[6:])
        self.assertEqual(snapshot["roomId"], room_id)
        self.assertTrue(len(snapshot["self"]["hand"]) > 0)
        self.assertNotIn(tok_alice, json.dumps(snapshot))
        self.assertTrue(
            any(e["type"] == "CHAT_MESSAGE" and e["payload"]["text"] == "Bonne partie !" for e in snapshot["events"])
        )

    def test_create_room_invalid_game_type_or_rules_returns_400(self):
        bad_game = self.client.post(
            "/api/rooms",
            json={"playerName": "Alice", "gameType": "nonexistent"},
        )
        self.assertEqual(bad_game.status_code, 400)

        bad_rule_val = self.client.post(
            "/api/rooms",
            json={"playerName": "Alice", "rules": {"turn_timeout_sec": -1}},
        )
        self.assertEqual(bad_rule_val.status_code, 400)

        bad_rules_type = self.client.post(
            "/api/rooms",
            json={"playerName": "Alice", "rules": ["invalid"]},
        )
        self.assertEqual(bad_rules_type.status_code, 400)

    def test_host_leave_during_game_transfers_host_for_rematch(self):
        create = self.client.post(
            "/api/rooms",
            json={"playerName": "Alice", "gameType": "president", "aiCount": 2},
        )
        self.assertEqual(create.status_code, 201)
        room_id = create.get_json()["roomId"]
        tok_alice = create.get_json()["token"]
        tok_bob = self.client.post(
            f"/api/rooms/{room_id}/join", json={"playerName": "Bob"}
        ).get_json()["token"]

        self.assertEqual(
            self.client.post(
                f"/api/rooms/{room_id}/start", headers=self._headers(tok_alice), json={}
            ).status_code,
            200,
        )

        # Original host leaves mid-game -> connected human (Bob) becomes host
        leave_res = self.client.post(
            f"/api/rooms/{room_id}/leave", headers=self._headers(tok_alice), json={}
        )
        self.assertEqual(leave_res.status_code, 200)

        bob_state = self.client.get(
            f"/api/rooms/{room_id}/state", headers=self._headers(tok_bob)
        ).get_json()["state"]
        self.assertTrue(bob_state["self"]["isHost"])

        room = self.app.room_manager.get_room(room_id)
        with room._lock:
            ai_names = [s.player.name for s in room.seats if not s.is_human]
            room.phase = "GAME_OVER"
            room.game._run = False
            room.last_winners_ladder = [
                {"player": "Bob", "rank": 1, "round": 4, "last_play": "Q,Heart", "grade": "President"},
                {"player": ai_names[0], "rank": 2, "round": 5, "last_play": "K,Spade", "grade": "Vice-President"},
                {"player": ai_names[1], "rank": 3, "round": 5, "last_play": "9,Clover", "grade": "Vice-Troufion"},
                {"player": "Alice", "rank": 4, "round": 6, "last_play": "3,Square", "grade": "Troufion"},
            ]

        rematch = self.client.post(
            f"/api/rooms/{room_id}/start",
            headers=self._headers(tok_bob),
            json={"rematch": True},
        )
        self.assertEqual(rematch.status_code, 200)
        self.assertIn(rematch.get_json()["state"]["phase"], ("PLAYING", "EXCHANGE"))

    def test_static_asset_blocks_source_files_and_sets_security_headers(self):
        raw_frontend = os.path.join(BASEDIR, "frontend")
        with patch("models.games.web_server.resolve_frontend_dir", return_value=raw_frontend):
            for blocked in (
                "/package.json",
                "/vite.config.js",
                "/RENDERER_CONTRACT.md",
                "/tests/arena.test.js",
                "/../README.md",
            ):
                res = self.client.get(blocked)
                res.close()
                self.assertEqual(res.status_code, 404, f"Expected 404 for {blocked}")

            for allowed in ("/index.html", "/src/main.js"):
                res = self.client.get(allowed)
                res.close()
                self.assertEqual(res.status_code, 200, f"Expected 200 for {allowed}")
                self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(res.headers.get("X-Frame-Options"), "SAMEORIGIN")
                self.assertEqual(res.headers.get("Referrer-Policy"), "no-referrer")

    def test_room_cleanup_on_game_over_and_idle_pruning(self):
        app = create_app(
            ai_delay_ms=0,
            save_games=False,
            max_rooms=4,
            idle_ttl_sec=0.05,
            abandoned_ttl_sec=0.02,
        )
        self.addCleanup(app.room_manager.shutdown)
        client = app.test_client()

        # Part A: abandoned room in GAME_OVER closes immediately when last human leaves
        c1 = client.post(
            "/api/rooms",
            json={"playerName": "Alice", "gameType": "card_game", "aiCount": 1},
        )
        self.assertEqual(c1.status_code, 201)
        room_a = c1.get_json()["roomId"]
        tok_a = c1.get_json()["token"]
        self.assertEqual(
            client.post(f"/api/rooms/{room_a}/start", headers=self._headers(tok_a), json={}).status_code,
            200,
        )
        final_state = self._play_match_to_completion(room_a, {"Alice": tok_a}, client=client)
        self.assertEqual(final_state["phase"], "GAME_OVER")

        leave_a = client.post(f"/api/rooms/{room_a}/leave", headers=self._headers(tok_a), json={})
        self.assertEqual(leave_a.status_code, 200)
        self.assertEqual(client.get(f"/api/rooms/{room_a}/state").status_code, 404)

        # Part B: idle room expires automatically once idle_ttl_sec elapses
        c2 = client.post(
            "/api/rooms",
            json={"playerName": "Bob", "gameType": "card_game", "aiCount": 1},
        )
        self.assertEqual(c2.status_code, 201)
        time.sleep(0.08)
        listing = client.get("/api/rooms")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.get_json()["rooms"], [])

    def test_sse_subscriber_limit_and_same_token_supersede(self):
        app = create_app(
            ai_delay_ms=0,
            save_games=False,
            max_subscribers_per_room=2,
            max_total_subscribers=3,
        )
        self.addCleanup(app.room_manager.shutdown)
        client = app.test_client()

        c1 = client.post(
            "/api/rooms",
            json={"playerName": "Alice", "gameType": "card_game", "aiCount": 1},
        )
        room_id = c1.get_json()["roomId"]
        tok_alice = c1.get_json()["token"]
        tok_bob = client.post(
            f"/api/rooms/{room_id}/join", json={"playerName": "Bob"}
        ).get_json()["token"]

        s1 = client.get(f"/api/rooms/{room_id}/events")
        s2 = client.get(f"/api/rooms/{room_id}/events?token={tok_alice}")
        try:
            self.assertEqual(s1.status_code, 200)
            self.assertEqual(s2.status_code, 200)

            s3 = client.get(f"/api/rooms/{room_id}/events?token={tok_bob}")
            self.assertEqual(s3.status_code, 503)

            s2_new = client.get(f"/api/rooms/{room_id}/events?token={tok_alice}")
            try:
                self.assertEqual(s2_new.status_code, 200)
                chunks = [chunk.decode("utf-8") for chunk in s2.response]
                joined = "".join(chunks)
                self.assertIn("event: state", joined)
                self.assertNotIn("event: room_closed", joined)
            finally:
                s2_new.close()
        finally:
            s1.close()
            s2.close()

    def test_spectator_cap_enforced(self):
        c1 = self.client.post(
            "/api/rooms",
            json={"playerName": "Alice", "gameType": "card_game", "aiCount": 1},
        )
        self.assertEqual(c1.status_code, 201)
        room_id = c1.get_json()["roomId"]

        for i in range(AuthoritativeCardSession.MAX_SPECTATORS):
            res = self.client.post(
                f"/api/rooms/{room_id}/join",
                json={"playerName": f"Spec{i}", "spectate": True},
            )
            self.assertEqual(res.status_code, 200)

        overflow = self.client.post(
            f"/api/rooms/{room_id}/join",
            json={"playerName": "SpecOverflow", "spectate": True},
        )
        self.assertEqual(overflow.status_code, 409)

    def test_no_abba_deadlock_between_notify_and_leave(self):
        lock_observations: list[bool] = []
        session_holder: list[AuthoritativeCardSession] = []

        def on_change(_rid: str) -> None:
            sess = session_holder[0]
            result: list[bool] = []

            def probe() -> None:
                acquired = sess._lock.acquire(blocking=False)
                if acquired:
                    sess._lock.release()
                result.append(acquired)

            t = threading.Thread(target=probe)
            t.start()
            t.join(timeout=2)
            lock_observations.append(bool(result and result[0]))

        session = AuthoritativeCardSession(
            room_id="LOCK01",
            room_name="Lock Test",
            host_name="Alice",
            game_type="card_game",
            ai_count=1,
            ai_delay_ms=0,
            on_change=on_change,
        )
        session_holder.append(session)
        self.addCleanup(session.close)

        host_tok = session.host_token
        bob = session.join("Bob")
        session.configure(host_tok, room_name="Lock Renamed")
        session.start_game(host_tok)
        session.leave(bob["token"])

        self.assertTrue(len(lock_observations) >= 4)
        self.assertTrue(all(lock_observations), f"on_change called with lock held: {lock_observations}")


if __name__ == "__main__":
    unittest.main()
