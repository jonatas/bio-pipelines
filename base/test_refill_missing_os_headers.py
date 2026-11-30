#!/usr/bin/env python3
"""
Unit & Integration Tests for `refill_missing_os_headers.py` (GitHub Issue #24)
"""

import unittest
import psycopg
from base.refill_missing_os_headers import (
    DB_URI,
    format_canonical_header,
    VIRTUAL_TAXON_FALLBACKS,
)


class TestRefillMissingOsHeaders(unittest.TestCase):
    def setUp(self):
        self.spec_map = dict(VIRTUAL_TAXON_FALLBACKS)
        self.spec_map.update(
            {
                "HUMAN": ("Homo sapiens", "9606"),
                "METJA": ("Methanocaldococcus jannaschii (strain ATCC 43067 / DSM 2661 / JAL-1 / JCM 10045 / NBRC 100440)", "243232"),
                "9EURY": ("Methanobacteriota", "28890"),
                "9CREN": ("Thermoproteota", "28889"),
            }
        )

    def test_already_has_os_is_idempotent(self):
        orig = "A0A0D6JTS1_9EURY Nitrite reductase OS=Haloferax massiliensis OX=12345 PE=4 SV=1"
        self.assertEqual(format_canonical_header("A0A0D6JTS1", orig, self.spec_map, {}), orig)

    def test_mnemonic_header_resolves_species_and_taxid(self):
        raw = "1433B_HUMAN 14-3-3 protein beta/alpha"
        out = format_canonical_header("P31946", raw, self.spec_map, {})
        self.assertIn("OS=Homo sapiens OX=9606", out)
        self.assertTrue(out.startswith("1433B_HUMAN 14-3-3 protein beta/alpha"))

    def test_virtual_archaeal_mnemonic_resolves_clade(self):
        raw = "A0A2P4NVM8_9EURY DUF799"
        out = format_canonical_header("A0A2P4NVM8", raw, self.spec_map, {})
        self.assertEqual(out, "A0A2P4NVM8_9EURY DUF799 OS=Methanobacteriota OX=28890 PE=4 SV=1")

    def test_amazonzyme_bracket_tag_converted_to_os(self):
        raw = "TPI Clone FosLip3 (K. racemifer Esterase) [AmazonZyme-Organism: Ktedonobacter racemifer DSM 44963]"
        out = format_canonical_header("D6TJC3", raw, self.spec_map, {})
        self.assertIn("OS=Ktedonobacter racemifer DSM 44963 OX=485913", out)

    def test_pdb_benchmark_structure_converted_to_os(self):
        out = format_canonical_header("10GS", "PDB Structure 10GS", self.spec_map, {})
        self.assertIn("OS=Homo sapiens (PDB Structural Benchmark) OX=9606", out)

    def test_database_zero_missing_os_invariant(self):
        with psycopg.connect(DB_URI, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM proteins WHERE name NOT LIKE '%OS=%';")
                missing_cnt = cur.fetchone()[0]
                self.assertEqual(missing_cnt, 0, "Expected 0 rows in `proteins` missing `OS=` after refill")

                cur.execute(
                    """
                    SELECT
                        COUNT(*),
                        COUNT(DISTINCT split_part(split_part(name, 'OS=', 2), ' OX=', 1)),
                        COUNT(DISTINCT split_part(split_part(name, 'OS=', 2), ' ', 1))
                    FROM proteins;
                    """
                )
                tot, orgs, genera = cur.fetchone()
                self.assertGreaterEqual(tot, 2340766)
                self.assertGreaterEqual(orgs, 15000)
                self.assertGreaterEqual(genera, 5000)


if __name__ == "__main__":
    unittest.main()
