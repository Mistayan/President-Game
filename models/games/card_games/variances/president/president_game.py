# -*- coding: utf-8 -*-
"""
Created by: Mistayan
Project: President-Game
IDE: PyCharm
Creation-date: 11/19/22
"""
import logging
from typing import Final

from models.games.card_games import Card, CardGame
from rules import CardGameRules, PresidentRules
from .president_rankings import PresidentRank


class PresidentGame(CardGame):
    """ Variance of a Card Game """

    def __init__(self, nb_players=0, nb_ai=3, *players_names, nb_games: int = 0, save=True):
        """ Instantiate a CardGame with President rules and functionalities """
        super(PresidentGame, self).__init__(nb_players, nb_ai, *players_names, nb_games=nb_games,
                                            save=save)

        self._logger.debug("instantiating PresidentGame")
        total_players = nb_players + nb_ai
        self.game_rules = PresidentRules(total_players)  # Add variances rules to rules-sets
        if not (self.game_rules.min_players <= total_players <= self.game_rules.max_players):
            raise ValueError("Invalid Total Number of Players to create PresidentGame.")
        self._logger: Final = logging.getLogger(__class__.__name__)

        super().set_game_name(__class__.__name__)  # Override CardGame assignation
        self._revolution = False  # on first game, always False
        self._exchanges_done = False

    def _initialize_game(self):
        """ PresidentGame's inits on top of CardGame's (reset most values, distribute) """
        if self.game_rules.new_game_reset_revolution:
            self._revolution = False
            self.game_rules.values = list(CardGameRules.VALUES)
        self._exchanges_done = False
        super()._initialize_game()
        if self._winners:
            self.do_exchanges()
            self._exchanges_done = True

    def do_exchanges(self) -> None:
        """ On start of a new game, after the previous one,
        Players exchange their cards with others according to their ranks"""

        # starting with lowest_rank_player
        self._logger.debug(self._winners)
        for i, player_info in enumerate(self._winners[::-1]):
            player = player_info[0]
            if player.rank:
                adv = player.rank.advantage
                give_to = self._winners[i][0]
                sentence = f"{player}: {player.rank.rank_name} gives" \
                           f" {'his best ' if adv < 0 else 'no' if not adv else abs(adv)} cards" \
                           f" {'to ' + str(give_to) if adv else ''}"
                self.send_all(sentence)
                for _ in range(abs(adv)):  # give cards according to adv.
                    # If neutral, do not trigger
                    card = None
                    while not card:
                        card = self.player_choose_card_to_give(player)
                    self.player_give_to(player, card, give_to)
            # No more card to give
            player.is_action_required = False  # Actions not required anymore

    def player_choose_card_to_give(self, player) -> Card:
        """
        According to player's rank's advantage,
        :param player: player that have to choose a card to give to another player
        :return: the chosen Card
        """
        adv = player.rank.advantage
        card = None
        if adv < 0:  # Give best card if negative advantage
            card = max(player.hand, key=self.card_power)
            if player.rank.rank_name == "Troufion":
                self.next_player_index = self._get_player_index(player)
        if adv > 0:  # Otherwise choose card to give
            if player.is_human and self.status != self.OFFLINE:
                player.is_action_required = True
                self._wait_player_action(player)
                if player.plays:
                    card = player.plays.pop(0)
                    player.add_to_hand(card)
                else:
                    card = player.hand[0]
            else:
                result = player.choose_cards_to_give()
                if result:
                    card = result[0]
                    player.add_to_hand(card)
        return card

    @property
    def revolution(self):
        """ returns state of revolution in actual game """
        return self._revolution

    @property
    def skip_next_player_rule_apply(self):
        """
        This rule applies if current player's play matches
         cards on top of the pile just beneath it and rule is True.
        :return: True if rule applies.
        """
        req = self.required_cards
        if not self.game_rules.use_ta_gueule or req <= 0 or len(self.pile) < req * 2:
            return False
        prev_play = self.pile[-(req * 2):-req]
        last_play = self.pile[-req:]
        self._logger.debug("ta_gueule check : comparing %s to %s", last_play, prev_play)
        return all(prev_play[i].number == last_play[i].number for i in range(req))

    def set_revolution(self):
        """ VARIANCE OF THE GAME RULES
        REVOLUTION is a rule that allows players to play 4 times the same card
        in order to reverse cards power.

        It can be cancelled if a player plays another 4 cards on top of the previous revolution,
        or either on his turn, later on.

        Inspired by the French revolution, yet to become True.
        """
        if not self.game_rules.use_revolution:
            return
        self._revolution = not self._revolution
        self.game_rules.values = self.game_rules.values[::-1]
        for player in self.players:
            player.sort_hand(self.game_rules.values)

        self.send_all("#" * 50)
        self.send_all(" ".join(["#" * 15, "!!! REVOLUTION !!!", "#" * 15]))
        self.send_all("#" * 50)

    def winners(self) -> list[dict]:
        """ get super ranking then append PresidentGame rankings
        :returns: a list of dict containing multiple information on the winners"""

        winners = super().winners()
        for i, winner in enumerate(winners):
            i = i + 1
            self._logger.info("winner %d: %s", i, winner)
            for player in self.players:
                if player.name == winner['player']:
                    rank = PresidentRank(i, player, len(self.players))
                    winner.setdefault("grade", rank.rank_name)
                    self.send_all(f"{player} has been assigned {rank}")
        return winners

    def card_can_be_played(self, card):
        """ Returns True if the card can be played according to pile and rules """
        return super().card_can_be_played(card)

    def _validate_combo_play(self, cards: list[Card]) -> bool:
        return bool(cards) and len({c.number for c in cards}) == 1 and super()._validate_combo_play(cards)

    def _do_play(self, index, player, cards) -> bool:
        """
        Handle PresidentGame variances in rules sets.
        Check if cards are the same power before calling super()._do_play
        <u>Revolution :</u> invert cards power.
        <u>Ta_Gueule :</u>
        - The next player that should've been able to play cannot play (acts like he played)
        - Has no effect if the player is the last standing.
        :returns: True if play is a success, false on any error encountered
        """
        if not cards:
            return False
        if len({c.number for c in cards}) != 1:
            return False
        if self.required_cards and len(cards) != self.required_cards:
            return False
        if not super()._do_play(index, player, cards):
            return False
        if len(cards) == 4:
            self.set_revolution()  # if PresidentRules.use_revolution
        if self.skip_next_player_rule_apply:
            _, next_p = self._next_player
            if next_p and next_p is not player:
                self.send_all(''.join(["#" * 20, f"applying TG to {next_p}", "#" * 20]))
                next_p.set_played()

        return True  # If nothing has been raised so far, all went good

    def _run_loop(self) -> None:
        """
        In PresidentGame, if there are winners from a previous game, players must exchange cards
        :return:
        """
        if self._run and self._winners and not self._exchanges_done:
            self.do_exchanges()  # Do exchanges
            self._exchanges_done = True
        super()._run_loop()

    def _check_card(self, card, num, color):
        """ colors doesn't matter in PresidentGame """
        return card.number == num

    def to_json(self) -> dict:
        """ Serialize PresidentGame for communications"""
        su: dict = super().to_json()
        update = {"revolution": self.revolution}

        su.update(update)
        return su
