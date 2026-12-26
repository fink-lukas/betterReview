import { useEffect, useRef } from "react";
import type { PlyData } from "../types";
import { CLASS_BADGE_GLYPH, CLASS_META } from "../utils/chess";

interface MoveListProps {
  plies: PlyData[];
  currentPly: number;
  onSelectPly: (ply: number) => void;
}

export function MoveList({ plies, currentPly, onSelectPly }: MoveListProps) {
  const activeRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    activeRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [currentPly]);

  // Group plies[1..] into full-move pairs
  const rows: Array<{ moveNumber: number; white?: PlyData; black?: PlyData }> = [];
  for (let i = 1; i < plies.length; i++) {
    const p = plies[i];
    if (p.side === "white") {
      rows.push({ moveNumber: p.move_number, white: p });
    } else {
      const last = rows[rows.length - 1];
      if (last && last.moveNumber === p.move_number && !last.black) {
        last.black = p;
      } else {
        rows.push({ moveNumber: p.move_number, black: p });
      }
    }
  }

  const renderCell = (p?: PlyData) => {
    if (!p) return <div />;
    const isActive = p.ply === currentPly;
    const showBadge =
      p.classification &&
      !["good", "excellent"].includes(p.classification);
    const meta = p.classification ? CLASS_META[p.classification] : null;
    return (
      <button
        ref={isActive ? activeRef : null}
        className={`move-cell ${isActive ? "active" : ""}`}
        onClick={() => onSelectPly(p.ply)}
      >
        <span>{p.san}</span>
        {showBadge && meta && p.classification && (
          <span
            className="move-cls-mark"
            style={{ background: meta.color, color: meta.textColor }}
            title={meta.label}
          >
            {CLASS_BADGE_GLYPH[p.classification]}
          </span>
        )}
      </button>
    );
  };

  return (
    <div className="movelist-scroll">
      {rows.map((r) => (
        <div key={r.moveNumber} className="move-row">
          <span className="move-num num">{r.moveNumber}.</span>
          {renderCell(r.white)}
          {renderCell(r.black)}
        </div>
      ))}
    </div>
  );
}
