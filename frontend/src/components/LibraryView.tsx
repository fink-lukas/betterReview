import { useCallback, useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  PanelRightClose,
  PanelRightOpen,
  Play,
  Search,
  SlidersHorizontal,
  Square,
  Star,
  Tag,
  Trash2,
  Upload,
} from "lucide-react";
import { api } from "../api";
import type {
  AnalysisProgress,
  GamePatch,
  GameRecord,
  LibraryQueryParams,
  LibraryStats,
  Settings,
} from "../types";
import { ChessBoard } from "./ChessBoard";
import { EvalGraph } from "./EvalGraph";

interface LibraryViewProps {
  totalGamesCount: number;
  progressMap: Record<string, AnalysisProgress>;
  settings: Settings;
  refreshToken: number;
  onOpenGame: (gameId: string, initialPly?: number) => void;
  onAnalyzeBatch: (gameIds: string[], preset: string) => void;
  onPatchGame: (gameId: string, patch: GamePatch) => Promise<void>;
  onDeleteGame: (gameId: string) => void;
  onDeleteBatch?: (gameIds: string[]) => Promise<void> | void;
  onOpenImport: () => void;
  onLoadSample: () => void;
  onToast: (msg: string, isError?: boolean) => void;
}

const PAGE_SIZE = 100;
type SmartPreset = "all" | "pending" | "wins" | "losses" | "blunders" | "brilliant" | "starred" | "otb";

const SMART_PRESETS: Array<{ key: SmartPreset; label: string }> = [
  { key: "all", label: "All Games" },
  { key: "pending", label: "Needs Review" },
  { key: "wins", label: "Wins" },
  { key: "losses", label: "Losses" },
  { key: "blunders", label: "Blunders ??" },
  { key: "brilliant", label: "Brilliant !!" },
  { key: "starred", label: "Starred" },
  { key: "otb", label: "OTB" },
];

function formatShortDate(playedAt: string | null | undefined, dateFallback: string): string {
  if (playedAt && playedAt.length >= 10) return playedAt.slice(0, 10);
  if (dateFallback) return dateFallback.replace(/\./g, "-");
  return "—";
}

function matchedSideForUser(g: GameRecord, myUsernames: string[]): "white" | "black" | null {
  if (!myUsernames.length) return null;
  const lower = myUsernames.map((u) => u.trim().toLowerCase());
  const isW = lower.includes(g.white.toLowerCase());
  const isB = lower.includes(g.black.toLowerCase());
  if (isW === isB) return null;
  return isW ? "white" : "black";
}

function outcomeBadgeForUser(
  g: GameRecord,
  myUsernames: string[]
): { label: string; color: string } | null {
  const side = matchedSideForUser(g, myUsernames);
  if (!side) return null;
  if (g.result === "1/2-1/2") return { label: "D", color: "#9e9b95" };
  const won = (side === "white" && g.result === "1-0") || (side === "black" && g.result === "0-1");
  return won
    ? { label: "W", color: "#81b64c" }
    : { label: "L", color: "#ca3431" };
}

