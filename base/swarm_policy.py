#!/usr/bin/env python3
"""
User-Steered Swarm Policy & Weighted Pipeline Resource Allocator
================================================================
Provides a PostgreSQL-backed policy control plane (`swarm_global_policy` and
`swarm_pipeline_policies`) shared across:
  1. `base/swarm_discovery.py` — Zero-Random Weighted Wave Scheduler & Eco Power Cap
  2. `base/discovery_routes.py` — `/telemetry` Interactive Policy & Resource Allocator
  3. `base/swarm_web.py` — `/?pipeline=...` Live Pending / Exploring Matrix Expansion
     & Hidden-Pipeline Filtering
"""

from __future__ import annotations

import json
import re
from typing import Any

import psycopg

try:
    from base.pipeline_registry import (
        COMPILED_PIPELINE_SEED,
        ensure_pipeline_registry_tables,
        get_compiled_pipeline_defaults_list,
    )
except ImportError:
    from pipeline_registry import (
        COMPILED_PIPELINE_SEED,
        ensure_pipeline_registry_tables,
        get_compiled_pipeline_defaults_list,
    )

COMPILED_PIPELINE_DEFAULTS: list[tuple[str, str, int]] = [
    (row["pipeline_id"], row["short_title"], int(row.get("default_weight", 60)))
    for row in COMPILED_PIPELINE_SEED
]

COMPILED_PIPELINE_IDS = {row[0] for row in COMPILED_PIPELINE_DEFAULTS}


def get_compiled_pipeline_ids(conn: psycopg.Connection | None = None) -> set[str]:
    """Returns compiled + custom scenario IDs from PostgreSQL (`bio_pipelines`), with seed fallback."""
    if conn is not None:
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.bio_pipelines') IS NOT NULL;")
                if cur.fetchone()[0]:
                    cur.execute(
                        "SELECT pipeline_id FROM bio_pipelines WHERE pipeline_kind IN ('compiled_4_of_4', 'custom');"
                    )
                    rows = {r[0] for r in cur.fetchall()}
                    if rows:
                        return rows
        except Exception:
            pass
    return set(COMPILED_PIPELINE_IDS)

VALID_NODE_ASPECTS: dict[str, dict[str, str]] = {
    "all_aspects": {
        "label": "🌐 Full-Stack Node (HNSW + 3D Pockets + TPP + Graduation)",
        "short": "Full-Stack",
    },
    "pipeline_scout": {
        "label": "🚀 Pipeline Matrix Sprinter (100% HNSW + SW + Atlas Graduation)",
        "short": "Matrix Sprinter",
    },
    "pocket_3d_specialist": {
        "label": "🎯 3D RangeFinder & M-CSA Catalytic Triad Specialist",
        "short": "3D & M-CSA",
    },
    "tpp_thermo_specialist": {
        "label": "🌡️ CETSA / TPP Thermal Knockout & T_opt Specialist",
        "short": "TPP Thermal",
    },
}

VALID_WORKER_CEILINGS = (4, 8, 12, 16, 24, 32)

_SCOUT_TAG_RE = re.compile(
    r"^Pipeline Scout \(([a-z0-9_-]+)\s*·\s*(M1_Anchor|M2_Scissor|M3_Sink|M4_Beacon)\)$",
    re.IGNORECASE,
)
_PUZZLE_TAG_RE = re.compile(
    r"^Puzzle Retro-Feed \(([a-z0-9_-]+)",
    re.IGNORECASE,
)

_POLICY_SCHEMA_READY = False


def ensure_swarm_policy_tables(conn: psycopg.Connection, force: bool = False) -> None:
    """
    Idempotently creates `swarm_global_policy`, `swarm_pipeline_policies`, and fast
    partial indexes on `orphan_discoveries`, seeding all Compiled 4/4 Pipelines and
    Open Puzzles. Uses a process-local fast path so web requests never re-run DDL.
    """
    global _POLICY_SCHEMA_READY
    if _POLICY_SCHEMA_READY and not force:
        return

    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.swarm_pipeline_policies');")
        has_table = cur.fetchone()[0] is not None
        if not has_table or force:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS swarm_global_policy (
                    id INTEGER PRIMARY KEY DEFAULT 1,
                    fallback_share_pct INTEGER NOT NULL DEFAULT 10,
                    fallback_max_workers INTEGER NOT NULL DEFAULT 4,
                    solo_pipeline_id TEXT,
                    saved_weights_json JSONB,
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                );

                INSERT INTO swarm_global_policy (id, fallback_share_pct, fallback_max_workers, solo_pipeline_id)
                VALUES (1, 10, 4, NULL)
                ON CONFLICT (id) DO NOTHING;

                CREATE TABLE IF NOT EXISTS swarm_pipeline_policies (
                    pipeline_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    pipeline_kind TEXT NOT NULL DEFAULT 'compiled_4_of_4',
                    weight INTEGER NOT NULL DEFAULT 50,
                    is_paused BOOLEAN NOT NULL DEFAULT FALSE,
                    is_hidden BOOLEAN NOT NULL DEFAULT FALSE,
                    graduated_count INTEGER NOT NULL DEFAULT 0,
                    last_scouted_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                );
                """
            )

        cur.execute("SELECT to_regclass('public.swarm_research_nodes');")
        has_nodes_table = cur.fetchone()[0] is not None
        if not has_nodes_table or force:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS swarm_research_nodes (
                    node_id TEXT PRIMARY KEY,
                    hostname TEXT NOT NULL,
                    pid INTEGER,
                    role_aspect TEXT NOT NULL DEFAULT 'all_aspects',
                    assigned_pipelines TEXT[] NOT NULL DEFAULT '{}',
                    max_workers INTEGER NOT NULL DEFAULT 24,
                    desired_state TEXT NOT NULL DEFAULT 'running',
                    current_workers INTEGER NOT NULL DEFAULT 0,
                    current_mode TEXT NOT NULL DEFAULT 'BOOTING',
                    waves_completed BIGINT NOT NULL DEFAULT 0,
                    edges_discovered BIGINT NOT NULL DEFAULT 0,
                    edges_per_sec DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                    pockets_indexed BIGINT NOT NULL DEFAULT 0,
                    tpp_mapped BIGINT NOT NULL DEFAULT 0,
                    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    last_heartbeat_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS swarm_node_leases (
                    orphan_id TEXT PRIMARY KEY,
                    node_id TEXT NOT NULL,
                    pipeline_id TEXT,
                    leased_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                CREATE INDEX IF NOT EXISTS idx_swarm_node_leases_node
                    ON swarm_node_leases (node_id);

                ALTER TABLE swarm_telemetry_log
                    ADD COLUMN IF NOT EXISTS node_id TEXT DEFAULT 'primary';
                """
            )

        cur.execute("SELECT to_regclass('public.idx_orphan_disc_pipeline_scout_pending');")
        if cur.fetchone()[0] is None:
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_orphan_disc_pipeline_scout_pending
                    ON orphan_discoveries (vector_distance, id)
                    WHERE status = 'Pending' AND family_name LIKE 'Pipeline Scout (%';
                """
            )

        cur.execute("SELECT to_regclass('public.idx_orphan_disc_pipeline_scout_fam');")
        if cur.fetchone()[0] is None:
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_orphan_disc_pipeline_scout_fam
                    ON orphan_discoveries (family_name, status, vector_distance)
                    WHERE family_name LIKE 'Pipeline Scout (%' OR family_name LIKE 'Puzzle Retro-Feed (%';
                """
            )

        ensure_pipeline_registry_tables(conn)
        compiled_defaults = get_compiled_pipeline_defaults_list(conn)
        compiled_ids = {r[0] for r in compiled_defaults}

        # Seed Compiled 4/4 & Custom Pipelines from PostgreSQL Registry
        cur.executemany(
            """
            INSERT INTO swarm_pipeline_policies (pipeline_id, title, pipeline_kind, weight)
            VALUES (%s, %s, 'compiled_4_of_4', %s)
            ON CONFLICT (pipeline_id) DO NOTHING;
            """,
            compiled_defaults,
        )

        # Seed Open Puzzles from bio_pipeline_puzzles (not already compiled on main screen)
        cur.execute("SELECT to_regclass('public.bio_pipeline_puzzles');")
        if cur.fetchone()[0] is not None:
            cur.execute(
                """
                SELECT puzzle_id, title, slots_filled, slots_total
                FROM bio_pipeline_puzzles
                ORDER BY slots_filled DESC, puzzle_id ASC;
                """
            )
            pz_rows = cur.fetchall()
            for pz_id, pz_title, s_filled, s_total in pz_rows:
                if pz_id in compiled_ids:
                    continue
                is_open = int(s_filled or 0) < int(s_total or 4)
                kind = "open_puzzle" if is_open else "compiled_4_of_4"
                default_w = 70 if int(s_filled or 0) == 3 else (35 if is_open else 45)
                cur.execute(
                    """
                    INSERT INTO swarm_pipeline_policies (pipeline_id, title, pipeline_kind, weight)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (pipeline_id) DO UPDATE
                    SET pipeline_kind = EXCLUDED.pipeline_kind
                    WHERE swarm_pipeline_policies.pipeline_kind <> EXCLUDED.pipeline_kind;
                    """,
                    (pz_id, (pz_title or pz_id)[:140], kind, default_w),
                )
    if not conn.autocommit:
        conn.commit()
    _POLICY_SCHEMA_READY = True


