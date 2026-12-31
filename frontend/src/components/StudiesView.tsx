import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Chess, type Square } from "chess.js";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import { Check, Lightbulb, RotateCcw, Undo2 } from "lucide-react";
import { api } from "../api";
import type {
  EndgameStudyCard,
  OpeningStudyCard,
  Settings,
  StudiesResponse,
  TablebaseResult,
  TacticStudyCard,
} from "../types";
import { formatEval, uciToPair } from "../utils/chess";
import { playErrorSound, playMoveSound, playSuccessSound } from "../utils/sound";
import { ChessBoard } from "./ChessBoard";

interface StudiesViewProps {
  settings: Settings;
  refreshToken: number;
  initialTab?: "opening" | "endgame" | "tactic";
  onOpenGame: (gameId: string, initialPly?: number) => void;
  onToast: (msg: string, isError?: boolean) => void;
}

function getLegalDests(fen: string): { dests: Map<Key, Key[]>; turn: "white" | "black"; inCheck: boolean } {
  const ch = new Chess(fen);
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
}

function formatDueBadge(isDue: boolean, intervalDays: number): string {
  if (isDue) return "Due";
  if (intervalDays < 1) return `${Math.round(intervalDays * 24)}h`;
  return `${Math.round(intervalDays)}d`;
}

