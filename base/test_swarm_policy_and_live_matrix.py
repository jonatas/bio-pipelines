#!/usr/bin/env python3
"""
Unit and end-to-end integration tests for:
  1. `base/swarm_policy.py` — User-Steered Weighted Policy Engine, Solo 100% Focus,
     Pause/Hide flags, and Eco Worker Cap (`4W` / `0W` Pause).
  2. `base/discovery_routes.py` — `/api/swarm_policy`, `/api/swarm_policy/scout`,
     and `/telemetry` Policy & Resource Allocator UI.
  3. `base/swarm_web.py` — `/?pipeline=kaist-colorectal-cancer-reversion` Live
     Pending / Exploring Matrix Expansion (`+M1 × +M2` frontier band) & Hidden
     Pipeline Filtering.
"""

import unittest

from base.swarm_policy import compute_effective_policy_shares
from base.swarm_web import app


class TestSwarmPolicyAndLiveMatrix(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_compute_effective_policy_shares_weighted_and_eco_caps(self):
        pipes = [
            {"pipeline_id": "kaist", "weight": 80, "is_paused": False, "is_hidden": False},
            {"pipeline_id": "ptfe", "weight": 20, "is_paused": False, "is_hidden": False},
            {"pipeline_id": "paused_one", "weight": 90, "is_paused": True, "is_hidden": False},
            {"pipeline_id": "hidden_one", "weight": 90, "is_paused": False, "is_hidden": True},
        ]
        res = compute_effective_policy_shares(
            {"fallback_share_pct": 10, "fallback_max_workers": 4, "solo_pipeline_id": None},
            pipes,
            total_wave_steps=100,
        )
        self.assertIsNone(res["effective_worker_cap"])
        self.assertEqual(res["fallback_wave_quota"], 10)
        by_id = {p["pipeline_id"]: p for p in res["pipelines"]}
        self.assertEqual(by_id["kaist"]["wave_quota"], 72)
        self.assertEqual(by_id["ptfe"]["wave_quota"], 18)
        self.assertEqual(by_id["paused_one"]["wave_quota"], 0)
        self.assertEqual(by_id["hidden_one"]["wave_quota"], 0)

        # Solo focus gives 100% to target and 0% to fallback
        solo_res = compute_effective_policy_shares(
            {"fallback_share_pct": 15, "fallback_max_workers": 4, "solo_pipeline_id": "kaist"},
            pipes,
            total_wave_steps=72,
        )
        by_solo = {p["pipeline_id"]: p for p in solo_res["pipelines"]}
        self.assertEqual(by_solo["kaist"]["effective_share_pct"], 100.0)
        self.assertEqual(by_solo["kaist"]["wave_quota"], 72)
        self.assertEqual(solo_res["fallback_wave_quota"], 0)

        # All paused + 10% fallback -> steps down to 4W Eco Floor
        all_paused = [dict(p, is_paused=True) for p in pipes]
        eco_res = compute_effective_policy_shares(
            {"fallback_share_pct": 10, "fallback_max_workers": 4, "solo_pipeline_id": None},
            all_paused,
            total_wave_steps=72,
        )
        self.assertEqual(eco_res["effective_worker_cap"], 4)

        # All paused + 0% fallback -> 0W Idle Pause
        zero_res = compute_effective_policy_shares(
            {"fallback_share_pct": 0, "fallback_max_workers": 4, "solo_pipeline_id": None},
            all_paused,
            total_wave_steps=72,
        )
        self.assertEqual(zero_res["effective_worker_cap"], 0)
        self.assertEqual(zero_res["fallback_wave_quota"], 0)

    def test_api_swarm_policy_mutations_and_restore(self):
        r0 = self.client.get("/api/swarm_policy")
        self.assertEqual(r0.status_code, 200)
        d0 = r0.get_json()
        kinds = {p["pipeline_kind"] for p in d0["pipelines"]}
        self.assertIn("compiled_4_of_4", kinds)
        self.assertIn("open_puzzle", kinds)

        # Test Solo 100% focus on KAIST and restore
        r_solo = self.client.post(
            "/api/swarm_policy",
            json={"action": "set_solo", "pipeline_id": "kaist-colorectal-cancer-reversion"},
        )
        self.assertEqual(r_solo.status_code, 200)
        d_solo = r_solo.get_json()
        self.assertEqual(d_solo["solo_pipeline_id"], "kaist-colorectal-cancer-reversion")

        r_clear = self.client.post(
            "/api/swarm_policy",
            json={"action": "clear_solo", "restore_weights": True},
        )
        self.assertEqual(r_clear.status_code, 200)
        self.assertIsNone(r_clear.get_json()["solo_pipeline_id"])

        # Test hiding and unhiding corn-stover-bran
        r_hide = self.client.post(
            "/api/swarm_policy",
            json={"action": "update_pipeline", "pipeline_id": "corn-stover-bran", "is_hidden": True},
        )
        self.assertEqual(r_hide.status_code, 200)
        p_corn = next(p for p in r_hide.get_json()["pipelines"] if p["pipeline_id"] == "corn-stover-bran")
        self.assertTrue(p_corn["is_hidden"])
        self.assertEqual(p_corn["effective_share_pct"], 0.0)

        # Restore corn-stover-bran visibility
        self.client.post(
            "/api/swarm_policy",
            json={"action": "update_pipeline", "pipeline_id": "corn-stover-bran", "is_hidden": False, "is_paused": False},
        )

    def test_kaist_live_matrix_expansion_and_telemetry_ui(self):
        r_scout = self.client.post(
            "/api/swarm_policy/scout",
            json={"pipeline_id": "kaist-colorectal-cancer-reversion", "max_seeds": 8},
        )
        self.assertEqual(r_scout.status_code, 200)

        r_kaist = self.client.get("/api/swarm?pipeline=kaist-colorectal-cancer-reversion")
        self.assertEqual(r_kaist.status_code, 200)
        dk = r_kaist.get_json()
        self.assertIn("policy_status", dk)
        ps = dk["policy_status"]
        self.assertEqual(ps["pipeline_id"], "kaist-colorectal-cancer-reversion")
        self.assertGreater(ps["frontier_anchor_count"] + ps["frontier_scissor_count"], 0)

        states = {a.get("swarm_state") for a in dk["anchors"]} | {s.get("swarm_state") for s in dk["scissors"]}
        self.assertTrue(bool(states & {"pending", "exploring"}))

        r_tel = self.client.get("/telemetry")
        self.assertEqual(r_tel.status_code, 200)
        html_tel = r_tel.get_data(as_text=True)
        self.assertIn("id=\"policy-allocator-section\"", html_tel)
        self.assertIn("pol-range", html_tel)
        self.assertIn("switch", html_tel)


if __name__ == "__main__":
    unittest.main()