def compute_effective_policy_shares(
    global_pol: dict[str, Any],
    pipelines: list[dict[str, Any]],
    total_wave_steps: int = 72,
) -> dict[str, Any]:
    """
    Pure, deterministic weighted deficit allocator:
      - Respects `solo_pipeline_id` (100% single-effort focus, 0% fallback).
      - Respects `is_paused` and `is_hidden` (`0%` allocation).
      - Allocates `fallback_share_pct` (`0..30%`) to Guided Substrate/Triad Fallback
        (NEVER random baits), and computes `effective_worker_cap` (`None` when active
        pipelines have >0 weight, or `fallback_max_workers` when all pipelines are paused).
    """
    steps = max(1, int(total_wave_steps))
    solo_id = (global_pol.get("solo_pipeline_id") or "").strip() or None
    fb_cfg_pct = max(0, min(30, int(global_pol.get("fallback_share_pct") or 0)))
    fb_max_w = max(0, min(16, int(global_pol.get("fallback_max_workers", 4))))

    out_pipes = [dict(p) for p in pipelines]
    pipe_ids = {p["pipeline_id"] for p in out_pipes}
    if solo_id and solo_id not in pipe_ids:
        solo_id = None

    if solo_id:
        for p in out_pipes:
            if p["pipeline_id"] == solo_id and not p.get("is_hidden"):
                p["effective_share_pct"] = 100.0
                p["wave_quota"] = steps
                p["is_active_target"] = True
            else:
                p["effective_share_pct"] = 0.0
                p["wave_quota"] = 0
                p["is_active_target"] = False
        return {
            "solo_pipeline_id": solo_id,
            "fallback_configured_pct": fb_cfg_pct,
            "fallback_effective_pct": 0.0,
            "fallback_wave_quota": 0,
            "fallback_max_workers": fb_max_w,
            "effective_worker_cap": None,
            "active_pipeline_count": 1,
            "pipelines": out_pipes,
        }

    eligible = [
        p
        for p in out_pipes
        if not p.get("is_paused") and not p.get("is_hidden") and int(p.get("weight") or 0) > 0
    ]
    sum_w = sum(int(p["weight"]) for p in eligible)

    if sum_w <= 0:
        for p in out_pipes:
            p["effective_share_pct"] = 0.0
            p["wave_quota"] = 0
            p["is_active_target"] = False
        fb_eff_pct = 100.0 if fb_cfg_pct > 0 else 0.0
        fb_quota = steps if fb_cfg_pct > 0 else 0
        eff_cap = fb_max_w if fb_cfg_pct > 0 else 0
        return {
            "solo_pipeline_id": None,
            "fallback_configured_pct": fb_cfg_pct,
            "fallback_effective_pct": fb_eff_pct,
            "fallback_wave_quota": fb_quota,
            "fallback_max_workers": fb_max_w,
            "effective_worker_cap": eff_cap,
            "active_pipeline_count": 0,
            "pipelines": out_pipes,
        }

    fb_quota = int(round(steps * (fb_cfg_pct / 100.0)))
    fb_quota = max(0, min(steps - 1, fb_quota)) if fb_cfg_pct > 0 and steps > 1 else (0 if fb_cfg_pct == 0 else fb_quota)
    active_steps = max(0, steps - fb_quota)
    active_pct_pool = 100.0 - float(fb_cfg_pct)

    raw_quotas: list[tuple[float, str]] = []
    floor_map: dict[str, int] = {}
    for p in out_pipes:
        pid = p["pipeline_id"]
        if p in eligible:
            frac = int(p["weight"]) / float(sum_w)
            p["effective_share_pct"] = round(active_pct_pool * frac, 1)
            exact_q = active_steps * frac
            fl = int(exact_q)
            floor_map[pid] = fl
            raw_quotas.append((exact_q - fl, pid))
            p["is_active_target"] = True
        else:
            p["effective_share_pct"] = 0.0
            floor_map[pid] = 0
            p["is_active_target"] = False

    rem = active_steps - sum(floor_map.values())
    raw_quotas.sort(key=lambda item: item[0], reverse=True)
    for i in range(max(0, rem)):
        if raw_quotas:
            win_pid = raw_quotas[i % len(raw_quotas)][1]
            floor_map[win_pid] += 1

    for p in out_pipes:
        p["wave_quota"] = floor_map.get(p["pipeline_id"], 0)

    return {
        "solo_pipeline_id": None,
        "fallback_configured_pct": fb_cfg_pct,
        "fallback_effective_pct": float(fb_cfg_pct),
        "fallback_wave_quota": fb_quota,
        "fallback_max_workers": fb_max_w,
        "effective_worker_cap": None,
        "active_pipeline_count": len(eligible),
        "pipelines": out_pipes,
    }


