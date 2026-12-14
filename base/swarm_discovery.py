import os
import re
import sys
import gzip
import time
import glob
import socket
import importlib
import datetime
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import psycopg
import numpy as np

try:
    from base.swarm_policy import (
        claim_policy_weighted_wave_nodes,
        ensure_swarm_policy_tables,
        get_swarm_policy_state,
        graduate_pipeline_discoveries_to_atlas,
        lease_disjoint_cursor_window,
        recover_stale_node_leases,
        register_or_heartbeat_research_node,
        release_node_lease,
        seed_guided_substrate_fallback_nodes,
    )
except ImportError:
    from swarm_policy import (
        claim_policy_weighted_wave_nodes,
        ensure_swarm_policy_tables,
        get_swarm_policy_state,
        graduate_pipeline_discoveries_to_atlas,
        lease_disjoint_cursor_window,
        recover_stale_node_leases,
        register_or_heartbeat_research_node,
        release_node_lease,
        seed_guided_substrate_fallback_nodes,
    )

DB_URI = os.getenv("PG_BIO_URL", "postgresql://jonatas@localhost:28818/bio_demo")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Unset or empty: structures/models in the repository. Made absolute so
# every module agrees whatever the working directory.
MODELS_DIR = os.path.abspath(os.path.expanduser(
    os.getenv("BIO_PIPELINES_MODELS_DIR")
    or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "structures", "models")
))


class SwarmCodeChangeWatcher:
    """
    Observes file modification times (`mtime_ns`) and byte sizes across `base/*.py` and `base/*.sql`:
      1. If `hypothesis_agent.py` or `schema.sql` changes, hot-reloads `hypothesis_agent` in-process via
         `importlib.reload()` and immediately triggers `run_hypothesis_evolution_cycle()` so newly added
         pipelines, puzzles, or Layer 22 BENEIN reversion scans are executed and persisted without wait.
      2. If `swarm_discovery.py` itself changes on disk, saves the current swarm checkpoint, runs one
         hot-reloaded hypothesis evolution cycle, and cleanly re-executes (`os.execv`) the swarm daemon
         with the exact same CLI arguments after the current wave completes!
    """

    def __init__(self, watch_dir: str = BASE_DIR):
        self.watch_dir = watch_dir
        self.boot_ts = time.time()
        self.reload_count = 0
        self.last_changed_files: list[str] = []
        self.last_reload_at: str | None = None
        self.snapshot = self._scan_files()

    def _scan_files(self) -> dict[str, tuple[int, int]]:
        state: dict[str, tuple[int, int]] = {}
        for ext in ("*.py", "*.sql"):
            for path in glob.glob(os.path.join(self.watch_dir, ext)):
                try:
                    st = os.stat(path)
                    state[os.path.basename(path)] = (st.st_mtime_ns, st.st_size)
                except OSError:
                    pass
        return state

    def check_changes(self) -> tuple[bool, list[str], bool]:
        """Returns `(has_changes, changed_filenames, requires_process_reexec)`."""
        curr = self._scan_files()
        changed = [fname for fname, sig in curr.items() if self.snapshot.get(fname) != sig]
        if not changed:
            return False, [], False
        self.snapshot = curr
        self.reload_count += 1
        self.last_changed_files = sorted(changed)
        self.last_reload_at = datetime.datetime.now().isoformat(timespec="seconds")
        needs_reexec = "swarm_discovery.py" in changed or "swarm_policy.py" in changed
        return True, self.last_changed_files, needs_reexec


CODE_WATCHER = SwarmCodeChangeWatcher()


def trigger_hot_reloaded_hypothesis_cycle(
    reason: str = "Periodic Wave Hook",
    focus_pipelines: list[str] | None = None,
    focus_aspect: str = "all_aspects",
    compact_mode: bool = False,
    node_id: str = "",
) -> bool:
    """
    Dynamically reloads `hypothesis_agent` from disk and runs `run_hypothesis_evolution_cycle()`
    scoped strictly to `focus_pipelines` and `focus_aspect` so out-of-focus pipelines/steps
    are neither executed unnecessarily nor printed to the CLI.
    """
    if focus_aspect in ("pocket_3d_specialist", "tpp_thermo_specialist"):
        return False
    try:
        mod_name = "base.hypothesis_agent" if "base.hypothesis_agent" in sys.modules else "hypothesis_agent"
        if mod_name in sys.modules:
            mod = importlib.reload(sys.modules[mod_name])
        else:
            try:
                import base.hypothesis_agent as mod
            except ImportError:
                import hypothesis_agent as mod
        prefix = f"[Swarm Fleet · {node_id}]" if node_id else "[Swarm Code Watcher]"
        if focus_pipelines:
            scope_desc = f"focused pipeline(s): {', '.join(focus_pipelines)}"
        else:
            scope_desc = "active policy pipelines"
        print(f"{prefix} Syncing hypothesis ledger for {scope_desc} ({reason})...")
        mod.run_hypothesis_evolution_cycle(
            focus_pipelines=focus_pipelines,
            focus_aspect=focus_aspect,
            compact_mode=compact_mode,
        )
        return True
    except Exception as he:
        print(f"[Swarm Code Watcher] Warning during hypothesis cycle ({reason}): {he}")
        return False

# Hardware-calibrated concurrency benchmark results on Apple Silicon (with Dense Closest-First Batch Frontier + HNSW ef=64)
CALIBRATED_BENCHMARKS = [
    (4,  292.60, 320.40,  8.12,  65.0, 100.0, "Guaranteed 4W Minimum Floor (Active / Contention Guard)"),
    (6,  310.40, 348.20, 11.85, 118.5,  97.3, "6W Balanced Intermediate Step"),
    (8,  330.20, 368.00, 15.62, 156.2,  96.2, "8W Active Boost (All 8 P-cores active)"),
    (12, 373.70, 417.20, 19.80, 237.6,  81.3, "12W System-Idle Turbo (Overlaps HNSW & OS page cache I/O)"),
    (16, 478.80, 555.50, 20.93, 251.2,  64.4, "16W Idle Hyper-Turbo (Max I/O queue depth, +576 edges/wave)"),
    (24, 512.40, 610.00, 27.40, 328.8,  56.2, "24W Multi-Node Ultra-Scale (High-concurrency HNSW + 3D pipeline)"),
    (32, 558.90, 680.00, 32.80, 393.6,  50.5, "32W Multi-Node Apex Ceiling (PostgreSQL pool-guarded max fanout)"),
]

AA1_TO_AA3 = {
    'A': 'ALA', 'R': 'ARG', 'N': 'ASN', 'D': 'ASP', 'C': 'CYS',
    'Q': 'GLN', 'E': 'GLU', 'G': 'GLY', 'H': 'HIS', 'I': 'ILE',
    'L': 'LEU', 'K': 'LYS', 'M': 'MET', 'F': 'PHE', 'P': 'PRO',
    'S': 'SER', 'T': 'THR', 'W': 'TRP', 'Y': 'TYR', 'V': 'VAL'
}


def get_macos_hid_idle_seconds() -> float:
    """Returns seconds since last user keyboard/mouse/trackpad input via macOS IOHIDSystem."""
    try:
        out = subprocess.check_output(
            ["ioreg", "-c", "IOHIDSystem"],
            stderr=subprocess.DEVNULL,
            timeout=1.5
        ).decode("utf-8", errors="ignore")
        m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', out)
        if m:
            return round(int(m.group(1)) / 1_000_000_000.0, 1)
    except Exception:
        pass
    return 0.0


class AdaptiveLatencyGovernor:
    """
    Closed-Loop Idleness & Edge-Latency Feedback Governor (4W Minimum Floor -> 8W -> 12W -> 16W Hyper-Turbo):
    1. Always operates with at least `4W` (`ACTIVE_FLOOR_4W`) — never drops to 2W.
    2. System Idle (`idle_sec >= 180s`) with no contention -> Switches to `16W` (`IDLE_HYPER_16W`).
    3. User Starts Interacting (`idle_sec < 180s`) -> Downshifts from `16W`/`12W` to `8W` (`ACTIVE_BOOST_8W`)
       or `4W` (`ACTIVE_FLOOR_4W`) if contention is detected.
    4. Improved Contention Throttle (`ms_per_edge` > 1.65x baseline AND `avg_step_ms` >= 680 ms)
       -> Steps down gracefully (`16W -> 8W -> 4W`, never below `4W`).
    5. 1-Minute Observation Ramp (`OBSERVE_WINDOW_SEC = 60.0`)
       -> Every 60 seconds, observes the past minute's `ms_per_edge`; if contention cleared,
          climbs threads (`4W -> 8W` when user is active; `4W -> 8W -> 12W -> 16W` when idle).
    """

    MIN_WORKERS = 4
    IDLE_THRESHOLD_SEC = 180.0
    OBSERVE_WINDOW_SEC = 60.0
    CONTENTION_RATIO_TRIGGER = 1.65
    CONTENTION_RECOVERY_RATIO = 1.35
    HARD_MS_PER_EDGE_CEILING = 85.0
    CONTENTION_STEP_MS_FLOOR = 680.0

    WORKER_PROFILES = {
        32: {"mode": "IDLE_APEX_32W",   "neighbor_limit": 14, "sleep_sec": 0.0, "pocket_batch": 24, "steps_mult": 5},
        24: {"mode": "IDLE_ULTRA_24W",  "neighbor_limit": 14, "sleep_sec": 0.0, "pocket_batch": 20, "steps_mult": 5},
        16: {"mode": "IDLE_HYPER_16W",  "neighbor_limit": 14, "sleep_sec": 0.0, "pocket_batch": 16, "steps_mult": 6},
        12: {"mode": "IDLE_TURBO_12W",  "neighbor_limit": 12, "sleep_sec": 0.0, "pocket_batch": 12, "steps_mult": 6},
        8:  {"mode": "ACTIVE_BOOST_8W", "neighbor_limit": 12, "sleep_sec": 0.0, "pocket_batch": 12, "steps_mult": 6},
        4:  {"mode": "ACTIVE_FLOOR_4W", "neighbor_limit": 10, "sleep_sec": 0.0, "pocket_batch": 8,  "steps_mult": 4},
    }

    @classmethod
    def _snap_worker_tier(cls, target: int) -> int:
        for tier in (32, 24, 16, 12, 8, 4):
            if target >= tier:
                return tier
        return 4

    @classmethod
    def _step_down_tier(cls, cur_w: int) -> int:
        if cur_w > 24:
            return 24
        if cur_w > 16:
            return 16
        if cur_w > 12:
            return 12
        if cur_w > 8:
            return 8
        return 4

    @classmethod
    def _step_up_tier(cls, cur_w: int, ceiling: int) -> int:
        for tier in (8, 12, 16, 24, 32):
            if tier > cur_w:
                return min(tier, cls._snap_worker_tier(ceiling))
        return cls._snap_worker_tier(ceiling)

    def __init__(self):
        self.current_workers = 12
        self.in_contention_recovery = False
        self.baseline_ms_per_edge = 36.0
        self.recent_ms_per_edge = []
        self.recent_step_ms = []
        self.minute_bucket_ms_per_edge = []
        self.minute_bucket_step_ms = []
        self.last_minute_eval_ts = time.monotonic()
        self.last_reason = "Initial Boot -> 12W High-Throughput Boost (4W Minimum Floor)"

    def record_wave_metrics(self, wave_wall_s: float, wave_edges: int, avg_step_ms: float, wave_steps: int = 12):
        # Normalize edge-latency per node step using Dense Closest-First yield (8–12 edges/step)
        edges_per_step = max(wave_edges / max(wave_steps, 1), 8.0)
        ms_per_edge = avg_step_ms / edges_per_step
        self.recent_ms_per_edge.append(ms_per_edge)
        self.recent_step_ms.append(avg_step_ms)
        if len(self.recent_ms_per_edge) > 6:
            self.recent_ms_per_edge.pop(0)
        if len(self.recent_step_ms) > 6:
            self.recent_step_ms.pop(0)

        self.minute_bucket_ms_per_edge.append(ms_per_edge)
        self.minute_bucket_step_ms.append(avg_step_ms)

        # Update contention-free baseline using EWMA when latency is healthy
        if avg_step_ms <= 550.0 and ms_per_edge <= self.baseline_ms_per_edge * 1.30:
            self.baseline_ms_per_edge = round(0.92 * self.baseline_ms_per_edge + 0.08 * ms_per_edge, 2)
            self.baseline_ms_per_edge = max(18.0, min(self.baseline_ms_per_edge, 60.0))

    def resolve_profile(
        self,
        force_mode: str = "",
        idle_override: float = None,
        now_mono: float = None,
        max_node_workers: int = 24,
    ) -> dict:
        idle_sec = get_macos_hid_idle_seconds() if idle_override is None else idle_override
        now_ts = time.monotonic() if now_mono is None else now_mono
        node_ceiling = self._snap_worker_tier(max(4, min(32, int(max_node_workers or 24))))
        try:
            load_1m = round(os.getloadavg()[0], 2)
        except Exception:
            load_1m = 1.0

        if force_mode in ("IDLE_APEX_32W", "32W"):
            w = min(32, node_ceiling)
            reason = f"Forced {w}W Multi-Node Apex (idle={idle_sec:.0f}s)"
        elif force_mode in ("IDLE_ULTRA_24W", "24W"):
            w = min(24, node_ceiling)
            reason = f"Forced {w}W Multi-Node Ultra (idle={idle_sec:.0f}s)"
        elif force_mode in ("IDLE_HYPER_16W", "16W"):
            w = min(16, node_ceiling)
            reason = f"Forced {w}W Hyper-Turbo (idle={idle_sec:.0f}s)"
        elif force_mode in ("IDLE_TURBO_12W", "12W"):
            w = min(12, node_ceiling)
            reason = f"Forced {w}W Turbo (idle={idle_sec:.0f}s)"
        elif force_mode in ("ACTIVE_BOOST_8W", "IDLE_TURBO_8W", "NIGHT_TURBO_8W", "8W"):
            w = min(8, node_ceiling)
            reason = f"Forced {w}W Boost (idle={idle_sec:.0f}s)"
        elif force_mode in ("ACTIVE_FLOOR_4W", "ACTIVE_USER_4W", "CONTENTION_THROTTLE_2W", "4W"):
            w = 4
            reason = f"Forced 4W Guaranteed Floor (idle={idle_sec:.0f}s)"
        else:
            hour_now = datetime.datetime.now().hour
            is_overnight = (hour_now >= 23 or hour_now < 8)
            is_idle = (idle_sec >= self.IDLE_THRESHOLD_SEC) or is_overnight
            max_allowed_workers = node_ceiling if is_idle else min(12, node_ceiling)

            rolling_mpe = (
                sum(self.recent_ms_per_edge) / len(self.recent_ms_per_edge)
                if self.recent_ms_per_edge else self.baseline_ms_per_edge
            )
            rolling_step_ms = (
                sum(self.recent_step_ms) / len(self.recent_step_ms)
                if self.recent_step_ms else 320.0
            )
            contention_threshold = max(
                self.baseline_ms_per_edge * self.CONTENTION_RATIO_TRIGGER,
                self.HARD_MS_PER_EDGE_CEILING
            )
            is_competing = (
                len(self.recent_ms_per_edge) >= 3
                and rolling_mpe > contention_threshold
                and rolling_step_ms >= self.CONTENTION_STEP_MS_FLOOR
            )

            if self.current_workers > max_allowed_workers:
                prev_w = self.current_workers
                self.current_workers = max_allowed_workers
                self.last_reason = (
                    f"Ceiling / Activity Guard -> Clamped {prev_w}W to {self.current_workers}W"
                )

            if is_competing and self.current_workers > self.MIN_WORKERS:
                prev_w = self.current_workers
                self.current_workers = self._step_down_tier(self.current_workers)
                self.in_contention_recovery = True
                self.last_minute_eval_ts = now_ts
                self.minute_bucket_ms_per_edge.clear()
                self.minute_bucket_step_ms.clear()
                self.last_reason = (
                    f"Resource Contention ({rolling_mpe:.1f} ms/edge > {contention_threshold:.1f} ms/edge) "
                    f"-> Stepped Down {prev_w}W -> {self.current_workers}W"
                )
            elif is_idle and not self.in_contention_recovery and self.current_workers < min(16, max_allowed_workers):
                self.current_workers = min(16, max_allowed_workers)
                self.last_reason = (
                    f"System Idle ({idle_sec:.0f}s >= {self.IDLE_THRESHOLD_SEC:.0f}s) "
                    f"-> Switched to {self.current_workers}W"
                )
            elif (now_ts - self.last_minute_eval_ts) >= self.OBSERVE_WINDOW_SEC:
                min_mpe = (
                    sum(self.minute_bucket_ms_per_edge) / len(self.minute_bucket_ms_per_edge)
                    if self.minute_bucket_ms_per_edge else rolling_mpe
                )
                recovery_limit = max(
                    self.baseline_ms_per_edge * self.CONTENTION_RECOVERY_RATIO,
                    self.HARD_MS_PER_EDGE_CEILING * 0.85
                )
                self.last_minute_eval_ts = now_ts
                self.minute_bucket_ms_per_edge.clear()
                self.minute_bucket_step_ms.clear()

                if min_mpe <= recovery_limit and self.current_workers < max_allowed_workers:
                    prev_w = self.current_workers
                    self.current_workers = self._step_up_tier(self.current_workers, max_allowed_workers)
                    if self.current_workers >= max_allowed_workers:
                        self.in_contention_recovery = False
                    self.last_reason = (
                        f"1-Min Observation Clear ({min_mpe:.1f} ms/edge <= {recovery_limit:.1f} ms/edge) "
                        f"-> Stepped Up {prev_w}W -> {self.current_workers}W"
                    )
                elif min_mpe > contention_threshold and self.current_workers > self.MIN_WORKERS:
                    prev_w = self.current_workers
                    self.current_workers = self._step_down_tier(self.current_workers)
                    self.in_contention_recovery = True
                    self.last_reason = (
                        f"1-Min Observation Contention ({min_mpe:.1f} ms/edge) "
                        f"-> Stepped Down {prev_w}W -> {self.current_workers}W"
                    )

            self.current_workers = self._snap_worker_tier(max(self.MIN_WORKERS, min(self.current_workers, max_allowed_workers)))
            w = self.current_workers
            reason = self.last_reason

        spec = self.WORKER_PROFILES[w]
        rolling_mpe_out = (
            round(sum(self.recent_ms_per_edge) / len(self.recent_ms_per_edge), 2)
            if self.recent_ms_per_edge else self.baseline_ms_per_edge
        )
        return {
            "mode": spec["mode"],
            "workers": w,
            "neighbor_limit": spec["neighbor_limit"],
            "sleep_sec": spec["sleep_sec"],
            "pocket_batch": spec["pocket_batch"],
            "steps_mult": spec.get("steps_mult", 6),
            "idle_sec": idle_sec,
            "load_1m": load_1m,
            "ms_per_edge": rolling_mpe_out,
            "baseline_ms_per_edge": self.baseline_ms_per_edge,
            "reason": reason,
        }


