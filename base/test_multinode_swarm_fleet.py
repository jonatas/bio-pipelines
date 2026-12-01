import os
import unittest
import psycopg

from base.swarm_discovery import AdaptiveLatencyGovernor
from base.swarm_policy import (
    VALID_NODE_ASPECTS,
    VALID_WORKER_CEILINGS,
    claim_policy_weighted_wave_nodes,
    ensure_swarm_policy_tables,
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
        # Ensure balanced active policy so shared-pool nodes have active pipelines to claim
        update_swarm_policy(self.conn, {"action": "preset", "preset": "balanced"})
        self.client = app.test_client()

    def tearDown(self):
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE orphan_discoveries od
                SET status = 'Pending'
                FROM swarm_node_leases snl
                WHERE od.orphan_id = snl.orphan_id
                  AND od.status = 'Exploring'
                  AND snl.node_id IN ('test-node-kaist', 'test-node-pool', 'test-node-cfg');
                """
            )
            cur.execute(
                "DELETE FROM swarm_node_leases WHERE node_id IN ('test-node-kaist', 'test-node-pool', 'test-node-cfg');"
            )
            cur.execute(
                "DELETE FROM swarm_research_nodes WHERE node_id IN ('test-node-kaist', 'test-node-pool', 'test-node-cfg');"
            )
            cur.execute(
                "UPDATE swarm_checkpoint SET last_3d_backfill_id = %s WHERE id = 1;",
                (self.orig_3d_cursor,),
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


if __name__ == "__main__":
    unittest.main()