export function StudiesView({
  settings,
  refreshToken,
  initialTab = "opening",
  onOpenGame,
  onToast,
}: StudiesViewProps) {
  const [subTab, setSubTab] = useState<"opening" | "endgame" | "tactic">(initialTab);
  const [player, setPlayer] = useState("");
  const [envFilter, setEnvFilter] = useState("all");
  const [dueOnly, setDueOnly] = useState(false);
  const [egFilter, setEgFilter] = useState("all");
  const [data, setData] = useState<StudiesResponse | null>(null);
  const [loading, setLoading] = useState(true);

  const [selectedOpening, setSelectedOpening] = useState<OpeningStudyCard | null>(null);
  const [selectedEndgame, setSelectedEndgame] = useState<EndgameStudyCard | null>(null);
  const [selectedTactic, setSelectedTactic] = useState<TacticStudyCard | null>(null);

  const boardPaneRef = useRef<HTMLDivElement | null>(null);
  const [boardSize, setBoardSize] = useState(480);

  useEffect(() => {
    const el = boardPaneRef.current;
    if (!el) return;
    const measure = () => {
      const w = el.clientWidth - 48;
      const h = el.clientHeight - 165;
      setBoardSize(Math.max(300, Math.min(620, Math.floor(Math.min(w, h)))));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    setSubTab(initialTab);
  }, [initialTab]);

  const loadStudies = useCallback(() => {
    setLoading(true);
    api
      .getStudies({
        player: player || undefined,
        environment: envFilter,
        due_only: dueOnly,
      })
      .then((res) => {
        setData(res);
        setSelectedOpening((prev) => prev || res.opening_studies[0] || null);
        setSelectedEndgame((prev) => prev || res.endgame_studies[0] || null);
        setSelectedTactic((prev) => prev || res.tactic_drills[0] || null);
      })
      .catch((err) => onToast((err as Error).message, true))
      .finally(() => setLoading(false));
  }, [player, envFilter, dueOnly, onToast]);

  useEffect(() => {
    loadStudies();
  }, [loadStudies, refreshToken]);

  const openingList = data?.opening_studies || [];
  const endgameList = useMemo(() => {
    const raw = data?.endgame_studies || [];
    if (egFilter === "all") return raw;
    return raw.filter((e) => e.endgame_type === egFilter);
  }, [data, egFilter]);
  const tacticList = data?.tactic_drills || [];

  const endgameCategories = useMemo(() => {
    const map = new Map<string, string>();
    for (const e of data?.endgame_studies || []) {
      map.set(e.endgame_type, e.endgame_label);
    }
    return Array.from(map.entries());
  }, [data]);

  // ── Opening Multi-Move Drill State ──────────────────────────────────────────
  const [opStepIdx, setOpStepIdx] = useState(0);
  const [opFen, setOpFen] = useState("");
  const [opLastMove, setOpLastMove] = useState<[string, string] | null>(null);
  const [opStatus, setOpStatus] = useState<"idle" | "checking" | "solved" | "wrong">("idle");
  const [opFeedback, setOpFeedback] = useState("");
  const [opHint, setOpHint] = useState<string | null>(null);
  const [opMistakes, setOpMistakes] = useState(0);
  const opTimerRef = useRef<number | null>(null);

  useEffect(() => {
    if (!selectedOpening) return;
    setOpStepIdx(0);
    setOpFen(selectedOpening.fen_before);
    setOpLastMove(null);
    setOpStatus("idle");
    setOpFeedback("");
    setOpHint(null);
    setOpMistakes(0);
    return () => {
      if (opTimerRef.current !== null) window.clearTimeout(opTimerRef.current);
    };
  }, [selectedOpening]);

  const handleOpeningMove = async (from: string, to: string, promo?: "q" | "r" | "b" | "n") => {
    if (!selectedOpening) return;
    const step = selectedOpening.training_line[opStepIdx];
    const ch = new Chess(opFen);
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
    const prevFen = opFen;
    setOpFen(ch.fen());
    setOpLastMove([mv.from, mv.to]);
    setOpStatus("checking");
    setOpFeedback(`Checking ${mv.san} with Stockfish...`);

    try {
      const res = await api.checkOpeningMove({
        fen: prevFen,
        user_uci: uci,
        expected_uci: step?.uci,
      });
      if (res.verdict === "best" || res.verdict === "excellent" || res.win_drop <= 2.5) {
        playSuccessSound(settings.sound_enabled);
        setOpHint(null);
        const oppStep = selectedOpening.training_line[opStepIdx + 1];
        const nextUserStep = selectedOpening.training_line[opStepIdx + 2];
        if (oppStep && oppStep.role === "opponent" && nextUserStep && uci === step?.uci) {
          setOpFeedback(`Good: ${mv.san}. Opponent plays ${oppStep.san}...`);
          opTimerRef.current = window.setTimeout(() => {
            setOpFen(oppStep.fen_after);
            setOpLastMove(uciToPair(oppStep.uci));
            setOpStepIdx(opStepIdx + 2);
            setOpStatus("idle");
            playMoveSound({ san: oppStep.san, enabled: settings.sound_enabled });
          }, 520);
        } else {
          setOpStatus("solved");
          setOpFeedback(`Line complete! ${mv.san} nails the key idea.`);
          const outcome = opHint ? "fail" : opMistakes === 0 ? "clean" : "retry";
          await api.recordStudyReview({
            game_id: selectedOpening.game_id,
            ply: selectedOpening.ply,
            outcome,
            card_type: "opening",
            position_key: selectedOpening.position_key,
          });
          loadStudies();
        }
      } else {
        setOpMistakes((m) => m + 1);
        setOpStatus("wrong");
        setOpFeedback(`${mv.san} drops ${res.win_drop.toFixed(1)}%. Try another move.`);
        playErrorSound(settings.sound_enabled);
        opTimerRef.current = window.setTimeout(() => {
          setOpFen(prevFen);
          setOpLastMove(null);
          setOpStatus("idle");
        }, 700);
      }
    } catch (err) {
      setOpFen(prevFen);
      setOpLastMove(null);
      setOpStatus("idle");
      setOpFeedback(`Engine check failed: ${(err as Error).message}`);
      onToast((err as Error).message, true);
    }
  };

  // ── Endgame Play-Out State ──────────────────────────────────────────────────
  const [egHistory, setEgHistory] = useState<Array<{ fen: string; lastMove: [string, string] | null; san: string }>>([]);
  const [egEval, setEgEval] = useState<{ cp: number | null; mate: number | null }>({ cp: null, mate: null });
  const [egTablebase, setEgTablebase] = useState<TablebaseResult | null>(null);
  const [egStatus, setEgStatus] = useState<"idle" | "checking" | "complete" | "mistake">("idle");
  const [egFeedback, setEgFeedback] = useState("");
  const [egHint, setEgHint] = useState<string | null>(null);
  const [egUsedHint, setEgUsedHint] = useState(false);
  const [egHintLoading, setEgHintLoading] = useState(false);
  const [egDifficulty, setEgDifficulty] = useState<"club" | "strong" | "max">("strong");
  const [egUserMoves, setEgUserMoves] = useState(0);
  const [egMistakes, setEgMistakes] = useState(0);

  useEffect(() => {
    if (!selectedEndgame) return;
    setEgHistory([{ fen: selectedEndgame.fen_before, lastMove: null, san: "Start" }]);
    setEgEval({ cp: null, mate: null });
    setEgTablebase(null);
    setEgStatus("idle");
    setEgFeedback(
      selectedEndgame.objective === "convert"
        ? "Goal: Convert this winning endgame cleanly."
        : "Goal: Hold the draw / best defense."
    );
    setEgHint(null);
    setEgUsedHint(false);
    setEgHintLoading(false);
    setEgUserMoves(0);
    setEgMistakes(0);
  }, [selectedEndgame]);

  const egCur = egHistory[egHistory.length - 1];

  const handleEndgameHint = async () => {
    if (!egCur || egHintLoading) return;
    setEgHintLoading(true);
    setEgUsedHint(true);
    try {
      const res = await api.endgameHint(egCur.fen);
      if (res.best_uci) {
        setEgHint(res.best_uci);
        setEgFeedback(`Hint (${res.source}): consider ${res.best_san || res.best_uci}.`);
      } else {
        onToast("No hint available for this position.", true);
      }
    } catch (err) {
      onToast((err as Error).message, true);
    } finally {
      setEgHintLoading(false);
    }
  };

  const handleEndgameMove = async (from: string, to: string, promo?: "q" | "r" | "b" | "n") => {
    if (!selectedEndgame || !egCur) return;
    const ch = new Chess(egCur.fen);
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
    setEgStatus("checking");
    setEgFeedback(`Evaluating ${mv.san}...`);
    const prevHist = egHistory;
    setEgHistory([...prevHist, { fen: ch.fen(), lastMove: [mv.from, mv.to], san: mv.san }]);

    try {
      const res = await api.endgameStep({
        fen: egCur.fen,
        user_uci: uci,
        objective: selectedEndgame.objective,
        difficulty: egDifficulty,
        moves_played: egUserMoves,
      });
      setEgEval({ cp: res.eval_cp, mate: res.mate_in });
      setEgTablebase(res.tablebase);

      if (res.verdict === "mistake") {
        setEgMistakes((m) => m + 1);
        setEgStatus("mistake");
        setEgFeedback(res.reason);
        setEgHint(res.best_uci);
        playErrorSound(settings.sound_enabled);
        window.setTimeout(() => {
          setEgHistory(prevHist);
          setEgStatus("idle");
        }, 850);
        return;
      }

      playMoveSound({ san: res.user_san, enabled: settings.sound_enabled });
      setEgHint(null);
      setEgUserMoves((c) => c + 1);

      if (res.study_complete || res.game_over) {
        setEgStatus("complete");
        setEgFeedback(res.reason);
        playSuccessSound(settings.sound_enabled);
        await api.recordStudyReview({
          game_id: selectedEndgame.game_id,
          ply: selectedEndgame.ply,
          outcome: egMistakes === 0 && !egUsedHint ? "clean" : "retry",
          card_type: "endgame",
        });
        loadStudies();
        return;
      }

      if (res.fen_after_reply && res.reply_uci && res.reply_san) {
        setEgHistory([
          ...prevHist,
          { fen: res.fen_after_user, lastMove: [mv.from, mv.to], san: res.user_san },
          { fen: res.fen_after_reply, lastMove: uciToPair(res.reply_uci), san: res.reply_san },
        ]);
        setEgStatus("idle");
        setEgFeedback(res.reason);
        playMoveSound({ san: res.reply_san, enabled: settings.sound_enabled });
      } else {
        setEgStatus("idle");
        setEgFeedback(res.reason || "Move accepted.");
      }
    } catch (err) {
      setEgHistory(prevHist);
      setEgStatus("idle");
      setEgFeedback((err as Error).message);
    }
  };

  // ── Tactical Blunder Drill State ────────────────────────────────────────────
  const [tacFen, setTacFen] = useState("");
  const [tacLastMove, setTacLastMove] = useState<[string, string] | null>(null);
  const [tacStatus, setTacStatus] = useState<"idle" | "checking" | "solved" | "wrong">("idle");
  const [tacFeedback, setTacFeedback] = useState("");
  const [tacShowSol, setTacShowSol] = useState(false);
  const [tacMistakes, setTacMistakes] = useState(0);

  useEffect(() => {
    if (!selectedTactic) return;
    setTacFen(selectedTactic.fen_before);
    setTacLastMove(null);
    setTacStatus("idle");
    setTacFeedback("");
    setTacShowSol(false);
    setTacMistakes(0);
  }, [selectedTactic]);

  const handleTacticMove = async (from: string, to: string, promo?: "q" | "r" | "b" | "n") => {
    if (!selectedTactic) return;
    const ch = new Chess(selectedTactic.fen_before);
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
    setTacFen(ch.fen());
    setTacLastMove([mv.from, mv.to]);

    if (uci === selectedTactic.best_uci) {
      setTacStatus("solved");
      setTacFeedback(`Solved! ${mv.san} is best.`);
      playSuccessSound(settings.sound_enabled);
      await api.recordStudyReview({
        game_id: selectedTactic.game_id,
        ply: selectedTactic.ply,
        outcome: tacShowSol ? "fail" : tacMistakes === 0 ? "clean" : "retry",
        card_type: "tactic",
      });
      loadStudies();
      return;
    }
    setTacStatus("checking");
    setTacFeedback(`Checking ${mv.san} with Stockfish...`);
    try {
      const res = await api.evaluateMove(selectedTactic.fen_before, uci, 16);
      if (res.verdict === "best" || res.verdict === "excellent") {
        setTacStatus("solved");
        setTacFeedback(`Solved! ${res.san} keeps the advantage (-${res.win_drop.toFixed(1)}%).`);
        playSuccessSound(settings.sound_enabled);
        await api.recordStudyReview({
          game_id: selectedTactic.game_id,
          ply: selectedTactic.ply,
          outcome: tacShowSol ? "fail" : tacMistakes === 0 ? "clean" : "retry",
          card_type: "tactic",
        });
        loadStudies();
      } else {
        setTacMistakes((m) => m + 1);
        setTacStatus("wrong");
        setTacFeedback(`${res.san} drops ${res.win_drop.toFixed(1)}%. Try again.`);
        playErrorSound(settings.sound_enabled);
        window.setTimeout(() => {
          setTacFen(selectedTactic.fen_before);
          setTacLastMove(null);
          setTacStatus("idle");
        }, 700);
      }
    } catch (err) {
      setTacFen(selectedTactic.fen_before);
      setTacLastMove(null);
      setTacStatus("idle");
      setTacFeedback(`Engine check failed: ${(err as Error).message}`);
      onToast((err as Error).message, true);
    }
  };

  const opLegal = useMemo(() => (opFen ? getLegalDests(opFen) : null), [opFen]);
  const opShapes = useMemo<DrawShape[]>(() => {
    if (!opHint) return [];
    const p = uciToPair(opHint);
    return p ? [{ orig: p[0] as Key, dest: p[1] as Key, brush: "green" }] : [];
  }, [opHint]);

  const egLegal = useMemo(() => (egCur ? getLegalDests(egCur.fen) : null), [egCur]);
  const egShapes = useMemo<DrawShape[]>(() => {
    if (!egHint) return [];
    const p = uciToPair(egHint);
    return p ? [{ orig: p[0] as Key, dest: p[1] as Key, brush: "green" }] : [];
  }, [egHint]);

  const tacLegal = useMemo(() => (selectedTactic ? getLegalDests(selectedTactic.fen_before) : null), [selectedTactic]);
  const tacShapes = useMemo<DrawShape[]>(() => {
    if (!tacShowSol || !selectedTactic) return [];
    const p = uciToPair(selectedTactic.best_uci);
    return p ? [{ orig: p[0] as Key, dest: p[1] as Key, brush: "green" }] : [];
  }, [tacShowSol, selectedTactic]);

  const summary = data?.summary;

  return (
    <div className="studies-layout">
      {/* Compact Top Control Bar */}
      <div
        style={{
          padding: "8px 14px",
          borderBottom: "1px solid var(--border)",
          background: "#21201d",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
          flexWrap: "wrap",
        }}
      >
        <div className="tab-strip" style={{ borderBottom: "none" }}>
          <button className={subTab === "opening" ? "active" : ""} style={{ padding: "5px 12px" }} onClick={() => setSubTab("opening")}>
            Opening Studies ({openingList.length})
          </button>
          <button className={subTab === "endgame" ? "active" : ""} style={{ padding: "5px 12px" }} onClick={() => setSubTab("endgame")}>
            Endgame Studies ({endgameList.length})
          </button>
          <button className={subTab === "tactic" ? "active" : ""} style={{ padding: "5px 12px" }} onClick={() => setSubTab("tactic")}>
            Tactical Blunders ({tacticList.length})
          </button>
        </div>

        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", fontSize: 12 }}>
          <span className="status-pill busy num">{summary?.due ?? 0} due</span>
          <span className="status-pill done num">{summary?.solved ?? 0} / {summary?.total ?? 0} solved ({(summary?.mastery_pct ?? 0).toFixed(0)}%)</span>
          <input
            className="input"
            style={{ width: 135, padding: "4px 7px" }}
            placeholder={settings.my_usernames[0] ? settings.my_usernames[0] : "Player"}
            value={player}
            onChange={(e) => setPlayer(e.target.value)}
          />
          <select className="select" style={{ padding: "4px 7px" }} value={envFilter} onChange={(e) => setEnvFilter(e.target.value)}>
            <option value="all">Online + OTB</option>
            <option value="online">Online</option>
            <option value="otb">OTB</option>
          </select>
          <label style={{ display: "flex", alignItems: "center", gap: 5, cursor: "pointer" }}>
            <input type="checkbox" checked={dueOnly} onChange={(e) => setDueOnly(e.target.checked)} />
            Due only
          </label>
        </div>
      </div>

      {/* Pinned Board (Left) + Independently Scrollable List (Right) */}
      <div className="studies-split">
        <div className="studies-board-pane" ref={boardPaneRef}>
          {loading && !data && (
            <div style={{ color: "var(--text-muted)" }}>Loading studies...</div>
          )}

          {subTab === "opening" && selectedOpening && opLegal && (
            <div style={{ width: boardSize, display: "flex", flexDirection: "column", gap: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
                <strong>{selectedOpening.eco} · {selectedOpening.opening_name}</strong>
                <span className="num" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                  {selectedOpening.side === "white" ? "White" : "Black"} to move
                </span>
              </div>
              <ChessBoard
                fen={opFen || selectedOpening.fen_before}
                size={boardSize}
                orientation={selectedOpening.side}
                theme={settings.board_theme}
                lastMove={opLastMove}
                check={opLegal.inCheck}
                shapes={opShapes}
                interactive={opStatus === "idle"}
                turnColor={opLegal.turn}
                movableDests={opLegal.dests}
                onMove={handleOpeningMove}
              />
              <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>{selectedOpening.context}</div>
              {opFeedback && <div className={`retry-banner ${opStatus === "wrong" ? "warn" : ""}`}>{opFeedback}</div>}
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {opStatus !== "solved" && (
                  <button
                    className="btn btn-sm"
                    onClick={() => setOpHint(selectedOpening.training_line[opStepIdx]?.uci || selectedOpening.best_uci)}
                  >
                    <Lightbulb size={13} /> Hint
                  </button>
                )}
                <button
                  className="btn btn-sm"
                  onClick={() => {
                    setOpStepIdx(0); setOpFen(selectedOpening.fen_before); setOpLastMove(null);
                    setOpStatus("idle"); setOpHint(null); setOpFeedback("");
                  }}
                >
                  <RotateCcw size={13} /> Restart
                </button>
                <button className="btn btn-sm btn-ghost" onClick={() => onOpenGame(selectedOpening.game_id, selectedOpening.ply)}>
                  Open Game
                </button>
              </div>
            </div>
          )}

          {subTab === "endgame" && selectedEndgame && egCur && egLegal && (
            <div style={{ width: boardSize, display: "flex", flexDirection: "column", gap: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <span className={`status-pill ${selectedEndgame.objective === "convert" ? "done" : "busy"}`}>
                  Goal: {selectedEndgame.objective === "convert" ? "Convert Winning Endgame" : "Hold the Draw"}
                </span>
                <span className="num" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                  {selectedEndgame.endgame_label} · {selectedEndgame.side === "white" ? "White" : "Black"}
                </span>
              </div>
              <ChessBoard
                fen={egCur.fen}
                size={boardSize}
                orientation={selectedEndgame.side}
                theme={settings.board_theme}
                lastMove={egCur.lastMove}
                check={egLegal.inCheck}
                shapes={egShapes}
                interactive={egStatus === "idle"}
                turnColor={egLegal.turn}
                movableDests={egLegal.dests}
                onMove={handleEndgameMove}
              />
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, color: "var(--text-muted)" }} className="num">
                <span>Moves played: {egUserMoves} · Eval: {formatEval(egEval.cp, egEval.mate)}</span>
                {egTablebase?.available && (
                  <span className="status-pill done">TB ({egTablebase.source}): {egTablebase.category}</span>
                )}
              </div>
              {egFeedback && <div className={`retry-banner ${egStatus === "mistake" ? "warn" : ""}`}>{egFeedback}</div>}
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                <select className="select" style={{ padding: "4px 6px" }} value={egDifficulty} onChange={(e) => setEgDifficulty(e.target.value as "club" | "strong" | "max")}>
                  <option value="club">Club (d10)</option>
                  <option value="strong">Strong (d14)</option>
                  <option value="max">Max (d18)</option>
                </select>
                <button className="btn btn-sm" disabled={egHintLoading} onClick={handleEndgameHint}>
                  <Lightbulb size={13} /> {egHintLoading ? "Thinking..." : "Hint"}
                </button>
                <button
                  className="btn btn-sm"
                  disabled={egHistory.length <= 1}
                  onClick={() => {
                    if (egHistory.length <= 1) return;
                    setEgHistory((h) => h.slice(0, Math.max(1, h.length - 2)));
                    setEgUserMoves((c) => Math.max(0, c - 1));
                    setEgHint(null);
                    setEgStatus("idle");
                  }}
                >
                  <Undo2 size={13} /> Undo
                </button>
                <button
                  className="btn btn-sm"
                  onClick={() => {
                    setEgHistory([{ fen: selectedEndgame.fen_before, lastMove: null, san: "Start" }]);
                    setEgUserMoves(0);
                    setEgMistakes(0);
                    setEgUsedHint(false);
                    setEgStatus("idle");
                    setEgHint(null);
                  }}
                >
                  <RotateCcw size={13} /> Restart
                </button>
                <button
                  className="btn btn-sm btn-primary"
                  onClick={async () => {
                    await api.recordStudyReview({
                      game_id: selectedEndgame.game_id,
                      ply: selectedEndgame.ply,
                      outcome:
                        egMistakes === 0 && !egUsedHint && egUserMoves > 0
                          ? "clean"
                          : egUserMoves > 0
                            ? "retry"
                            : "fail",
                      card_type: "endgame",
                    });
                    onToast("Endgame study recorded.");
                    loadStudies();
                  }}
                >
                  <Check size={13} /> Finish
                </button>
              </div>
            </div>
          )}

          {subTab === "tactic" && selectedTactic && tacLegal && (
            <div style={{ width: boardSize, display: "flex", flexDirection: "column", gap: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
                <strong>{selectedTactic.side === "white" ? "White" : "Black"} to move</strong>
                <span className="num" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                  vs {selectedTactic.opponent} · {selectedTactic.date}
                </span>
              </div>
              <ChessBoard
                fen={tacFen || selectedTactic.fen_before}
                size={boardSize}
                orientation={selectedTactic.side}
                theme={settings.board_theme}
                lastMove={tacLastMove}
                check={tacLegal.inCheck}
                shapes={tacShapes}
                interactive={tacStatus !== "solved" && tacStatus !== "checking"}
                turnColor={tacLegal.turn}
                movableDests={tacLegal.dests}
                onMove={handleTacticMove}
              />
              <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
                {selectedTactic.opening_name} — you played <strong>{selectedTactic.played_san}</strong> (-{selectedTactic.win_drop.toFixed(1)}%).
              </div>
              {tacFeedback && <div className={`retry-banner ${tacStatus === "wrong" ? "warn" : ""}`}>{tacFeedback}</div>}
              <div style={{ display: "flex", gap: 6 }}>
                {tacStatus !== "solved" && (
                  <button className="btn btn-sm" onClick={() => setTacShowSol(true)}>
                    Show Solution ({selectedTactic.best_san})
                  </button>
                )}
                <button className="btn btn-sm btn-ghost" onClick={() => onOpenGame(selectedTactic.game_id, selectedTactic.ply)}>
                  Open Game
                </button>
              </div>
            </div>
          )}

          {((subTab === "opening" && !selectedOpening) ||
            (subTab === "endgame" && !selectedEndgame) ||
            (subTab === "tactic" && !selectedTactic)) &&
            !loading && (
              <div style={{ color: "var(--text-dim)", textAlign: "center" }}>
                No study cards match this filter yet. Analyze more games to generate custom drills.
              </div>
            )}
        </div>

        {/* Right Scrollable Study Card Queue */}
        <aside className="studies-list-pane">
          {subTab === "endgame" && endgameCategories.length > 0 && (
            <div style={{ padding: "8px 10px", borderBottom: "1px solid var(--border)", display: "flex", gap: 4, flexWrap: "wrap", background: "#22201d" }}>
              <button className={`btn btn-sm ${egFilter === "all" ? "btn-primary" : ""}`} onClick={() => setEgFilter("all")}>All</button>
              {endgameCategories.map(([k, label]) => (
                <button key={k} className={`btn btn-sm ${egFilter === k ? "btn-primary" : ""}`} onClick={() => setEgFilter(k)}>
                  {label}
                </button>
              ))}
            </div>
          )}

          <div className="studies-list-scroll">
            {subTab === "opening" && (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Opening</th>
                    <th>Played</th>
                    <th style={{ textAlign: "right" }}>Impact</th>
                    <th>Due</th>
                  </tr>
                </thead>
                <tbody>
                  {openingList.map((s) => (
                    <tr
                      key={s.position_key}
                      style={{ cursor: "pointer", background: selectedOpening?.position_key === s.position_key ? "#312e2a" : undefined }}
                      onClick={() => setSelectedOpening(s)}
                    >
                      <td>
                        <div style={{ fontWeight: 600 }}>{s.eco} {s.opening_name}</div>
                        <div className="num" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                          Move {s.move_number}{s.side === "white" ? "." : "..."} · {s.occurrences}x · -{s.avg_win_drop.toFixed(1)}%
                        </div>
                      </td>
                      <td style={{ color: "#e58f2a", fontWeight: 700 }}>{s.common_mistake_san}</td>
                      <td className="num" style={{ textAlign: "right", fontWeight: 700 }}>{s.impact_score.toFixed(0)}</td>
                      <td><span className={`status-pill num ${s.solved && !s.is_due ? "done" : ""}`}>{formatDueBadge(s.is_due, s.interval_days)}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {subTab === "endgame" && (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Endgame</th>
                    <th>Goal</th>
                    <th>Played</th>
                    <th>Due</th>
                  </tr>
                </thead>
                <tbody>
                  {endgameList.map((e) => (
                    <tr
                      key={`${e.game_id}-${e.ply}`}
                      style={{ cursor: "pointer", background: selectedEndgame?.game_id === e.game_id && selectedEndgame?.ply === e.ply ? "#312e2a" : undefined }}
                      onClick={() => setSelectedEndgame(e)}
                    >
                      <td>
                        <div style={{ fontWeight: 600 }}>{e.endgame_label}</div>
                        <div className="num" style={{ fontSize: 11, color: "var(--text-dim)" }}>vs {e.opponent} · -{e.win_drop.toFixed(1)}%</div>
                      </td>
                      <td><span className={`status-pill ${e.objective === "convert" ? "done" : "busy"}`}>{e.objective === "convert" ? "Convert" : "Defend"}</span></td>
                      <td style={{ color: "#ca3431", fontWeight: 700 }}>{e.played_san}</td>
                      <td><span className={`status-pill num ${e.solved && !e.is_due ? "done" : ""}`}>{formatDueBadge(e.is_due, e.interval_days)}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {subTab === "tactic" && (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Position</th>
                    <th>Played</th>
                    <th style={{ textAlign: "right" }}>Drop</th>
                    <th>Due</th>
                  </tr>
                </thead>
                <tbody>
                  {tacticList.map((t) => (
                    <tr
                      key={`${t.game_id}-${t.ply}`}
                      style={{ cursor: "pointer", background: selectedTactic?.game_id === t.game_id && selectedTactic?.ply === t.ply ? "#312e2a" : undefined }}
                      onClick={() => setSelectedTactic(t)}
                    >
                      <td>
                        <div style={{ fontWeight: 600 }}>Move {t.move_number}{t.side === "white" ? "." : "..."} · {t.opening_name}</div>
                        <div className="num" style={{ fontSize: 11, color: "var(--text-dim)" }}>vs {t.opponent} · {t.date}</div>
                      </td>
                      <td style={{ color: "#ca3431", fontWeight: 700 }}>{t.played_san}</td>
                      <td className="num" style={{ textAlign: "right" }}>-{t.win_drop.toFixed(1)}%</td>
                      <td><span className={`status-pill num ${t.solved && !t.is_due ? "done" : ""}`}>{formatDueBadge(t.is_due, t.interval_days)}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
