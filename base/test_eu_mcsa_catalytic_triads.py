#!/usr/bin/env python3
"""
Unit and database integration tests for Issue #32:
  `base/ingest_eu_mcsa_catalytic_triads.py`
"""

import unittest
import psycopg

from base.ingest_eu_mcsa_catalytic_triads import (
    CURATED_EXTREMOPHILE_MCSA_TEMPLATES,
    DB_URI,
    infer_metal_cofactor,
    parse_mcsa_api_entry,
)


SAMPLE_MCSA_ENTRY = {
    "mcsa_id": 1,
    "enzyme_name": "glutamate racemase",
    "reference_uniprot_id": "P56868",
    "all_ecs": ["5.1.1.3"],
    "residues": [
        {
            "mcsa_id": 1,
            "roles_summary": "activator, proton acceptor",
            "residue_chains": [
                {
                    "pdb_id": "1b73",
                    "code": "Asp",
                    "auth_resid": 7,
                    "domain_cath_id": "3.40.50.1860",
                }
            ],
        },
        {
            "mcsa_id": 1,
            "roles_summary": "nucleophile, proton donor",
            "residue_chains": [
                {
                    "pdb_id": "1b73",
                    "code": "Cys",
                    "auth_resid": 73,
                    "domain_cath_id": "3.40.50.1860",
                }
            ],
        },
        {
            "mcsa_id": 1,
            "roles_summary": "proton acceptor, general base",
            "residue_chains": [
                {
                    "pdb_id": "1b73",
                    "code": "Cys",
                    "auth_resid": 184,
                    "domain_cath_id": "3.40.50.1860",
                }
            ],
        },
    ],
}


class TestEuMcsaCatalyticTriads(unittest.TestCase):
    def test_parse_mcsa_api_entry_extracts_triad_and_cath(self):
        parsed = parse_mcsa_api_entry(SAMPLE_MCSA_ENTRY)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["mcsa_id"], 1)
        self.assertEqual(parsed["enzyme_name"], "glutamate racemase")
        self.assertEqual(parsed["reference_uniprot_id"], "P56868")
        self.assertEqual(parsed["reference_pdb_id"], "1b73")
        self.assertEqual(parsed["cath_id"], "3.40.50.1860")
        self.assertEqual(parsed["catalytic_triad_signature"], "Asp7-Cys73-Cys184")
        self.assertEqual(parsed["residue_codes"], ["ASP", "CYS", "CYS"])

    def test_infer_metal_cofactor_identifies_iron_sulfur_and_ser_his_asp(self):
        fe_s = infer_metal_cofactor(
            "ferredoxin oxidoreductase",
            "metal ligand, electron transfer",
            ["CYS", "CYS", "CYS", "CYS"],
        )
        self.assertIn("4Fe-4S", fe_s)

        triad = infer_metal_cofactor(
            "alpha-beta hydrolase",
            "nucleophile, general base",
            ["SER", "HIS", "ASP"],
        )
        self.assertEqual(triad, "Ser-His-Asp Nucleophilic Triad")

    def test_curated_extremophile_templates_cover_all_puzzle_mechanisms(self):
        ids = {t["mcsa_id"] for t in CURATED_EXTREMOPHILE_MCSA_TEMPLATES}
        self.assertTrue({9001, 9002, 9003, 9004, 9005, 9006, 9007, 9008}.issubset(ids))

    def test_database_has_mcsa_templates_and_annotated_3d_pockets(self):
        with psycopg.connect(DB_URI) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM swarm_mcsa_catalytic_templates;")
                template_cnt = cur.fetchone()[0]
                self.assertGreaterEqual(template_cnt, 100)

                cur.execute(
                    """
                    SELECT
                        COUNT(*) FILTER (WHERE mcsa_id IS NOT NULL AND mcsa_triad_signature IS NOT NULL),
                        COUNT(*)
                    FROM swarm_pocket_ranges;
                    """
                )
                annotated_pockets, total_pockets = cur.fetchone()
                self.assertGreater(total_pockets, 0)
                self.assertEqual(annotated_pockets, total_pockets)


if __name__ == "__main__":
    unittest.main()
