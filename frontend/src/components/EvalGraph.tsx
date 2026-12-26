import { useRef } from "react";
import type { PlyData } from "../types";
import { CLASS_META, isWhiteWinning } from "../utils/chess";

interface EvalGraphProps {
  plies: PlyData[];
  currentPly: number;
  middlegameStart: number | null;
  endgameStart: number | null;
  onSelectPly: (ply: number) => void;
}

function cpToGraphY(evalCp: number | null, mateIn: number | null, height: number): number {
  let score = 0;
  if (mateIn !== null && mateIn !== undefined) {
    score = isWhiteWinning(evalCp, mateIn) ? 10 : -10;
  } else if (evalCp !== null && evalCp !== undefined) {
    score = Math.max(-10, Math.min(10, evalCp / 100));
  }
  // Nonlinear tanh scaling so ±1.5 moves clearly, ±10 stays inside bounds
  const normalized = Math.tanh(score / 4.2); // -1..+1
  const mid = height / 2;
  return mid - normalized * (mid - 6);
}

export function EvalGraph({
  plies,
  currentPly,
  middlegameStart,
  endgameStart,
  onSelectPly,
}: EvalGraphProps) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const width = 376;
  const height = 94;
  const mid = height / 2;
  const maxPly = Math.max(1, plies.length - 1);

  const xOf = (ply: number) => (ply / maxPly) * width;

  const linePts = plies.map((p) => `${xOf(p.ply).toFixed(1)},${cpToGraphY(p.eval_cp, p.mate_in, height).toFixed(1)}`);
  const areaPath =
    plies.length > 0
      ? `M 0,${mid} L ${linePts.join(" L ")} L ${width},${mid} Z`
      : "";

  const handleClick = (e: React.MouseEvent<SVGSVGElement>) => {
    const svg = svgRef.current;
    if (!svg || plies.length === 0) return;
    const rect = svg.getBoundingClientRect();
    const frac = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    onSelectPly(Math.round(frac * maxPly));
  };

  return (
    <div className="eval-graph-wrap">
      <svg
        ref={svgRef}
        className="eval-graph-svg"
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        onClick={handleClick}
      >
        <rect x={0} y={0} width={width} height={height} fill="#1b1a18" />
        {/* Phase background dividers */}
        {middlegameStart !== null && middlegameStart > 0 && (
          <line
            x1={xOf(middlegameStart)}
            y1={0}
            x2={xOf(middlegameStart)}
            y2={height}
            stroke="#3a3733"
            strokeDasharray="2,3"
            strokeWidth={1}
          />
        )}
        {endgameStart !== null && endgameStart > 0 && (
          <line
            x1={xOf(endgameStart)}
            y1={0}
            x2={xOf(endgameStart)}
            y2={height}
            stroke="#3a3733"
            strokeDasharray="2,3"
            strokeWidth={1}
          />
        )}

        {/* White advantage fill (clipped to upper half) */}
        <clipPath id="clip-white">
          <rect x={0} y={0} width={width} height={mid} />
        </clipPath>
        <clipPath id="clip-black">
          <rect x={0} y={mid} width={width} height={mid} />
        </clipPath>

        {areaPath && (
          <>
            <path d={areaPath} fill="#e6e4de" opacity={0.85} clipPath="url(#clip-white)" />
            <path d={areaPath} fill="#0e0d0c" opacity={0.95} clipPath="url(#clip-black)" />
            <polyline
              fill="none"
              stroke="#9e9b95"
              strokeWidth={1.1}
              points={linePts.join(" ")}
            />
          </>
        )}

        {/* Center 0.0 line */}
        <line x1={0} y1={mid} x2={width} y2={mid} stroke="#4a4640" strokeWidth={1} />

        {/* Key moment dots */}
        {plies.map((p) => {
          if (!p.classification || !["brilliant", "great", "blunder", "mistake", "miss"].includes(p.classification)) {
            return null;
          }
          const meta = CLASS_META[p.classification];
          return (
            <circle
              key={p.ply}
              cx={xOf(p.ply)}
              cy={cpToGraphY(p.eval_cp, p.mate_in, height)}
              r={p.classification === "blunder" || p.classification === "brilliant" ? 3.2 : 2.3}
              fill={meta.color}
              stroke="#1b1a18"
              strokeWidth={0.8}
            />
          );
        })}

        {/* Current ply cursor */}
        <line
          x1={xOf(currentPly)}
          y1={0}
          x2={xOf(currentPly)}
          y2={height}
          stroke="#81b64c"
          strokeWidth={1.6}
        />
      </svg>
    </div>
  );
}
