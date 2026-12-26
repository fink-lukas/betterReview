import { evalToBarPct, formatEval, isWhiteWinning } from "../utils/chess";

interface EvalBarProps {
  evalCp: number | null;
  mateIn: number | null;
  orientation: "white" | "black";
  height: number;
}

export function EvalBar({ evalCp, mateIn, orientation, height }: EvalBarProps) {
  const whitePct = evalToBarPct(evalCp, mateIn);
  const label = formatEval(evalCp, mateIn);
  const whiteWinning = isWhiteWinning(evalCp, mateIn);

  // Place label on the winning side's end of the bar
  const flipped = orientation === "black";
  const showAtBottom = flipped ? !whiteWinning : whiteWinning;

  return (
    <div
      className={`eval-bar ${flipped ? "flipped" : ""}`}
      style={{ height }}
      title={`Evaluation: ${label}`}
    >
      <div className="eval-bar-fill" style={{ height: `${whitePct}%` }} />
      <span className={`eval-bar-label num ${showAtBottom ? "bottom" : "top"}`}>
        {label.replace("+", "")}
      </span>
    </div>
  );
}