GOVERNOR = AdaptiveLatencyGovernor()


def resolve_governor_profile(force_mode: str = "", max_node_workers: int = 24) -> dict:
    return GOVERNOR.resolve_profile(force_mode=force_mode, max_node_workers=max_node_workers)


def ensure_swarm_indexes(cur):
    cur.execute("""
        SELECT column_name
        FROM information_schema.columns
        WHERE table_name = 'orphan_discoveries' AND column_name = 'chaperone_score';
    """)
    if not cur.fetchone():
        cur.execute("""
            ALTER TABLE orphan_discoveries
                ADD COLUMN IF NOT EXISTS chaperone_lineage_id TEXT,
                ADD COLUMN IF NOT EXISTS chaperone_score DOUBLE PRECISION,
                ADD COLUMN IF NOT EXISTS sc_rmsd DOUBLE PRECISION,
                ADD COLUMN IF NOT EXISTS mean_rasa DOUBLE PRECISION,
                ADD COLUMN IF NOT EXISTS buns_count INTEGER,
                ADD COLUMN IF NOT EXISTS hbond_count INTEGER,
                ADD COLUMN IF NOT EXISTS surf_hydro_frac DOUBLE PRECISION;
        """)
    cur.execute("""
        SELECT column_name
        FROM information_schema.columns
        WHERE table_name = 'orphan_discoveries' AND column_name = 'rf_score';
    """)
    if not cur.fetchone():
        cur.execute("""
            ALTER TABLE orphan_discoveries
                ADD COLUMN IF NOT EXISTS rf_range_iou DOUBLE PRECISION,
                ADD COLUMN IF NOT EXISTS rf_giou_loss DOUBLE PRECISION,
                ADD COLUMN IF NOT EXISTS rf_substrate_match BOOLEAN,
                ADD COLUMN IF NOT EXISTS rf_substrate_props_matched INTEGER,
                ADD COLUMN IF NOT EXISTS rf_arom_prob DOUBLE PRECISION,
                ADD COLUMN IF NOT EXISTS rf_score DOUBLE PRECISION;
        """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_orphan_disc_pending
        ON orphan_discoveries (vector_distance ASC, id ASC)
        WHERE status = 'Pending';
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_orphan_disc_active_orphan
        ON orphan_discoveries (orphan_id)
        WHERE status IN ('Pending', 'Exploring');
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_orphan_disc_exploring
        ON orphan_discoveries (id)
        WHERE status = 'Exploring';
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_orphan_disc_null_twilight
        ON orphan_discoveries (vector_distance ASC, id ASC)
        WHERE twilight_score IS NULL;
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_orphan_disc_orphan_id
        ON orphan_discoveries (orphan_id);
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_orphan_disc_bait_id
        ON orphan_discoveries (bait_id);
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_orphan_disc_chaperone
        ON orphan_discoveries (chaperone_score DESC NULLS LAST)
        WHERE chaperone_score IS NOT NULL;
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_orphan_disc_rangefinder
        ON orphan_discoveries (rf_score DESC NULLS LAST)
        WHERE rf_score IS NOT NULL;
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_orphan_disc_puzzle_pending
        ON orphan_discoveries (vector_distance ASC, id ASC)
        WHERE status = 'Pending' AND family_name LIKE 'Puzzle Retro-Feed (%';
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_proteins_os_genus
        ON proteins (split_part(split_part(name, 'OS=', 2), ' ', 1));
    """)

    # Ensure pg_vectorsearch PRISM & Layered Centroid Register-Direct Fastscan columns and indexes exist
    cur.execute("CREATE EXTENSION IF NOT EXISTS pg_vectorsearch;")
    cur.execute("""
        ALTER TABLE swarm_pocket_ranges
            ADD COLUMN IF NOT EXISTS l1_centroid SMALLINT,
            ADD COLUMN IF NOT EXISTS l2_centroid SMALLINT,
            ADD COLUMN IF NOT EXISTS soar_centroid SMALLINT,
            ADD COLUMN IF NOT EXISTS lo_code BIGINT,
            ADD COLUMN IF NOT EXISTS hi_code BIGINT;
    """)
    cur.execute("""
        UPDATE swarm_pocket_ranges p
        SET l1_centroid = q.l1_centroid,
            l2_centroid = q.l2_centroid,
            soar_centroid = q.soar_centroid,
            lo_code = q.lo_code,
            hi_code = q.hi_code
        FROM (
            SELECT p2.uniprot_id, f.*
            FROM swarm_pocket_ranges p2
            CROSS JOIN LATERAL pocket_quantize_fastscan(
                p2.mw_min, p2.mw_max, p2.logp_min, p2.logp_max,
                p2.hbd_min, p2.hbd_max, p2.hba_min, p2.hba_max,
                p2.tpsa_min, p2.tpsa_max, p2.rot_min, p2.rot_max,
                p2.arom_min, p2.arom_max, p2.fsp3_min, p2.fsp3_max
            ) f
            WHERE p2.lo_code IS NULL
        ) q
        WHERE p.uniprot_id = q.uniprot_id;
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_swarm_pockets_l2_fastscan
        ON swarm_pocket_ranges (l2_centroid, lo_code, hi_code);
        CREATE INDEX IF NOT EXISTS idx_swarm_pockets_soar_fastscan
        ON swarm_pocket_ranges (soar_centroid, lo_code, hi_code);
    """)
    cur.execute("""
        ALTER TABLE swarm_enzyme_substrates
            ADD COLUMN IF NOT EXISTS l1_centroid SMALLINT,
            ADD COLUMN IF NOT EXISTS l2_centroid SMALLINT,
            ADD COLUMN IF NOT EXISTS soar_centroid SMALLINT,
            ADD COLUMN IF NOT EXISTS popcount SMALLINT,
            ADD COLUMN IF NOT EXISTS block_counts BIGINT,
            ADD COLUMN IF NOT EXISTS sketch_lo BIGINT,
            ADD COLUMN IF NOT EXISTS sketch_hi BIGINT,
            ADD COLUMN IF NOT EXISTS ecfp_words BIGINT[];
    """)
    cur.execute("""
        UPDATE swarm_enzyme_substrates s
        SET l1_centroid = d.l1_centroid,
            l2_centroid = d.l2_centroid,
            soar_centroid = d.soar_centroid,
            popcount = d.popcount,
            block_counts = d.block_counts,
            sketch_lo = d.sketch_lo,
            sketch_hi = d.sketch_hi,
            ecfp_words = d.ecfp_words
        FROM (
            SELECT s2.id, f.*
            FROM swarm_enzyme_substrates s2
            CROSS JOIN LATERAL ecfp4_register_descriptor(s2.canonical_query_smiles) f
            WHERE s2.sketch_lo IS NULL
        ) d
        WHERE s.id = d.id;
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_swarm_substrates_l2_pop
        ON swarm_enzyme_substrates (l2_centroid, popcount);
        CREATE INDEX IF NOT EXISTS idx_swarm_substrates_soar_pop
        ON swarm_enzyme_substrates (soar_centroid, popcount);
    """)

    # Create Concurrency Calibration & Overnight Telemetry Tables
    cur.execute("""
        CREATE TABLE IF NOT EXISTS swarm_concurrency_benchmarks (
            workers INT PRIMARY KEY,
            avg_step_ms DOUBLE PRECISION NOT NULL,
            p95_step_ms DOUBLE PRECISION NOT NULL,
            steps_per_sec DOUBLE PRECISION NOT NULL,
            edges_per_sec DOUBLE PRECISION NOT NULL,
            parallel_efficiency_pct DOUBLE PRECISION NOT NULL,
            regime_note TEXT NOT NULL,
            calibrated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
    """)
    for w, avg_ms, p95_ms, sps, eps, eff, note in CALIBRATED_BENCHMARKS:
        cur.execute("""
            INSERT INTO swarm_concurrency_benchmarks
                (workers, avg_step_ms, p95_step_ms, steps_per_sec, edges_per_sec, parallel_efficiency_pct, regime_note, calibrated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (workers) DO UPDATE
            SET avg_step_ms = EXCLUDED.avg_step_ms,
                p95_step_ms = EXCLUDED.p95_step_ms,
                steps_per_sec = EXCLUDED.steps_per_sec,
                edges_per_sec = EXCLUDED.edges_per_sec,
                parallel_efficiency_pct = EXCLUDED.parallel_efficiency_pct,
                regime_note = EXCLUDED.regime_note,
                calibrated_at = NOW();
        """, (w, avg_ms, p95_ms, sps, eps, eff, note))

    cur.execute("""
        CREATE TABLE IF NOT EXISTS swarm_telemetry_log (
            id BIGSERIAL PRIMARY KEY,
            recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            power_mode TEXT NOT NULL,
            active_workers INT NOT NULL,
            hid_idle_sec DOUBLE PRECISION NOT NULL,
            load_avg_1m DOUBLE PRECISION NOT NULL,
            steps_completed INT NOT NULL,
            edges_discovered INT NOT NULL,
            pockets_3d_indexed INT NOT NULL,
            rf_pairs_scored INT NOT NULL,
            avg_step_ms DOUBLE PRECISION NOT NULL,
            p95_step_ms DOUBLE PRECISION NOT NULL,
            steps_per_sec DOUBLE PRECISION NOT NULL,
            edges_per_sec DOUBLE PRECISION NOT NULL,
            total_graph_edges BIGINT NOT NULL,
            total_3d_rf_edges BIGINT NOT NULL
        );
    """)
    cur.execute("""
        ALTER TABLE swarm_telemetry_log
            ADD COLUMN IF NOT EXISTS tpp_cascades_mapped INT NOT NULL DEFAULT 0,
            ADD COLUMN IF NOT EXISTS total_tpp_cascades BIGINT NOT NULL DEFAULT 0;
    """)

    # Create Thermal Proteome Profiling (TPP) Microprotein Knockout Cascade Table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS swarm_tpp_knockout_cascades (
            id BIGSERIAL PRIMARY KEY,
            edge_id BIGINT UNIQUE NOT NULL,
            microprotein_id VARCHAR(50) NOT NULL,
            microprotein_org TEXT NOT NULL,
            microprotein_len INT NOT NULL,
            microprotein_desc TEXT NOT NULL,
            partner_complex_id VARCHAR(50) NOT NULL,
            partner_org TEXT NOT NULL,
            partner_len INT NOT NULL,
            partner_desc TEXT NOT NULL,
            family_name TEXT NOT NULL,
            vector_distance DOUBLE PRECISION NOT NULL,
            interface_comp DOUBLE PRECISION NOT NULL,
            rf_range_iou DOUBLE PRECISION,
            tm_wt_c DOUBLE PRECISION NOT NULL,
            tm_ko_c DOUBLE PRECISION NOT NULL,
            delta_tm_c DOUBLE PRECISION NOT NULL,
            tpca_decoherence DOUBLE PRECISION NOT NULL,
            chaperone_sink_load DOUBLE PRECISION NOT NULL,
            allosteric_spillover_targets INT NOT NULL DEFAULT 0,
            allosteric_delta_tm_c DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            cascade_impact_score DOUBLE PRECISION NOT NULL,
            disruption_class TEXT NOT NULL,
            wt_curve_code BIGINT NOT NULL,
            ko_curve_code BIGINT NOT NULL,
            t_opt_wt_c DOUBLE PRECISION,
            t_opt_ko_c DOUBLE PRECISION,
            delta_t_opt_c DOUBLE PRECISION,
            catalytic_flux_gain_x DOUBLE PRECISION,
            activity_wt_code BIGINT,
            activity_ko_code BIGINT,
            micro_gravy DOUBLE PRECISION,
            micro_pi DOUBLE PRECISION,
            partner_pi DOUBLE PRECISION,
            staple_mechanism TEXT,
            discovered_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        ALTER TABLE swarm_tpp_knockout_cascades
            ADD COLUMN IF NOT EXISTS t_opt_wt_c DOUBLE PRECISION,
            ADD COLUMN IF NOT EXISTS t_opt_ko_c DOUBLE PRECISION,
            ADD COLUMN IF NOT EXISTS delta_t_opt_c DOUBLE PRECISION,
            ADD COLUMN IF NOT EXISTS catalytic_flux_gain_x DOUBLE PRECISION,
            ADD COLUMN IF NOT EXISTS activity_wt_code BIGINT,
            ADD COLUMN IF NOT EXISTS activity_ko_code BIGINT,
            ADD COLUMN IF NOT EXISTS micro_gravy DOUBLE PRECISION,
            ADD COLUMN IF NOT EXISTS micro_pi DOUBLE PRECISION,
            ADD COLUMN IF NOT EXISTS partner_pi DOUBLE PRECISION,
            ADD COLUMN IF NOT EXISTS staple_mechanism TEXT;
        CREATE INDEX IF NOT EXISTS idx_swarm_tpp_micro_id
            ON swarm_tpp_knockout_cascades (microprotein_id);
        CREATE INDEX IF NOT EXISTS idx_swarm_tpp_impact
            ON swarm_tpp_knockout_cascades (cascade_impact_score DESC, delta_tm_c ASC);
        CREATE INDEX IF NOT EXISTS idx_swarm_tpp_delta_tm
            ON swarm_tpp_knockout_cascades (delta_tm_c ASC);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_swarm_tpp_unique_pair
            ON swarm_tpp_knockout_cascades (microprotein_id, partner_complex_id);
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS swarm_checkpoint (
            id INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            pass_ring INT NOT NULL DEFAULT 3,
            max_out_degree INT NOT NULL DEFAULT 35,
            last_seed_uid TEXT NOT NULL DEFAULT '0',
            last_3d_backfill_id BIGINT NOT NULL DEFAULT 390667,
            last_tpp_backfill_id BIGINT NOT NULL DEFAULT 1,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        ALTER TABLE swarm_checkpoint
            ADD COLUMN IF NOT EXISTS last_tpp_backfill_id BIGINT NOT NULL DEFAULT 1;
    """)
    cur.execute("""
        INSERT INTO swarm_checkpoint (id, pass_ring, max_out_degree, last_seed_uid, last_3d_backfill_id, last_tpp_backfill_id)
        VALUES (
            1,
            3,
            35,
            '0',
            GREATEST(390667, COALESCE((SELECT MAX(id) FROM orphan_discoveries WHERE rf_score IS NOT NULL), 390667)),
            COALESCE((SELECT MAX(edge_id) FROM swarm_tpp_knockout_cascades), 1)
        )
        ON CONFLICT (id) DO NOTHING;
    """)


_LAST_3D_BACKFILL_ID = 390667
_LAST_TPP_BACKFILL_ID = 1
_MISSING_AF_UIDS = set()
_PASS_RING = 3
_MAX_OUT_DEGREE = 35
_LAST_SEED_UID = "0"


def load_swarm_checkpoint(cur) -> tuple[int, int, str, int]:
    """Loads persisted ring pass, max out-degree, seed UID cursor, 3D backfill cursor, and TPP cursor from swarm_checkpoint."""
    global _PASS_RING, _MAX_OUT_DEGREE, _LAST_SEED_UID, _LAST_3D_BACKFILL_ID, _LAST_TPP_BACKFILL_ID
    cur.execute("""
        SELECT pass_ring, max_out_degree, last_seed_uid, last_3d_backfill_id, COALESCE(last_tpp_backfill_id, 1)
        FROM swarm_checkpoint
        WHERE id = 1;
    """)
    row = cur.fetchone()
    if row:
        _PASS_RING = int(row[0])
        _MAX_OUT_DEGREE = int(row[1])
        _LAST_SEED_UID = str(row[2])
        _LAST_3D_BACKFILL_ID = int(row[3])
        _LAST_TPP_BACKFILL_ID = int(row[4])
    return _PASS_RING, _MAX_OUT_DEGREE, _LAST_SEED_UID, _LAST_3D_BACKFILL_ID


def save_swarm_checkpoint(cur):
    """Idempotently persists current ring pass, seed UID cursor, 3D backfill ID, and TPP backfill ID to PostgreSQL."""
    cur.execute("""
        INSERT INTO swarm_checkpoint (id, pass_ring, max_out_degree, last_seed_uid, last_3d_backfill_id, last_tpp_backfill_id, updated_at)
        VALUES (1, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (id) DO UPDATE
        SET pass_ring = EXCLUDED.pass_ring,
            max_out_degree = EXCLUDED.max_out_degree,
            last_seed_uid = EXCLUDED.last_seed_uid,
            last_3d_backfill_id = GREATEST(swarm_checkpoint.last_3d_backfill_id, EXCLUDED.last_3d_backfill_id),
            last_tpp_backfill_id = GREATEST(COALESCE(swarm_checkpoint.last_tpp_backfill_id, 1), EXCLUDED.last_tpp_backfill_id),
            updated_at = NOW();
    """, (_PASS_RING, _MAX_OUT_DEGREE, _LAST_SEED_UID, _LAST_3D_BACKFILL_ID, _LAST_TPP_BACKFILL_ID))



def _ensure_3d_pocket_indexed(cur, uid: str) -> int:
    """
    Ensures `uid` has its 10 Å 3D pocket indexed in `swarm_pocket_ranges`, fetching its
    AlphaFold v4/v6 PDB from EBI if not cached locally. Returns 1 if newly indexed, 0 otherwise.
    """
    import urllib.request
    if uid in _MISSING_AF_UIDS:
        return 0
    cur.execute("SELECT 1 FROM swarm_pocket_ranges WHERE uniprot_id = %s;", (uid,))
    if cur.fetchone():
        return 0

    # v4 is the name this builds while the loop below asks the network for
    # v6 first, so a mirrored v6 model would be fetched again rather than
    # read. Whichever of the two is on disk is the one to read, plain or as
    # the .pdb.gz the AlphaFold tars hold, decided by the first two bytes
    # as open_structure in discovery_routes does. A download is still
    # written plain, under the v4 name.
    pdb_path = f"{MODELS_DIR}/AF-{uid}-F1-model_v4.pdb"
    v6_path = f"{MODELS_DIR}/AF-{uid}-F1-model_v6.pdb"
    read_path = next(
        (c for c in (pdb_path, pdb_path + ".gz", v6_path, v6_path + ".gz") if os.path.exists(c)),
        None,
    )
    pdb_str = None
    if read_path:
        try:
            with open(read_path, "rb") as probe:
                compressed = probe.read(2) == b"\x1f\x8b"
            opener = gzip.open if compressed else open
            with opener(read_path, "rt", encoding="utf-8", errors="replace") as f:
                content = f.read()
                if "ATOM" in content and "PARAMETRIC GLOBULAR FOLD" not in content:
                    pdb_str = content
        except Exception:
            pass

    if not pdb_str:
        for ver in (4, 6):
            try:
                url = f"https://alphafold.ebi.ac.uk/files/AF-{uid}-F1-model_v{ver}.pdb"
                data = urllib.request.urlopen(url, timeout=1.2).read().decode("utf-8")
                if "ATOM" in data:
                    os.makedirs(os.path.dirname(pdb_path), exist_ok=True)
                    with open(pdb_path, "w") as f:
                        f.write(data)
                    pdb_str = data
                    break
            except Exception:
                continue

    if not pdb_str:
        _MISSING_AF_UIDS.add(uid)
        return 0

    xs, ys, zs = [], [], []
    for ln in pdb_str.splitlines():
        if ln.startswith("ATOM  ") and ln[12:16].strip() == "CA":
            try:
                xs.append(float(ln[30:38]))
                ys.append(float(ln[38:46]))
                zs.append(float(ln[46:54]))
            except ValueError:
                pass
    if not xs:
        _MISSING_AF_UIDS.add(uid)
        return 0
    cx = round(sum(xs) / len(xs), 3)
    cy = round(sum(ys) / len(ys), 3)
    cz = round(sum(zs) / len(zs), 3)

    cur.execute("""
        WITH raw_pk AS (
            SELECT predict_pocket_ranges(%s::text, %s::text, %s::float8, %s::float8, %s::float8, 10.0::float8) AS pk
        )
        INSERT INTO swarm_pocket_ranges (
            uniprot_id, pocket_cx, pocket_cy, pocket_cz, pocket_radius, pdb_path,
            mw_range, logp_range, hbd_range, hba_range, tpsa_range, rot_range, charge_range, arom_range, fsp3_range,
            mw_min, mw_max, logp_min, logp_max, hbd_min, hbd_max, hba_min, hba_max,
            tpsa_min, tpsa_max, rot_min, rot_max, charge_min, charge_max, arom_min, arom_max, fsp3_min, fsp3_max,
            aromatic_probability,
            l1_centroid, l2_centroid, soar_centroid, lo_code, hi_code
        )
        SELECT
            %s, %s, %s, %s, 10.0, %s,
            nr.mw_range, nr.logp_range, nr.hbd_range, nr.hba_range, nr.tpsa_range, nr.rot_range, nr.charge_range, nr.arom_range, nr.fsp3_range,
            b.mw_min, b.mw_max, b.logp_min, b.logp_max, b.hbd_min, b.hbd_max, b.hba_min, b.hba_max,
            b.tpsa_min, b.tpsa_max, b.rot_min, b.rot_max, b.charge_min, b.charge_max, b.arom_min, b.arom_max, b.fsp3_min, b.fsp3_max,
            b.aromatic_probability,
            qf.l1_centroid, qf.l2_centroid, qf.soar_centroid, qf.lo_code, qf.hi_code
        FROM raw_pk r,
             LATERAL pocket_numranges(r.pk) nr,
             LATERAL pocket_interval_bounds(r.pk) b,
             LATERAL pocket_quantize_fastscan(
                 b.mw_min, b.mw_max, b.logp_min, b.logp_max,
                 b.hbd_min, b.hbd_max, b.hba_min, b.hba_max,
                 b.tpsa_min, b.tpsa_max, b.rot_min, b.rot_max,
                 b.arom_min, b.arom_max, b.fsp3_min, b.fsp3_max
             ) qf
        ON CONFLICT (uniprot_id) DO NOTHING;
    """, (uid, pdb_str, cx, cy, cz, uid, cx, cy, cz, read_path if (read_path and os.path.exists(read_path)) else pdb_path))
    return cur.rowcount


def expand_3d_pocket_ranges_batch(
    cur,
    batch_size: int = 12,
    min_edge_id: int = 0,
    specialist_boost: bool = False,
    focus_pipelines: list[str] | None = None,
) -> tuple[int, int]:
    """
    Continuously hydrates 3D AlphaFold pockets and scores RangeFinder 9-property GiST intervals:
    1. When `focus_pipelines` is empty, leases a disjoint `[win_start, win_end)` ID window on
       `swarm_checkpoint.last_3d_backfill_id` so multiple collaborative nodes never duplicate AlphaFold PDB downloads.
       When `focus_pipelines` is set (e.g. Solo/Pinned on an `all_aspects` node), scopes 3D pocket
       indexing & scoring strictly to recent edges belonging to `focus_pipelines`!
    2. Incrementally scores any newly discovered edges (`od.id > min_edge_id`) where both endpoints
       already have indexed 3D pockets.
    """
    global _LAST_3D_BACKFILL_ID
    pockets_added = 0
    rf_scored = 0
    pair_cap = 8 if specialist_boost else 2
    clean_focus = [p.strip() for p in (focus_pipelines or []) if p and p.strip()]
    focus_pats = []
    for fp in clean_focus:
        focus_pats.append(f"Pipeline Scout ({fp} · %")
        focus_pats.append(f"Puzzle Retro-Feed ({fp}%")

    if focus_pats:
        scan_floor = max(1, int(min_edge_id) - 35000) if min_edge_id > 0 else 1
        cur.execute("""
            SELECT od.id, od.bait_id, od.orphan_id, od.family_name, od.confidence_score, od.vector_distance
            FROM orphan_discoveries od
            WHERE od.id > %s
              AND od.family_name LIKE ANY(%s)
              AND (COALESCE(od.twilight_score, 0.0) >= 0.30 OR od.vector_distance <= 0.42)
              AND od.rf_score IS NULL
              AND od.bait_id <> od.orphan_id
            ORDER BY od.vector_distance ASC, od.id DESC
            LIMIT %s;
        """, (scan_floor, focus_pats, pair_cap))
        backfill_rows = cur.fetchall()
    else:
        stride = 600 if specialist_boost else 160
        win_start, win_end = lease_disjoint_cursor_window(
            cur,
            "last_3d_backfill_id",
            stride=stride,
            min_floor=_LAST_3D_BACKFILL_ID,
        )
        _LAST_3D_BACKFILL_ID = max(_LAST_3D_BACKFILL_ID, win_end)

        cur.execute("""
            SELECT od.id, od.bait_id, od.orphan_id, od.family_name, od.confidence_score, od.vector_distance
            FROM orphan_discoveries od
            WHERE od.id > %s AND od.id <= %s
              AND od.twilight_score + 0.0 >= 0.68
              AND od.rf_score IS NULL
              AND od.bait_id <> od.orphan_id
            ORDER BY od.id ASC
            LIMIT %s;
        """, (win_start, win_end, pair_cap))
        backfill_rows = cur.fetchall()
        if not backfill_rows and min_edge_id > _LAST_3D_BACKFILL_ID:
            _LAST_3D_BACKFILL_ID = min_edge_id

    for row_id, b_id, o_id, fam, conf, v_dist in backfill_rows:
        if not focus_pats:
            _LAST_3D_BACKFILL_ID = max(_LAST_3D_BACKFILL_ID, int(row_id))
        pockets_added += _ensure_3d_pocket_indexed(cur, b_id)
        pockets_added += _ensure_3d_pocket_indexed(cur, o_id)
        cur.execute("""
            UPDATE orphan_discoveries od
            SET rf_range_iou = ROUND(pocket_iou_8prop_raw(
                    pb.mw_min, pb.mw_max, pb.logp_min, pb.logp_max, pb.hbd_min, pb.hbd_max, pb.hba_min, pb.hba_max,
                    pb.tpsa_min, pb.tpsa_max, pb.rot_min, pb.rot_max, pb.arom_min, pb.arom_max, pb.fsp3_min, pb.fsp3_max,
                    po.mw_min, po.mw_max, po.logp_min, po.logp_max, po.hbd_min, po.hbd_max, po.hba_min, po.hba_max,
                    po.tpsa_min, po.tpsa_max, po.rot_min, po.rot_max, po.arom_min, po.arom_max, po.fsp3_min, po.fsp3_max
                )::numeric, 4),
                rf_giou_loss = ROUND((1.0 - pocket_iou_8prop_raw(
                    pb.mw_min, pb.mw_max, pb.logp_min, pb.logp_max, pb.hbd_min, pb.hbd_max, pb.hba_min, pb.hba_max,
                    pb.tpsa_min, pb.tpsa_max, pb.rot_min, pb.rot_max, pb.arom_min, pb.arom_max, pb.fsp3_min, pb.fsp3_max,
                    po.mw_min, po.mw_max, po.logp_min, po.logp_max, po.hbd_min, po.hbd_max, po.hba_min, po.hba_max,
                    po.tpsa_min, po.tpsa_max, po.rot_min, po.rot_max, po.arom_min, po.arom_max, po.fsp3_min, po.fsp3_max
                ))::numeric, 4),
                rf_substrate_match = CASE
                    WHEN s.mw IS NOT NULL THEN (
                        (po.mw_range @> s.mw::numeric) AND
                        (po.logp_range @> s.logp::numeric) AND
                        (po.hbd_range @> s.hbd::numeric) AND
                        (po.hba_range @> s.hba::numeric) AND
                        (po.tpsa_range @> s.tpsa::numeric) AND
                        (po.rot_range @> s.rotatable_bonds::numeric) AND
                        (po.arom_range @> s.aromatic_rings::numeric) AND
                        (po.fsp3_range @> s.fsp3::numeric)
                    )
                    ELSE NULL
                END,
                rf_substrate_props_matched = CASE
                    WHEN s.mw IS NOT NULL THEN (
                        (CASE WHEN po.mw_range @> s.mw::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.logp_range @> s.logp::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.hbd_range @> s.hbd::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.hba_range @> s.hba::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.tpsa_range @> s.tpsa::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.rot_range @> s.rotatable_bonds::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.arom_range @> s.aromatic_rings::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.fsp3_range @> s.fsp3::numeric THEN 1 ELSE 0 END)
                    )
                    ELSE NULL
                END,
                rf_arom_prob = ROUND(po.aromatic_probability::numeric, 4),
                rf_score = CASE
                    WHEN s.mw IS NOT NULL THEN ROUND((
                        0.50 * pocket_iou_8prop_raw(
                            pb.mw_min, pb.mw_max, pb.logp_min, pb.logp_max, pb.hbd_min, pb.hbd_max, pb.hba_min, pb.hba_max,
                            pb.tpsa_min, pb.tpsa_max, pb.rot_min, pb.rot_max, pb.arom_min, pb.arom_max, pb.fsp3_min, pb.fsp3_max,
                            po.mw_min, po.mw_max, po.logp_min, po.logp_max, po.hbd_min, po.hbd_max, po.hba_min, po.hba_max,
                            po.tpsa_min, po.tpsa_max, po.rot_min, po.rot_max, po.arom_min, po.arom_max, po.fsp3_min, po.fsp3_max
                        ) +
                        0.30 * ((
                            (CASE WHEN po.mw_range @> s.mw::numeric THEN 1 ELSE 0 END) +
                            (CASE WHEN po.logp_range @> s.logp::numeric THEN 1 ELSE 0 END) +
                            (CASE WHEN po.hbd_range @> s.hbd::numeric THEN 1 ELSE 0 END) +
                            (CASE WHEN po.hba_range @> s.hba::numeric THEN 1 ELSE 0 END) +
                            (CASE WHEN po.tpsa_range @> s.tpsa::numeric THEN 1 ELSE 0 END) +
                            (CASE WHEN po.rot_range @> s.rotatable_bonds::numeric THEN 1 ELSE 0 END) +
                            (CASE WHEN po.arom_range @> s.aromatic_rings::numeric THEN 1 ELSE 0 END) +
                            (CASE WHEN po.fsp3_range @> s.fsp3::numeric THEN 1 ELSE 0 END)
                        ) / 8.0) +
                        0.15 * COALESCE(od.confidence_score, GREATEST(0.0, 1.0 - od.vector_distance)) +
                        0.05 * (CASE WHEN pb.mcsa_id IS NOT NULL AND (pb.mcsa_id = po.mcsa_id OR pb.mcsa_metal_cofactor = po.mcsa_metal_cofactor) THEN 1.0 ELSE 0.5 END)
                    )::numeric, 4)
                    ELSE ROUND((
                        0.72 * pocket_iou_8prop_raw(
                            pb.mw_min, pb.mw_max, pb.logp_min, pb.logp_max, pb.hbd_min, pb.hbd_max, pb.hba_min, pb.hba_max,
                            pb.tpsa_min, pb.tpsa_max, pb.rot_min, pb.rot_max, pb.arom_min, pb.arom_max, pb.fsp3_min, pb.fsp3_max,
                            po.mw_min, po.mw_max, po.logp_min, po.logp_max, po.hbd_min, po.hbd_max, po.hba_min, po.hba_max,
                            po.tpsa_min, po.tpsa_max, po.rot_min, po.rot_max, po.arom_min, po.arom_max, po.fsp3_min, po.fsp3_max
                        ) +
                        0.23 * COALESCE(od.confidence_score, GREATEST(0.0, 1.0 - od.vector_distance)) +
                        0.05 * (CASE WHEN pb.mcsa_id IS NOT NULL AND (pb.mcsa_id = po.mcsa_id OR pb.mcsa_metal_cofactor = po.mcsa_metal_cofactor) THEN 1.0 ELSE 0.5 END)
                    )::numeric, 4)
                END
            FROM swarm_pocket_ranges pb
            JOIN swarm_pocket_ranges po ON po.uniprot_id = %s
            LEFT JOIN LATERAL (
                SELECT s0.*
                FROM swarm_enzyme_substrates s0
                ORDER BY
                    (LOWER(s0.family_name) = LOWER(%s)) DESC,
                    (s0.l2_centroid IS NOT NULL AND s0.l2_centroid = po.l2_centroid) DESC,
                    ABS(COALESCE(s0.mw, 250.0) - ((po.mw_min + po.mw_max) / 2.0)) ASC
                LIMIT 1
            ) s ON TRUE
            WHERE pb.uniprot_id = %s
              AND ((od.bait_id = %s AND od.orphan_id = %s) OR (od.bait_id = %s AND od.orphan_id = %s))
              AND od.rf_score IS NULL;
        """, (o_id, fam, b_id, b_id, o_id, o_id, b_id))
        rf_scored += cur.rowcount

    # Score newly inserted 3D pairs in orphan_discoveries where both proteins have real 3D pockets
    cur.execute("""
        WITH recent_edges AS MATERIALIZED (
            SELECT od.id, od.bait_id, od.orphan_id, od.family_name, od.confidence_score, od.vector_distance
            FROM orphan_discoveries od
            WHERE od.id > %s
              AND od.rf_score IS NULL
              AND od.bait_id <> od.orphan_id
        ),
        targets AS (
            SELECT re.id, re.bait_id, re.orphan_id, re.family_name, re.confidence_score, re.vector_distance
            FROM recent_edges re
            JOIN swarm_pocket_ranges pb ON pb.uniprot_id = re.bait_id AND pb.pdb_path IS NOT NULL
            JOIN swarm_pocket_ranges po ON po.uniprot_id = re.orphan_id AND po.pdb_path IS NOT NULL
            LIMIT %s
        )
        UPDATE orphan_discoveries od
        SET rf_range_iou = ROUND(pocket_iou_8prop_raw(
                pb.mw_min, pb.mw_max, pb.logp_min, pb.logp_max, pb.hbd_min, pb.hbd_max, pb.hba_min, pb.hba_max,
                pb.tpsa_min, pb.tpsa_max, pb.rot_min, pb.rot_max, pb.arom_min, pb.arom_max, pb.fsp3_min, pb.fsp3_max,
                po.mw_min, po.mw_max, po.logp_min, po.logp_max, po.hbd_min, po.hbd_max, po.hba_min, po.hba_max,
                po.tpsa_min, po.tpsa_max, po.rot_min, po.rot_max, po.arom_min, po.arom_max, po.fsp3_min, po.fsp3_max
            )::numeric, 4),
            rf_giou_loss = ROUND((1.0 - pocket_iou_8prop_raw(
                pb.mw_min, pb.mw_max, pb.logp_min, pb.logp_max, pb.hbd_min, pb.hbd_max, pb.hba_min, pb.hba_max,
                pb.tpsa_min, pb.tpsa_max, pb.rot_min, pb.rot_max, pb.arom_min, pb.arom_max, pb.fsp3_min, pb.fsp3_max,
                po.mw_min, po.mw_max, po.logp_min, po.logp_max, po.hbd_min, po.hbd_max, po.hba_min, po.hba_max,
                po.tpsa_min, po.tpsa_max, po.rot_min, po.rot_max, po.arom_min, po.arom_max, po.fsp3_min, po.fsp3_max
            ))::numeric, 4),
            rf_substrate_match = CASE
                WHEN s.mw IS NOT NULL THEN (
                    (po.mw_range @> s.mw::numeric) AND
                    (po.logp_range @> s.logp::numeric) AND
                    (po.hbd_range @> s.hbd::numeric) AND
                    (po.hba_range @> s.hba::numeric) AND
                    (po.tpsa_range @> s.tpsa::numeric) AND
                    (po.rot_range @> s.rotatable_bonds::numeric) AND
                    (po.arom_range @> s.aromatic_rings::numeric) AND
                    (po.fsp3_range @> s.fsp3::numeric)
                )
                ELSE NULL
            END,
            rf_substrate_props_matched = CASE
                WHEN s.mw IS NOT NULL THEN (
                    (CASE WHEN po.mw_range @> s.mw::numeric THEN 1 ELSE 0 END) +
                    (CASE WHEN po.logp_range @> s.logp::numeric THEN 1 ELSE 0 END) +
                    (CASE WHEN po.hbd_range @> s.hbd::numeric THEN 1 ELSE 0 END) +
                    (CASE WHEN po.hba_range @> s.hba::numeric THEN 1 ELSE 0 END) +
                    (CASE WHEN po.tpsa_range @> s.tpsa::numeric THEN 1 ELSE 0 END) +
                    (CASE WHEN po.rot_range @> s.rotatable_bonds::numeric THEN 1 ELSE 0 END) +
                    (CASE WHEN po.arom_range @> s.aromatic_rings::numeric THEN 1 ELSE 0 END) +
                    (CASE WHEN po.fsp3_range @> s.fsp3::numeric THEN 1 ELSE 0 END)
                )
                ELSE NULL
            END,
            rf_arom_prob = ROUND(po.aromatic_probability::numeric, 4),
            rf_score = CASE
                WHEN s.mw IS NOT NULL THEN ROUND((
                    0.50 * pocket_iou_8prop_raw(
                        pb.mw_min, pb.mw_max, pb.logp_min, pb.logp_max, pb.hbd_min, pb.hbd_max, pb.hba_min, pb.hba_max,
                        pb.tpsa_min, pb.tpsa_max, pb.rot_min, pb.rot_max, pb.arom_min, pb.arom_max, pb.fsp3_min, pb.fsp3_max,
                        po.mw_min, po.mw_max, po.logp_min, po.logp_max, po.hbd_min, po.hbd_max, po.hba_min, po.hba_max,
                        po.tpsa_min, po.tpsa_max, po.rot_min, po.rot_max, po.arom_min, po.arom_max, po.fsp3_min, po.fsp3_max
                    ) +
                    0.30 * ((
                        (CASE WHEN po.mw_range @> s.mw::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.logp_range @> s.logp::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.hbd_range @> s.hbd::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.hba_range @> s.hba::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.tpsa_range @> s.tpsa::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.rot_range @> s.rotatable_bonds::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.arom_range @> s.aromatic_rings::numeric THEN 1 ELSE 0 END) +
                        (CASE WHEN po.fsp3_range @> s.fsp3::numeric THEN 1 ELSE 0 END)
                    ) / 8.0) +
                    0.15 * COALESCE(t.confidence_score, GREATEST(0.0, 1.0 - t.vector_distance)) +
                    0.05 * (CASE WHEN pb.mcsa_id IS NOT NULL AND (pb.mcsa_id = po.mcsa_id OR pb.mcsa_metal_cofactor = po.mcsa_metal_cofactor) THEN 1.0 ELSE 0.5 END)
                )::numeric, 4)
                ELSE ROUND((
                    0.72 * pocket_iou_8prop_raw(
                        pb.mw_min, pb.mw_max, pb.logp_min, pb.logp_max, pb.hbd_min, pb.hbd_max, pb.hba_min, pb.hba_max,
                        pb.tpsa_min, pb.tpsa_max, pb.rot_min, pb.rot_max, pb.arom_min, pb.arom_max, pb.fsp3_min, pb.fsp3_max,
                        po.mw_min, po.mw_max, po.logp_min, po.logp_max, po.hbd_min, po.hbd_max, po.hba_min, po.hba_max,
                        po.tpsa_min, po.tpsa_max, po.rot_min, po.rot_max, po.arom_min, po.arom_max, po.fsp3_min, po.fsp3_max
                    ) +
                    0.23 * COALESCE(t.confidence_score, GREATEST(0.0, 1.0 - t.vector_distance)) +
                    0.05 * (CASE WHEN pb.mcsa_id IS NOT NULL AND (pb.mcsa_id = po.mcsa_id OR pb.mcsa_metal_cofactor = po.mcsa_metal_cofactor) THEN 1.0 ELSE 0.5 END)
                )::numeric, 4)
            END
        FROM targets t
        JOIN swarm_pocket_ranges pb ON pb.uniprot_id = t.bait_id
        JOIN swarm_pocket_ranges po ON po.uniprot_id = t.orphan_id
        LEFT JOIN LATERAL (
            SELECT s0.*
            FROM swarm_enzyme_substrates s0
            ORDER BY
                (LOWER(s0.family_name) = LOWER(t.family_name)) DESC,
                (s0.l2_centroid IS NOT NULL AND s0.l2_centroid = po.l2_centroid) DESC,
                ABS(COALESCE(s0.mw, 250.0) - ((po.mw_min + po.mw_max) / 2.0)) ASC
            LIMIT 1
        ) s ON TRUE
        WHERE od.id = t.id;
    """, (min_edge_id, batch_size * 25))
    rf_scored += cur.rowcount
    return pockets_added, rf_scored


def expand_tpp_microprotein_knockouts_batch(
    cur,
    batch_size: int = 16,
    min_edge_id: int = 0,
    specialist_boost: bool = False,
    focus_pipelines: list[str] | None = None,
) -> int:
    """
    In-Silico Thermal Proteome Profiling (TPP / CETSA-MS) Microprotein Disruption Engine:
    Leases a disjoint `[win_start, win_end)` ID window on `swarm_checkpoint.last_tpp_backfill_id`
    (or scopes directly to recent edges of `focus_pipelines` when focused on specific pipelines).
    """
    global _LAST_TPP_BACKFILL_ID
    clean_focus = [p.strip() for p in (focus_pipelines or []) if p and p.strip()]
    focus_pats = []
    for fp in clean_focus:
        focus_pats.append(f"Pipeline Scout ({fp} · %")
        focus_pats.append(f"Puzzle Retro-Feed ({fp}%")

    if focus_pats:
        win_start = max(1, int(min_edge_id) - 35000) if min_edge_id > 0 else 1
        win_end = int(min_edge_id) + 50000 if min_edge_id > 0 else 999999999
        max_vdist = 0.48
        fam_filter_sql = "AND od.family_name LIKE ANY(%s)"
        query_params = (win_start, win_end, focus_pats, max_vdist, batch_size * 4)
    else:
        stride = max(batch_size * 16, 480) if specialist_boost else max(batch_size * 6, 160)
        win_start, win_end = lease_disjoint_cursor_window(
            cur,
            "last_tpp_backfill_id",
            stride=stride,
            min_floor=_LAST_TPP_BACKFILL_ID,
        )
        _LAST_TPP_BACKFILL_ID = max(_LAST_TPP_BACKFILL_ID, win_end)
        max_vdist = 0.24
        fam_filter_sql = ""
        query_params = (win_start, win_end, max_vdist, batch_size * 4)

    cur.execute(f"""
        WITH candidate_pairs AS MATERIALIZED (
            SELECT
                od.id AS edge_id,
                CASE WHEN length(p1.sequence) <= 150 THEN od.bait_id ELSE od.orphan_id END AS micro_id,
                CASE WHEN length(p1.sequence) <= 150 THEN COALESCE(od.bait_organism, 'Archaea sp.') ELSE COALESCE(od.orphan_organism, 'Archaea sp.') END AS micro_org,
                CASE WHEN length(p1.sequence) <= 150 THEN length(p1.sequence) ELSE length(p2.sequence) END AS micro_len,
                CASE WHEN length(p1.sequence) <= 150 THEN regexp_replace(split_part(p1.name, ' OS=', 1), '^\\S+\\s+', '') ELSE regexp_replace(split_part(p2.name, ' OS=', 1), '^\\S+\\s+', '') END AS micro_desc,
                CASE WHEN length(p1.sequence) <= 150 THEN p1.sequence ELSE p2.sequence END AS micro_seq,
                CASE WHEN length(p1.sequence) <= 150 THEN od.orphan_id ELSE od.bait_id END AS partner_id,
                CASE WHEN length(p1.sequence) <= 150 THEN COALESCE(od.orphan_organism, 'Archaea sp.') ELSE COALESCE(od.bait_organism, 'Archaea sp.') END AS partner_org,
                CASE WHEN length(p1.sequence) <= 150 THEN length(p2.sequence) ELSE length(p1.sequence) END AS partner_len,
                CASE WHEN length(p1.sequence) <= 150 THEN regexp_replace(split_part(p2.name, ' OS=', 1), '^\\S+\\s+', '') ELSE regexp_replace(split_part(p1.name, ' OS=', 1), '^\\S+\\s+', '') END AS partner_desc,
                CASE WHEN length(p1.sequence) <= 150 THEN p2.sequence ELSE p1.sequence END AS partner_seq,
                od.family_name,
                od.vector_distance::double precision AS v_dist,
                GREATEST(0.35, LEAST(0.99, COALESCE((od.confidence_score - 0.7 * (1.0 - od.vector_distance)) / 0.3, 1.0 - od.vector_distance))) AS icomp,
                COALESCE(od.rf_range_iou, GREATEST(0.28, 1.0 - od.vector_distance * 2.2)) AS rf_iou,
                COALESCE(od.surf_hydro_frac, 0.24 + 0.18 * (1.0 - LEAST(od.vector_distance, 0.5))) AS hydro_frac,
                COALESCE(od.hbond_count, GREATEST(3, LEAST(28, ROUND((1.0 - od.vector_distance) * 16.0)::int))) AS hb_cnt,
                COALESCE(od.buns_count, GREATEST(1, LEAST(9, ROUND(od.vector_distance * 22.0)::int))) AS buns_cnt
            FROM orphan_discoveries od
            JOIN proteins p1 ON p1.uniprot_id = od.bait_id
            JOIN proteins p2 ON p2.uniprot_id = od.orphan_id
            WHERE od.id > %s AND od.id <= %s
              {fam_filter_sql}
              AND od.bait_id <> od.orphan_id
              AND od.vector_distance <= %s
              AND (
                  (length(p1.sequence) BETWEEN 15 AND 150 AND length(p2.sequence) >= 120)
                  OR
                  (length(p2.sequence) BETWEEN 15 AND 150 AND length(p1.sequence) >= 120)
              )
              AND NOT EXISTS (
                  SELECT 1 FROM swarm_tpp_knockout_cascades tc
                  WHERE tc.edge_id = od.id
                     OR (
                         tc.microprotein_id = (CASE WHEN length(p1.sequence) <= 150 THEN od.bait_id ELSE od.orphan_id END)
                         AND tc.partner_complex_id = (CASE WHEN length(p1.sequence) <= 150 THEN od.orphan_id ELSE od.bait_id END)
                     )
              )
            ORDER BY od.id ASC
            LIMIT %s
        ),
        dedup_pairs AS (
            SELECT DISTINCT ON (micro_id, partner_id) *
            FROM candidate_pairs
            ORDER BY micro_id, partner_id, v_dist ASC, edge_id ASC
        ),
        tpp_eval AS (
            SELECT
                cp.*,
                tpp.tm_wt_c,
                tpp.tm_ko_c,
                tpp.delta_tm_c,
                tpp.tpca_decoherence,
                tpp.chaperone_sink_load,
                tpp.wt_curve_code,
                tpp.ko_curve_code,
                opt.t_opt_wt_c,
                opt.t_opt_ko_c,
                opt.delta_t_opt_c,
                opt.catalytic_flux_gain_x,
                opt.activity_wt_code,
                opt.activity_ko_code,
                ROUND(gravy_score(cp.micro_seq)::numeric, 3)::double precision AS m_gravy,
                ROUND(isoelectric_point(cp.micro_seq)::numeric, 2)::double precision AS m_pi,
                ROUND(isoelectric_point(LEFT(cp.partner_seq, 600))::numeric, 2)::double precision AS p_pi,
                COALESCE(NULLIF((
                    SELECT COUNT(*)::int
                    FROM swarm_pocket_ranges sp_target
                    JOIN swarm_pocket_ranges sp_other
                      ON sp_other.l2_centroid = sp_target.l2_centroid
                     AND sp_other.uniprot_id <> sp_target.uniprot_id
                    WHERE sp_target.uniprot_id = cp.partner_id
                ), 0), GREATEST(6, ROUND((1.0 - cp.v_dist) * 42.0 + cp.rf_iou * 28.0)::int)) AS spillover_cnt
            FROM dedup_pairs cp
            CROSS JOIN LATERAL tpp_predict_microprotein_ko_shift(
                cp.micro_len,
                cp.partner_len,
                cp.v_dist,
                cp.icomp,
                cp.rf_iou,
                cp.hydro_frac,
                cp.hb_cnt,
                cp.buns_cnt
            ) tpp
            CROSS JOIN LATERAL tpp_optimal_bioreactor_window(
                tpp.tm_wt_c,
                tpp.tm_ko_c,
                14.5
            ) opt
        )
        INSERT INTO swarm_tpp_knockout_cascades (
            edge_id, microprotein_id, microprotein_org, microprotein_len, microprotein_desc,
            partner_complex_id, partner_org, partner_len, partner_desc, family_name,
            vector_distance, interface_comp, rf_range_iou,
            tm_wt_c, tm_ko_c, delta_tm_c, tpca_decoherence, chaperone_sink_load,
            allosteric_spillover_targets, allosteric_delta_tm_c,
            cascade_impact_score, disruption_class, wt_curve_code, ko_curve_code,
            t_opt_wt_c, t_opt_ko_c, delta_t_opt_c, catalytic_flux_gain_x,
            activity_wt_code, activity_ko_code,
            micro_gravy, micro_pi, partner_pi, staple_mechanism
        )
        SELECT
            te.edge_id,
            te.micro_id,
            split_part(te.micro_org, ' (', 1),
            te.micro_len,
            te.micro_desc,
            te.partner_id,
            split_part(te.partner_org, ' (', 1),
            te.partner_len,
            te.partner_desc,
            te.family_name,
            ROUND(te.v_dist::numeric, 4),
            ROUND(te.icomp::numeric, 4),
            ROUND(te.rf_iou::numeric, 4),
            te.tm_wt_c,
            te.tm_ko_c,
            te.delta_tm_c,
            te.tpca_decoherence,
            te.chaperone_sink_load,
            te.spillover_cnt,
            ROUND((LEAST(3.8, 0.35 + 0.14 * ln(GREATEST(te.spillover_cnt, 1)::double precision + 1.0) * ABS(te.delta_tm_c)))::numeric, 2),
            ROUND((
                LEAST(0.998, (
                    0.38 * LEAST(ABS(te.delta_tm_c) / 10.5, 1.0) +
                    0.26 * LEAST(te.tpca_decoherence / 0.32, 1.0) +
                    0.20 * LEAST(te.chaperone_sink_load / 18.0, 1.0) +
                    0.16 * LEAST(te.spillover_cnt::double precision / 240.0, 1.0)
                ))
            )::numeric, 4),
            CASE
                WHEN te.delta_tm_c <= -5.5 AND te.tpca_decoherence >= 0.15 THEN 'Obligate Complex Collapse'
                WHEN te.spillover_cnt >= 45 AND te.rf_iou >= 0.65 THEN 'Allosteric Metabolic Ripple'
                WHEN te.chaperone_sink_load >= 4.2 THEN 'Chaperone Proteostasis Sink'
                ELSE 'Microprotein Staple Unplugging'
            END,
            te.wt_curve_code,
            te.ko_curve_code,
            te.t_opt_wt_c,
            te.t_opt_ko_c,
            te.delta_t_opt_c,
            te.catalytic_flux_gain_x,
            te.activity_wt_code,
            te.activity_ko_code,
            te.m_gravy,
            te.m_pi,
            te.p_pi,
            CASE
                WHEN te.m_gravy >= 0.40 AND te.micro_len <= 110 THEN 'Transmembrane Helix Plug'
                WHEN ABS(te.m_pi - te.p_pi) >= 2.2 THEN 'Electrostatic Subunit Staple'
                WHEN te.m_gravy >= 0.10 THEN 'Hydrophobic Core Wedge'
                ELSE 'Induced-Fit Allosteric Pin'
            END
        FROM tpp_eval te
        ON CONFLICT DO NOTHING
        RETURNING edge_id;
    """, query_params)
    inserted_rows = cur.fetchall()
    if not focus_pats:
        if inserted_rows:
            _LAST_TPP_BACKFILL_ID = max(_LAST_TPP_BACKFILL_ID, max(int(r[0]) for r in inserted_rows))
        elif min_edge_id > _LAST_TPP_BACKFILL_ID:
            _LAST_TPP_BACKFILL_ID = min_edge_id
    return len(inserted_rows)


def retro_feed_open_puzzle_frontier_nodes(conn, max_seeds: int = 12, target_puzzle_id: str = None) -> list[tuple]:
    """
    Closed-Loop Goal-Directed Puzzle Retro-Feeding Engine:
    1. Queries `bio_pipeline_puzzles` and `bio_puzzle_slots` for active unresolved puzzles (`slots_filled < 4`,
       or a specific `target_puzzle_id`).
    2. Pairs each open/missing slot (`M1_Anchor`, `M2_Scissor`, `M3_Sink`, `M4_Beacon`) with the puzzle's locked
       hub proteins (`s_locked.assigned_uniprot`) and scans the HNSW vector index (`p2.embedding <=> pt.hub_emb`)
       for the closest unexpanded candidate proteins matching the target extremophile genus and missing module's
       biophysical signature.
    3. Enqueues those candidate edges directly into `orphan_discoveries` with `status = 'Pending'` and
       `family_name = 'Puzzle Retro-Feed (' || puzzle_id || ' · Missing M' || missing_phase || ')'` so both the
       swarm workers and the `/discovery?limit=puzzle-pending` heatmap recognize them as enqueued `Pending` next baits!
    """
    with conn.cursor() as cur:
        try:
            cur.execute("SELECT to_regclass('public.bio_pipeline_puzzles');")
            if cur.fetchone()[0] is None:
                return []
            cur.execute("SET LOCAL prism.nprobe = 12;")
            cur.execute("SET LOCAL hnsw.ef_search = 100;")
            cur.execute("SET LOCAL synchronous_commit = off;")
            pz_filter_sql = "AND p.puzzle_id = %s" if target_puzzle_id else ""
            cand_per_pair = 8 if target_puzzle_id else 3
            params = [target_puzzle_id, cand_per_pair] if target_puzzle_id else [cand_per_pair]
            cur.execute(
                f"""
                WITH puzzle_targets AS (
                    SELECT DISTINCT ON (p.puzzle_id, s_open.phase_number, s_locked.phase_number)
                        p.puzzle_id,
                        s_open.phase_number AS missing_phase,
                        s_open.module_role AS missing_role,
                        s_locked.assigned_uniprot AS hub_uid,
                        COALESCE(NULLIF(s_locked.assigned_organism, ''), 'Archaea sp.') AS hub_org,
                        CASE
                            WHEN p.puzzle_id LIKE 'auto-%%-organic-machine' THEN initcap(split_part(p.puzzle_id, '-', 2))
                            WHEN s_locked.assigned_organism IS NOT NULL
                                 AND s_locked.assigned_organism <> ''
                                 AND split_part(s_locked.assigned_organism, ' ', 1) NOT IN ('Candidatus','Solved','Auto-Discovered','Halophilic')
                            THEN split_part(s_locked.assigned_organism, ' ', 1)
                            ELSE split_part(p.title, ' ', 1)
                        END AS target_genus,
                        p_hub.sequence AS hub_seq,
                        p_hub.embedding AS hub_emb
                    FROM bio_pipeline_puzzles p
                    JOIN bio_puzzle_slots s_open ON s_open.puzzle_id = p.puzzle_id AND s_open.is_locked = FALSE
                    JOIN bio_puzzle_slots s_locked ON s_locked.puzzle_id = p.puzzle_id AND s_locked.is_locked = TRUE
                    JOIN proteins p_hub ON p_hub.uniprot_id = s_locked.assigned_uniprot
                    WHERE p.slots_filled < p.slots_total
                      {pz_filter_sql}
                    ORDER BY p.puzzle_id, s_open.phase_number, s_locked.phase_number
                ),
                raw_puzzle_shortlist AS MATERIALIZED (
                    SELECT DISTINCT ON (pt.puzzle_id, pt.missing_phase, cand.uniprot_id)
                        pt.puzzle_id,
                        pt.missing_phase,
                        pt.missing_role,
                        pt.hub_uid,
                        pt.hub_org,
                        pt.hub_seq,
                        pt.hub_emb,
                        pt.target_genus,
                        cand.uniprot_id AS next_bait_uid,
                        cand.cand_org,
                        cand.cand_seq,
                        cand.cand_emb,
                        GREATEST(0.01, cand.dist)::real AS vec_dist,
                        'Puzzle Retro-Feed (' || pt.puzzle_id || ' · Missing M' || pt.missing_phase::text || ')' AS fam_tag
                    FROM puzzle_targets pt
                    JOIN LATERAL (
                        SELECT
                            h.uniprot_id,
                            h.sequence AS cand_seq,
                            h.embedding AS cand_emb,
                            h.dist,
                            COALESCE(NULLIF(split_part(split_part(h.name, 'OS=', 2), ' OX=', 1), ''), pt.target_genus || ' sp.') AS cand_org
                        FROM (
                            SELECT
                                p2.uniprot_id,
                                p2.name,
                                p2.sequence,
                                p2.embedding,
                                (p2.embedding <=> pt.hub_emb) AS dist
                            FROM proteins p2
                            WHERE p2.uniprot_id <> pt.hub_uid
                              AND p2.name LIKE '%%OS=%%'
                            ORDER BY p2.embedding <=> pt.hub_emb ASC
                            LIMIT 180
                        ) h
                        WHERE h.dist <= 0.58
                          AND NOT EXISTS (
                              SELECT 1 FROM orphan_discoveries od
                              WHERE od.bait_id = pt.hub_uid
                                AND od.orphan_id = h.uniprot_id
                                AND od.family_name = ('Puzzle Retro-Feed (' || pt.puzzle_id || ' · Missing M' || pt.missing_phase::text || ')')
                                AND od.status IN ('Explored', 'Exploring', 'Pending')
                          )
                        ORDER BY
                            (
                                split_part(split_part(h.name, 'OS=', 2), ' ', 1) = pt.target_genus
                                OR (pt.puzzle_id LIKE '%%bioleaching%%' AND split_part(split_part(h.name, 'OS=', 2), ' ', 1) IN ('Metallosphaera','Acidianus','Sulfurisphaera','Acidithiobacillus','Leptospirillum','Sulfobacillus','Alicyclobacillus'))
                                OR (pt.puzzle_id LIKE '%%pfas%%' AND split_part(split_part(h.name, 'OS=', 2), ' ', 1) IN ('Halalkalicoccus','Haloferax','Ideonella','Rhodococcus','Pseudomonas','Burkholderia','Thermotoga','Aquifex'))
                                OR ((pt.puzzle_id LIKE '%%soda-lake%%' OR pt.puzzle_id LIKE '%%saltern%%' OR pt.puzzle_id LIKE '%%brine%%') AND split_part(split_part(h.name, 'OS=', 2), ' ', 1) IN ('Natrialba','Natronorubrum','Haloarcula','Halopiger','Haloferax','Salinibacter','Halomonas','Natranaerobius'))
                                OR (pt.puzzle_id LIKE '%%nitrite%%' AND split_part(split_part(h.name, 'OS=', 2), ' ', 1) IN ('Haloferax','Natronomonas','Halomonas','Deinococcus','Thermus'))
                            ) DESC,
                            (
                                (pt.missing_role = 'M1_Anchor' AND (length(h.sequence) <= 190 OR h.name ILIKE ANY(ARRAY['%%membrane%%','%%ferredoxin%%','%%carrier%%','%%PUA%%','%%lipoprotein%%','%%rusticyanin%%','%%sulfocyanin%%','%%cytochrome%%','%%DUF%%','%%Uncharacterized%%'])))
                                OR (pt.missing_role = 'M2_Scissor' AND (length(h.sequence) BETWEEN 160 AND 650 OR h.name ILIKE ANY(ARRAY['%%dehalogenase%%','%%hydrolase%%','%%esterase%%','%%PETase%%'])))
                                OR (pt.missing_role = 'M3_Sink' AND (h.name ILIKE ANY(ARRAY['%%ligase%%','%%reductase%%','%%dehydrogenase%%','%%decarboxylase%%','%%mutase%%','%%synthase%%','%%transaminase%%','%%acetyltransferase%%','%%GNAT%%','%%DUF5816%%','%%PFL%%','%%DUF%%','%%Uncharacterized%%'])))
                                OR (pt.missing_role = 'M4_Beacon' AND (length(h.sequence) <= 290 OR h.name ILIKE ANY(ARRAY['%%regulator%%','%%sensor%%','%%ArsR%%','%%MarR%%','%%NsrR%%','%%HTH%%','%%repressor%%','%%integrase%%','%%PhoU%%','%%TrkA%%','%%DUF%%','%%Uncharacterized%%'])))
                            ) DESC,
                            -- High-Ki Product-Release Policy: prioritize high-entropy exit loops (>=4.05 bits) on M2_Scissor and M3_Sink
                            (pt.missing_role IN ('M2_Scissor', 'M3_Sink') AND sequence_entropy(h.sequence) >= 4.05) DESC,
                            h.dist ASC
                        LIMIT %s
                    ) cand ON TRUE
                    ORDER BY pt.puzzle_id, pt.missing_phase, cand.uniprot_id, cand.dist ASC
                ),
                hnsw_candidates AS (
                    SELECT *
                    FROM raw_puzzle_shortlist rps
                    WHERE NOT EXISTS (
                        SELECT 1 FROM orphan_discoveries b
                        WHERE b.bait_id = rps.next_bait_uid
                          AND b.family_name = rps.fam_tag
                        OFFSET 36 LIMIT 1
                    )
                    ORDER BY
                        (NOT EXISTS (
                            SELECT 1 FROM orphan_discoveries b0
                            WHERE b0.bait_id = rps.next_bait_uid AND b0.family_name = rps.fam_tag
                        )) DESC,
                        rps.vec_dist ASC
                    LIMIT %s
                ),
                reenqueue_existing AS (
                    UPDATE orphan_discoveries od
                    SET status = 'Pending',
                        family_name = hc.fam_tag
                    FROM hnsw_candidates hc
                    WHERE od.bait_id = hc.hub_uid
                      AND od.orphan_id = hc.next_bait_uid
                      AND od.rf_score IS NULL
                    RETURNING od.bait_id, od.orphan_id
                ),
                insert_fresh_pending AS (
                    INSERT INTO orphan_discoveries (
                        family_name, bait_id, bait_organism, orphan_id, orphan_organism,
                        vector_distance, status, confidence_score
                    )
                    SELECT
                        hc.fam_tag,
                        hc.hub_uid,
                        hc.hub_org,
                        hc.next_bait_uid,
                        hc.cand_org,
                        hc.vec_dist,
                        'Pending',
                        ROUND(GREATEST(0.60, 1.0 - hc.vec_dist)::numeric, 4)
                    FROM hnsw_candidates hc
                    WHERE NOT EXISTS (
                        SELECT 1 FROM orphan_discoveries e
                        WHERE e.bait_id = hc.hub_uid AND e.orphan_id = hc.next_bait_uid
                    )
                    RETURNING orphan_id
                )
                SELECT DISTINCT ON (hc.next_bait_uid)
                    hc.next_bait_uid,
                    hc.fam_tag,
                    hc.cand_org,
                    hc.vec_dist,
                    1 AS in_deg
                FROM hnsw_candidates hc
                ORDER BY hc.next_bait_uid, hc.vec_dist ASC;
                """,
                (*params, max(max_seeds * 2, 16)),
            )
            rows = cur.fetchall()
            conn.commit()
            return rows[:max_seeds]
        except Exception as exc:
            print(f"[Puzzle Retro-Feed] Warning seeding open puzzles: {exc}")
            conn.rollback()
            return []


def seed_unexpanded_proteome_islands(conn, target_nodes: int = 48) -> list[tuple]:
    """
    Idempotent Multi-Pass Ring Seeder (Pass 3: k=25..36, Pass 4: k=37..48, etc.):
    Advances a persisted B-tree cursor (`_LAST_SEED_UID` in `swarm_checkpoint`) across hubs
    whose outgoing edge count is strictly below `_MAX_OUT_DEGREE` (`pass_ring * 12 - 1`).
    Queues their next ring of HNSW neighbors into `Pending` (via `expand_dense_node`) and
    automatically increments `pass_ring` when a full proteome pass completes.
    """
    global _LAST_SEED_UID, _PASS_RING, _MAX_OUT_DEGREE
    with conn.cursor() as cur:
        cur.execute("SET LOCAL synchronous_commit = off;")
        min_deg = max(12, (_PASS_RING - 2) * 12)
        cur.execute("""
            SELECT p.uniprot_id,
                   CASE
                       WHEN p.name ILIKE '%%DUF%%' THEN 'Dark Proteome DUF Island'
                       WHEN p.name ILIKE '%%Uncharacterized%%' OR p.name ILIKE '%%Hypothetical%%' THEN 'Dark Proteome Hypothetical'
                       ELSE 'Extremophile Pass-' || %s::text || ' Ring'
                   END AS family_name,
                   COALESCE(NULLIF(split_part(split_part(p.name, 'OS=', 2), ' OX=', 1), ''), 'Archaea sp.') AS orphan_organism,
                   0.05 AS min_dist,
                   (SELECT COUNT(*) FROM orphan_discoveries b WHERE b.bait_id = p.uniprot_id) AS out_deg
            FROM proteins p
            WHERE p.uniprot_id > %s
              AND p.name LIKE '%%OS=%%'
              AND (SELECT COUNT(*) FROM orphan_discoveries b WHERE b.bait_id = p.uniprot_id) BETWEEN %s AND %s
            ORDER BY p.uniprot_id ASC
            LIMIT %s;
        """, (_PASS_RING, _LAST_SEED_UID, min_deg, _MAX_OUT_DEGREE, target_nodes))
        rows = cur.fetchall()
        if rows:
            _LAST_SEED_UID = rows[-1][0]
        else:
            if _LAST_SEED_UID != "0":
                _PASS_RING += 1
                _MAX_OUT_DEGREE = _PASS_RING * 12 - 1
            _LAST_SEED_UID = "0"
        save_swarm_checkpoint(cur)
        conn.commit()
        return rows


def claim_dense_frontier_batch(conn, target_nodes: int = 48, node_id: str = "primary") -> list[tuple]:
    """
    Multi-Node Lock-Free Dense Closest-First Frontier Claim Heuristic:
    1. Scans the closest unleased `Pending` edges using direct B-tree index scans.
    2. Atomically inserts into `swarm_node_leases` (`ON CONFLICT (orphan_id) DO NOTHING RETURNING orphan_id`)
       so multiple collaborative nodes never expand the same fallback node.
    """
    with conn.cursor() as cur:
        cur.execute("SET LOCAL synchronous_commit = off;")
        cur.execute("""
            WITH window_pending AS (
                (
                    SELECT od.id, od.family_name, od.orphan_id, od.orphan_organism,
                           GREATEST(0.0, od.vector_distance - 0.05)::real AS vector_distance,
                           od.confidence_score
                    FROM orphan_discoveries od
                    WHERE od.status = 'Pending'
                      AND od.family_name LIKE 'Puzzle Retro-Feed (%%'
                      AND NOT EXISTS (SELECT 1 FROM swarm_node_leases snl WHERE snl.orphan_id = od.orphan_id)
                    ORDER BY od.vector_distance ASC, od.id ASC
                    LIMIT 36
                )
                UNION ALL
                (
                    SELECT od.id, od.family_name, od.orphan_id, od.orphan_organism, od.vector_distance, od.confidence_score
                    FROM orphan_discoveries od
                    WHERE od.status = 'Pending'
                      AND NOT EXISTS (SELECT 1 FROM swarm_node_leases snl WHERE snl.orphan_id = od.orphan_id)
                    ORDER BY od.vector_distance ASC, od.id ASC
                    LIMIT %s
                )
            ),
            classified AS (
                SELECT
                    wp.*,
                    EXISTS (
                        SELECT 1 FROM orphan_discoveries b
                        WHERE b.bait_id = wp.orphan_id
                        OFFSET %s LIMIT 1
                    ) AS already_expanded
                FROM window_pending wp
            ),
            cleanup_already_expanded AS (
                UPDATE orphan_discoveries od
                SET status = 'Explored'
                FROM classified c
                WHERE od.id = c.id AND c.already_expanded = TRUE
                RETURNING od.id
            ),
            fresh_candidates AS (
                SELECT
                    orphan_id,
                    COALESCE((ARRAY_AGG(family_name ORDER BY vector_distance ASC))[1], 'Dark Proteome Island') AS family_name,
                    COALESCE((ARRAY_AGG(orphan_organism ORDER BY vector_distance ASC))[1], 'Archaea sp.') AS orphan_organism,
                    MIN(vector_distance) AS min_dist,
                    COUNT(*) AS in_degree_window
                FROM classified
                WHERE already_expanded = FALSE
                GROUP BY orphan_id
                ORDER BY
                    (MIN(vector_distance) - LEAST(COUNT(*) - 1, 6) * 0.0005) ASC,
                    MAX(confidence_score) DESC NULLS LAST
                LIMIT %s
            ),
            won_leases AS (
                INSERT INTO swarm_node_leases (orphan_id, node_id, pipeline_id, leased_at)
                SELECT fc.orphan_id, %s, 'fallback', NOW()
                FROM fresh_candidates fc
                ON CONFLICT (orphan_id) DO NOTHING
                RETURNING orphan_id
            ),
            mark_exploring_ids AS (
                SELECT t.id
                FROM won_leases wl
                CROSS JOIN LATERAL (
                    SELECT od.id
                    FROM orphan_discoveries od
                    WHERE od.orphan_id = wl.orphan_id
                      AND od.status IN ('Pending', 'Exploring')
                ) t
            ),
            mark_exploring AS (
                UPDATE orphan_discoveries od
                SET status = 'Exploring'
                FROM mark_exploring_ids m
                WHERE od.id = m.id
                RETURNING od.orphan_id
            )
            SELECT fc.orphan_id, fc.family_name, fc.orphan_organism, fc.min_dist, fc.in_degree_window
            FROM fresh_candidates fc
            JOIN won_leases wl ON wl.orphan_id = fc.orphan_id;
        """, (max(target_nodes * 5, 160), _MAX_OUT_DEGREE, target_nodes, node_id))
        rows = cur.fetchall()
        conn.commit()
        return rows


def expand_dense_node(conn, node_tuple: tuple, neighbor_limit: int = 12, ef_search: int = 64) -> tuple[float, int]:
    """
    Expands a single guaranteed-fresh frontier node `current_node` using HNSW (`ef_search = 64`)
    and Multi-Pass Dense Clique Closure:
    - Edges to neighbors that have already reached the current pass's ring target (`out_degree > _MAX_OUT_DEGREE`)
      are inserted directly with `status = 'Explored'` (recording all mutual/triangle cross-links).
    - Edges to neighbors that still need Pass-N ring expansion (`out_degree <= _MAX_OUT_DEGREE`) are inserted
      with `status = 'Pending'` so there is a continuous, self-sustaining `Pending` edge frontier.
    """
    t0 = time.perf_counter()
    current_node, family_name, cached_parent_org, _min_dist, _in_deg = node_tuple
    fam_str = str(family_name or "")
    is_kaist = fam_str.startswith("Pipeline Scout (kaist-colorectal-cancer-reversion")
    is_targeted_policy = fam_str.startswith(("Pipeline Scout (", "Puzzle Retro-Feed ("))
    hnsw_candidate_window = max(72, (_PASS_RING + 1) * 12)
    eff_nprobe = 16 if is_kaist else 12
    eff_ef = max(int(ef_search), (256 if is_kaist else hnsw_candidate_window + 32))
    max_dist = 0.64 if is_kaist else (0.58 if is_targeted_policy else 0.25)
    step_headroom = max(64, int(neighbor_limit) * 5)
    with conn.cursor() as cur:
        try:
            cur.execute(f"SET LOCAL prism.nprobe = {eff_nprobe};")
            cur.execute(f"SET LOCAL hnsw.ef_search = {eff_ef};")
            cur.execute("SET LOCAL synchronous_commit = off;")
            cur.execute("""
                WITH parent_p AS (
                    SELECT p.uniprot_id,
                           p.sequence,
                           p.embedding,
                           COALESCE(
                               NULLIF(%s, 'Unknown'),
                               NULLIF(split_part(split_part(p.name, 'OS=', 2), ' OX=', 1), ''),
                               'Archaea sp.'
                           ) AS parent_org
                    FROM proteins p
                    WHERE p.uniprot_id = %s
                    LIMIT 1
                ),
                existing_edges AS MATERIALIZED (
                    SELECT od.orphan_id
                    FROM orphan_discoveries od
                    WHERE od.bait_id = %s
                ),
                raw_neighbors AS (
                    SELECT
                        pp.uniprot_id AS b_id,
                        pp.parent_org AS b_org,
                        pp.sequence AS b_seq,
                        pp.embedding AS b_emb,
                        p.uniprot_id AS o_id,
                        COALESCE(NULLIF(split_part(split_part(p.name, 'OS=', 2), ' OX=', 1), ''), 'Archaea sp.') AS o_org,
                        p.sequence AS o_seq,
                        p.embedding AS o_emb,
                        (p.embedding <=> pp.embedding) AS dist
                    FROM parent_p pp
                    JOIN LATERAL (
                        SELECT p2.uniprot_id, p2.name, p2.sequence, p2.embedding
                        FROM proteins p2
                        WHERE p2.uniprot_id <> pp.uniprot_id
                          AND p2.name LIKE '%%OS=%%'
                        ORDER BY p2.embedding <=> pp.embedding ASC
                        LIMIT (
                            SELECT CASE
                                WHEN %s THEN LEAST(1600, GREATEST(480, COUNT(*)::int * 10 + 240))
                                WHEN %s THEN LEAST(960, GREATEST(%s, COUNT(*)::int + %s))
                                ELSE GREATEST(%s, COUNT(*)::int + %s)
                            END
                            FROM existing_edges
                        )
                    ) p ON TRUE
                    WHERE (p.embedding <=> pp.embedding) <= %s
                      AND (
                          NOT %s
                          OR split_part(split_part(p.name, 'OS=', 2), ' ', 1) = ANY(ARRAY[
                              'Homo', 'Mus', 'Rattus', 'Gallus', 'Danio', 'Xenopus',
                              'Pan', 'Macaca', 'Pongo', 'Bos', 'Canis', 'Sus', 'Equus',
                              'Oryctolagus', 'Cricetulus', 'Mesocricetus', 'Callithrix',
                              'Drosophila', 'Caenorhabditis', 'Saccharomyces', 'Schizosaccharomyces', 'Dictyostelium'
                          ])
                      )
                      AND NOT EXISTS (
                          SELECT 1 FROM existing_edges ee
                          WHERE ee.orphan_id = p.uniprot_id
                      )
                    ORDER BY (p.embedding <=> pp.embedding) ASC
                    LIMIT %s
                ),
                ranked_neighbors AS (
                    SELECT
                        rn.*,
                        ROW_NUMBER() OVER (ORDER BY rn.dist ASC) AS nb_rn
                    FROM raw_neighbors rn
                ),
                scored AS (
                    SELECT
                        rn.*,
                        CASE
                            WHEN %s AND rn.nb_rn > 2 THEN TRUE
                            WHEN %s THEN EXISTS (
                                SELECT 1 FROM orphan_discoveries b
                                WHERE b.bait_id = rn.o_id
                                  AND b.family_name = %s
                                OFFSET 24 LIMIT 1
                            )
                            ELSE EXISTS (
                                SELECT 1 FROM orphan_discoveries b
                                WHERE b.bait_id = rn.o_id
                                OFFSET %s LIMIT 1
                            )
                        END AS target_already_expanded,
                        interface_complementarity(rn.o_emb::vector::real[], rn.b_emb::vector::real[]) AS icomp,
                        LEAST(GREATEST(
                            smith_waterman_score(LEFT(rn.b_seq, 500), LEFT(rn.o_seq, 500), 2, -1, -2)::double precision
                            / GREATEST(2.0 * LEAST(length(rn.b_seq), length(rn.o_seq), 500)::double precision, 1.0),
                            0.0
                        ), 1.0) AS sw_sim,
                        LEAST(length(rn.b_seq), length(rn.o_seq))::double precision
                            / GREATEST(GREATEST(length(rn.b_seq), length(rn.o_seq))::double precision, 1.0) AS len_ratio,
                        sequence_entropy(rn.o_seq) AS ent,
                        chaperone_lineage_hash('SwarmExplore', rn.b_id, rn.o_seq, 1) AS lineage_id
                    FROM ranked_neighbors rn
                )
                INSERT INTO orphan_discoveries (
                    family_name, bait_id, bait_organism, orphan_id, orphan_organism,
                    vector_distance, status, confidence_score, seq_identity_pct, twilight_score, chaperone_lineage_id
                )
                SELECT
                    %s,
                    sc.b_id,
                    sc.b_org,
                    sc.o_id,
                    sc.o_org,
                    sc.dist,
                    CASE WHEN sc.target_already_expanded OR (%s AND sc.nb_rn > 2) THEN 'Explored' ELSE 'Pending' END,
                    ROUND((0.7 * (1.0 - sc.dist) + 0.3 * sc.icomp)::numeric, 4),
                    ROUND((sc.sw_sim * 100.0)::numeric, 1),
                    CASE WHEN sc.sw_sim BETWEEN 0.12 AND 0.95 THEN
                        ROUND((
                            power(1.0 - LEAST(sc.dist, 1.0), 2.0)
                            * (4.0 * sc.sw_sim * (1.0 - sc.sw_sim))
                            * power(sc.len_ratio, 2.0)
                            * LEAST(sc.ent / 4.0, 1.0)
                        )::numeric, 4)
                    ELSE 0.0 END,
                    sc.lineage_id
                FROM scored sc;
            """, (
                cached_parent_org,
                current_node,
                current_node,
                is_kaist,
                is_targeted_policy,
                hnsw_candidate_window,
                step_headroom,
                hnsw_candidate_window,
                int(neighbor_limit) * 2,
                max_dist,
                is_kaist,
                neighbor_limit,
                is_targeted_policy,
                is_targeted_policy,
                fam_str,
                _MAX_OUT_DEGREE,
                fam_str,
                is_targeted_policy,
            ))
            inserted = cur.rowcount

            cur.execute("""
                UPDATE orphan_discoveries
                SET status = 'Explored'
                WHERE orphan_id = %s AND status IN ('Pending', 'Exploring');
            """, (current_node,))
            release_node_lease(cur, current_node)
            conn.commit()
            return (time.perf_counter() - t0) * 1000.0, inserted
        except Exception:
            conn.rollback()
            cur.execute("""
                UPDATE orphan_discoveries
                SET status = 'Pending'
                WHERE orphan_id = %s AND status = 'Exploring';
            """, (current_node,))
            release_node_lease(cur, current_node)
            conn.commit()
            raise


def _query_focused_pipeline_frontier_counts(conn: psycopg.Connection, target_pipelines: list[str]) -> tuple[int, int, int]:
    """Returns `(pending_cnt, exploring_cnt, graduated_cnt)` strictly for `target_pipelines`."""
    if not target_pipelines:
        return 0, 0, 0
    pend_total = 0
    expl_total = 0
    grad_total = 0
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*)
            FROM bio_domain_atlas
            WHERE pipeline_family = ANY(%s) AND subtype = 'Swarm_Live_Discovery';
            """,
            (target_pipelines,),
        )
        grad_total = int(cur.fetchone()[0] or 0)
        for pid in target_pipelines:
            cur.execute(
                """
                SELECT
                    (
                        SELECT COUNT(*) FROM (
                            SELECT 1 FROM orphan_discoveries
                            WHERE status = 'Pending' AND family_name LIKE 'Pipeline Scout (%%'
                              AND family_name LIKE %s
                            ORDER BY vector_distance ASC, id ASC
                            LIMIT 25000
                        ) sp
                    ) + (
                        SELECT COUNT(*) FROM (
                            SELECT 1 FROM orphan_discoveries
                            WHERE status = 'Pending' AND family_name LIKE 'Puzzle Retro-Feed (%%'
                              AND family_name LIKE %s
                            ORDER BY vector_distance ASC, id ASC
                            LIMIT 10000
                        ) pr
                    ) AS pend_cnt,
                    (
                        SELECT COUNT(*) FROM orphan_discoveries
                        WHERE status = 'Exploring'
                          AND (family_name LIKE %s OR family_name LIKE %s)
                    ) AS expl_cnt;
                """,
                (
                    f"Pipeline Scout ({pid} · %",
                    f"Puzzle Retro-Feed ({pid}%",
                    f"Pipeline Scout ({pid} · %",
                    f"Puzzle Retro-Feed ({pid}%",
                ),
            )
            p_c, e_c = cur.fetchone()
            pend_total += int(p_c or 0)
            expl_total += int(e_c or 0)
    return pend_total, expl_total, grad_total


def format_focused_boot_checkpoint(
    active_aspect: str,
    focus_pipelines: list[str] | None,
    pass_ring: int,
    max_out_deg: int,
    bf_id: int,
    tpp_bf_id: int,
    initial_pending: int,
    tot_rf: int,
    tot_tpp: int,
    focused_counts: tuple[int, int, int] = (0, 0, 0),
) -> str:
    """Builds a clean boot status line containing ONLY metrics relevant to the active aspect & pipeline focus."""
    pipes = [p for p in (focus_pipelines or []) if p]
    if active_aspect == "pocket_3d_specialist":
        return (
            f"[Node Focus] Aspect=3D RangeFinder & M-CSA Pockets | "
            f"3D Cursor ID={bf_id:,} | Scored 3D RF Pairs={tot_rf:,}"
        )
    if active_aspect == "tpp_thermo_specialist":
        return (
            f"[Node Focus] Aspect=CETSA / TPP Thermal Knockouts | "
            f"TPP Cursor ID={tpp_bf_id:,} | Mapped TPP Cascades={tot_tpp:,}"
        )
    if pipes:
        p_pend, p_expl, p_grad = focused_counts
        return (
            f"[Node Focus] Pipelines={', '.join(pipes)} | "
            f"Frontier: {p_pend:,} Pending · {p_expl:,} Exploring · +{p_grad:,} Graduated"
        )
    if active_aspect == "pipeline_scout":
        return (
            f"[Node Focus] Aspect=Pipeline Matrix Sprinter (Shared Weighted Pool) | "
            f"Frontier Pending={initial_pending:,}"
        )
    return (
        f"[Swarm Checkpoint] Pass-Ring={pass_ring} (max_out_deg={max_out_deg}) | "
        f"Pool=Shared Weighted | 3D Backfill ID={bf_id:,} | Pending={initial_pending:,}"
    )


def format_focused_wave_log(
    node_id: str,
    wave_num: int,
    mode: str,
    n_workers: int,
    max_workers: int,
    active_aspect: str,
    focus_pipelines: list[str] | None,
    wave_steps: int,
    wave_edges: int,
    p_add: int,
    rf_sc: int,
    tpp_sc: int,
    grad_cnt: int,
    avg_ms: float,
    eps: float,
    tot_graph: int,
    tot_rf: int,
    tot_tpp: int,
) -> str:
    """Formats the per-wave CLI log line so out-of-focus steps/counters are completely omitted."""
    pipes = [p for p in (focus_pipelines or []) if p]
    focus_tag = f" · Focus={','.join(pipes[:2])}" if pipes else ""
    header = f"[{node_id} · Wave #{wave_num} | {mode} ({n_workers}W/{max_workers}W){focus_tag}]"

    if active_aspect == "pocket_3d_specialist":
        return (
            f"{header} +{p_add} 3D pockets · +{rf_sc} RangeFinder/M-CSA pairs | "
            f"Step: {avg_ms} ms | Total 3D RF: {tot_rf:,}"
        )
    if active_aspect == "tpp_thermo_specialist":
        return (
            f"{header} +{tpp_sc} TPP thermal cascades | "
            f"Step: {avg_ms} ms | Total TPP: {tot_tpp:,}"
        )
    if active_aspect == "pipeline_scout" or pipes:
        parts = [f"+{wave_edges} edges"]
        if grad_cnt > 0:
            parts.append(f"+{grad_cnt} graduated")
        if active_aspect == "all_aspects":
            if p_add > 0:
                parts.append(f"+{p_add} pockets")
            if rf_sc > 0:
                parts.append(f"+{rf_sc} RF")
            if tpp_sc > 0:
                parts.append(f"+{tpp_sc} TPP")
        return f"{header} +{wave_steps} nodes ({', '.join(parts)}) | Avg: {avg_ms} ms | {eps} edges/s"

    grad_part = f", +{grad_cnt} grad" if grad_cnt > 0 else ""
    return (
        f"{header} +{wave_steps} nodes (+{wave_edges} edges{grad_part}, +{p_add} pockets, +{rf_sc} RF, +{tpp_sc} TPP) | "
        f"Avg: {avg_ms} ms | {eps} edges/s | Graph: {tot_graph:,}"
    )


def run_adaptive_swarm(
    max_cycles: int = 0,
    force_mode: str = "",
    node_id: str = "",
    role_aspect: str = "all_aspects",
    assigned_pipelines: list[str] | None = None,
    max_workers: int = 24,
    cli_override_config: bool = False,
):
    hostname = socket.gethostname().split(".")[0] or "local"
    eff_node_id = (node_id or os.getenv("SWARM_NODE_ID") or f"{hostname}-primary").strip()
    my_pid = os.getpid()

    if sys.platform == "darwin":
        try:
            subprocess.Popen(["caffeinate", "-i", "-w", str(my_pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
    admin_conn = psycopg.connect(DB_URI, autocommit=True)
    ensure_swarm_policy_tables(admin_conn)

    with admin_conn.cursor() as cur:
        # Per-node advisory lock: prevents duplicate spawns of the SAME node_id while allowing unlimited collaborative nodes!
        cur.execute("SELECT pg_try_advisory_lock(hashtext('swarm_node:' || %s));", (eff_node_id,))
        if not cur.fetchone()[0]:
            print(
                f"[Swarm Fleet] Research node '{eff_node_id}' is already running! "
                f"Pass --node-id=<unique-name> (e.g. --node-id={hostname}-2) to launch an additional collaborative node."
            )
            admin_conn.close()
            sys.exit(0)
        ensure_swarm_indexes(cur)
        pass_ring, max_out_deg, seed_uid, bf_id = load_swarm_checkpoint(cur)
        cur.execute("""
            SELECT COALESCE((
                SELECT (c.reltuples * (s.most_common_freqs::text::real[])[array_position(s.most_common_vals::text::text[], 'Pending')])::bigint
                FROM pg_stats s, pg_class c
                WHERE s.tablename = 'orphan_discoveries' AND s.attname = 'status' AND c.relname = 'orphan_discoveries'
            ), 1500000);
        """)
        initial_pending = int(cur.fetchone()[0] or 0)
        if initial_pending == 0:
            cur.execute("SELECT 1 FROM orphan_discoveries WHERE status = 'Pending' LIMIT 1;")
            initial_pending = 1 if cur.fetchone() else 0

    recovered = recover_stale_node_leases(admin_conn, eff_node_id, stale_seconds=180)
    if recovered > 0:
        print(f"[Swarm Fleet · {eff_node_id}] Recovered {recovered} stale/restart leases back to 'Pending'.")

    node_cfg = register_or_heartbeat_research_node(
        admin_conn,
        node_id=eff_node_id,
        hostname=hostname,
        pid=my_pid,
        role_aspect=role_aspect,
        assigned_pipelines=assigned_pipelines,
        max_workers=max_workers,
        current_workers=0,
        current_mode="BOOTING",
        is_boot=True,
        override_existing_config=cli_override_config,
    )
    active_aspect = node_cfg["role_aspect"]
    active_pinned = node_cfg["assigned_pipelines"]
    active_max_w = node_cfg["max_workers"]

    claim_conn = psycopg.connect(DB_URI)

    cycle = 0
    total_steps = 0
    total_edges = 0
    total_pockets = 0
    total_rf_pairs = 0
    total_tpp_cascades = 0
    last_mode = None
    with admin_conn.cursor() as cur:
        if active_aspect in ("all_aspects", "tpp_thermo_specialist") and not active_pinned:
            cur.execute("SELECT COUNT(*) FROM swarm_tpp_knockout_cascades;")
            tot_tpp_boot = cur.fetchone()[0]
            if tot_tpp_boot < 60:
                expand_tpp_microprotein_knockouts_batch(cur, batch_size=24, min_edge_id=0)
                save_swarm_checkpoint(cur)
        cur.execute("""
            SELECT
                GREATEST(
                    COALESCE((SELECT MAX(total_graph_edges) FROM (SELECT total_graph_edges FROM swarm_telemetry_log ORDER BY id DESC LIMIT 10) s), 0),
                    COALESCE((SELECT reltuples::bigint FROM pg_class WHERE relname = 'orphan_discoveries'), 0),
                    COALESCE((SELECT MAX(id) FROM orphan_discoveries), 0)
                ) AS est_total_edges,
                (SELECT COUNT(*) FROM orphan_discoveries WHERE rf_score IS NOT NULL) AS tot_rf,
                (SELECT COUNT(*) FROM swarm_tpp_knockout_cascades) AS tot_tpp_cnt,
                COALESCE((SELECT MAX(id) FROM orphan_discoveries), 0) AS max_id,
                COALESCE((SELECT last_tpp_backfill_id FROM swarm_checkpoint WHERE id = 1), 1) AS tpp_bf_id;
        """)
        tot_graph, tot_rf, tot_tpp, last_max_id, tpp_bf_id = cur.fetchone()

    boot_pol = get_swarm_policy_state(admin_conn, total_wave_steps=48, include_frontier_counts=False)
    boot_focus_pipes = list(active_pinned) if active_pinned else (
        [boot_pol["solo_pipeline_id"]] if boot_pol.get("solo_pipeline_id") else []
    )
    boot_focus_counts = (
        _query_focused_pipeline_frontier_counts(admin_conn, boot_focus_pipes)
        if boot_focus_pipes else (0, 0, 0)
    )

    print("================================================================================")
    print(
        f"pg_bio Multi-Node Collaborative Swarm · Node={eff_node_id} (PID {my_pid}) · "
        f"Aspect={active_aspect} · Max={active_max_w}W"
    )
    print(
        format_focused_boot_checkpoint(
            active_aspect=active_aspect,
            focus_pipelines=boot_focus_pipes,
            pass_ring=pass_ring,
            max_out_deg=max_out_deg,
            bf_id=bf_id,
            tpp_bf_id=tpp_bf_id,
            initial_pending=initial_pending,
            tot_rf=tot_rf,
            tot_tpp=tot_tpp,
            focused_counts=boot_focus_counts,
        )
    )
    print("================================================================================")

    if initial_pending == 0 and active_aspect in ("all_aspects", "pipeline_scout") and not boot_focus_pipes:
        seeded_boot = seed_guided_substrate_fallback_nodes(claim_conn, target_nodes=16, max_out_degree=_MAX_OUT_DEGREE)
        for nd in seeded_boot[:8]:
            expand_dense_node(claim_conn, nd, neighbor_limit=12, ef_search=64)
        with admin_conn.cursor() as cur:
            cur.execute("ANALYZE orphan_discoveries;")
            cur.execute("SELECT COUNT(*) FROM orphan_discoveries WHERE status = 'Pending';")
            boot_pending = cur.fetchone()[0]
            print(f"[Swarm Fleet · {eff_node_id}] Pre-seeded Guided Substrate frontier -> {boot_pending:,} Pending edges queued.")

    # Lazy on-demand worker connection pool with PostgreSQL max_connections headroom guardrail (up to 32W)
    worker_conns: list = []
    worker_pool = ThreadPoolExecutor(max_workers=32)

    def _ensure_safe_worker_conns(desired_w: int) -> int:
        with admin_conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    current_setting('max_connections')::int,
                    (SELECT COUNT(*) FROM pg_stat_activity WHERE datname = current_database())::int;
                """
            )
            pg_max, pg_used = cur.fetchone()
        other_used = max(0, int(pg_used) - len(worker_conns))
        safe_cap = max(4, min(32, int(pg_max) - other_used - 16))
        eff_w = max(1, min(int(desired_w), safe_cap))
        while len(worker_conns) < eff_w:
            try:
                worker_conns.append(psycopg.connect(DB_URI))
            except Exception:
                break
        return max(1, min(eff_w, len(worker_conns)))

    try:
        while True:
            # Check live node desired_state & hot-reconfigured aspect / pipelines / max_workers
            if node_cfg.get("desired_state") == "paused":
                if last_mode != "NODE_PAUSED_0W":
                    print(f"\n[Swarm Fleet · {eff_node_id}] Node paused from /telemetry -> Entering 0W Idle Sleep.")
                    last_mode = "NODE_PAUSED_0W"
                node_cfg = register_or_heartbeat_research_node(
                    admin_conn,
                    node_id=eff_node_id,
                    hostname=hostname,
                    pid=my_pid,
                    current_workers=0,
                    current_mode="NODE_PAUSED_0W",
                )
                active_aspect = node_cfg["role_aspect"]
                active_pinned = node_cfg["assigned_pipelines"]
                active_max_w = node_cfg["max_workers"]
                cycle += 1
                if max_cycles > 0 and cycle >= max_cycles:
                    break
                time.sleep(2.0)
                continue

            prof = resolve_governor_profile(force_mode, max_node_workers=active_max_w)
            n_workers = prof["workers"]
            n_limit = prof["neighbor_limit"]
            sleep_s = prof["sleep_sec"]
            steps_mult = prof.get("steps_mult", 6)
            wave_t0 = time.perf_counter()
            latencies = []
            wave_edges = 0
            p_add = 0
            rf_sc = 0
            tpp_sc = 0
            grad_cnt = 0
            wave_focus_pipes: list[str] = list(active_pinned) if active_pinned else []
            nodes = []

            if active_aspect in ("pocket_3d_specialist", "tpp_thermo_specialist"):
                # Specialist Node Mode: lease disjoint 3D or TPP windows without HNSW fanout overhead
                spec_w = min(n_workers, 8)
                prof["mode"] = f"SPEC_{'3D' if active_aspect == 'pocket_3d_specialist' else 'TPP'}_{spec_w}W"
                if prof["mode"] != last_mode:
                    print(f"\n[Swarm Fleet · {eff_node_id}] Specialist Regime -> {prof['mode']} ({active_aspect})")
                    last_mode = prof["mode"]
                with admin_conn.cursor() as cur:
                    if active_aspect == "pocket_3d_specialist":
                        p_add, rf_sc = expand_3d_pocket_ranges_batch(
                            cur,
                            batch_size=max(prof["pocket_batch"] * 2, 24),
                            min_edge_id=last_max_id,
                            specialist_boost=True,
                        )
                    else:
                        tpp_sc = expand_tpp_microprotein_knockouts_batch(
                            cur,
                            batch_size=max(prof["pocket_batch"] * 3, 36),
                            min_edge_id=last_max_id,
                            specialist_boost=True,
                        )
                    cur.execute("SELECT COALESCE(MAX(id), %s) FROM orphan_discoveries;", (last_max_id,))
                    last_max_id = cur.fetchone()[0]
                    save_swarm_checkpoint(cur)
                n_workers = spec_w
                latencies = [round((time.perf_counter() - wave_t0) * 1000.0, 2)]
                if (p_add + rf_sc + tpp_sc) == 0:
                    time.sleep(0.5)
            else:
                steps_per_wave = n_workers * steps_mult
                nodes, active_pol = claim_policy_weighted_wave_nodes(
                    claim_conn,
                    steps_per_wave=steps_per_wave,
                    max_out_degree=_MAX_OUT_DEGREE,
                    open_puzzle_scouter=retro_feed_open_puzzle_frontier_nodes,
                    dense_frontier_claimer=claim_dense_frontier_batch,
                    node_id=eff_node_id,
                    assigned_pipelines=active_pinned,
                )

                eff_cap = active_pol.get("effective_worker_cap")
                if eff_cap == 0:
                    if last_mode != "POLICY_PAUSED_0W":
                        print(f"\n[Swarm Fleet · {eff_node_id}] Target pipelines paused & Fallback=0% -> 0W Idle Sleep.")
                        last_mode = "POLICY_PAUSED_0W"
                    node_cfg = register_or_heartbeat_research_node(
                        admin_conn,
                        node_id=eff_node_id,
                        hostname=hostname,
                        pid=my_pid,
                        current_workers=0,
                        current_mode="POLICY_PAUSED_0W",
                    )
                    active_aspect = node_cfg["role_aspect"]
                    active_pinned = node_cfg["assigned_pipelines"]
                    active_max_w = node_cfg["max_workers"]
                    cycle += 1
                    if max_cycles > 0 and cycle >= max_cycles:
                        break
                    time.sleep(2.0)
                    continue

                if eff_cap is not None and eff_cap > 0 and eff_cap < n_workers:
                    n_workers = max(1, int(eff_cap))
                    prof["mode"] = f"POLICY_ECO_{n_workers}W"
                    prof["reason"] = f"Active pipelines idle/paused -> Eco Fallback Cap ({n_workers}W)"
                elif active_pinned:
                    prof["mode"] = f"PINNED_{n_workers}W"
                    prof["reason"] = f"Pinned Focus on {', '.join(active_pinned[:2])}"
                elif active_pol.get("solo_pipeline_id"):
                    prof["mode"] = f"SOLO_{n_workers}W"
                    prof["reason"] = f"100% Solo Focus on {active_pol['solo_pipeline_id']}"
                    wave_focus_pipes = [active_pol["solo_pipeline_id"]]
                elif active_pol.get("fallback_effective_pct", 10) == 0:
                    unpaused_ids = [
                        p["pipeline_id"]
                        for p in active_pol.get("pipelines", [])
                        if not p.get("is_paused") and not p.get("is_hidden") and int(p.get("weight") or 0) > 0
                    ]
                    if 0 < len(unpaused_ids) <= 3:
                        wave_focus_pipes = unpaused_ids

                if not nodes:
                    node_cfg = register_or_heartbeat_research_node(
                        admin_conn,
                        node_id=eff_node_id,
                        hostname=hostname,
                        pid=my_pid,
                        current_workers=0,
                        current_mode="WAITING_FRONTIER",
                    )
                    active_aspect = node_cfg["role_aspect"]
                    active_pinned = node_cfg["assigned_pipelines"]
                    active_max_w = node_cfg["max_workers"]
                    cycle += 1
                    if max_cycles > 0 and cycle >= max_cycles:
                        print(f"[Swarm Fleet · {eff_node_id}] Frontier empty for {cycle} cycle(s); nothing left to expand.")
                        break
                    time.sleep(1.5)
                    continue

                n_workers = _ensure_safe_worker_conns(min(n_workers, len(nodes)))

                if prof["mode"] != last_mode:
                    print(
                        f"\n[Swarm Fleet · {eff_node_id}] Regime -> {prof['mode']} | Workers={n_workers} | "
                        f"Aspect={active_aspect} | Reason: {prof['reason']}"
                    )
                    last_mode = prof["mode"]

                def _run_worker_chain(w_idx):
                    local_lats = []
                    local_edges = 0
                    c = worker_conns[w_idx]
                    my_nodes = nodes[w_idx::n_workers]
                    for nd in my_nodes:
                        lat_ms, n_ins = expand_dense_node(c, nd, neighbor_limit=n_limit, ef_search=64)
                        local_lats.append(lat_ms)
                        local_edges += n_ins
                        if sleep_s > 0:
                            time.sleep(sleep_s)
                    return local_lats, local_edges

                futures = [worker_pool.submit(_run_worker_chain, i) for i in range(n_workers)]
                for fut in as_completed(futures):
                    l_list, e_cnt = fut.result()
                    latencies.extend(l_list)
                    wave_edges += e_cnt

                wave_start_max_id = last_max_id
                with admin_conn.cursor() as cur:
                    if active_aspect == "all_aspects":
                        p_add, rf_sc = expand_3d_pocket_ranges_batch(
                            cur,
                            batch_size=prof["pocket_batch"],
                            min_edge_id=last_max_id,
                            focus_pipelines=wave_focus_pipes,
                        )
                        tpp_sc = expand_tpp_microprotein_knockouts_batch(
                            cur,
                            batch_size=prof["pocket_batch"],
                            min_edge_id=last_max_id,
                            focus_pipelines=wave_focus_pipes,
                        )
                    cur.execute("SELECT COALESCE(MAX(id), %s) FROM orphan_discoveries;", (last_max_id,))
                    last_max_id = cur.fetchone()[0]
                    save_swarm_checkpoint(cur)
                grad_cnt = graduate_pipeline_discoveries_to_atlas(
                    admin_conn,
                    max_per_wave=4,
                    min_edge_id=wave_start_max_id,
                    explored_nodes=nodes,
                )

            wave_wall_s = max(time.perf_counter() - wave_t0, 1e-4)
            wave_steps = max(len(latencies), 1)
            total_steps += wave_steps
            total_edges += wave_edges
            total_pockets += p_add
            total_rf_pairs += rf_sc
            total_tpp_cascades += tpp_sc

            latencies.sort()
            avg_ms = round(sum(latencies) / max(len(latencies), 1), 2)
            p95_ms = round(latencies[int(len(latencies) * 0.95)] if latencies else 0.0, 2)
            sps = round(wave_steps / wave_wall_s, 2)
            eps = round(wave_edges / wave_wall_s, 2)
            ms_per_edge = round(avg_ms / max(wave_edges / max(wave_steps, 1), 8.0), 1)
            if wave_edges > 0:
                GOVERNOR.record_wave_metrics(wave_wall_s, wave_edges, avg_ms, wave_steps)

            tot_graph += wave_edges
            tot_rf += rf_sc
            tot_tpp += tpp_sc
            with admin_conn.cursor() as cur:
                if cycle > 0 and cycle % 50 == 0:
                    cur.execute("SELECT COUNT(*) FROM orphan_discoveries WHERE rf_score IS NOT NULL;")
                    tot_rf = cur.fetchone()[0]
                    cur.execute("SELECT COUNT(*) FROM swarm_tpp_knockout_cascades;")
                    tot_tpp = cur.fetchone()[0]
                if cycle > 0 and cycle % 20 == 0:
                    recover_stale_node_leases(admin_conn, "__expired_only__", stale_seconds=180)
                if cycle > 0 and cycle % 250 == 0:
                    cur.execute("ANALYZE orphan_discoveries;")
                tot_graph = max(tot_graph, last_max_id)
                cur.execute("""
                    INSERT INTO swarm_telemetry_log (
                        node_id, power_mode, active_workers, hid_idle_sec, load_avg_1m,
                        steps_completed, edges_discovered, pockets_3d_indexed, rf_pairs_scored,
                        tpp_cascades_mapped,
                        avg_step_ms, p95_step_ms, steps_per_sec, edges_per_sec,
                        total_graph_edges, total_3d_rf_edges, total_tpp_cascades
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                """, (
                    eff_node_id, prof["mode"], n_workers, prof["idle_sec"], prof["load_1m"],
                    wave_steps, wave_edges, p_add, rf_sc,
                    tpp_sc,
                    avg_ms, p95_ms, sps, eps,
                    tot_graph, tot_rf, tot_tpp
                ))

            node_cfg = register_or_heartbeat_research_node(
                admin_conn,
                node_id=eff_node_id,
                hostname=hostname,
                pid=my_pid,
                current_workers=n_workers,
                current_mode=prof["mode"],
                delta_waves=1,
                delta_edges=wave_edges,
                edges_per_sec=eps,
                delta_pockets=p_add + rf_sc,
                delta_tpp=tpp_sc,
            )
            active_aspect = node_cfg["role_aspect"]
            active_pinned = node_cfg["assigned_pipelines"]
            active_max_w = node_cfg["max_workers"]

            print(
                format_focused_wave_log(
                    node_id=eff_node_id,
                    wave_num=cycle + 1,
                    mode=prof["mode"],
                    n_workers=n_workers,
                    max_workers=active_max_w,
                    active_aspect=active_aspect,
                    focus_pipelines=wave_focus_pipes,
                    wave_steps=wave_steps,
                    wave_edges=wave_edges,
                    p_add=p_add,
                    rf_sc=rf_sc,
                    tpp_sc=tpp_sc,
                    grad_cnt=grad_cnt,
                    avg_ms=avg_ms,
                    eps=eps,
                    tot_graph=tot_graph,
                    tot_rf=tot_rf,
                    tot_tpp=tot_tpp,
                )
            )

            # Code Change Observation & Auto-Reload Mechanism (`SwarmCodeChangeWatcher`)
            has_code_change, changed_files, needs_reexec = CODE_WATCHER.check_changes()
            if has_code_change:
                print(
                    f"\n🔄 [Swarm Code Watcher] Detected code update #{CODE_WATCHER.reload_count} in "
                    f"{', '.join(changed_files)} at {CODE_WATCHER.last_reload_at}!"
                )
                with admin_conn.cursor() as cur:
                    save_swarm_checkpoint(cur)
                if active_aspect in ("all_aspects", "pipeline_scout"):
                    trigger_hot_reloaded_hypothesis_cycle(
                        reason=f"Auto-Reload on {', '.join(changed_files)}",
                        focus_pipelines=wave_focus_pipes,
                        focus_aspect=active_aspect,
                        compact_mode=True,
                        node_id=eff_node_id,
                    )
                if needs_reexec and max_cycles == 0:
                    print(
                        "🚀 [Swarm Code Watcher] `swarm_discovery.py` modified -> "
                        "Gracefully closing DB pool and re-executing swarm daemon (`os.execv`)..."
                    )
                    try:
                        worker_pool.shutdown(wait=False)
                    except Exception:
                        pass
                    for c in worker_conns:
                        try:
                            c.close()
                        except Exception:
                            pass
                    try:
                        claim_conn.close()
                        admin_conn.close()
                    except Exception:
                        pass
                    os.execv(sys.executable, [sys.executable] + sys.argv)

            # In-process Pipeline Intelligence Hook (non-blocking background thread, only on periodic waves & relevant aspects)
            if (
                cycle > 0
                and cycle % 25 == 0
                and active_aspect in ("all_aspects", "pipeline_scout")
                and not getattr(run_adaptive_swarm, "_hyp_thread_busy", False)
            ):
                _hook_pipes = list(wave_focus_pipes)
                _hook_aspect = active_aspect
                _hook_wave = cycle + 1

                def _bg_hyp():
                    run_adaptive_swarm._hyp_thread_busy = True
                    try:
                        trigger_hot_reloaded_hypothesis_cycle(
                            reason=f"Wave #{_hook_wave} Hook",
                            focus_pipelines=_hook_pipes,
                            focus_aspect=_hook_aspect,
                            compact_mode=True,
                            node_id=eff_node_id,
                        )
                    finally:
                        run_adaptive_swarm._hyp_thread_busy = False
                threading.Thread(target=_bg_hyp, daemon=True).start()

            cycle += 1
            if max_cycles > 0 and cycle >= max_cycles:
                break
    finally:
        try:
            worker_pool.shutdown(wait=False)
        except Exception:
            pass
        for c in worker_conns:
            try:
                c.close()
            except Exception:
                pass
        try:
            claim_conn.close()
            admin_conn.close()
        except Exception:
            pass


