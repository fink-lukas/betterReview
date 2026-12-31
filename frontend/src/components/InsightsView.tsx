import { useEffect, useState } from "react";
import { Crosshair } from "lucide-react";
import { api } from "../api";
import type { BlunderDrill, InsightsResponse, Phase, Settings } from "../types";
import { CLASS_META } from "../utils/chess";
import { BlunderDrillModal } from "./BlunderDrillModal";

interface InsightsViewProps {
  settings: Settings;
  onOpenGame: (gameId: string, initialPly?: number) => void;
  onOpenStudies?: (tab?: "opening" | "endgame" | "tactic") => void;
  refreshToken: number;
}

function TrendChart({
  data,
  mode,
  onSelectGame,
}: {
  data: InsightsResponse["trends"];
  mode: "fide" | "accuracy";
  onSelectGame?: (gameId: string) => void;
}) {
  const vals = data
    .map((d, i) => ({
      i,
      game_id: d.game_id,
      v: mode === "fide" ? d.est_fide : d.accuracy,
      date: d.date,
      opp: d.opponent,
    }))
    .filter(
      (x): x is { i: number; game_id: string; v: number; date: string; opp: string } =>
        x.v !== null && x.v !== undefined
    );

  if (vals.length < 2) {
    return (
      <div style={{ color: "var(--text-dim)", fontSize: 12, padding: "24px 0", textAlign: "center" }}>
        Analyze at least 2 games to display a trend chart.
      </div>
    );
  }

  const w = 520;
  const h = 160;
  const padL = 42;
  const padR = 14;
  const padT = 14;
  const padB = 22;
  const minV = Math.min(...vals.map((x) => x.v));
  const maxV = Math.max(...vals.map((x) => x.v));
  const span = Math.max(mode === "fide" ? 120 : 8, maxV - minV);
  const step = mode === "fide" ? 50 : 5;
  const loRaw = Math.floor((minV - span * 0.15) / step) * step;
  const hiRaw = Math.ceil((maxV + span * 0.15) / step) * step;
  const lo = mode === "accuracy" ? Math.max(0, loRaw) : loRaw;
  const hi = mode === "accuracy" ? Math.min(100, hiRaw) : hiRaw;

  const xOf = (idx: number) => padL + (idx / Math.max(1, vals.length - 1)) * (w - padL - padR);
  const yOf = (v: number) => padT + (1 - (v - lo) / Math.max(1, hi - lo)) * (h - padT - padB);

  const pts = vals.map((p, idx) => `${xOf(idx).toFixed(1)},${yOf(p.v).toFixed(1)}`).join(" ");
  const gridLevels = [lo, Math.round((lo + hi) / 2), hi];

  return (
    <svg viewBox={`0 0 ${w} ${h}`} style={{ width: "100%", height: 168, display: "block" }}>
      {gridLevels.map((lv) => (
        <g key={lv}>
          <line x1={padL} y1={yOf(lv)} x2={w - padR} y2={yOf(lv)} stroke="#322f2b" strokeWidth={1} />
          <text
            x={padL - 6}
            y={yOf(lv) + 4}
            fill="#77736c"
            fontSize={10}
            textAnchor="end"
          >
            {mode === "fide" ? lv : `${lv}%`}
          </text>
        </g>
      ))}
      <polyline fill="none" stroke="#81b64c" strokeWidth={2} points={pts} />
      {vals.map((p, idx) => (
        <circle
          key={idx}
          cx={xOf(idx)}
          cy={yOf(p.v)}
          r={3.5}
          fill="#81b64c"
          stroke="#272522"
          strokeWidth={1.2}
          style={{ cursor: onSelectGame ? "pointer" : undefined }}
          onClick={() => onSelectGame?.(p.game_id)}
        >
          <title>{`${p.date || ""} vs ${p.opp}: ${mode === "fide" ? `${p.v} FIDE` : `${p.v.toFixed(1)}%`} — Click to open game`}</title>
        </circle>
      ))}
    </svg>
  );
}