def get_swarm_policy_state(
    conn: psycopg.Connection,
    total_wave_steps: int = 72,
    include_frontier_counts: bool = True,
) -> dict[str, Any]:
    """
    Loads current global + per-pipeline policy state and live Pending / Exploring /
    Graduated counters from PostgreSQL.
    """
    ensure_swarm_policy_tables(conn)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT fallback_share_pct, fallback_max_workers, solo_pipeline_id, saved_weights_json, updated_at
            FROM swarm_global_policy
            WHERE id = 1;
            """
        )
        g_row = cur.fetchone()
        global_pol = {
            "fallback_share_pct": int(g_row[0]) if g_row else 10,
            "fallback_max_workers": int(g_row[1]) if g_row else 4,
            "solo_pipeline_id": g_row[2] if g_row else None,
            "has_saved_weights": bool(g_row[3]) if g_row else False,
            "updated_at": g_row[4].isoformat() if (g_row and g_row[4]) else None,
        }

        cur.execute(
            """
            SELECT
                sp.pipeline_id,
                sp.title,
                sp.pipeline_kind,
                sp.weight,
                sp.is_paused,
                sp.is_hidden,
                sp.graduated_count,
                sp.last_scouted_at,
                bp.slots_filled,
                bp.slots_total
            FROM swarm_pipeline_policies sp
            LEFT JOIN bio_pipeline_puzzles bp ON bp.puzzle_id = sp.pipeline_id
            ORDER BY
                (sp.pipeline_kind = 'compiled_4_of_4') DESC,
                sp.weight DESC,
                sp.pipeline_id ASC;
            """
        )
        raw_pipes = cur.fetchall()

        frontier_stats: dict[str, dict[str, int]] = {}
        atlas_live_counts: dict[str, int] = {}
        if include_frontier_counts:
            cur.execute(
                """
                WITH active_frontiers AS (
                    (
                        SELECT family_name, 'Pending'::text AS st
                        FROM orphan_discoveries
                        WHERE status = 'Pending' AND family_name LIKE 'Pipeline Scout (%'
                        ORDER BY orphan_discoveries.vector_distance ASC, orphan_discoveries.id ASC
                        LIMIT 25000
                    )
                    UNION ALL
                    (
                        SELECT family_name, 'Pending'::text AS st
                        FROM orphan_discoveries
                        WHERE status = 'Pending' AND family_name LIKE 'Puzzle Retro-Feed (%'
                        ORDER BY orphan_discoveries.vector_distance ASC, orphan_discoveries.id ASC
                        LIMIT 10000
                    )
                    UNION ALL
                    (
                        SELECT family_name, 'Exploring'::text AS st
                        FROM orphan_discoveries
                        WHERE status = 'Exploring'
                          AND (family_name LIKE 'Pipeline Scout (%' OR family_name LIKE 'Puzzle Retro-Feed (%')
                        LIMIT 500
                    )
                )
                SELECT
                    CASE
                        WHEN family_name LIKE 'Pipeline Scout (%'
                        THEN split_part(split_part(family_name, 'Pipeline Scout (', 2), ' ·', 1)
                        WHEN family_name LIKE 'Puzzle Retro-Feed (%'
                        THEN split_part(split_part(split_part(family_name, 'Puzzle Retro-Feed (', 2), ' ·', 1), ')', 1)
                        ELSE ''
                    END AS pid,
                    COUNT(*) FILTER (WHERE st = 'Pending') AS pending_cnt,
                    COUNT(*) FILTER (WHERE st = 'Exploring') AS exploring_cnt
                FROM active_frontiers
                GROUP BY 1;
                """
            )
            for pid_k, pend_c, expl_c in cur.fetchall():
                if pid_k:
                    frontier_stats[pid_k] = {
                        "pending": int(pend_c or 0),
                        "exploring": int(expl_c or 0),
                        "explored": 0,
                    }

            cur.execute(
                """
                SELECT pipeline_family, COUNT(*)
                FROM bio_domain_atlas
                WHERE subtype = 'Swarm_Live_Discovery'
                GROUP BY pipeline_family;
                """
            )
            for pfam, cnt in cur.fetchall():
                atlas_live_counts[str(pfam)] = int(cnt or 0)

    pipelines: list[dict[str, Any]] = []
    for (
        pid,
        title,
        pkind,
        weight,
        is_paused,
        is_hidden,
        grad_cnt,
        last_scout,
        s_filled,
        s_total,
    ) in raw_pipes:
        f_st = frontier_stats.get(pid, {"pending": 0, "exploring": 0, "explored": 0})
        live_grad = atlas_live_counts.get(pid, 0) if include_frontier_counts else int(grad_cnt or 0)
        slots_f = int(s_filled) if s_filled is not None else (4 if pkind == "compiled_4_of_4" else 2)
        slots_t = int(s_total) if s_total is not None else 4
        pipelines.append(
            {
                "pipeline_id": pid,
                "title": title,
                "pipeline_kind": pkind,
                "weight": int(weight),
                "is_paused": bool(is_paused),
                "is_hidden": bool(is_hidden),
                "slots_filled": slots_f,
                "slots_total": slots_t,
                "pending_count": f_st["pending"],
                "exploring_count": f_st["exploring"],
                "explored_count": f_st["explored"],
                "graduated_count": live_grad,
                "last_scouted_at": last_scout.isoformat() if last_scout else None,
                "watch_url": f"/?pipeline={pid}" if pkind in ("compiled_4_of_4", "custom") else f"/discovery?limit=puzzle-pending&puzzle={pid}",
            }
        )

    computed = compute_effective_policy_shares(global_pol, pipelines, total_wave_steps=total_wave_steps)
    computed["has_saved_weights"] = global_pol["has_saved_weights"]
    computed["updated_at"] = global_pol["updated_at"]
    return computed


def update_swarm_policy(conn: psycopg.Connection, payload: dict[str, Any]) -> dict[str, Any]:
    """
    Applies a user policy mutation from `/telemetry` or `/?pipeline=...` and returns
    the updated computed policy state.
    """
    ensure_swarm_policy_tables(conn)
    action = str(payload.get("action") or "update_pipeline").strip().lower()

    with conn.cursor() as cur:
        if action == "set_solo":
            pid = str(payload.get("pipeline_id") or "").strip()
            if pid:
                cur.execute("SELECT pipeline_id, weight, is_paused FROM swarm_pipeline_policies;")
                snap = {r[0]: {"weight": int(r[1]), "is_paused": bool(r[2])} for r in cur.fetchall()}
                cur.execute(
                    """
                    UPDATE swarm_global_policy
                    SET solo_pipeline_id = %s,
                        saved_weights_json = COALESCE(saved_weights_json, %s::jsonb),
                        updated_at = NOW()
                    WHERE id = 1;
                    """,
                    (pid, json.dumps(snap)),
                )
                cur.execute(
                    """
                    UPDATE swarm_pipeline_policies
                    SET is_paused = FALSE,
                        is_hidden = FALSE,
                        weight = GREATEST(weight, 80),
                        updated_at = NOW()
                    WHERE pipeline_id = %s;
                    """,
                    (pid,),
                )

        elif action == "clear_solo":
            restore = bool(payload.get("restore_weights", True))
            cur.execute("SELECT saved_weights_json FROM swarm_global_policy WHERE id = 1;")
            row = cur.fetchone()
            saved = row[0] if row else None
            if restore and isinstance(saved, dict):
                for k_pid, cfg in saved.items():
                    if isinstance(cfg, dict):
                        cur.execute(
                            """
                            UPDATE swarm_pipeline_policies
                            SET weight = %s,
                                is_paused = %s,
                                updated_at = NOW()
                            WHERE pipeline_id = %s;
                            """,
                            (int(cfg.get("weight", 50)), bool(cfg.get("is_paused", False)), k_pid),
                        )
            cur.execute(
                """
                UPDATE swarm_global_policy
                SET solo_pipeline_id = NULL,
                    saved_weights_json = NULL,
                    updated_at = NOW()
                WHERE id = 1;
                """
            )

        elif action == "update_global":
            if "fallback_share_pct" in payload:
                fb_pct = max(0, min(30, int(payload["fallback_share_pct"])))
                cur.execute(
                    "UPDATE swarm_global_policy SET fallback_share_pct = %s, updated_at = NOW() WHERE id = 1;",
                    (fb_pct,),
                )
            if "fallback_max_workers" in payload:
                fb_w = int(payload["fallback_max_workers"])
                if fb_w not in (0, 4, 8, 12, 16):
                    fb_w = max(0, min(16, fb_w))
                cur.execute(
                    "UPDATE swarm_global_policy SET fallback_max_workers = %s, updated_at = NOW() WHERE id = 1;",
                    (fb_w,),
                )

        elif action == "preset":
            preset_name = str(payload.get("preset") or "balanced").strip().lower()
            if preset_name == "zero_fallback":
                cur.execute(
                    """
                    UPDATE swarm_global_policy
                    SET solo_pipeline_id = NULL,
                        saved_weights_json = NULL,
                        fallback_share_pct = 0,
                        fallback_max_workers = 0,
                        updated_at = NOW()
                    WHERE id = 1;
                    """
                )
            elif preset_name == "open_puzzles_sprint":
                cur.execute(
                    """
                    UPDATE swarm_global_policy
                    SET solo_pipeline_id = NULL,
                        saved_weights_json = NULL,
                        fallback_share_pct = 0,
                        fallback_max_workers = 4,
                        updated_at = NOW()
                    WHERE id = 1;
                    """
                )
                cur.execute(
                    """
                    UPDATE swarm_pipeline_policies
                    SET weight = CASE WHEN pipeline_kind = 'open_puzzle' THEN 90 ELSE 20 END,
                        is_paused = FALSE,
                        updated_at = NOW()
                    WHERE NOT is_hidden;
                    """
                )
            elif preset_name == "pause_all":
                cur.execute(
                    """
                    UPDATE swarm_global_policy
                    SET solo_pipeline_id = NULL,
                        fallback_share_pct = 0,
                        fallback_max_workers = 0,
                        updated_at = NOW()
                    WHERE id = 1;
                    """
                )
                cur.execute("UPDATE swarm_pipeline_policies SET is_paused = TRUE, updated_at = NOW();")
            else:
                # Default 'balanced'
                cur.execute(
                    """
                    UPDATE swarm_global_policy
                    SET solo_pipeline_id = NULL,
                        saved_weights_json = NULL,
                        fallback_share_pct = 10,
                        fallback_max_workers = 4,
                        updated_at = NOW()
                    WHERE id = 1;
                    """
                )
                for pid, _t, def_w in get_compiled_pipeline_defaults_list(conn):
                    cur.execute(
                        "UPDATE swarm_pipeline_policies SET weight = %s, is_paused = FALSE, updated_at = NOW() WHERE pipeline_id = %s;",
                        (def_w, pid),
                    )
                    cur.execute(
                        "UPDATE bio_pipelines SET is_active = TRUE, updated_at = NOW() WHERE pipeline_id = %s;",
                        (pid,),
                    )
                cur.execute(
                    "UPDATE swarm_pipeline_policies SET weight = 60, is_paused = FALSE, updated_at = NOW() WHERE pipeline_kind = 'open_puzzle';"
                )

        else:
            # action == "update_pipeline"
            pid = str(payload.get("pipeline_id") or "").strip()
            if pid:
                if "weight" in payload:
                    w = max(0, min(100, int(payload["weight"])))
                    cur.execute(
                        "UPDATE swarm_pipeline_policies SET weight = %s, updated_at = NOW() WHERE pipeline_id = %s;",
                        (w, pid),
                    )
                if "is_paused" in payload:
                    paused = bool(payload["is_paused"])
                    cur.execute(
                        "UPDATE swarm_pipeline_policies SET is_paused = %s, updated_at = NOW() WHERE pipeline_id = %s;",
                        (paused, pid),
                    )
                    cur.execute(
                        "UPDATE bio_pipelines SET is_active = %s, updated_at = NOW() WHERE pipeline_id = %s;",
                        (not paused, pid),
                    )
                    if paused:
                        cur.execute(
                            "UPDATE swarm_global_policy SET solo_pipeline_id = NULL WHERE id = 1 AND solo_pipeline_id = %s;",
                            (pid,),
                        )
                if "is_hidden" in payload:
                    hidden = bool(payload["is_hidden"])
                    cur.execute(
                        """
                        UPDATE swarm_pipeline_policies
                        SET is_hidden = %s,
                            is_paused = CASE WHEN %s THEN TRUE ELSE is_paused END,
                            updated_at = NOW()
                        WHERE pipeline_id = %s;
                        """,
                        (hidden, hidden, pid),
                    )
                    if hidden:
                        cur.execute(
                            "UPDATE swarm_global_policy SET solo_pipeline_id = NULL WHERE id = 1 AND solo_pipeline_id = %s;",
                            (pid,),
                        )

    if not conn.autocommit:
        conn.commit()
    _POLICY_SCHEMA_READY = True
    return get_swarm_policy_state(conn)


def scout_compiled_pipeline_frontier_nodes(
    conn: psycopg.Connection,
    pipeline_id: str,
    max_seeds: int = 8,
    role_filter: str | None = None,
) -> list[tuple]:
    """
    Zero-Random Pipeline Scouter for Compiled 4/4 Pipelines (e.g. `kaist-colorectal-cancer-reversion`,
    `ptfe-to-bioceramic`, `plastics-upcycling`):
      1. Selects locked/top M1_Anchor and/or M2_Scissor hub proteins for `pipeline_id` from
         `bio_domain_atlas` (and `bio_puzzle_slots` if present).
      2. Queries 1280-D HNSW nearest neighbors (`p2.embedding <=> hub.embedding`) that are NOT yet
         in `bio_domain_atlas` for `(pipeline_id, module_role)`.
      3. Enqueues them into `orphan_discoveries` with `status = 'Pending'` and
         `family_name = 'Pipeline Scout (<pipeline_id> · <M1_Anchor|M2_Scissor>)'`.
    """
    if max_seeds <= 0:
        return []
    want_m1 = role_filter in (None, "", "M1_Anchor")
    want_m2 = role_filter in (None, "", "M2_Scissor")
    per_role = max(2, max_seeds if (want_m1 ^ want_m2) else (max_seeds + 1) // 2)
    is_kaist = pipeline_id == "kaist-colorectal-cancer-reversion"
    nprobe = 18 if is_kaist else 10
    cand_win = 1200 if is_kaist else 280
    max_dist = 0.64 if is_kaist else 0.58
    shortlist_per_hub = max(4, min(8, per_role))
    with conn.cursor() as cur:
        try:
            cur.execute(f"SET LOCAL prism.nprobe = {nprobe};")
            cur.execute("SET LOCAL hnsw.ef_search = 128;")
            cur.execute("SET LOCAL synchronous_commit = off;")
            cur.execute(
                """
                WITH role_hubs AS (
                    (
                        SELECT
                            'M1_Anchor'::text AS mod_role,
                            a.uniprot_id AS hub_uid,
                            a.organism_name AS hub_org,
                            p.embedding AS hub_emb
                        FROM bio_domain_atlas a
                        JOIN proteins p ON p.uniprot_id = a.uniprot_id
                        WHERE %s
                          AND a.pipeline_family = %s
                          AND a.module_role = 'M1_Anchor'
                          AND p.embedding IS NOT NULL
                        ORDER BY
                            md5(a.uniprot_id || clock_timestamp()::text) ASC
                        LIMIT 8
                    )
                    UNION ALL
                    (
                        SELECT
                            'M2_Scissor'::text AS mod_role,
                            s.uniprot_id AS hub_uid,
                            s.organism_name AS hub_org,
                            p.embedding AS hub_emb
                        FROM bio_domain_atlas s
                        JOIN proteins p ON p.uniprot_id = s.uniprot_id
                        WHERE %s
                          AND s.pipeline_family = %s
                          AND s.module_role = 'M2_Scissor'
                          AND p.embedding IS NOT NULL
                        ORDER BY
                            md5(s.uniprot_id || clock_timestamp()::text) ASC
                        LIMIT 10
                    )
                ),
                raw_shortlist AS MATERIALIZED (
                    SELECT DISTINCT ON (rh.mod_role, nb.uniprot_id)
                        rh.mod_role,
                        rh.hub_uid,
                        rh.hub_org,
                        nb.uniprot_id AS cand_uid,
                        COALESCE(NULLIF(split_part(split_part(nb.name, 'OS=', 2), ' OX=', 1), ''), rh.hub_org) AS cand_org,
                        GREATEST(0.008, nb.dist)::real AS vec_dist,
                        'Pipeline Scout (' || %s || ' · ' || rh.mod_role || ')' AS fam_tag
                    FROM role_hubs rh
                    JOIN LATERAL (
                        SELECT
                            h.uniprot_id,
                            h.name,
                            h.sequence,
                            h.dist
                        FROM (
                            SELECT
                                p2.uniprot_id,
                                p2.name,
                                p2.sequence,
                                (p2.embedding <=> rh.hub_emb) AS dist
                            FROM proteins p2
                            WHERE p2.uniprot_id <> rh.hub_uid
                                AND p2.name LIKE '%%OS=%%'
                            ORDER BY p2.embedding <=> rh.hub_emb ASC
                            LIMIT %s
                        ) h
                        WHERE length(h.sequence) BETWEEN 55 AND 900
                          AND h.dist <= %s
                          AND (
                              %s <> 'kaist-colorectal-cancer-reversion'
                              OR split_part(split_part(h.name, 'OS=', 2), ' ', 1) = ANY(ARRAY[
                                  'Homo', 'Mus', 'Rattus', 'Gallus', 'Danio', 'Xenopus',
                                  'Pan', 'Macaca', 'Pongo', 'Bos', 'Canis', 'Sus', 'Equus',
                                  'Oryctolagus', 'Cricetulus', 'Mesocricetus', 'Callithrix',
                                  'Drosophila', 'Caenorhabditis', 'Saccharomyces', 'Schizosaccharomyces', 'Dictyostelium'
                              ])
                          )
                          AND NOT EXISTS (
                              SELECT 1 FROM bio_domain_atlas ex
                              WHERE ex.pipeline_family = %s
                                AND ex.module_role = rh.mod_role
                                AND ex.uniprot_id = h.uniprot_id
                          )
                          AND NOT EXISTS (
                              SELECT 1 FROM orphan_discoveries od
                              WHERE od.bait_id = rh.hub_uid
                                AND od.orphan_id = h.uniprot_id
                                AND od.family_name LIKE 'Pipeline Scout (%%'
                                AND od.status IN ('Explored', 'Exploring', 'Pending')
                          )
                        ORDER BY
                            (h.dist <= 0.48) DESC,
                            (rh.mod_role = 'M2_Scissor' AND length(h.sequence) BETWEEN 160 AND 680) DESC,
                            h.dist ASC
                        LIMIT %s
                    ) nb ON TRUE
                    ORDER BY rh.mod_role, nb.uniprot_id, (nb.dist <= 0.48) DESC, nb.dist ASC
                ),
                ranked_shortlist AS (
                    SELECT
                        rs.*,
                        ROW_NUMBER() OVER (
                            PARTITION BY rs.mod_role
                            ORDER BY
                                (NOT EXISTS (
                                    SELECT 1 FROM orphan_discoveries b0
                                    WHERE b0.bait_id = rs.cand_uid AND b0.family_name = rs.fam_tag
                                )) DESC,
                                (rs.vec_dist <= 0.48) DESC,
                                rs.vec_dist ASC
                        ) AS role_rn
                    FROM raw_shortlist rs
                    WHERE NOT EXISTS (
                        SELECT 1 FROM orphan_discoveries b
                        WHERE b.bait_id = rs.cand_uid
                          AND b.family_name = rs.fam_tag
                        OFFSET 36 LIMIT 1
                    )
                ),
                hnsw_scout AS (
                    SELECT *
                    FROM ranked_shortlist
                    WHERE role_rn <= %s
                ),
                upsert_pending AS (
                    INSERT INTO orphan_discoveries (
                        family_name,
                        bait_id,
                        bait_organism,
                        orphan_id,
                        orphan_organism,
                        vector_distance,
                        status,
                        confidence_score
                    )
                    SELECT
                        hs.fam_tag,
                        hs.hub_uid,
                        hs.hub_org,
                        hs.cand_uid,
                        hs.cand_org,
                        hs.vec_dist,
                        'Pending',
                        ROUND(GREATEST(0.60, 1.0 - hs.vec_dist)::numeric, 4)
                    FROM hnsw_scout hs
                    WHERE NOT EXISTS (
                        SELECT 1 FROM orphan_discoveries e
                        WHERE e.bait_id = hs.hub_uid
                          AND e.orphan_id = hs.cand_uid
                          AND e.family_name = hs.fam_tag
                    )
                    RETURNING orphan_id
                )
                SELECT DISTINCT ON (hs.cand_uid)
                    hs.cand_uid,
                    hs.fam_tag,
                    hs.cand_org,
                    hs.vec_dist,
                    1 AS in_deg
                FROM hnsw_scout hs
                ORDER BY hs.cand_uid, hs.vec_dist ASC;
                """,
                (
                    want_m1, pipeline_id,
                    want_m2, pipeline_id,
                    pipeline_id,
                    cand_win,
                    max_dist,
                    pipeline_id, pipeline_id, shortlist_per_hub,
                    per_role,
                ),
            )
            rows = cur.fetchall()
            cur.execute(
                "UPDATE swarm_pipeline_policies SET last_scouted_at = NOW() WHERE pipeline_id = %s;",
                (pipeline_id,),
            )
            if not conn.autocommit:
                conn.commit()
            return rows[:max_seeds]
        except Exception as exc:
            print(f"[Pipeline Scout] Warning scouting {pipeline_id}: {exc}")
            if not conn.autocommit:
                conn.rollback()
            return []


def graduate_pipeline_discoveries_to_atlas(
    conn: psycopg.Connection,
    max_per_wave: int = 4,
    min_edge_id: int = 0,
    explored_nodes: list[tuple] | None = None,
) -> int:
    """
    Graduates top newly `Explored` `Pipeline Scout (<pipeline_id> · <role>)` candidates
    that pass biophysical length & homology gates directly into `bio_domain_atlas`
    (`subtype = 'Swarm_Live_Discovery'`), keeping at least a live buffer of `Pending`
    and `Exploring` nodes visible on the `/?pipeline=...` matrix.
    """
    scout_items = [
        (str(nd[0]), str(nd[1]), str(nd[2] or ""), float(nd[3] if len(nd) > 3 and nd[3] is not None else 0.20))
        for nd in (explored_nodes or [])
        if str(nd[1]).startswith("Pipeline Scout (")
    ]
    if not scout_items:
        return 0
    scout_items.sort(key=lambda x: x[3])
    scout_uids = [x[0] for x in scout_items]
    scout_fams = [x[1] for x in scout_items]
    scout_orgs = [x[2] for x in scout_items]
    scout_dists = [x[3] for x in scout_items]

    with conn.cursor() as cur:
        try:
            cur.execute("SET LOCAL synchronous_commit = off;")
            cur.execute(
                """
                WITH wave_scout AS (
                    SELECT *
                    FROM unnest(%s::text[], %s::text[], %s::text[], %s::float8[])
                         AS u(uid, fam, org_hint, vdist)
                ),
                ready_candidates AS (
                    SELECT DISTINCT ON (ws.uid, ws.fam)
                        split_part(split_part(ws.fam, 'Pipeline Scout (', 2), ' ·', 1) AS pid,
                        split_part(split_part(ws.fam, '· ', 2), ')', 1) AS mod_role,
                        ws.uid AS uid,
                        COALESCE(NULLIF(ws.org_hint, ''), split_part(split_part(p.name, 'OS=', 2), ' OX=', 1)) AS org_name,
                        split_part(p.name, ' OS=', 1) AS descr,
                        length(p.sequence) AS seq_len,
                        ROUND((molecular_weight(p.sequence) / 1000.0)::numeric, 2)::float8 AS mw_kda,
                        ROUND(isoelectric_point(p.sequence)::numeric, 2)::float8 AS pi_val,
                        ROUND(gravy_score(p.sequence)::numeric, 3)::float8 AS gravy_val,
                        ROUND(sequence_entropy(p.sequence)::numeric, 3)::float8 AS ent_val,
                        ws.vdist AS vector_distance
                    FROM wave_scout ws
                    JOIN proteins p ON p.uniprot_id = ws.uid
                    WHERE ws.vdist <= (
                        CASE
                            WHEN ws.fam LIKE 'Pipeline Scout (kaist-colorectal-cancer-reversion · %%' THEN 0.64
                            ELSE 0.58
                        END
                    )
                      AND length(p.sequence) BETWEEN 55 AND 900
                    ORDER BY ws.uid, ws.fam, ws.vdist ASC
                ),
                ranked_role AS (
                    SELECT
                        rc.*,
                        ROW_NUMBER() OVER (PARTITION BY rc.pid, rc.mod_role ORDER BY rc.vector_distance ASC) AS role_rn
                    FROM ready_candidates rc
                    WHERE rc.pid <> ''
                      AND rc.mod_role IN ('M1_Anchor', 'M2_Scissor')
                      AND (rc.mod_role <> 'M2_Scissor' OR rc.mw_kda BETWEEN 16.0 AND 75.0)
                      AND (
                          rc.pid <> 'kaist-colorectal-cancer-reversion'
                          OR split_part(rc.org_name, ' ', 1) = ANY(ARRAY[
                              'Homo', 'Mus', 'Rattus', 'Gallus', 'Danio', 'Xenopus',
                              'Pan', 'Macaca', 'Pongo', 'Bos', 'Canis', 'Sus', 'Equus',
                              'Oryctolagus', 'Cricetulus', 'Mesocricetus', 'Callithrix',
                              'Drosophila', 'Caenorhabditis', 'Saccharomyces', 'Schizosaccharomyces', 'Dictyostelium'
                          ])
                      )
                      AND NOT EXISTS (
                          SELECT 1 FROM bio_domain_atlas ex
                          WHERE ex.pipeline_family = rc.pid
                            AND ex.module_role = rc.mod_role
                            AND ex.uniprot_id = rc.uid
                      )
                ),
                filtered AS (
                    SELECT *
                    FROM ranked_role
                    WHERE role_rn <= GREATEST(1, (%s + 1) / 2)
                    ORDER BY role_rn ASC, vector_distance ASC
                    LIMIT %s
                ),
                ins AS (
                    INSERT INTO bio_domain_atlas (
                        pipeline_family, module_role, subtype, uniprot_id,
                        organism_name, protein_description, seq_length,
                        mw_kda, isoelectric_pi, gravy_hydropathy, shannon_entropy
                    )
                    SELECT
                        f.pid,
                        f.mod_role,
                        'Swarm_Live_Discovery',
                        f.uid,
                        COALESCE(NULLIF(f.org_name, ''), 'Homo sapiens'),
                        f.descr,
                        f.seq_len,
                        f.mw_kda,
                        f.pi_val,
                        f.gravy_val,
                        f.ent_val
                    FROM filtered f
                    ON CONFLICT (pipeline_family, module_role, subtype, uniprot_id) DO NOTHING
                    RETURNING pipeline_family
                )
                SELECT pipeline_family, COUNT(*)
                FROM ins
                GROUP BY pipeline_family;
                """,
                (scout_uids, scout_fams, scout_orgs, scout_dists, max_per_wave, max_per_wave),
            )
            grad_rows = cur.fetchall()
            tot_grad = 0
            for pfam, cnt in grad_rows:
                c_int = int(cnt or 0)
                tot_grad += c_int
                cur.execute(
                    """
                    UPDATE swarm_pipeline_policies
                    SET graduated_count = (
                            SELECT COUNT(*) FROM bio_domain_atlas
                            WHERE pipeline_family = %s AND subtype = 'Swarm_Live_Discovery'
                        ),
                        updated_at = NOW()
                    WHERE pipeline_id = %s;
                    """,
                    (pfam, pfam),
                )
            if not conn.autocommit:
                conn.commit()
            return tot_grad
        except Exception:
            if not conn.autocommit:
                conn.rollback()
            return 0


def seed_guided_substrate_fallback_nodes(
    conn: psycopg.Connection,
    target_nodes: int = 8,
    max_out_degree: int = 35,
) -> list[tuple]:
    """
    Zero-Random Guided Fallback Seeder:
    NEVER picks random or alphabetical `uniprot_id` baits. Only seeds proteins from
    `swarm_pocket_ranges` whose 10Å 3D active site matches an active (unpaused)
    pipeline's SIB Rhea/ChEBI `l2_centroid` warhead or EMBL-EBI M-CSA catalytic triad!
    """
    if target_nodes <= 0:
        return []
    with conn.cursor() as cur:
        try:
            cur.execute("SET LOCAL synchronous_commit = off;")
            cur.execute(
                """
                WITH active_substrates AS (
                    SELECT DISTINCT s.l2_centroid, s.family_name
                    FROM swarm_enzyme_substrates s
                    JOIN swarm_pipeline_policies sp
                      ON (LOWER(s.family_name) = LOWER(sp.pipeline_id)
                          OR LOWER(s.family_name) LIKE '%%' || SPLIT_PART(LOWER(sp.pipeline_id), '-', 1) || '%%')
                    WHERE NOT sp.is_paused AND NOT sp.is_hidden AND sp.weight > 0
                      AND s.l2_centroid IS NOT NULL
                )
                SELECT
                    spr.uniprot_id,
                    'Guided Substrate Fallback (' || COALESCE(asub.family_name, 'M-CSA #' || COALESCE(spr.mcsa_id::text, '9001')) || ')' AS family_name,
                    COALESCE(NULLIF(split_part(split_part(p.name, 'OS=', 2), ' OX=', 1), ''), 'Extremophile sp.') AS orphan_organism,
                    0.04 AS min_dist,
                    1 AS in_deg
                FROM swarm_pocket_ranges spr
                JOIN proteins p ON p.uniprot_id = spr.uniprot_id
                LEFT JOIN active_substrates asub ON asub.l2_centroid = spr.l2_centroid
                WHERE p.name LIKE '%%OS=%%'
                  AND (asub.l2_centroid IS NOT NULL OR spr.mcsa_id IS NOT NULL)
                  AND (SELECT COUNT(*) FROM orphan_discoveries b WHERE b.bait_id = spr.uniprot_id) <= %s
                ORDER BY
                    (asub.l2_centroid IS NOT NULL) DESC,
                    spr.aromatic_probability DESC,
                    spr.uniprot_id ASC
                LIMIT %s;
                """,
                (max_out_degree, target_nodes),
            )
            rows = cur.fetchall()
            if not conn.autocommit:
                conn.commit()
            return rows
        except Exception:
            if not conn.autocommit:
                conn.rollback()
            return []


def claim_policy_weighted_wave_nodes(
    conn: psycopg.Connection,
    steps_per_wave: int = 48,
    max_out_degree: int = 35,
    open_puzzle_scouter=None,
    dense_frontier_claimer=None,
    node_id: str = "primary",
    assigned_pipelines: list[str] | None = None,
) -> tuple[list[tuple], dict[str, Any]]:
    """
    Executes the Multi-Node Lock-Free 3-Tier Zero-Random Wave Allocator:
      1. Reads user weights, pause/hide flags, solo focus, fallback settings, and
         optional per-node `assigned_pipelines` pinning.
      2. If all target pipelines are paused & fallback_share_pct == 0 (`effective_worker_cap == 0`),
         returns `([], policy)` immediately so the node idles at 0W.
      3. Claims existing unleased `Pending` nodes per active pipeline via atomic
         `INSERT INTO swarm_node_leases ... ON CONFLICT (orphan_id) DO NOTHING RETURNING orphan_id`
         so multiple collaborative nodes NEVER collide on the same `orphan_id`.
      4. Fills `fallback_wave_quota` strictly via closest HNSW frontier or Guided Substrate /
         M-CSA Fallback — NEVER random or alphabetical `uniprot_id` sweeps.
    """
    pol = get_swarm_policy_state(conn, total_wave_steps=steps_per_wave, include_frontier_counts=False)
    pinned_list = [p.strip() for p in (assigned_pipelines or []) if p and p.strip()]
    if pinned_list:
        pinned_set = set(pinned_list)
        pinned_pipes = [
            dict(p, is_paused=False, is_hidden=False, weight=max(int(p.get("weight") or 50), 50))
            if p["pipeline_id"] in pinned_set
            else dict(p, is_paused=True, weight=0)
            for p in pol["pipelines"]
        ]
        pol = compute_effective_policy_shares(
            {"fallback_share_pct": 0, "fallback_max_workers": 0, "solo_pipeline_id": pinned_list[0] if len(pinned_list) == 1 else None},
            pinned_pipes,
            total_wave_steps=steps_per_wave,
        )
        pol["pinned_pipelines"] = pinned_list

    if pol.get("effective_worker_cap") == 0:
        return [], pol

    candidate_nodes: list[tuple[tuple, str]] = []
    seen_uids: set[str] = set()
    active_claimed_count = 0

    # Stratified batch-fetch of Pending & unleased edges partitioned by (pipeline_id, module_role)
    # so no single runaway pipeline or role (e.g. M1_Anchor) can crowd out M2_Scissor or sibling pipelines!
    pending_by_pid_role: dict[tuple[str, str], list[tuple]] = {}
    puzzle_roles_by_pid: dict[str, list[str]] = {}
    with conn.cursor() as cur:
        cur.execute("SET LOCAL synchronous_commit = off;")
        cur.execute(
            """
            WITH raw_pend AS (
                (
                    SELECT od.id, od.orphan_id, od.family_name, COALESCE(od.orphan_organism, 'Extremophile sp.') AS org, od.vector_distance
                    FROM orphan_discoveries od
                    WHERE od.status = 'Pending' AND od.family_name LIKE 'Pipeline Scout (%'
                      AND NOT EXISTS (SELECT 1 FROM swarm_node_leases snl WHERE snl.orphan_id = od.orphan_id)
                    ORDER BY od.vector_distance ASC, od.id ASC
                    LIMIT 25000
                )
                UNION ALL
                (
                    SELECT od.id, od.orphan_id, od.family_name, COALESCE(od.orphan_organism, 'Archaea sp.') AS org, od.vector_distance
                    FROM orphan_discoveries od
                    WHERE od.status = 'Pending' AND od.family_name LIKE 'Puzzle Retro-Feed (%'
                      AND NOT EXISTS (SELECT 1 FROM swarm_node_leases snl WHERE snl.orphan_id = od.orphan_id)
                    ORDER BY od.vector_distance ASC, od.id ASC
                    LIMIT 10000
                )
            ),
            stratified AS (
                SELECT
                    id, orphan_id, family_name, org, vector_distance,
                    ROW_NUMBER() OVER (PARTITION BY family_name ORDER BY vector_distance ASC, id ASC) AS fam_rn
                FROM raw_pend
            )
            SELECT id, orphan_id, family_name, org, vector_distance
            FROM stratified
            WHERE fam_rn <= 96
            ORDER BY fam_rn ASC, vector_distance ASC;
            """
        )
        for edge_id, o_uid, fam, o_org, v_dist in cur.fetchall():
            if fam.startswith("Pipeline Scout ("):
                inner = fam.split("Pipeline Scout (", 1)[1].rsplit(")", 1)[0]
                parts = inner.split(" · ", 1)
                pid_key = parts[0].strip()
                role_key = parts[1].strip() if len(parts) > 1 else "M1_Anchor"
            elif fam.startswith("Puzzle Retro-Feed ("):
                inner = fam.split("Puzzle Retro-Feed (", 1)[1].rsplit(")", 1)[0]
                parts = inner.split(" · ", 1)
                pid_key = parts[0].strip()
                role_key = parts[1].strip() if len(parts) > 1 else "Missing M2"
                rlist = puzzle_roles_by_pid.setdefault(pid_key, [])
                if role_key not in rlist:
                    rlist.append(role_key)
            else:
                continue
            pending_by_pid_role.setdefault((pid_key, role_key), []).append(
                (int(edge_id), o_uid, fam, o_org, float(v_dist))
            )

    for p in pol["pipelines"]:
        quota = int(p.get("wave_quota") or 0)
        if quota <= 0:
            continue
        pid = p["pipeline_id"]
        pkind = p["pipeline_kind"]
        got_for_p = 0

        if pkind == "compiled_4_of_4":
            pend_m1 = pending_by_pid_role.get((pid, "M1_Anchor"), [])
            pend_m2 = pending_by_pid_role.get((pid, "M2_Scissor"), [])
            if quota == 1:
                role_plan = [("M2_Scissor", 1), ("M1_Anchor", 0)] if len(pend_m2) <= len(pend_m1) else [("M1_Anchor", 1), ("M2_Scissor", 0)]
            else:
                q_m1 = quota // 2
                q_m2 = quota - q_m1
                role_plan = [("M1_Anchor", q_m1), ("M2_Scissor", q_m2)]

            for role_name, r_quota in role_plan:
                if r_quota <= 0:
                    continue
                got_r = 0
                r_bucket = pending_by_pid_role.get((pid, role_name), [])
                for _eid, o_uid, fam, o_org, v_dist in r_bucket:
                    if got_r >= r_quota or got_for_p >= quota:
                        break
                    if o_uid in seen_uids:
                        continue
                    seen_uids.add(o_uid)
                    candidate_nodes.append(((o_uid, fam, o_org, v_dist, 1), pid))
                    got_r += 1
                    got_for_p += 1

                rem_r = max(0, len(r_bucket) - got_r)
                if got_r < r_quota or rem_r < 3:
                    fresh_r = scout_compiled_pipeline_frontier_nodes(
                        conn,
                        pid,
                        max_seeds=max(4, (r_quota - got_r) + 4),
                        role_filter=role_name,
                    )
                    for nd in fresh_r:
                        if got_r >= r_quota or got_for_p >= quota:
                            break
                        if nd[0] in seen_uids:
                            continue
                        seen_uids.add(nd[0])
                        candidate_nodes.append((nd, pid))
                        got_r += 1
                        got_for_p += 1

            # Spillover fill from sibling role if one role had fewer unique candidates than r_quota
            if got_for_p < quota:
                for role_name in ("M2_Scissor", "M1_Anchor"):
                    for _eid, o_uid, fam, o_org, v_dist in pending_by_pid_role.get((pid, role_name), []):
                        if got_for_p >= quota:
                            break
                        if o_uid in seen_uids:
                            continue
                        seen_uids.add(o_uid)
                        candidate_nodes.append(((o_uid, fam, o_org, v_dist, 1), pid))
                        got_for_p += 1
        else:
            # Open Puzzle: round-robin evenly across all unlocked Missing M1..M4 slots
            p_roles = puzzle_roles_by_pid.get(pid, [])
            idx_map = {rk: 0 for rk in p_roles}
            made_progress = True
            while got_for_p < quota and made_progress and p_roles:
                made_progress = False
                for rk in p_roles:
                    if got_for_p >= quota:
                        break
                    bkt = pending_by_pid_role.get((pid, rk), [])
                    while idx_map[rk] < len(bkt):
                        _eid, o_uid, fam, o_org, v_dist = bkt[idx_map[rk]]
                        idx_map[rk] += 1
                        if o_uid not in seen_uids:
                            seen_uids.add(o_uid)
                            candidate_nodes.append(((o_uid, fam, o_org, v_dist, 1), pid))
                            got_for_p += 1
                            made_progress = True
                            break

            total_pz_pend = sum(len(pending_by_pid_role.get((pid, rk), [])) for rk in p_roles)
            if (got_for_p < quota or (total_pz_pend - got_for_p) < 3) and open_puzzle_scouter is not None:
                fresh = open_puzzle_scouter(conn, max_seeds=max(4, quota - got_for_p + 4), target_puzzle_id=pid)
                for nd in fresh:
                    if got_for_p >= quota:
                        break
                    if nd[0] in seen_uids:
                        continue
                    seen_uids.add(nd[0])
                    candidate_nodes.append((nd, pid))
                    got_for_p += 1

    claimed_nodes: list[tuple] = []
    if candidate_nodes:
        req_uids = [item[0][0] for item in candidate_nodes]
        req_pids = [item[1] for item in candidate_nodes]
        with conn.cursor() as cur:
            cur.execute("SET LOCAL synchronous_commit = off;")
            cur.execute(
                """
                INSERT INTO swarm_node_leases (orphan_id, node_id, pipeline_id, leased_at)
                SELECT u.uid, %s, u.pid, NOW()
                FROM unnest(%s::text[], %s::text[]) AS u(uid, pid)
                ON CONFLICT (orphan_id) DO NOTHING
                RETURNING orphan_id;
                """,
                (node_id, req_uids, req_pids),
            )
            won_uids = {r[0] for r in cur.fetchall()}
            if won_uids:
                cur.execute(
                    """
                    UPDATE orphan_discoveries
                    SET status = 'Exploring'
                    WHERE orphan_id = ANY(%s)
                      AND status = 'Pending'
                      AND (family_name LIKE 'Pipeline Scout (%%' OR family_name LIKE 'Puzzle Retro-Feed (%%');
                    """,
                    (list(won_uids),),
                )
        if not conn.autocommit:
            conn.commit()

        for nd_tuple, _pid in candidate_nodes:
            if nd_tuple[0] in won_uids:
                claimed_nodes.append(nd_tuple)
                active_claimed_count += 1

    # Guided Fallback Allocation (0..30% user cap — NEVER random baits)
    fb_quota = int(pol.get("fallback_wave_quota") or 0)
    if fb_quota > 0 and len(claimed_nodes) < steps_per_wave:
        want_fb = min(fb_quota, steps_per_wave - len(claimed_nodes))
        if dense_frontier_claimer is not None:
            fb_more = dense_frontier_claimer(conn, target_nodes=want_fb, node_id=node_id)
            for nd in fb_more:
                if nd[0] not in seen_uids and len(claimed_nodes) < steps_per_wave:
                    seen_uids.add(nd[0])
                    claimed_nodes.append(nd)
        if len(claimed_nodes) < active_claimed_count + want_fb:
            rem_fb = (active_claimed_count + want_fb) - len(claimed_nodes)
            guided_seeds = seed_guided_substrate_fallback_nodes(
                conn,
                target_nodes=rem_fb,
                max_out_degree=max_out_degree,
            )
            if guided_seeds:
                g_uids = [nd[0] for nd in guided_seeds if nd[0] not in seen_uids]
                if g_uids:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO swarm_node_leases (orphan_id, node_id, pipeline_id, leased_at)
                            SELECT u, %s, 'fallback', NOW()
                            FROM unnest(%s::text[]) AS u
                            ON CONFLICT (orphan_id) DO NOTHING
                            RETURNING orphan_id;
                            """,
                            (node_id, g_uids),
                        )
                        won_fb = {r[0] for r in cur.fetchall()}
                    if not conn.autocommit:
                        conn.commit()
                    for nd in guided_seeds:
                        if nd[0] in won_fb:
                            seen_uids.add(nd[0])
                            claimed_nodes.append(nd)

    # If active pipelines produced 0 nodes (e.g. all paused or exhausted), enforce Eco Worker Cap!
    if active_claimed_count == 0 and not pinned_list:
        pol["effective_worker_cap"] = int(pol.get("fallback_max_workers") or 4) if len(claimed_nodes) > 0 else 0

    return claimed_nodes, pol


