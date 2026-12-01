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

COMPILED_PIPELINE_DEFAULTS: list[tuple[str, str, int]] = [
    (
        "kaist-colorectal-cancer-reversion",
        "KAIST BENEIN Colorectal Cancer Reversion (MYB + HDAC2 + FOXA2 → Enterocyte)",
        85,
    ),
    (
        "ptfe-to-bioceramic",
        "PTFE / PFAS -> Fluorapatite Bioceramic (37°C, pH 7.4)",
        75,
    ),
    (
        "plastics-upcycling",
        "PET & Ester-Urethane -> PCA / Bio-Monomer Sink (68°C, pH 8.0)",
        65,
    ),
    (
        "soda-lake-acetyl-chitin-upcycling",
        "Soda-Lake Crustacean Chitin -> GlcNAc Biopolymer via DUF5816 GNAT",
        60,
    ),
    (
        "smorf-hla-immunopeptidomics",
        "Dark-Proteome smORF -> HLA-I Surface Antigen Presentation",
        55,
    ),
    (
        "cyanide-mine-tailings",
        "Alkaline Gold-Mine Cyanide & Sulfide Tailings -> MBL-Rhodanese Detox",
        50,
    ),
    (
        "desalination-brine-upcycling",
        "Desalination Brine & Whey -> Soda-Lake GalE/Glf Rare Sugars",
        50,
    ),
    (
        "biochar-water-remediation",
        "Self-Regenerating Agro-Waste Biochar -> Micropollutant Mineralization",
        45,
    ),
    (
        "habanero-spicy-fuel",
        "Habanero Capsicum GGPPS -> Drop-In Bio-Aviation Jet Fuel",
        40,
    ),
    (
        "sugarcane-bagasse",
        "Sugarcane Bagasse -> 2,5-FDCA Bioplastic Monomer",
        35,
    ),
    (
        "corn-stover-bran",
        "Corn Stover Diferulate Bridges -> Bio-Vanillin",
        35,
    ),
]

