# -*- coding: utf-8 -*-
"""
Created by: Mistayan
Project: President-Game
IDE: PyCharm
Creation-date: 11/05/22
"""
from abc import abstractmethod
import math
from typing import Final, Any


# EDIT VALUES IN EACH CATEGORY AS YOU SEE FIT

def _require_bool(val: Any, field: str) -> bool:
    if not isinstance(val, bool):
        raise ValueError(f"{field} must be a boolean")
    return val


def _require_int_range(val: Any, field: str, lo: int, hi: int) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or not (lo <= val <= hi):
        raise ValueError(f"{field} must be an integer between {lo} and {hi}")
    return val


def _require_float_range(val: Any, field: str, lo: float, hi: float) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{field} must be a number between {lo} and {hi}")
    fval = float(val)
    if math.isnan(fval) or math.isinf(fval) or not (lo <= fval <= hi):
        raise ValueError(f"{field} must be between {lo} and {hi}")
    return fval


class GameRules:
    # a basic card game can hold from 2 to 20 players
    MIN_LIMIT = 2
    MAX_LIMIT = 20

    @abstractmethod
    def __init__(self, total_players: int):
        self.tick_speed = .759  # expressed in seconds.
        # lower values means more loops runs in a second. (might be harmful)
        self.turn_timeout_sec = 45

        self.max_players = getattr(type(self), "max_players", self.MAX_LIMIT)
        self.min_players = getattr(type(self), "min_players", self.MIN_LIMIT)

        if total_players < self.min_players:
            raise ValueError("Not enough players")
        if total_players > self.max_players:
            raise ValueError("Too many players")

    @abstractmethod
    def update(self, other):
        if isinstance(other, dict):
            new_min = self.min_players
            new_max = self.max_players
            if "min_players" in other:
                new_min = _require_int_range(
                    other["min_players"], "min_players", self.MIN_LIMIT, self.MAX_LIMIT
                )
            if "max_players" in other:
                new_max = _require_int_range(
                    other["max_players"], "max_players", self.MIN_LIMIT, self.MAX_LIMIT
                )
            if new_min > new_max:
                raise ValueError("min_players cannot exceed max_players")
            if "tick_speed" in other:
                self.tick_speed = _require_float_range(other["tick_speed"], "tick_speed", 0.05, 5.0)
            if "turn_timeout_sec" in other:
                self.turn_timeout_sec = _require_int_range(
                    other["turn_timeout_sec"], "turn_timeout_sec", 10, 300
                )
            self.min_players = new_min
            self.max_players = new_max
        else:
            self.max_players = _require_int_range(
                other.max_players, "max_players", self.MIN_LIMIT, self.MAX_LIMIT
            )
            self.min_players = _require_int_range(
                other.min_players, "min_players", self.MIN_LIMIT, self.MAX_LIMIT
            )
            if self.min_players > self.max_players:
                raise ValueError("min_players cannot exceed max_players")
            self.tick_speed = _require_float_range(other.tick_speed, "tick_speed", 0.05, 5.0)
            if hasattr(other, "turn_timeout_sec"):
                self.turn_timeout_sec = _require_int_range(
                    other.turn_timeout_sec, "turn_timeout_sec", 10, 300
                )

    @abstractmethod
    def to_json(self) -> dict[str, Any]:
        return {
            "tick_speed": self.tick_speed,
            "turn_timeout_sec": self.turn_timeout_sec,
            "min_players": self.min_players,
            "max_players": self.max_players,
        }

    @abstractmethod
    def __dict__(self):
        return self.to_json()


