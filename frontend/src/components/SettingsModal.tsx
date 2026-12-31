import { useState } from "react";
import { X } from "lucide-react";
import type { HealthInfo, Settings } from "../types";
import { BUILTIN_BOARDS, LICHESS_BOARDS, LICHESS_PIECE_SETS, formatPieceSetLabel } from "../utils/themes";

interface SettingsModalProps {
  settings: Settings;
  health: HealthInfo | null;
  onSave: (patch: Partial<Settings>) => Promise<void>;
  onClose: () => void;
}

const LICHESS_COLOR_PRESETS: Array<{ label: string; light: string; dark: string }> = [
  { label: "Lichess Brown", light: "#f0d9b5", dark: "#b58863" },
  { label: "Lichess Blue", light: "#dee3e6", dark: "#8ca2ad" },
  { label: "Lichess Green", light: "#ffffdd", dark: "#86a666" },
  { label: "Lichess Purple", light: "#9f90b0", dark: "#7d4a8d" },
  { label: "Lichess Grey", light: "#b8b8b8", dark: "#7d7d7d" },
];

export function SettingsModal({ settings, health, onSave, onClose }: SettingsModalProps) {
  const [threads, setThreads] = useState(settings.threads);
  const [hashMb, setHashMb] = useState(settings.hash_mb);
  const [preset, setPreset] = useState<Settings["preset"]>(settings.preset);
  const [boardTheme, setBoardTheme] = useState<Settings["board_theme"]>(settings.board_theme);
  const [pieceSet, setPieceSet] = useState<Settings["piece_set"]>(settings.piece_set || "cburnett");
  const [boardLightColor, setBoardLightColor] = useState(settings.board_light_color || "#eeeed2");
  const [boardDarkColor, setBoardDarkColor] = useState(settings.board_dark_color || "#769656");
  const [soundEnabled, setSoundEnabled] = useState(settings.sound_enabled);
  const [usernamesText, setUsernamesText] = useState(settings.my_usernames.join(", "));
  const [enginePath, setEnginePath] = useState(settings.engine_path);
  const [lichessToken, setLichessToken] = useState(settings.lichess_token || "");
  const [syzygyPath, setSyzygyPath] = useState(settings.syzygy_path || "");
  const [useLichessExplorer, setUseLichessExplorer] = useState(Boolean(settings.use_lichess_explorer));
  const [useLichessTablebase, setUseLichessTablebase] = useState(Boolean(settings.use_lichess_tablebase));
  const [saving, setSaving] = useState(false);

  const maxThreads = health?.hardware.cpu_threads ?? 20;

  const handleSave = async () => {
    setSaving(true);
    try {
      const my_usernames = usernamesText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      await onSave({
        threads,
        hash_mb: hashMb,
        preset,
        board_theme: boardTheme,
        piece_set: pieceSet,
        board_light_color: boardLightColor,
        board_dark_color: boardDarkColor,
        sound_enabled: soundEnabled,
        my_usernames,
        engine_path: enginePath.trim() || settings.engine_path,
        lichess_token: lichessToken.trim(),
        syzygy_path: syzygyPath.trim(),
        use_lichess_explorer: useLichessExplorer,
        use_lichess_tablebase: useLichessTablebase,
      });
      onClose();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="Settings" style={{ maxWidth: 540 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div className="modal-title">Settings</div>
          <button className="icon-btn" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          {health && (
            <div style={{ background: "#1f1e1b", border: "1px solid var(--border)", borderRadius: 4, padding: "9px 12px", fontSize: 12 }}>
              <div style={{ fontWeight: 700 }}>{health.engine.name}</div>
              <div style={{ color: "var(--text-muted)", marginTop: 2 }} className="num">
                {health.hardware.cpu_model} · {health.hardware.cpu_threads} threads · {health.hardware.ram_gb} GB RAM · {health.openings_loaded} ECO openings
              </div>
            </div>
          )}

          <div className="field-row">
            <label className="field-label">
              CPU Threads: <strong className="num">{threads}</strong> (detected {maxThreads})
            </label>
            <input
              type="range"
              min={1}
              max={maxThreads}
              value={threads}
              onChange={(e) => setThreads(Number(e.target.value))}
            />
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <div className="field-row">
              <label className="field-label">Engine Hash Memory</label>
              <select className="select" value={hashMb} onChange={(e) => setHashMb(Number(e.target.value))}>
                <option value={256}>256 MB</option>
                <option value={512}>512 MB</option>
                <option value={1024}>1024 MB</option>
                <option value={2048}>2048 MB</option>
                <option value={4096}>4096 MB</option>
              </select>
            </div>

            <div className="field-row">
              <label className="field-label">Default Analysis Preset</label>
              <select
                className="select"
                value={preset}
                onChange={(e) => setPreset(e.target.value as Settings["preset"])}
              >
                <option value="auto">Auto (by time control)</option>
                <option value="quick">Quick (depth 12)</option>
                <option value="fast">Fast (depth 16)</option>
                <option value="balanced">Balanced (depth 20)</option>
                <option value="deep">Deep (depth 24)</option>
              </select>
            </div>
          </div>

          {preset === "auto" && (
            <div style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: -6 }}>
              Bullet → d12 (80 ms) · Blitz → d16 (180 ms) · Rapid → d20 (450 ms) · Classical / OTB → d24 (1.2 s)
            </div>
          )}

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <div className="field-row">
              <label className="field-label">Board Theme</label>
              <select
                className="select"
                value={boardTheme}
                onChange={(e) => setBoardTheme(e.target.value)}
              >
                <optgroup label="Built-in">
                  {BUILTIN_BOARDS.map((b) => (
                    <option key={b.id} value={b.id}>{b.label}</option>
                  ))}
                </optgroup>
                <optgroup label="Lichess Boards">
                  {LICHESS_BOARDS.map((b) => (
                    <option key={b.id} value={b.id}>{b.label}</option>
                  ))}
                </optgroup>
              </select>
            </div>

            <div className="field-row">
              <label className="field-label">Piece Set</label>
              <select
                className="select"
                value={pieceSet}
                onChange={(e) => setPieceSet(e.target.value)}
              >
                {LICHESS_PIECE_SETS.map((id) => (
                  <option key={id} value={id}>{formatPieceSetLabel(id)}</option>
                ))}
              </select>
            </div>
          </div>

          {boardTheme === "custom" && (
            <div
              style={{
                background: "#1f1e1b",
                border: "1px solid var(--border)",
                borderRadius: 4,
                padding: "9px 12px",
                display: "flex",
                flexDirection: "column",
                gap: 8,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
                <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12 }}>
                  <input
                    type="color"
                    value={boardLightColor}
                    onChange={(e) => setBoardLightColor(e.target.value)}
                    style={{ width: 26, height: 24, padding: 0, border: "none", background: "transparent", cursor: "pointer" }}
                  />
                  <span>Light</span>
                  <code style={{ fontSize: 11, color: "var(--text-muted)" }}>{boardLightColor}</code>
                </label>
                <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12 }}>
                  <input
                    type="color"
                    value={boardDarkColor}
                    onChange={(e) => setBoardDarkColor(e.target.value)}
                    style={{ width: 26, height: 24, padding: 0, border: "none", background: "transparent", cursor: "pointer" }}
                  />
                  <span>Dark</span>
                  <code style={{ fontSize: 11, color: "var(--text-muted)" }}>{boardDarkColor}</code>
                </label>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <span style={{ fontSize: 11, color: "var(--text-muted)" }}>Lichess presets:</span>
                {LICHESS_COLOR_PRESETS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    className="btn btn-sm"
                    style={{ padding: "2px 6px", fontSize: 11, gap: 4 }}
                    onClick={() => {
                      setBoardLightColor(p.light);
                      setBoardDarkColor(p.dark);
                    }}
                  >
                    <span
                      style={{
                        display: "inline-flex",
                        width: 14,
                        height: 10,
                        borderRadius: 2,
                        overflow: "hidden",
                        border: "1px solid rgba(255,255,255,0.2)",
                      }}
                    >
                      <span style={{ flex: 1, background: p.light }} />
                      <span style={{ flex: 1, background: p.dark }} />
                    </span>
                    {p.label.replace("Lichess ", "")}
                  </button>
                ))}
              </div>
            </div>
          )}

          <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer", fontSize: 12.5 }}>
            <input
              type="checkbox"
              checked={soundEnabled}
              onChange={(e) => setSoundEnabled(e.target.checked)}
            />
            <span>Enable move & review sounds</span>
          </label>

          <div className="field-row">
            <label className="field-label">My Usernames (comma-separated, for Insights & auto-flip)</label>
            <input
              className="input"
              placeholder="e.g. lukas123, lukas_otb"
              value={usernamesText}
              onChange={(e) => setUsernamesText(e.target.value)}
            />
          </div>

          <div className="field-row">
            <label className="field-label">UCI Engine Binary Path</label>
            <input
              className="input"
              style={{ fontFamily: "ui-monospace, monospace", fontSize: 12 }}
              value={enginePath}
              onChange={(e) => setEnginePath(e.target.value)}
            />
          </div>

          <div className="field-row">
            <label className="field-label">Lichess Personal API Token (optional, faster bulk import)</label>
            <input
              type="password"
              className="input"
              placeholder="lip_..."
              value={lichessToken}
              onChange={(e) => setLichessToken(e.target.value)}
            />
          </div>

          <div className="field-row">
            <label className="field-label">Local Syzygy Tablebase Path (optional)</label>
            <input
              className="input"
              style={{ fontFamily: "ui-monospace, monospace", fontSize: 12 }}
              placeholder="/path/to/syzygy"
              value={syzygyPath}
              onChange={(e) => setSyzygyPath(e.target.value)}
            />
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer", fontSize: 12.5 }}>
              <input
                type="checkbox"
                checked={useLichessExplorer}
                onChange={(e) => setUseLichessExplorer(e.target.checked)}
              />
              <span>Enable Lichess Masters overlay in Opening Explorer (online)</span>
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer", fontSize: 12.5 }}>
              <input
                type="checkbox"
                checked={useLichessTablebase}
                onChange={(e) => setUseLichessTablebase(e.target.checked)}
              />
              <span>Enable Lichess 7-piece Tablebase in Endgame Studies (online)</span>
            </label>
          </div>
        </div>

        <div className="modal-foot">
          <button className="btn btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-primary" disabled={saving} onClick={handleSave}>
            {saving ? "Saving..." : "Save Settings"}
          </button>
        </div>
      </div>
    </div>
  );
}