def release_node_lease(cur, orphan_id: str) -> None:
    """Releases a single protein lease from `swarm_node_leases` once explored or rolled back."""
    cur.execute("DELETE FROM swarm_node_leases WHERE orphan_id = %s;", (orphan_id,))


def recover_stale_node_leases(
    conn: psycopg.Connection,
    node_id: str,
    stale_seconds: int = 180,
) -> int:
    """
    Multi-node safe lease recovery: ONLY resets `Exploring -> Pending` for leases
    owned by `node_id` (on restart) OR stale leases older than `stale_seconds` from
    crashed nodes — never touching active `Exploring` items of live sibling nodes!
    """
    ensure_swarm_policy_tables(conn)
    with conn.cursor() as cur:
        cur.execute(
            """
            DELETE FROM swarm_node_leases
            WHERE node_id = %s
               OR leased_at < NOW() - (%s || ' seconds')::interval
            RETURNING orphan_id;
            """,
            (node_id, int(stale_seconds)),
        )
        expired_uids = [r[0] for r in cur.fetchall()]
        recovered = 0
        if expired_uids:
            cur.execute(
                """
                UPDATE orphan_discoveries
                SET status = 'Pending'
                WHERE orphan_id = ANY(%s)
                  AND status = 'Exploring';
                """,
                (expired_uids,),
            )
            recovered = cur.rowcount
    if not conn.autocommit:
        conn.commit()
    return recovered


