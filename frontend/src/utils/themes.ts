export interface BoardOption {
  id: string;
  label: string;
  file?: string;
}

export const BUILTIN_BOARDS: BoardOption[] = [
  { id: "green", label: "Tournament Green (Flat)" },
  { id: "walnut", label: "Walnut (Flat)" },
  { id: "slate", label: "Slate (Flat)" },
  { id: "custom", label: "Custom Colors" },
];

export const LICHESS_BOARDS: BoardOption[] = [
  { id: "blue", label: "Lichess Blue", file: "blue.png" },
  { id: "blue2", label: "Lichess Blue 2", file: "blue2.jpg" },
  { id: "blue3", label: "Lichess Blue 3", file: "blue3.jpg" },
  { id: "blue-marble", label: "Lichess Blue Marble", file: "blue-marble.jpg" },
  { id: "brown", label: "Lichess Brown", file: "brown.png" },
  { id: "canvas2", label: "Lichess Canvas", file: "canvas2.jpg" },
  { id: "green-plastic", label: "Lichess Green Plastic", file: "green-plastic.png" },
  { id: "lichess-green", label: "Lichess Green", file: "green.png" },
  { id: "grey", label: "Lichess Grey", file: "grey.jpg" },
  { id: "horsey", label: "Lichess Horsey", file: "horsey.jpg" },
  { id: "ic", label: "Lichess IC", file: "ic.png" },
  { id: "leather", label: "Lichess Leather", file: "leather.jpg" },
  { id: "maple", label: "Lichess Maple", file: "maple.jpg" },
  { id: "maple2", label: "Lichess Maple 2", file: "maple2.jpg" },
  { id: "marble", label: "Lichess Marble", file: "marble.jpg" },
  { id: "metal", label: "Lichess Metal", file: "metal.jpg" },
  { id: "ncf-board", label: "Lichess NCF", file: "ncf-board.png" },
  { id: "olive", label: "Lichess Olive", file: "olive.jpg" },
  { id: "pink-pyramid", label: "Lichess Pink Pyramid", file: "pink-pyramid.png" },
  { id: "purple", label: "Lichess Purple", file: "purple.png" },
  { id: "purple-diag", label: "Lichess Purple Diag", file: "purple-diag.png" },
  { id: "wood", label: "Lichess Wood", file: "wood.jpg" },
  { id: "wood2", label: "Lichess Wood 2", file: "wood2.jpg" },
  { id: "wood3", label: "Lichess Wood 3", file: "wood3.jpg" },
  { id: "wood4", label: "Lichess Wood 4", file: "wood4.jpg" },
];

export const LICHESS_BOARD_MAP: Record<string, string> = Object.fromEntries(
  LICHESS_BOARDS.map((b) => [b.id, b.file!])
);

export const PIECE_CODES = [
  "wP", "wB", "wN", "wR", "wQ", "wK",
  "bP", "bB", "bN", "bR", "bQ", "bK",
] as const;

export const LICHESS_PIECE_SETS: string[] = [
  "cburnett",
  "alpha",
  "anarcandy",
  "caliente",
  "california",
  "cardinal",
  "celtic",
  "chess7",
  "chessboart",
  "chessnut",
  "companion",
  "cooke",
  "disguised",
  "dubrovny",
  "fantasy",
  "firi",
  "fresca",
  "gioco",
  "governor",
  "horsey",
  "icpieces",
  "kiwen-suwi",
  "kosal",
  "leipzig",
  "letter",
  "maestro",
  "merida",
  "minimal-warmth",
  "monarchy",
  "mono",
  "mpchess",
  "papercut",
  "pirouetti",
  "pixel",
  "reillycraig",
  "rhosgfx",
  "riohacha",
  "shahi-ivory-brown",
  "shapes",
  "spatial",
  "staunty",
  "tatiana",
  "totoy",
  "xkcd",
];

export function formatPieceSetLabel(id: string): string {
  return id
    .split("-")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}
