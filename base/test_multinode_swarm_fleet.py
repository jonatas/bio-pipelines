import os
import subprocess
import sys
import unittest
import psycopg

from base.swarm_discovery import (
    AdaptiveLatencyGovernor,
    format_focused_boot_checkpoint,
    format_focused_wave_log,
)
from base.swarm_policy import (
    VALID_NODE_ASPECTS,
    VALID_WORKER_CEILINGS,
    claim_policy_weighted_wave_nodes,
    ensure_swarm_policy_tables,
    get_swarm_policy_state,
    graduate_pipeline_discoveries_to_atlas,
    lease_disjoint_cursor_window,
    register_or_heartbeat_research_node,
    release_node_lease,
    update_swarm_policy,
)
from base.swarm_web import app

DB_URI = os.getenv("PG_BIO_URL", "postgresql://jonatas@localhost:28818/bio_demo")


class TestMultiNodeSwarmFleet(unittest.TestCase):
    def setUp(self):
        self.conn = psycopg.connect(DB_URI, autocommit=True)
        ensure_swarm_policy_tables(self.conn)
        with self.conn.cursor() as cur:
            cur.execute("SELECT last_3d_backfill_id FROM swarm_checkpoint WHERE id = 1;")
            row = cur.fetchone()
            self.orig_3d_cursor = int(row[0] or 1) if row else 1
            cur.execute(
                "SELECT solo_pipeline_id, fallback_share_pct, fallback_max_workers, saved_weights_json::text FROM swarm_global_policy WHERE id = 1;"
            )
            self.orig_global_pol = cur.fetchone()
            cur.execute(
                "SELECT pipeline_id, weight, is_paused, is_hidden FROM swarm_pipeline_policies;"
            )
            self.orig_pipe_pols = cur.fetchall()
        # Ensure balanced active policy during test so shared-pool nodes have active pipelines to claim
        update_swarm_policy(self.conn, {"action": "preset", "preset": "balanced"})
        self.client = app.test_client()

    def tearDown(self):
        test_nids = (
            'test-node-kaist', 'test-node-pool', 'test-node-cfg',
            'test-node-rolebal', 'cli-test-kaist', 'cli-test-3d', 'cli-test-tpp',
        )
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE orphan_discoveries od
                SET status = 'Pending'
                FROM swarm_node_leases snl
                WHERE od.orphan_id = snl.orphan_id
                  AND od.status = 'Exploring'
                  AND snl.node_id = ANY(%s);
                """,
                (list(test_nids),),
            )
            cur.execute("DELETE FROM swarm_node_leases WHERE node_id = ANY(%s);", (list(test_nids),))
            cur.execute("DELETE FROM swarm_research_nodes WHERE node_id = ANY(%s);", (list(test_nids),))
            cur.execute(
                "UPDATE swarm_checkpoint SET last_3d_backfill_id = %s WHERE id = 1;",
                (self.orig_3d_cursor,),
            )
            if self.orig_global_pol:
                cur.execute(
                    """
                    UPDATE swarm_global_policy
                    SET solo_pipeline_id = %s,
                        fallback_share_pct = %s,
                        fallback_max_workers = %s,
                        saved_weights_json = %s::jsonb
                    WHERE id = 1;
                    """,
                    self.orig_global_pol,
                )
            for pid, w, ip, ih in self.orig_pipe_pols:
                cur.execute(
                    """
                    UPDATE swarm_pipeline_policies
                    SET weight = %s, is_paused = %s, is_hidden = %s
                    WHERE pipeline_id = %s;
                    """,
                    (w, ip, ih, pid),
                )
        self.conn.close()

    def test_governor_scales_to_24w_and_32w_with_node_ceilings(self):
        self.assertEqual(VALID_WORKER_CEILINGS, (4, 8, 12, 16, 24, 32))
        gov = AdaptiveLatencyGovernor()
        t0 = 1000.0
        gov.last_minute_eval_ts = t0

        # Initial idle switches to 16W, then steps up 16W -> 24W -> 32W across clear 1-min windows
        p_init = gov.resolve_profile(idle_override=420.0, now_mono=t0, max_node_workers=32)
        self.assertEqual(p_init["workers"], 16)

        gov.record_wave_metrics(wave_wall_s=2.0, wave_edges=120, avg_step_ms=240.0, wave_steps=12)
        p_24 = gov.resolve_profile(idle_override=420.0, now_mono=t0 + 65.0, max_node_workers=32)
        self.assertEqual(p_24["mode"], "IDLE_ULTRA_24W")
        self.assertEqual(p_24["workers"], 24)

        gov.record_wave_metrics(wave_wall_s=2.1, wave_edges=120, avg_step_ms=250.0, wave_steps=12)
        p_32 = gov.resolve_profile(idle_override=420.0, now_mono=t0 + 130.0, max_node_workers=32)
        self.assertEqual(p_32["mode"], "IDLE_APEX_32W")
        self.assertEqual(p_32["workers"], 32)

        # Lowering max_node_workers ceiling to 8W clamps immediately to ACTIVE_BOOST_8W
        p_clamped = gov.resolve_profile(idle_override=420.0, now_mono=t0 + 135.0, max_node_workers=8)
        self.assertEqual(p_clamped["mode"], "ACTIVE_BOOST_8W")
        self.assertEqual(p_clamped["workers"], 8)

    def test_disjoint_cursor_windows_across_nodes(self):
        with self.conn.cursor() as cur:
            w1_start, w1_end = lease_disjoint_cursor_window(
                cur, "last_3d_backfill_id", stride=64, min_floor=self.orig_3d_cursor
            )
            w2_start, w2_end = lease_disjoint_cursor_window(
                cur, "last_3d_backfill_id", stride=64, min_floor=self.orig_3d_cursor
            )
        self.assertEqual(w1_end - w1_start, 64)
        self.assertEqual(w2_end - w2_start, 64)
        self.assertGreaterEqual(w2_start, w1_end, "Cursor windows across collaborative nodes must be strictly disjoint")

    def test_lock_free_disjoint_leases_between_pinned_and_pool_nodes(self):
        nodes_a, meta_a = claim_policy_weighted_wave_nodes(
            self.conn,
            steps_per_wave=6,
            max_out_degree=128,
            node_id="test-node-kaist",
            assigned_pipelines=["kaist-colorectal-cancer-reversion"],
        )
        nodes_b, meta_b = claim_policy_weighted_wave_nodes(
            self.conn,
            steps_per_wave=8,
            max_out_degree=128,
            node_id="test-node-pool",
            assigned_pipelines=None,
        )
        ids_a = {r[0] for r in nodes_a}
        ids_b = {r[0] for r in nodes_b}

        self.assertGreater(len(ids_a), 0, "Pinned KAIST node should claim frontier candidates")
        self.assertGreater(len(ids_b), 0, "Shared pool node should claim frontier candidates")
        self.assertEqual(
            ids_a & ids_b,
            set(),
            "Concurrent research nodes must never lease the same orphan_id simultaneously",
        )
        self.assertEqual(meta_a.get("pinned_pipelines"), ["kaist-colorectal-cancer-reversion"])

        # Verify live matrix API attributes the active lease to test-node-kaist
        resp = self.client.get("/api/swarm?pipeline=kaist-colorectal-cancer-reversion")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        leased_seen = [
            x.get("leased_by_node")
            for x in (data.get("anchors", []) + data.get("scissors", []))
            if x.get("leased_by_node")
        ]
        self.assertIn("test-node-kaist", leased_seen)

        # Verify releasing a lease removes it cleanly from swarm_node_leases
        sample_uid = next(iter(ids_a))
        with self.conn.cursor() as cur:
            cur.execute("UPDATE orphan_discoveries SET status = 'Pending' WHERE orphan_id = %s AND status = 'Exploring';", (sample_uid,))
            release_node_lease(cur, sample_uid)
            cur.execute("SELECT COUNT(*) FROM swarm_node_leases WHERE orphan_id = %s;", (sample_uid,))
            self.assertEqual(cur.fetchone()[0], 0)

    def test_research_node_registration_and_hot_reconfig_api(self):
        for k in ("all_aspects", "pipeline_scout", "pocket_3d_specialist", "tpp_thermo_specialist"):
            self.assertIn(k, VALID_NODE_ASPECTS)

        boot_cfg = register_or_heartbeat_research_node(
            self.conn,
            node_id="test-node-cfg",
            hostname="mac-studio",
            pid=99991,
            role_aspect="all_aspects",
            assigned_pipelines=[],
            max_workers=16,
            current_workers=12,
            current_mode="IDLE_TURBO_12W",
            is_boot=True,
            override_existing_config=True,
        )
        self.assertEqual(boot_cfg["role_aspect"], "all_aspects")
        self.assertEqual(boot_cfg["max_workers"], 16)

        # Hot-reconfigure via POST /api/swarm_nodes
        post_resp = self.client.post(
            "/api/swarm_nodes",
            json={
                "action": "update_node",
                "node_id": "test-node-cfg",
                "role_aspect": "pocket_3d_specialist",
                "assigned_pipelines": ["kaist-colorectal-cancer-reversion"],
                "max_workers": 32,
                "desired_state": "paused",
            },
        )
        self.assertEqual(post_resp.status_code, 200)
        fleet = post_resp.get_json()
        self.assertIn("pg_max_connections", fleet)
        nd = next((x for x in fleet["nodes"] if x["node_id"] == "test-node-cfg"), None)
        self.assertIsNotNone(nd)
        self.assertEqual(nd["role_aspect"], "pocket_3d_specialist")
        self.assertEqual(nd["assigned_pipelines"], ["kaist-colorectal-cancer-reversion"])
        self.assertEqual(nd["max_workers"], 32)
        self.assertEqual(nd["desired_state"], "paused")

        # Next node heartbeat picks up the hot-reconfigured settings from /telemetry
        hb_cfg = register_or_heartbeat_research_node(
            self.conn,
            node_id="test-node-cfg",
            hostname="mac-studio",
            pid=99991,
            current_workers=0,
            current_mode="NODE_PAUSED_0W",
            delta_waves=1,
            is_boot=False,
        )
        self.assertEqual(hb_cfg["role_aspect"], "pocket_3d_specialist")
        self.assertEqual(hb_cfg["assigned_pipelines"], ["kaist-colorectal-cancer-reversion"])
        self.assertEqual(hb_cfg["max_workers"], 32)
        self.assertEqual(hb_cfg["desired_state"], "paused")

        # Verify /telemetry HTML renders the Distributed Research Nodes section
        tel_resp = self.client.get("/telemetry")
        self.assertEqual(tel_resp.status_code, 200)
        html = tel_resp.get_data(as_text=True)
        self.assertIn("fleet-nodes-section", html)
        self.assertIn("Distributed Research Nodes", html)

    def test_focused_cli_formatting_suppresses_unrelated_steps(self):
        # 1. Pipeline Scout pinned to KAIST: no 3D Backfill, no Pass-Ring, no pockets/RF/TPP
        boot_kaist = format_focused_boot_checkpoint(
            active_aspect="pipeline_scout",
            focus_pipelines=["kaist-colorectal-cancer-reversion"],
            pass_ring=9,
            max_out_deg=107,
            bf_id=201286673,
            tpp_bf_id=199000000,
            initial_pending=127133,
            tot_rf=8999,
            tot_tpp=8288000,
            focused_counts=(18, 4, 3),
        )
        self.assertIn("Pipelines=kaist-colorectal-cancer-reversion", boot_kaist)
        self.assertIn("18 Pending · 4 Exploring · +3 Graduated", boot_kaist)
        self.assertNotIn("3D Backfill", boot_kaist)
        self.assertNotIn("Pass-Ring", boot_kaist)
        self.assertNotIn("127,133", boot_kaist)

        wave_kaist = format_focused_wave_log(
            node_id="kaist-specialist",
            wave_num=1,
            mode="PINNED_12W",
            n_workers=12,
            max_workers=16,
            active_aspect="pipeline_scout",
            focus_pipelines=["kaist-colorectal-cancer-reversion"],
            wave_steps=72,
            wave_edges=864,
            p_add=0,
            rf_sc=0,
            tpp_sc=0,
            grad_cnt=2,
            avg_ms=420.5,
            eps=152.6,
            tot_graph=201457567,
            tot_rf=8999,
            tot_tpp=8288000,
        )
        self.assertIn("Focus=kaist-colorectal-cancer-reversion", wave_kaist)
        self.assertIn("+864 edges, +2 graduated", wave_kaist)
        self.assertNotIn("pockets", wave_kaist)
        self.assertNotIn("RF", wave_kaist)
        self.assertNotIn("TPP", wave_kaist)
        self.assertNotIn("Graph:", wave_kaist)

        # 2. 3D Pocket Specialist: ONLY 3D pockets & RangeFinder/M-CSA pairs
        boot_3d = format_focused_boot_checkpoint(
            active_aspect="pocket_3d_specialist",
            focus_pipelines=[],
            pass_ring=9,
            max_out_deg=107,
            bf_id=201286673,
            tpp_bf_id=199000000,
            initial_pending=127133,
            tot_rf=8999,
            tot_tpp=8288000,
        )
        self.assertIn("3D Cursor ID=201,286,673", boot_3d)
        self.assertNotIn("Pass-Ring", boot_3d)
        self.assertNotIn("TPP", boot_3d)

        wave_3d = format_focused_wave_log(
            node_id="node-3d",
            wave_num=1,
            mode="SPEC_3D_8W",
            n_workers=8,
            max_workers=16,
            active_aspect="pocket_3d_specialist",
            focus_pipelines=[],
            wave_steps=1,
            wave_edges=0,
            p_add=18,
            rf_sc=7,
            tpp_sc=0,
            grad_cnt=0,
            avg_ms=310.0,
            eps=0.0,
            tot_graph=201457567,
            tot_rf=9006,
            tot_tpp=8288000,
        )
        self.assertIn("+18 3D pockets · +7 RangeFinder/M-CSA pairs", wave_3d)
        self.assertNotIn("edges/s", wave_3d)
        self.assertNotIn("TPP", wave_3d)

        # 3. TPP Thermo Specialist: ONLY TPP cascades
        wave_tpp = format_focused_wave_log(
            node_id="node-tpp",
            wave_num=1,
            mode="SPEC_TPP_8W",
            n_workers=8,
            max_workers=16,
            active_aspect="tpp_thermo_specialist",
            focus_pipelines=[],
            wave_steps=1,
            wave_edges=0,
            p_add=0,
            rf_sc=0,
            tpp_sc=42,
            grad_cnt=0,
            avg_ms=280.0,
            eps=0.0,
            tot_graph=201457567,
            tot_rf=9006,
            tot_tpp=8288042,
        )
        self.assertIn("+42 TPP thermal cascades", wave_tpp)
        self.assertNotIn("pockets", wave_tpp)
        self.assertNotIn("RF", wave_tpp)
        self.assertNotIn("edges/s", wave_tpp)

    def test_live_cli_subprocess_focused_output(self):
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        env = dict(os.environ, PYTHONPATH=repo_root)

        # Focused swarm_discovery CLI run: 1 cycle pinned to kaist-colorectal-cancer-reversion
        res_swarm = subprocess.run(
            [
                sys.executable,
                "base/swarm_discovery.py",
                "--node-id=cli-test-kaist",
                "--aspect=pipeline_scout",
                "--pipelines=kaist-colorectal-cancer-reversion",
                "--max-workers=8",
                "--cycles=1",
            ],
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
            timeout=45,
        )
        self.assertEqual(res_swarm.returncode, 0, msg=res_swarm.stderr)
        out_s = res_swarm.stdout
        self.assertIn("Pipelines=kaist-colorectal-cancer-reversion", out_s)
        self.assertIn("Focus=kaist-colorectal-cancer-reversion", out_s)
        self.assertNotIn("3D Backfill ID=", out_s)
        self.assertNotIn("pockets", out_s)
        self.assertNotIn("TPP", out_s)
        self.assertNotIn("Autonomous Annotation", out_s)

        # Focused hypothesis_agent CLI run on PTFE: must NOT print KAIST/BENEIN or Dark-Proteome tables
        res_ptfe = subprocess.run(
            [sys.executable, "base/hypothesis_agent.py", "--pipelines=ptfe-to-bioceramic"],
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
            timeout=45,
        )
        self.assertEqual(res_ptfe.returncode, 0, msg=res_ptfe.stderr)
        out_p = res_ptfe.stdout
        self.assertIn("ptfe-to-bioceramic", out_p)
        self.assertNotIn("BENEIN", out_p)
        self.assertNotIn("Evolving Dark-Proteome", out_p)

    def test_balanced_m1_m2_role_proportions_and_kaist_graduation_hygiene(self):
        # Ensure both M1_Anchor and M2_Scissor Pending frontier queues are non-empty even when live 24W swarm drains one
        from base.swarm_policy import scout_compiled_pipeline_frontier_nodes
        scout_compiled_pipeline_frontier_nodes(self.conn, "kaist-colorectal-cancer-reversion", max_seeds=8, role_filter="M1_Anchor")
        scout_compiled_pipeline_frontier_nodes(self.conn, "kaist-colorectal-cancer-reversion", max_seeds=8, role_filter="M2_Scissor")
        # 1. Pinned KAIST wave must claim BOTH M1_Anchor and M2_Scissor in balanced proportion (never 100% M1 / 0% M2)
        nodes_k, _ = claim_policy_weighted_wave_nodes(
            self.conn,
            steps_per_wave=12,
            max_out_degree=128,
            node_id="test-node-rolebal",
            assigned_pipelines=["kaist-colorectal-cancer-reversion"],
        )
        m1_cnt = sum(1 for r in nodes_k if "M1_Anchor" in str(r[1]))
        m2_cnt = sum(1 for r in nodes_k if "M2_Scissor" in str(r[1]))
        self.assertGreaterEqual(m1_cnt, 4, f"Expected balanced M1_Anchor share, got {m1_cnt} vs M2={m2_cnt}")
        self.assertGreaterEqual(m2_cnt, 4, f"Expected balanced M2_Scissor share, got {m2_cnt} vs M1={m1_cnt}")

        # 2. Balanced multi-pipeline pool wave must span multiple pipelines without KAIST crowding out siblings
        nodes_pool, _ = claim_policy_weighted_wave_nodes(
            self.conn,
            steps_per_wave=32,
            max_out_degree=128,
            node_id="test-node-pool",
            assigned_pipelines=None,
        )
        distinct_fams = {
            str(r[1]).split(" ·", 1)[0]
            for r in nodes_pool
            if str(r[1]).startswith(("Pipeline Scout (", "Puzzle Retro-Feed ("))
        }
        self.assertGreaterEqual(
            len(distinct_fams),
            3,
            f"Balanced multi-pipeline wave must span >= 3 pipelines, got {distinct_fams}",
        )

        # 3. KAIST graduation must block prokaryotic plant-pathogen drift and match exact bio_domain_atlas count
        grad_blocked = graduate_pipeline_discoveries_to_atlas(
            self.conn,
            max_per_wave=4,
            explored_nodes=[
                (
                    "B0RLE5",
                    "Pipeline Scout (kaist-colorectal-cancer-reversion · M1_Anchor)",
                    "Xanthomonas campestris pv. campestris (strain B100)",
                    0.35,
                )
            ],
        )
        self.assertEqual(grad_blocked, 0, "Prokaryotic Xanthomonas TonB must not graduate into KAIST")

        pol = get_swarm_policy_state(self.conn, include_frontier_counts=True)
        kaist_pol = next(p for p in pol["pipelines"] if p["pipeline_id"] == "kaist-colorectal-cancer-reversion")
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*) FROM bio_domain_atlas
                WHERE pipeline_family = 'kaist-colorectal-cancer-reversion'
                  AND subtype = 'Swarm_Live_Discovery';
                """
            )
            exact_atlas = int(cur.fetchone()[0] or 0)
        self.assertEqual(kaist_pol["graduated_count"], exact_atlas)

    def test_no_zero_edge_starvation_across_kaist_skin_and_open_puzzles(self):
        from base.swarm_discovery import expand_dense_node, retro_feed_open_puzzle_frontier_nodes
        from base.swarm_policy import scout_compiled_pipeline_frontier_nodes

        # 1. Both KAIST roles and skin-volatile-odor-sink roles must scout fresh unexpanded seeds
        for pid in ("kaist-colorectal-cancer-reversion", "skin-volatile-odor-sink"):
            for role in ("M1_Anchor", "M2_Scissor"):
                seeds = scout_compiled_pipeline_frontier_nodes(self.conn, pid, max_seeds=6, role_filter=role)
                self.assertGreater(
                    len(seeds),
                    0,
                    f"Scouter returned 0 seeds for {pid} ({role})",
                )

        # 2. Open puzzles retro-feeding must succeed (no broken shannon_entropy SQL error) and enqueue Pending seeds
        tx_conn = psycopg.connect(DB_URI)
        try:
            pz_seeds = retro_feed_open_puzzle_frontier_nodes(
                tx_conn, max_seeds=8, target_puzzle_id="aswan-saltern-atp-potassium-osmostat"
            )
            self.assertGreater(len(pz_seeds), 0, "Open puzzle retro-feeder returned 0 seeds")

            # 3. Expanding a freshly scouted KAIST node must discover > 0 new edges (not +0 edges)
            kaist_m1 = scout_compiled_pipeline_frontier_nodes(
                self.conn, "kaist-colorectal-cancer-reversion", max_seeds=4, role_filter="M1_Anchor"
            )
            _lat_ms, inserted_edges = expand_dense_node(tx_conn, kaist_m1[0], neighbor_limit=12, ef_search=64)
            self.assertGreater(
                inserted_edges,
                0,
                f"Expected > 0 new edges when expanding scouted KAIST node {kaist_m1[0][0]}, got {inserted_edges}",
            )
        finally:
            tx_conn.close()


if __name__ == "__main__":
    unittest.main()