def lease_disjoint_cursor_window(
    cur,
    column_name: str,
    stride: int = 120,
    min_floor: int = 0,
) -> tuple[int, int]:
    """
    Atomically leases a disjoint ID range `[win_start, win_end)` on `swarm_checkpoint`
    (`last_3d_backfill_id` or `last_tpp_backfill_id`) so multiple 3D or TPP specialist
    nodes process non-overlapping slices in parallel.
    """
    if column_name not in ("last_3d_backfill_id", "last_tpp_backfill_id"):
        raise ValueError(f"Unsupported cursor column: {column_name}")
    step = max(1, int(stride))
    cur.execute(
        f"""
        UPDATE swarm_checkpoint
        SET {column_name} = GREATEST(COALESCE({column_name}, 1), %s) + %s,
            updated_at = NOW()
        WHERE id = 1
        RETURNING {column_name} - %s AS win_start, {column_name} AS win_end;
        """,
        (int(min_floor), step, step),
    )
    row = cur.fetchone()
    if not row:
        return int(min_floor), int(min_floor) + step
    return int(row[0]), int(row[1])


def register_or_heartbeat_research_node(
    conn: psycopg.Connection,
    node_id: str,
    hostname: str,
    pid: int,
    role_aspect: str = "all_aspects",
    assigned_pipelines: list[str] | None = None,
    max_workers: int = 24,
    current_workers: int = 0,
    current_mode: str = "BOOTING",
    delta_waves: int = 0,
    delta_edges: int = 0,
    edges_per_sec: float = 0.0,
    delta_pockets: int = 0,
    delta_tpp: int = 0,
    is_boot: bool = False,
    override_existing_config: bool = False,
) -> dict[str, Any]:
    """
    Registers a research node on boot or records a wave heartbeat, returning the
    authoritative `(role_aspect, assigned_pipelines, max_workers, desired_state)`
    from `swarm_research_nodes` so live `/telemetry` edits hot-reconfigure the node!
    """
    ensure_swarm_policy_tables(conn)
    clean_aspect = role_aspect if role_aspect in VALID_NODE_ASPECTS else "all_aspects"
    clean_pipes = [p.strip() for p in (assigned_pipelines or []) if p and p.strip()]
    clean_max_w = max(4, min(32, int(max_workers or 24)))

    with conn.cursor() as cur:
        if is_boot:
            if override_existing_config:
                cur.execute(
                    """
                    INSERT INTO swarm_research_nodes (
                        node_id, hostname, pid, role_aspect, assigned_pipelines, max_workers,
                        desired_state, current_workers, current_mode, started_at, last_heartbeat_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 'running', %s, %s, NOW(), NOW())
                    ON CONFLICT (node_id) DO UPDATE
                    SET hostname = EXCLUDED.hostname,
                        pid = EXCLUDED.pid,
                        role_aspect = EXCLUDED.role_aspect,
                        assigned_pipelines = EXCLUDED.assigned_pipelines,
                        max_workers = EXCLUDED.max_workers,
                        current_workers = EXCLUDED.current_workers,
                        current_mode = EXCLUDED.current_mode,
                        started_at = NOW(),
                        last_heartbeat_at = NOW();
                    """,
                    (node_id, hostname, pid, clean_aspect, clean_pipes, clean_max_w, current_workers, current_mode),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO swarm_research_nodes (
                        node_id, hostname, pid, role_aspect, assigned_pipelines, max_workers,
                        desired_state, current_workers, current_mode, started_at, last_heartbeat_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 'running', %s, %s, NOW(), NOW())
                    ON CONFLICT (node_id) DO UPDATE
                    SET hostname = EXCLUDED.hostname,
                        pid = EXCLUDED.pid,
                        current_workers = EXCLUDED.current_workers,
                        current_mode = EXCLUDED.current_mode,
                        started_at = NOW(),
                        last_heartbeat_at = NOW();
                    """,
                    (node_id, hostname, pid, clean_aspect, clean_pipes, clean_max_w, current_workers, current_mode),
                )
        else:
            cur.execute(
                """
                UPDATE swarm_research_nodes
                SET hostname = %s,
                    pid = %s,
                    current_workers = %s,
                    current_mode = %s,
                    waves_completed = waves_completed + %s,
                    edges_discovered = edges_discovered + %s,
                    edges_per_sec = %s,
                    pockets_indexed = pockets_indexed + %s,
                    tpp_mapped = tpp_mapped + %s,
                    last_heartbeat_at = NOW()
                WHERE node_id = %s;
                """,
                (
                    hostname,
                    pid,
                    int(current_workers),
                    str(current_mode),
                    int(delta_waves),
                    int(delta_edges),
                    float(edges_per_sec),
                    int(delta_pockets),
                    int(delta_tpp),
                    node_id,
                ),
            )

        cur.execute(
            """
            SELECT role_aspect, assigned_pipelines, max_workers, desired_state
            FROM swarm_research_nodes
            WHERE node_id = %s;
            """,
            (node_id,),
        )
        row = cur.fetchone()
    if not conn.autocommit:
        conn.commit()
    if not row:
        return {
            "node_id": node_id,
            "role_aspect": clean_aspect,
            "assigned_pipelines": clean_pipes,
            "max_workers": clean_max_w,
            "desired_state": "running",
        }
    return {
        "node_id": node_id,
        "role_aspect": row[0] if row[0] in VALID_NODE_ASPECTS else "all_aspects",
        "assigned_pipelines": list(row[1] or []),
        "max_workers": int(row[2] or 24),
        "desired_state": str(row[3] or "running"),
    }


def get_research_fleet_state(conn: psycopg.Connection) -> dict[str, Any]:
    """
    Returns live status of all registered research nodes (`online` if heartbeat <= 45s),
    total cluster workers, aggregate edges/s, and PostgreSQL connection headroom.
    """
    ensure_swarm_policy_tables(conn)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                current_setting('max_connections')::int AS max_conns,
                (SELECT COUNT(*) FROM pg_stat_activity WHERE datname = current_database())::int AS used_conns;
            """
        )
        max_conns, used_conns = cur.fetchone()
        cur.execute(
            """
            SELECT
                node_id,
                hostname,
                pid,
                role_aspect,
                assigned_pipelines,
                max_workers,
                desired_state,
                current_workers,
                current_mode,
                waves_completed,
                edges_discovered,
                ROUND(edges_per_sec::numeric, 1)::float8,
                pockets_indexed,
                tpp_mapped,
                EXTRACT(EPOCH FROM (NOW() - last_heartbeat_at))::int AS age_sec,
                last_heartbeat_at
            FROM swarm_research_nodes
            ORDER BY
                (EXTRACT(EPOCH FROM (NOW() - last_heartbeat_at)) <= 45) DESC,
                node_id ASC;
            """
        )
        rows = cur.fetchall()
        cur.execute("SELECT COUNT(*) FROM swarm_node_leases;")
        active_leases = int(cur.fetchone()[0] or 0)

    nodes = []
    online_count = 0
    total_cluster_workers = 0
    total_cluster_eps = 0.0
    for r in rows:
        age_s = max(0, int(r[14] or 0))
        is_online = age_s <= 45
        aspect_key = r[3] if r[3] in VALID_NODE_ASPECTS else "all_aspects"
        cur_w = int(r[7] or 0) if is_online and r[6] != "paused" else 0
        eps = float(r[11] or 0.0) if is_online and r[6] != "paused" else 0.0
        if is_online:
            online_count += 1
            total_cluster_workers += cur_w
            total_cluster_eps += eps
        nodes.append(
            {
                "node_id": r[0],
                "hostname": r[1],
                "pid": r[2],
                "role_aspect": aspect_key,
                "aspect_label": VALID_NODE_ASPECTS[aspect_key]["label"],
                "aspect_short": VALID_NODE_ASPECTS[aspect_key]["short"],
                "assigned_pipelines": list(r[4] or []),
                "max_workers": int(r[5] or 24),
                "desired_state": r[6] or "running",
                "current_workers": cur_w,
                "current_mode": r[8] if is_online else "OFFLINE",
                "waves_completed": int(r[9] or 0),
                "edges_discovered": int(r[10] or 0),
                "edges_per_sec": round(eps, 1),
                "pockets_indexed": int(r[12] or 0),
                "tpp_mapped": int(r[13] or 0),
                "heartbeat_age_sec": age_s,
                "is_online": is_online,
                "last_heartbeat_at": r[15].isoformat() if r[15] else None,
            }
        )

    return {
        "online_nodes": online_count,
        "total_registered_nodes": len(nodes),
        "total_cluster_workers": total_cluster_workers,
        "total_cluster_edges_per_sec": round(total_cluster_eps, 1),
        "active_leases": active_leases,
        "pg_max_connections": int(max_conns),
        "pg_used_connections": int(used_conns),
        "pg_free_connections": max(0, int(max_conns) - int(used_conns)),
        "aspects_catalog": VALID_NODE_ASPECTS,
        "nodes": nodes,
    }


