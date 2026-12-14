/**
 * Generic card descriptor helper decoupling visual rendering from server payload structure.
 */

export const DEFAULT_DECK_SPEC = Object.freeze({
  suits: Object.freeze({
    Heart: "♥",
    Square: "♦",
    Spade: "♠",
    Clover: "♣",
  }),
  redSuits: Object.freeze(["Heart", "Square"]),
  defaultOrder: Object.freeze([
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    "10",
    "J",
    "Q",
    "K",
    "A",
    "2",
  ]),
});

const FRENCH_SUIT_LABELS = Object.freeze({
  Heart: "Cœur",
  Square: "Carreau",
  Spade: "Pique",
  Clover: "Trèfle",
});

/**
 * Parse a server card object `{ id, rank, suit, symbol }` or string `"rank,Suit"` into a normalized descriptor.
 * @param {object|string} rawCard
 * @param {object} [deckSpec]
 * @returns {object}
 */
export function describeCard(rawCard, deckSpec = DEFAULT_DECK_SPEC) {
  const spec = deckSpec || DEFAULT_DECK_SPEC;
  const suitsMap = spec.suits || DEFAULT_DECK_SPEC.suits;
  const redSuits = spec.redSuits || DEFAULT_DECK_SPEC.redSuits;

  let id = "";
  let rank = "";
  let suit = "";
  let symbol = "";

  if (typeof rawCard === "string") {
    id = rawCard;
    const parts = rawCard.split(",");
    rank = (parts[0] || "").trim();
    suit = (parts[1] || "").trim();
    symbol = suitsMap[suit] || suit;
  } else if (rawCard && typeof rawCard === "object") {
    rank = String(rawCard.rank ?? "");
    suit = String(rawCard.suit ?? "");
    id = String(rawCard.id || (rank && suit ? `${rank},${suit}` : ""));
    symbol = String(rawCard.symbol || suitsMap[suit] || suit);
  }

  const isRed = redSuits.includes(suit);
  const suitFr = FRENCH_SUIT_LABELS[suit] || suit;

  return {
    id,
    rank,
    suit,
    symbol,
    isRed,
    colorClass: isRed ? "red" : "black",
    displayLabel: `${rank}${symbol}`,
    ariaLabel: `${rank} de ${suitFr}`,
  };
}