class CardGameRules(GameRules):
    VALUES: Final = [str(num) for num in range(3, 11)] + ["J", "Q", "K", "A", "2"]
    # color: unicode_safe
    COLORS: Final = {'♥': 'Heart', '♦': 'Square', '♠': 'Spade', '♣': 'Clover'}

    def __init__(self, total_players):
        super().__init__(total_players=total_players)
        # Per-instance copy so Revolution or custom games never mutate global CardGameRules.VALUES
        self.values = list(self.VALUES)
        self.colors = dict(self.COLORS)

        # Player starting the first game is Queen of Heart's owner
        self.queen_of_heart_start_first_game = True

        # Player finishing the game with the best cards instantly loose instead of winning.
        self.finish_with_best_card_loose = True

        # When the best card is played by someone, ends current round and starts next one
        self.playing_best_card_end_round = True

        # If set to False, you can play on the next turn.
        self.wait_next_round_if_folded = True  # 'folded' acts like a 'played' status if False

        # If True, the loser of a game will be able to play until he finishes his hand
        self.loser_can_play_his_hand = False

    @abstractmethod
    def update(self, other):
        super().update(other)
        if isinstance(other, dict):
            if "queen_of_heart_start_first_game" in other:
                self.queen_of_heart_start_first_game = _require_bool(
                    other["queen_of_heart_start_first_game"], "queen_of_heart_start_first_game"
                )
            if "wait_next_round_if_folded" in other:
                self.wait_next_round_if_folded = _require_bool(
                    other["wait_next_round_if_folded"], "wait_next_round_if_folded"
                )
            elif "fold_means_played" in other:
                self.wait_next_round_if_folded = _require_bool(
                    other["fold_means_played"], "fold_means_played"
                )
            if "loser_can_play_his_hand" in other:
                self.loser_can_play_his_hand = _require_bool(
                    other["loser_can_play_his_hand"], "loser_can_play_his_hand"
                )
            elif "last_player_can_play_until_over" in other:
                self.loser_can_play_his_hand = _require_bool(
                    other["last_player_can_play_until_over"], "last_player_can_play_until_over"
                )
            if "finish_with_best_card_loose" in other:
                self.finish_with_best_card_loose = _require_bool(
                    other["finish_with_best_card_loose"], "finish_with_best_card_loose"
                )
            if "playing_best_card_end_round" in other:
                self.playing_best_card_end_round = _require_bool(
                    other["playing_best_card_end_round"], "playing_best_card_end_round"
                )
        else:
            self.queen_of_heart_start_first_game = _require_bool(
                other.queen_of_heart_start_first_game, "queen_of_heart_start_first_game"
            )
            self.finish_with_best_card_loose = _require_bool(
                other.finish_with_best_card_loose, "finish_with_best_card_loose"
            )
            self.playing_best_card_end_round = _require_bool(
                other.playing_best_card_end_round, "playing_best_card_end_round"
            )
            self.wait_next_round_if_folded = _require_bool(
                other.wait_next_round_if_folded, "wait_next_round_if_folded"
            )
            self.loser_can_play_his_hand = _require_bool(
                other.loser_can_play_his_hand, "loser_can_play_his_hand"
            )

    def to_json(self) -> dict[str, Any]:
        ret = super().to_json()
        ret.update({
            "values": list(self.values),
            "colors": [safe for _, safe in self.colors.items()],
            "queen_of_heart_start_first_game": self.queen_of_heart_start_first_game,
            "finish_with_best_card_loose": self.finish_with_best_card_loose,
            "playing_best_card_end_round": self.playing_best_card_end_round,
            "last_player_can_play_until_over": self.loser_can_play_his_hand,
            "loser_can_play_his_hand": self.loser_can_play_his_hand,
            "fold_means_played": self.wait_next_round_if_folded,
            "wait_next_round_if_folded": self.wait_next_round_if_folded,
        })
        return ret

    def __dict__(self) -> dict[str, Any]:
        return self.to_json()


class PresidentRules(CardGameRules):
    MIN_LIMIT = 3
    MAX_LIMIT = 6
    min_players = 3
    max_players = 6

    # Set of rules according to rankings

    # Extreme = president-troufion
    EXTREME_RANKS = {"give": 2,  # card
                     "above": 4,  # players // Changing this value will affect medium ranks
                     "else": 1,  # cards
                     }

    # Medium = vice-vice
    MEDIUM_RANKS = {"exists_above": EXTREME_RANKS["above"],  # players
                    "give": 1,  # card
                    }

    # Rankings names and their rewards
    RANKINGS = {"President": None,  # To be defined on each game, if players leave
                "Vice-President": MEDIUM_RANKS["give"],
                "Neutre": 0,
                "Vice-Troufion": MEDIUM_RANKS["give"],
                "Troufion": None,  # To be defined on each game, if players leave
                }

    def __init__(self, nb_players):
        super().__init__(total_players=nb_players)
        self.nbp = nb_players
        # revolution : 4 cards of the same value played at once revert game's cards powers
        self.use_revolution = True
        self.new_game_reset_revolution = True

        # Ta-Gueule is a rule to make player after actual one to skip his turn (like a played)
        # if the actual player plays the same set of card that is on top of the pile
        self.use_ta_gueule = False

    def update(self, other):
        super().update(other)
        if isinstance(other, dict):
            if "use_revolution" in other:
                self.use_revolution = _require_bool(other["use_revolution"], "use_revolution")
            if "new_game_reset_revolution" in other:
                self.new_game_reset_revolution = _require_bool(
                    other["new_game_reset_revolution"], "new_game_reset_revolution"
                )
            if "use_ta_gueule" in other:
                self.use_ta_gueule = _require_bool(other["use_ta_gueule"], "use_ta_gueule")
        else:
            self.use_revolution = _require_bool(other.use_revolution, "use_revolution")
            self.new_game_reset_revolution = _require_bool(
                other.new_game_reset_revolution, "new_game_reset_revolution"
            )
            self.use_ta_gueule = _require_bool(other.use_ta_gueule, "use_ta_gueule")

    def to_json(self) -> dict[str, Any]:
        ret = super().to_json()
        ret.update({
            "use_revolution": self.use_revolution,
            "new_game_reset_revolution": self.new_game_reset_revolution,
            "use_ta_gueule": self.use_ta_gueule,
            "extreme_ranks": self.EXTREME_RANKS,
            "medium_ranks": self.MEDIUM_RANKS,
            "rankings": self.RANKINGS,
        })
        return ret

    def __dict__(self) -> dict[str, Any]:
        return self.to_json()
