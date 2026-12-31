import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Chess, type Square } from "chess.js";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import {
  ChevronFirst,
  ChevronLast,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  FlipVertical2,
  Pause,
  Play,
  RotateCcw,
  SkipBack,
  SkipForward,
  Star,
  StickyNote,
  Upload,
} from "lucide-react";
import { api } from "../api";
import type {
  AnalysisProgress,
  Classification,
  EvaluateMoveResult,
  GamePatch,
  GameRecord,
  PlyData,
  Settings,
} from "../types";
import {
  CLASS_BADGE_GLYPH,
  CLASS_META,
  computeCapturedFromFen,
  formatClock,
  formatNps,
  uciToPair,
} from "../utils/chess";
import { playErrorSound, playMoveSound, playSuccessSound } from "../utils/sound";
import { ChessBoard } from "./ChessBoard";
import { EnginePanel } from "./EnginePanel";
import { EvalBar } from "./EvalBar";
import { EvalGraph } from "./EvalGraph";
import { MoveList } from "./MoveList";
import { PieceIcon } from "./PieceIcon";
import { SummaryCard } from "./SummaryCard";

interface ReviewViewProps {
  game: GameRecord | null;
  initialPly?: number | null;
  progress: AnalysisProgress | null;
  settings: Settings;
  engineName: string;
  onOpenImport: () => void;
  onLoadSample: () => void;
  onReanalyze: (gameId: string, preset: string) => void;
  onPatchGame?: (gameId: string, patch: GamePatch) => Promise<void>;
  onToast: (msg: string, isError?: boolean) => void;
}

const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

function computeLegalDests(fen: string): { dests: Map<Key, Key[]>; turn: "white" | "black"; inCheck: boolean } {
  const chess = new Chess(fen);
  const dests = new Map<Key, Key[]>();
  const moves = chess.moves({ verbose: true });
  for (const m of moves) {
    const from = m.from as Key;
    const to = m.to as Key;
    const arr = dests.get(from) || [];
    if (!arr.includes(to)) arr.push(to);
    dests.set(from, arr);
  }
  return {
    dests,
    turn: chess.turn() === "w" ? "white" : "black",
    inCheck: chess.inCheck(),
  };
}

