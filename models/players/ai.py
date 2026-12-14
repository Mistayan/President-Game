# -*- coding: utf-8 -*-
"""
Created by: Mistayan
Project: President-Game
IDE: PyCharm
Creation-date: 13/10/22
"""
import logging
from collections import Counter

import names

from models.games.card_games.card import Card
from models.players.player import Player


class AI(Player):
    """ AI Player """

    def __init__(self, name=None, game_pointer=None):
        """
        Instance of an AI player
        keep most of Player's logics to validate input and transaction mechanics
        :param game_pointer: CardGame (or child) Instance
        :param name: leave blank to generate random name
        """
        self.fold_counter = 0
        if not name:
            name = "AI - " + names.get_full_name(gender="female")
        super().__init__(name)
        self.__logger = logging.getLogger(self.name)
        self._is_human = False
        self.__first = False
        self.game = game_pointer  # makes the AI aware of the game, as a player would be
        self.counter = Counter()
        self.got_revolution_in_hand = False

    def set_rank(self, rank_pointer):
        """ Set player's rank to given rank_pointer (Generic, use with care)"""
        self.__logger.info("I have been assigned %s", rank_pointer)
        super().set_rank(rank_pointer)

    def _play_cli(self, n_cards_to_play=0, override=None, action='play') -> list[Card]:
        """The actual calculation method don't take into account the fact that you can break pairs
        :param n_cards_to_play: if 0, choose on its own, otherwise plays this number of cards
        :param override: Override should not be used, since the AI make decisions on its own
        :param action: action to play (play, give, ...)
        :return: Cards to play
        (they should always be valid, taking into considerations the game_pointer pile)
        """

        self.counter = Counter([card.number for card in self.hand])  # actualize counter
        if self.game and getattr(self.game.game_rules, "use_revolution", False):
            self.got_revolution_in_hand = len(self.all_of_combo(4)) > 0
        play = None
        if n_cards_to_play == 0:  # No previous player, choose n_cards
            self.__first = True
            self.__logger.info("I'm the first to play")
            n_cards_to_play = self.ask_n_cards_to_play()
        # must play and can play at least one 'combo' of n_cards_to_play
        if action == "play" and self.max_combo >= n_cards_to_play:
            self.__logger.debug("Estimating my hand : %s\tAgainst : %s", self.hand, self.game.pile)
            play = self.__calc_best_card(n_cards_to_play)
        elif action == "give":
            play = self.__calc_best_card(n_cards_to_play, split=True, action="give")  # allow to split pairs if required
        if not play:
            self.__logger.info("I'm folding")
            self.fold_counter += 1
        return super()._play_cli(n_cards_to_play, play or 'F')

    def play_tk(self, n_cards_to_play=0) -> list[Card]:
        """ Graphical or CLI does not matter for AI ... Only datas"""
        return self._play_cli(n_cards_to_play)

    def ask_n_cards_to_play(self) -> int:
        """ pick how many cards would be wisest to be played"""
        n_cards_to_play = self.max_combo  # Default value
        if self.max_combo == 4 and \
                (self.calc_revolution_interest() <= 0.25 or
                 len(self.hand) <= 6 and self.calc_revolution_interest() < 0.75):
            n_cards_to_play = 4
        elif self.max_combo < 4:
            n_cards_to_play = self.calc_n_cards(self.max_combo, self.got_revolution_in_hand)
        return n_cards_to_play

    def calc_revolution_interest(self) -> float:
        """ Closer To 0 means you got mainly low-power cards.
        Revolution might be considered, since values are reversed"""
        if not self.game or not getattr(self.game.game_rules, "use_revolution", False):
            return 0
        self.got_revolution_in_hand = True
        counter = Counter([card.number for card in self.hand])
        values = getattr(self.game.game_rules, "values", self.game.game_rules.VALUES)
        total = 0
        for number, count in self.counter.items():
            total += count / (values.index(number) + 1)
        mean = total / len(counter) if counter else 0
        self.__logger.debug("interest over playing revolution : %f:.3f", mean)
        return mean

    def calc_n_cards(self, combo, requires_low_result=True, split=False) -> int:
        """ Calculate the actual combo interest
         compared to median combo values  / actual_combo_pairs / total_cards
         """
        total_power = 0
        total_possible_cards = 0
        total_combo_pairs = 0
        values = getattr(self.game.game_rules, "values", self.game.game_rules.VALUES)
        for number, count in self.counter.items():
            if count == combo or combo > 1 and (split and count == combo - 1):
                total_power += values.index(number)
                total_possible_cards += count
                total_combo_pairs += 1
        if total_possible_cards:
            is_rev = bool(getattr(self.game, "revolution", False))
            result = total_power / (is_rev + 1) \
                if getattr(self.game, "game_name", None) == "PresidentGame" else total_power
            result /= (total_combo_pairs + 1)
            result *= total_possible_cards
            result /= len(self.counter)
        else:
            result = 0.042

        if not requires_low_result and result:
            result = 1 / result ** combo
        self.__logger.debug("My estimation for a combo of %d : %f:.3f", combo, result)
        if result >= 1.43 and requires_low_result and combo > 1:
            # and not (len(self.hand) < self.max_combo):
            return self.calc_n_cards(combo - 1)
            # result not satisfying, try lower combo if possible.
        self.__logger.info("i'm going to play %d cards", combo)
        return combo or 1

    def __calc_best_card(self, nb_cards, split=False, action='play', rec_level=1):
        """ Estimate best card to be played """
        if action != 'give' and self.game.check_if_played_last(self):
            self.__logger.info("played last, not raising myself")
            return 'F'
        _local_counter = list(self.counter.items())
        if action != 'give' and self.got_revolution_in_hand:
            _local_counter = list(reversed(_local_counter))
        card = None
        for card, qty in _local_counter:
            # the card can be played no matter of the pile if first to play
            # OR if value OK according to game_pointer's pile and rules
            if action == 'give' or self.game.card_can_be_played(card):
                if qty == nb_cards:
                    self.__logger.debug("my interest goes to %s no splits", card)
                    break
                # otherwise, play a card from a split combo.
                if (split and qty >= nb_cards) or (action == 'give' and qty >= nb_cards):
                    self.__logger.debug("my interest goes to %s *** splits ***", card)
                    break
            card = None
        if card:
            self.__logger.info("Trying: %s", repr(card))
        return card or (
            rec_level and self.__calc_best_card(nb_cards, split=not split,
                                                action=action, rec_level=rec_level - 1)
        )
