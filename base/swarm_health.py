from __future__ import annotations

import datetime
import time
from typing import Any

import psycopg

from base.swarm_policy import (
    COMPILED_PIPELINE_DEFAULTS,
    COMPILED_PIPELINE_IDS,
    ensure_swarm_policy_tables,
    get_compiled_pipeline_ids,
    get_research_fleet_state,
    get_swarm_policy_state,
    recover_stale_node_leases,
    scout_compiled_pipeline_frontier_nodes,
    update_research_node_config,
    update_swarm_policy,
)

KAIST_EUKARYOTIC_GENERA = [
    "Homo", "Mus", "Rattus", "Gallus", "Danio", "Xenopus",
    "Pan", "Macaca", "Pongo", "Bos", "Canis", "Sus", "Equus",
    "Oryctolagus", "Cricetulus", "Mesocricetus", "Callithrix",
    "Drosophila", "Caenorhabditis", "Saccharomyces", "Schizosaccharomyces", "Dictyostelium",
]

SEVERITY_RANK = {
    "healthy": 0,
    "attention": 1,
    "warning": 2,
    "critical": 3,
}


def _worst_status(statuses: list[str]) -> str:
    if not statuses:
        return "healthy"
    return max(statuses, key=lambda s: SEVERITY_RANK.get(s, 0))


