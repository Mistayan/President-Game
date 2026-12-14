# -*- coding: utf-8 -*-
"""Non-regression tests capturing server-authority, security, and rule bugs."""
import json
import unittest
from unittest.mock import patch

from models import Card, Human, PresidentGame
from models.games.card_games.card_game import CardGame
from rules import CardGameRules


class TestServerAuthorityRegression(unittest.TestCase):
    """Verify authoritative server behavior and core rule correctness."""

    def test_disconnected_seat_cannot_be_hijacked_without_token(self):
        game = PresidentGame(nb_players=0, nb_ai=3, save=False)
        client = game.test_client()

        res = client.post("/Connect/Alice")
        self.assertEqual(res.status_code, 200)
        alice_token = res.headers.get("token")
        self.assertTrue(alice_token)

        # Simulate active game and Alice disconnecting mid-game
        game._run = True
        game.unregister("Alice")
        self.assertIsNotNone(game.get_disconnected("Alice"))

        # Attacker attempts to claim Alice's seat without token or with wrong token
        for bad_headers in ({}, {"token": "forged-token"}):
            hijack = client.post("/Connect/Alice", headers=bad_headers)
            self.assertIn(hijack.status_code, (401, 403))
            self.assertIsNone(hijack.headers.get("token"))
            self.assertIsNotNone(game.get_disconnected("Alice"))
            self.assertIsNone(game.get_player("Alice"))

        # Legitimate Alice reconnects using her token
        rejoin = client.post("/Connect/Alice", headers={"token": alice_token})
        self.assertEqual(rejoin.status_code, 200)
        self.assertIsNotNone(game.get_player("Alice"))
        self.assertIsNone(game.get_disconnected("Alice"))

    def test_give_route_requires_valid_token(self):
        game = PresidentGame(1, 3, "Alice", save=False)
        game._initialize_game()
        alice = game.get_player("Alice")
        alice.is_action_required = True
        alice.plays = []
        client = game.test_client()

        res = client.post(
            "/Give/Alice",
            data=json.dumps({"request": {"plays": [alice.hand[0].unicode_safe()]}}),
            content_type="application/json",
        )
        self.assertIn(res.status_code, (401, 403))
        self.assertEqual(alice.plays, [])
        self.assertTrue(alice.is_action_required)

    def test_president_do_play_rejects_mixed_rank_cards(self):
        game = PresidentGame(nb_players=0, nb_ai=3, save=False)
        game._initialize_game()
        p0 = game.players[0]

        # Find two cards of different ranks in p0's hand
        first = p0.hand[0]
        second = next(c for c in p0.hand if c.number != first.number)

        accepted = game._do_play(0, p0, [first, second])
        self.assertFalse(accepted)
        self.assertEqual(game.pile, [])

    def test_revolution_inverts_hierarchy_and_is_isolated_per_game(self):
        game1 = PresidentGame(nb_players=0, nb_ai=3, save=False)
        game2 = PresidentGame(nb_players=0, nb_ai=3, save=False)
        game1._initialize_game()
        game2._initialize_game()

        game1.set_revolution()
        self.assertTrue(game1.revolution)
        self.assertFalse(game2.revolution)
        self.assertEqual(game1.strongest_card, "3")
        self.assertEqual(game2.strongest_card, "2")

        # Put an 8 on pile during revolution: 7 is stronger (can play), K is weaker (cannot play)
        eight = next(c for c in game1.deck.cards if c.number == "8")
        seven = next(c for c in game1.deck.cards if c.number == "7")
        king = next(c for c in game1.deck.cards if c.number == "K")
        game1.pile.append(eight)

        self.assertTrue(game1.card_can_be_played(seven))
        self.assertFalse(game1.card_can_be_played(king))

    def test_finish_with_best_card_loses(self):
        game = PresidentGame(nb_players=0, nb_ai=3, save=False)
        game._initialize_game()
        game.game_rules.finish_with_best_card_loose = True

        # Find player holding a '2' from the dealt deck and leave only that '2' in hand
        two_owner_idx, two_card = next(
            (i, card)
            for i, p in enumerate(game.players)
            for card in p.hand
            if card.number == "2"
        )
        owner = game.players[two_owner_idx]
        owner.hand = [two_card]
        owner.remove_from_hand(two_card)

        accepted = game._do_play(two_owner_idx, owner, [two_card])
        self.assertTrue(accepted)
        self.assertIn(owner, [entry[0] for entry in game.losers])
        self.assertNotIn(owner, [entry[0] for entry in game._winners])

    def test_ta_gueule_skips_next_player_without_crashing(self):
        game = PresidentGame(nb_players=0, nb_ai=3, save=False)
        game._initialize_game()
        game.game_rules.use_ta_gueule = True

        # Pick a rank held by players[0] and players[1] (or assign cards from deck)
        target_rank = "7"
        rank_cards = [c for c in game.deck.cards if c.number == target_rank]
        for p in game.players:
            p.hand = []
        game.players[0].add_to_hand(rank_cards[0])
        game.players[0].add_to_hand(rank_cards[2])
        game.players[1].add_to_hand(rank_cards[1])
        game.players[1].add_to_hand(rank_cards[3])
        extra = next(c for c in game.deck.cards if c.number == "9")
        game.players[2].add_to_hand(extra)

        c0 = game.players[0].remove_from_hand(rank_cards[0])
        game.required_cards = 1
        game.next_player_index = 0
        self.assertTrue(game._do_play(0, game.players[0], [c0]))
        game.next_player_index = 1

        c1 = game.players[1].remove_from_hand(rank_cards[1])
        self.assertTrue(game._do_play(1, game.players[1], [c1]))
        self.assertTrue(game.players[2].played)

    def test_play_route_rejects_unauthenticated_and_invalid_plays_without_mutation(self):
        game = PresidentGame(nb_players=0, nb_ai=3, save=False)
        client = game.test_client()
        conn = client.post("/Connect/Alice")
        token = conn.headers.get("token")
        game._initialize_game()
        game._run = True
        alice = game.get_player("Alice")

        # 1. Missing token -> 401/403 (never 500 AssertionError)
        alice.is_action_required = True
        no_auth = client.post(
            "/Play/Alice",
            data=json.dumps({"request": {"plays": [alice.hand[0].unicode_safe()]}}),
            content_type="application/json",
        )
        self.assertIn(no_auth.status_code, (401, 403))

        # 2. Out of turn -> 403/409
        alice.is_action_required = False
        wrong_turn = client.post(
            "/Play/Alice",
            headers={"token": token},
            data=json.dumps({"request": {"plays": [alice.hand[0].unicode_safe()]}}),
            content_type="application/json",
        )
        self.assertIn(wrong_turn.status_code, (403, 409))

        # 3. Partial bogus combo (first card owned, second NOT owned) -> 400 and ZERO hand mutation
        alice.is_action_required = True
        owned = alice.hand[0]
        not_owned = next(c for c in game.deck.cards if all(not c.same_as(h) for h in alice.hand))
        hand_before = list(alice.hand)
        forged = client.post(
            "/Play/Alice",
            headers={"token": token},
            data=json.dumps({"request": {"plays": [owned.unicode_safe(), not_owned.unicode_safe()]}}),
            content_type="application/json",
        )
        self.assertEqual(forged.status_code, 400)
        self.assertEqual(len(alice.hand), len(hand_before))
        self.assertTrue(alice.is_action_required)

        # 4. Weaker card than pile -> 400 and hand intact
        king = next(c for c in game.deck.cards if c.number == "K")
        game.pile.append(king)
        weak_card = next((c for c in alice.hand if c.number in ("3", "4", "5", "6", "7", "8", "9", "10", "J", "Q")), None)
        if weak_card is not None:
            game.required_cards = 1
            weak_res = client.post(
                "/Play/Alice",
                headers={"token": token},
                data=json.dumps({"request": {"plays": [weak_card.unicode_safe()]}}),
                content_type="application/json",
            )
            self.assertEqual(weak_res.status_code, 400)
            self.assertEqual(len(alice.hand), len(hand_before))
            self.assertTrue(alice.is_action_required)

    def test_game_update_rejects_invalid_rule_bounds(self):
        game = PresidentGame(nb_players=0, nb_ai=3, save=False)
        client = game.test_client()
        token = client.post("/Connect/Alice").headers.get("token")
        original_tick = game.game_rules.tick_speed

        res = client.post(
            "/GameUpdate/Alice",
            headers={"token": token},
            data=json.dumps({"request": {"content": {"tick_speed": -5}}}),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(game.game_rules.tick_speed, original_tick)

    def test_start_unknown_and_disconnect_header_token_and_spectator(self):
        game = PresidentGame(nb_players=0, nb_ai=3, save=False)
        client = game.test_client()

        unknown_start = client.post("/Start/Ghost")
        self.assertIn(unknown_start.status_code, (403, 404))

        # Disconnect using token HTTP header (and disconnect a spectator while running)
        token_a = client.post("/Connect/Alice").headers.get("token")
        disc_a = client.post(
            "/Disconnect/Alice",
            headers={"token": token_a},
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(disc_a.status_code, 200)
        self.assertIsNone(game.get_player("Alice"))

        game._run = True
        token_spec = client.post("/Connect/Spec").headers.get("token")
        self.assertIsNotNone(game.get_spectator("Spec"))
        disc_spec = client.post(
            "/Disconnect/Spec",
            headers={"token": token_spec},
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(disc_spec.status_code, 200)
        self.assertIsNone(game.get_spectator("Spec"))

    def test_player_give_to_accepts_list_of_cards(self):
        game = CardGame(nb_players=0, nb_ai=2, save=False)
        game._initialize_game()
        p0, p1 = game.players[0], game.players[1]
        to_give = [p0.hand[0], p0.hand[1]]
        len0, len1 = len(p0.hand), len(p1.hand)
        game.player_give_to(p0, to_give, p1)
        self.assertEqual(len(p0.hand), len0 - 2)
        self.assertEqual(len(p1.hand), len1 + 2)

    def test_remove_from_hand_removes_exact_suit(self):
        player = Human("Bob")
        seven_heart = Card("7", "♥")
        seven_spade = Card("7", "♠")
        player.add_to_hand(seven_heart)
        player.add_to_hand(seven_spade)

        removed = player.remove_from_hand(seven_spade)
        self.assertTrue(removed.same_as(seven_spade))
        self.assertEqual(len(player.hand), 1)
        self.assertEqual(player.hand[0].color, "♥")

    def test_next_player_returns_absolute_index_in_players_list(self):
        game = PresidentGame(nb_players=0, nb_ai=3, save=False)
        game._initialize_game()
        game.next_player_index = 2

        idx, player = game._next_player
        self.assertIs(player, game.players[2])
        self.assertEqual(idx, 2)

    def test_auto_generated_players_avoid_duplicate_names(self):
        with patch("models.players.ai.names.get_full_name", return_value="Jane Doe"):
            game = PresidentGame(nb_players=0, nb_ai=3, save=False)
        self.assertEqual(len(game.players), 3)
        self.assertEqual(len({p.name for p in game.players}), 3)

    def test_legacy_routes_handle_null_nested_json_without_500(self):
        game = PresidentGame(nb_players=0, nb_ai=3, save=False)
        client = game.test_client()
        token = client.post("/Connect/Alice").headers.get("token")
        game._initialize_game()
        game._run = True
        alice = game.get_player("Alice")
        alice.is_action_required = True

        play_null = client.post(
            "/Play/Alice",
            headers={"token": token},
            data=json.dumps({"request": None}),
            content_type="application/json",
        )
        self.assertEqual(play_null.status_code, 400)

        give_null = client.post(
            "/Give/Alice",
            headers={"token": token},
            data=json.dumps({"request": None}),
            content_type="application/json",
        )
        self.assertEqual(give_null.status_code, 400)

        game._run = False
        update_null = client.post(
            "/GameUpdate/Alice",
            headers={"token": token},
            data=json.dumps({"request": None}),
            content_type="application/json",
        )
        self.assertEqual(update_null.status_code, 400)

        disc_null_hdr = client.post(
            "/Disconnect/Alice",
            data=json.dumps({"headers": None}),
            content_type="application/json",
        )
        self.assertIn(disc_null_hdr.status_code, (400, 401))

        disc_array = client.post(
            "/Disconnect/Alice",
            data=json.dumps([1]),
            content_type="application/json",
        )
        self.assertIn(disc_array.status_code, (400, 401))


if __name__ == "__main__":
    unittest.main()
