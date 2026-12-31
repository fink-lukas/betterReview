import { useEffect, useRef, useState } from "react";
import { Chess, type Square } from "chess.js";
import { Chessground } from "chessground";
import type { Api } from "chessground/api";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import type { Classification } from "../types";
import { CLASS_BADGE_GLYPH, CLASS_META, squareToPixelOffset } from "../utils/chess";
import { LICHESS_BOARD_MAP } from "../utils/themes";
import { PieceIcon } from "./PieceIcon";

type PromoPiece = "q" | "r" | "b" | "n";

const PROMO_PIECES: PromoPiece[] = ["q", "r", "b", "n"];
const PROMO_LABELS: Record<PromoPiece, string> = {
  q: "Queen",
  r: "Rook",
  b: "Bishop",
  n: "Knight",
};

interface ChessBoardProps {
  fen: string;
  size: number;
  orientation: "white" | "black";
  theme: string;
  lastMove?: [string, string] | null;
  check?: boolean;
  shapes?: DrawShape[];
  badge?: { square: string; classification: Classification } | null;
  interactive?: boolean;
  turnColor?: "white" | "black";
  movableDests?: Map<Key, Key[]>;
  onMove?: (from: string, to: string, promotion?: PromoPiece) => void;
}

export function ChessBoard({
  fen,
  size,
  orientation,
  theme,
  lastMove,
  check = false,
  shapes = [],
  badge = null,
  interactive = false,
  turnColor = "white",
  movableDests,
  onMove,
}: ChessBoardProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const apiRef = useRef<Api | null>(null);
  const onMoveRef = useRef(onMove);
  onMoveRef.current = onMove;
  const fenRef = useRef(fen);
  fenRef.current = fen;
  const lastAppliedFenRef = useRef<string>(fen);
  const lastAppliedOrientationRef = useRef<"white" | "black">(orientation);
  const lastAppliedMoveKeyRef = useRef<string>(lastMove ? `${lastMove[0]}-${lastMove[1]}` : "");

  const [pendingPromo, setPendingPromo] = useState<{
    from: string;
    to: string;
    color: "white" | "black";
  } | null>(null);

  useEffect(() => {
    setPendingPromo(null);
  }, [fen]);

  useEffect(() => {
    if (!pendingPromo) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setPendingPromo(null);
        apiRef.current?.set({
          fen,
          turnColor,
          lastMove: lastMove ? ([lastMove[0], lastMove[1]] as [Key, Key]) : undefined,
          movable: {
            free: false,
            color: interactive ? turnColor : undefined,
            dests: interactive ? movableDests : undefined,
          },
        });
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [pendingPromo, fen, turnColor, lastMove, interactive, movableDests]);

  useEffect(() => {
    if (!hostRef.current) return;
    const cg = Chessground(hostRef.current, {
      fen,
      orientation,
      coordinates: true,
      animation: { enabled: true, duration: 150 },
      movable: {
        free: false,
        color: interactive ? turnColor : undefined,
        dests: movableDests,
        events: {
          after: (orig, dest) => {
            try {
              const piece = new Chess(fenRef.current).get(orig as Square);
              if (piece?.type === "p" && (dest[1] === "8" || dest[1] === "1")) {
                setPendingPromo({
                  from: orig,
                  to: dest,
                  color: piece.color === "w" ? "white" : "black",
                });
                return;
              }
            } catch {
              // Fall through to standard move callback
            }
            onMoveRef.current?.(orig, dest);
          },
        },
      },
      draggable: {
        enabled: interactive,
        showGhost: true,
      },
      selectable: {
        enabled: interactive,
      },
      drawable: {
        enabled: true,
        visible: true,
        autoShapes: shapes,
      },
    });
    apiRef.current = cg;
    return () => {
      cg.destroy();
      apiRef.current = null;
    };
    // Mount Chessground once; updates go through api.set()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const cg = apiRef.current;
    if (!cg) return;
    const moveKey = lastMove ? `${lastMove[0]}-${lastMove[1]}` : "";
    const fenChanged = fen !== lastAppliedFenRef.current;
    const orientationChanged = orientation !== lastAppliedOrientationRef.current;
    const moveChanged = moveKey !== lastAppliedMoveKeyRef.current;

    const patch: Parameters<Api["set"]>[0] = {
      check: check ? turnColor : false,
      turnColor,
      movable: {
        free: false,
        color: interactive ? turnColor : undefined,
        dests: interactive ? movableDests : undefined,
      },
      draggable: { enabled: interactive, showGhost: true },
      selectable: { enabled: interactive },
    };

    if (fenChanged) {
      patch.fen = fen;
      lastAppliedFenRef.current = fen;
    }
    if (orientationChanged) {
      patch.orientation = orientation;
      lastAppliedOrientationRef.current = orientation;
    }
    if (fenChanged || moveChanged) {
      patch.lastMove = lastMove ? ([lastMove[0], lastMove[1]] as [Key, Key]) : undefined;
      lastAppliedMoveKeyRef.current = moveKey;
    }

    cg.set(patch);
  }, [fen, orientation, lastMove, check, interactive, turnColor, movableDests]);

  useEffect(() => {
    apiRef.current?.setAutoShapes(shapes);
  }, [shapes]);

  useEffect(() => {
    apiRef.current?.redrawAll();
  }, [size]);

  const cancelPromo = () => {
    setPendingPromo(null);
    apiRef.current?.set({
      fen,
      turnColor,
      lastMove: lastMove ? ([lastMove[0], lastMove[1]] as [Key, Key]) : undefined,
      movable: {
        free: false,
        color: interactive ? turnColor : undefined,
        dests: interactive ? movableDests : undefined,
      },
    });
  };

  const selectPromo = (piece: PromoPiece) => {
    if (!pendingPromo) return;
    const { from, to } = pendingPromo;
    setPendingPromo(null);
    onMoveRef.current?.(from, to, piece);
  };

  const badgePos = badge ? squareToPixelOffset(badge.square, orientation) : null;
  const badgeMeta = badge ? CLASS_META[badge.classification] : null;
  const promoRawPos = pendingPromo ? squareToPixelOffset(pendingPromo.to, orientation) : null;
  const promoLeftPct = promoRawPos ? Math.max(8, Math.min(72, promoRawPos.leftPct)) : 50;
  const promoTopPct = promoRawPos ? Math.max(8, Math.min(72, promoRawPos.topPct)) : 50;

  const themeClass = LICHESS_BOARD_MAP[theme] ? "theme-lichess" : `theme-${theme}`;

  return (
    <div
      className={`board-wrap ${themeClass}`}
      style={{ width: size, height: size }}
    >
      <div ref={hostRef} style={{ width: size, height: size }} />
      {badge && badgePos && badgeMeta && (
        <div
          key={`${badge.square}-${badge.classification}-${fen}`}
          className="square-badge"
          style={{
            left: `${badgePos.leftPct}%`,
            top: `${badgePos.topPct}%`,
            background: badgeMeta.color,
            color: badgeMeta.textColor,
          }}
          title={badgeMeta.label}
        >
          {CLASS_BADGE_GLYPH[badge.classification]}
        </div>
      )}
      {pendingPromo && (
        <>
          <div
            onClick={cancelPromo}
            style={{
              position: "absolute",
              inset: 0,
              zIndex: 30,
              background: "transparent",
            }}
          />
          <div
            role="dialog"
            aria-label="Choose promotion piece"
            style={{
              position: "absolute",
              left: `${promoLeftPct}%`,
              top: `${promoTopPct}%`,
              zIndex: 31,
              display: "flex",
              gap: 4,
              padding: 4,
              background: "#272522",
              border: "1px solid #4a4640",
              borderRadius: 4,
            }}
          >
            {PROMO_PIECES.map((p) => (
              <button
                key={p}
                type="button"
                title={`Promote to ${PROMO_LABELS[p]}`}
                aria-label={`Promote to ${PROMO_LABELS[p]}`}
                onClick={() => selectPromo(p)}
                style={{
                  width: 34,
                  height: 34,
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  background: "#312e2a",
                  border: "1px solid #4a4640",
                  borderRadius: 3,
                  color: pendingPromo.color === "white" ? "#ecebe8" : "#9e9b95",
                  cursor: "pointer",
                  padding: 0,
                }}
              >
                <PieceIcon piece={p} size={22} />
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
