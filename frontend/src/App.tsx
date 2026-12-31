import { useCallback, useEffect, useRef, useState } from "react";
import { Settings as SettingsIcon, Upload, Volume2, VolumeX } from "lucide-react";
import { api, wsUrl } from "./api";
import { ImportModal } from "./components/ImportModal";
import { InsightsView } from "./components/InsightsView";
import { LibraryView } from "./components/LibraryView";
import { OpeningExplorerView } from "./components/OpeningExplorerView";
import { PieceIcon } from "./components/PieceIcon";
import { ReviewView } from "./components/ReviewView";
import { SettingsModal } from "./components/SettingsModal";
import { StudiesView } from "./components/StudiesView";
import type { AnalysisProgress, GamePatch, GameRecord, HealthInfo, ImportJob, Settings } from "./types";
import { playReviewCompleteSound } from "./utils/sound";
import { LICHESS_BOARD_MAP, PIECE_CODES } from "./utils/themes";

const DEFAULT_SETTINGS: Settings = {
  threads: 12,
  hash_mb: 1024,
  preset: "balanced",
  custom_depth: 20,
  engine_path: "",
  board_theme: "green",
  piece_set: "cburnett",
  board_light_color: "#eeeed2",
  board_dark_color: "#769656",
  sound_enabled: true,
  my_usernames: [],
};

