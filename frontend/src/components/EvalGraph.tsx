import { useId, useRef, useState } from "react";
import type { PlyData } from "../types";
import { CLASS_META, formatEval, isWhiteWinning } from "../utils/chess";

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
  const draggingRef = useRef(false);
  const lastScrubbedRef = useRef<number | null>(null);
  const [hoverPly, setHoverPly] = useState<number | null>(null);

  const rawId = useId();
  const uid = rawId.replace(/:/g, "");
  const clipWhiteId = `eval-clip-white-${uid}`;
  const clipBlackId = `eval-clip-black-${uid}`;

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

  const plyFromClientX = (clientX: number): number | null => {
    const svg = svgRef.current;
    if (!svg || plies.length === 0) return null;
    const rect = svg.getBoundingClientRect();
    if (rect.width <= 0) return null;
    const frac = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    return Math.round(frac * maxPly);
  };

  const handlePointerDown = (e: React.PointerEvent<SVGSVGElement>) => {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    const ply = plyFromClientX(e.clientX);
    if (ply === null) return;
    draggingRef.current = true;
    lastScrubbedRef.current = ply;
    setHoverPly(ply);
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // ignore if capture unavailable
    }
    onSelectPly(ply);
  };

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const ply = plyFromClientX(e.clientX);
    if (ply === null) return;
    setHoverPly(ply);
    if (draggingRef.current && ply !== lastScrubbedRef.current) {
      lastScrubbedRef.current = ply;
      onSelectPly(ply);
    }
  };

  const endDrag = () => {
    draggingRef.current = false;
    lastScrubbedRef.current = null;
  };

  const handlePointerLeave = () => {
    if (!draggingRef.current) {
      setHoverPly(null);
    }
  };

  const hoveredData = hoverPly !== null ? plies[hoverPly] ?? null : null;
  let tooltipLabel = "";
  let tooltipStyle: React.CSSProperties | undefined;
  if (hoveredData && hoverPly !== null) {
    const score = formatEval(hoveredData.eval_cp, hoveredData.mate_in);
    if (hoveredData.ply === 0) {
      tooltipLabel = `Start (${score})`;
    } else {
      const movePrefix = `${hoveredData.move_number}${hoveredData.side === "white" ? "." : "..."}`;
      const clsLabel = hoveredData.classification ? ` · ${CLASS_META[hoveredData.classification].label}` : "";
      tooltipLabel = `${movePrefix} ${hoveredData.san || ""} (${score})${clsLabel}`;
    }
    const pct = (hoverPly / maxPly) * 100;
    tooltipStyle = {
      position: "absolute",
      top: 4,
      ...(pct < 24
        ? { left: 12 }
        : pct > 76
          ? { right: 12 }
          : { left: `${pct}%`, transform: "translateX(-50%)" }),
      background: "#191816",
      border: "1px solid #4a4640",
      borderRadius: 3,
      padding: "2px 6px",
      fontSize: 11,
      lineHeight: 1.25,
      color: "#ecebe8",
      whiteSpace: "nowrap",
      pointerEvents: "none",
      zIndex: 10,
    };
  }

  return (
    <div className="eval-graph-wrap" style={{ position: "relative" }}>
      {hoveredData && tooltipStyle && (
        <div className="num" style={tooltipStyle}>
          {tooltipLabel}
        </div>
      )}
      <svg
        ref={svgRef}
        className="eval-graph-svg"
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        style={{ touchAction: "none" }}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onPointerLeave={handlePointerLeave}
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
        <clipPath id={clipWhiteId}>
          <rect x={0} y={0} width={width} height={mid} />
        </clipPath>
        <clipPath id={clipBlackId}>
          <rect x={0} y={mid} width={width} height={mid} />
        </clipPath>

        {areaPath && (
          <>
            <path d={areaPath} fill="#e6e4de" opacity={0.85} clipPath={`url(#${clipWhiteId})`} />
            <path d={areaPath} fill="#0e0d0c" opacity={0.95} clipPath={`url(#${clipBlackId})`} />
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

        {/* Hover preview line */}
        {hoverPly !== null && (
          <line
            x1={xOf(hoverPly)}
            y1={0}
            x2={xOf(hoverPly)}
            y2={height}
            stroke="#9e9b95"
            strokeDasharray="2,2"
            strokeWidth={1}
          />
        )}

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
