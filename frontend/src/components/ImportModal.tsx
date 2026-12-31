import { useRef, useState } from "react";
import { Upload, X } from "lucide-react";
import { api } from "../api";
import type { RemoteGamePreview, Settings } from "../types";

interface ImportModalProps {
  settings: Settings;
  onClose: () => void;
  onImported: (gameIds: string[], rememberUsername?: string) => void;
  onBulkStarted?: (jobId: string, rememberUsername?: string) => void;
  onToast: (msg: string, isError?: boolean) => void;
}

const ALL_TIME_CLASSES = [
  { key: "bullet", label: "Bullet" },
  { key: "blitz", label: "Blitz" },
  { key: "rapid", label: "Rapid" },
  { key: "classical", label: "Classical" },
  { key: "correspondence", label: "Daily" },
];

function monthsAgoIso(months: number): string {
  const d = new Date();
  d.setMonth(d.getMonth() - months);
  return d.toISOString().slice(0, 10);
}

export function ImportModal({
  settings,
  onClose,
  onImported,
  onBulkStarted,
  onToast,
}: ImportModalProps) {
  const [tab, setTab] = useState<"chesscom" | "lichess" | "pgn">("chesscom");
  const [mode, setMode] = useState<"recent" | "bulk">("recent");
  const [username, setUsername] = useState(settings.my_usernames[0] || "");
  const [rememberUser, setRememberUser] = useState(true);
  const [limit, setLimit] = useState(20);
  const [sinceDate, setSinceDate] = useState(monthsAgoIso(3));
  const [untilDate, setUntilDate] = useState("");
  const [selectedTcs, setSelectedTcs] = useState<string[]>([
    "bullet",
    "blitz",
    "rapid",
    "classical",
    "correspondence",
  ]);
  const [ratedFilter, setRatedFilter] = useState<"all" | "rated" | "casual">("all");
  const [minMoves, setMinMoves] = useState(0);
  const [bulkColor, setBulkColor] = useState<"both" | "white" | "black">("both");
  const [autoAnalyzeLimit, setAutoAnalyzeLimit] = useState(0);
  const [loading, setLoading] = useState(false);
  const [previews, setPreviews] = useState<RemoteGamePreview[]>([]);
  const [selectedIdx, setSelectedIdx] = useState<Set<number>>(new Set());
  const [pgnText, setPgnText] = useState("");
  const [pgnEnv, setPgnEnv] = useState<"auto" | "online" | "otb">("auto");
  const [autoAnalyze, setAutoAnalyze] = useState(true);
  const [preset, setPreset] = useState<string>(settings.preset);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const toggleTc = (key: string) => {
    setSelectedTcs((prev) => {
      if (prev.includes(key)) {
        return prev.length > 1 ? prev.filter((k) => k !== key) : prev;
      }
      return [...prev, key];
    });
  };

  const handleFetch = async () => {
    if (!username.trim()) return;
    setLoading(true);
    setError(null);
    setPreviews([]);
    setSelectedIdx(new Set());
    try {
      const list =
        tab === "chesscom"
          ? await api.previewChesscom(username.trim(), limit)
          : await api.previewLichess(username.trim(), limit);
      setPreviews(list);
      const fresh = new Set<number>();
      list.forEach((g, i) => {
        if (!g.already_imported) fresh.add(i);
      });
      setSelectedIdx(fresh);
      if (list.length === 0) setError("No standard chess games found for that player.");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const handleImportSelected = async () => {
    const chosen = previews.filter((_, i) => selectedIdx.has(i));
    if (chosen.length === 0) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.importBatch(chosen, autoAnalyze, preset);
      onToast(`Imported ${res.created} game${res.created === 1 ? "" : "s"}.`);
      onImported(res.game_ids, rememberUser ? username.trim() : undefined);
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const handleStartBulk = async () => {
    if (!username.trim() || tab === "pgn") return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.startBulkImport({
        source: tab,
        username: username.trim(),
        since_date: sinceDate || null,
        until_date: untilDate || null,
        time_classes: selectedTcs.length < ALL_TIME_CLASSES.length ? selectedTcs : undefined,
        rated_filter: ratedFilter,
        min_moves: minMoves,
        color: bulkColor,
        auto_analyze_limit: autoAnalyzeLimit,
        preset,
      });
      onToast("Bulk import started in background.");
      onBulkStarted?.(res.job_id, rememberUser ? username.trim() : undefined);
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const handleImportPgn = async () => {
    if (!pgnText.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.importPgn(pgnText, autoAnalyze, preset, pgnEnv === "auto" ? undefined : pgnEnv);
      onToast(`Imported ${res.created} game${res.created === 1 ? "" : "s"}.`);
      onImported(res.game_ids);
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const handleFile = (file: File | undefined) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => setPgnText(String(reader.result || ""));
    reader.readAsText(file);
  };

  const toggleIdx = (i: number) => {
    setSelectedIdx((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="Import Games" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">Import Games</div>
          <button className="icon-btn" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="tab-strip" style={{ padding: "0 16px" }}>
          <button className={tab === "chesscom" ? "active" : ""} onClick={() => { setTab("chesscom"); setPreviews([]); setError(null); }}>
            Chess.com
          </button>
          <button className={tab === "lichess" ? "active" : ""} onClick={() => { setTab("lichess"); setPreviews([]); setError(null); }}>
            Lichess
          </button>
          <button className={tab === "pgn" ? "active" : ""} onClick={() => { setTab("pgn"); setError(null); }}>
            PGN / File
          </button>
        </div>

        <div className="modal-body">
          {(tab === "chesscom" || tab === "lichess") && (
            <>
              <div style={{ display: "flex", gap: 4 }}>
                <button className={`btn btn-sm ${mode === "recent" ? "btn-primary" : ""}`} onClick={() => setMode("recent")}>
                  Pick Recent
                </button>
                <button className={`btn btn-sm ${mode === "bulk" ? "btn-primary" : ""}`} onClick={() => setMode("bulk")}>
                  Import All Since Date
                </button>
              </div>

              <div style={{ display: "flex", gap: 8 }}>
                <input
                  className="input"
                  style={{ flex: 1 }}
                  placeholder={`${tab === "chesscom" ? "Chess.com" : "Lichess"} username`}
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && (mode === "recent" ? handleFetch() : handleStartBulk())}
                />
                {mode === "recent" && (
                  <>
                    <select className="select" value={limit} onChange={(e) => setLimit(Number(e.target.value))}>
                      <option value={10}>Last 10</option>
                      <option value={20}>Last 20</option>
                      <option value={40}>Last 40</option>
                    </select>
                    <button className="btn btn-primary" disabled={loading || !username.trim()} onClick={handleFetch}>
                      {loading ? "Loading..." : "Fetch"}
                    </button>
                  </>
                )}
              </div>

              <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12, color: "var(--text-muted)", cursor: "pointer" }}>
                <input type="checkbox" checked={rememberUser} onChange={(e) => setRememberUser(e.target.checked)} />
                Remember as my username (auto-orient board & filter Insights / Openings)
              </label>

              {mode === "bulk" && (
                <div style={{ display: "flex", flexDirection: "column", gap: 10, background: "#1f1e1b", border: "1px solid var(--border)", borderRadius: 4, padding: 12 }}>
                  {/* Date Range */}
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                    <span className="field-label" style={{ marginRight: 2 }}>Since:</span>
                    {[
                      { label: "1 mo", fn: () => setSinceDate(monthsAgoIso(1)) },
                      { label: "3 mo", fn: () => setSinceDate(monthsAgoIso(3)) },
                      { label: "6 mo", fn: () => setSinceDate(monthsAgoIso(6)) },
                      { label: "12 mo", fn: () => setSinceDate(monthsAgoIso(12)) },
                      { label: "All time", fn: () => setSinceDate("") },
                    ].map((p) => (
                      <button key={p.label} className="btn btn-sm" onClick={p.fn}>{p.label}</button>
                    ))}
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                    <div className="field-row">
                      <label className="field-label">From date</label>
                      <input type="date" className="input" value={sinceDate} onChange={(e) => setSinceDate(e.target.value)} />
                    </div>
                    <div className="field-row">
                      <label className="field-label">Until date (optional)</label>
                      <input type="date" className="input" value={untilDate} onChange={(e) => setUntilDate(e.target.value)} />
                    </div>
                  </div>

                  {/* Time Controls Inclusion / Exclusion */}
                  <div className="field-row">
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                      <label className="field-label">Include Time Controls (click to exclude)</label>
                      <div style={{ display: "flex", gap: 4 }}>
                        <button
                          className="btn btn-sm btn-ghost"
                          style={{ padding: "2px 6px", fontSize: 11 }}
                          onClick={() => setSelectedTcs(["blitz", "rapid", "classical", "correspondence"])}
                        >
                          No Bullet
                        </button>
                        <button
                          className="btn btn-sm btn-ghost"
                          style={{ padding: "2px 6px", fontSize: 11 }}
                          onClick={() => setSelectedTcs(["rapid", "classical"])}
                        >
                          Rapid & Classical
                        </button>
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {ALL_TIME_CLASSES.map((tc) => (
                        <button
                          key={tc.key}
                          className={`tc-chip ${selectedTcs.includes(tc.key) ? "active" : ""}`}
                          onClick={() => toggleTc(tc.key)}
                        >
                          {tc.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Extra Filters */}
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
                    <div className="field-row">
                      <label className="field-label">Games</label>
                      <select className="select" value={ratedFilter} onChange={(e) => setRatedFilter(e.target.value as "all" | "rated" | "casual")}>
                        <option value="all">Rated + Casual</option>
                        <option value="rated">Rated only</option>
                        <option value="casual">Casual only</option>
                      </select>
                    </div>
                    <div className="field-row">
                      <label className="field-label">Min moves</label>
                      <select className="select" value={minMoves} onChange={(e) => setMinMoves(Number(e.target.value))}>
                        <option value={0}>Any length</option>
                        <option value={4}>≥ 4 moves</option>
                        <option value={6}>≥ 6 moves</option>
                        <option value={10}>≥ 10 moves</option>
                      </select>
                    </div>
                    <div className="field-row">
                      <label className="field-label">Color</label>
                      <select className="select" value={bulkColor} onChange={(e) => setBulkColor(e.target.value as "both" | "white" | "black")}>
                        <option value="both">Both colors</option>
                        <option value="white">White only</option>
                        <option value="black">Black only</option>
                      </select>
                    </div>
                  </div>

                  <div style={{ fontSize: 12, color: "var(--text-muted)", lineHeight: 1.45 }}>
                    Bulk-imported games are indexed immediately for Library & Opening Explorer. Queue engine analysis afterward for the games you want reviewed.
                  </div>

                  <div style={{ display: "flex", alignItems: "center", gap: 8, justifyContent: "space-between" }}>
                    <label className="field-label">Auto-analyze</label>
                    <select className="select" value={autoAnalyzeLimit} onChange={(e) => setAutoAnalyzeLimit(Number(e.target.value))}>
                      <option value={0}>Do not auto-analyze (recommended)</option>
                      <option value={10}>Auto-analyze newest 10</option>
                      <option value={25}>Auto-analyze newest 25</option>
                    </select>
                  </div>
                </div>
              )}

              {mode === "recent" && previews.length > 0 && (
                <div className="table-scroll" style={{ border: "1px solid var(--border)", borderRadius: 4, maxHeight: 280, overflowY: "auto" }}>
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th style={{ width: 30 }}>
                          <input
                            type="checkbox"
                            checked={selectedIdx.size === previews.length}
                            onChange={() => {
                              if (selectedIdx.size === previews.length) setSelectedIdx(new Set());
                              else setSelectedIdx(new Set(previews.map((_, i) => i)));
                            }}
                          />
                        </th>
                        <th>Game</th>
                        <th>Result</th>
                        <th>Speed</th>
                        <th>Date</th>
                      </tr>
                    </thead>
                    <tbody>
                      {previews.map((g, i) => (
                        <tr key={i} style={{ opacity: g.already_imported ? 0.55 : 1 }}>
                          <td><input type="checkbox" checked={selectedIdx.has(i)} onChange={() => toggleIdx(i)} /></td>
                          <td>
                            <span style={{ fontWeight: 600 }}>{g.white}</span>
                            {g.white_elo ? <span className="num" style={{ color: "var(--text-dim)" }}> ({g.white_elo})</span> : null}
                            <span style={{ color: "var(--text-dim)" }}> vs </span>
                            <span style={{ fontWeight: 600 }}>{g.black}</span>
                            {g.black_elo ? <span className="num" style={{ color: "var(--text-dim)" }}> ({g.black_elo})</span> : null}
                            {g.already_imported && <span style={{ marginLeft: 6, fontSize: 11, color: "var(--text-dim)" }}>(in library)</span>}
                          </td>
                          <td className="num">{g.result}</td>
                          <td style={{ textTransform: "capitalize", color: "var(--text-muted)" }}>{g.time_class}</td>
                          <td className="num" style={{ color: "var(--text-muted)" }}>{g.date}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}

          {tab === "pgn" && (
            <>
              <div
                className="dropzone"
                onClick={() => fileRef.current?.click()}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  handleFile(e.dataTransfer.files?.[0]);
                }}
              >
                <Upload size={16} style={{ verticalAlign: "middle", marginRight: 6 }} />
                Click to select or drop a <strong>.pgn</strong> file here
                <input ref={fileRef} type="file" accept=".pgn,.txt" style={{ display: "none" }} onChange={(e) => handleFile(e.target.files?.[0])} />
              </div>
              <textarea
                className="textarea"
                rows={8}
                placeholder="Paste one or more PGN games here..."
                value={pgnText}
                onChange={(e) => setPgnText(e.target.value)}
              />
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <label className="field-label" style={{ whiteSpace: "nowrap" }}>Environment</label>
                <select className="select" value={pgnEnv} onChange={(e) => setPgnEnv(e.target.value as "auto" | "online" | "otb")}>
                  <option value="auto">Auto-detect from PGN</option>
                  <option value="online">Online</option>
                  <option value="otb">OTB (Over the Board)</option>
                </select>
              </div>
            </>
          )}

          {error && <div style={{ color: "#f3b5b4", fontSize: 12.5 }}>{error}</div>}

          {(tab === "pgn" || mode === "recent") && (
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", paddingTop: 4 }}>
              <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12.5, cursor: "pointer" }}>
                <input type="checkbox" checked={autoAnalyze} onChange={(e) => setAutoAnalyze(e.target.checked)} />
                Analyze immediately with Stockfish
              </label>
              <select className="select" value={preset} disabled={!autoAnalyze} onChange={(e) => setPreset(e.target.value)}>
                <option value="auto">Auto (by time control)</option>
                <option value="quick">Quick (depth 12)</option>
                <option value="fast">Fast (depth 16)</option>
                <option value="balanced">Balanced (depth 20)</option>
                <option value="deep">Deep (depth 24)</option>
              </select>
            </div>
          )}
        </div>

        <div className="modal-foot">
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          {tab === "pgn" ? (
            <button className="btn btn-primary" disabled={loading || !pgnText.trim()} onClick={handleImportPgn}>
              {loading ? "Importing..." : "Import PGN"}
            </button>
          ) : mode === "bulk" ? (
            <button className="btn btn-primary" disabled={loading || !username.trim()} onClick={handleStartBulk}>
              {loading ? "Starting..." : "Start Bulk Import"}
            </button>
          ) : (
            <button className="btn btn-primary" disabled={loading || selectedIdx.size === 0} onClick={handleImportSelected}>
              {loading ? "Importing..." : `Import Selected (${selectedIdx.size})`}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
