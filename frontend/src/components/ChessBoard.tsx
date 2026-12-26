import { useEffect, useRef } from "react";
import { Chessground } from "chessground";
import type { Api } from "chessground/api";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import type { Classification } from "../types";
import { CLASS_BADGE_GLYPH, CLASS_META, squareToPixelOffset } from "../utils/chess";

interface ChessBoardProps {
  fen: string;
  size: number;
  orientation: "white" | "black";
  theme: "green" | "walnut" | "slate";
  lastMove?: [string, string] | null;
  check?: boolean;
  shapes?: DrawShape[];
  badge?: { square: string; classification: Classification } | null;
  interactive?: boolean;
  turnColor?: "white" | "black";
  movableDests?: Map<Key, Key[]>;
  onMove?: (from: string, to: string) => void;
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
    cg.set({
      fen,
      orientation,
      lastMove: lastMove ? ([lastMove[0], lastMove[1]] as [Key, Key]) : undefined,
      check: check ? turnColor : false,
      turnColor,
      movable: {
        free: false,
        color: interactive ? turnColor : undefined,
        dests: interactive ? movableDests : undefined,
      },
      draggable: { enabled: interactive, showGhost: true },
      selectable: { enabled: interactive },
      drawable: { autoShapes: shapes },
    });
  }, [fen, orientation, lastMove, check, interactive, turnColor, movableDests, shapes]);

  useEffect(() => {
    apiRef.current?.redrawAll();
  }, [size]);

  const badgePos = badge ? squareToPixelOffset(badge.square, orientation) : null;
  const badgeMeta = badge ? CLASS_META[badge.classification] : null;

  return (
    <div
      className={`board-wrap theme-${theme}`}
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
    </div>
  );
}