function downloadTextFile(filename: string, text: string) {
  const blob = new Blob([text], { type: "application/x-chess-pgn;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function LibraryView({
  totalGamesCount,
  progressMap,
  settings,
  refreshToken,
  onOpenGame,
  onAnalyzeBatch,
  onPatchGame,
  onDeleteGame,
  onDeleteBatch,
  onOpenImport,
  onLoadSample,
  onToast,
}: LibraryViewProps) {
  const [preset, setPreset] = useState<SmartPreset>("all");
  const [searchInput, setSearchInput] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [tcFilter, setTcFilter] = useState("all");
  const [envFilter, setEnvFilter] = useState("all");
  const [outcomeFilter, setOutcomeFilter] = useState("all");
  const [colorFilter, setColorFilter] = useState("all");
  const [showMore, setShowMore] = useState(false);

  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [ecoFilter, setEcoFilter] = useState("");
  const [minAcc, setMinAcc] = useState("");
  const [maxAcc, setMaxAcc] = useState("");
  const [starredOnly, setStarredOnly] = useState(false);
  const [hasBrilliant, setHasBrilliant] = useState(false);
  const [hasBlunders, setHasBlunders] = useState(false);

  const [sortBy, setSortBy] = useState("played_at");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [offset, setOffset] = useState(0);

  const [items, setItems] = useState<GameRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [stats, setStats] = useState<LibraryStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkTagInput, setBulkTagInput] = useState("");
  const [showBulkTag, setShowBulkTag] = useState(false);

  // Right-hand Game Inspector
  const [showInspector, setShowInspector] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth >= 1180 : true
  );
  const [inspectedId, setInspectedId] = useState<string | null>(null);
  const [inspectedGame, setInspectedGame] = useState<GameRecord | null>(null);
  const [inspNotes, setInspNotes] = useState("");
  const [inspTags, setInspTags] = useState("");

  useEffect(() => {
    const t = window.setTimeout(() => {
      setDebouncedSearch(searchInput);
      setOffset(0);
    }, 250);
    return () => window.clearTimeout(t);
  }, [searchInput]);

  const applySmartPreset = (p: SmartPreset) => {
    setPreset(p);
    setStatusFilter(p === "pending" ? "pending" : "all");
    setEnvFilter(p === "otb" ? "otb" : "all");
    setOutcomeFilter(p === "wins" ? "win" : p === "losses" ? "loss" : "all");
    setStarredOnly(p === "starred");
    setHasBrilliant(p === "brilliant");
    setHasBlunders(p === "blunders");
    setOffset(0);
  };

  const buildParams = useCallback((): LibraryQueryParams => ({
    search: debouncedSearch || undefined,
    status: statusFilter,
    time_class: tcFilter,
    environment: envFilter,
    outcome: outcomeFilter,
    color: colorFilter,
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
    eco: ecoFilter || undefined,
    min_acc: minAcc !== "" ? Number(minAcc) : undefined,
    max_acc: maxAcc !== "" ? Number(maxAcc) : undefined,
    starred: starredOnly ? true : undefined,
    has_brilliant: hasBrilliant ? true : undefined,
    min_blunders: hasBlunders ? 1 : undefined,
    sort_by: sortBy,
    sort_dir: sortDir,
    limit: PAGE_SIZE,
    offset,
  }), [
    debouncedSearch, statusFilter, tcFilter, envFilter, outcomeFilter, colorFilter,
    dateFrom, dateTo, ecoFilter, minAcc, maxAcc, starredOnly, hasBrilliant, hasBlunders,
    sortBy, sortDir, offset,
  ]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.listGames(buildParams());
      setItems(res.items);
      setTotal(res.total);
      setStats(res.stats ?? null);
      if (res.items.length > 0 && (!inspectedId || !res.items.some((g) => g.id === inspectedId))) {
        setInspectedId(res.items[0].id);
      } else if (res.items.length === 0) {
        setInspectedId(null);
      }
    } catch (err) {
      onToast((err as Error).message, true);
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [buildParams, onToast]);

  useEffect(() => {
    load();
  }, [load, refreshToken]);

  // Fetch full game details for Inspector mini-board & EvalGraph
  useEffect(() => {
    if (!inspectedId || !showInspector) {
      setInspectedGame(null);
      return;
    }
    let cancelled = false;
    api
      .getGame(inspectedId)
      .then((g) => {
        if (!cancelled) {
          setInspectedGame(g);
          setInspNotes(g.notes || "");
          setInspTags((g.tags || []).join(", "));
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [inspectedId, showInspector, refreshToken]);

  const handleSort = (col: string) => {
    setOffset(0);
    if (sortBy === col) setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    else {
      setSortBy(col);
      setSortDir(col === "eco" ? "asc" : "desc");
    }
  };

  const sortIcon = (col: string) =>
    sortBy === col ? (sortDir === "asc" ? <ArrowUp size={11} /> : <ArrowDown size={11} />) : null;

  const toggleSelect = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleAll = () => {
    if (selected.size === items.length && items.length > 0) setSelected(new Set());
    else setSelected(new Set(items.map((g) => g.id)));
  };

  const handleAnalyzeNext25 = async () => {
    try {
      const res = await api.analyzeFiltered({ ...buildParams(), limit: 25, preset: settings.preset });
      if (res.count === 0) onToast("No unanalyzed games match this filter.");
      else {
        onToast(`Queued ${res.count} unanalyzed game${res.count === 1 ? "" : "s"}.`);
        load();
      }
    } catch (err) {
      onToast((err as Error).message, true);
    }
  };

  const handleBulkEnv = async (environment: "online" | "otb") => {
    try {
      const ids = Array.from(selected);
      await api.bulkUpdateGames({ game_ids: ids, environment });
      onToast(`Marked ${ids.length} game${ids.length === 1 ? "" : "s"} as ${environment.toUpperCase()}.`);
      setSelected(new Set());
      load();
    } catch (err) {
      onToast((err as Error).message, true);
    }
  };

  const handleBulkAddTag = async () => {
    const tag = bulkTagInput.trim();
    if (!tag) return;
    try {
      const ids = Array.from(selected);
      await api.bulkUpdateGames({ game_ids: ids, add_tag: tag });
      onToast(`Tagged ${ids.length} games with "${tag}".`);
      setBulkTagInput("");
      setShowBulkTag(false);
      setSelected(new Set());
      load();
    } catch (err) {
      onToast((err as Error).message, true);
    }
  };

  const handleBulkExport = async () => {
    try {
      const ids = Array.from(selected);
      const res = await api.exportPgn(ids);
      downloadTextFile(`chess_games_${ids.length}.pgn`, res.pgn);
      onToast(`Exported ${res.count} games to PGN.`);
    } catch (err) {
      onToast((err as Error).message, true);
    }
  };

  const handleBulkDelete = async () => {
    const ids = Array.from(selected);
    if (!window.confirm(`Delete ${ids.length} selected game${ids.length === 1 ? "" : "s"}? This cannot be undone.`)) {
      return;
    }
    try {
      if (onDeleteBatch) {
        await onDeleteBatch(ids);
      } else {
        await api.bulkDeleteGames(ids);
        onToast(`Deleted ${ids.length} games.`);
      }
      setSelected(new Set());
      if (inspectedId && ids.includes(inspectedId)) setInspectedId(null);
      load();
    } catch (err) {
      onToast((err as Error).message, true);
    }
  };

  const resetFilter = (fn: () => void) => {
    fn();
    setPreset("all");
    setOffset(0);
  };

  if (!loading && totalGamesCount === 0 && total === 0 && !debouncedSearch && statusFilter === "all" && envFilter === "all") {
    return (
      <div className="empty-state">
        <div className="empty-title">Your library is empty</div>
        <div className="empty-sub">
          Import recent Chess.com or Lichess games, drop a PGN file, or load sample games to start analyzing locally.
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

  const startIdx = total === 0 ? 0 : offset + 1;
  const endIdx = Math.min(total, offset + items.length);
  const wdlTotal = stats ? Math.max(1, stats.wins + stats.draws + stats.losses) : 1;
  const activeAdvancedCount =
    (dateFrom ? 1 : 0) + (dateTo ? 1 : 0) + (ecoFilter ? 1 : 0) +
    (minAcc !== "" ? 1 : 0) + (maxAcc !== "" ? 1 : 0) +
    (starredOnly ? 1 : 0) + (hasBrilliant ? 1 : 0) + (hasBlunders ? 1 : 0);

  const inspLastPly =
    inspectedGame?.plies && inspectedGame.plies.length > 0
      ? inspectedGame.plies[inspectedGame.plies.length - 1]
      : null;

  return (
    <div className={`library-layout ${showInspector ? "" : "no-inspector"}`}>
      <div className="library-main">
        {/* Smart Preset Chips */}
        <div className="toolbar-row">
          <div className="preset-bar">
            {SMART_PRESETS.map((p) => (
              <button
                key={p.key}
                className={`preset-chip ${preset === p.key ? "active" : ""}`}
                onClick={() => applySmartPreset(p.key)}
              >
                {p.label}
              </button>
            ))}
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            <button className="btn btn-sm" onClick={handleAnalyzeNext25} title="Queue up to 25 pending games matching filters">
              <Play size={12} />
              Queue Next 25
            </button>
            <button className="btn btn-sm btn-primary" onClick={onOpenImport}>
              <Upload size={13} />
              Import
            </button>
            <button
              className="icon-btn"
              title={showInspector ? "Hide Inspector" : "Show Inspector"}
              onClick={() => setShowInspector((v) => !v)}
            >
              {showInspector ? <PanelRightClose size={16} /> : <PanelRightOpen size={16} />}
            </button>
          </div>
        </div>

        {/* Live Filtered Stats Strip */}
        {stats && (
          <div className="lib-stats-strip num">
            <div className="lib-stat"><strong>{stats.total}</strong> games</div>
            <div className="lib-stat">
              <div className="wdl-bar" style={{ width: 72 }}>
                <div className="wdl-w" style={{ width: `${(stats.wins / wdlTotal) * 100}%` }} />
                <div className="wdl-d" style={{ width: `${(stats.draws / wdlTotal) * 100}%` }} />
                <div className="wdl-l" style={{ width: `${(stats.losses / wdlTotal) * 100}%` }} />
              </div>
              <span>{stats.wins}W / {stats.draws}D / {stats.losses}L ({stats.win_rate.toFixed(0)}%)</span>
            </div>
            {stats.avg_accuracy !== null && (
              <div className="lib-stat">Avg Acc <strong>{stats.avg_accuracy.toFixed(1)}%</strong></div>
            )}
            {stats.avg_fide !== null && (
              <div className="lib-stat">Avg FIDE <strong>{stats.avg_fide}</strong></div>
            )}
            <div className="lib-stat">
              <strong>{stats.analyzed}</strong> analyzed · <strong>{stats.pending}</strong> pending
            </div>
            <div className="lib-stat" style={{ marginLeft: "auto" }}>
              <span style={{ color: "var(--cyan)" }}>{stats.total_brilliants}!!</span>
              <span style={{ color: "var(--danger)" }}>{stats.total_blunders}??</span>
            </div>
          </div>
        )}

        {/* Filter Bar */}
        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          <div style={{ position: "relative", display: "flex", alignItems: "center", flex: "1 1 200px", maxWidth: 260 }}>
            <Search size={14} style={{ position: "absolute", left: 9, color: "var(--text-dim)" }} />
            <input
              className="input"
              style={{ paddingLeft: 30, paddingTop: 5, paddingBottom: 5, width: "100%" }}
              placeholder="Search player, ECO, tags..."
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
            />
          </div>
          <select className="select" style={{ padding: "5px 8px" }} value={envFilter} onChange={(e) => resetFilter(() => setEnvFilter(e.target.value))}>
            <option value="all">All Env</option>
            <option value="online">Online</option>
            <option value="otb">OTB</option>
          </select>
          <select className="select" style={{ padding: "5px 8px" }} value={tcFilter} onChange={(e) => resetFilter(() => setTcFilter(e.target.value))}>
            <option value="all">All speeds</option>
            <option value="bullet">Bullet</option>
            <option value="blitz">Blitz</option>
            <option value="rapid">Rapid</option>
            <option value="classical">Classical</option>
            <option value="correspondence">Correspondence</option>
          </select>
          <select className="select" style={{ padding: "5px 8px" }} value={statusFilter} onChange={(e) => resetFilter(() => setStatusFilter(e.target.value))}>
            <option value="all">All statuses</option>
            <option value="completed">Analyzed</option>
            <option value="analyzing">Analyzing</option>
            <option value="pending">Pending</option>
            <option value="failed">Failed</option>
          </select>
          <select className="select" style={{ padding: "5px 8px" }} value={colorFilter} onChange={(e) => resetFilter(() => setColorFilter(e.target.value))}>
            <option value="all">Both colors</option>
            <option value="white">As White</option>
            <option value="black">As Black</option>
          </select>
          <button
            className={`btn btn-sm ${showMore || activeAdvancedCount > 0 ? "btn-primary" : ""}`}
            onClick={() => setShowMore((s) => !s)}
          >
            <SlidersHorizontal size={13} />
            More{activeAdvancedCount > 0 ? ` (${activeAdvancedCount})` : ""}
          </button>
        </div>

        {showMore && (
          <div className="card" style={{ padding: "8px 12px", display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
            <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12, color: "var(--text-muted)" }}>
              From
              <input type="date" className="input" style={{ padding: "4px 6px" }} value={dateFrom} onChange={(e) => resetFilter(() => setDateFrom(e.target.value))} />
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12, color: "var(--text-muted)" }}>
              To
              <input type="date" className="input" style={{ padding: "4px 6px" }} value={dateTo} onChange={(e) => resetFilter(() => setDateTo(e.target.value))} />
            </label>
            <input className="input" style={{ width: 70, padding: "4px 6px" }} placeholder="ECO" value={ecoFilter} onChange={(e) => resetFilter(() => setEcoFilter(e.target.value))} />
            <input className="input num" style={{ width: 72, padding: "4px 6px" }} type="number" placeholder="Min %" value={minAcc} onChange={(e) => resetFilter(() => setMinAcc(e.target.value))} />
            <input className="input num" style={{ width: 72, padding: "4px 6px" }} type="number" placeholder="Max %" value={maxAcc} onChange={(e) => resetFilter(() => setMaxAcc(e.target.value))} />
            <button
              className="btn btn-sm btn-ghost"
              onClick={() => {
                setDateFrom(""); setDateTo(""); setEcoFilter(""); setMinAcc(""); setMaxAcc("");
                applySmartPreset("all");
              }}
            >
              Reset all
            </button>
          </div>
        )}

        {/* Bulk Selection Action Bar */}
        {selected.size > 0 && (
          <div className="bulk-action-bar">
            <strong className="num">{selected.size} selected:</strong>
            <button
              className="btn btn-sm btn-primary"
              onClick={() => {
                onAnalyzeBatch(Array.from(selected), settings.preset);
                setSelected(new Set());
              }}
            >
              <Play size={12} /> Analyze
            </button>
            <button className="btn btn-sm" onClick={() => handleBulkEnv("otb")}>Mark OTB</button>
            <button className="btn btn-sm" onClick={() => handleBulkEnv("online")}>Mark Online</button>
            <button className="btn btn-sm" onClick={() => setShowBulkTag((v) => !v)}>
              <Tag size={12} /> Tag
            </button>
            {showBulkTag && (
              <span style={{ display: "inline-flex", gap: 4 }}>
                <input
                  className="input"
                  style={{ width: 110, padding: "3px 6px" }}
                  placeholder="tag name"
                  value={bulkTagInput}
                  onChange={(e) => setBulkTagInput(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && handleBulkAddTag()}
                />
                <button className="btn btn-sm btn-primary" onClick={handleBulkAddTag}>Add</button>
              </span>
            )}
            <button className="btn btn-sm" onClick={handleBulkExport}>
              <Download size={12} /> Export PGN
            </button>
            <button className="btn btn-sm btn-danger" style={{ marginLeft: "auto" }} onClick={handleBulkDelete}>
              <Trash2 size={12} /> Delete Selected ({selected.size})
            </button>
          </div>
        )}

        {/* Table Card (scrollable horizontally & vertically — zero silent clipping!) */}
        <div className="library-table-card">
          <div className="library-table-scroll">
            <table className="data-table library-table">
              <thead>
                <tr>
                  <th style={{ width: 30 }}>
                    <input type="checkbox" checked={items.length > 0 && selected.size === items.length} onChange={toggleAll} />
                  </th>
                  <th style={{ width: 24 }} />
                  <th style={{ cursor: "pointer" }} onClick={() => handleSort("played_at")}>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>Game {sortIcon("played_at")}</span>
                  </th>
                  <th style={{ cursor: "pointer" }} onClick={() => handleSort("eco")}>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>Opening {sortIcon("eco")}</span>
                  </th>
                  <th>Res</th>
                  <th>Type</th>
                  <th style={{ cursor: "pointer" }} onClick={() => handleSort("my_accuracy")}>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>Acc / FIDE {sortIcon("my_accuracy")}</span>
                  </th>
                  <th>Status</th>
                  <th style={{ textAlign: "right", width: 132 }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {loading && items.length === 0 && (
                  <tr>
                    <td colSpan={9} style={{ textAlign: "center", padding: "30px 12px", color: "var(--text-muted)" }}>
                      Loading games...
                    </td>
                  </tr>
                )}
                {!loading && items.length === 0 && (
                  <tr>
                    <td colSpan={9} style={{ textAlign: "center", padding: "30px 12px", color: "var(--text-muted)" }}>
                      No games match your filters.
                    </td>
                  </tr>
                )}
                {items.map((g) => {
                  const prog = progressMap[g.id] || g.progress;
                  const pct =
                    prog && prog.total_plies
                      ? Math.min(100, Math.round(((prog.current_ply || 0) / prog.total_plies) * 100))
                      : 0;
                  const mySide = matchedSideForUser(g, settings.my_usernames);
                  const outcome = outcomeBadgeForUser(g, settings.my_usernames);
                  const isAnalyzing = g.status === "analyzing" || prog?.status === "analyzing";
                  const hasAnyAcc = g.white_accuracy !== null || g.black_accuracy !== null;
                  const hasAnyFide = g.white_est_fide != null || g.black_est_fide != null;
                  const displayBlunders =
                    mySide === "white"
                      ? g.white_blunders ?? null
                      : mySide === "black"
                        ? g.black_blunders ?? null
                        : g.white_blunders !== null &&
                            g.white_blunders !== undefined &&
                            g.black_blunders !== null &&
                            g.black_blunders !== undefined
                          ? g.white_blunders + g.black_blunders
                          : null;
                  const isInspected = g.id === inspectedId && showInspector;
                  return (
                    <tr
                      key={g.id}
                      style={{ background: isInspected ? "#312e2a" : undefined, cursor: "pointer" }}
                      onClick={() => setInspectedId(g.id)}
                      onDoubleClick={() => onOpenGame(g.id)}
                    >
                      <td onClick={(e) => e.stopPropagation()}>
                        <input type="checkbox" checked={selected.has(g.id)} onChange={() => toggleSelect(g.id)} />
                      </td>
                      <td onClick={(e) => e.stopPropagation()}>
                        <button
                          className={`star-btn ${g.is_starred ? "active" : ""}`}
                          title={g.is_starred ? "Unstar" : "Star"}
                          onClick={() => onPatchGame(g.id, { is_starred: !g.is_starred })}
                        >
                          <Star size={14} fill={g.is_starred ? "currentColor" : "none"} />
                        </button>
                      </td>
                      <td style={{ maxWidth: 205, overflow: "hidden" }}>
                        <div
                          style={{ fontWeight: 600, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}
                          title={`${g.white} vs ${g.black}`}
                        >
                          {g.white} <span style={{ color: "var(--text-dim)", fontWeight: 400 }}>vs</span> {g.black}
                        </div>
                        <div style={{ fontSize: 11, color: "var(--text-dim)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }} className="num">
                          {formatShortDate(g.played_at, g.date)} · {Math.ceil((g.total_plies || 0) / 2)}m
                          {displayBlunders !== null ? ` · ${displayBlunders}??` : ""}
                          {g.tags && g.tags.length > 0 ? ` · #${g.tags[0]}` : ""}
                        </div>
                      </td>
                      <td style={{ maxWidth: 155, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        <span style={{ color: "var(--text-dim)" }}>{g.eco ? `${g.eco} ` : ""}</span>
                        <span title={g.opening_name || ""}>{g.opening_name || "—"}</span>
                      </td>
                      <td className="num" style={{ whiteSpace: "nowrap" }}>
                        <span style={{ fontWeight: 700 }}>{g.result}</span>
                        {outcome && (
                          <span
                            style={{
                              marginLeft: 5,
                              fontSize: 10,
                              fontWeight: 800,
                              padding: "1px 4px",
                              borderRadius: 3,
                              background: outcome.color,
                              color: "#141413",
                            }}
                          >
                            {outcome.label}
                          </span>
                        )}
                      </td>
                      <td style={{ whiteSpace: "nowrap" }} onClick={(e) => e.stopPropagation()}>
                        <button
                          className={`env-pill ${g.environment === "otb" ? "otb" : ""}`}
                          title="Click to toggle Online / OTB"
                          onClick={() => onPatchGame(g.id, { environment: g.environment === "otb" ? "online" : "otb" })}
                        >
                          {g.environment === "otb" ? "OTB" : "ON"} · {g.time_class.slice(0, 5)}
                        </button>
                      </td>
                      <td className="num" style={{ whiteSpace: "nowrap" }}>
                        {hasAnyAcc || hasAnyFide ? (
                          <div>
                            <div>
                              <span style={{ fontWeight: mySide === "white" ? 700 : 500, color: mySide === "white" ? "var(--text)" : "var(--text-muted)" }}>
                                {g.white_accuracy !== null ? `${g.white_accuracy.toFixed(0)}%` : "—"}
                              </span>
                              <span style={{ color: "var(--text-dim)" }}> / </span>
                              <span style={{ fontWeight: mySide === "black" ? 700 : 500, color: mySide === "black" ? "var(--text)" : "var(--text-muted)" }}>
                                {g.black_accuracy !== null ? `${g.black_accuracy.toFixed(0)}%` : "—"}
                              </span>
                            </div>
                            <div style={{ fontSize: 11, color: "var(--text-dim)" }}>
                              <span style={{ fontWeight: mySide === "white" ? 700 : 400, color: mySide === "white" ? "var(--text)" : undefined }}>
                                {g.white_est_fide ?? "—"}
                              </span>
                              <span> / </span>
                              <span style={{ fontWeight: mySide === "black" ? 700 : 400, color: mySide === "black" ? "var(--text)" : undefined }}>
                                {g.black_est_fide ?? "—"}
                              </span>
                            </div>
                          </div>
                        ) : (
                          <span style={{ color: "var(--text-dim)" }}>—</span>
                        )}
                      </td>
                      <td style={{ whiteSpace: "nowrap" }}>
                        {g.status === "completed" && <span className="status-pill done num">Done d{g.analysis_depth}</span>}
                        {(g.status === "analyzing" || prog?.status === "analyzing") && (
                          <span className="status-pill busy num">{pct}%</span>
                        )}
                        {g.status === "pending" && prog?.status !== "analyzing" && (
                          <span className="status-pill">Pending</span>
                        )}
                        {g.status === "failed" && <span className="status-pill fail" title={g.error_message || ""}>Failed</span>}
                      </td>
                      <td style={{ textAlign: "right", whiteSpace: "nowrap" }} onClick={(e) => e.stopPropagation()}>
                        <div style={{ display: "inline-flex", gap: 3 }}>
                          <button className="btn btn-sm" onClick={() => onOpenGame(g.id)}>Review</button>
                          {isAnalyzing ? (
                            <button
                              className="icon-btn"
                              style={{ width: 28, height: 28 }}
                              title="Cancel analysis"
                              onClick={() => {
                                api.cancelAnalysis(g.id).catch((err) => onToast((err as Error).message, true));
                              }}
                            >
                              <Square size={11} fill="currentColor" />
                            </button>
                          ) : (
                            <button className="icon-btn" style={{ width: 28, height: 28 }} title="Analyze" onClick={() => onAnalyzeBatch([g.id], settings.preset)}>
                              <Play size={13} />
                            </button>
                          )}
                          <button
                            className="icon-btn"
                            style={{ width: 28, height: 28 }}
                            title="Delete"
                            onClick={() => {
                              if (window.confirm(`Delete "${g.white} vs ${g.black}"? This cannot be undone.`)) {
                                onDeleteGame(g.id);
                              }
                            }}
                          >
                            <Trash2 size={13} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              padding: "7px 12px",
              borderTop: "1px solid var(--border)",
              background: "#22201d",
              fontSize: 12,
              color: "var(--text-muted)",
            }}
          >
            <span className="num">
              {total === 0 ? "0 games" : `Showing ${startIdx}–${endIdx} of ${total}`}
            </span>
            <div style={{ display: "flex", gap: 6 }}>
              <button className="btn btn-sm" disabled={offset === 0} onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}>
                <ChevronLeft size={14} /> Prev
              </button>
              <button className="btn btn-sm" disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset((o) => o + PAGE_SIZE)}>
                Next <ChevronRight size={14} />
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Right-hand Game Inspector */}
      {showInspector && (
        <aside className="library-inspector">
          {!inspectedGame ? (
            <div style={{ color: "var(--text-dim)", textAlign: "center", marginTop: 40 }}>
              Select a game row to inspect its final position, eval graph, notes, and actions.
            </div>
          ) : (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 700, fontSize: 14 }}>
                    {inspectedGame.white} vs {inspectedGame.black}
                  </div>
                  <div className="num" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                    {formatShortDate(inspectedGame.played_at, inspectedGame.date)} · {inspectedGame.result} · {inspectedGame.environment?.toUpperCase()} {inspectedGame.time_class}
                  </div>
                  {inspectedGame.opening_name && (
                    <div style={{ fontSize: 12, color: "var(--text-dim)", marginTop: 2 }}>
                      {inspectedGame.eco} {inspectedGame.opening_name}
                    </div>
                  )}
                </div>
                <button
                  className={`star-btn ${inspectedGame.is_starred ? "active" : ""}`}
                  onClick={() => onPatchGame(inspectedGame.id, { is_starred: !inspectedGame.is_starred })}
                >
                  <Star size={16} fill={inspectedGame.is_starred ? "currentColor" : "none"} />
                </button>
              </div>

              {inspLastPly && (
                <div style={{ display: "flex", justifyContent: "center" }}>
                  <ChessBoard
                    fen={inspLastPly.fen}
                    size={260}
                    orientation="white"
                    theme={settings.board_theme}
                    lastMove={
                      inspLastPly.uci && inspLastPly.uci.length >= 4
                        ? [inspLastPly.uci.slice(0, 2), inspLastPly.uci.slice(2, 4)]
                        : null
                    }
                    interactive={false}
                  />
                </div>
              )}

              {inspectedGame.status === "completed" && inspectedGame.summary && (
                <>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                    <div className="acc-box white" style={{ padding: 8 }}>
                      <span className="acc-player">{inspectedGame.white}</span>
                      <span className="acc-value num" style={{ fontSize: 22 }}>
                        {inspectedGame.white_accuracy?.toFixed(1) ?? "—"}%
                      </span>
                      <span className="acc-fide num">Est. {inspectedGame.white_est_fide ?? "—"}</span>
                    </div>
                    <div className="acc-box black" style={{ padding: 8 }}>
                      <span className="acc-player">{inspectedGame.black}</span>
                      <span className="acc-value num" style={{ fontSize: 22 }}>
                        {inspectedGame.black_accuracy?.toFixed(1) ?? "—"}%
                      </span>
                      <span className="acc-fide num">Est. {inspectedGame.black_est_fide ?? "—"}</span>
                    </div>
                  </div>
                  {inspectedGame.plies && inspectedGame.plies.length > 1 && (
                    <div style={{ border: "1px solid var(--border)", borderRadius: 4, overflow: "hidden" }}>
                      <EvalGraph
                        plies={inspectedGame.plies}
                        currentPly={inspectedGame.plies.length - 1}
                        middlegameStart={inspectedGame.middlegame_start_ply}
                        endgameStart={inspectedGame.endgame_start_ply}
                        onSelectPly={(ply) => onOpenGame(inspectedGame.id, ply)}
                      />
                    </div>
                  )}
                </>
              )}

              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <button className="btn btn-sm btn-primary" style={{ flex: 1 }} onClick={() => onOpenGame(inspectedGame.id)}>
                  Open in Review
                </button>
                <button className="btn btn-sm" onClick={() => onAnalyzeBatch([inspectedGame.id], settings.preset)}>
                  <Play size={12} /> {inspectedGame.status === "completed" ? "Re-run" : "Analyze"}
                </button>
                <button
                  className="btn btn-sm"
                  title="Copy PGN"
                  onClick={async () => {
                    if (inspectedGame.pgn) {
                      await navigator.clipboard.writeText(inspectedGame.pgn);
                      onToast("PGN copied.");
                    }
                  }}
                >
                  <Copy size={12} />
                </button>
              </div>

              <div className="field-row">
                <label className="field-label">Tags (comma-separated)</label>
                <input className="input" value={inspTags} onChange={(e) => setInspTags(e.target.value)} placeholder="tournament, endgame" />
              </div>
              <div className="field-row">
                <label className="field-label">Notes</label>
                <textarea className="textarea" rows={3} value={inspNotes} onChange={(e) => setInspNotes(e.target.value)} placeholder="Game observations..." />
              </div>
              <button
                className="btn btn-sm"
                onClick={async () => {
                  const tags = inspTags.split(",").map((t) => t.trim()).filter(Boolean);
                  await onPatchGame(inspectedGame.id, { tags, notes: inspNotes });
                  onToast("Saved notes & tags.");
                }}
              >
                Save Notes & Tags
              </button>
            </>
          )}
        </aside>
      )}
    </div>
  );
}
