#!/usr/bin/env python3
"""
Unit and integration tests verifying that the newly ingested European datasets:
  - Issue #24 (`OS=... OX=...` header refill)
  - Issue #26 (EMBL-EBI UniProtKB Extremophile Bacterial & Archaeal HGT Clades)
  - Issue #29 (SIB Rhea, ChEBI & SwissLipids Reaction-Substrate Atlas)
  - Issue #32 (EMBL-EBI PDBe M-CSA 3D Catalytic Triad & Metal-Binding Templates)
are integrated across:
  1. `bio_domain_atlas` & `/api/swarm` (Pipelines view)
  2. `/api/hub_cards` & `_build_poke_card_profile` (Cards Arena head-to-head comparison)
"""

import unittest
import psycopg

from base.swarm_web import app
from base.sync_eu_pipeline_atlas import DB_URI


class TestEuPipelineAndCardsIntegration(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_bio_domain_atlas_contains_eu_extremophile_bacterial_clades(self):
        with psycopg.connect(DB_URI) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COUNT(*), COUNT(DISTINCT organism_name)
                    FROM bio_domain_atlas
                    WHERE subtype LIKE 'EU_UniProt_HGT_%';
                    """
                )
                hgt_rows, hgt_orgs = cur.fetchone()
                self.assertGreater(hgt_rows, 1000)
                self.assertGreater(hgt_orgs, 15)

    def test_api_swarm_includes_eu_rhea_chebi_and_mcsa_enrichment(self):
        resp = self.client.get("/api/swarm?pipeline=ptfe-to-bioceramic")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIn("phase_validation", data)
        pv = data["phase_validation"]
        self.assertIn("eu_enrichment", pv)
        eu = pv["eu_enrichment"]
        self.assertTrue(str(eu.get("rhea_id", "")).startswith("RHEA:"))
        self.assertTrue(str(eu.get("chebi_id", "")).startswith("CHEBI:"))
        self.assertIsNotNone(eu.get("mcsa_id"))
        self.assertTrue(len(str(eu.get("mcsa_triad_signature", ""))) > 3)
        self.assertTrue(len(str(eu.get("mcsa_metal_cofactor", ""))) > 3)

    def test_api_hub_cards_exposes_8th_mcsa_axis_and_rhea_chebi_substrate(self):
        resp = self.client.get("/api/hub_cards?org_cap=5&match_cap=5")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        hubs = data.get("hubs") or []
        self.assertGreater(len(hubs), 0)

        h0 = hubs[0]
        hub_card = h0["hub_card"]
        self.assertIn("mcsa_id", hub_card)
        self.assertIn("mcsa_triad_signature", hub_card)
        self.assertIn("mcsa_metal_cofactor", hub_card)
        self.assertIn("mcsa_cath_id", hub_card)
        self.assertIn("tax_domain", hub_card)
        self.assertIn("mcsa_catalytic_triad", hub_card["stats"])
        self.assertIsNotNone(hub_card.get("substrate"))
        self.assertTrue(str(hub_card["substrate"].get("rhea_id", "")).startswith("RHEA:"))
        self.assertTrue(str(hub_card["substrate"].get("chebi_id", "")).startswith("CHEBI:"))

        matches = h0.get("matches") or []
        self.assertGreater(len(matches), 0)
        m0 = matches[0]
        self.assertIn("mcsa_conserved", m0["pair_metrics"])
        self.assertIn("cross_domain_hgt", m0["pair_metrics"])
        self.assertIn("mcsa_catalytic_triad", m0["head_to_head"]["axes"])


if __name__ == "__main__":
    unittest.main()
