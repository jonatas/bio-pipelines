import os
import re
import subprocess
import unittest
import psycopg

from base.swarm_policy import ensure_swarm_policy_tables
from base.swarm_web import app

DB_URI = os.getenv("PG_BIO_URL", "postgresql://jonatas@localhost:28818/bio_demo")


class TestSwarmHealthWatchdog(unittest.TestCase):
    def setUp(self):
        self.conn = psycopg.connect(DB_URI, autocommit=True)
        ensure_swarm_policy_tables(self.conn)
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT weight, is_paused, is_hidden, graduated_count FROM swarm_pipeline_policies WHERE pipeline_id = 'ptfe-to-bioceramic';"
            )
            self.orig_ptfe = cur.fetchone()
        self.client = app.test_client()

    def tearDown(self):
        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM swarm_research_nodes WHERE node_id = 'test-bad-pin-node';")
            if self.orig_ptfe:
                cur.execute(
                    """
                    UPDATE swarm_pipeline_policies
                    SET weight = %s,
                        is_paused = %s,
                        is_hidden = %s,
                        graduated_count = COALESCE((
                            SELECT COUNT(*) FROM bio_domain_atlas
                            WHERE pipeline_family = 'ptfe-to-bioceramic' AND subtype = 'Swarm_Live_Discovery'
                        ), 0)
                    WHERE pipeline_id = 'ptfe-to-bioceramic';
                    """,
                    self.orig_ptfe[:3],
                )
        self.conn.close()

    def test_health_endpoint_structure_and_pg_kernel_probe(self):
        resp = self.client.get("/health?fresh=1")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIn(data["status"], ("healthy", "attention", "warning", "critical"))
        self.assertGreaterEqual(data["health_score"], 0)
        self.assertLessEqual(data["health_score"], 100)
        self.assertEqual(data["counts"]["total"], 10)
        self.assertEqual(len(data["checks"]), 10)
        self.assertGreaterEqual(len(data["pipeline_audit"]), 11)

        pg_chk = next(c for c in data["checks"] if c["id"] == "pg_engine_and_pool")
        self.assertEqual(pg_chk["status"], "healthy")
        self.assertGreater(pg_chk["metrics"]["pg_bio_rust_functions"], 200)

        cg_chk = next(c for c in data["checks"] if c["id"] == "cellgemma_virtual_cell_gate")
        self.assertEqual(cg_chk["status"], "healthy")
        self.assertEqual(cg_chk["metrics"]["validated_pipelines"], 12)

    def test_detects_and_remediates_misconfigurations_and_drift(self):
        # Inject 3 synthetic issues:
        # 1) Node pinned to unknown pipeline
        # 2) Inflated graduated_count = 99999 on ptfe-to-bioceramic
        # 3) Unpaused pipeline with weight = 0
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO swarm_research_nodes (
                    node_id, hostname, pid, role_aspect, assigned_pipelines, max_workers,
                    desired_state, current_workers, current_mode, started_at, last_heartbeat_at
                ) VALUES (
                    'test-bad-pin-node', 'test-host', 99999, 'pipeline_scout',
                    ARRAY['unknown-bogus-pipeline'], 16, 'running', 8, 'PINNED_8W',
                    NOW() - INTERVAL '5 minutes', NOW() - INTERVAL '5 minutes'
                )
                ON CONFLICT (node_id) DO UPDATE
                SET assigned_pipelines = ARRAY['unknown-bogus-pipeline'],
                    last_heartbeat_at = NOW() - INTERVAL '5 minutes';
                """
            )
            cur.execute(
                """
                UPDATE swarm_pipeline_policies
                SET weight = 0, is_paused = FALSE, is_hidden = FALSE, graduated_count = 99999
                WHERE pipeline_id = 'ptfe-to-bioceramic';
                """
            )

        resp_bad = self.client.get("/health?fresh=1")
        self.assertEqual(resp_bad.status_code, 200)
        bad = resp_bad.get_json()
        by_id = {c["id"]: c for c in bad["checks"]}

        self.assertEqual(by_id["fleet_nodes_and_pins"]["status"], "warning")
        self.assertEqual(by_id["policy_and_focus_config"]["status"], "warning")
        self.assertEqual(by_id["graduation_and_taxonomy"]["status"], "warning")

        # Execute 1-click Auto-Heal Safe Issues
        heal_resp = self.client.post("/api/health/remediate", json={"action": "heal_all_safe"})
        self.assertEqual(heal_resp.status_code, 200)
        healed_payload = heal_resp.get_json()
        self.assertEqual(healed_payload["status"], "ok")
        healed = healed_payload["health"]
        healed_by_id = {c["id"]: c for c in healed["checks"]}

        self.assertEqual(healed_by_id["fleet_nodes_and_pins"]["status"], "healthy")
        self.assertEqual(healed_by_id["graduation_and_taxonomy"]["status"], "healthy")

        with self.conn.cursor() as cur:
            cur.execute("SELECT weight, graduated_count FROM swarm_pipeline_policies WHERE pipeline_id = 'ptfe-to-bioceramic';")
            w_after, g_after = cur.fetchone()
            self.assertGreater(int(w_after), 0)
            self.assertNotEqual(int(g_after), 99999)

    def test_telemetry_embeds_watchdog_and_valid_js(self):
        resp = self.client.get("/telemetry")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn('id="health-watchdog-section"', html)
        self.assertIn('id="top-health-pill"', html)
        self.assertIn('id="health-pipe-drawer"', html)
        self.assertIn('/api/health/remediate', html)

        scripts = re.findall(r"<script>(.*?)</script>", html, flags=re.S)
        self.assertGreaterEqual(len(scripts), 1)
        for idx, sc in enumerate(scripts):
            proc = subprocess.run(
                ["node", "--input-type=commonjs", "-c"],
                input=sc.encode("utf-8"),
                capture_output=True,
            )
            self.assertEqual(
                proc.returncode,
                0,
                msg=f"Inline JS syntax error in /telemetry script #{idx}: {proc.stderr.decode()}",
            )


if __name__ == "__main__":
    unittest.main()
