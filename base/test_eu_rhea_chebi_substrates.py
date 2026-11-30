#!/usr/bin/env python3
"""
Unit & Integration Tests for SIB Rhea, EMBL-EBI ChEBI & SwissLipids Substrate Atlas (GitHub Issue #29)
"""

import unittest
import psycopg
from base.ingest_eu_rhea_chebi_substrates import (
    DB_URI,
    EU_RHEA_CHEBI_SWISSLIPIDS_SUBSTRATES,
)


class TestEuRheaChebiSubstrates(unittest.TestCase):
    def test_substrate_catalog_coverage(self):
        families = {row[0] for row in EU_RHEA_CHEBI_SWISSLIPIDS_SUBSTRATES}
        required = {
            "aswan-saltern-atp-potassium-osmostat",
            "human-gut-nitrite-ammonia-detox",
            "pfas-short-chain-c4-mineralization",
            "soda-lake-acetyl-chitin-upcycling",
            "uranium-ewaste-acid-bioleaching",
            "mediterranean-brine-archaeol-nanoliposome",
            "soda-lake-archaeosine-trna-hyperthermoshield",
            "soda-lake-thiooxidans-saccharopine-bioplastic",
            "Dark Proteome Island",
            "Dark Proteome DUF Island",
            "Extremophile Pass-6 Ring",
            "Extremophile Pass-8 Ring",
        }
        self.assertTrue(required.issubset(families))

    def test_database_substrates_and_fastscan_populated(self):
        with psycopg.connect(DB_URI, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        COUNT(*) AS total_substrates,
                        COUNT(*) FILTER (WHERE mw IS NULL OR sketch_lo IS NULL OR ecfp_words IS NULL) AS missing_fastscan
                    FROM swarm_enzyme_substrates;
                    """
                )
                tot, missing_fs = cur.fetchone()
                self.assertGreaterEqual(tot, 280, "Expected >= 280 indexed SIB Rhea / ChEBI / SwissLipids substrates")
                self.assertEqual(missing_fs, 0, "All substrates must have 9-prop descriptors and 2-level Fastscan ECFP4 sketches")

    def test_rangefinder_edges_have_substrate_compatibility_scored(self):
        with psycopg.connect(DB_URI, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        COUNT(*) FILTER (WHERE rf_score IS NOT NULL) AS total_rf,
                        COUNT(*) FILTER (WHERE rf_score IS NOT NULL AND rf_substrate_match IS NULL) AS unscored_sub
                    FROM orphan_discoveries
                    WHERE rf_score IS NOT NULL;
                    """
                )
                tot_rf, unscored = cur.fetchone()
                self.assertGreaterEqual(tot_rf, 8000)
                self.assertEqual(unscored, 0, "Expected 100% of 3D RangeFinder edges to have rf_substrate_match scored")


if __name__ == "__main__":
    unittest.main()
