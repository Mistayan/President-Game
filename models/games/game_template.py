# -*- coding: utf-8 -*-
"""
Created by: Mistayan
Project: President-Game
IDE: PyCharm
Creation-date: 11/10/22
"""
import asyncio
import json
import logging
import time
from abc import abstractmethod, ABC
from threading import RLock, Thread  # required for Background server task
from typing import Any, Union, Optional

from flask import request, make_response, Response

from models.networking.db import Database
from models.networking.plays import GamePlay
from models.networking.responses import Connect, Disconnect, Start, Update, Message, Question, GameUpdate
from models.players import Player, Human, AI
from models.utils import SerializableObject
from rules import GameRules
from .Errors import CheaterDetected
from .apis.server_template import Server


def _validate_player_name(name: Any) -> str:
    if not isinstance(name, str):
        raise ValueError("Player name must be a string")
    cleaned = name.strip()
    if not cleaned or len(cleaned) > 32:
        raise ValueError("Player name must be 1-32 characters")
    if any(ord(ch) < 32 or ch in ("/", "\\") for ch in cleaned):
        raise ValueError("Player name contains invalid characters")
    return cleaned


class Game(Server, SerializableObject, ABC):
    """ Base class of Games Hierarchy,
     implements many functionalities for other games to run """

    @abstractmethod
    def __init__(self, nb_players=0, nb_ai=3, *players_names, save=True):
        super().__init__("Game_Server")  # test: init only when start server

        self.game_name = None
        self.game_rules = GameRules(nb_players + nb_ai)
        self.__game_log = logging.getLogger(__class__.__name__)
        self.players: list[Player.__class__] = []
        self._winners: list[Player.__class__, int, GamePlay] = []
        self.losers: list[Player.__class__, int, GamePlay] = []
        self.disconnected_players: list[Player] = []  # players logged out while game started
        self.spectators: list[Player] = []  # players that registered after game started
        self.plays: list[list] = []
        self._turn = 0
        self._run = False
        self._lock = RLock()
        self._host_name: Optional[str] = None
        self.__db: Optional[Database] = None
        self.__game_daemon: Optional[Thread] = None
        self.__save = save
        self.__register_players(nb_players, nb_ai, *players_names)

    @abstractmethod
    def _initialize_game(self):
        self.losers = []
        self.disconnected_players = []
        # as long as we can, add players for next game
        while self.spectators and len(self.players) < self.game_rules.max_players:
            self.players.append(self.spectators.pop())
        # Check players count before starting, remove extra players before starting.
        while len(self.players) > self.game_rules.max_players:
            for player in self.players[::-1]:
                self.spectators.append(self.players.pop(self.players.index(player)))
        self.__game_log.info(' '.join(["#" * 15, "PREPARING NEW GAME", "#" * 15]))
        self._init_db()

    @abstractmethod
    def start(self, override_test=False):
        """ Enforce this method on children ,
         set actions to be done when you start your game """
        # super(Game, self).__init__(self.game_name)

    @abstractmethod
    def player_give_to(self, player: Player, give: Any, to: Any):
        """ In almost every game, Someone can give something to someone/something else"""

    @abstractmethod
    def player_lost(self, player):
        """ Implement how to determine that a player lost from game's rules """

    def _init_db(self):
        """ Instantiate Database link """
        if self.__save and not self.__db:
            self.__db = Database(self.game_name or __class__.__name__)

    def _register_unique_auto(self, factory):
        """Instantiate and register an auto-named player without name collisions."""
        candidate = factory()
        for _ in range(5):
            if not self.get_player(candidate):
                return self.register(candidate)
            candidate = factory()
        base_name = candidate.name
        suffix = 2
        while self.get_player(f"{base_name} #{suffix}"):
            suffix += 1
        return self.register(factory(name=f"{base_name} #{suffix}"))

    def __register_players(self, number_of_players, number_of_ai, *players_names):
        """ Every game need to register players before they are able to play"""
        self._logger.info("registering base players")
        if number_of_players:
            for name in players_names:  # Named players
                self.register(Human(name=str(name)))
                number_of_players -= 1
            if number_of_players > 0:  # Anonymous Players, random generation
                [self._register_unique_auto(Human) for _ in range(number_of_players)]
        [self._register_unique_auto(AI) for _ in range(number_of_ai)]  # AI Players

    def __plays_to_unicode_safe(self):
        """ if there are uni unsafe strings,"""
        json_piles = []
        for matchs in self.plays:
            json_pile = []
            for play in matchs:
                json_pile.append(play.unicode_safe())
            json_piles.append(json_pile)
        return json_piles

    def set_game_name(self, name):
        """ set game's name to given one (use this method after you instantiated super()"""
        self.game_name = name  # Override name

    def save_results(self, name) -> dict:
        """ save game's results to db as a Document """
        to_save = {
            "game": name,
            "players": [player.name for player in self.players],
            "winners": self.winners(),
            "plays": self.__plays_to_unicode_safe(),
        }
        if not self.__db:
            self.__game_log.info("Could not save. Game has been created with save = False")
            return to_save
        self.__db.save(to_save)

    def register(self, player: Union[Human, AI, str], token: str = None) -> Player:
        """ Registers players for the game """
        if not isinstance(player, (AI, Human, str)):
            raise ValueError(f"{player} is not a playable character")

        with self._lock:
            if isinstance(player, str):
                player = _validate_player_name(player)
            existing = self.get_player(player)
            if existing:
                if existing.is_human and existing.verify_token(token):
                    existing.set_game(self)
                    return existing
                raise PermissionError("Player already registered")

            disconnected = self.get_disconnected(player)
            if disconnected:
                if disconnected.is_human and disconnected.verify_token(token):
                    reconnected = self.reconnect_player(disconnected)
                    reconnected.set_game(self)
                    return reconnected
                raise PermissionError("Invalid reconnection token")

            spectator = self.get_spectator(player)
            if spectator:
                if spectator.is_human and spectator.verify_token(token):
                    if not self._run and len(self.players) < self.game_rules.max_players:
                        joined = self.join_game(spectator)
                        self.add_player_to_list(joined)
                        joined.set_game(self)
                        return joined
                    return spectator
                raise PermissionError("Player already registered as spectator")

            registered = self.register_new_player(player)
            if registered.is_human and self._host_name is None:
                self._host_name = registered.name
            registered.set_game(self)
            return registered

    def reconnect_player(self, player):
        """ Handles player reconnection to the game """
        self._logger.debug("Reconnecting %s", player)
        player = self.disconnected_players.pop(self.disconnected_players.index(player))
        self.players.append(player)
        return player

    def join_game(self, player):
        """ Handles player joining the game after it has started """
        self._logger.debug("Joining %s", player)
        player = self.spectators.pop(self.spectators.index(player))
        player.reset()
        return player

    def register_new_player(self, player):
        """ Handles registration of new players """
        self._logger.debug("Registering %s", player)
        player = Human(player) if isinstance(player, str) else player
        if player:
            if player.is_human:
                player.renew_token()
            self.add_player_to_list(player)
            self.__game_log.info("%s has registered for the game", player)

        return player

    def add_player_to_list(self, player):
        """ Adds player to either spectators or players list """
        if self._run or len(self.players) >= self.game_rules.max_players:
            self._logger.debug("Adding spectator %s", player)
            self.spectators.append(player) if player not in self.spectators else None
        else:
            self._logger.debug("Joining %s", player)
            self.players.append(player) if player not in self.players else None

    def unregister(self, player: Player or str) -> None:
        """ Every game needs to register players before they are able to play"""
        if not isinstance(player, (Human, str)):
            raise ValueError("Unclear player type Not Allowed.")
        with self._lock:
            for i, p in enumerate(self.players):
                if p == player:
                    removed = self.players.pop(i)
                    self.__game_log.info(f"{removed} left the game...")
                    if self._run:  # save player ONLY if game is running.
                        self.disconnected_players.append(removed)
                        self.__game_log.info("See you soon")
                    elif self._host_name == removed.name:
                        next_human = next((pl for pl in self.players if pl.is_human), None)
                        self._host_name = next_human.name if next_human else None
                    return
            for i, s in enumerate(self.spectators):
                if s == player:
                    removed = self.spectators.pop(i)
                    self.__game_log.info(f"Spectator {removed} left the game...")
                    return

    def winners(self) -> list[dict[str, Any]]:
        """ Generate winners ladder, appends losers starting from the last one"""
        if self._run:
            raise RuntimeWarning("Game still running, cannot display winners")
        self.__game_log.debug("\nwinners : %s\nLosers : %s", self._winners, self.losers)
        if self.losers:
            # Losers are to be added from the end. First loser is last 'winner'
            [self._winners.append(player_infos) for player_infos in self.losers[::-1]]
            self.losers = []  # Once over, erase loser queue for next calls

        rank_gen = [{"player": player_infos[0].name,
                     "rank": i + 1,
                     "round": player_infos[1],
                     "last_play": player_infos[2]
                     } for i, player_infos in enumerate(self._winners)]
        return rank_gen

    def _reset_winner(self):
        """ reset winners and losers queue """
        self._winners = []
        self.losers = []

    def show_winners(self):
        """ send every player game's ladder """
        self.send_all("".join(["#" * 15, "WINNERS", "#" * 15]))
        for winner in self.winners():
            self.send_all(winner)

    def set_win(self, player, win=True) -> bool:
        """
        ONLY IF : player hasn't won, and has no more cards:
        append [Player, Round, Last_Card] to winners/losers
        :param player: the player to check validity as a winner
        :param win: Set player status to winner (True) or looser (False)
        :return: True if player won/lost, False otherwise
        """
        if (len(player.hand) and win) or player.won:
            return False
        for test in self._winners:
            if test[0] == player:
                raise CheaterDetected(f"{player} already in the ladder.")
        if win:
            self.__game_log.info("%s won the place N°%d", player, len(self._winners) + 1)
            winner_data = [player, self._turn, player.last_played[0].unicode_safe()]
            self._winners.append(winner_data)
            player.set_win()
        else:
            self._set_lost(player, 'did not win')
        return True

    def _set_lost(self, player, reason=None) -> None:
        """ Set player status to winner and append [Player, Rank] to _rounds_winners"""
        if player.won:
            return
        self.__game_log.info("%s Lost the game.", player)
        if player.hand and not reason:
            last_played = player.hand[-1]
        elif player.last_played:
            last_played = player.last_played[-1]
        else:
            last_played = None
        reason and self.__game_log.info("Reason : %s", reason)
        self.losers.append([player, self._turn, last_played and last_played.unicode_safe()])
        player.set_win()  # It just means that a player cannot play anymore for current game

    # ###################### SERVER IMPLEMENTATIONS TO GAME  #######################

    @abstractmethod
    def _init_server(self, name):
        """ Children must implement their own routes """
        super()._init_server(name)

        # ALL ROUTES LISTED BELOW ARE HUMANS INTENDED !!!! ONLY !!!!
        @self.route(f"/{Connect.request['message']}/{Connect.REQUIRED}", methods=Connect.methods)
        def register(player) -> Response:
            """ route to register to a game server """
            self.__game_log.debug("Registering %s", player)
            try:
                registered: Human = self.register(player, request.headers.get("token"))
            except PermissionError:
                return make_response('Nope', 401, {'ConnectError': '"Could not register to the game"'})
            except ValueError as exc:
                return make_response(str(exc), 400, {'ConnectError': '"Invalid player name"'})
            if registered.is_human:
                registered.set_game(self)
                return make_response('OK', 200, {'Connected': '"Registered to the game"', 'token': registered.token})
            return make_response('Nope', 401, {'ConnectError': '"Could not register to the game"'})

        @self.route(f"/{Disconnect.request['message']}/{Disconnect.REQUIRED}", methods=Disconnect.methods)
        def unregister(player: str) -> Response:
            """ route to exit a game server """
            with self._lock:
                found: Human = self.get_player(player) or self.get_spectator(player)
                self.__game_log.debug("Disconnecting %s", player)
                if not found or not found.is_human:
                    return make_response('Nope', 401, {'ConnectError': '"Could not Disconnect from game"'})
                token = request.headers.get("token")
                if not token and request.data:
                    payload = request.get_json(silent=True)
                    if isinstance(payload, dict):
                        hdrs = payload.get("headers")
                        token = (hdrs.get("token") if isinstance(hdrs, dict) else None) or payload.get("token")
                if found.verify_token(token):
                    self.unregister(found)
                    return make_response('OK', 200, {'Disconnected': '"Disconnected from game"'})
                return make_response('Nope', 401, {'ConnectError': '"Could not Disconnect from game"'})

        @self.route(f"/{Update.request['message']}/{Update.REQUIRED}", methods=Update.methods)
        def update(player: str) -> Response:
            """
            Send back Game_Server status.
            Also, if player is given, and player's token is valid, send back player's state
            """
            with self._lock:
                json_response: dict = {"game": self.game_infos}
                status, player_json = self.get_player_infos(player, request.headers.get("token"))
                json_response["player"] = player_json
                self._logger.debug("Sending %d => %s", status, json_response)
                return make_response(json_response, status)

        @self.route(f"/{Start.request['message']}/{Start.REQUIRED}", methods=Start.methods)
        def start_from_player(player) -> Response:
            """ route to start a game on server """
            with self._lock:
                p: Human = self.get_player(player)
                self._logger.debug("Starting game from %s", player)
                token = request.headers.get("token")
                if not p or p.name != player or not p.is_human or not p.verify_token(token):
                    self._logger.warning("Player %s not allowed to start the game", player)
                    return make_response("Not allowed", 403)
                if self._run:
                    return make_response("Cannot start another game. Server busy.", 409)
                if not (self.game_rules.min_players <= len(self.players) <= self.game_rules.max_players):
                    return make_response("Invalid player count to start game.", 400)
                self.status = self.GAME_RUNNING
                self.__start_server_mode()  # True to override local_cli prompts
                return make_response("SERVER_RUNNING", 200)

        @self.route(f"/{GameUpdate.request['message']}/{GameUpdate.REQUIRED}", methods=GameUpdate.methods)
        def update_game(player: str) -> Response:
            """
            Update and Send back Game_Server status. Game must not be running
            Also, if player is given, and player's token is valid, send back player's state
            """
            with self._lock:
                if self._run or self.status == self.GAME_RUNNING:
                    return make_response("Game already running", 409)
                status, _ = self.get_player_infos(player, request.headers.get("token"))
                if status != 200:
                    return make_response("Not allowed", status)
                payload = request.get_json(silent=True)
                if not isinstance(payload, dict):
                    return make_response("Invalid JSON payload", 400)
                req_obj = payload.get("request")
                content = req_obj.get("content") if isinstance(req_obj, dict) else payload.get("content")
                if not isinstance(content, dict):
                    return make_response("Invalid rules payload", 400)
                try:
                    self._update_game_rules(content)
                except (ValueError, TypeError) as exc:
                    return make_response(str(exc), 400)
                return make_response("OK", 200)

    ########################################################################

    def _send_player(self, player, msg, method=None):
        assert player and msg

        if not player.is_human:
            return

        if self.status == self.OFFLINE:
            self._logger.info("offline.")
            return method and method(msg) or print(msg)

        if method is input:
            self._handle_input_message(player, msg, method)
        elif method is None:
            player.messages.append(msg)
        time.sleep(0.1)
        asyncio.sleep(0.1)

    def _handle_input_message(self, player: Human, msg, method):
        req = Question().request
        req.setdefault("question", msg)
        player.is_action_required = True
        player.messages.append(req)
        answer = None
        self.__game_log.warning("%s(%s)", method, msg)
        self._wait_player_action(player)
        self._logger.info("waiting for %s...\r", player)
        while answer is None and player in self.players:
            time.sleep(self.game_rules.tick_speed)
            if self._last_message_received:
                answer = self._last_message_received.get(player.plays)
        self.__game_log.warning("Done Waiting.")
        if player not in self.players:
            self.send_all(f"{player} Disconnected. Skipping turn.")
        return answer

    def _wait_player_action(self, player):
        """
        Waits for a player to take an action.
        :param player: the player to wait for
        :return: the player's plays
        """
        self.__game_log.info("awaiting %s to play", player)
        timeout = Message.TIMEOUT  # in seconds
        while player.is_action_required and timeout > 0 and player in self.players:
            asyncio.sleep(self.game_rules.tick_speed)
            time.sleep(self.game_rules.tick_speed)
            timeout -= self.game_rules.tick_speed
        return player.plays

    def send_all(self, msg):
        """
        Sends a message to all human players.
        :param msg: the message to send
        """
        if type(msg) is str:
            # if type of msg is str, wrap it in a dict before sending
            return self.send_all({'message': "Info", 'content': msg})

        if self.status == self.OFFLINE:  # if game is offline, print message
            return print(msg)

        # send message to every human player in the game
        for player in self.players:
            if player.is_human:
                self._send(player, msg)

    def to_json(self) -> dict:
        """
        Returns the game state as a JSON object.
        :return: the game state as a JSON object
        """
        return {
            "game": self.game_name,
            "running": self._run,
            "status": self.status,
            "host": self._host_name,
            "turn": self._turn,
            "players": [(p.name, len(p.hand)) for p in self.players],
            "spectators": [p.name for p in self.spectators],
            "disconnected": [[p.name, len(p.hand)] for p in self.disconnected_players],
            "winners": [[p.name, turn, [card and card]] for p, turn, card in self._winners],
            "losers": [[p.name, turn, [card and card]] for p, turn, card in self.losers],
            "plays": [[c.number for c in pile] for pile in self.plays],
        }

    @property
    def game_infos(self) -> dict:
        """
        Collects information on the game.
        :return: game_as_json
        """
        self._logger.debug("requested game info %s", self.to_json())
        return self.to_json()

    def get_player_infos(self, pname, token):
        """
        Collects information on a given player.
        :param pname: the name of the player to get information on
        :param token: the token to verify the player's identity
        :return: status_code, player_as_json
        """
        player = self.get_player(pname) or self.get_disconnected(pname) or self.get_spectator(pname)
        player_data = {}
        if not player or not player.is_human:
            code = 404
        elif not player.verify_token(token):
            code = 403
        else:
            code = 200
            player_data = player.to_json()
            self._logger.debug(player_data)
            player.messages = []  # messages has been sent, clear
        return code, player_data

    def __start_server_mode(self) -> None:
        """ Run Game as a Thread, allowing for server to be independent of game logics """
        self.__game_daemon = Thread(target=self.start, args=(True,), daemon=True, name='Game')
        self.__game_daemon.start()

    @staticmethod
    def get_player_from(player: Player or str, _from: list[Player]) -> Player:
        """ search player's name (token is already validated if required)
         in current players connected """
        for test in _from:
            if isinstance(test, Player) and test == player:
                return test

    def get_player(self, player: Player or str) -> Player:
        """ get player from players list """
        self._logger.debug(f"Searching for {player} in {self.players}...")
        return self.get_player_from(player, self.players)

    def get_disconnected(self, player: Player or str) -> Player and Human:
        """ Get player from disconnected list """
        self._logger.debug(f"Searching for {player} in {self.disconnected_players}...")
        return self.get_player_from(player, self.disconnected_players)

    def get_spectator(self, player: Player or str) -> Player and Human:
        """ Get player from observers list """
        self._logger.debug(f"Searching for {player} in {self.spectators}...")
        return self.get_player_from(player, self.spectators)

    @abstractmethod
    def _update_game_rules(self, param: GameRules | dict) -> None:
        """ Update game rules from json """
        self.game_rules.update(param)