export default function App() {
  const [view, setView] = useState<"review" | "library" | "openings" | "insights" | "studies">("review");
  const [studiesTab, setStudiesTab] = useState<"opening" | "endgame" | "tactic">("opening");
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [settings, setSettings] = useState<Settings>(DEFAULT_SETTINGS);
  const [gamesTotal, setGamesTotal] = useState(0);
  const [libraryRefresh, setLibraryRefresh] = useState(0);
  const [activeGameId, setActiveGameId] = useState<string | null>(null);
  const [initialPly, setInitialPly] = useState<number | null>(null);
  const [activeGame, setActiveGame] = useState<GameRecord | null>(null);
  const [progressMap, setProgressMap] = useState<Record<string, AnalysisProgress>>({});
  const [importJobs, setImportJobs] = useState<Record<string, ImportJob>>({});
  const [showImport, setShowImport] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [toast, setToast] = useState<{ msg: string; isError: boolean } | null>(null);
  const [insightsRefresh, setInsightsRefresh] = useState(0);

  const activeGameIdRef = useRef<string | null>(null);
  activeGameIdRef.current = activeGameId;
  const soundEnabledRef = useRef(true);
  soundEnabledRef.current = settings.sound_enabled;

  const showToast = useCallback((msg: string, isError = false) => {
    setToast({ msg, isError });
    window.setTimeout(() => {
      setToast((cur) => (cur?.msg === msg ? null : cur));
    }, 3200);
  }, []);

  const refreshGames = useCallback(async () => {
    try {
      const res = await api.listGames({ sort_by: "played_at", sort_dir: "desc", limit: 100, offset: 0 });
      setGamesTotal(res.total);
      setLibraryRefresh((n) => n + 1);
      if (!activeGameIdRef.current && res.items.length > 0) {
        const firstDone = res.items.find((g) => g.status === "completed") || res.items[0];
        setActiveGameId(firstDone.id);
      }
    } catch {
      // ignore initial race
    }
  }, []);

  const loadGame = useCallback(async (id: string) => {
    try {
      const g = await api.getGame(id);
      if (activeGameIdRef.current === id) {
        setActiveGame(g);
      }
    } catch (err) {
      showToast((err as Error).message, true);
    }
  }, [showToast]);

  // Initial load
  useEffect(() => {
    api.health().then(setHealth).catch(() => {});
    api.getSettings().then(setSettings).catch(() => {});
    refreshGames();
  }, [refreshGames]);

  // Sync piece set and custom/Lichess board theme to root element
  useEffect(() => {
    const root = document.documentElement;
    const setId = settings.piece_set || "cburnett";
    root.dataset.pieceSet = setId;
    for (const code of PIECE_CODES) {
      root.style.setProperty(`--piece-${code}`, `url("/pieces/${setId}/${code}.svg")`);
    }
    const boardFile = LICHESS_BOARD_MAP[settings.board_theme];
    if (boardFile) {
      root.style.setProperty("--board-image", `url("/boards/${boardFile}")`);
    } else {
      root.style.removeProperty("--board-image");
    }
    root.style.setProperty("--board-light", settings.board_light_color || "#eeeed2");
    root.style.setProperty("--board-dark", settings.board_dark_color || "#769656");
  }, [settings.piece_set, settings.board_theme, settings.board_light_color, settings.board_dark_color]);

  // Load full game details when activeGameId changes
  useEffect(() => {
    if (!activeGameId) {
      setActiveGame(null);
      return;
    }
    loadGame(activeGameId);
  }, [activeGameId, loadGame]);

  // Subscribe to live analysis progress WebSocket
  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    let retryTimer = 0;

    const connect = () => {
      ws = new WebSocket(wsUrl("/ws/analysis"));
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "snapshot") {
            if (msg.jobs) setProgressMap(msg.jobs);
            if (Array.isArray(msg.import_jobs)) {
              const map: Record<string, ImportJob> = {};
              for (const j of msg.import_jobs as ImportJob[]) {
                map[j.job_id] = j;
              }
              setImportJobs(map);
            }
          } else if (msg.type === "import_progress" && msg.job_id) {
            setImportJobs((prev) => ({ ...prev, [msg.job_id]: msg as ImportJob }));
            if (msg.status === "completed" || msg.status === "cancelled" || msg.status === "failed") {
              refreshGames();
            } else if (msg.imported && msg.imported % 25 === 0) {
              refreshGames();
            }
          } else if (msg.type === "progress" && msg.game_id) {
            setProgressMap((prev) => ({ ...prev, [msg.game_id]: msg }));
            if (msg.status === "completed" || msg.status === "failed" || msg.status === "cancelled") {
              refreshGames();
              if (msg.status !== "cancelled") {
                setInsightsRefresh((n) => n + 1);
              }
              if (msg.game_id === activeGameIdRef.current) {
                loadGame(msg.game_id);
              }
              if (msg.status === "completed") {
                playReviewCompleteSound(soundEnabledRef.current);
              }
            }
          }
        } catch {
          // ignore
        }
      };
      ws.onclose = () => {
        if (!closed) {
          retryTimer = window.setTimeout(connect, 1800);
        }
      };
    };

    connect();
    return () => {
      closed = true;
      window.clearTimeout(retryTimer);
      ws?.close();
    };
  }, [refreshGames, loadGame]);

  const handleOpenGame = (gameId: string, ply?: number) => {
    setInitialPly(ply ?? null);
    setActiveGameId(gameId);
    setView("review");
  };

  const handleLoadSample = async () => {
    try {
      const res = await api.importSample(true, settings.preset);
      await refreshGames();
      if (res.game_ids.length > 0) {
        setActiveGameId(res.game_ids[0]);
        setView("review");
      }
      showToast(
        res.created > 0
          ? `Loaded ${res.created} sample games — Stockfish 19 analyzing now.`
          : "Sample games ready."
      );
    } catch (err) {
      showToast((err as Error).message, true);
    }
  };

  const handleReanalyze = async (gameId: string, preset: string) => {
    try {
      await api.analyzeGame(gameId, preset);
      refreshGames();
    } catch (err) {
      showToast((err as Error).message, true);
    }
  };

  const handleAnalyzeBatch = async (gameIds: string[], preset: string) => {
    try {
      await api.analyzeBatch(gameIds, preset);
      showToast(`Queued ${gameIds.length} game${gameIds.length === 1 ? "" : "s"} for analysis.`);
      refreshGames();
    } catch (err) {
      showToast((err as Error).message, true);
    }
  };

  const handlePatchGame = async (gameId: string, patch: GamePatch) => {
    try {
      const updated = await api.patchGame(gameId, patch);
      if (activeGameIdRef.current === gameId) {
        setActiveGame((prev) => (prev ? { ...prev, ...updated } : prev));
      }
      setLibraryRefresh((n) => n + 1);
      setInsightsRefresh((n) => n + 1);
    } catch (err) {
      showToast((err as Error).message, true);
    }
  };

  const handleDeleteGame = async (gameId: string) => {
    try {
      await api.deleteGame(gameId);
      setGamesTotal((t) => Math.max(0, t - 1));
      setLibraryRefresh((n) => n + 1);
      if (activeGameId === gameId) {
        setActiveGameId(null);
        setActiveGame(null);
      }
      setInsightsRefresh((n) => n + 1);
      showToast("Game deleted.");
    } catch (err) {
      showToast((err as Error).message, true);
    }
  };

  const handleDeleteBatch = async (gameIds: string[]) => {
    if (gameIds.length === 0) return;
    try {
      const res = await api.deleteBatch(gameIds);
      setGamesTotal((t) => Math.max(0, t - res.deleted));
      setLibraryRefresh((n) => n + 1);
      if (activeGameIdRef.current && res.game_ids.includes(activeGameIdRef.current)) {
        setActiveGameId(null);
        setActiveGame(null);
      }
      setInsightsRefresh((n) => n + 1);
      showToast(`Deleted ${res.deleted} game${res.deleted === 1 ? "" : "s"}.`);
    } catch (err) {
      showToast((err as Error).message, true);
    }
  };

  const handleSaveSettings = async (patch: Partial<Settings>) => {
    try {
      const updated = await api.updateSettings(patch);
      setSettings(updated);
      api.health().then(setHealth).catch(() => {});
      setInsightsRefresh((n) => n + 1);
      showToast("Settings saved.");
    } catch (err) {
      showToast((err as Error).message, true);
      throw err;
    }
  };

  const handleImported = async (gameIds: string[], rememberUsername?: string) => {
    if (rememberUsername) {
      const exists = settings.my_usernames.some(
        (u) => u.toLowerCase() === rememberUsername.toLowerCase()
      );
      if (!exists) {
        handleSaveSettings({ my_usernames: [...settings.my_usernames, rememberUsername] }).catch(() => {});
      }
    }
    await refreshGames();
    if (gameIds.length === 1) {
      setActiveGameId(gameIds[0]);
      setView("review");
    } else if (gameIds.length > 1) {
      setActiveGameId(gameIds[0]);
      setView("library");
    }
  };

  const activeImportJob = Object.values(importJobs).find((j) => j.status === "running");
  const anyBusy = Object.values(progressMap).some((p) => p.status === "analyzing");
  const engineLabel = health?.engine.name || "Stockfish 19";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <div className="brand">
            <span className="brand-mark">
              <PieceIcon piece="n" size={15} color="#141a0d" />
            </span>
            <span>Chess Review</span>
          </div>
          <nav className="nav-tabs">
            <button
              className={`nav-tab ${view === "review" ? "active" : ""}`}
              onClick={() => setView("review")}
            >
              Review
            </button>
            <button
              className={`nav-tab ${view === "library" ? "active" : ""}`}
              onClick={() => setView("library")}
            >
              Library{gamesTotal > 0 ? ` (${gamesTotal})` : ""}
            </button>
            <button
              className={`nav-tab ${view === "openings" ? "active" : ""}`}
              onClick={() => setView("openings")}
            >
              Openings
            </button>
            <button
              className={`nav-tab ${view === "insights" ? "active" : ""}`}
              onClick={() => setView("insights")}
            >
              Insights
            </button>
            <button
              className={`nav-tab ${view === "studies" ? "active" : ""}`}
              onClick={() => setView("studies")}
            >
              Studies
            </button>
          </nav>
        </div>

        <div className="topbar-right">
          <div className="engine-dot" title={health?.engine.path || ""}>
            <span className={`dot ${anyBusy ? "busy" : health ? "" : "err"}`} />
            <span>{anyBusy ? "Analyzing" : engineLabel}</span>
          </div>
          <button className="btn btn-sm btn-primary" onClick={() => setShowImport(true)}>
            <Upload size={13} />
            Import
          </button>
          <button
            className="icon-btn"
            title={settings.sound_enabled ? "Mute sounds" : "Enable sounds"}
            onClick={() => handleSaveSettings({ sound_enabled: !settings.sound_enabled }).catch(() => {})}
          >
            {settings.sound_enabled ? <Volume2 size={16} /> : <VolumeX size={16} />}
          </button>
          <button className="icon-btn" title="Settings" onClick={() => setShowSettings(true)}>
            <SettingsIcon size={16} />
          </button>
        </div>
      </header>

      {activeImportJob && (
        <div className="bulk-banner num">
          <span>
            Importing from <strong>{activeImportJob.source}</strong> ({activeImportJob.username}):{" "}
            {activeImportJob.fetched} fetched · <strong>{activeImportJob.imported}</strong> new ·{" "}
            {activeImportJob.skipped_duplicates} skipped
            {activeImportJob.filtered_out ? ` · ${activeImportJob.filtered_out} excluded` : ""}
            {activeImportJob.current_label ? ` — ${activeImportJob.current_label}` : ""}
          </span>
          <button
            className="btn btn-sm btn-danger"
            onClick={() => api.cancelImportJob(activeImportJob.job_id).catch(() => {})}
          >
            Cancel
          </button>
        </div>
      )}

      <main className="workspace">
        {view === "review" && (
          <ReviewView
            game={activeGame && activeGame.id === activeGameId ? activeGame : null}
            initialPly={initialPly}
            progress={activeGameId ? progressMap[activeGameId] ?? null : null}
            settings={settings}
            engineName={engineLabel}
            onOpenImport={() => setShowImport(true)}
            onLoadSample={handleLoadSample}
            onReanalyze={handleReanalyze}
            onPatchGame={handlePatchGame}
            onToast={showToast}
          />
        )}
        {view === "library" && (
          <LibraryView
            totalGamesCount={gamesTotal}
            progressMap={progressMap}
            settings={settings}
            refreshToken={libraryRefresh}
            onOpenGame={handleOpenGame}
            onAnalyzeBatch={handleAnalyzeBatch}
            onPatchGame={handlePatchGame}
            onDeleteGame={handleDeleteGame}
            onDeleteBatch={handleDeleteBatch}
            onOpenImport={() => setShowImport(true)}
            onLoadSample={handleLoadSample}
            onToast={showToast}
          />
        )}
        {view === "openings" && (
          <OpeningExplorerView
            settings={settings}
            engineName={engineLabel}
            refreshToken={libraryRefresh}
            onOpenGame={handleOpenGame}
            onToast={showToast}
          />
        )}
        {view === "insights" && (
          <InsightsView
            settings={settings}
            onOpenGame={handleOpenGame}
            onOpenStudies={(tab = "opening") => {
              setStudiesTab(tab);
              setView("studies");
            }}
            refreshToken={insightsRefresh}
          />
        )}
        {view === "studies" && (
          <StudiesView
            settings={settings}
            refreshToken={insightsRefresh}
            initialTab={studiesTab}
            onOpenGame={handleOpenGame}
            onToast={showToast}
          />
        )}
      </main>

      {showImport && (
        <ImportModal
          settings={settings}
          onClose={() => setShowImport(false)}
          onImported={handleImported}
          onBulkStarted={(_jobId, rememberUsername) => {
            if (rememberUsername) {
              const exists = settings.my_usernames.some(
                (u) => u.toLowerCase() === rememberUsername.toLowerCase()
              );
              if (!exists) {
                handleSaveSettings({ my_usernames: [...settings.my_usernames, rememberUsername] }).catch(() => {});
              }
            }
          }}
          onToast={showToast}
        />
      )}

      {showSettings && (
        <SettingsModal
          settings={settings}
          health={health}
          onSave={handleSaveSettings}
          onClose={() => setShowSettings(false)}
        />
      )}

      {toast && <div className={`toast ${toast.isError ? "error" : ""}`}>{toast.msg}</div>}
    </div>
  );
}
