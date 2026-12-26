import { useCallback, useEffect, useState } from "react";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Play, Search, SlidersHorizontal, Star, Trash2, Upload } from "lucide-react";
import { api } from "../api";
import type { AnalysisProgress, GamePatch, GameRecord, LibraryQueryParams, Settings } from "../types";

interface LibraryViewProps {
  totalGamesCount: number;
  progressMap: Record<string, AnalysisProgress>;
  settings: Settings;
  refreshToken: number;
  onOpenGame: (gameId: string) => void;
  onAnalyzeBatch: (gameIds: string[], preset: string) => void;
  onPatchGame: (gameId: string, patch: GamePatch) => Promise<void>;
  onDeleteGame: (gameId: string) => void;
  onOpenImport: () => void;
  onLoadSample: () => void;
  onToast: (msg: string, isError?: boolean) => void;
}

const PAGE_SIZE = 100;

function formatShortDate(playedAt: string | null | undefined, dateFallback: string): string {
  if (playedAt && playedAt.length >= 10) return playedAt.slice(0, 10);
  if (dateFallback) return dateFallback.replace(/\./g, "-");
  return "—";
}

function outcomeBadgeForUser(
  g: GameRecord,
  myUsernames: string[]
): { label: string; color: string } | null {
  if (!myUsernames.length) return null;
  const lower = myUsernames.map((u) => u.trim().toLowerCase());
  const isW = lower.includes(g.white.toLowerCase());
  const isB = lower.includes(g.black.toLowerCase());
  if (isW === isB) return null;
  if (g.result === "1/2-1/2") return { label: "D", color: "#9e9b95" };
  const won = (isW && g.result === "1-0") || (isB && g.result === "0-1");
  return won
    ? { label: "W", color: "#81b64c" }
    : { label: "L", color: "#ca3431" };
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
  onOpenImport,
  onLoadSample,
  onToast,
}: LibraryViewProps) {
  const [searchInput, setSearchInput] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [tcFilter, setTcFilter] = useState("all");
  const [envFilter, setEnvFilter] = useState("all");
  const [outcomeFilter, setOutcomeFilter] = useState("all");
  const [colorFilter, setColorFilter] = useState("all");
  const [showMore, setShowMore] = useState(false);

  // Advanced collapsible filters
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
  const [loading, setLoading] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());

  // 250ms debounce for search
  useEffect(() => {
    const t = window.setTimeout(() => {
      setDebouncedSearch(searchInput);
      setOffset(0);
    }, 250);
    return () => window.clearTimeout(t);
  }, [searchInput]);

  const buildParams = useCallback((): LibraryQueryParams => {
    const p: LibraryQueryParams = {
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
    };
    return p;
  }, [
    debouncedSearch,
    statusFilter,
    tcFilter,
    envFilter,
    outcomeFilter,
    colorFilter,
    dateFrom,
    dateTo,
    ecoFilter,
    minAcc,
    maxAcc,
    starredOnly,
    hasBrilliant,
    hasBlunders,
    sortBy,
    sortDir,
    offset,
  ]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.listGames(buildParams());
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      onToast((err as Error).message, true);
    } finally {
      setLoading(false);
    }
  }, [buildParams, onToast]);

  useEffect(() => {
    load();
  }, [load, refreshToken]);

  const handleSort = (col: string) => {
    setOffset(0);
    if (sortBy === col) {
      setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    } else {
      setSortBy(col);
      setSortDir(col === "eco" ? "asc" : "desc");
    }
  };

  const sortIcon = (col: string) => {
    if (sortBy !== col) return null;
    return sortDir === "asc" ? <ArrowUp size={11} /> : <ArrowDown size={11} />;
  };

  const toggleSelect = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleAll = () => {
    if (selected.size === items.length && items.length > 0) {
      setSelected(new Set());
    } else {
      setSelected(new Set(items.map((g) => g.id)));
    }
  };

  const handleAnalyzeNext25 = async () => {
    try {
      const params = buildParams();
      const res = await api.analyzeFiltered({ ...params, limit: 25, preset: settings.preset });
      if (res.count === 0) {
        onToast("No unanalyzed games match this filter.");
      } else {
        onToast(`Queued ${res.count} unanalyzed game${res.count === 1 ? "" : "s"}.`);
        load();
      }
    } catch (err) {
      onToast((err as Error).message, true);
    }
  };

  const resetFilter = (setter: () => void) => {
    setter();
    setOffset(0);
  };

  if (totalGamesCount === 0 && total === 0 && !debouncedSearch && statusFilter === "all" && envFilter === "all") {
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
  const activeAdvancedCount =
    (dateFrom ? 1 : 0) +
    (dateTo ? 1 : 0) +
    (ecoFilter ? 1 : 0) +
    (minAcc !== "" ? 1 : 0) +
    (maxAcc !== "" ? 1 : 0) +
    (starredOnly ? 1 : 0) +
    (hasBrilliant ? 1 : 0) +
    (hasBlunders ? 1 : 0);

  return (
    <div className="page-scroll">
      <div className="page-inner">
        {/* Main Quick Filters */}
        <div className="toolbar-row">
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
              <Search size={14} style={{ position: "absolute", left: 9, color: "var(--text-dim)" }} />
              <input
                className="input"
                style={{ paddingLeft: 30, width: 210 }}
                placeholder="Search player, ECO, tags..."
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
              />
            </div>
            <select className="select" value={envFilter} onChange={(e) => resetFilter(() => setEnvFilter(e.target.value))}>
              <option value="all">All Env</option>
              <option value="online">Online</option>
              <option value="otb">OTB</option>
            </select>
            <select className="select" value={tcFilter} onChange={(e) => resetFilter(() => setTcFilter(e.target.value))}>
              <option value="all">All speeds</option>
              <option value="bullet">Bullet</option>
              <option value="blitz">Blitz</option>
              <option value="rapid">Rapid</option>
              <option value="classical">Classical</option>
              <option value="correspondence">Correspondence</option>
            </select>
            <select className="select" value={statusFilter} onChange={(e) => resetFilter(() => setStatusFilter(e.target.value))}>
              <option value="all">All statuses</option>
              <option value="completed">Analyzed</option>
              <option value="analyzing">Analyzing</option>
              <option value="pending">Pending</option>
              <option value="failed">Failed</option>
            </select>
            <select className="select" value={outcomeFilter} onChange={(e) => resetFilter(() => setOutcomeFilter(e.target.value))}>
              <option value="all">All results</option>
              <option value="win">Wins</option>
              <option value="draw">Draws</option>
              <option value="loss">Losses</option>
            </select>
            <select className="select" value={colorFilter} onChange={(e) => resetFilter(() => setColorFilter(e.target.value))}>
              <option value="all">Both colors</option>
              <option value="white">As White</option>
              <option value="black">As Black</option>
            </select>
            <button
              className={`btn btn-sm ${showMore || activeAdvancedCount > 0 ? "btn-primary" : ""}`}
              onClick={() => setShowMore((s) => !s)}
            >
              <SlidersHorizontal size={13} />
              Filters{activeAdvancedCount > 0 ? ` (${activeAdvancedCount})` : ""}
            </button>
          </div>

          <div style={{ display: "flex", gap: 6 }}>
            {selected.size > 0 ? (
              <button
                className="btn btn-sm btn-primary"
                onClick={() => {
                  onAnalyzeBatch(Array.from(selected), settings.preset);
                  setSelected(new Set());
                }}
              >
                <Play size={13} />
                Analyze Selected ({selected.size})
              </button>
            ) : (
              <button className="btn btn-sm" onClick={handleAnalyzeNext25} title="Queue up to 25 pending games matching filters">
                <Play size={12} />
                Queue Next 25
              </button>
            )}
            <button className="btn btn-sm" onClick={onOpenImport}>
              <Upload size={13} />
              Import
            </button>
          </div>
        </div>

        {/* Collapsible Advanced Filter Row */}
        {showMore && (
          <div className="card" style={{ padding: "10px 12px", display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
            <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12, color: "var(--text-muted)" }}>
              From
              <input type="date" className="input" style={{ padding: "4px 6px" }} value={dateFrom} onChange={(e) => resetFilter(() => setDateFrom(e.target.value))} />
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12, color: "var(--text-muted)" }}>
              To
              <input type="date" className="input" style={{ padding: "4px 6px" }} value={dateTo} onChange={(e) => resetFilter(() => setDateTo(e.target.value))} />
            </label>
            <input
              className="input"
              style={{ width: 78, padding: "4px 7px" }}
              placeholder="ECO"
              value={ecoFilter}
              onChange={(e) => resetFilter(() => setEcoFilter(e.target.value))}
            />
            <input
              className="input num"
              style={{ width: 76, padding: "4px 7px" }}
              type="number"
              placeholder="Min %"
              value={minAcc}
              onChange={(e) => resetFilter(() => setMinAcc(e.target.value))}
            />
            <input
              className="input num"
              style={{ width: 76, padding: "4px 7px" }}
              type="number"
              placeholder="Max %"
              value={maxAcc}
              onChange={(e) => resetFilter(() => setMaxAcc(e.target.value))}
            />
            <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12, cursor: "pointer" }}>
              <input type="checkbox" checked={starredOnly} onChange={(e) => resetFilter(() => setStarredOnly(e.target.checked))} />
              Starred only
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12, cursor: "pointer" }}>
              <input type="checkbox" checked={hasBrilliant} onChange={(e) => resetFilter(() => setHasBrilliant(e.target.checked))} />
              Has Brilliant !!
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12, cursor: "pointer" }}>
              <input type="checkbox" checked={hasBlunders} onChange={(e) => resetFilter(() => setHasBlunders(e.target.checked))} />
              Has Blunders ??
            </label>
            <button
              className="btn btn-sm btn-ghost"
              onClick={() => {
                setDateFrom("");
                setDateTo("");
                setEcoFilter("");
                setMinAcc("");
                setMaxAcc("");
                setStarredOnly(false);
                setHasBrilliant(false);
                setHasBlunders(false);
                setOffset(0);
              }}
            >
              Clear
            </button>
          </div>
        )}

        {/* Table */}
        <div className="card" style={{ padding: 0, overflow: "hidden" }}>
          <table className="data-table">
            <thead>
              <tr>
                <th style={{ width: 32 }}>
                  <input
                    type="checkbox"
                    checked={items.length > 0 && selected.size === items.length}
                    onChange={toggleAll}
                  />
                </th>
                <th style={{ width: 26 }} />
                <th style={{ cursor: "pointer" }} onClick={() => handleSort("played_at")}>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>Played {sortIcon("played_at")}</span>
                </th>
                <th>Players</th>
                <th style={{ cursor: "pointer" }} onClick={() => handleSort("eco")}>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>Opening {sortIcon("eco")}</span>
                </th>
                <th>Result</th>
                <th>Env / Speed</th>
                <th style={{ cursor: "pointer" }} onClick={() => handleSort("my_accuracy")}>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>Accuracy {sortIcon("my_accuracy")}</span>
                </th>
                <th style={{ cursor: "pointer" }} onClick={() => handleSort("my_fide")}>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>Est. FIDE {sortIcon("my_fide")}</span>
                </th>
                <th style={{ cursor: "pointer" }} onClick={() => handleSort("my_blunders")}>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>Moves / ?? {sortIcon("my_blunders")}</span>
                </th>
                <th>Status</th>
                <th style={{ textAlign: "right", width: 136 }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 && (
                <tr>
                  <td colSpan={12} style={{ textAlign: "center", padding: "26px 12px", color: "var(--text-muted)" }}>
                    {loading ? "Loading games..." : "No games match your filters."}
                  </td>
                </tr>
              )}
              {items.map((g) => {
                const prog = progressMap[g.id] || g.progress;
                const pct =
                  prog && prog.total_plies
                    ? Math.min(100, Math.round(((prog.current_ply || 0) / prog.total_plies) * 100))
                    : 0;
                const outcome = outcomeBadgeForUser(g, settings.my_usernames);
                const totalBlunders =
                  g.white_blunders !== null && g.white_blunders !== undefined && g.black_blunders !== null && g.black_blunders !== undefined
                    ? g.white_blunders + g.black_blunders
                    : null;
                return (
                  <tr key={g.id}>
                    <td>
                      <input
                        type="checkbox"
                        checked={selected.has(g.id)}
                        onChange={() => toggleSelect(g.id)}
                      />
                    </td>
                    <td>
                      <button
                        className={`star-btn ${g.is_starred ? "active" : ""}`}
                        title={g.is_starred ? "Unstar" : "Star"}
                        onClick={() => onPatchGame(g.id, { is_starred: !g.is_starred })}
                      >
                        <Star size={14} fill={g.is_starred ? "currentColor" : "none"} />
                      </button>
                    </td>
                    <td className="num" style={{ color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                      {formatShortDate(g.played_at, g.date)}
                    </td>
                    <td style={{ cursor: "pointer" }} onClick={() => onOpenGame(g.id)}>
                      <div style={{ fontWeight: 600 }}>
                        {g.white} <span style={{ color: "var(--text-dim)", fontWeight: 400 }}>vs</span> {g.black}
                      </div>
                      {g.event && (
                        <div style={{ fontSize: 11, color: "var(--text-dim)" }}>{g.event}</div>
                      )}
                    </td>
                    <td style={{ maxWidth: 230, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      <span style={{ color: "var(--text-dim)" }}>{g.eco ? `${g.eco} ` : ""}</span>
                      <span title={g.opening_name || ""}>{g.opening_name || "—"}</span>
                    </td>
                    <td className="num" style={{ whiteSpace: "nowrap" }}>
                      <span style={{ fontWeight: 700 }}>{g.result}</span>
                      {outcome && (
                        <span
                          style={{
                            marginLeft: 6,
                            fontSize: 10.5,
                            fontWeight: 800,
                            padding: "1px 5px",
                            borderRadius: 3,
                            background: outcome.color,
                            color: "#141413",
                          }}
                        >
                          {outcome.label}
                        </span>
                      )}
                    </td>
                    <td style={{ whiteSpace: "nowrap" }}>
                      <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                        <button
                          className={`env-pill ${g.environment === "otb" ? "otb" : ""}`}
                          title="Toggle Online / OTB"
                          onClick={() =>
                            onPatchGame(g.id, {
                              environment: g.environment === "otb" ? "online" : "otb",
                            })
                          }
                        >
                          {g.environment === "otb" ? "OTB" : "Online"}
                        </button>
                        <span style={{ textTransform: "capitalize", color: "var(--text-muted)", fontSize: 12 }}>
                          {g.time_class}
                        </span>
                      </div>
                    </td>
                    <td className="num" style={{ whiteSpace: "nowrap" }}>
                      {g.white_accuracy !== null && g.black_accuracy !== null
                        ? `${g.white_accuracy.toFixed(1)} / ${g.black_accuracy.toFixed(1)}%`
                        : "—"}
                    </td>
                    <td className="num" style={{ whiteSpace: "nowrap" }}>
                      {g.white_est_fide && g.black_est_fide
                        ? `${g.white_est_fide} / ${g.black_est_fide}`
                        : "—"}
                    </td>
                    <td className="num" style={{ whiteSpace: "nowrap", color: "var(--text-muted)" }}>
                      {Math.ceil((g.total_plies || 0) / 2)}
                      {totalBlunders !== null ? ` · ${totalBlunders}??` : ""}
                    </td>
                    <td>
                      {g.status === "completed" && (
                        <span className="status-pill done num">Done (d{g.analysis_depth})</span>
                      )}
                      {(g.status === "analyzing" || prog?.status === "analyzing") && (
                        <div style={{ minWidth: 92, display: "flex", flexDirection: "column", gap: 4 }}>
                          <span className="status-pill busy num">{pct}%</span>
                          <div className="progress-track">
                            <div className="progress-fill" style={{ width: `${pct}%` }} />
                          </div>
                        </div>
                      )}
                      {g.status === "pending" && prog?.status !== "analyzing" && (
                        <span className="status-pill">Pending</span>
                      )}
                      {g.status === "failed" && (
                        <span className="status-pill fail" title={g.error_message || ""}>Failed</span>
                      )}
                    </td>
                    <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                      <div style={{ display: "inline-flex", gap: 3 }}>
                        <button className="btn btn-sm" onClick={() => onOpenGame(g.id)}>
                          Review
                        </button>
                        {g.status !== "analyzing" && (
                          <button
                            className="icon-btn"
                            title="Analyze / Re-analyze"
                            onClick={() => onAnalyzeBatch([g.id], settings.preset)}
                          >
                            <Play size={14} />
                          </button>
                        )}
                        <button
                          className="icon-btn"
                          title="Delete game"
                          onClick={() => onDeleteGame(g.id)}
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="toolbar-row" style={{ fontSize: 12, color: "var(--text-muted)" }}>
          <span className="num">
            {total === 0 ? "0 games" : `Showing ${startIdx}–${endIdx} of ${total}`}
            {loading ? " · updating..." : ""}
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button
              className="btn btn-sm"
              disabled={offset === 0}
              onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
            >
              <ChevronLeft size={14} />
              Prev
            </button>
            <button
              className="btn btn-sm"
              disabled={offset + PAGE_SIZE >= total}
              onClick={() => setOffset((o) => o + PAGE_SIZE)}
            >
              Next
              <ChevronRight size={14} />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