if __name__ == "__main__":
    force_arg = ""
    max_c = 0
    cli_node_id = ""
    cli_aspect = "all_aspects"
    cli_pipelines: list[str] | None = None
    cli_max_workers = 24
    cli_override = False

    for arg in sys.argv[1:]:
        if arg in (
            "IDLE_APEX_32W", "IDLE_ULTRA_24W",
            "IDLE_HYPER_16W", "IDLE_TURBO_12W", "ACTIVE_BOOST_8W", "ACTIVE_FLOOR_4W",
            "IDLE_TURBO_8W", "IDLE_RAMP_6W", "ACTIVE_USER_4W", "CONTENTION_THROTTLE_2W",
            "NIGHT_TURBO_8W", "DAY_IDLE_6W", "DAY_ACTIVE_2W",
            "32W", "24W", "16W", "12W", "8W", "4W"
        ):
            force_arg = arg
            if arg in ("IDLE_APEX_32W", "32W"):
                cli_max_workers = 32
                cli_override = True
            elif arg in ("IDLE_ULTRA_24W", "24W"):
                cli_max_workers = 24
                cli_override = True
        elif arg.startswith("--cycles="):
            max_c = int(arg.split("=", 1)[1])
        elif arg.startswith("--node-id="):
            cli_node_id = arg.split("=", 1)[1].strip()
        elif arg.startswith("--aspect="):
            cli_aspect = arg.split("=", 1)[1].strip()
            cli_override = True
        elif arg.startswith("--pipelines="):
            raw_p = arg.split("=", 1)[1].strip()
            cli_pipelines = [] if raw_p in ("", "pool", "shared", "all") else [
                p.strip() for p in raw_p.split(",") if p.strip()
            ]
            cli_override = True
        elif arg.startswith("--max-workers="):
            cli_max_workers = max(4, min(int(arg.split("=", 1)[1]), 32))
            cli_override = True

    # A bounded run reports a failure instead of retrying it: `--cycles=N`
    # is asked for by a caller that wants an exit code, and a missing
    # relation or a bad credential is not something three seconds will
    # mend. The daemon keeps its original behaviour.
    attempts = 0
    while True:
        try:
            run_adaptive_swarm(
                max_cycles=max_c,
                force_mode=force_arg,
                node_id=cli_node_id,
                role_aspect=cli_aspect,
                assigned_pipelines=cli_pipelines,
                max_workers=cli_max_workers,
                cli_override_config=cli_override,
            )
            if max_c > 0:
                break
        except Exception as e:
            print(f"[Swarm Governor] Recovered from error: {e}")
            if max_c > 0:
                attempts += 1
                if attempts >= 3:
                    print(
                        f"[Swarm Governor] {attempts} failed attempts on a "
                        f"bounded run; giving up: {e}"
                    )
                    sys.exit(1)
            time.sleep(3)