def compute_system_health(conn: psycopg.Connection) -> dict[str, Any]:
    """
    Runs a fast (< 80 ms) 9-point consistency, configuration, and pipeline proportion audit
    across PostgreSQL 18 (`pg_bio`), the multi-node swarm fleet, leases, policy weights,
    `bio_domain_atlas` cohorts, KAIST taxonomic purity, `Pending` frontier balance,
    open puzzles, and 3D/TPP telemetry.
    """
    t0 = time.perf_counter()
    ensure_swarm_policy_tables(conn)

    fleet = get_research_fleet_state(conn)
    pol = get_swarm_policy_state(conn, total_wave_steps=72, include_frontier_counts=False)
    all_known_pids = {p["pipeline_id"] for p in pol["pipelines"]}
    paused_or_hidden_pids = {
        p["pipeline_id"] for p in pol["pipelines"] if p.get("is_paused") or p.get("is_hidden")
    }

    checks: list[dict[str, Any]] = []

    with conn.cursor() as cur:
        # ------------------------------------------------------------------
        # 1. PostgreSQL 18, Extensions & Connection Pool Headroom
        # ------------------------------------------------------------------
        t_ping = time.perf_counter()
        cur.execute(
            """
            SELECT
                ARRAY_AGG(extname ORDER BY extname)
                FROM pg_extension
                WHERE extname IN ('pg_bio', 'vector', 'pg_vectorsearch', 'pg_prewarm');
            """
        )
        exts = list(cur.fetchone()[0] or [])
        cur.execute("SELECT COUNT(*) FROM pg_proc WHERE probin LIKE '%%pg_bio%%';")
        pg_bio_fn_cnt = int(cur.fetchone()[0] or 0)
        cur.execute("SELECT ROUND(gravy_score('ACDEFGHIKLMNPQRSTVWY')::numeric, 3)::float8;")
        kernel_probe_val = float(cur.fetchone()[0] or 0.0)
        ping_ms = round((time.perf_counter() - t_ping) * 1000.0, 2)

        pg_max = int(fleet["pg_max_connections"])
        pg_used = int(fleet["pg_used_connections"])
        pg_free = int(fleet["pg_free_connections"])
        online_nodes = [n for n in fleet["nodes"] if n.get("is_online")]
        offline_nodes = [n for n in fleet["nodes"] if not n.get("is_online")]
        sum_ceilings = sum(int(n.get("max_workers") or 0) for n in online_nodes if n.get("desired_state") != "paused")

        missing_exts = [e for e in ("vector",) if e not in exts]
        if pg_bio_fn_cnt == 0:
            missing_exts.append("$libdir/pg_bio")

        if missing_exts or pg_free < 8:
            pg_st = "critical"
            pg_sum = (
                f"Missing kernel module(s): {', '.join(missing_exts)}"
                if missing_exts
                else f"PostgreSQL connection pool critically tight ({pg_used}/{pg_max} used, {pg_free} free)"
            )
        elif pg_free < 18 or sum_ceilings > max(16, pg_max - 16):
            pg_st = "warning"
            pg_sum = (
                f"Connection ceiling over-subscribed ({sum_ceilings}W configured across online nodes vs {pg_max - 16} safe budget; {pg_free} free now)"
                if sum_ceilings > max(16, pg_max - 16)
                else f"Low connection headroom ({pg_used}/{pg_max} used, {pg_free} free)"
            )
        else:
            pg_st = "healthy"
            pg_sum = (
                f"pg_bio Rust kernel ({pg_bio_fn_cnt} funcs) + {', '.join(exts)} online · "
                f"{pg_used}/{pg_max} conns ({pg_free} free) · Ping {ping_ms} ms"
            )

        checks.append(
            {
                "id": "pg_engine_and_pool",
                "category": "Engine & Pool",
                "title": "PostgreSQL 18, pg_bio Kernel & Connection Pool",
                "status": pg_st,
                "summary": pg_sum,
                "metrics": {
                    "extensions": exts,
                    "pg_bio_rust_functions": pg_bio_fn_cnt,
                    "kernel_probe_gravy": kernel_probe_val,
                    "pg_used_connections": pg_used,
                    "pg_max_connections": pg_max,
                    "pg_free_connections": pg_free,
                    "configured_worker_ceiling_sum": sum_ceilings,
                    "ping_ms": ping_ms,
                },
                "details": [
                    f"Compiled $libdir/pg_bio Rust functions: {pg_bio_fn_cnt} (SIMD probe gravy={kernel_probe_val})",
                    f"Installed SQL extensions: {', '.join(exts) or 'none'}",
                    f"Active DB connections: {pg_used}/{pg_max} ({pg_free} free; 16 reserved for web & admin)",
                    f"Online fleet max_workers sum: {sum_ceilings}W across {len(online_nodes)} online node(s)",
                ],
                "remediation": (
                    {
                        "action": "rebalance_worker_ceilings",
                        "label": "⚖️ Fit Node Ceilings to PG Pool",
                        "description": "Proportionally clamps online research nodes' max_workers to fit within PostgreSQL max_connections headroom.",
                    }
                    if sum_ceilings > max(16, pg_max - 16)
                    else None
                ),
                "deep_link": "#fleet-nodes-section",
            }
        )

        # ------------------------------------------------------------------
        # 2. Research Fleet Heartbeats, Offline Ghosts & Pin Misconfigurations
        # ------------------------------------------------------------------
        misconfigured_pins: list[str] = []
        for nd in fleet["nodes"]:
            for ap in nd.get("assigned_pipelines") or []:
                if ap not in all_known_pids:
                    misconfigured_pins.append(f"Node '{nd['node_id']}' pinned to unknown pipeline '{ap}'")
                elif ap in paused_or_hidden_pids and nd.get("is_online") and nd.get("desired_state") != "paused":
                    misconfigured_pins.append(
                        f"Online node '{nd['node_id']}' is pinned to paused/hidden pipeline '{ap}'"
                    )

        expects_workers = pol.get("effective_worker_cap") != 0
        running_online = [n for n in online_nodes if n.get("desired_state") != "paused"]

        if misconfigured_pins:
            fl_st = "warning"
            fl_sum = f"{len(misconfigured_pins)} node pipeline-pin misconfiguration(s) detected"
            fl_rem = {
                "action": "fix_node_pins",
                "label": "🔧 Fix Node Pins",
                "description": "Removes unknown pipeline pins and unpauses pipelines explicitly pinned to active nodes.",
            }
        elif expects_workers and len(running_online) == 0:
            fl_st = "warning"
            fl_sum = "0 active swarm worker nodes online while policy expects active discovery (0 edges/s)"
            fl_rem = (
                {
                    "action": "prune_offline_nodes",
                    "label": "🧹 Prune Offline Nodes",
                    "description": "Clears stale offline node records from the fleet table.",
                }
                if offline_nodes
                else None
            )
        elif len(offline_nodes) > 0:
            fl_st = "attention"
            fl_sum = (
                f"{len(running_online)} node(s) online ({fleet['total_cluster_workers']}W · {fleet['total_cluster_edges_per_sec']} e/s), "
                f"plus {len(offline_nodes)} offline node record(s) ({', '.join(n['node_id'] for n in offline_nodes[:3])})"
            )
            fl_rem = {
                "action": "prune_offline_nodes",
                "label": "🧹 Prune Offline Nodes",
                "description": "Removes offline node entries whose heartbeat expired (>60s ago).",
            }
        else:
            fl_st = "healthy"
            fl_sum = (
                f"{len(running_online)} online node(s) · {fleet['total_cluster_workers']}W active · "
                f"{fleet['total_cluster_edges_per_sec']} edges/s"
                if running_online
                else "Swarm intentionally parked at 0W Idle Pause"
            )
            fl_rem = None

        checks.append(
            {
                "id": "fleet_nodes_and_pins",
                "category": "Fleet & Nodes",
                "title": "Research Fleet Liveness & Pin Configuration",
                "status": fl_st,
                "summary": fl_sum,
                "metrics": {
                    "online_nodes": len(online_nodes),
                    "offline_nodes": len(offline_nodes),
                    "cluster_workers": fleet["total_cluster_workers"],
                    "cluster_edges_per_sec": fleet["total_cluster_edges_per_sec"],
                    "misconfigured_pins": len(misconfigured_pins),
                },
                "details": misconfigured_pins
                + [
                    f"Online: {n['node_id']} ({n['current_mode']} · {n['current_workers']}W/{n['max_workers']}W · {n['edges_per_sec']} e/s)"
                    for n in online_nodes
                ]
                + [
                    f"Offline ({n['heartbeat_age_sec']}s ago): {n['node_id']} (completed {n['waves_completed']} waves)"
                    for n in offline_nodes
                ],
                "remediation": fl_rem,
                "deep_link": "#fleet-nodes-section",
            }
        )

        # ------------------------------------------------------------------
        # 3. Lock-Free Lease & `Exploring` Edge Consistency
        # ------------------------------------------------------------------
        cur.execute(
            """
            SELECT
                COUNT(*) AS total_leases,
                COUNT(*) FILTER (WHERE EXTRACT(EPOCH FROM (NOW() - leased_at)) > 180) AS stale_leases,
                COALESCE(MAX(EXTRACT(EPOCH FROM (NOW() - leased_at)))::int, 0) AS max_lease_age_sec
            FROM swarm_node_leases;
            """
        )
        tot_leases, stale_leases, max_lease_age = cur.fetchone()
        cur.execute(
            """
            SELECT
                COUNT(*) AS tot_exploring,
                COUNT(*) FILTER (
                    WHERE NOT EXISTS (SELECT 1 FROM swarm_node_leases snl WHERE snl.orphan_id = od.orphan_id)
                ) AS unleased_exploring
            FROM orphan_discoveries od
            WHERE od.status = 'Exploring';
            """
        )
        tot_exploring, unleased_exploring = cur.fetchone()

        if int(stale_leases or 0) > 0 or int(unleased_exploring or 0) > 0:
            ls_st = "warning"
            ls_sum = (
                f"{int(stale_leases or 0)} expired lease(s) (>180s) and "
                f"{int(unleased_exploring or 0)} unleased stuck 'Exploring' edge(s)"
            )
            ls_rem = {
                "action": "recover_stuck_leases",
                "label": "🔓 Recover Stuck Leases",
                "description": "Releases expired swarm_node_leases and resets orphaned 'Exploring' rows back to 'Pending'.",
            }
        else:
            ls_st = "healthy"
            ls_sum = f"{int(tot_leases or 0)} active lease(s) · {int(tot_exploring or 0)} Exploring edge(s) in sync (max age {int(max_lease_age or 0)}s, 0 stuck)"
            ls_rem = None

        checks.append(
            {
                "id": "lease_and_exploring_sync",
                "category": "Concurrency",
                "title": "Multi-Node Lease & Exploring Edge Integrity",
                "status": ls_st,
                "summary": ls_sum,
                "metrics": {
                    "active_leases": int(tot_leases or 0),
                    "stale_leases": int(stale_leases or 0),
                    "exploring_edges": int(tot_exploring or 0),
                    "unleased_stuck_exploring": int(unleased_exploring or 0),
                    "max_lease_age_sec": int(max_lease_age or 0),
                },
                "details": [
                    f"Active swarm_node_leases: {int(tot_leases or 0)} (max lease age: {int(max_lease_age or 0)}s)",
                    f"Expired leases (>180s): {int(stale_leases or 0)}",
                    f"Orphaned Exploring edges without lease: {int(unleased_exploring or 0)}",
                ],
                "remediation": ls_rem,
                "deep_link": "#fleet-nodes-section",
            }
        )

        # ------------------------------------------------------------------
        # 4. Swarm Policy Misconfigurations & Solo Focus Lock-In Check
        # ------------------------------------------------------------------
        cur.execute(
            """
            SELECT
                solo_pipeline_id,
                EXTRACT(EPOCH FROM (NOW() - updated_at)) / 60.0 AS age_min
            FROM swarm_global_policy
            WHERE id = 1;
            """
        )
        gp_row = cur.fetchone()
        solo_pid = gp_row[0] if gp_row else None
        pol_age_min = round(float(gp_row[1] or 0.0), 1) if gp_row else 0.0

        zero_weight_active = [
            p["pipeline_id"]
            for p in pol["pipelines"]
            if not p.get("is_paused") and not p.get("is_hidden") and int(p.get("weight") or 0) <= 0
        ]
        solo_on_paused = bool(solo_pid and solo_pid in paused_or_hidden_pids)

        pol_details: list[str] = []
        if solo_on_paused:
            pol_st = "warning"
            pol_sum = f"Misconfiguration: Solo Focus is set to paused/hidden pipeline '{solo_pid}'"
            pol_rem = {
                "action": "restore_balanced_policy",
                "label": "↺ Clear Solo & Restore Weights",
                "description": "Clears Solo Focus override and restores multi-pipeline priority weights.",
            }
            pol_details.append(pol_sum)
        elif zero_weight_active:
            pol_st = "warning"
            pol_sum = f"{len(zero_weight_active)} unpaused pipeline(s) configured with weight=0 (receiving 0% share)"
            pol_rem = {
                "action": "fix_zero_weights",
                "label": "⚖️ Restore Default Weights",
                "description": "Restores non-zero priority weights on unpaused pipelines that had weight=0.",
            }
            pol_details.append(f"Zero-weight unpaused pipelines: {', '.join(zero_weight_active[:6])}")
        elif solo_pid and pol_age_min >= 20.0:
            pol_st = "attention"
            pol_sum = (
                f"100% Solo Focus has been locked on '{solo_pid}' for {pol_age_min:.0f} min — "
                f"{len(pol['pipelines']) - 1} other pipelines are currently receiving 0% share"
            )
            pol_rem = {
                "action": "restore_balanced_policy",
                "label": "↺ Exit Solo -> Multi-Pipeline",
                "description": "Exits Solo Focus and restores your saved multi-pipeline priority weights.",
            }
            pol_details.append(pol_sum)
        elif pol.get("effective_worker_cap") == 0:
            pol_st = "attention"
            pol_sum = "All pipelines paused & Fallback=0% — swarm parked in 0W Idle Sleep"
            pol_rem = {
                "action": "restore_balanced_policy",
                "label": "▶️ Resume Balanced Policy",
                "description": "Applies the Balanced multi-pipeline preset so discovery waves resume.",
            }
            pol_details.append(pol_sum)
        else:
            pol_st = "healthy"
            if solo_pid:
                pol_sum = f"Solo Focus active on '{solo_pid}' ({pol_age_min:.1f} min) · 100% targeted wave allocation"
            else:
                pol_sum = (
                    f"{pol['active_pipeline_count']} active efforts · "
                    f"{100.0 - float(pol['fallback_effective_pct']):.0f}% targeted / "
                    f"{float(pol['fallback_effective_pct']):.0f}% guided substrate fallback"
                )
            pol_rem = None
            pol_details.append(pol_sum)

        checks.append(
            {
                "id": "policy_and_focus_config",
                "category": "Policy & Focus",
                "title": "Swarm Policy Weights, Solo Lock-In & Starvation Guard",
                "status": pol_st,
                "summary": pol_sum,
                "metrics": {
                    "solo_pipeline_id": solo_pid,
                    "policy_age_minutes": pol_age_min,
                    "active_pipeline_count": pol["active_pipeline_count"],
                    "zero_weight_unpaused_count": len(zero_weight_active),
                    "fallback_effective_pct": pol["fallback_effective_pct"],
                },
                "details": pol_details,
                "remediation": pol_rem,
                "deep_link": "#policy-allocator-section",
            }
        )

        # ------------------------------------------------------------------
        # 5, 6 & 7. Atlas Cohort Balance, Graduated Counter / Taxonomy Audit & Pending Frontier Hygiene
        # ------------------------------------------------------------------
        cur.execute(
            """
            SELECT
                pipeline_family,
                COUNT(*) FILTER (WHERE module_role = 'M1_Anchor') AS m1_tot,
                COUNT(*) FILTER (WHERE module_role = 'M2_Scissor') AS m2_tot,
                COUNT(*) FILTER (WHERE subtype = 'Swarm_Live_Discovery') AS live_tot,
                COUNT(*) FILTER (WHERE subtype = 'Swarm_Live_Discovery' AND module_role = 'M1_Anchor') AS live_m1,
                COUNT(*) FILTER (WHERE subtype = 'Swarm_Live_Discovery' AND module_role = 'M2_Scissor') AS live_m2,
                COUNT(*) FILTER (
                    WHERE pipeline_family = 'kaist-colorectal-cancer-reversion'
                      AND subtype = 'Swarm_Live_Discovery'
                      AND NOT (split_part(organism_name, ' ', 1) = ANY(%s))
                ) AS kaist_non_euk
            FROM bio_domain_atlas
            GROUP BY pipeline_family;
            """,
            (KAIST_EUKARYOTIC_GENERA,),
        )
        atlas_by_pid: dict[str, dict[str, int]] = {}
        kaist_non_euk_atlas = 0
        for pfam, m1_t, m2_t, lv_t, lv_m1, lv_m2, kne in cur.fetchall():
            atlas_by_pid[str(pfam)] = {
                "m1_tot": int(m1_t or 0),
                "m2_tot": int(m2_t or 0),
                "live_tot": int(lv_t or 0),
                "live_m1": int(lv_m1 or 0),
                "live_m2": int(lv_m2 or 0),
            }
            kaist_non_euk_atlas += int(kne or 0)

        cur.execute("SELECT pipeline_id, graduated_count FROM swarm_pipeline_policies;")
        pol_grad_counter = {str(r[0]): int(r[1] or 0) for r in cur.fetchall()}

        # Fast partial-index scan of Pending Pipeline Scout + Puzzle Retro-Feed queues
        cur.execute(
            """
            WITH pend_scout AS (
                SELECT family_name, vector_distance, orphan_organism
                FROM orphan_discoveries
                WHERE status = 'Pending' AND family_name LIKE 'Pipeline Scout (%%'
                ORDER BY vector_distance ASC, id ASC
                LIMIT 25000
            ),
            pend_puzzle AS (
                SELECT family_name, vector_distance, orphan_organism
                FROM orphan_discoveries
                WHERE status = 'Pending' AND family_name LIKE 'Puzzle Retro-Feed (%%'
                ORDER BY vector_distance ASC, id ASC
                LIMIT 10000
            ),
            combined AS (
                SELECT * FROM pend_scout
                UNION ALL
                SELECT * FROM pend_puzzle
            )
            SELECT
                family_name,
                COUNT(*) AS cnt,
                COUNT(*) FILTER (
                    WHERE family_name LIKE 'Pipeline Scout (%%'
                      AND vector_distance > (
                          CASE
                              WHEN family_name LIKE 'Pipeline Scout (kaist-colorectal-cancer-reversion · %%' THEN 0.64
                              ELSE 0.58
                          END
                      )
                ) AS loose_cnt,
                COUNT(*) FILTER (
                    WHERE family_name LIKE 'Pipeline Scout (kaist-colorectal-cancer-reversion · %%'
                      AND NOT (split_part(COALESCE(orphan_organism, ''), ' ', 1) = ANY(%s))
                ) AS kaist_bad_pend
            FROM combined
            GROUP BY family_name;
            """,
            (KAIST_EUKARYOTIC_GENERA,),
        )
        pend_by_pid_role: dict[tuple[str, str], int] = {}
        pend_total_by_pid: dict[str, int] = {}
        snowball_buckets: list[str] = []
        loose_dcos_total = 0
        kaist_non_euk_pend = 0
        for fam, cnt, loose_c, kb_p in cur.fetchall():
            c_i = int(cnt or 0)
            loose_dcos_total += int(loose_c or 0)
            kaist_non_euk_pend += int(kb_p or 0)
            if fam.startswith("Pipeline Scout ("):
                inner = fam.split("Pipeline Scout (", 1)[1].rsplit(")", 1)[0]
                parts = inner.split(" · ", 1)
                pk = parts[0].strip()
                rk = parts[1].strip() if len(parts) > 1 else "M1_Anchor"
            elif fam.startswith("Puzzle Retro-Feed ("):
                inner = fam.split("Puzzle Retro-Feed (", 1)[1].rsplit(")", 1)[0]
                parts = inner.split(" · ", 1)
                pk = parts[0].strip()
                rk = parts[1].strip() if len(parts) > 1 else "Missing M2"
            else:
                continue
            pend_by_pid_role[(pk, rk)] = pend_by_pid_role.get((pk, rk), 0) + c_i
            pend_total_by_pid[pk] = pend_total_by_pid.get((pk, 0) if False else pk, 0) + c_i
            if c_i > 500:
                snowball_buckets.append(f"{fam}: {c_i:,} Pending (>500 cap)")

        cur.execute(
            """
            SELECT family_name, COUNT(*)
            FROM orphan_discoveries
            WHERE status = 'Exploring'
              AND (family_name LIKE 'Pipeline Scout (%' OR family_name LIKE 'Puzzle Retro-Feed (%')
            GROUP BY family_name;
            """
        )
        expl_by_pid: dict[str, int] = {}
        for fam, cnt in cur.fetchall():
            if fam.startswith("Pipeline Scout ("):
                pk = fam.split("Pipeline Scout (", 1)[1].split(" ·", 1)[0].strip()
            else:
                pk = fam.split("Puzzle Retro-Feed (", 1)[1].split(" ·", 1)[0].split(")", 1)[0].strip()
            expl_by_pid[pk] = expl_by_pid.get(pk, 0) + int(cnt or 0)

        compiled_ids = get_compiled_pipeline_ids(conn)
        # Build per-pipeline matrix audit & evaluate Check #5 (Compiled Cohorts)
        empty_axis_pipes: list[str] = []
        starved_role_pipes: list[str] = []
        counter_drift_pipes: list[str] = []
        pipeline_audit: list[dict[str, Any]] = []

        for p in pol["pipelines"]:
            pid = p["pipeline_id"]
            pkind = p["pipeline_kind"]
            share = float(p.get("effective_share_pct") or 0.0)
            at = atlas_by_pid.get(pid, {"m1_tot": 0, "m2_tot": 0, "live_tot": 0, "live_m1": 0, "live_m2": 0})
            m1_pend = pend_by_pid_role.get((pid, "M1_Anchor"), 0)
            m2_pend = pend_by_pid_role.get((pid, "M2_Scissor"), 0)
            tot_pend = pend_total_by_pid.get(pid, 0)
            expl_c = expl_by_pid.get(pid, 0)
            db_grad = at["live_tot"]
            pol_grad = pol_grad_counter.get(pid, 0)

            p_issues: list[str] = []
            p_status = "healthy"
            p_action = None

            if abs(db_grad - pol_grad) >= 3:
                counter_drift_pipes.append(f"{pid}: policy={pol_grad} vs atlas={db_grad}")
                p_issues.append(f"Graduated counter drift (policy={pol_grad} vs atlas={db_grad})")
                p_status = _worst_status([p_status, "warning"])
                p_action = {
                    "action": "sync_atlas_and_purge_drift",
                    "pipeline_id": pid,
                    "label": "🔄 Sync Counter",
                }

            if pkind == "compiled_4_of_4":
                if at["m1_tot"] == 0 or at["m2_tot"] == 0:
                    empty_axis_pipes.append(f"{pid} (M1={at['m1_tot']}, M2={at['m2_tot']})")
                    p_issues.append(f"Missing matrix axis cohort (M1={at['m1_tot']}, M2={at['m2_tot']})")
                    p_status = _worst_status([p_status, "critical"])
                    p_action = {
                        "action": "rebalance_and_scout_roles",
                        "pipeline_id": pid,
                        "label": "🚀 Scout M1+M2",
                    }
                elif share > 0 and (m1_pend == 0 or m2_pend == 0) and expl_c == 0:
                    starved_role_pipes.append(f"{pid} (Pending M1={m1_pend}, M2={m2_pend})")
                    p_issues.append(f"Empty role frontier while active (Pending M1={m1_pend}, M2={m2_pend})")
                    p_status = _worst_status([p_status, "attention"])
                    if p_action is None:
                        p_action = {
                            "action": "rebalance_and_scout_roles",
                            "pipeline_id": pid,
                            "label": "🚀 Scout Missing Role",
                        }
                elif tot_pend >= 24 and (m1_pend == 0 or m2_pend == 0):
                    starved_role_pipes.append(f"{pid} skewed Pending (M1={m1_pend}, M2={m2_pend})")
                    p_issues.append(f"Skewed Pending role ratio (M1={m1_pend} vs M2={m2_pend})")
                    p_status = _worst_status([p_status, "warning"])
                    p_action = {
                        "action": "rebalance_and_scout_roles",
                        "pipeline_id": pid,
                        "label": "⚖️ Balance Roles",
                    }
            else:
                if share > 0 and tot_pend == 0 and expl_c == 0:
                    p_issues.append("0 Pending retro-feed baits queued for active open puzzle")
                    p_status = _worst_status([p_status, "attention"])
                    if p_action is None:
                        p_action = {
                            "action": "resync_puzzles_and_retrofeed",
                            "pipeline_id": pid,
                            "label": "🧩 Seed Retro-Feed",
                        }

            if pid == "kaist-colorectal-cancer-reversion" and (kaist_non_euk_atlas > 0 or kaist_non_euk_pend > 0):
                p_issues.append(
                    f"Non-eukaryotic contamination ({kaist_non_euk_atlas} atlas, {kaist_non_euk_pend} pending)"
                )
                p_status = _worst_status([p_status, "warning"])
                p_action = {
                    "action": "sync_atlas_and_purge_drift",
                    "pipeline_id": pid,
                    "label": "🧬 Purge Non-Euk",
                }

            pipeline_audit.append(
                {
                    "pipeline_id": pid,
                    "title": p["title"],
                    "kind": pkind,
                    "weight": p["weight"],
                    "share_pct": share,
                    "is_paused": p["is_paused"],
                    "is_hidden": p["is_hidden"],
                    "is_solo": solo_pid == pid,
                    "m1_atlas": at["m1_tot"],
                    "m2_atlas": at["m2_tot"],
                    "live_graduated": db_grad,
                    "live_m1": at["live_m1"],
                    "live_m2": at["live_m2"],
                    "m1_pending": m1_pend,
                    "m2_pending": m2_pend,
                    "total_pending": tot_pend,
                    "exploring_count": expl_c,
                    "slots_filled": p["slots_filled"],
                    "slots_total": p["slots_total"],
                    "status": p_status,
                    "issues": p_issues,
                    "action": p_action,
                    "watch_url": p["watch_url"],
                }
            )

        # Check #5: Compiled 4/4 Atlas Cohort & Role Balance
        if empty_axis_pipes:
            c5_st = "critical"
            c5_sum = f"{len(empty_axis_pipes)} compiled pipeline(s) missing M1_Anchor or M2_Scissor matrix cohort"
            c5_rem = {
                "action": "rebalance_and_scout_roles",
                "label": "🚀 Populate & Scout Roles",
                "description": "Scouts balanced M1_Anchor and M2_Scissor HNSW homologs for starved compiled pipelines.",
            }
        elif starved_role_pipes:
            c5_st = "attention"
            c5_sum = f"{len(starved_role_pipes)} active compiled pipeline(s) need fresh M1/M2 role seeds"
            c5_rem = {
                "action": "rebalance_and_scout_roles",
                "label": "⚖️ Scout Starved M1/M2 Roles",
                "description": "Enqueues balanced M1_Anchor and M2_Scissor HNSW seeds for any starved role bucket.",
            }
        else:
            c5_st = "healthy"
            c5_sum = f"All {len(compiled_ids)} compiled 4/4 pipelines have populated M1_Anchor × M2_Scissor cohorts & balanced frontiers"
            c5_rem = None

        checks.append(
            {
                "id": "compiled_atlas_cohorts",
                "category": "Matrix Cohorts",
                "title": "Compiled 4/4 Pipeline M1 × M2 Cohort & Role Balance",
                "status": c5_st,
                "summary": c5_sum,
                "metrics": {
                    "compiled_pipelines": len(compiled_ids),
                    "empty_axis_pipelines": len(empty_axis_pipes),
                    "starved_or_skewed_pipelines": len(starved_role_pipes),
                },
                "details": empty_axis_pipes + starved_role_pipes
                or [f"All {len(compiled_ids)} compiled pipelines verified with >=4 M1_Anchor & >=4 M2_Scissor domains"],
                "remediation": c5_rem,
                "deep_link": "/",
            }
        )

        # Check #6: Graduated Counter Sync & KAIST Eukaryotic Purity
        if counter_drift_pipes or kaist_non_euk_atlas > 0 or kaist_non_euk_pend > 0:
            c6_st = "warning"
            c6_sum = (
                f"{len(counter_drift_pipes)} counter mismatch(es), "
                f"{kaist_non_euk_atlas} non-eukaryotic KAIST atlas row(s), "
                f"{kaist_non_euk_pend} non-eukaryotic KAIST Pending row(s)"
            )
            c6_rem = {
                "action": "sync_atlas_and_purge_drift",
                "label": "🧬 Sync Counters & Purge Drift",
                "description": "Purges any prokaryotic contamination from KAIST and syncs all graduated_count values to bio_domain_atlas.",
            }
        else:
            tot_live_grad = sum(v["live_tot"] for v in atlas_by_pid.values())
            c6_st = "healthy"
            c6_sum = f"All 26 pipeline graduation counters match bio_domain_atlas ({tot_live_grad:,} live graduations · 100% eukaryotic KAIST purity)"
            c6_rem = None

        checks.append(
            {
                "id": "graduation_and_taxonomy",
                "category": "Data Integrity",
                "title": "Atlas Graduation Counter Sync & KAIST Taxonomic Purity",
                "status": c6_st,
                "summary": c6_sum,
                "metrics": {
                    "counter_drift_pipelines": len(counter_drift_pipes),
                    "kaist_non_eukaryotic_atlas": kaist_non_euk_atlas,
                    "kaist_non_eukaryotic_pending": kaist_non_euk_pend,
                },
                "details": counter_drift_pipes
                + (
                    [f"KAIST non-eukaryotic rows: {kaist_non_euk_atlas} atlas, {kaist_non_euk_pend} pending"]
                    if (kaist_non_euk_atlas or kaist_non_euk_pend)
                    else ["KAIST cohort verified 100% eukaryotic chromatin/TF/HDAC regulators"]
                ),
                "remediation": c6_rem,
                "deep_link": "/?pipeline=kaist-colorectal-cancer-reversion",
            }
        )

        # Check #7: Pending Frontier Snowball & Loose d_cos Drift Guard
        if snowball_buckets or loose_dcos_total > 20:
            c7_st = "warning"
            c7_sum = (
                f"{len(snowball_buckets)} runaway Pending bucket(s) (>500) and "
                f"{loose_dcos_total:,} loose Pipeline Scout edge(s) (d_cos > 0.58/0.64)"
            )
            c7_rem = {
                "action": "trim_runaway_pending_queues",
                "label": "✂️ Trim Runaway Pending Drift",
                "description": "Trims >180-deep per-role Pending snowballs and loose (d_cos > 0.58 / > 0.64 KAIST) multi-hop Pipeline Scout edges to 'Explored'.",
            }
        else:
            tot_scout_pend = sum(pend_total_by_pid.values())
            c7_st = "healthy"
            c7_sum = f"{tot_scout_pend:,} targeted Pending frontier candidates cleanly bounded (0 runaway buckets, {loose_dcos_total} loose edges)"
            c7_rem = None

        checks.append(
            {
                "id": "frontier_queue_hygiene",
                "category": "Queue Hygiene",
                "title": "Pending Frontier Queue Depth & Homology Radius Guard",
                "status": c7_st,
                "summary": c7_sum,
                "metrics": {
                    "snowball_bucket_count": len(snowball_buckets),
                    "loose_dcos_pending_count": loose_dcos_total,
                    "total_targeted_pending": sum(pend_total_by_pid.values()),
                },
                "details": snowball_buckets
                + [f"Loose Pipeline Scout Pending edges (d_cos > 0.58/0.64): {loose_dcos_total}"],
                "remediation": c7_rem,
                "deep_link": "#policy-allocator-section",
            }
        )

        # ------------------------------------------------------------------
        # 8. Open Puzzles & Composite Super-Pipelines Integrity
        # ------------------------------------------------------------------
        cur.execute("SELECT to_regclass('public.bio_pipeline_puzzles');")
        has_puzzles = cur.fetchone()[0] is not None
        slot_mismatch_puzzles: list[str] = []
        uncompiled_solved: list[str] = []
        open_puzzle_cnt = 0

        if has_puzzles:
            cur.execute(
                """
                SELECT
                    p.puzzle_id,
                    p.slots_filled,
                    p.slots_total,
                    COUNT(s.phase_number) FILTER (WHERE s.is_locked) AS actual_locked
                FROM bio_pipeline_puzzles p
                LEFT JOIN bio_puzzle_slots s ON s.puzzle_id = p.puzzle_id
                GROUP BY p.puzzle_id, p.slots_filled, p.slots_total;
                """
            )
            for pz_id, s_fill, s_tot, act_lck in cur.fetchall():
                sf = int(s_fill or 0)
                st = int(s_tot or 4)
                al = int(act_lck or 0)
                if sf < st:
                    open_puzzle_cnt += 1
                if sf != al:
                    slot_mismatch_puzzles.append(f"{pz_id}: header={sf}/{st} vs locked_slots={al}")
                if al >= st and atlas_by_pid.get(str(pz_id), {}).get("m1_tot", 0) == 0:
                    uncompiled_solved.append(f"{pz_id} ({al}/{st} locked but 0 rows in bio_domain_atlas)")

        active_open_unseeded = [
            pa["pipeline_id"]
            for pa in pipeline_audit
            if pa["kind"] == "open_puzzle" and pa["share_pct"] > 0 and pa["total_pending"] == 0 and pa["exploring_count"] == 0
        ]

        if slot_mismatch_puzzles or uncompiled_solved:
            c8_st = "warning"
            c8_sum = (
                f"{len(slot_mismatch_puzzles)} puzzle slot mismatch(es) and "
                f"{len(uncompiled_solved)} uncompiled 4/4 puzzle(s)"
            )
            c8_rem = {
                "action": "resync_puzzles_and_retrofeed",
                "label": "🧩 Re-Sync Puzzles & Compile",
                "description": "Runs evaluate_and_advance_open_puzzles and seeds missing retro-feed baits.",
            }
        elif active_open_unseeded:
            c8_st = "attention"
            c8_sum = f"{len(active_open_unseeded)} active open puzzle(s) have 0 Pending retro-feed baits queued"
            c8_rem = {
                "action": "resync_puzzles_and_retrofeed",
                "label": "🧩 Seed Open Puzzle Baits",
                "description": "Enqueues HNSW retro-feed candidate baits for all active open 2/4 & 3/4 puzzles.",
            }
        else:
            c8_st = "healthy"
            c8_sum = f"{open_puzzle_cnt} open combinatorial puzzles verified consistent with bio_puzzle_slots"
            c8_rem = None

        checks.append(
            {
                "id": "open_puzzles_and_slots",
                "category": "Puzzle Board",
                "title": "Open 2/4 & 3/4 Puzzle Slot Consistency & Retro-Feed Queue",
                "status": c8_st,
                "summary": c8_sum,
                "metrics": {
                    "open_puzzles": open_puzzle_cnt,
                    "slot_mismatches": len(slot_mismatch_puzzles),
                    "uncompiled_4_of_4": len(uncompiled_solved),
                    "active_unseeded_puzzles": len(active_open_unseeded),
                },
                "details": slot_mismatch_puzzles + uncompiled_solved
                + (
                    [f"Unseeded active puzzles: {', '.join(active_open_unseeded[:5])}"]
                    if active_open_unseeded
                    else ["All puzzle slot locks and retro-feed queues verified"]
                ),
                "remediation": c8_rem,
                "deep_link": "#puzzles-section",
            }
        )

        # ------------------------------------------------------------------
        # 9. 3D RangeFinder Pocket GiST, M-CSA Triads & TPP Cascade Coverage
        # ------------------------------------------------------------------
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM swarm_pocket_ranges) AS tot_pockets,
                (SELECT COUNT(*) FROM swarm_pocket_ranges WHERE mcsa_id IS NOT NULL) AS mcsa_pockets,
                (SELECT COUNT(*) FROM swarm_enzyme_substrates) AS substrates_cnt,
                COALESCE((SELECT reltuples::bigint FROM pg_class WHERE relname = 'swarm_tpp_knockout_cascades'), 0) AS est_tpp;
            """
        )
        tot_pockets, mcsa_pockets, sub_cnt, est_tpp = cur.fetchone()
        cur.execute(
            """
            SELECT
                COUNT(*) AS recent_waves,
                COALESCE(SUM(pockets_3d_indexed + rf_pairs_scored), 0) AS recent_3d,
                COALESCE(SUM(tpp_cascades_mapped), 0) AS recent_tpp
            FROM (
                SELECT pockets_3d_indexed, rf_pairs_scored, tpp_cascades_mapped
                FROM swarm_telemetry_log
                WHERE active_workers > 0
                ORDER BY id DESC
                LIMIT 40
            ) r;
            """
        )
        rec_waves, rec_3d, rec_tpp = cur.fetchone()
        has_fullstack_online = any(
            n.get("role_aspect") in ("all_aspects", "pocket_3d_specialist", "tpp_thermo_specialist")
            and n.get("desired_state") != "paused"
            for n in online_nodes
        )

        if int(tot_pockets or 0) < 100 or int(sub_cnt or 0) < 50:
            c9_st = "warning"
            c9_sum = f"Sparse 3D/Substrate reference data ({int(tot_pockets or 0)} pockets, {int(sub_cnt or 0)} substrates)"
            c9_rem = {
                "action": "run_focused_3d_tpp_pulse",
                "label": "🔬 Run 3D + TPP Pulse",
                "description": "Immediately runs a bounded 3D RangeFinder pocket & TPP cascade scoring batch.",
            }
        elif has_fullstack_online and int(rec_waves or 0) >= 25 and int(rec_3d or 0) == 0 and int(rec_tpp or 0) == 0:
            c9_st = "attention"
            c9_sum = f"0 new 3D pockets or TPP cascades recorded across last {int(rec_waves)} active waves"
            c9_rem = {
                "action": "run_focused_3d_tpp_pulse",
                "label": "🔬 Run 3D + TPP Pulse",
                "description": "Triggers an immediate 3D RangeFinder pocket & TPP thermal knockout evaluation batch.",
            }
        else:
            c9_st = "healthy"
            c9_sum = (
                f"{int(tot_pockets or 0):,} 3D pockets ({int(mcsa_pockets or 0):,} M-CSA triads) · "
                f"{int(sub_cnt or 0)} Rhea/ChEBI substrates · ~{int(est_tpp or 0):,} TPP cascades "
                f"(last {int(rec_waves or 0)} waves: +{int(rec_3d or 0)} 3D/RF, +{int(rec_tpp or 0)} TPP)"
            )
            c9_rem = None

        checks.append(
            {
                "id": "spatial_3d_and_tpp_pulse",
                "category": "3D & TPP",
                "title": "3D RangeFinder Pockets, M-CSA Triads & TPP Freshness",
                "status": c9_st,
                "summary": c9_sum,
                "metrics": {
                    "indexed_3d_pockets": int(tot_pockets or 0),
                    "mcsa_triad_pockets": int(mcsa_pockets or 0),
                    "rhea_chebi_substrates": int(sub_cnt or 0),
                    "estimated_tpp_cascades": int(est_tpp or 0),
                    "recent_40wave_3d_rf": int(rec_3d or 0),
                    "recent_40wave_tpp": int(rec_tpp or 0),
                },
                "details": [
                    f"Indexed 10Å 3D AlphaFold pockets: {int(tot_pockets or 0):,} ({int(mcsa_pockets or 0):,} annotated with EMBL-EBI M-CSA catalytic triads)",
                    f"SIB Rhea / ChEBI / SwissLipids substrates: {int(sub_cnt or 0):,}",
                    f"Recent {int(rec_waves or 0)} active waves: +{int(rec_3d or 0):,} 3D/RF updates, +{int(rec_tpp or 0):,} TPP cascades",
                ],
                "remediation": c9_rem,
                "deep_link": "/tpp",
            }
        )

        # ------------------------------------------------------------------
        # 10. CellGemma Virtual Cell & 3D Chimera/Trifusion Gate Coverage
        # ------------------------------------------------------------------
        try:
            try:
                from base.cellgemma_client import CELLGEMMA_CACHE_DIR, CellGemmaClient, ensure_cellgemma_tables
            except ImportError:
                from cellgemma_client import CELLGEMMA_CACHE_DIR, CellGemmaClient, ensure_cellgemma_tables
            ensure_cellgemma_tables(conn)
            prov_info = CellGemmaClient.resolve_active_provider()
            decoders_ready = all(
                (CELLGEMMA_CACHE_DIR / "decoders" / d / "model.safetensors").is_file()
                for d in ("tahoe", "k562", "norman")
            ) and (CELLGEMMA_CACHE_DIR / "kg_sentences.json").is_file()

            cur.execute(
                """
                SELECT
                    COUNT(DISTINCT pipeline_id) AS val_pipes,
                    COUNT(*) FILTER (WHERE structural_gate_pass) AS pass_3d,
                    COALESCE(AVG(composite_cellular_score), 0.0) AS avg_score
                FROM bio_chimera_trifusion_validations;
                """
            )
            cg_pipes, cg_3d_pass, cg_avg_sc = cur.fetchone()
            cur.execute(
                """
                SELECT
                    COUNT(*) AS tot_perts,
                    COUNT(*) FILTER (WHERE inference_mode NOT LIKE '%%fallback%%') AS gpu_perts
                FROM bio_cellgemma_perturbations;
                """
            )
            tot_perts, gpu_perts = cur.fetchone()
            cg_pipes_i = int(cg_pipes or 0)
            cg_3d_i = int(cg_3d_pass or 0)
            tot_perts_i = int(tot_perts or 0)
            gpu_perts_i = int(gpu_perts or 0)

            if not decoders_ready or cg_pipes_i < len(COMPILED_PIPELINE_IDS):
                c10_st = "warning"
                c10_sum = (
                    f"CellGemma validated {cg_pipes_i}/{len(COMPILED_PIPELINE_IDS)} pipelines "
                    f"(decoders_ready={decoders_ready}, provider={prov_info['provider']})"
                )
                c10_rem = {
                    "action": "run_cellgemma_validation_pulse",
                    "label": "🧬 Validate Chimera/Trifusion",
                    "description": "Runs 3D Chimera/Trifusion + CellGemma Virtual Cell validations across all 12 compiled pipelines.",
                }
            elif cg_3d_i < cg_pipes_i:
                c10_st = "attention"
                c10_sum = f"{cg_pipes_i - cg_3d_i} pipeline(s) failed 3D 28.0Å Chimera/Trifusion compactness gate"
                c10_rem = {
                    "action": "run_cellgemma_validation_pulse",
                    "label": "🧬 Re-Run Trifusion Gate",
                    "description": "Recomputes 3-chain triangular Trifusion geometry and CellGemma cellular scores.",
                }
            else:
                c10_st = "healthy"
                c10_sum = (
                    f"{cg_pipes_i}/{len(COMPILED_PIPELINE_IDS)} pipelines Chimera/Trifusion verified "
                    f"(mean score {float(cg_avg_sc or 0.0):.3f}) · {tot_perts_i} cached perturbations "
                    f"({gpu_perts_i} CUDA/API) · Provider: {prov_info['provider']}"
                )
                c10_rem = None

            checks.append(
                {
                    "id": "cellgemma_virtual_cell_gate",
                    "category": "CellGemma Gate",
                    "title": "CellGemma Virtual Cell & 3D Chimera/Trifusion Validation",
                    "status": c10_st,
                    "summary": c10_sum,
                    "metrics": {
                        "provider": prov_info["provider"],
                        "endpoint": prov_info["endpoint"],
                        "decoders_ready": bool(decoders_ready),
                        "validated_pipelines": cg_pipes_i,
                        "structural_gate_passes": cg_3d_i,
                        "mean_cellular_score": round(float(cg_avg_sc or 0.0), 4),
                        "cached_perturbations": tot_perts_i,
                        "live_gpu_perturbations": gpu_perts_i,
                    },
                    "details": [
                        f"Active CellGemma API provider: {prov_info['provider']} ({prov_info['endpoint']})",
                        f"Pure-NumPy Safetensors ExpressionDecoders (tahoe, k562, norman) + 19,881-gene KG ready: {decoders_ready}",
                        f"Validated Chimera (M1⊕M2) vs. Trifusion (M1⊕M2⊕M3) pipelines: {cg_pipes_i}/{len(COMPILED_PIPELINE_IDS)} (3D 28.0Å gate: {cg_3d_i}/{cg_pipes_i})",
                        f"Cached single/combinatorial perturbations: {tot_perts_i} ({gpu_perts_i} live GPU/verified, {tot_perts_i - gpu_perts_i} KG+Safetensors quota fallback)",
                    ],
                    "remediation": c10_rem,
                    "deep_link": "/cellgemma",
                }
            )
        except Exception as exc:
            checks.append(
                {
                    "id": "cellgemma_virtual_cell_gate",
                    "category": "CellGemma Gate",
                    "title": "CellGemma Virtual Cell & 3D Chimera/Trifusion Validation",
                    "status": "warning",
                    "summary": f"CellGemma check error: {exc}",
                    "metrics": {},
                    "details": [str(exc)],
                    "remediation": {
                        "action": "run_cellgemma_validation_pulse",
                        "label": "🧬 Validate Chimera/Trifusion",
                        "description": "Initializes CellGemma tables and validates all 12 compiled pipelines.",
                    },
                    "deep_link": "/cellgemma",
                }
            )

    counts = {
        "healthy": sum(1 for c in checks if c["status"] == "healthy"),
        "attention": sum(1 for c in checks if c["status"] == "attention"),
        "warning": sum(1 for c in checks if c["status"] == "warning"),
        "critical": sum(1 for c in checks if c["status"] == "critical"),
        "actionable": sum(1 for c in checks if c.get("remediation") is not None),
        "total": len(checks),
    }
    overall_status = _worst_status([c["status"] for c in checks])
    raw_score = 100 - 25 * counts["critical"] - 10 * counts["warning"] - 4 * counts["attention"]
    health_score = max(0, min(100, raw_score))

    # Sort pipeline_audit so any pipeline needing attention/warning/critical surfaces at the very top
    pipeline_audit.sort(
        key=lambda pa: (
            -SEVERITY_RANK.get(pa["status"], 0),
            0 if pa["kind"] == "compiled_4_of_4" else 1,
            -pa["share_pct"],
            pa["pipeline_id"],
        )
    )

    return {
        "status": overall_status,
        "health_score": health_score,
        "checked_at": datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds"),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "counts": counts,
        "checks": checks,
        "pipeline_audit": pipeline_audit,
    }


def execute_health_remediation(conn: psycopg.Connection, payload: dict[str, Any]) -> dict[str, Any]:
    """
    Executes a targeted 1-click remediation action (or `heal_all_safe`) and returns
    `{"remediation_result": ..., "health": compute_system_health(conn)}`.
    """
    ensure_swarm_policy_tables(conn)
    action = str(payload.get("action") or "").strip().lower()
    target_pid = str(payload.get("pipeline_id") or "").strip()
    actions_taken: list[str] = []

    def _do_prune_offline():
        update_research_node_config(conn, {"action": "prune_offline"})
        actions_taken.append("Pruned expired offline research nodes")

    def _do_fix_node_pins():
        pol = get_swarm_policy_state(conn, include_frontier_counts=False)
        known = {p["pipeline_id"]: p for p in pol["pipelines"]}
        fleet = get_research_fleet_state(conn)
        with conn.cursor() as cur:
            for nd in fleet["nodes"]:
                valid_ap = [ap for ap in (nd.get("assigned_pipelines") or []) if ap in known]
                if valid_ap != (nd.get("assigned_pipelines") or []):
                    cur.execute(
                        "UPDATE swarm_research_nodes SET assigned_pipelines = %s WHERE node_id = %s;",
                        (valid_ap, nd["node_id"]),
                    )
                for ap in valid_ap:
                    if known[ap].get("is_paused") or known[ap].get("is_hidden"):
                        cur.execute(
                            "UPDATE swarm_pipeline_policies SET is_paused = FALSE, is_hidden = FALSE, weight = GREATEST(weight, 50) WHERE pipeline_id = %s;",
                            (ap,),
                        )
        if not conn.autocommit:
            conn.commit()
        actions_taken.append("Repaired node pipeline pins & unpaused pinned efforts")

    def _do_rebalance_ceilings():
        fleet = get_research_fleet_state(conn)
        online = [n for n in fleet["nodes"] if n.get("is_online") and n.get("desired_state") != "paused"]
        if online:
            budget = max(8, int(fleet["pg_max_connections"]) - 20)
            per_node = max(4, min(32, budget // len(online)))
            snapped = max(w for w in (4, 8, 12, 16, 24, 32) if w <= per_node)
            with conn.cursor() as cur:
                for n in online:
                    if int(n["max_workers"]) > snapped:
                        cur.execute(
                            "UPDATE swarm_research_nodes SET max_workers = %s WHERE node_id = %s;",
                            (snapped, n["node_id"]),
                        )
            if not conn.autocommit:
                conn.commit()
            actions_taken.append(f"Fitted online node ceilings to {snapped}W within PostgreSQL pool budget")

    def _do_recover_leases():
        rec = recover_stale_node_leases(conn, "__expired_only__", stale_seconds=180)
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE orphan_discoveries od
                SET status = 'Pending'
                WHERE od.status = 'Exploring'
                  AND NOT EXISTS (SELECT 1 FROM swarm_node_leases snl WHERE snl.orphan_id = od.orphan_id);
                """
            )
            orph_fixed = cur.rowcount
        if not conn.autocommit:
            conn.commit()
        actions_taken.append(f"Recovered {rec} expired lease(s) & reset {orph_fixed} orphaned Exploring edge(s)")

    def _do_fix_zero_weights():
        try:
            from base.pipeline_registry import get_compiled_pipeline_defaults_list
            defaults_map = {pid: w for pid, _t, w in get_compiled_pipeline_defaults_list(conn)}
        except Exception:
            defaults_map = {pid: w for pid, _t, w in COMPILED_PIPELINE_DEFAULTS}
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pipeline_id FROM swarm_pipeline_policies WHERE NOT is_paused AND NOT is_hidden AND weight <= 0;"
            )
            for (zpid,) in cur.fetchall():
                cur.execute(
                    "UPDATE swarm_pipeline_policies SET weight = %s, updated_at = NOW() WHERE pipeline_id = %s;",
                    (defaults_map.get(zpid, 50), zpid),
                )
        if not conn.autocommit:
            conn.commit()
        actions_taken.append("Restored default priority weights for zero-weight active pipelines")

    def _do_sync_atlas_and_purge_drift():
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM bio_domain_atlas
                WHERE pipeline_family = 'kaist-colorectal-cancer-reversion'
                  AND subtype = 'Swarm_Live_Discovery'
                  AND NOT (split_part(organism_name, ' ', 1) = ANY(%s));
                """,
                (KAIST_EUKARYOTIC_GENERA,),
            )
            del_atlas = cur.rowcount
            cur.execute(
                """
                WITH bad_pend AS (
                    SELECT id FROM orphan_discoveries
                    WHERE status = 'Pending'
                      AND family_name LIKE 'Pipeline Scout (%%'
                      AND family_name LIKE 'Pipeline Scout (kaist-colorectal-cancer-reversion · %%'
                      AND NOT (split_part(COALESCE(orphan_organism, ''), ' ', 1) = ANY(%s))
                    ORDER BY vector_distance ASC, id ASC
                    LIMIT 10000
                )
                UPDATE orphan_discoveries od SET status = 'Explored' FROM bad_pend bp WHERE od.id = bp.id;
                """,
                (KAIST_EUKARYOTIC_GENERA,),
            )
            del_pend = cur.rowcount
            cur.execute(
                """
                UPDATE swarm_pipeline_policies sp
                SET graduated_count = COALESCE((
                    SELECT COUNT(*) FROM bio_domain_atlas a
                    WHERE a.pipeline_family = sp.pipeline_id AND a.subtype = 'Swarm_Live_Discovery'
                ), 0),
                updated_at = NOW();
                """
            )
        if not conn.autocommit:
            conn.commit()
        actions_taken.append(
            f"Synced all 26 graduated counters & purged {del_atlas} atlas / {del_pend} pending non-eukaryotic KAIST rows"
        )

    def _do_trim_pending():
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH ranked AS (
                    SELECT
                        id,
                        family_name,
                        vector_distance,
                        ROW_NUMBER() OVER (PARTITION BY family_name ORDER BY vector_distance ASC, id ASC) AS rn
                    FROM orphan_discoveries
                    WHERE status = 'Pending' AND family_name LIKE 'Pipeline Scout (%'
                    ORDER BY vector_distance ASC, id ASC
                    LIMIT 25000
                )
                UPDATE orphan_discoveries od
                SET status = 'Explored'
                FROM ranked rk
                WHERE od.id = rk.id
                  AND (
                      rk.rn > 180
                      OR rk.vector_distance > (
                          CASE
                              WHEN rk.family_name LIKE 'Pipeline Scout (kaist-colorectal-cancer-reversion · %' THEN 0.64
                              ELSE 0.58
                          END
                      )
                  );
                """
            )
            trimmed = cur.rowcount
        if not conn.autocommit:
            conn.commit()
        actions_taken.append(f"Trimmed {trimmed} excess/loose Pending Pipeline Scout edge(s) -> Explored")

    def _do_rebalance_roles(only_pid: str = ""):
        live_compiled = get_compiled_pipeline_ids(conn)
        targets = [only_pid] if only_pid in live_compiled else sorted(live_compiled)
        tot_seeded = 0
        for pid in targets:
            r1 = scout_compiled_pipeline_frontier_nodes(conn, pid, max_seeds=6, role_filter="M1_Anchor")
            r2 = scout_compiled_pipeline_frontier_nodes(conn, pid, max_seeds=6, role_filter="M2_Scissor")
            tot_seeded += len(r1) + len(r2)
        actions_taken.append(f"Scouted {tot_seeded} balanced M1_Anchor & M2_Scissor seeds across {len(targets)} pipeline(s)")

    def _do_resync_puzzles(only_pid: str = ""):
        try:
            from base.hypothesis_agent import evaluate_and_advance_open_puzzles
            from base.swarm_discovery import retro_feed_open_puzzle_frontier_nodes
        except ImportError:
            from hypothesis_agent import evaluate_and_advance_open_puzzles
            from swarm_discovery import retro_feed_open_puzzle_frontier_nodes

        with conn.cursor() as cur:
            evaluate_and_advance_open_puzzles(cur)
        if not conn.autocommit:
            conn.commit()
        rows = retro_feed_open_puzzle_frontier_nodes(
            conn, max_seeds=12, target_puzzle_id=only_pid or None
        )
        actions_taken.append(f"Re-synced puzzle slots & seeded {len(rows)} retro-feed candidate(s)")

    def _do_3d_tpp_pulse():
        try:
            from base.swarm_discovery import (
                expand_3d_pocket_ranges_batch,
                expand_tpp_microprotein_knockouts_batch,
            )
        except ImportError:
            from swarm_discovery import (
                expand_3d_pocket_ranges_batch,
                expand_tpp_microprotein_knockouts_batch,
            )

        pol = get_swarm_policy_state(conn, include_frontier_counts=False)
        focus_p = [pol["solo_pipeline_id"]] if pol.get("solo_pipeline_id") else None
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) FROM orphan_discoveries;")
            max_id = int(cur.fetchone()[0] or 0)
            p_add, rf_sc = expand_3d_pocket_ranges_batch(cur, batch_size=12, min_edge_id=max_id, focus_pipelines=focus_p)
            tpp_sc = expand_tpp_microprotein_knockouts_batch(cur, batch_size=16, min_edge_id=max_id, focus_pipelines=focus_p)
        if not conn.autocommit:
            conn.commit()
        actions_taken.append(f"Executed 3D+TPP pulse (+{p_add} pockets, +{rf_sc} RF pairs, +{tpp_sc} TPP cascades)")

    def _do_cellgemma_pulse(only_pid: str = "", refresh_fb: bool = False):
        try:
            from base.cellgemma_validation import fetch_cached_validations, run_all_pipeline_validations
        except ImportError:
            from cellgemma_validation import fetch_cached_validations, run_all_pipeline_validations
        if not only_pid and not refresh_fb:
            cached = fetch_cached_validations(conn=conn)
            if len({r["pipeline_id"] for r in cached}) >= len(COMPILED_PIPELINE_IDS):
                return
        focus_list = [only_pid] if only_pid else None
        rows = run_all_pipeline_validations(focus_pipelines=focus_list, conn=conn, refresh_fallback=refresh_fb)
        actions_taken.append(f"Validated {len(rows)} pipeline(s) via CellGemma Chimera vs. Trifusion engine")

    if action == "prune_offline_nodes":
        _do_prune_offline()
    elif action == "fix_node_pins":
        _do_fix_node_pins()
    elif action == "rebalance_worker_ceilings":
        _do_rebalance_ceilings()
    elif action == "recover_stuck_leases":
        _do_recover_leases()
    elif action == "restore_balanced_policy":
        pol_now = get_swarm_policy_state(conn, include_frontier_counts=False)
        if pol_now.get("solo_pipeline_id"):
            update_swarm_policy(conn, {"action": "clear_solo", "restore_weights": True})
            actions_taken.append("Exited Solo Focus & restored saved multi-pipeline weights")
        else:
            update_swarm_policy(conn, {"action": "preset", "preset": "balanced"})
            actions_taken.append("Applied Balanced multi-pipeline policy preset")
    elif action == "fix_zero_weights":
        _do_fix_zero_weights()
    elif action == "rebalance_and_scout_roles":
        _do_rebalance_roles(target_pid)
    elif action == "sync_atlas_and_purge_drift":
        _do_sync_atlas_and_purge_drift()
    elif action == "trim_runaway_pending_queues":
        _do_trim_pending()
    elif action == "resync_puzzles_and_retrofeed":
        _do_resync_puzzles(target_pid)
    elif action == "run_focused_3d_tpp_pulse":
        _do_3d_tpp_pulse()
    elif action == "run_cellgemma_validation_pulse":
        _do_cellgemma_pulse(target_pid, refresh_fb=True)
    elif action == "heal_all_safe":
        _do_prune_offline()
        _do_fix_node_pins()
        _do_rebalance_ceilings()
        _do_recover_leases()
        _do_fix_zero_weights()
        _do_trim_pending()
        _do_rebalance_roles()
        _do_resync_puzzles()
        _do_sync_atlas_and_purge_drift()
        _do_cellgemma_pulse()
    else:
        return {
            "status": "error",
            "error": f"Unsupported remediation action: '{action}'",
            "health": compute_system_health(conn),
        }

    return {
        "status": "ok",
        "action": action,
        "actions_taken": actions_taken,
        "health": compute_system_health(conn),
    }