COMPILED_PIPELINE_IDS = {row[0] for row in COMPILED_PIPELINE_DEFAULTS}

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

        # Seed Compiled 4/4 Pipelines
        cur.executemany(
            """
            INSERT INTO swarm_pipeline_policies (pipeline_id, title, pipeline_kind, weight)
            VALUES (%s, %s, 'compiled_4_of_4', %s)
            ON CONFLICT (pipeline_id) DO NOTHING;
            """,
            COMPILED_PIPELINE_DEFAULTS,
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
                if pz_id in COMPILED_PIPELINE_IDS:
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
                        LIMIT 500
                    )
                    UNION ALL
                    (
                        SELECT family_name, 'Pending'::text AS st
                        FROM orphan_discoveries
                        WHERE status = 'Pending' AND family_name LIKE 'Puzzle Retro-Feed (%'
                        ORDER BY orphan_discoveries.vector_distance ASC, orphan_discoveries.id ASC
                        LIMIT 500
                    )
                    UNION ALL
                    (
                        SELECT family_name, 'Exploring'::text AS st
                        FROM orphan_discoveries
                        WHERE status = 'Exploring'
                          AND (family_name LIKE 'Pipeline Scout (%' OR family_name LIKE 'Puzzle Retro-Feed (%')
                        LIMIT 200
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
        live_grad = max(int(grad_cnt or 0), atlas_live_counts.get(pid, 0))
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
                "watch_url": f"/?pipeline={pid}" if pid in COMPILED_PIPELINE_IDS else f"/discovery?limit=puzzle-pending&puzzle={pid}",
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
                for pid, _t, def_w in COMPILED_PIPELINE_DEFAULTS:
                    cur.execute(
                        "UPDATE swarm_pipeline_policies SET weight = %s, is_paused = FALSE, updated_at = NOW() WHERE pipeline_id = %s;",
                        (def_w, pid),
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
) -> list[tuple]:
    """
    Zero-Random Pipeline Scouter for Compiled 4/4 Pipelines (e.g. `kaist-colorectal-cancer-reversion`,
    `ptfe-to-bioceramic`, `plastics-upcycling`):
      1. Selects locked/top M1_Anchor and M2_Scissor hub proteins for `pipeline_id` from
         `bio_domain_atlas` (and `bio_puzzle_slots` if present).
      2. Queries 1280-D HNSW nearest neighbors (`p2.embedding <=> hub.embedding`) that are NOT yet
         in `bio_domain_atlas` for `(pipeline_id, module_role)`.
      3. Enqueues them into `orphan_discoveries` with `status = 'Pending'` and
         `family_name = 'Pipeline Scout (<pipeline_id> · <M1_Anchor|M2_Scissor>)'` so they
         appear immediately as live `⏳ Pending` / `⚡ Exploring` rows & columns on
         `http://localhost:8090/?pipeline=<pipeline_id>`.
    """
    if max_seeds <= 0:
        return []
    per_role = max(2, (max_seeds + 1) // 2)
    with conn.cursor() as cur:
        try:
            cur.execute("SET LOCAL prism.nprobe = 10;")
            cur.execute("SET LOCAL hnsw.ef_search = 96;")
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
                        WHERE a.pipeline_family = %s
                          AND a.module_role = 'M1_Anchor'
                          AND p.embedding IS NOT NULL
                        ORDER BY
                            (a.uniprot_id IN ('Q9Y261', 'P10242', 'P35222', 'Q13485')) DESC,
                            a.shannon_entropy DESC
                        LIMIT 3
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
                        WHERE s.pipeline_family = %s
                          AND s.module_role = 'M2_Scissor'
                          AND p.embedding IS NOT NULL
                        ORDER BY
                            (s.uniprot_id IN ('Q92769', 'P70288', 'P56519', 'P80042')) DESC,
                            s.shannon_entropy DESC
                        LIMIT 3
                    )
                ),
                hnsw_scout AS (
                    SELECT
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
                            LIMIT 64
                        ) h
                        WHERE length(h.sequence) BETWEEN 55 AND 900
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
                                AND od.status = 'Explored'
                          )
                        ORDER BY
                            (rh.mod_role = 'M2_Scissor' AND length(h.sequence) BETWEEN 160 AND 680) DESC,
                            h.dist ASC
                        LIMIT %s
                    ) nb ON TRUE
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
                        ROUND(GREATEST(0.65, 1.0 - hs.vec_dist)::numeric, 4)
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
                (pipeline_id, pipeline_id, pipeline_id, pipeline_id, per_role),
            )
            rows = cur.fetchall()
            cur.execute(
                "UPDATE swarm_pipeline_policies SET last_scouted_at = NOW() WHERE pipeline_id = %s;",
                (pipeline_id,),
            )
            if not conn.autocommit:
                conn.commit()
            return rows[:max_seeds]
        except Exception:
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
                    WHERE ws.vdist <= 0.65
                      AND length(p.sequence) BETWEEN 55 AND 900
                    ORDER BY ws.uid, ws.fam, ws.vdist ASC
                ),
                filtered AS (
                    SELECT rc.*
                    FROM ready_candidates rc
                    WHERE rc.pid <> ''
                      AND rc.mod_role IN ('M1_Anchor', 'M2_Scissor')
                      AND (rc.mod_role <> 'M2_Scissor' OR rc.mw_kda BETWEEN 16.0 AND 75.0)
                      AND NOT EXISTS (
                          SELECT 1 FROM bio_domain_atlas ex
                          WHERE ex.pipeline_family = rc.pid
                            AND ex.module_role = rc.mod_role
                            AND ex.uniprot_id = rc.uid
                      )
                    ORDER BY rc.vector_distance ASC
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
                (scout_uids, scout_fams, scout_orgs, scout_dists, max_per_wave),
            )
            grad_rows = cur.fetchall()
            tot_grad = 0
            for pfam, cnt in grad_rows:
                c_int = int(cnt or 0)
                tot_grad += c_int
                cur.execute(
                    """
                    UPDATE swarm_pipeline_policies
                    SET graduated_count = graduated_count + %s,
                        updated_at = NOW()
                    WHERE pipeline_id = %s;
                    """,
                    (c_int, pfam),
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
) -> tuple[list[tuple], dict[str, Any]]:
    """
    Executes the 3-Tier Zero-Random Wave Allocator:
      1. Reads user weights, pause/hide flags, solo focus, and fallback settings.
      2. If all pipelines are paused & fallback_share_pct == 0 (`effective_worker_cap == 0`),
         returns `([], policy)` immediately so the Governor idles at 0W.
      3. Claims existing `Pending` nodes per active pipeline up to `wave_quota`, and if
         any active pipeline needs more nodes, scouts fresh HNSW neighbors (leaving a +4
         `Pending` buffer so `/?pipeline=...` always shows live `⏳ Pending` + `⚡ Exploring`
         matrix expansions!).
      4. Fills `fallback_wave_quota` strictly via closest HNSW frontier or Guided Substrate /
         M-CSA Fallback — NEVER random or alphabetical `uniprot_id` sweeps.
    """
    pol = get_swarm_policy_state(conn, total_wave_steps=steps_per_wave, include_frontier_counts=False)
    if pol.get("effective_worker_cap") == 0:
        return [], pol

    claimed_nodes: list[tuple] = []
    seen_uids: set[str] = set()
    active_claimed_count = 0

    # Batch-fetch currently Pending pipeline/puzzle edges in one sub-millisecond index scan
    pending_by_pid: dict[str, list[tuple]] = {}
    with conn.cursor() as cur:
        cur.execute("SET LOCAL synchronous_commit = off;")
        cur.execute(
            """
            (
                SELECT id, orphan_id, family_name, COALESCE(orphan_organism, 'Extremophile sp.'), vector_distance
                FROM orphan_discoveries
                WHERE status = 'Pending' AND family_name LIKE 'Pipeline Scout (%'
                ORDER BY orphan_discoveries.vector_distance ASC, orphan_discoveries.id ASC
                LIMIT 240
            )
            UNION ALL
            (
                SELECT id, orphan_id, family_name, COALESCE(orphan_organism, 'Archaea sp.'), vector_distance
                FROM orphan_discoveries
                WHERE status = 'Pending' AND family_name LIKE 'Puzzle Retro-Feed (%'
                ORDER BY orphan_discoveries.vector_distance ASC, orphan_discoveries.id ASC
                LIMIT 240
            );
            """
        )
        for edge_id, o_uid, fam, o_org, v_dist in cur.fetchall():
            if fam.startswith("Pipeline Scout ("):
                pid_key = fam.split("Pipeline Scout (", 1)[1].split(" ·", 1)[0].strip()
            elif fam.startswith("Puzzle Retro-Feed ("):
                pid_key = fam.split("Puzzle Retro-Feed (", 1)[1].split(" ·", 1)[0].split(")", 1)[0].strip()
            else:
                continue
            pending_by_pid.setdefault(pid_key, []).append((int(edge_id), o_uid, fam, o_org, float(v_dist)))

    exploring_uids_to_mark: list[str] = []
    for p in pol["pipelines"]:
        quota = int(p.get("wave_quota") or 0)
        if quota <= 0:
            continue
        pid = p["pipeline_id"]
        pkind = p["pipeline_kind"]
        got_for_p = 0

        for _eid, o_uid, fam, o_org, v_dist in pending_by_pid.get(pid, []):
            if got_for_p >= quota:
                break
            if o_uid in seen_uids:
                continue
            seen_uids.add(o_uid)
            claimed_nodes.append((o_uid, fam, o_org, v_dist, 1))
            exploring_uids_to_mark.append(o_uid)
            got_for_p += 1
            active_claimed_count += 1

        # Keep a +4 Pending surplus queued for active pipelines so /?pipeline=... displays live Pending cells
        pending_remaining = max(0, len(pending_by_pid.get(pid, [])) - got_for_p)
        if got_for_p < quota or pending_remaining < 3:
            need_claim = max(0, quota - got_for_p)
            scout_target = need_claim + 4
            if pkind == "compiled_4_of_4":
                fresh = scout_compiled_pipeline_frontier_nodes(conn, pid, max_seeds=scout_target)
            elif open_puzzle_scouter is not None:
                fresh = open_puzzle_scouter(conn, max_seeds=scout_target, target_puzzle_id=pid)
            else:
                fresh = []

            for nd in fresh:
                if got_for_p >= quota:
                    # Leave remaining scouted nodes as status='Pending' for matrix preview & next wave!
                    break
                o_uid = nd[0]
                if o_uid in seen_uids:
                    continue
                seen_uids.add(o_uid)
                claimed_nodes.append(nd)
                exploring_uids_to_mark.append(o_uid)
                got_for_p += 1
                active_claimed_count += 1

    if exploring_uids_to_mark:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL synchronous_commit = off;")
            cur.execute(
                """
                UPDATE orphan_discoveries
                SET status = 'Exploring'
                WHERE orphan_id = ANY(%s)
                  AND status = 'Pending'
                  AND (family_name LIKE 'Pipeline Scout (%%' OR family_name LIKE 'Puzzle Retro-Feed (%%');
                """,
                (exploring_uids_to_mark,),
            )
        if not conn.autocommit:
            conn.commit()

    # Guided Fallback Allocation (0..30% user cap — NEVER random baits)
    fb_quota = int(pol.get("fallback_wave_quota") or 0)
    if fb_quota > 0 and len(claimed_nodes) < steps_per_wave:
        want_fb = min(fb_quota, steps_per_wave - len(claimed_nodes))
        if dense_frontier_claimer is not None:
            fb_more = dense_frontier_claimer(conn, target_nodes=want_fb)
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
            for nd in guided_seeds:
                if nd[0] not in seen_uids:
                    seen_uids.add(nd[0])
                    claimed_nodes.append(nd)

    # If active pipelines produced 0 nodes (e.g. all paused or exhausted), enforce Eco Worker Cap!
    if active_claimed_count == 0:
        pol["effective_worker_cap"] = int(pol.get("fallback_max_workers") or 4) if len(claimed_nodes) > 0 else 0

    return claimed_nodes, pol