export function InsightsView({ settings, onOpenGame, onOpenStudies, refreshToken }: InsightsViewProps) {
  const [player, setPlayer] = useState<string>("");
  const [color, setColor] = useState<string>("all");
  const [timeClass, setTimeClass] = useState<string>("all");
  const [environment, setEnvironment] = useState<string>("all");
  const [trendMode, setTrendMode] = useState<"fide" | "accuracy">("fide");
  const [data, setData] = useState<InsightsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeDrills, setActiveDrills] = useState<BlunderDrill[] | null>(null);
  const [drillStartIdx, setDrillStartIdx] = useState(0);

  const load = () => {
    setLoading(true);
    api
      .getInsights({
        player: player || undefined,
        color: color === "all" ? undefined : color,
        time_class: timeClass === "all" ? undefined : timeClass,
        environment: environment === "all" ? undefined : environment,
        limit: 150,
      })
      .then((res) => setData(res))
      .catch(() => setData(null))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [player, color, timeClass, environment, refreshToken]);

  if (loading && !data) {
    return (
      <div className="empty-state">
        <div style={{ color: "var(--text-muted)" }}>Computing insights...</div>
      </div>
    );
  }

  if (!data || data.games_analyzed === 0 || !data.overview) {
    return (
      <div className="empty-state">
        <div className="empty-title">No analyzed games yet</div>
        <div className="empty-sub">
          Analyze games in your Library to unlock calibrated FIDE rating estimates, phase accuracy, opening leaks, time-trouble analytics, and personal Blunder Drills.
        </div>
      </div>
    );
  }

  const ov = data.overview;
  const fide = ov.fide;
  const phaseKeys: Phase[] = ["opening", "middlegame", "endgame"];
  const unsolvedCount = data.blunder_drills.filter((d) => !d.solved).length;

  return (
    <div className="page-scroll">
      <div className="page-inner">
        {/* Filters */}
        <div className="toolbar-row">
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <select className="select" value={player} onChange={(e) => setPlayer(e.target.value)}>
              <option value="">
                {settings.my_usernames.length > 0
                  ? `My usernames (${settings.my_usernames.join(", ")})`
                  : "All players (both sides)"}
              </option>
              {data.available_players.map((p) => (
                <option key={p} value={p}>{p}</option>
              ))}
            </select>
            <select className="select" value={color} onChange={(e) => setColor(e.target.value)}>
              <option value="all">Both colors</option>
              <option value="white">As White</option>
              <option value="black">As Black</option>
            </select>
            <select className="select" value={environment} onChange={(e) => setEnvironment(e.target.value)}>
              <option value="all">Online + OTB</option>
              <option value="online">Online only</option>
              <option value="otb">OTB only</option>
            </select>
            <select className="select" value={timeClass} onChange={(e) => setTimeClass(e.target.value)}>
              <option value="all">All speeds</option>
              <option value="bullet">Bullet</option>
              <option value="blitz">Blitz</option>
              <option value="rapid">Rapid</option>
              <option value="classical">Classical</option>
              <option value="correspondence">Correspondence</option>
            </select>
          </div>
          {unsolvedCount > 0 && (
            <button
              className="btn btn-primary"
              onClick={() => {
                if (onOpenStudies) {
                  onOpenStudies("tactic");
                } else {
                  setDrillStartIdx(0);
                  setActiveDrills(data.blunder_drills);
                }
              }}
            >
              <Crosshair size={14} />
              Practice Blunder Drills ({unsolvedCount})
            </button>
          )}
        </div>

        {data.using_all_sides && (
          <div
            style={{
              fontSize: 12,
              color: "var(--text-muted)",
              background: "#23211e",
              border: "1px solid var(--border)",
              borderRadius: "var(--radius)",
              padding: "7px 12px",
            }}
          >
            Showing combined stats across both sides. Set your username in <strong>Settings</strong> or choose a player above to isolate your own playing strength.
          </div>
        )}

        {/* Top Metric Strip */}
        <div className="metric-strip">
          <div className="metric-tile">
            <span className="metric-label">Calibrated FIDE Est.</span>
            <span className="metric-value num">
              {fide.rating ? `${fide.rating}` : "—"}
              {fide.margin ? (
                <span style={{ fontSize: 14, color: "var(--text-muted)", fontWeight: 600 }}>
                  {" "}±{fide.margin}
                </span>
              ) : null}
            </span>
            <span className="metric-sub">
              {fide.sample_size} game{fide.sample_size === 1 ? "" : "s"} · {fide.confidence} confidence
            </span>
          </div>

          <div className="metric-tile">
            <span className="metric-label">Overall Accuracy</span>
            <span className="metric-value num">
              {ov.accuracy !== null ? `${ov.accuracy.toFixed(1)}%` : "—"}
            </span>
            <span className="metric-sub num">
              {ov.acpl !== null ? `${ov.acpl} avg ACPL · ` : ""}
              {ov.non_book_moves} moves
            </span>
          </div>

          <div className="metric-tile">
            <span className="metric-label">Record (W / D / L)</span>
            <span className="metric-value num" style={{ fontSize: 21 }}>
              {ov.wdl.win} / {ov.wdl.draw} / {ov.wdl.loss}
            </span>
            <span className="metric-sub num">{data.games_analyzed} analyzed perspectives</span>
          </div>

          {phaseKeys.map((ph) => {
            const p = data.phases[ph];
            return (
              <div key={ph} className="metric-tile">
                <span className="metric-label">{ph}</span>
                <span className="metric-value num">
                  {p.accuracy !== null ? `${p.accuracy.toFixed(1)}%` : "—"}
                </span>
                <span className="metric-sub num">
                  {p.est_fide ? `~${p.est_fide} FIDE · ` : ""}
                  {p.blunder_rate.toFixed(1)}% blunders
                </span>
              </div>
            );
          })}
        </div>

        {/* Weak-Point Diagnostics */}
        {data.weak_points.length > 0 && (
          <div className="card">
            <div className="section-label">Weak-Point Diagnostics</div>
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {data.weak_points.map((wp) => (
                <div key={wp.id} className={`weak-row ${wp.severity === "high" ? "high" : ""}`}>
                  <div>
                    <div className="weak-title">{wp.title}</div>
                    <div className="weak-advice">{wp.advice}</div>
                  </div>
                  <div className="weak-metric num">{wp.metric}</div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Trend & Conversion */}
        <div className="two-col-grid">
          <div className="card">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
              <span className="section-label" style={{ marginBottom: 0 }}>
                {trendMode === "fide" ? "Estimated FIDE Trend" : "Accuracy Trend"}
              </span>
              <div style={{ display: "flex", gap: 4 }}>
                <button
                  className={`btn btn-sm ${trendMode === "fide" ? "btn-primary" : ""}`}
                  onClick={() => setTrendMode("fide")}
                >
                  FIDE
                </button>
                <button
                  className={`btn btn-sm ${trendMode === "accuracy" ? "btn-primary" : ""}`}
                  onClick={() => setTrendMode("accuracy")}
                >
                  Accuracy
                </button>
              </div>
            </div>
            <TrendChart
              data={data.trends}
              mode={trendMode}
              onSelectGame={(gid) => onOpenGame(gid)}
            />
          </div>

          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div>
              <div className="section-label">Advantage Conversion & Defense</div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 10, marginTop: 6 }}>
                <div className="acc-box">
                  <div className="acc-player">Win from ≥ +2.0</div>
                  <div className="acc-value num" style={{ fontSize: 22 }}>
                    {data.conversion?.up2_win_rate !== null && data.conversion?.up2_win_rate !== undefined
                      ? `${data.conversion.up2_win_rate.toFixed(0)}%`
                      : "—"}
                  </div>
                  <div className="acc-fide num">{data.conversion?.up2_games ?? 0} games</div>
                </div>
                <div className="acc-box">
                  <div className="acc-player">Win from ≥ +4.0</div>
                  <div className="acc-value num" style={{ fontSize: 22 }}>
                    {data.conversion?.up4_win_rate !== null && data.conversion?.up4_win_rate !== undefined
                      ? `${data.conversion.up4_win_rate.toFixed(0)}%`
                      : "—"}
                  </div>
                  <div className="acc-fide num">{data.conversion?.up4_games ?? 0} games</div>
                </div>
                <div className="acc-box">
                  <div className="acc-player">Saved from ≤ −2.0</div>
                  <div className="acc-value num" style={{ fontSize: 22 }}>
                    {data.conversion?.down2_save_rate !== null && data.conversion?.down2_save_rate !== undefined
                      ? `${data.conversion.down2_save_rate.toFixed(0)}%`
                      : "—"}
                  </div>
                  <div className="acc-fide num">{data.conversion?.down2_games ?? 0} games</div>
                </div>
              </div>
            </div>

            <div>
              <div className="section-label">Error Rate per 100 Non-Book Moves</div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 8 }}>
                {(["inaccuracy", "miss", "mistake", "blunder"] as const).map((cls) => (
                  <div key={cls} style={{ background: "#1f1e1b", border: "1px solid var(--border)", borderRadius: 4, padding: "8px 10px" }}>
                    <div style={{ fontSize: 11, color: CLASS_META[cls].color, fontWeight: 700 }}>
                      {CLASS_META[cls].label}
                    </div>
                    <div className="num" style={{ fontSize: 17, fontWeight: 800 }}>
                      {data.classifications[cls]?.per_100?.toFixed(1) ?? "0.0"}
                    </div>
                    <div className="num" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                      {data.classifications[cls]?.count ?? 0} total
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* Clock / Time Management */}
        {data.clock_buckets.length > 0 && (
          <div className="card">
            <div className="section-label">Time Trouble & Clock Correlation</div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(135px, 1fr))", gap: 10 }}>
              {data.clock_buckets.map((b) => (
                <div key={b.label} style={{ background: "#1f1e1b", border: "1px solid var(--border)", borderRadius: 4, padding: 10 }}>
                  <div style={{ fontWeight: 700, fontSize: 12.5 }}>{b.label}</div>
                  <div className="num" style={{ fontSize: 20, fontWeight: 800, marginTop: 2 }}>
                    {b.accuracy !== null ? `${b.accuracy.toFixed(1)}%` : "—"}
                  </div>
                  <div className="num" style={{ fontSize: 11.5, color: b.blunder_rate >= 10 ? "#f0a19f" : "var(--text-muted)" }}>
                    {b.blunder_rate.toFixed(1)}% blunders · {b.moves} moves
                  </div>
                </div>
              ))}
            </div>
            {data.impulsive && (
              <div style={{ marginTop: 10, fontSize: 12.5, color: "var(--text-muted)" }} className="num">
                Fast moves (&lt;3s): <strong>{data.impulsive.fast_blunder_rate.toFixed(1)}%</strong> blunder rate ({data.impulsive.fast_moves} moves) vs thoughtful moves: <strong>{data.impulsive.normal_blunder_rate.toFixed(1)}%</strong> ({data.impulsive.normal_moves} moves).
              </div>
            )}
          </div>
        )}

        {/* Opening Repertoire Table */}
        <div className="card" style={{ padding: 0, overflow: "hidden" }}>
          <div style={{ padding: "12px 16px 8px", borderBottom: "1px solid var(--border)" }}>
            <span className="section-label" style={{ marginBottom: 0 }}>Opening Repertoire Breakdown</span>
          </div>
          <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>Opening</th>
                <th>Color</th>
                <th>Games</th>
                <th>W / D / L</th>
                <th>Opening Acc.</th>
                <th>Book Exit Eval</th>
                <th>+5 Moves Eval</th>
              </tr>
            </thead>
            <tbody>
              {data.openings.map((o, i) => {
                const total = Math.max(1, o.games);
                return (
                  <tr key={i}>
                    <td>
                      <span style={{ color: "var(--text-dim)", marginRight: 6 }}>{o.eco}</span>
                      <span style={{ fontWeight: 600 }}>{o.opening_name}</span>
                    </td>
                    <td style={{ textTransform: "capitalize" }}>{o.color}</td>
                    <td className="num">{o.games}</td>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <div className="wdl-bar">
                          <div className="wdl-w" style={{ width: `${(o.wins / total) * 100}%` }} />
                          <div className="wdl-d" style={{ width: `${(o.draws / total) * 100}%` }} />
                          <div className="wdl-l" style={{ width: `${(o.losses / total) * 100}%` }} />
                        </div>
                        <span className="num" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                          {o.wins}-{o.draws}-{o.losses}
                        </span>
                      </div>
                    </td>
                    <td className="num">
                      {o.opening_accuracy !== null ? `${o.opening_accuracy.toFixed(1)}%` : "—"}
                    </td>
                    <td className="num">
                      {o.book_exit_eval !== null ? `${o.book_exit_eval >= 0 ? "+" : ""}${o.book_exit_eval.toFixed(2)}` : "—"}
                    </td>
                    <td className="num" style={{ color: (o.plus5_eval ?? 0) <= -0.8 ? "#f0a19f" : (o.plus5_eval ?? 0) >= 0.6 ? "#a9d679" : undefined }}>
                      {o.plus5_eval !== null ? `${o.plus5_eval >= 0 ? "+" : ""}${o.plus5_eval.toFixed(2)}` : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          </div>
        </div>

        {/* Endgame Breakdown Table */}
        {data.endgames && data.endgames.length > 0 && (
          <div className="card" style={{ padding: 0, overflow: "hidden" }}>
            <div style={{ padding: "12px 16px 8px", borderBottom: "1px solid var(--border)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span className="section-label" style={{ marginBottom: 0 }}>Endgame Breakdown</span>
              {onOpenStudies && (
                <button className="btn btn-sm btn-ghost" onClick={() => onOpenStudies("endgame")}>
                  Practice Endgames
                </button>
              )}
            </div>
            <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Endgame Type</th>
                  <th>Games</th>
                  <th>Accuracy</th>
                  <th>Blunder Rate</th>
                  <th>Convert (≥ +1.5)</th>
                  <th>Save (≤ −1.5)</th>
                </tr>
              </thead>
              <tbody>
                {data.endgames.map((eg) => (
                  <tr key={eg.endgame_type}>
                    <td style={{ fontWeight: 600 }}>{eg.label}</td>
                    <td className="num">{eg.games}</td>
                    <td className="num">{eg.accuracy !== null ? `${eg.accuracy.toFixed(1)}%` : "—"}</td>
                    <td className="num" style={{ color: eg.blunder_rate >= 12 ? "#f0a19f" : undefined }}>
                      {eg.blunder_rate.toFixed(1)}%
                    </td>
                    <td className="num">
                      {eg.conversion_rate !== null ? `${eg.conversion_rate.toFixed(0)}% (${eg.conversion_games})` : "—"}
                    </td>
                    <td className="num">
                      {eg.save_rate !== null ? `${eg.save_rate.toFixed(0)}% (${eg.save_games})` : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
        )}

        {/* Blunder Drills List */}
        {data.blunder_drills.length > 0 && (
          <div className="card" style={{ padding: 0, overflow: "hidden" }}>
            <div style={{ padding: "12px 16px 8px", borderBottom: "1px solid var(--border)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span className="section-label" style={{ marginBottom: 0 }}>
                Personal Blunder Drills ({unsolvedCount} unsolved / {data.blunder_drills.length} total)
              </span>
            </div>
            <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Position</th>
                  <th>Played</th>
                  <th>Drop</th>
                  <th>Opponent</th>
                  <th>Status</th>
                  <th style={{ textAlign: "right", width: 130 }}>Action</th>
                </tr>
              </thead>
              <tbody>
                {data.blunder_drills.slice(0, 20).map((d, idx) => (
                  <tr key={`${d.game_id}-${d.ply}`}>
                    <td className="num">
                      Move {d.move_number}{d.side === "white" ? "." : "..."} · {d.opening_name}
                    </td>
                    <td style={{ fontWeight: 600, color: CLASS_META[d.classification].color }}>
                      {d.played_san}
                    </td>
                    <td className="num">-{d.win_drop.toFixed(1)}%</td>
                    <td>{d.opponent}</td>
                    <td>
                      <span className={`status-pill ${d.solved ? "done" : ""}`}>
                        {d.solved ? "Solved" : "Unsolved"}
                      </span>
                    </td>
                    <td style={{ textAlign: "right" }}>
                      <div style={{ display: "inline-flex", gap: 6 }}>
                        <button
                          className="btn btn-sm btn-primary"
                          onClick={() => {
                            setDrillStartIdx(idx);
                            setActiveDrills(data.blunder_drills);
                          }}
                        >
                          Drill
                        </button>
                        <button className="btn btn-sm btn-ghost" onClick={() => onOpenGame(d.game_id, d.ply)}>
                          Game
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
        )}
      </div>

      {activeDrills && (
        <BlunderDrillModal
          drills={activeDrills}
          startIndex={drillStartIdx}
          settings={settings}
          onClose={() => {
            setActiveDrills(null);
            load();
          }}
        />
      )}
    </div>
  );
}
