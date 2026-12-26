import { useState } from "react";
import { X } from "lucide-react";
import type { HealthInfo, Settings } from "../types";

interface SettingsModalProps {
  settings: Settings;
  health: HealthInfo | null;
  onSave: (patch: Partial<Settings>) => Promise<void>;
  onClose: () => void;
}

export function SettingsModal({ settings, health, onSave, onClose }: SettingsModalProps) {
  const [threads, setThreads] = useState(settings.threads);
  const [hashMb, setHashMb] = useState(settings.hash_mb);
  const [preset, setPreset] = useState<Settings["preset"]>(settings.preset);
  const [boardTheme, setBoardTheme] = useState<Settings["board_theme"]>(settings.board_theme);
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
      <div className="modal" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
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
                <option value="fast">Fast (depth 16)</option>
                <option value="balanced">Balanced (depth 20)</option>
                <option value="deep">Deep (depth 24)</option>
              </select>
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <div className="field-row">
              <label className="field-label">Board Theme</label>
              <select
                className="select"
                value={boardTheme}
                onChange={(e) => setBoardTheme(e.target.value as Settings["board_theme"])}
              >
                <option value="green">Tournament Green</option>
                <option value="walnut">Walnut</option>
                <option value="slate">Slate</option>
              </select>
            </div>

            <div className="field-row" style={{ justifyContent: "flex-end" }}>
              <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer", paddingBottom: 7 }}>
                <input
                  type="checkbox"
                  checked={soundEnabled}
                  onChange={(e) => setSoundEnabled(e.target.checked)}
                />
                <span>Enable move & review sounds</span>
              </label>
            </div>
          </div>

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