def update_research_node_config(conn: psycopg.Connection, payload: dict[str, Any]) -> dict[str, Any]:
    """
    Mutates a research node's live configuration (`role_aspect`, `assigned_pipelines`,
    `max_workers`, `desired_state`, or `remove_offline`) from `/telemetry`.
    """
    ensure_swarm_policy_tables(conn)
    action = str(payload.get("action") or "update_node").strip().lower()
    nid = str(payload.get("node_id") or "").strip()

    with conn.cursor() as cur:
        if action == "prune_offline":
            cur.execute(
                "DELETE FROM swarm_research_nodes WHERE last_heartbeat_at < NOW() - INTERVAL '60 seconds';"
            )
        elif action == "delete_node" and nid:
            cur.execute("DELETE FROM swarm_research_nodes WHERE node_id = %s;", (nid,))
            cur.execute("DELETE FROM swarm_node_leases WHERE node_id = %s;", (nid,))
        elif nid:
            if "role_aspect" in payload:
                asp = str(payload["role_aspect"])
                if asp in VALID_NODE_ASPECTS:
                    cur.execute(
                        "UPDATE swarm_research_nodes SET role_aspect = %s WHERE node_id = %s;",
                        (asp, nid),
                    )
            if "assigned_pipelines" in payload:
                raw_ap = payload["assigned_pipelines"]
                if isinstance(raw_ap, str):
                    ap_list = [x.strip() for x in raw_ap.split(",") if x.strip()]
                elif isinstance(raw_ap, list):
                    ap_list = [str(x).strip() for x in raw_ap if str(x).strip()]
                else:
                    ap_list = []
                cur.execute(
                    "UPDATE swarm_research_nodes SET assigned_pipelines = %s WHERE node_id = %s;",
                    (ap_list, nid),
                )
            if "max_workers" in payload:
                mw = max(4, min(32, int(payload["max_workers"])))
                cur.execute(
                    "UPDATE swarm_research_nodes SET max_workers = %s WHERE node_id = %s;",
                    (mw, nid),
                )
            if "desired_state" in payload:
                ds = "paused" if str(payload["desired_state"]).lower() == "paused" else "running"
                cur.execute(
                    "UPDATE swarm_research_nodes SET desired_state = %s WHERE node_id = %s;",
                    (ds, nid),
                )
    if not conn.autocommit:
        conn.commit()
    return get_research_fleet_state(conn)

