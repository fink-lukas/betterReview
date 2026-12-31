import type { Classification } from "../types";

export interface ClassMeta {
  label: string;
  symbol: string;
  color: string;
  textColor: string;
}

export const CLASS_META: Record<Classification, ClassMeta> = {
  brilliant: { label: "Brilliant", symbol: "!!", color: "#1baca6", textColor: "#ffffff" },
  great: { label: "Great", symbol: "!", color: "#5c8bb0", textColor: "#ffffff" },
  best: { label: "Best", symbol: "★", color: "#81b64c", textColor: "#ffffff" },
  excellent: { label: "Excellent", symbol: "👍", color: "#96bc4b", textColor: "#1a1a1a" },
  good: { label: "Good", symbol: "✓", color: "#7f9468", textColor: "#ffffff" },
  book: { label: "Book", symbol: "📖", color: "#a88865", textColor: "#ffffff" },
  inaccuracy: { label: "Inaccuracy", symbol: "?!", color: "#f7c631", textColor: "#1a1a1a" },
  miss: { label: "Miss", symbol: "✕", color: "#ff7769", textColor: "#ffffff" },
  mistake: { label: "Mistake", symbol: "?", color: "#e58f2a", textColor: "#ffffff" },
  blunder: { label: "Blunder", symbol: "??", color: "#ca3431", textColor: "#ffffff" },
};

// Crisp short ASCII glyphs for small board badges and move list marks (no emojis)
export const CLASS_BADGE_GLYPH: Record<Classification, string> = {
  brilliant: "!!",
  great: "!",
  best: "★",
  excellent: "✓",
  good: "·",
  book: "B",
  inaccuracy: "?!",
  miss: "×",
  mistake: "?",
  blunder: "??",
};

export const CLASS_ORDER: Classification[] = [
  "brilliant",
  "great",
  "best",
  "excellent",
  "good",
  "book",
  "inaccuracy",
  "miss",
  "mistake",
  "blunder",
];

export function formatEval(evalCp: number | null | undefined, mateIn: number | null | undefined): string {
  if (mateIn !== null && mateIn !== undefined) {
    if (mateIn === 0) return "#";
    return `${mateIn > 0 ? "+" : "-"}M${Math.abs(mateIn)}`;
  }
  if (evalCp === null || evalCp === undefined) return "0.0";
  const pawns = evalCp / 100;
  if (Math.abs(pawns) < 0.05) return "0.0";
  return `${pawns > 0 ? "+" : ""}${pawns.toFixed(1)}`;
}

export function formatClock(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "";
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) {
    return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function formatNps(nps: number | undefined): string {
  if (!nps || nps <= 0) return "—";
  if (nps >= 1_000_000) return `${(nps / 1_000_000).toFixed(1)} MN/s`;
  if (nps >= 1_000) return `${Math.round(nps / 1_000)} kN/s`;
  return `${nps} N/s`;
}

export function isWhiteWinning(
  evalCp: number | null | undefined,
  mateIn: number | null | undefined
): boolean {
  if (mateIn !== null && mateIn !== undefined) {
    if (mateIn > 0) return true;
    if (mateIn < 0) return false;
    return (evalCp ?? 0) >= 0;
  }
  return (evalCp ?? 0) >= 0;
}

export function evalToBarPct(evalCp: number | null, mateIn: number | null): number {
  if (mateIn !== null && mateIn !== undefined) {
    if (mateIn > 0) return 96;
    if (mateIn < 0) return 4;
    return (evalCp ?? 0) >= 0 ? 96 : 4;
  }
  if (evalCp === null || evalCp === undefined) return 50;
  // Smooth sigmoid centered at 50% matching human intuition
  const clamped = Math.max(-1200, Math.min(1200, evalCp));
  const pct = 50 + 50 * (2 / (1 + Math.exp(-0.0038 * clamped)) - 1);
  return Math.max(4, Math.min(96, pct));
}

export function uciToPair(uci: string | null | undefined): [string, string] | null {
  if (!uci || uci.length < 4) return null;
  return [uci.slice(0, 2), uci.slice(2, 4)];
}

export function squareToPixelOffset(
  square: string,
  orientation: "white" | "black"
): { leftPct: number; topPct: number } {
  const file = square.charCodeAt(0) - 97; // a=0..h=7
  const rank = parseInt(square[1], 10) - 1; // 1=0..8=7
  const col = orientation === "white" ? file : 7 - file;
  const row = orientation === "white" ? 7 - rank : rank;
  return {
    leftPct: (col + 1) * 12.5,
    topPct: row * 12.5,
  };
}

export interface CapturedInfo {
  whiteCaptured: string[];
  blackCaptured: string[];
  diff: number; // positive = white up material
}

const START_COUNTS: Record<string, number> = { p: 8, n: 2, b: 2, r: 2, q: 1 };
const MAT_VALUE: Record<string, number> = { p: 1, n: 3, b: 3, r: 5, q: 9 };
const ORDER = ["q", "r", "b", "n", "p"];

export function computeCapturedFromFen(fen: string): CapturedInfo {
  const boardPart = fen.split(" ")[0] || "";
  const wCounts: Record<string, number> = { p: 0, n: 0, b: 0, r: 0, q: 0 };
  const bCounts: Record<string, number> = { p: 0, n: 0, b: 0, r: 0, q: 0 };
  for (const ch of boardPart) {
    const low = ch.toLowerCase();
    if (!(low in START_COUNTS)) continue;
    if (ch === ch.toUpperCase()) wCounts[low] += 1;
    else bCounts[low] += 1;
  }
  const whiteCaptured: string[] = []; // black pieces missing (captured by white)
  const blackCaptured: string[] = []; // white pieces missing (captured by black)
  let whiteMat = 0;
  let blackMat = 0;
  for (const p of ORDER) {
    whiteMat += wCounts[p] * MAT_VALUE[p];
    blackMat += bCounts[p] * MAT_VALUE[p];
    const missB = Math.max(0, START_COUNTS[p] - bCounts[p]);
    const missW = Math.max(0, START_COUNTS[p] - wCounts[p]);
    for (let i = 0; i < missB; i++) whiteCaptured.push(p);
    for (let i = 0; i < missW; i++) blackCaptured.push(p);
  }
  return { whiteCaptured, blackCaptured, diff: whiteMat - blackMat };
}

export const PIECE_UNICODE: Record<string, string> = {
  q: "♛",
  r: "♜",
  b: "♝",
  n: "♞",
  p: "♟",
};
