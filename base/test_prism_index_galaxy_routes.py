#!/usr/bin/env python3
"""
Integration tests for the PRISM Raw 8KB Index 3D Observatory (`/prism-galaxy`),
3D Spectral MDS manifold endpoint (`/api/prism_index_galaxy`), and zero-heap-read
`POPCNT` cluster drill-down + Walsh-Hadamard pocket syndrome API (`/api/prism_cluster/<id>`).
"""

import unittest
from base.swarm_web import app


class TestPrismIndexGalaxyObservatory(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_prism_galaxy_html_landmarks_and_accessibility(self):
        resp = self.client.get("/prism-galaxy")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("PRISM Raw 8KB Index Observatory", html)
        self.assertIn('id="prism-3d-canvas"', html)
        self.assertIn('closedby="any"', html)
        self.assertIn('aria-live="polite"', html)
        self.assertIn("content-visibility: auto", html)
        self.assertIn("contentvisibilityautostatechange", html)

    def test_api_prism_index_galaxy_decodes_metapage_centroids_and_soar_bridges(self):
        resp = self.client.get("/api/prism_index_galaxy")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIn("meta", data)
        meta = data["meta"]
        self.assertEqual(meta["magic_hex"], "0x50524907")
        self.assertEqual(meta["dim"], 1280)
        self.assertEqual(meta["nlist"], 9216)
        self.assertEqual(len(data["l0_nodes"]), 96)
        self.assertGreater(len(data["l1_nodes"]), 500)
        self.assertGreater(len(data["soar_bridges"]), 20)

    def test_api_prism_cluster_drilldown_projects_members_and_walsh_pockets(self):
        resp = self.client.get("/api/prism_cluster/2114?partner_id=2785")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["cluster_id"], 2114)
        self.assertGreater(data["member_count"], 50)
        self.assertGreaterEqual(data["bridge_count"], 1)
        self.assertIsNotNone(data["pocket_walsh"])
        self.assertEqual(len(data["pocket_walsh"]["axes"]), 6)
        sample = data["members"][0]
        for key in ("pos_x", "pos_y", "pos_z", "radial_dist", "uniprot_id", "ctid"):
            self.assertIn(key, sample)


if __name__ == "__main__":
    unittest.main()
