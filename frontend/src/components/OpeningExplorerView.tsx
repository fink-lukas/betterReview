import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Chess, type Square } from "chess.js";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import {
  AlertTriangle,
  ChevronFirst,
  ChevronLeft,
  ChevronRight,
  Copy,
  FlipVertical2,
} from "lucide-react";
import { api } from "../api";
import type {
  MastersResponse,
  OpeningPositionResponse,
  Settings,
  SubtreeNode,
  SubtreeResponse,
} from "../types";
import { formatEval, uciToPair } from "../utils/chess";
import { playMoveSound } from "../utils/sound";
import { ChessBoard } from "./ChessBoard";
import { EnginePanel } from "./EnginePanel";

interface OpeningExplorerViewProps {
  settings: Settings;
  engineName: string;
  refreshToken: number;
  onOpenGame: (gameId: string, initialPly?: number) => void;
  onToast: (msg: string, isError?: boolean) => void;
}

const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

interface HistStep {
  fen: string;
  san: string | null;
  uci: string | null;
  lastMove: [string, string] | null;
}

interface SubtreeAncestor {
  move_uci: string;
  move_san: string;
}

function SubtreeRows({
  nodes,
  depth,
  ancestors,
  onSelectPath,
}: {
  nodes: SubtreeNode[];
  depth: number;
  ancestors: SubtreeAncestor[];
  onSelectPath: (path: SubtreeAncestor[], posKey: string) => void;
}) {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const toggle = (key: string) => {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  return (
    <>
      {nodes.map((n) => {
        const key = `${n.position_key}-${n.move_uci}-${n.ply_offset}`;
        const hasKids = n.children.length > 0;
        const isCollapsed = collapsed.has(key);
        const total = Math.max(1, n.wins + n.draws + n.losses);
        const path: SubtreeAncestor[] = [...ancestors, { move_uci: n.move_uci, move_san: n.move_san }];
        return (
          <div key={key}>
            <div
              className={`tree-row ${n.is_problem_line ? "problem" : ""}`}
              style={{ paddingLeft: 8 + depth * 16 }}
            >
              <button
                className="tree-toggle"
                disabled={!hasKids}
                onClick={() => hasKids && toggle(key)}
              >
                {hasKids ? (isCollapsed ? "▸" : "▾") : "·"}
              </button>
              <button
                className="tree-move-btn"
                onClick={() => onSelectPath(path, n.position_key)}
                title="Jump to this position"
              >
                <span style={{ fontWeight: 700 }}>{n.move_san}</span>
                {n.is_problem_line && (
                  <AlertTriangle size={12} color="#e58f2a" style={{ marginLeft: 4 }} />
                )}
              </button>
              <span className="num" style={{ fontSize: 11.5, color: "var(--text-muted)", minWidth: 66 }}>
                {n.games} ({n.share_pct.toFixed(0)}%)
              </span>
              <div className="wdl-bar" style={{ width: 64 }}>
                <div className="wdl-w" style={{ width: `${(n.wins / total) * 100}%` }} />
                <div className="wdl-d" style={{ width: `${(n.draws / total) * 100}%` }} />
                <div className="wdl-l" style={{ width: `${(n.losses / total) * 100}%` }} />
              </div>
              <span className="num" style={{ fontSize: 11.5, minWidth: 40, textAlign: "right" }}>
                {n.score_pct.toFixed(0)}%
              </span>
              <span className="num" style={{ fontSize: 11.5, color: "var(--text-dim)", minWidth: 40, textAlign: "right" }}>
                {n.avg_eval_cp !== null ? formatEval(n.avg_eval_cp, null) : "—"}
              </span>
            </div>
            {hasKids && !isCollapsed && (
              <SubtreeRows
                nodes={n.children}
                depth={depth + 1}
                ancestors={path}
                onSelectPath={onSelectPath}
              />
            )}
          </div>
        );
      })}
    </>
  );
}

export function OpeningExplorerView({
  settings,
  engineName,
  refreshToken,
  onOpenGame,
  onToast,
}: OpeningExplorerViewProps) {
  const [history, setHistory] = useState<HistStep[]>([
    { fen: START_FEN, san: null, uci: null, lastMove: null },
  ]);
  const [histIdx, setHistIdx] = useState(0);
  const [perspective, setPerspective] = useState<"white" | "black" | "both">("white");
  const [orientation, setOrientation] = useState<"white" | "black">("white");
  const [showFenInput, setShowFenInput] = useState(false);
  const [fenInput, setFenInput] = useState("");
  const [fenError, setFenError] = useState<string | null>(null);
  const [player, setPlayer] = useState("");
  const [envFilter, setEnvFilter] = useState("all");
  const [tcFilter, setTcFilter] = useState("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const [rightTab, setRightTab] = useState<"explorer" | "tree" | "engine" | "games">("explorer");
  const [posData, setPosData] = useState<OpeningPositionResponse | null>(null);
  const [subtreeData, setSubtreeData] = useState<SubtreeResponse | null>(null);
  const [mastersData, setMastersData] = useState<MastersResponse | null>(null);
  const [maxDepth, setMaxDepth] = useState(4);
  const [minGames, setMinGames] = useState(2);

  const [showBook, setShowBook] = useState(true);
  const [engineEnabled, setEngineEnabled] = useState(false);
  const [previewArrow, setPreviewArrow] = useState<[string, string] | null>(null);
  const [boardSize, setBoardSize] = useState(500);
  const stageRef = useRef<HTMLDivElement | null>(null);

  const currentStep = history[histIdx] || history[0];
  const currentFen = currentStep.fen;

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const updateSize = () => {
      const availW = el.clientWidth - 44;
      const availH = el.clientHeight - 108;
      setBoardSize(Math.max(300, Math.min(760, Math.floor(Math.min(availW, availH)))));
    };
    updateSize();
    const ro = new ResizeObserver(updateSize);
    ro.observe(el);
    window.addEventListener("resize", updateSize);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", updateSize);
    };
  }, []);

  // Auto-flip board when switching As White / As Black (leave orientation untouched on Both)
  useEffect(() => {
    if (perspective === "white" || perspective === "black") {
      setOrientation(perspective);
    }
  }, [perspective]);

  const commonFilters = useMemo(
    () => ({
      player: player || undefined,
      perspective,
      environment: envFilter,
      time_class: tcFilter,
      date_from: dateFrom || undefined,
      date_to: dateTo || undefined,
    }),
    [player, perspective, envFilter, tcFilter, dateFrom, dateTo]
  );

  // Fetch current position stats
  useEffect(() => {
    let cancelled = false;
    api
      .getOpeningPosition({ fen: currentFen, ...commonFilters })
      .then((res) => {
        if (!cancelled) setPosData(res);
      })
      .catch((err) => {
        if (!cancelled) onToast((err as Error).message, true);
      });
    return () => {
      cancelled = true;
    };
  }, [currentFen, commonFilters, refreshToken, onToast]);

  // Fetch subtree when Tree tab active
  useEffect(() => {
    if (rightTab !== "tree") return;
    let cancelled = false;
    api
      .getOpeningSubtree({
        fen: currentFen,
        max_depth: maxDepth,
        min_games: minGames,
        max_nodes: 400,
        ...commonFilters,
      })
      .then((res) => {
        if (!cancelled) setSubtreeData(res);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [rightTab, currentFen, maxDepth, minGames, commonFilters, refreshToken]);

  // Fetch opt-in Masters DB
  useEffect(() => {
    if (!settings.use_lichess_explorer || rightTab !== "explorer") {
      setMastersData(null);
      return;
    }
    let cancelled = false;
    api
      .getOpeningMasters(currentFen)
      .then((res) => {
        if (!cancelled) setMastersData(res);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [settings.use_lichess_explorer, rightTab, currentFen]);

  const legalInfo = useMemo(() => {
    const ch = new Chess(currentFen);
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
  }, [currentFen]);

  const playMoveFromCurrent = useCallback(
    (from: string, to: string, promo?: string) => {
      const ch = new Chess(currentFen);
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
      const step: HistStep = {
        fen: ch.fen(),
        san: mv.san,
        uci: `${mv.from}${mv.to}${mv.promotion || ""}`,
        lastMove: [mv.from, mv.to],
      };
      setHistory((prev) => [...prev.slice(0, histIdx + 1), step]);
      setHistIdx((i) => i + 1);
      setPreviewArrow(null);
      playMoveSound({ san: mv.san, enabled: settings.sound_enabled });
    },
    [currentFen, histIdx, settings.sound_enabled]
  );

  const jumpToPositionKey = useCallback(
    (posKey: string) => {
      const parts = posKey.trim().split(/\s+/);
      const rawFen = parts.length >= 6 ? posKey.trim() : `${parts.slice(0, 4).join(" ")} 0 1`;
      try {
        const ch = new Chess(rawFen);
        setHistory([{ fen: ch.fen(), san: null, uci: null, lastMove: null }]);
        setHistIdx(0);
        setPreviewArrow(null);
        setRightTab("explorer");
      } catch {
        onToast("Could not load position.", true);
      }
    },
    [onToast]
  );

  const jumpToSubtreePath = useCallback(
    (path: SubtreeAncestor[], fallbackPosKey: string) => {
      if (!path.length) {
        jumpToPositionKey(fallbackPosKey);
        return;
      }
      try {
        const ch = new Chess(currentFen);
        const appended: HistStep[] = [];
        for (const node of path) {
          const from = node.move_uci.slice(0, 2);
          const to = node.move_uci.slice(2, 4);
          const promotion = node.move_uci.slice(4) || undefined;
          const mv = ch.move({ from, to, promotion });
          if (!mv) throw new Error(`Illegal move ${node.move_uci}`);
          appended.push({
            fen: ch.fen(),
            san: mv.san || node.move_san,
            uci: `${mv.from}${mv.to}${mv.promotion || ""}`,
            lastMove: [mv.from, mv.to],
          });
        }
        const nextHistory = [...history.slice(0, histIdx + 1), ...appended];
        setHistory(nextHistory);
        setHistIdx(nextHistory.length - 1);
        setPreviewArrow(null);
        setRightTab("explorer");
      } catch {
        jumpToPositionKey(fallbackPosKey);
      }
    },
    [currentFen, history, histIdx, jumpToPositionKey]
  );

  // Top-3 played move arrows (green for user turn, blue for opponent responses)
  const shapes = useMemo<DrawShape[]>(() => {
    if (previewArrow) {
      return [{ orig: previewArrow[0] as Key, dest: previewArrow[1] as Key, brush: "yellow" }];
    }
    if (!posData) return [];
    const brush =
      perspective === "both"
        ? posData.turn === "white"
          ? "green"
          : "blue"
        : posData.turn === perspective
          ? "green"
          : "blue";
    return posData.moves
      .slice(0, 3)
      .map((m) => uciToPair(m.move_uci))
      .filter((p): p is [string, string] => p !== null)
      .map((p) => ({ orig: p[0] as Key, dest: p[1] as Key, brush }));
  }, [posData, perspective, previewArrow]);

  const handleCopyFen = async () => {
    try {
      await navigator.clipboard.writeText(currentFen);
      onToast("FEN copied.");
    } catch {
      onToast("Clipboard unavailable.", true);
    }
  };

  const handleApplyFen = () => {
    const trimmed = fenInput.trim();
    if (!trimmed) {
      setFenError("Enter a valid FEN string.");
      return;
    }
    try {
      const ch = new Chess(trimmed);
      setHistory([{ fen: ch.fen(), san: null, uci: null, lastMove: null }]);
      setHistIdx(0);
      setPreviewArrow(null);
      setFenError(null);
      setShowFenInput(false);
      onToast("Position loaded from FEN.");
    } catch (err) {
      setFenError((err as Error).message || "Invalid FEN.");
    }
  };

  const sum = posData?.summary;
  const sumTot = sum ? Math.max(1, sum.white_wins + sum.draws + sum.black_wins) : 1;

  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", minHeight: 0, overflow: "hidden" }}>
      {/* Top Filter Bar */}
      <div
        style={{
          padding: "8px 14px",
          borderBottom: "1px solid var(--border)",
          background: "#21201d",
          display: "flex",
          alignItems: "center",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <input
          className="input"
          style={{ width: 155, padding: "5px 8px" }}
          placeholder={settings.my_usernames[0] ? `Default: ${settings.my_usernames[0]}` : "Player name"}
          value={player}
          onChange={(e) => setPlayer(e.target.value)}
        />
        <div style={{ display: "flex", gap: 2 }}>
          <button
            className={`btn btn-sm ${perspective === "white" ? "btn-primary" : ""}`}
            onClick={() => setPerspective("white")}
          >
            As White
          </button>
          <button
            className={`btn btn-sm ${perspective === "black" ? "btn-primary" : ""}`}
            onClick={() => setPerspective("black")}
          >
            As Black
          </button>
          <button
            className={`btn btn-sm ${perspective === "both" ? "btn-primary" : ""}`}
            onClick={() => setPerspective("both")}
          >
            Both
          </button>
        </div>
        <select className="select" style={{ padding: "5px 8px" }} value={envFilter} onChange={(e) => setEnvFilter(e.target.value)}>
          <option value="all">Online + OTB</option>
          <option value="online">Online only</option>
          <option value="otb">OTB only</option>
        </select>
        <select className="select" style={{ padding: "5px 8px" }} value={tcFilter} onChange={(e) => setTcFilter(e.target.value)}>
          <option value="all">All speeds</option>
          <option value="bullet">Bullet</option>
          <option value="blitz">Blitz</option>
          <option value="rapid">Rapid</option>
          <option value="classical">Classical</option>
          <option value="correspondence">Correspondence</option>
        </select>
        <input type="date" className="input" style={{ padding: "4px 6px" }} value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} title="From date" />
        <input type="date" className="input" style={{ padding: "4px 6px" }} value={dateTo} onChange={(e) => setDateTo(e.target.value)} title="To date" />
      </div>

      {/* Main Split Workspace */}
      <div className="openings-layout">
        <div className="board-stage" ref={stageRef}>
          <div className="board-column" style={{ width: boardSize }}>
            {/* Breadcrumb bar */}
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 4,
                overflowX: "auto",
                padding: "2px 0",
                minHeight: 24,
                fontSize: 12.5,
              }}
            >
              <button
                className={`btn btn-sm btn-ghost ${histIdx === 0 ? "active" : ""}`}
                style={{ padding: "2px 6px" }}
                onClick={() => { setHistIdx(0); setPreviewArrow(null); }}
              >
                Start
              </button>
              {history.slice(1).map((step, i) => {
                const idx = i + 1;
                const moveNo = Math.ceil(idx / 2);
                const label = idx % 2 === 1 ? `${moveNo}. ${step.san}` : step.san;
                return (
                  <button
                    key={idx}
                    className={`btn btn-sm btn-ghost ${histIdx === idx ? "active" : ""}`}
                    style={{
                      padding: "2px 6px",
                      color: histIdx === idx ? "#fff" : undefined,
                      background: histIdx === idx ? "var(--surface)" : undefined,
                    }}
                    onClick={() => { setHistIdx(idx); setPreviewArrow(null); }}
                  >
                    {label}
                  </button>
                );
              })}
            </div>

            <ChessBoard
              fen={currentFen}
              size={boardSize}
              orientation={orientation}
              theme={settings.board_theme}
              lastMove={currentStep.lastMove}
              check={legalInfo.inCheck}
              shapes={shapes}
              interactive
              turnColor={legalInfo.turn}
              movableDests={legalInfo.dests}
              onMove={(from, to, promo) => playMoveFromCurrent(from, to, promo)}
            />

            <div className="controls-bar">
              <div className="controls-group">
                <button className="icon-btn" title="Reset to start" onClick={() => { setHistory([{ fen: START_FEN, san: null, uci: null, lastMove: null }]); setHistIdx(0); setPreviewArrow(null); }}>
                  <ChevronFirst size={17} />
                </button>
                <button className="icon-btn" title="Back" disabled={histIdx === 0} onClick={() => { setHistIdx((i) => Math.max(0, i - 1)); setPreviewArrow(null); }}>
                  <ChevronLeft size={17} />
                </button>
                <button className="icon-btn" title="Forward" disabled={histIdx >= history.length - 1} onClick={() => { setHistIdx((i) => Math.min(history.length - 1, i + 1)); setPreviewArrow(null); }}>
                  <ChevronRight size={17} />
                </button>
              </div>
              <div className="controls-group">
                <button className="btn btn-sm btn-ghost" onClick={handleCopyFen}>
                  <Copy size={13} />
                  Copy FEN
                </button>
                <div className="fen-popover">
                  <button
                    className={`btn btn-sm btn-ghost ${showFenInput ? "active" : ""}`}
                    onClick={() => {
                      setShowFenInput((open) => {
                        const next = !open;
                        if (next) {
                          setFenInput(currentFen);
                          setFenError(null);
                        }
                        return next;
                      });
                    }}
                  >
                    Set FEN
                  </button>
                  {showFenInput && (
                    <div className="fen-popover-panel">
                      <input
                        className="input"
                        placeholder="Paste FEN..."
                        value={fenInput}
                        autoFocus
                        onChange={(e) => {
                          setFenInput(e.target.value);
                          if (fenError) setFenError(null);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") handleApplyFen();
                          if (e.key === "Escape") {
                            setShowFenInput(false);
                            setFenError(null);
                          }
                        }}
                      />
                      {fenError && <div className="fen-popover-error">{fenError}</div>}
                      <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                        <button
                          className="btn btn-sm btn-ghost"
                          onClick={() => {
                            setShowFenInput(false);
                            setFenError(null);
                          }}
                        >
                          Cancel
                        </button>
                        <button className="btn btn-sm btn-primary" onClick={handleApplyFen}>
                          Load
                        </button>
                      </div>
                    </div>
                  )}
                </div>
                <button className="icon-btn" title="Flip board" onClick={() => setOrientation((o) => (o === "white" ? "black" : "white"))}>
                  <FlipVertical2 size={16} />
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Right Column */}
        <aside className="side-panel">
          <div className="panel-tabs">
            <button className={`panel-tab ${rightTab === "explorer" ? "active" : ""}`} onClick={() => setRightTab("explorer")}>
              Explorer
            </button>
            <button className={`panel-tab ${rightTab === "tree" ? "active" : ""}`} onClick={() => setRightTab("tree")}>
              Tree
            </button>
            <button className={`panel-tab ${rightTab === "engine" ? "active" : ""}`} onClick={() => { setRightTab("engine"); setEngineEnabled(true); }}>
              Engine
            </button>
            <button className={`panel-tab ${rightTab === "games" ? "active" : ""}`} onClick={() => setRightTab("games")}>
              Games{posData ? ` (${posData.summary.games})` : ""}
            </button>
          </div>

          {rightTab === "explorer" && (
            <div className="panel-body">
              {/* Pinned Position Header + Engine Shortcut (never pushed below fold!) */}
              <div style={{ padding: "10px 12px", borderBottom: "1px solid var(--border)", background: "#23211e", display: "flex", flexDirection: "column", gap: 6 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
                  <div style={{ fontWeight: 700, fontSize: 13.5 }}>
                    {posData?.eco ? `${posData.eco} · ` : ""}
                    {posData?.opening_name || (histIdx === 0 ? "Starting Position" : "Custom / Out of Book")}
                  </div>
                  <span className="num" style={{ fontSize: 12, color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                    {sum?.games ?? 0} game{sum?.games === 1 ? "" : "s"}
                  </span>
                </div>
                {sum && sum.games > 0 && (
                  <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                    <div className="wdl-bar" style={{ flex: 1, width: "auto", height: 8 }}>
                      <div className="wdl-w" style={{ width: `${(sum.white_wins / sumTot) * 100}%` }} />
                      <div className="wdl-d" style={{ width: `${(sum.draws / sumTot) * 100}%` }} />
                      <div className="wdl-l" style={{ width: `${(sum.black_wins / sumTot) * 100}%` }} />
                    </div>
                    <span className="num" style={{ fontSize: 12, fontWeight: 700 }}>
                      {sum.score_pct.toFixed(1)}%
                    </span>
                    {sum.avg_eval_cp !== null && (
                      <span className="num" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                        {formatEval(sum.avg_eval_cp, null)}
                      </span>
                    )}
                  </div>
                )}
              </div>

              {/* Compact Pinned Engine Strip when enabled */}
              <div style={{ borderBottom: "1px solid var(--border)", maxHeight: engineEnabled ? 175 : 46, overflowY: "auto", flexShrink: 0 }}>
                <EnginePanel
                  fen={currentFen}
                  enabled={engineEnabled}
                  onToggle={setEngineEnabled}
                  engineName={engineName}
                  onPreviewLine={(uciLine) =>
                    setPreviewArrow(uciLine.length > 0 ? uciToPair(uciLine[0]) : null)
                  }
                />
              </div>

              <div className="panel-scroll" style={{ gap: 10 }}>

              {/* Played Moves Table */}
              <div>
                <div className="section-label">
                  {perspective === "both"
                    ? "Played Moves"
                    : posData?.turn === perspective
                      ? "Your Moves"
                      : "Opponent Responses"}
                </div>
                {posData && posData.moves.length > 0 ? (
                  <div style={{ border: "1px solid var(--border)", borderRadius: 4, overflow: "hidden" }}>
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Move</th>
                          <th>Games</th>
                          <th>W / D / L</th>
                          <th style={{ textAlign: "right" }}>Score</th>
                          <th style={{ textAlign: "right" }}>Eval</th>
                        </tr>
                      </thead>
                      <tbody>
                        {posData.moves.map((m) => {
                          const tot = Math.max(1, m.white_wins + m.draws + m.black_wins);
                          return (
                            <tr
                              key={m.move_uci}
                              style={{ cursor: "pointer" }}
                              onClick={() => playMoveFromCurrent(m.move_uci.slice(0, 2), m.move_uci.slice(2, 4), m.move_uci.slice(4) || undefined)}
                              onMouseEnter={() => setPreviewArrow(uciToPair(m.move_uci))}
                              onMouseLeave={() => setPreviewArrow(null)}
                            >
                              <td>
                                <span style={{ fontWeight: 700 }}>{m.move_san}</span>
                                {m.mistake_count > 0 && (
                                  <span style={{ marginLeft: 5, fontSize: 10.5, color: "#e58f2a" }} className="num">
                                    {m.mistake_count}!
                                  </span>
                                )}
                              </td>
                              <td className="num">
                                {m.games}{" "}
                                <span style={{ color: "var(--text-dim)", fontSize: 11 }}>
                                  ({m.share_pct.toFixed(0)}%)
                                </span>
                              </td>
                              <td>
                                <div className="wdl-bar" style={{ width: 64 }}>
                                  <div className="wdl-w" style={{ width: `${(m.white_wins / tot) * 100}%` }} />
                                  <div className="wdl-d" style={{ width: `${(m.draws / tot) * 100}%` }} />
                                  <div className="wdl-l" style={{ width: `${(m.black_wins / tot) * 100}%` }} />
                                </div>
                              </td>
                              <td className="num" style={{ textAlign: "right", fontWeight: 600 }}>
                                {m.score_pct.toFixed(0)}%
                              </td>
                              <td className="num" style={{ textAlign: "right", color: "var(--text-muted)" }}>
                                {m.avg_eval_cp !== null ? formatEval(m.avg_eval_cp, null) : "—"}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div style={{ color: "var(--text-dim)", fontSize: 12, padding: "10px 4px" }}>
                    No games in your library match this position yet.
                  </div>
                )}
              </div>

              {/* ECO Theory Continuations */}
              {posData && posData.book_continuations.length > 0 && (
                <div>
                  <button
                    className="btn btn-sm btn-ghost"
                    style={{ padding: "2px 0", marginBottom: 4 }}
                    onClick={() => setShowBook((v) => !v)}
                  >
                    {showBook ? "▾" : "▸"} ECO Theory Moves ({posData.book_continuations.length})
                  </button>
                  {showBook && (
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                      {posData.book_continuations.map((b) => (
                        <button
                          key={b.move_uci}
                          className="btn btn-sm"
                          title={`${b.eco} ${b.name}`}
                          onClick={() => playMoveFromCurrent(b.move_uci.slice(0, 2), b.move_uci.slice(2, 4), b.move_uci.slice(4) || undefined)}
                        >
                          <strong>{b.move_san}</strong>
                          <span style={{ color: "var(--text-dim)", fontSize: 11 }}>{b.eco}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Optional Masters DB */}
              {settings.use_lichess_explorer && mastersData && mastersData.available && mastersData.moves.length > 0 && (
                <div>
                  <div className="section-label">Lichess Masters DB</div>
                  <div style={{ border: "1px solid var(--border)", borderRadius: 4, overflow: "hidden" }}>
                    <table className="data-table">
                      <tbody>
                        {mastersData.moves.slice(0, 6).map((m) => {
                          const tot = Math.max(1, m.white + m.draws + m.black);
                          return (
                            <tr
                              key={m.uci}
                              style={{ cursor: "pointer" }}
                              onClick={() => playMoveFromCurrent(m.uci.slice(0, 2), m.uci.slice(2, 4), m.uci.slice(4) || undefined)}
                            >
                              <td style={{ fontWeight: 700 }}>{m.san}</td>
                              <td className="num" style={{ color: "var(--text-muted)" }}>{tot.toLocaleString()}</td>
                              <td>
                                <div className="wdl-bar" style={{ width: 64 }}>
                                  <div className="wdl-w" style={{ width: `${(m.white / tot) * 100}%` }} />
                                  <div className="wdl-d" style={{ width: `${(m.draws / tot) * 100}%` }} />
                                  <div className="wdl-l" style={{ width: `${(m.black / tot) * 100}%` }} />
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              </div>
            </div>
          )}

          {rightTab === "engine" && (
            <EnginePanel
              fen={currentFen}
              enabled={engineEnabled}
              onToggle={setEngineEnabled}
              engineName={engineName}
              onPreviewLine={(uciLine) =>
                setPreviewArrow(uciLine.length > 0 ? uciToPair(uciLine[0]) : null)
              }
            />
          )}

          {rightTab === "tree" && (
            <div className="panel-body">
              <div style={{ padding: "8px 12px", borderBottom: "1px solid var(--border)", display: "flex", gap: 8, alignItems: "center", justifyContent: "space-between", background: "#23211e" }}>
                <div style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 12 }}>
                  <span style={{ color: "var(--text-muted)" }}>Depth</span>
                  <select className="select" style={{ padding: "3px 6px" }} value={maxDepth} onChange={(e) => setMaxDepth(Number(e.target.value))}>
                    <option value={2}>2</option>
                    <option value={4}>4</option>
                    <option value={6}>6</option>
                    <option value={8}>8</option>
                  </select>
                  <span style={{ color: "var(--text-muted)" }}>Min games</span>
                  <select className="select" style={{ padding: "3px 6px" }} value={minGames} onChange={(e) => setMinGames(Number(e.target.value))}>
                    <option value={1}>1</option>
                    <option value={2}>2</option>
                    <option value={3}>3</option>
                    <option value={5}>5</option>
                  </select>
                </div>
                <span className="num" style={{ fontSize: 11.5, color: "var(--text-dim)" }}>
                  {subtreeData?.node_count ?? 0} nodes
                </span>
              </div>
              <div className="panel-scroll" style={{ padding: 6, gap: 2 }}>
                {subtreeData && subtreeData.children.length > 0 ? (
                  <SubtreeRows
                    nodes={subtreeData.children}
                    depth={0}
                    ancestors={[]}
                    onSelectPath={jumpToSubtreePath}
                  />
                ) : (
                  <div style={{ color: "var(--text-dim)", fontSize: 12, padding: 14, textAlign: "center" }}>
                    No continuations meet the minimum games threshold.
                  </div>
                )}
              </div>
            </div>
          )}

          {rightTab === "games" && (
            <div className="panel-scroll" style={{ padding: 0 }}>
              {posData && posData.games.length > 0 ? (
                <table className="data-table">
                  <tbody>
                    {posData.games.map((g) => (
                      <tr
                        key={g.game_id}
                        style={{ cursor: "pointer" }}
                        onClick={() => onOpenGame(g.game_id, g.hit_ply)}
                      >
                        <td>
                          <div style={{ fontWeight: 600 }}>
                            {g.white} <span style={{ color: "var(--text-dim)", fontWeight: 400 }}>vs</span> {g.black}
                          </div>
                          <div className="num" style={{ fontSize: 11.5, color: "var(--text-dim)" }}>
                            {g.date} · {g.environment.toUpperCase()} · {g.time_class} · ply {g.hit_ply}
                          </div>
                        </td>
                        <td className="num" style={{ textAlign: "right", fontWeight: 700 }}>
                          {g.result}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <div style={{ color: "var(--text-dim)", fontSize: 12, padding: 20, textAlign: "center" }}>
                  No matching games found for this position.
                </div>
              )}
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
