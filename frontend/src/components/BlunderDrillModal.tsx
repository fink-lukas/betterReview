import { useEffect, useMemo, useRef, useState } from "react";
import { Chess, type Square } from "chess.js";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import { ChevronRight, RotateCcw, X } from "lucide-react";
import { api } from "../api";
import type { BlunderDrill, Settings } from "../types";
import { uciToPair } from "../utils/chess";
import { playErrorSound, playSuccessSound } from "../utils/sound";
import { ChessBoard } from "./ChessBoard";

interface BlunderDrillModalProps {
  drills: BlunderDrill[];
  startIndex: number;
  settings: Settings;
  onClose: () => void;
}

export function BlunderDrillModal({
  drills,
  startIndex,
  settings,
  onClose,
}: BlunderDrillModalProps) {
  const [idx, setIdx] = useState(startIndex);
  const [status, setStatus] = useState<"idle" | "checking" | "solved" | "wrong">("idle");
  const [feedback, setFeedback] = useState("");
  const [showSolution, setShowSolution] = useState(false);

  const drill = drills[idx];
  const [displayFen, setDisplayFen] = useState(drill.fen_before);
  const [lastMove, setLastMove] = useState<[string, string] | null>(null);
  const resetTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setDisplayFen(drill.fen_before);
    setLastMove(null);
    return () => {
      if (resetTimerRef.current !== null) {
        window.clearTimeout(resetTimerRef.current);
        resetTimerRef.current = null;
      }
    };
  }, [drill.game_id, drill.ply, drill.fen_before]);

  const legalInfo = useMemo(() => {
    const ch = new Chess(drill.fen_before);
    const dests = new Map<Key, Key[]>();
    for (const m of ch.moves({ verbose: true })) {
      const from = m.from as Key;
      const to = m.to as Key;
      const arr = dests.get(from) || [];
      if (!arr.includes(to)) arr.push(to);
      dests.set(from, arr);
    }
    return {
      dests,
      turn: (ch.turn() === "w" ? "white" : "black") as "white" | "black",
      inCheck: ch.inCheck(),
    };
  }, [drill.fen_before]);

  const shapes = useMemo<DrawShape[]>(() => {
    if (!showSolution) return [];
    const pair = uciToPair(drill.best_uci);
    return pair ? [{ orig: pair[0] as Key, dest: pair[1] as Key, brush: "green" }] : [];
  }, [showSolution, drill.best_uci]);

  const resetToStart = () => {
    if (resetTimerRef.current !== null) {
      window.clearTimeout(resetTimerRef.current);
      resetTimerRef.current = null;
    }
    setDisplayFen(drill.fen_before);
    setLastMove(null);
    setStatus("idle");
  };

  const handleMove = async (from: string, to: string, promo?: "q" | "r" | "b" | "n") => {
    if (resetTimerRef.current !== null) {
      window.clearTimeout(resetTimerRef.current);
      resetTimerRef.current = null;
    }
    const ch = new Chess(drill.fen_before);
    const piece = ch.get(from as Square);
    const promotion =
      promo || (piece?.type === "p" && (to[1] === "8" || to[1] === "1") ? "q" : undefined);
    let mv;
    try {
      mv = ch.move({ from, to, promotion });
    } catch {
      return;
    }
    if (!mv) return;
    const uci = `${mv.from}${mv.to}${mv.promotion || ""}`;

    // Keep the played piece on its destination square immediately (no snap-back)
    setDisplayFen(ch.fen());
    setLastMove([mv.from, mv.to]);

    if (uci === drill.best_uci) {
      setStatus("solved");
      setFeedback(`Solved! ${mv.san} is Stockfish's best move.`);
      playSuccessSound(settings.sound_enabled);
      await api.recordPuzzleAttempt(drill.game_id, drill.ply, true);
      return;
    }

    setStatus("checking");
    setFeedback(`Checking ${mv.san}...`);
    try {
      const res = await api.evaluateMove(drill.fen_before, uci, 16);
      if (res.verdict === "best" || res.verdict === "excellent") {
        setStatus("solved");
        setFeedback(`Solved! ${res.san} keeps the advantage (-${res.win_drop.toFixed(1)}%).`);
        playSuccessSound(settings.sound_enabled);
        await api.recordPuzzleAttempt(drill.game_id, drill.ply, true);
      } else {
        setStatus("wrong");
        setFeedback(`${res.san} drops ${res.win_drop.toFixed(1)}% win chances. Try again.`);
        playErrorSound(settings.sound_enabled);
        await api.recordPuzzleAttempt(drill.game_id, drill.ply, false);
        resetTimerRef.current = window.setTimeout(() => {
          setDisplayFen(drill.fen_before);
          setLastMove(null);
          resetTimerRef.current = null;
        }, 700);
      }
    } catch (err) {
      setStatus("wrong");
      setFeedback((err as Error).message);
      resetTimerRef.current = window.setTimeout(() => {
        setDisplayFen(drill.fen_before);
        setLastMove(null);
        resetTimerRef.current = null;
      }, 700);
    }
  };

  const goNext = () => {
    if (resetTimerRef.current !== null) {
      window.clearTimeout(resetTimerRef.current);
      resetTimerRef.current = null;
    }
    setIdx((i) => (i + 1) % drills.length);
    setStatus("idle");
    setFeedback("");
    setShowSolution(false);
  };

  const boardInCheck = useMemo(() => {
    try {
      return new Chess(displayFen).inCheck();
    } catch {
      return legalInfo.inCheck;
    }
  }, [displayFen, legalInfo.inCheck]);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal wide" role="dialog" aria-modal="true" aria-label="Blunder Drill" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title num">
            Blunder Drill {idx + 1} / {drills.length}
          </div>
          <button className="icon-btn" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          <div className="drill-grid">
            <ChessBoard
              fen={displayFen}
              size={400}
              orientation={drill.side}
              theme={settings.board_theme}
              lastMove={lastMove}
              check={boardInCheck}
              shapes={shapes}
              interactive={status !== "solved" && status !== "checking"}
              turnColor={legalInfo.turn}
              movableDests={legalInfo.dests}
              onMove={handleMove}
            />

            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div>
                <div className="section-label">Context</div>
                <div style={{ fontWeight: 700, fontSize: 15 }}>
                  {drill.side === "white" ? "White" : "Black"} to move
                </div>
                <div style={{ color: "var(--text-muted)", fontSize: 12.5, marginTop: 2 }}>
                  In your game vs <strong>{drill.opponent}</strong> ({drill.opening_name}), you played{" "}
                  <strong>{drill.played_san}</strong> on move {drill.move_number}, dropping{" "}
                  <span className="num">{drill.win_drop.toFixed(1)}%</span> win chances.
                </div>
              </div>

              {feedback && (
                <div className={`retry-banner ${status === "wrong" ? "warn" : ""}`}>
                  {feedback}
                </div>
              )}

              {showSolution && (
                <div className="retry-banner">
                  Best move: <strong>{drill.best_san}</strong> — {drill.comment}
                </div>
              )}

              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 4 }}>
                {status === "wrong" && (
                  <button className="btn" onClick={resetToStart}>
                    <RotateCcw size={13} />
                    Try Again
                  </button>
                )}
                {status !== "solved" && (
                  <button className="btn" onClick={() => setShowSolution(true)}>
                    Show Solution
                  </button>
                )}
                <button className="btn btn-primary" onClick={goNext}>
                  Next Drill
                  <ChevronRight size={14} />
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
