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
      .then((res) => setData(res))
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

  const handleOpeningMove = async (from: string, to: string) => {
    if (!selectedOpening) return;
    const step = selectedOpening.training_line[opStepIdx];
    const ch = new Chess(opFen);
    const piece = ch.get(from as Square);
    const promotion = piece?.type === "p" && (to[1] === "8" || to[1] === "1") ? "q" : undefined;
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

    try {
      const res = await api.checkOpeningMove({
        fen: prevFen,
        user_uci: uci,
        expected_uci: step?.uci,
      });
      if (res.verdict === "best" || res.verdict === "excellent" || res.win_drop <= 2.5) {
        playSuccessSound(settings.sound_enabled);
        setOpHint(null);
        // Auto-play opponent response if training line continues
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
      setOpStatus("wrong");
      setOpFeedback((err as Error).message);
      setOpFen(prevFen);
    }
  };

  // ── Endgame Play-Out State ──────────────────────────────────────────────────
  const [egHistory, setEgHistory] = useState<Array<{ fen: string; lastMove: [string, string] | null; san: string }>>([]);
  const [egEval, setEgEval] = useState<{ cp: number | null; mate: number | null }>({ cp: null, mate: null });
  const [egTablebase, setEgTablebase] = useState<TablebaseResult | null>(null);
  const [egStatus, setEgStatus] = useState<"idle" | "checking" | "complete" | "mistake">("idle");
  const [egFeedback, setEgFeedback] = useState("");
  const [egHint, setEgHint] = useState<string | null>(null);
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
    setEgUserMoves(0);
    setEgMistakes(0);
  }, [selectedEndgame]);

  const egCur = egHistory[egHistory.length - 1];

  const handleEndgameMove = async (from: string, to: string) => {
    if (!selectedEndgame || !egCur) return;
    const ch = new Chess(egCur.fen);
    const piece = ch.get(from as Square);
    const promotion = piece?.type === "p" && (to[1] === "8" || to[1] === "1") ? "q" : undefined;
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
      const nextCount = egUserMoves + 1;
      setEgUserMoves(nextCount);

      if (res.study_complete || res.game_over) {
        setEgStatus("complete");
        setEgFeedback(res.reason);
        playSuccessSound(settings.sound_enabled);
        await api.recordStudyReview({
          game_id: selectedEndgame.game_id,
          ply: selectedEndgame.ply,
          outcome: egMistakes === 0 ? "clean" : "retry",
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

  const handleTacticMove = async (from: string, to: string) => {
    if (!selectedTactic) return;
    const ch = new Chess(selectedTactic.fen_before);
    const piece = ch.get(from as Square);
    const promotion = piece?.type === "p" && (to[1] === "8" || to[1] === "1") ? "q" : undefined;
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
      setTacStatus("wrong");
      setTacFeedback((err as Error).message);
    }
  };

  // Memoized legal dests & shapes for whichever board is active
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
    <div className="page-scroll">
      <div className="page-inner">
        {/* Header Summary Strip */}
        <div className="metric-strip" style={{ gridTemplateColumns: "repeat(3, 1fr)" }}>
          <div className="metric-tile">
            <span className="metric-label">Due for Review</span>
            <span className="metric-value num">{summary?.due ?? 0}</span>
            <span className="metric-sub num">of {summary?.total ?? 0} study cards</span>
          </div>
          <div className="metric-tile">
            <span className="metric-label">Solved</span>
            <span className="metric-value num">{summary?.solved ?? 0}</span>
            <span className="metric-sub">SM-2 spaced repetition</span>
          </div>
          <div className="metric-tile">
            <span className="metric-label">Mastery</span>
            <span className="metric-value num">{(summary?.mastery_pct ?? 0).toFixed(0)}%</span>
            <span className="metric-sub">Opening · Endgame · Tactics</span>
          </div>
        </div>

        {/* Sub-tabs & Filters */}
        <div className="toolbar-row">
          <div className="tab-strip" style={{ borderBottom: "none" }}>
            <button className={subTab === "opening" ? "active" : ""} onClick={() => setSubTab("opening")}>
              Opening Studies ({openingList.length})
            </button>
            <button className={subTab === "endgame" ? "active" : ""} onClick={() => setSubTab("endgame")}>
              Endgame Studies ({endgameList.length})
            </button>
            <button className={subTab === "tactic" ? "active" : ""} onClick={() => setSubTab("tactic")}>
              Tactical Blunders ({tacticList.length})
            </button>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <input
              className="input"
              style={{ width: 150, padding: "5px 8px" }}
              placeholder={settings.my_usernames[0] ? `Default: ${settings.my_usernames[0]}` : "Player name"}
              value={player}
              onChange={(e) => setPlayer(e.target.value)}
            />
            <select className="select" style={{ padding: "5px 8px" }} value={envFilter} onChange={(e) => setEnvFilter(e.target.value)}>
              <option value="all">Online + OTB</option>
              <option value="online">Online only</option>
              <option value="otb">OTB only</option>
            </select>
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
              <input type="checkbox" checked={dueOnly} onChange={(e) => setDueOnly(e.target.checked)} />
              Due only
            </label>
          </div>
        </div>

        {loading && !data && (
          <div style={{ color: "var(--text-muted)", padding: 24, textAlign: "center" }}>Loading studies...</div>
        )}

        {/* 1. OPENING STUDIES */}
        {subTab === "opening" && (
          <div className="two-col-grid" style={{ gridTemplateColumns: selectedOpening ? "440px 1fr" : "1fr" }}>
            {selectedOpening && opLegal && (
              <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong>{selectedOpening.eco} · {selectedOpening.opening_name}</strong>
                  <button className="btn btn-sm btn-ghost" onClick={() => setSelectedOpening(null)}>Close</button>
                </div>
                <ChessBoard
                  fen={opFen || selectedOpening.fen_before}
                  size={400}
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
                {opFeedback && (
                  <div className={`retry-banner ${opStatus === "wrong" ? "warn" : ""}`}>{opFeedback}</div>
                )}
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {opStatus !== "solved" && (
                    <button
                      className="btn btn-sm"
                      onClick={() => {
                        const target = selectedOpening.training_line[opStepIdx]?.uci || selectedOpening.best_uci;
                        setOpHint(target);
                      }}
                    >
                      <Lightbulb size={13} />
                      Hint
                    </button>
                  )}
                  <button
                    className="btn btn-sm"
                    onClick={() => {
                      setOpStepIdx(0);
                      setOpFen(selectedOpening.fen_before);
                      setOpLastMove(null);
                      setOpStatus("idle");
                      setOpHint(null);
                      setOpFeedback("");
                    }}
                  >
                    <RotateCcw size={13} />
                    Restart
                  </button>
                  <button className="btn btn-sm btn-ghost" onClick={() => onOpenGame(selectedOpening.game_id, selectedOpening.ply)}>
                    Open Game
                  </button>
                </div>
              </div>
            )}

            <div className="card" style={{ padding: 0, overflow: "hidden" }}>
              {openingList.length === 0 ? (
                <div style={{ color: "var(--text-dim)", padding: 24, textAlign: "center" }}>
                  No recurring opening mistakes found. Analyze more games to generate custom opening drills.
                </div>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Opening</th>
                      <th>Mistake</th>
                      <th>Impact</th>
                      <th>Status</th>
                      <th style={{ textAlign: "right", width: 90 }}>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {openingList.map((s) => (
                      <tr key={s.position_key} style={{ background: selectedOpening?.position_key === s.position_key ? "#312e2a" : undefined }}>
                        <td>
                          <div style={{ fontWeight: 600 }}>
                            <span style={{ color: "var(--text-dim)", marginRight: 5 }}>{s.eco}</span>
                            {s.opening_name}
                          </div>
                          <div className="num" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                            Move {s.move_number}{s.side === "white" ? "." : "..."} · {s.occurrences}x · -{s.avg_win_drop.toFixed(1)}% avg
                          </div>
                        </td>
                        <td style={{ color: "#e58f2a", fontWeight: 700 }}>{s.common_mistake_san}</td>
                        <td className="num" style={{ fontWeight: 700 }}>{s.impact_score.toFixed(1)}</td>
                        <td>
                          <span className={`status-pill num ${s.solved && !s.is_due ? "done" : ""}`}>
                            {formatDueBadge(s.is_due, s.interval_days)}
                          </span>
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <button className="btn btn-sm btn-primary" onClick={() => setSelectedOpening(s)}>
                            Drill
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        )}

        {/* 2. ENDGAME STUDIES */}
        {subTab === "endgame" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {endgameCategories.length > 0 && (
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <button
                  className={`btn btn-sm ${egFilter === "all" ? "btn-primary" : ""}`}
                  onClick={() => setEgFilter("all")}
                >
                  All Endgames
                </button>
                {endgameCategories.map(([k, label]) => (
                  <button
                    key={k}
                    className={`btn btn-sm ${egFilter === k ? "btn-primary" : ""}`}
                    onClick={() => setEgFilter(k)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}

            <div className="two-col-grid" style={{ gridTemplateColumns: selectedEndgame ? "440px 1fr" : "1fr" }}>
              {selectedEndgame && egCur && egLegal && (
                <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <span className={`status-pill ${selectedEndgame.objective === "convert" ? "done" : "busy"}`}>
                      Goal: {selectedEndgame.objective === "convert" ? "Convert Winning Endgame" : "Hold the Draw"}
                    </span>
                    <button className="btn btn-sm btn-ghost" onClick={() => setSelectedEndgame(null)}>Close</button>
                  </div>
                  <ChessBoard
                    fen={egCur.fen}
                    size={400}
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
                    <span>
                      Moves played: {egUserMoves} · Eval: {formatEval(egEval.cp, egEval.mate)}
                    </span>
                    {egTablebase?.available && (
                      <span className="status-pill done">
                        TB ({egTablebase.source}): {egTablebase.category}
                      </span>
                    )}
                  </div>
                  {egFeedback && (
                    <div className={`retry-banner ${egStatus === "mistake" ? "warn" : ""}`}>{egFeedback}</div>
                  )}
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                    <select className="select" style={{ padding: "4px 6px" }} value={egDifficulty} onChange={(e) => setEgDifficulty(e.target.value as "club" | "strong" | "max")}>
                      <option value="club">Club (d10)</option>
                      <option value="strong">Strong (d14)</option>
                      <option value="max">Max (d18)</option>
                    </select>
                    <button className="btn btn-sm" onClick={() => setEgHint(selectedEndgame.best_uci)}>
                      <Lightbulb size={13} />
                      Hint
                    </button>
                    <button
                      className="btn btn-sm"
                      disabled={egHistory.length <= 1}
                      onClick={() => {
                        setEgHistory((h) => h.slice(0, Math.max(1, h.length - 2)));
                        setEgStatus("idle");
                      }}
                    >
                      <Undo2 size={13} />
                      Undo
                    </button>
                    <button
                      className="btn btn-sm"
                      onClick={() => {
                        setEgHistory([{ fen: selectedEndgame.fen_before, lastMove: null, san: "Start" }]);
                        setEgUserMoves(0);
                        setEgStatus("idle");
                        setEgHint(null);
                      }}
                    >
                      <RotateCcw size={13} />
                      Restart
                    </button>
                    <button
                      className="btn btn-sm btn-primary"
                      onClick={async () => {
                        await api.recordStudyReview({
                          game_id: selectedEndgame.game_id,
                          ply: selectedEndgame.ply,
                          outcome: egMistakes === 0 && egUserMoves > 0 ? "clean" : egUserMoves > 0 ? "retry" : "fail",
                          card_type: "endgame",
                        });
                        onToast("Endgame study recorded.");
                        loadStudies();
                      }}
                    >
                      <Check size={13} />
                      Finish
                    </button>
                  </div>
                </div>
              )}

              <div className="card" style={{ padding: 0, overflow: "hidden" }}>
                {endgameList.length === 0 ? (
                  <div style={{ color: "var(--text-dim)", padding: 24, textAlign: "center" }}>
                    No critical endgame mistakes found yet.
                  </div>
                ) : (
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Endgame</th>
                        <th>Objective</th>
                        <th>Played</th>
                        <th>Drop</th>
                        <th>Status</th>
                        <th style={{ textAlign: "right", width: 90 }}>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {endgameList.map((e) => (
                        <tr key={`${e.game_id}-${e.ply}`} style={{ background: selectedEndgame?.game_id === e.game_id && selectedEndgame?.ply === e.ply ? "#312e2a" : undefined }}>
                          <td>
                            <div style={{ fontWeight: 600 }}>{e.endgame_label}</div>
                            <div className="num" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                              vs {e.opponent} · {e.date}
                            </div>
                          </td>
                          <td>
                            <span className={`status-pill ${e.objective === "convert" ? "done" : "busy"}`}>
                              {e.objective === "convert" ? "Convert" : "Defend"}
                            </span>
                          </td>
                          <td style={{ color: "#ca3431", fontWeight: 700 }}>{e.played_san}</td>
                          <td className="num">-{e.win_drop.toFixed(1)}%</td>
                          <td>
                            <span className={`status-pill num ${e.solved && !e.is_due ? "done" : ""}`}>
                              {formatDueBadge(e.is_due, e.interval_days)}
                            </span>
                          </td>
                          <td style={{ textAlign: "right" }}>
                            <button className="btn btn-sm btn-primary" onClick={() => setSelectedEndgame(e)}>
                              Play Out
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          </div>
        )}

        {/* 3. TACTICAL BLUNDERS */}
        {subTab === "tactic" && (
          <div className="two-col-grid" style={{ gridTemplateColumns: selectedTactic ? "440px 1fr" : "1fr" }}>
            {selectedTactic && tacLegal && (
              <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong>{selectedTactic.side === "white" ? "White" : "Black"} to move</strong>
                  <button className="btn btn-sm btn-ghost" onClick={() => setSelectedTactic(null)}>Close</button>
                </div>
                <ChessBoard
                  fen={tacFen || selectedTactic.fen_before}
                  size={400}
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
                  vs <strong>{selectedTactic.opponent}</strong> ({selectedTactic.opening_name}) — you played{" "}
                  <strong>{selectedTactic.played_san}</strong> (-{selectedTactic.win_drop.toFixed(1)}%).
                </div>
                {tacFeedback && (
                  <div className={`retry-banner ${tacStatus === "wrong" ? "warn" : ""}`}>{tacFeedback}</div>
                )}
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

            <div className="card" style={{ padding: 0, overflow: "hidden" }}>
              {tacticList.length === 0 ? (
                <div style={{ color: "var(--text-dim)", padding: 24, textAlign: "center" }}>
                  No tactical blunder drills match this filter.
                </div>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Position</th>
                      <th>Played</th>
                      <th>Drop</th>
                      <th>Status</th>
                      <th style={{ textAlign: "right", width: 90 }}>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tacticList.map((t) => (
                      <tr key={`${t.game_id}-${t.ply}`} style={{ background: selectedTactic?.game_id === t.game_id && selectedTactic?.ply === t.ply ? "#312e2a" : undefined }}>
                        <td>
                          <div style={{ fontWeight: 600 }}>
                            Move {t.move_number}{t.side === "white" ? "." : "..."} · {t.opening_name}
                          </div>
                          <div className="num" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                            vs {t.opponent} · {t.date}
                          </div>
                        </td>
                        <td style={{ color: "#ca3431", fontWeight: 700 }}>{t.played_san}</td>
                        <td className="num">-{t.win_drop.toFixed(1)}%</td>
                        <td>
                          <span className={`status-pill num ${t.solved && !t.is_due ? "done" : ""}`}>
                            {formatDueBadge(t.is_due, t.interval_days)}
                          </span>
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <button className="btn btn-sm btn-primary" onClick={() => setSelectedTactic(t)}>
                            Drill
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
