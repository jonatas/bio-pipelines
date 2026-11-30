#!/usr/bin/env python3
"""
Unit and database integration tests for Issue #26:
  `base/ingest_eu_uniprot_extremophile_clades.py`
"""

import unittest
import psycopg

from base.ingest_eu_uniprot_extremophile_clades import (
    DB_URI,
    EXTREMOPHILE_CLADE_QUERIES,
    compute_sequence_embedding_1280,
    parse_uniprot_fasta,
)


SAMPLE_FASTA = """\
>sp|B9K712|IYD_THENN Iodotyrosine deiodinase OS=Thermotoga neapolitana (strain ATCC 49049 / DSM 4359) OX=309803 GN=IYD PE=1 SV=1
MKMLYDLAKKRKTVRRFKKEKPPLEDLIYSLKVANEAPSGMNAQPWRFLIVEDEKLKGQI
RRVCERSEKTFYENVRGRLKEWLDEKRFTWRKPFLKEAPYLLLVFSEKSAPYSRESVWLA
>tr|A0A123XYZ9|A0A123XYZ9_ACIFE Rusticyanin outer-membrane copper anchor OS=Acidithiobacillus ferrooxidans OX=920 GN=rusA PE=3 SV=1
MKKLLVAAALVAGSVAFAAGTLDVKPGTATITLNHGKTVAVMFEGAAHPGLAGMKVTVKK
>tr|SHORT1|SHORT_NOPE Too short peptide OS=Thermus aquaticus OX=271 PE=4 SV=1
MKKLLVAAALV
"""


class TestEuUniprotExtremophileClades(unittest.TestCase):
    def test_compute_sequence_embedding_1280_dimensions(self):
        emb_str = compute_sequence_embedding_1280(
            "MKMLYDLAKKRKTVRRFKKEKPPLEDLIYSLKVANEAPSGMNAQPWRFLIVEDEKLKGQI"
        )
        self.assertTrue(emb_str.startswith("["))
        self.assertTrue(emb_str.endswith("]"))
        vals = [float(x) for x in emb_str[1:-1].split(",")]
        self.assertEqual(len(vals), 1280)
        self.assertTrue(all(0.0 <= v <= 1.0 for v in vals))

    def test_parse_uniprot_fasta_extracts_os_ox_and_filters_short(self):
        records = parse_uniprot_fasta(SAMPLE_FASTA)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["uniprot_id"], "B9K712")
        self.assertIn("OS=Thermotoga neapolitana", records[0]["name"])
        self.assertEqual(records[0]["ox_id"], "309803")
        self.assertEqual(records[1]["uniprot_id"], "A0A123XYZ9")
        self.assertEqual(records[1]["organism"], "Acidithiobacillus ferrooxidans")
        self.assertEqual(records[1]["ox_id"], "920")

    def test_clade_queries_cover_all_target_extremophile_consortia(self):
        clade_ids = {c["clade_id"] for c in EXTREMOPHILE_CLADE_QUERIES}
        self.assertIn("thermoacidophile_bioleaching_bacteria", clade_ids)
        self.assertIn("sulfolobales_bioleaching_anchors", clade_ids)
        self.assertIn("hyperthermophile_hgt_bacteria", clade_ids)
        self.assertIn("radioresistant_thermus_deinococcus", clade_ids)
        self.assertIn("hypersaline_salinibacter_halomonas", clade_ids)
        self.assertIn("xenobiotic_dehalogenase_petase_bacteria", clade_ids)
        self.assertIn("soda_lake_duf5816_gnat_chitin_sinks", clade_ids)
        self.assertIn("haloferax_nitrite_no_sensors_and_gggp", clade_ids)

    def test_database_has_ingested_extremophile_bacterial_clades_and_hgt_edges(self):
        with psycopg.connect(DB_URI) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM proteins
                    WHERE split_part(split_part(name, 'OS=', 2), ' ', 1) IN (
                        'Acidithiobacillus', 'Thermotoga', 'Aquifex', 'Deinococcus',
                        'Thermus', 'Salinibacter', 'Halomonas'
                    );
                    """
                )
                extremophile_bacteria_count = cur.fetchone()[0]
                self.assertGreater(extremophile_bacteria_count, 500)

                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM (
                        SELECT 1
                        FROM orphan_discoveries
                        WHERE family_name LIKE 'EU-UniProt HGT (%'
                           OR family_name LIKE 'Puzzle Retro-Feed (%'
                        LIMIT 50
                    ) s;
                    """
                )
                hgt_and_puzzle_edges = cur.fetchone()[0]
                self.assertGreater(hgt_and_puzzle_edges, 20)


if __name__ == "__main__":
    unittest.main()
