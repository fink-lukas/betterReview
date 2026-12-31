import { useEffect, useState } from "react";
import { RotateCcw } from "lucide-react";
import type { Classification, GameRecord, Phase } from "../types";
import { CLASS_BADGE_GLYPH, CLASS_META, CLASS_ORDER } from "../utils/chess";

interface SummaryCardProps {
  game: GameRecord;
  onJumpToClassification: (cls: Classification, side: "white" | "black") => void;
  onReanalyze: (preset: string) => void;
}

function useAnimatedNumber(target: number | null | undefined, triggerKey: string): number | null {
  const [val, setVal] = useState<number | null>(target ?? null);

  useEffect(() => {
    if (target === null || target === undefined) {
      setVal(null);
      return;
    }
    const start = performance.now();
    const duration = 420;
    let raf = 0;
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      setVal(Math.round((target * eased) * 10) / 10);
      if (t < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target, triggerKey]);

  return val;
}

const PHASE_LABELS: Array<{ key: Phase; label: string }> = [
  { key: "opening", label: "Opening" },
  { key: "middlegame", label: "Middlegame" },
  { key: "endgame", label: "Endgame" },
];

export function SummaryCard({
  game,
  onJumpToClassification,
  onReanalyze,
}: SummaryCardProps) {
  const [rePreset, setRePreset] = useState<string>("deep");
  const wSum = game.summary?.white;
  const bSum = game.summary?.black;
  const wAcc = useAnimatedNumber(wSum?.accuracy, `${game.id}-${game.analyzed_at}`);
  const bAcc = useAnimatedNumber(bSum?.accuracy, `${game.id}-${game.analyzed_at}`);

  if (!wSum || !bSum) {
    return (
      <div className="panel-scroll">
        <div style={{ color: "var(--text-muted)", textAlign: "center", padding: "30px 12px" }}>
          Analyze this game to view accuracy, phase scores, and move classifications.
        </div>
      </div>
    );
  }

  return (
    <div className="panel-scroll">
      <div className="summary-hero">
        <div className="acc-box white">
          <div className="acc-player" title={game.white}>{game.white}</div>
          <div className="acc-value num">
            {wAcc !== null ? `${wAcc.toFixed(1)}%` : "—"}
          </div>
          <div className="acc-fide num">
            {wSum.est_fide ? `Est. ${wSum.est_fide} FIDE` : "—"}
          </div>
          <div style={{ fontSize: 11, color: "var(--text-dim)" }} className="num">
            {wSum.acpl !== null ? `${wSum.acpl} ACPL` : ""}
          </div>
        </div>
        <div className="acc-box black">
          <div className="acc-player" title={game.black}>{game.black}</div>
          <div className="acc-value num">
            {bAcc !== null ? `${bAcc.toFixed(1)}%` : "—"}
          </div>
          <div className="acc-fide num">
            {bSum.est_fide ? `Est. ${bSum.est_fide} FIDE` : "—"}
          </div>
          <div style={{ fontSize: 11, color: "var(--text-dim)" }} className="num">
            {bSum.acpl !== null ? `${bSum.acpl} ACPL` : ""}
          </div>
        </div>
      </div>

      <div>
        <div className="section-label">Accuracy by Phase</div>
        <table className="phase-grid">
          <thead>
            <tr>
              <th>Phase</th>
              <th>White</th>
              <th>Black</th>
            </tr>
          </thead>
          <tbody>
            {PHASE_LABELS.map(({ key, label }) => {
              const wp = wSum.phases[key];
              const bp = bSum.phases[key];
              return (
                <tr key={key}>
                  <td>{label}</td>
                  <td className="num">
                    {wp?.accuracy !== null && wp?.accuracy !== undefined
                      ? `${wp.accuracy.toFixed(1)}%`
                      : "—"}
                  </td>
                  <td className="num">
                    {bp?.accuracy !== null && bp?.accuracy !== undefined
                      ? `${bp.accuracy.toFixed(1)}%`
                      : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div>
        <div className="section-label">Move Breakdown (click to jump)</div>
        <table className="tally-table">
          <tbody>
            {CLASS_ORDER.map((cls) => {
              const meta = CLASS_META[cls];
              const wc = wSum.counts[cls] || 0;
              const bc = bSum.counts[cls] || 0;
              return (
                <tr key={cls}>
                  <td>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
                      <span
                        className="move-cls-mark"
                        style={{
                          background: meta.color,
                          color: meta.textColor,
                          width: 19,
                          height: 19,
                          fontSize: 10,
                        }}
                      >
                        {CLASS_BADGE_GLYPH[cls]}
                      </span>
                      <span>{meta.label}</span>
                    </span>
                  </td>
                  <td style={{ textAlign: "center", width: 52 }}>
                    <button
                      className="tally-count-btn num"
                      style={{ color: wc > 0 ? meta.color : undefined }}
                      disabled={wc === 0}
                      onClick={() => onJumpToClassification(cls, "white")}
                    >
                      {wc}
                    </button>
                  </td>
                  <td style={{ textAlign: "center", width: 52 }}>
                    <button
                      className="tally-count-btn num"
                      style={{ color: bc > 0 ? meta.color : undefined }}
                      disabled={bc === 0}
                      onClick={() => onJumpToClassification(cls, "black")}
                    >
                      {bc}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div
        style={{
          marginTop: "auto",
          paddingTop: 10,
          borderTop: "1px solid var(--border)",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 8,
        }}
      >
        <div style={{ fontSize: 11.5, color: "var(--text-dim)" }} className="num">
          Depth {game.analysis_depth ?? "—"} · {game.summary?.duration_seconds?.toFixed(1)}s
        </div>
        <div style={{ display: "flex", gap: 6 }}>
          <select
            className="select"
            style={{ padding: "4px 6px", fontSize: 12 }}
            value={rePreset}
            onChange={(e) => setRePreset(e.target.value)}
          >
            <option value="auto">Auto (by time control)</option>
            <option value="quick">Quick (d12)</option>
            <option value="fast">Fast (d16)</option>
            <option value="balanced">Balanced (d20)</option>
            <option value="deep">Deep (d24)</option>
          </select>
          <button className="btn btn-sm" onClick={() => onReanalyze(rePreset)}>
            <RotateCcw size={13} />
            Re-run
          </button>
        </div>
      </div>
    </div>
  );
}
