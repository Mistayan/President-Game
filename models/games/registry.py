# -*- coding: utf-8 -*-
"""Pluggable card-game variant registry and strict rule-schema validation."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Type

from models.games.card_games.card_game import CardGame
from models.games.card_games.variances.president.president_game import PresidentGame
from rules import CardGameRules, PresidentRules


@dataclass(frozen=True)
class RuleFieldSpec:
    """Metadata describing a configurable rule field for APIs and dynamic UIs."""

    key: str
    field_type: str  # "boolean" | "integer"
    label: str
    description: str
    default: Any
    minimum: int | None = None
    maximum: int | None = None

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "key": self.key,
            "type": self.field_type,
            "label": self.label,
            "description": self.description,
            "default": self.default,
        }
        if self.minimum is not None:
            data["min"] = self.minimum
        if self.maximum is not None:
            data["max"] = self.maximum
        return data


@dataclass(frozen=True)
class GameVariantSpec:
    """Describes a playable game variant registered in the server catalog."""

    id: str
    name: str
    subtitle: str
    description: str
    game_class: Type[CardGame]
    rules_class: Type[CardGameRules]
    min_players: int
    max_players: int
    default_ai: int
    supports_ranks: bool
    supports_exchanges: bool
    supports_revolution: bool
    theme: str
    rules_schema: List[RuleFieldSpec] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "subtitle": self.subtitle,
            "description": self.description,
            "minPlayers": self.min_players,
            "maxPlayers": self.max_players,
            "defaultAi": self.default_ai,
            "supportsRanks": self.supports_ranks,
            "supportsExchanges": self.supports_exchanges,
            "supportsRevolution": self.supports_revolution,
            "theme": self.theme,
            "deckSpec": {
                "suits": {name: symbol for symbol, name in CardGameRules.COLORS.items()},
                "redSuits": ["Heart", "Square"],
                "defaultOrder": list(CardGameRules.VALUES),
            },
            "rulesSchema": [spec.to_json() for spec in self.rules_schema],
        }


_COMMON_CARD_GAME_RULES: List[RuleFieldSpec] = [
    RuleFieldSpec(
        key="queen_of_heart_start_first_game",
        field_type="boolean",
        label="Dame de Coeur commence",
        description="Le joueur possédant la Dame de Coeur entame la première manche.",
        default=True,
    ),
    RuleFieldSpec(
        key="finish_with_best_card_loose",
        field_type="boolean",
        label="Finir sur la carte la plus forte fait perdre",
        description="Vider sa main sur la plus forte carte (2, ou 3 en Révolution) classe dernier.",
        default=True,
    ),
    RuleFieldSpec(
        key="playing_best_card_end_round",
        field_type="boolean",
        label="La plus forte carte clôt le pli",
        description="Poser la carte maximale remporte immédiatement le pli en cours.",
        default=True,
    ),
    RuleFieldSpec(
        key="wait_next_round_if_folded",
        field_type="boolean",
        label="Passer exclut du pli en cours",
        description="Si activé, un joueur qui passe attend le prochain pli pour rejouer.",
        default=True,
    ),
    RuleFieldSpec(
        key="loser_can_play_his_hand",
        field_type="boolean",
        label="Le dernier joueur termine sa main",
        description="Autorise le dernier joueur encore en lice à vider sa main seul.",
        default=False,
    ),
    RuleFieldSpec(
        key="turn_timeout_sec",
        field_type="integer",
        label="Délai par tour (secondes)",
        description="Temps maximal avant résolution automatique par le serveur.",
        default=45,
        minimum=10,
        maximum=300,
    ),
]

_PRESIDENT_EXTRA_RULES: List[RuleFieldSpec] = [
    RuleFieldSpec(
        key="use_revolution",
        field_type="boolean",
        label="Révolution (carré)",
        description="Poser 4 cartes identiques inverse la hiérarchie des valeurs.",
        default=True,
    ),
    RuleFieldSpec(
        key="new_game_reset_revolution",
        field_type="boolean",
        label="Réinitialiser la Révolution",
        description="Remet l'ordre normal des cartes au début de la manche suivante.",
        default=True,
    ),
    RuleFieldSpec(
        key="use_ta_gueule",
        field_type="boolean",
        label="Règle Ta-Gueule",
        description="Égaliser exactement le coup précédent fait sauter le tour du joueur suivant.",
        default=False,
    ),
]


GAME_REGISTRY: Dict[str, GameVariantSpec] = {
    "president": GameVariantSpec(
        id="president",
        name="Président",
        subtitle="Hiérarchie, Révolution & Échanges",
        description=(
            "Défaussez votre main en posant des combinaisons égales ou plus fortes. "
            "Devenez Président pour dominer la manche suivante ou déclenchez une Révolution."
        ),
        game_class=PresidentGame,
        rules_class=PresidentRules,
        min_players=PresidentRules.min_players,
        max_players=PresidentRules.max_players,
        default_ai=3,
        supports_ranks=True,
        supports_exchanges=True,
        supports_revolution=True,
        theme="president",
        rules_schema=_COMMON_CARD_GAME_RULES + _PRESIDENT_EXTRA_RULES,
    ),
    "card_game": GameVariantSpec(
        id="card_game",
        name="Jeu de Cartes Classique",
        subtitle="Défausse générique & Plis ouverts",
        description=(
            "Mode générique du moteur CardGame : jouez de 2 à 12 joueurs, "
            "configurez librement les règles de pli et servez de socle à de futures variantes."
        ),
        game_class=CardGame,
        rules_class=CardGameRules,
        min_players=2,
        max_players=12,
        default_ai=3,
        supports_ranks=False,
        supports_exchanges=False,
        supports_revolution=False,
        theme="classic",
        rules_schema=_COMMON_CARD_GAME_RULES,
    ),
}


def get_variant_spec(game_type: str) -> GameVariantSpec:
    """Look up a registered game variant or raise ValueError."""
    if not isinstance(game_type, str) or game_type not in GAME_REGISTRY:
        raise ValueError(f"Unsupported gameType: {game_type!r}")
    return GAME_REGISTRY[game_type]


def serialize_catalog() -> list[dict[str, Any]]:
    """Return all registered game variants for UI/lobby consumption."""
    return [spec.to_json() for spec in GAME_REGISTRY.values()]


def validate_rules_payload(
    game_type: str,
    payload: Any,
    target_rules: CardGameRules,
) -> dict[str, Any]:
    """Strictly validate and apply a partial rules dict against the variant schema."""
    spec = get_variant_spec(game_type)
    if not isinstance(payload, dict):
        raise ValueError("rules must be an object")

    schema_map = {field_spec.key: field_spec for field_spec in spec.rules_schema}
    sanitized: dict[str, Any] = {}
    for key, val in payload.items():
        if key not in schema_map:
            raise ValueError(f"Unknown or unsupported rule field: {key}")
        field_spec = schema_map[key]
        if field_spec.field_type == "boolean":
            if not isinstance(val, bool):
                raise ValueError(f"{key} must be a boolean")
        elif field_spec.field_type == "integer":
            if isinstance(val, bool) or not isinstance(val, int):
                raise ValueError(f"{key} must be an integer")
            if field_spec.minimum is not None and val < field_spec.minimum:
                raise ValueError(f"{key} must be >= {field_spec.minimum}")
            if field_spec.maximum is not None and val > field_spec.maximum:
                raise ValueError(f"{key} must be <= {field_spec.maximum}")
        sanitized[key] = val

    target_rules.update(sanitized)
    return sanitized
