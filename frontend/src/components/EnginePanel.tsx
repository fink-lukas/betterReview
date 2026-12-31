import { useEffect, useRef, useState } from "react";
import { wsUrl } from "../api";
import type { PvLine } from "../types";
import { formatEval, formatNps, isWhiteWinning } from "../utils/chess";

interface EnginePanelProps {
  fen: string;
  enabled: boolean;
  onToggle: (next: boolean) => void;
  onPreviewLine: (uciMoves: string[]) => void;
  engineName: string;
}

export function EnginePanel({
  fen,
  enabled,
  onToggle,
  onPreviewLine,
  engineName,
}: EnginePanelProps) {
  const wsRef = useRef<WebSocket | null>(null);
  const fenRef = useRef(fen);
  fenRef.current = fen;
  const [depth, setDepth] = useState(0);
  const [nps, setNps] = useState(0);
  const [lines, setLines] = useState<PvLine[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled) {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      setDepth(0);
      setNps(0);
      setLines([]);
      onPreviewLine([]);
      return;
    }

    let closedByEffect = false;
    let retryTimer: number | null = null;

    const connect = () => {
      if (closedByEffect) return;
      const ws = new WebSocket(wsUrl("/ws/explore"));
      wsRef.current = ws;

      ws.onopen = () => {
        setError(null);
        ws.send(JSON.stringify({ action: "analyze", fen: fenRef.current, multipv: 3 }));
      };
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.error) {
            setError(String(msg.error));
            return;
          }
          if (msg.fen !== fenRef.current) return;
          setDepth(msg.depth || 0);
          setNps(msg.nps || 0);
          setLines(msg.lines || []);
        } catch {
          // ignore
        }
      };
      ws.onerror = () => setError("Live engine connection error.");
      ws.onclose = () => {
        if (wsRef.current === ws) {
          wsRef.current = null;
        }
        if (!closedByEffect) {
          retryTimer = window.setTimeout(() => {
            retryTimer = null;
            connect();
          }, 1500);
        }
      };
    };

    connect();

    return () => {
      closedByEffect = true;
      if (retryTimer !== null) {
        window.clearTimeout(retryTimer);
        retryTimer = null;
      }
      wsRef.current?.close();
      wsRef.current = null;
    };
    // Reconnect/stream cleanly per enabled state; FEN changes reuse open socket below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled]);

  useEffect(() => {
    if (!enabled) return;
    setDepth(0);
    setNps(0);
    setLines([]);
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action: "analyze", fen, multipv: 3 }));
    }
  }, [fen, enabled]);

  return (
    <div className="panel-body">
      <div className="engine-head">
        <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
          <span style={{ fontWeight: 700, fontSize: 12.5 }}>{engineName || "Stockfish"}</span>
          <span style={{ fontSize: 11.5, color: "var(--text-muted)" }} className="num">
            {enabled ? `Depth ${depth} · ${formatNps(nps)}` : "Paused"}
          </span>
        </div>
        <button
          className={`btn btn-sm ${enabled ? "btn-primary" : ""}`}
          onClick={() => onToggle(!enabled)}
        >
          {enabled ? "On" : "Enable"}
        </button>
      </div>

      <div className="panel-scroll" style={{ gap: 8 }}>
        {error && (
          <div style={{ color: "#f3b5b4", fontSize: 12 }}>{error}</div>
        )}
        {!enabled && (
          <div style={{ color: "var(--text-muted)", fontSize: 12.5, padding: "20px 6px", textAlign: "center" }}>
            Turn on live analysis to run multi-PV Stockfish 19 on the current position.
          </div>
        )}
        {enabled && lines.length === 0 && !error && (
          <div style={{ color: "var(--text-muted)", fontSize: 12.5, padding: "12px 4px" }}>
            Calculating top 3 lines...
          </div>
        )}
        {enabled &&
          lines.map((ln, idx) => {
            const scoreStr = formatEval(ln.eval_cp, ln.mate_in);
            const whiteWinning = isWhiteWinning(ln.eval_cp, ln.mate_in);
            const isPos = whiteWinning;
            const isNeg = !whiteWinning && (ln.mate_in !== null || (ln.eval_cp ?? 0) < -5);
            return (
              <div
                key={idx}
                className="pv-line-row"
                onClick={() => onPreviewLine(ln.uci_line)}
                title="Click to highlight best move arrow"
              >
                <span className={`pv-score num ${isPos ? "pos" : isNeg ? "neg" : ""}`}>
                  {scoreStr}
                </span>
                <div className="pv-moves">{ln.san_line.join(" ")}</div>
              </div>
            );
          })}
      </div>
    </div>
  );
}