export function ReviewView({
  game,
  initialPly = null,
  progress,
  settings,
  engineName,
  onOpenImport,
  onLoadSample,
  onReanalyze,
  onPatchGame,
  onToast,
}: ReviewViewProps) {
  const [currentPly, setCurrentPly] = useState(0);
  const [orientation, setOrientation] = useState<"white" | "black">("white");
  const [panelTab, setPanelTab] = useState<"review" | "summary" | "engine">("review");
  const [playing, setPlaying] = useState(false);
  const [boardSize, setBoardSize] = useState(560);

  // Live engine exploration
  const [engineEnabled, setEngineEnabled] = useState(false);
  const [previewArrow, setPreviewArrow] = useState<[string, string] | null>(null);

  // Retry Mistake mode
  const [retryPly, setRetryPly] = useState<number | null>(null);
  const [retryStatus, setRetryStatus] = useState<"idle" | "checking" | "correct" | "wrong">("idle");
  const [retryFeedback, setRetryFeedback] = useState<string>("");
  const [retryLastMove, setRetryLastMove] = useState<[string, string] | null>(null);
  const [retryFen, setRetryFen] = useState<string | null>(null);

  // Refutation line preview
  const [showLineActive, setShowLineActive] = useState(false);
  const [lineStep, setLineStep] = useState(0);

  // Free variation exploration on the board
  const [exploreMoves, setExploreMoves] = useState<
    Array<{ fen: string; san: string; uci: string; lastMove: [string, string] }>
  >([]);

  // Notes / tags popover
  const [showNotes, setShowNotes] = useState(false);
  const [notesDraft, setNotesDraft] = useState("");
  const [tagsDraft, setTagsDraft] = useState("");

  useEffect(() => {
    setNotesDraft(game?.notes || "");
    setTagsDraft((game?.tags || []).join(", "));
    setShowNotes(false);
  }, [game?.id, game?.notes, game?.tags]);

  const stageRef = useRef<HTMLDivElement | null>(null);
  const prevGameIdRef = useRef<string | null>(null);
  const prevInitialPlyRef = useRef<number | null | undefined>(null);

  const hasExplore = exploreMoves.length > 0;

  // Compute responsive square board size cleanly inside viewport
  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const updateSize = () => {
      const availW = el.clientWidth - 88;
      const availH = el.clientHeight - (hasExplore ? 182 : 138);
      const s = Math.max(300, Math.min(780, Math.floor(Math.min(availW, availH))));
      setBoardSize(s);
    };
    updateSize();
    const ro = new ResizeObserver(updateSize);
    ro.observe(el);
    window.addEventListener("resize", updateSize);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", updateSize);
    };
  }, [game?.id, hasExplore]);

  // Reset ply & modes when switching games, or jump when initialPly changes on the same game
  useEffect(() => {
    if (game?.id !== prevGameIdRef.current) {
      prevGameIdRef.current = game?.id ?? null;
      prevInitialPlyRef.current = initialPly;
      setCurrentPly(initialPly !== null && initialPly !== undefined ? initialPly : 0);
      setPlaying(false);
      setRetryPly(null);
      setRetryStatus("idle");
      setRetryFen(null);
      setShowLineActive(false);
      setPreviewArrow(null);
      setExploreMoves([]);
      // Auto-orient to configured username if playing Black
      if (game && settings.my_usernames.length > 0) {
        const lower = settings.my_usernames.map((u) => u.trim().toLowerCase());
        if (lower.includes(game.black.toLowerCase()) && !lower.includes(game.white.toLowerCase())) {
          setOrientation("black");
        } else {
          setOrientation("white");
        }
      } else {
        setOrientation("white");
      }
    } else if (
      initialPly !== null &&
      initialPly !== undefined &&
      initialPly !== prevInitialPlyRef.current
    ) {
      prevInitialPlyRef.current = initialPly;
      setCurrentPly(initialPly);
      setPlaying(false);
      setRetryPly(null);
      setRetryStatus("idle");
      setRetryFen(null);
      setShowLineActive(false);
      setPreviewArrow(null);
      setExploreMoves([]);
    } else {
      prevInitialPlyRef.current = initialPly;
    }
  }, [game, initialPly, settings.my_usernames]);

  // Fallback client-side PGN parse if game isn't analyzed yet
  const fallbackPlies = useMemo<PlyData[]>(() => {
    if (!game || (game.plies && game.plies.length > 0) || !game.pgn) return [];
    const chess = new Chess();
    try {
      chess.loadPgn(game.pgn);
    } catch {
      return [];
    }
    const history = chess.history({ verbose: true });
    const sim = new Chess();
    const arr: PlyData[] = [
      {
        ply: 0,
        move_number: 0,
        side: null,
        uci: null,
        san: null,
        fen: sim.fen(),
        eval_cp: 0,
        mate_in: null,
        win_pct_white: 50,
        best_move_uci: null,
        best_move_san: null,
        best_eval_cp: null,
        best_mate_in: null,
        pv_lines: [],
        pv_gap_win_pct: 0,
        win_drop: 0,
        cp_loss: 0,
        accuracy: null,
        phase: "opening",
        classification: null,
        comment: "",
        is_key_moment: false,
        clock_seconds: null,
        time_spent_seconds: null,
        depth: 0,
      },
    ];
    history.forEach((m, i) => {
      sim.move(m);
      arr.push({
        ply: i + 1,
        move_number: Math.floor(i / 2) + 1,
        side: m.color === "w" ? "white" : "black",
        uci: `${m.from}${m.to}${m.promotion || ""}`,
        san: m.san,
        fen: sim.fen(),
        eval_cp: null,
        mate_in: null,
        win_pct_white: 50,
        best_move_uci: null,
        best_move_san: null,
        best_eval_cp: null,
        best_mate_in: null,
        pv_lines: [],
        pv_gap_win_pct: 0,
        win_drop: 0,
        cp_loss: 0,
        accuracy: null,
        phase: "opening",
        classification: null,
        comment: "",
        is_key_moment: false,
        clock_seconds: null,
        time_spent_seconds: null,
        depth: 0,
      });
    });
    return arr;
  }, [game]);

  const plies = game?.plies && game.plies.length > 0 ? game.plies : fallbackPlies;
  const maxPly = Math.max(0, plies.length - 1);
  const clampedPly = Math.min(currentPly, maxPly);
  const curPlyData = plies[clampedPly] ?? null;
  const prevPlyData = clampedPly > 0 ? plies[clampedPly - 1] : null;

  const keyMoments = useMemo(
    () => plies.filter((p) => p.ply > 0 && p.is_key_moment).map((p) => p.ply),
    [plies]
  );

  const exitSpecialModes = useCallback(() => {
    setRetryPly(null);
    setRetryStatus("idle");
    setRetryFeedback("");
    setRetryLastMove(null);
    setRetryFen(null);
    setShowLineActive(false);
    setLineStep(0);
    setPreviewArrow(null);
    setExploreMoves([]);
  }, []);

  const goToPly = useCallback(
    (target: number, withSound = true) => {
      const next = Math.max(0, Math.min(maxPly, target));
      exitSpecialModes();
      setCurrentPly(next);
      if (withSound && next > 0 && plies[next]) {
        playMoveSound({
          san: plies[next].san,
          classification: plies[next].classification,
          enabled: settings.sound_enabled,
        });
      }
    },
    [maxPly, exitSpecialModes, plies, settings.sound_enabled]
  );

  // Auto-play timer
  useEffect(() => {
    if (!playing) return;
    if (clampedPly >= maxPly) {
      setPlaying(false);
      return;
    }
    const timer = window.setTimeout(() => {
      goToPly(clampedPly + 1, true);
    }, 680);
    return () => window.clearTimeout(timer);
  }, [playing, clampedPly, maxPly, goToPly]);

  // Show engine refutation line playback
  const linePositions = useMemo(() => {
    if (!showLineActive || !prevPlyData) return [];
    const pv = prevPlyData.pv_lines?.[0];
    if (!pv || pv.uci_line.length === 0) return [];
    const chess = new Chess(prevPlyData.fen);
    const steps: Array<{ fen: string; lastMove: [string, string]; san: string }> = [];
    for (const uci of pv.uci_line.slice(0, 6)) {
      try {
        const mv = chess.move({
          from: uci.slice(0, 2),
          to: uci.slice(2, 4),
          promotion: uci.length > 4 ? uci[4] : undefined,
        });
        if (!mv) break;
        steps.push({ fen: chess.fen(), lastMove: [mv.from, mv.to], san: mv.san });
      } catch {
        break;
      }
    }
    return steps;
  }, [showLineActive, prevPlyData]);

  useEffect(() => {
    if (!showLineActive || linePositions.length === 0) return;
    if (lineStep >= linePositions.length - 1) return;
    const t = window.setTimeout(() => {
      setLineStep((s) => s + 1);
      playMoveSound({ san: linePositions[lineStep + 1]?.san, enabled: settings.sound_enabled });
    }, 650);
    return () => window.clearTimeout(t);
  }, [showLineActive, lineStep, linePositions, settings.sound_enabled]);

  const startRetry = useCallback(() => {
    if (!curPlyData || !prevPlyData || !curPlyData.best_move_uci) return;
    setPlaying(false);
    setShowLineActive(false);
    setExploreMoves([]);
    setRetryPly(curPlyData.ply);
    setRetryStatus("idle");
    setRetryFeedback(`Find a better move for ${curPlyData.side === "white" ? "White" : "Black"} than ${curPlyData.san}.`);
    setRetryLastMove(null);
    setRetryFen(prevPlyData.fen);
  }, [curPlyData, prevPlyData]);

  const handleRetryMove = useCallback(
    async (from: string, to: string, promo?: "q" | "r" | "b" | "n") => {
      if (retryPly === null || !prevPlyData || !curPlyData) return;
      const chess = new Chess(prevPlyData.fen);
      let promotion: string | undefined = promo;
      if (!promotion) {
        const piece = chess.get(from as Square);
        if (piece?.type === "p" && (to[1] === "8" || to[1] === "1")) {
          promotion = "q";
        }
      }
      let mv;
      try {
        mv = chess.move({ from, to, promotion });
      } catch {
        return;
      }
      if (!mv) return;
      const uci = `${mv.from}${mv.to}${mv.promotion || ""}`;
      setRetryFen(chess.fen());
      setRetryLastMove([mv.from, mv.to]);

      if (uci === curPlyData.best_move_uci) {
        setRetryStatus("correct");
        setRetryFeedback(`Nice find! ${mv.san} is Stockfish's top move.`);
        playSuccessSound(settings.sound_enabled);
        return;
      }

      setRetryStatus("checking");
      setRetryFeedback(`Checking ${mv.san} with Stockfish...`);
      try {
        const res: EvaluateMoveResult = await api.evaluateMove(prevPlyData.fen, uci, 16);
        if (res.verdict === "best" || res.verdict === "excellent") {
          setRetryStatus("correct");
          setRetryFeedback(
            res.verdict === "best"
              ? `Great! ${res.san} matches the engine's top evaluation.`
              : `Strong alternative! ${res.san} keeps almost all the advantage (-${res.win_drop.toFixed(1)}%).`
          );
          playSuccessSound(settings.sound_enabled);
        } else {
          setRetryStatus("wrong");
          setRetryFeedback(
            `${res.san} drops ${res.win_drop.toFixed(1)}% win chances. Try again, or reveal ${res.best_san || curPlyData.best_move_san}.`
          );
          playErrorSound(settings.sound_enabled);
        }
      } catch (err) {
        setRetryStatus("wrong");
        setRetryFeedback(`Engine check failed: ${(err as Error).message}`);
      }
    },
    [retryPly, prevPlyData, curPlyData, settings.sound_enabled]
  );

  const handleBoardMove = useCallback(
    (from: string, to: string, promo?: "q" | "r" | "b" | "n") => {
      if (retryPly !== null) {
        void handleRetryMove(from, to, promo);
        return;
      }
      if (!curPlyData) return;
      const baseFen =
        showLineActive && linePositions.length > 0
          ? linePositions[Math.min(lineStep, linePositions.length - 1)].fen
          : exploreMoves.length > 0
            ? exploreMoves[exploreMoves.length - 1].fen
            : curPlyData.fen || START_FEN;
      let chess: Chess;
      try {
        chess = new Chess(baseFen);
      } catch {
        return;
      }
      let promotion: string | undefined = promo;
      if (!promotion) {
        const piece = chess.get(from as Square);
        if (piece?.type === "p" && (to[1] === "8" || to[1] === "1")) {
          promotion = "q";
        }
      }
      let mv;
      try {
        mv = chess.move({ from, to, promotion });
      } catch {
        return;
      }
      if (!mv) return;
      setPlaying(false);
      setPreviewArrow(null);
      if (showLineActive) {
        setShowLineActive(false);
        setLineStep(0);
        setExploreMoves([
          {
            fen: chess.fen(),
            san: mv.san,
            uci: `${mv.from}${mv.to}${mv.promotion || ""}`,
            lastMove: [mv.from, mv.to],
          },
        ]);
      } else {
        setExploreMoves((prev) => [
          ...prev,
          {
            fen: chess.fen(),
            san: mv.san,
            uci: `${mv.from}${mv.to}${mv.promotion || ""}`,
            lastMove: [mv.from, mv.to],
          },
        ]);
      }
      setPanelTab("engine");
      setEngineEnabled(true);
      playMoveSound({ san: mv.san, enabled: settings.sound_enabled });
    },
    [retryPly, handleRetryMove, showLineActive, linePositions, lineStep, curPlyData, exploreMoves, settings.sound_enabled]
  );

  // Next / Prev Key Moment
  const jumpNextKey = useCallback(() => {
    const next = keyMoments.find((p) => p > clampedPly);
    if (next !== undefined) goToPly(next, true);
  }, [keyMoments, clampedPly, goToPly]);

  const jumpPrevKey = useCallback(() => {
    for (let i = keyMoments.length - 1; i >= 0; i--) {
      if (keyMoments[i] < clampedPly) {
        goToPly(keyMoments[i], true);
        return;
      }
    }
  }, [keyMoments, clampedPly, goToPly]);

  const jumpToClassification = useCallback(
    (cls: Classification, side: "white" | "black") => {
      const matches = plies.filter((p) => p.side === side && p.classification === cls).map((p) => p.ply);
      if (matches.length === 0) return;
      const next = matches.find((p) => p > clampedPly) ?? matches[0];
      setPanelTab("review");
      goToPly(next, true);
    },
    [plies, clampedPly, goToPly]
  );

  // Keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (!game) return;

      if (e.key === "ArrowRight") {
        e.preventDefault();
        setPlaying(false);
        goToPly(clampedPly + 1, true);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        setPlaying(false);
        if (exploreMoves.length > 0) {
          setExploreMoves((prev) => prev.slice(0, -1));
          setPreviewArrow(null);
        } else {
          goToPly(clampedPly - 1, true);
        }
      } else if (e.key === "Home" || e.key === "ArrowUp") {
        e.preventDefault();
        setPlaying(false);
        goToPly(0, false);
      } else if (e.key === "End" || e.key === "ArrowDown") {
        e.preventDefault();
        setPlaying(false);
        goToPly(maxPly, true);
      } else if (e.key === "f" || e.key === "F") {
        setOrientation((o) => (o === "white" ? "black" : "white"));
      } else if (e.key === " ") {
        e.preventDefault();
        setPlaying((p) => !p);
      } else if (e.key === "k" || e.key === "K") {
        jumpNextKey();
      } else if ((e.key === "r" || e.key === "R") && curPlyData && ["inaccuracy", "miss", "mistake", "blunder"].includes(curPlyData.classification || "")) {
        startRetry();
      } else if (e.key === "Escape") {
        exitSpecialModes();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [game, clampedPly, maxPly, goToPly, jumpNextKey, curPlyData, startRetry, exitSpecialModes, exploreMoves.length]);

  // Memoize derived board state so unrelated re-renders (e.g. WebSocket ticks/toasts/arrows) don't reset Chessground
  const boardState = useMemo(() => {
    let displayFen = curPlyData?.fen || START_FEN;
    let displayLastMove = uciToPair(curPlyData?.uci);
    let displayBadge: { square: string; classification: Classification } | null = null;
    let interactive = false;
    let movableDests: Map<Key, Key[]> | undefined;
    let turnColor: "white" | "black" = "white";
    let inCheck = false;

    if (retryPly !== null && prevPlyData) {
      displayFen = retryFen || prevPlyData.fen;
      displayLastMove = retryLastMove;
      const legal = computeLegalDests(prevPlyData.fen);
      turnColor = legal.turn;
      inCheck = legal.inCheck;
      if (retryStatus === "idle" || retryStatus === "wrong") {
        interactive = true;
        movableDests = legal.dests;
        if (retryStatus === "wrong") {
          displayFen = prevPlyData.fen;
          displayLastMove = uciToPair(prevPlyData.uci);
        }
      }
    } else if (showLineActive && linePositions.length > 0) {
      const step = linePositions[Math.min(lineStep, linePositions.length - 1)];
      displayFen = step.fen;
      displayLastMove = step.lastMove;
      try {
        const legal = computeLegalDests(displayFen);
        turnColor = legal.turn;
        inCheck = legal.inCheck;
        if (legal.dests.size > 0) {
          interactive = true;
          movableDests = legal.dests;
        }
      } catch {
        // ignore
      }
    } else {
      const exploreTail = exploreMoves.length > 0 ? exploreMoves[exploreMoves.length - 1] : null;
      if (exploreTail) {
        displayFen = exploreTail.fen;
        displayLastMove = exploreTail.lastMove;
      } else {
        if (curPlyData?.classification && curPlyData.uci) {
          displayBadge = {
            square: curPlyData.uci.slice(2, 4),
            classification: curPlyData.classification,
          };
        }
      }
      try {
        const legal = computeLegalDests(displayFen);
        turnColor = legal.turn;
        inCheck = legal.inCheck;
        if (legal.dests.size > 0) {
          interactive = true;
          movableDests = legal.dests;
        }
      } catch {
        // ignore
      }
    }

    return {
      displayFen,
      displayLastMove,
      displayBadge,
      interactive,
      movableDests,
      turnColor,
      inCheck,
    };
  }, [
    curPlyData,
    prevPlyData,
    retryPly,
    retryFen,
    retryLastMove,
    retryStatus,
    showLineActive,
    linePositions,
    lineStep,
    exploreMoves,
  ]);

  const shapes = useMemo<DrawShape[]>(() => {
    if (retryPly !== null || showLineActive) return [];
    const out: DrawShape[] = [];
    const exploreTail = exploreMoves.length > 0 ? exploreMoves[exploreMoves.length - 1] : null;
    if (previewArrow) {
      out.push({
        orig: previewArrow[0] as Key,
        dest: previewArrow[1] as Key,
        brush: "blue",
      });
    } else if (
      !exploreTail &&
      curPlyData &&
      curPlyData.best_move_uci &&
      curPlyData.best_move_uci !== curPlyData.uci &&
      ["inaccuracy", "miss", "mistake", "blunder"].includes(curPlyData.classification || "")
    ) {
      const pair = uciToPair(curPlyData.best_move_uci);
      if (pair) {
        out.push({
          orig: pair[0] as Key,
          dest: pair[1] as Key,
          brush: "green",
        });
      }
    }
    return out;
  }, [retryPly, showLineActive, exploreMoves, previewArrow, curPlyData]);

  // Empty state when no game is selected
  if (!game) {
    return (
      <div className="empty-state">
        <div className="empty-title">No game loaded</div>
        <div className="empty-sub">
          Import your games from Chess.com, Lichess, or a PGN file — or load two sample games to test Stockfish 19 right away.
        </div>
        <div style={{ display: "flex", gap: 10, marginTop: 6 }}>
          <button className="btn btn-primary" onClick={onOpenImport}>
            <Upload size={14} />
            Import Games
          </button>
          <button className="btn" onClick={onLoadSample}>
            Load Sample Games
          </button>
        </div>
      </div>
    );
  }

  const {
    displayFen,
    displayLastMove,
    displayBadge,
    interactive,
    movableDests,
    turnColor,
    inCheck,
  } = boardState;

  // Last known clocks up to clampedPly
  let whiteClock: number | null = null;
  let blackClock: number | null = null;
  for (let i = clampedPly; i >= 1; i--) {
    const p = plies[i];
    if (p.side === "white" && whiteClock === null && p.clock_seconds !== null) {
      whiteClock = p.clock_seconds;
    }
    if (p.side === "black" && blackClock === null && p.clock_seconds !== null) {
      blackClock = p.clock_seconds;
    }
    if (whiteClock !== null && blackClock !== null) break;
  }

  const captured = computeCapturedFromFen(displayFen);

  const topColor: "white" | "black" = orientation === "white" ? "black" : "white";
  const botColor: "white" | "black" = orientation;

  const renderPlayerStrip = (side: "white" | "black") => {
    const name = side === "white" ? game.white : game.black;
    const elo = side === "white" ? game.white_elo : game.black_elo;
    const clk = side === "white" ? whiteClock : blackClock;
    const capPieces = side === "white" ? captured.whiteCaptured : captured.blackCaptured;
    const diffVal = side === "white" ? captured.diff : -captured.diff;
    return (
      <div className="player-strip" style={{ width: boardSize + 38 }}>
        <div className="player-identity" style={{ paddingLeft: 38 }}>
          <span className={`player-color-sq ${side}`} />
          <span className="player-name">{name}</span>
          {elo ? <span className="player-elo num">({elo})</span> : null}
          {capPieces.length > 0 && (
            <span className="captured-row">
              {capPieces.slice(0, 12).map((pt, i) => (
                <PieceIcon key={i} piece={pt as "q" | "r" | "b" | "n" | "p"} size={13} />
              ))}
              {diffVal > 0 && <span className="captured-diff num">+{diffVal}</span>}
            </span>
          )}
        </div>
        {clk !== null && (
          <span className={`player-clock num ${clk < 30 ? "low" : ""}`}>
            {formatClock(clk)}
          </span>
        )}
      </div>
    );
  };

  const isAnalyzing = progress?.status === "analyzing" || progress?.status === "pending" || game.status === "analyzing";
  const clsMeta = curPlyData?.classification ? CLASS_META[curPlyData.classification] : null;
  const canRetry =
    curPlyData &&
    prevPlyData &&
    curPlyData.best_move_uci &&
    curPlyData.uci !== curPlyData.best_move_uci &&
    ["inaccuracy", "miss", "mistake", "blunder"].includes(curPlyData.classification || "");
  const canShowLine =
    prevPlyData &&
    prevPlyData.pv_lines &&
    prevPlyData.pv_lines.length > 0 &&
    curPlyData?.best_move_uci !== curPlyData?.uci;

  return (
    <div className="review-layout">
      <div className="board-stage" ref={stageRef}>
        <div className="board-column">
          {renderPlayerStrip(topColor)}

          <div className="board-row">
            <div
              style={{
                opacity: exploreMoves.length > 0 ? 0.45 : 1,
                transition: "opacity 140ms ease",
              }}
              title={
                exploreMoves.length > 0
                  ? "Evaluation bar shows the game position (open Engine tab for live variation eval)"
                  : undefined
              }
            >
              <EvalBar
                evalCp={curPlyData?.eval_cp ?? 0}
                mateIn={curPlyData?.mate_in ?? null}
                orientation={orientation}
                height={boardSize}
              />
            </div>
            <ChessBoard
              fen={displayFen}
              size={boardSize}
              orientation={orientation}
              theme={settings.board_theme}
              lastMove={displayLastMove}
              check={inCheck}
              shapes={shapes}
              badge={displayBadge}
              interactive={interactive}
              turnColor={turnColor}
              movableDests={movableDests}
              onMove={handleBoardMove}
            />
          </div>

          {renderPlayerStrip(botColor)}

          <div className="controls-bar" style={{ paddingLeft: 38, flexWrap: "wrap" }}>
            <div className="controls-group">
              <button className="icon-btn" title="Start (Home)" onClick={() => { setPlaying(false); goToPly(0, false); }}>
                <ChevronFirst size={17} />
              </button>
              <button className="icon-btn" title="Previous move (Left)" onClick={() => { setPlaying(false); goToPly(clampedPly - 1, true); }}>
                <ChevronLeft size={17} />
              </button>
              <button
                className={`icon-btn ${playing ? "active" : ""}`}
                title="Play / Pause (Space)"
                onClick={() => setPlaying((p) => !p)}
              >
                {playing ? <Pause size={16} /> : <Play size={16} />}
              </button>
              <button className="icon-btn" title="Next move (Right)" onClick={() => { setPlaying(false); goToPly(clampedPly + 1, true); }}>
                <ChevronRight size={17} />
              </button>
              <button className="icon-btn" title="End (End)" onClick={() => { setPlaying(false); goToPly(maxPly, true); }}>
                <ChevronLast size={17} />
              </button>
            </div>

            <div className="controls-group">
              {onPatchGame && (
                <>
                  <button
                    className={`env-pill ${game.environment === "otb" ? "otb" : ""}`}
                    style={{ marginRight: 4 }}
                    title="Click to toggle Online / OTB"
                    onClick={() =>
                      onPatchGame(game.id, {
                        environment: game.environment === "otb" ? "online" : "otb",
                      })
                    }
                  >
                    {game.environment === "otb" ? "OTB" : "Online"}
                  </button>
                  <button
                    className={`star-btn ${game.is_starred ? "active" : ""}`}
                    style={{ marginRight: 2 }}
                    title={game.is_starred ? "Unstar game" : "Star game"}
                    onClick={() => onPatchGame(game.id, { is_starred: !game.is_starred })}
                  >
                    <Star size={15} fill={game.is_starred ? "currentColor" : "none"} />
                  </button>
                  <div className="notes-popover">
                    <button
                      className={`icon-btn ${showNotes || (game.notes && game.notes.length > 0) ? "active" : ""}`}
                      title="Notes & Tags"
                      onClick={() => setShowNotes((v) => !v)}
                    >
                      <StickyNote size={15} />
                    </button>
                    {showNotes && (
                      <div className="notes-panel">
                        <div className="field-row">
                          <label className="field-label">Tags (comma-separated)</label>
                          <input
                            className="input"
                            placeholder="e.g. tournament, endgame"
                            value={tagsDraft}
                            onChange={(e) => setTagsDraft(e.target.value)}
                          />
                        </div>
                        <div className="field-row">
                          <label className="field-label">Notes</label>
                          <textarea
                            className="textarea"
                            rows={4}
                            placeholder="Personal observations..."
                            value={notesDraft}
                            onChange={(e) => setNotesDraft(e.target.value)}
                          />
                        </div>
                        <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                          <button className="btn btn-sm btn-ghost" onClick={() => setShowNotes(false)}>
                            Close
                          </button>
                          <button
                            className="btn btn-sm btn-primary"
                            onClick={async () => {
                              const tags = tagsDraft
                                .split(",")
                                .map((t) => t.trim())
                                .filter(Boolean);
                              await onPatchGame(game.id, { tags, notes: notesDraft });
                              setShowNotes(false);
                            }}
                          >
                            Save
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </>
              )}
              <button
                className="btn btn-sm btn-ghost"
                style={{ padding: "4px 6px", fontSize: 11.5 }}
                title="Copy current position FEN"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(displayFen);
                    onToast("FEN copied to clipboard.");
                  } catch {
                    onToast("Failed to copy FEN.", true);
                  }
                }}
              >
                <Copy size={13} />
                Copy FEN
              </button>
              <button
                className="btn btn-sm btn-ghost"
                style={{ padding: "4px 6px", fontSize: 11.5 }}
                title="Copy game PGN to clipboard"
                onClick={async () => {
                  try {
                    if (!game.pgn) {
                      onToast("No PGN available for this game.", true);
                      return;
                    }
                    await navigator.clipboard.writeText(game.pgn);
                    onToast("PGN copied to clipboard.");
                  } catch {
                    onToast("Failed to copy PGN.", true);
                  }
                }}
              >
                <Copy size={13} />
                Copy PGN
              </button>
              <button
                className="btn btn-sm btn-ghost"
                style={{ padding: "4px 6px", fontSize: 11.5 }}
                title="Export annotated PGN"
                onClick={async () => {
                  try {
                    const res = await api.exportAnnotatedPgn(game.id);
                    const blob = new Blob([res.pgn], { type: "application/x-chess-pgn;charset=utf-8" });
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement("a");
                    a.href = url;
                    a.download = res.filename;
                    document.body.appendChild(a);
                    a.click();
                    a.remove();
                    URL.revokeObjectURL(url);
                    onToast(`Exported ${res.filename}.`);
                  } catch (err) {
                    onToast((err as Error).message, true);
                  }
                }}
              >
                <Download size={13} />
                Export PGN
              </button>
              <button className="icon-btn" title="Previous key moment" disabled={keyMoments.length === 0} onClick={jumpPrevKey}>
                <SkipBack size={15} />
              </button>
              <button className="icon-btn" title="Next key moment (K)" disabled={keyMoments.length === 0} onClick={jumpNextKey}>
                <SkipForward size={15} />
              </button>
              <button
                className="icon-btn"
                title="Flip board (F)"
                onClick={() => setOrientation((o) => (o === "white" ? "black" : "white"))}
              >
                <FlipVertical2 size={16} />
              </button>
            </div>
          </div>

          {exploreMoves.length > 0 && (
            <div className="explore-bar" style={{ marginLeft: 38, width: boardSize }}>
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", minWidth: 0 }}>
                <span style={{ color: "#a9d679", fontWeight: 700, fontSize: 11.5, textTransform: "uppercase", letterSpacing: "0.04em" }}>
                  Variation
                </span>
                <span className="num" style={{ color: "var(--text)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {exploreMoves
                    .map((m, i) => {
                      const plyNum = clampedPly + i + 1;
                      const moveNum = Math.ceil(plyNum / 2);
                      const isWhite = plyNum % 2 === 1;
                      if (isWhite) return `${moveNum}. ${m.san}`;
                      return i === 0 ? `${moveNum}... ${m.san}` : m.san;
                    })
                    .join(" ")}
                </span>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                {(!engineEnabled || panelTab !== "engine") && (
                  <button
                    className="btn btn-sm"
                    onClick={() => {
                      setPanelTab("engine");
                      setEngineEnabled(true);
                    }}
                  >
                    Engine
                  </button>
                )}
                <button
                  className="btn btn-sm btn-ghost"
                  onClick={() => {
                    setExploreMoves((prev) => prev.slice(0, -1));
                    setPreviewArrow(null);
                  }}
                >
                  Undo
                </button>
                <button
                  className="btn btn-sm btn-primary"
                  onClick={() => {
                    setExploreMoves([]);
                    setPreviewArrow(null);
                  }}
                >
                  Back to game (Esc)
                </button>
              </div>
            </div>
          )}

          {isAnalyzing && (
            <div className="analysis-inline-banner" style={{ marginLeft: 38 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, fontSize: 12 }}>
                <span style={{ fontWeight: 600 }}>
                  Analyzing with {engineName}...{" "}
                  <span className="num" style={{ color: "var(--text-muted)" }}>
                    {progress?.current_ply ?? 0}/{progress?.total_plies || game.total_plies}
                  </span>
                </span>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span className="num" style={{ color: "var(--text-muted)" }}>
                    d{progress?.depth ?? 0} · {formatNps(progress?.nps)}
                    {progress?.eta_seconds ? ` · ~${progress.eta_seconds.toFixed(0)}s` : ""}
                  </span>
                  <button
                    className="btn btn-sm btn-danger"
                    onClick={async () => {
                      try {
                        await api.cancelAnalysis(game.id);
                        onToast("Analysis cancelled.");
                      } catch (err) {
                        onToast((err as Error).message, true);
                      }
                    }}
                  >
                    Cancel
                  </button>
                </div>
              </div>
              <div className="progress-track">
                <div
                  className="progress-fill"
                  style={{
                    width: `${
                      progress && progress.total_plies
                        ? Math.min(100, Math.round(((progress.current_ply || 0) / progress.total_plies) * 100))
                        : 5
                    }%`,
                  }}
                />
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Right Column */}
      <aside className="side-panel">
        <div className="panel-tabs">
          <button
            className={`panel-tab ${panelTab === "review" ? "active" : ""}`}
            onClick={() => setPanelTab("review")}
          >
            Review
          </button>
          <button
            className={`panel-tab ${panelTab === "summary" ? "active" : ""}`}
            onClick={() => setPanelTab("summary")}
          >
            Summary
          </button>
          <button
            className={`panel-tab ${panelTab === "engine" ? "active" : ""}`}
            onClick={() => setPanelTab("engine")}
          >
            Engine
          </button>
        </div>

        {panelTab === "review" && (
          <div className="panel-body">
            <div className="commentary-box">
              {game.status === "completed" && curPlyData ? (
                clampedPly === 0 ? (
                  <>
                    <div className="commentary-head">
                      <div className="cls-title">
                        <span>{game.eco || "Start"}</span>
                        <span style={{ color: "var(--text-muted)", fontWeight: 500, fontSize: 13 }}>
                          {game.opening_name || "Starting Position"}
                        </span>
                      </div>
                    </div>
                    <div className="commentary-text">
                      Use arrow keys to step through the game or press <strong>K</strong> to jump between key moments.
                    </div>
                  </>
                ) : (
                  <>
                    <div className="commentary-head">
                      <div className="cls-title">
                        {clsMeta && curPlyData.classification && (
                          <span
                            className="cls-dot-badge"
                            style={{ background: clsMeta.color, color: clsMeta.textColor }}
                          >
                            {CLASS_BADGE_GLYPH[curPlyData.classification]}
                          </span>
                        )}
                        <span>
                          {curPlyData.move_number}
                          {curPlyData.side === "white" ? "." : "..."} {curPlyData.san}
                        </span>
                        {clsMeta && (
                          <span style={{ color: clsMeta.color, fontSize: 13 }}>
                            {clsMeta.label}
                          </span>
                        )}
                      </div>
                      <span className="num" style={{ fontSize: 11.5, color: "var(--text-muted)", textTransform: "capitalize" }}>
                        {curPlyData.phase}
                      </span>
                    </div>

                    <div className="commentary-text">{curPlyData.comment}</div>

                    {retryPly !== null && (
                      <div className={`retry-banner ${retryStatus === "wrong" ? "warn" : ""}`}>
                        <div>{retryFeedback}</div>
                        <div style={{ display: "flex", gap: 6 }}>
                          {retryStatus === "wrong" && curPlyData.best_move_san && (
                            <button
                              className="btn btn-sm"
                              onClick={() => {
                                setRetryStatus("correct");
                                setRetryFeedback(`Best move was ${curPlyData.best_move_san}.`);
                                exitSpecialModes();
                              }}
                            >
                              Show {curPlyData.best_move_san}
                            </button>
                          )}
                          <button className="btn btn-sm btn-ghost" onClick={exitSpecialModes}>
                            Exit Retry
                          </button>
                        </div>
                      </div>
                    )}

                    {showLineActive && linePositions.length > 0 && (
                      <div className="retry-banner">
                        <div>
                          Best line: <strong>{linePositions.map((l) => l.san).join(" ")}</strong>
                        </div>
                        <button className="btn btn-sm btn-ghost" style={{ alignSelf: "flex-start" }} onClick={() => setShowLineActive(false)}>
                          Back to game
                        </button>
                      </div>
                    )}

                    <div className="commentary-actions">
                      {canRetry && retryPly === null && (
                        <button className="btn btn-sm btn-primary" onClick={startRetry}>
                          <RotateCcw size={12} />
                          Retry Move
                        </button>
                      )}
                      {canShowLine && !showLineActive && retryPly === null && (
                        <button
                          className="btn btn-sm"
                          onClick={() => {
                            setShowLineActive(true);
                            setLineStep(0);
                          }}
                        >
                          Show Line
                        </button>
                      )}
                    </div>

                    <div className="commentary-meta num">
                      <span>
                        {curPlyData.accuracy !== null ? `Move acc ${curPlyData.accuracy.toFixed(0)}%` : ""}
                        {curPlyData.win_drop > 0.1 ? ` · Drop -${curPlyData.win_drop.toFixed(1)}%` : ""}
                      </span>
                      <span>
                        {curPlyData.time_spent_seconds !== null ? `${curPlyData.time_spent_seconds.toFixed(1)}s` : ""}
                      </span>
                    </div>
                  </>
                )
              ) : (
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                  <div>
                    <div style={{ fontWeight: 700 }}>{game.opening_name || `${game.white} vs ${game.black}`}</div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {isAnalyzing ? "Running local Stockfish 19..." : game.status === "failed" ? `Analysis failed: ${game.error_message}` : "Not analyzed yet."}
                    </div>
                  </div>
                  {!isAnalyzing && (
                    <button
                      className="btn btn-sm btn-primary"
                      onClick={() => {
                        onReanalyze(game.id, settings.preset);
                        onToast("Queued for Stockfish analysis.");
                      }}
                    >
                      Analyze
                    </button>
                  )}
                </div>
              )}
            </div>

            {game.status === "completed" && plies.length > 1 && (
              <EvalGraph
                plies={plies}
                currentPly={clampedPly}
                middlegameStart={game.middlegame_start_ply}
                endgameStart={game.endgame_start_ply}
                onSelectPly={(p) => goToPly(p, true)}
              />
            )}

            <MoveList
              plies={plies}
              currentPly={clampedPly}
              onSelectPly={(p) => {
                setPlaying(false);
                goToPly(p, true);
              }}
            />
          </div>
        )}

        {panelTab === "summary" && (
          <SummaryCard
            game={game}
            onJumpToClassification={jumpToClassification}
            onReanalyze={(preset) => {
              onReanalyze(game.id, preset);
              onToast(`Re-analyzing at ${preset} preset...`);
            }}
          />
        )}

        {panelTab === "engine" && (
          <EnginePanel
            fen={displayFen}
            enabled={engineEnabled}
            onToggle={setEngineEnabled}
            engineName={engineName}
            onPreviewLine={(uciLine) => {
              setPreviewArrow(uciLine.length > 0 ? uciToPair(uciLine[0]) : null);
            }}
          />
        )}
      </aside>
    </div>
  );
}
