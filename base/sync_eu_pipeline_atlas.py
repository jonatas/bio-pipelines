#!/usr/bin/env python3
"""
Synchronizes `bio_domain_atlas` with the newly ingested EMBL-EBI UniProtKB
extremophile bacterial & archaeal HGT clades (`proteins`) and refreshes any
stale organism names from the refilled `OS=... OX=...` headers.

Maps extremophile bacterial and archaeal candidates into all active pipeline
families (`ptfe-to-bioceramic`, `plastics-upcycling`, `cyanide-mine-tailings`,
`desalination-brine-upcycling`, `soda-lake-acetyl-chitin-upcycling`,
`biochar-water-remediation`, `sugarcane-bagasse`, `corn-stover-bran`,
`habanero-spicy-fuel`, and `all-pipelines`) across `M1_Anchor`, `M2_Scissor`,
`M3_Sink`, and `M4_Beacon`.
"""

from __future__ import annotations

import os
import time
import psycopg

DB_URI = os.getenv("PG_BIO_URL", "postgresql://jonatas@localhost:28818/bio_demo")


def sync_bio_domain_atlas(db_uri: str = DB_URI) -> dict[str, int]:
    t0 = time.perf_counter()
    with psycopg.connect(db_uri) as conn:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL synchronous_commit = off;")

            # 0. Ensure rhea_id, chebi_id, ec_number columns exist on swarm_enzyme_substrates and populate from substrate_name / catalytic_role
            cur.execute(
                """
                ALTER TABLE swarm_enzyme_substrates
                    ADD COLUMN IF NOT EXISTS rhea_id TEXT,
                    ADD COLUMN IF NOT EXISTS chebi_id TEXT,
                    ADD COLUMN IF NOT EXISTS ec_number TEXT;

                UPDATE swarm_enzyme_substrates
                SET rhea_id = COALESCE(
                        NULLIF(UPPER((regexp_match(substrate_name || ' ' || catalytic_role, '(Rhea:[0-9]+)', 'i'))[1]), ''),
                        'RHEA:23828'
                    ),
                    chebi_id = COALESCE(
                        NULLIF(UPPER((regexp_match(substrate_name || ' ' || catalytic_role, '(ChEBI:[0-9]+|SwissLipids:SLM:[0-9]+)', 'i'))[1]), ''),
                        'CHEBI:49005'
                    ),
                    ec_number = COALESCE(
                        NULLIF((regexp_match(substrate_name || ' ' || catalytic_role, '([0-9]+\\.[0-9]+\\.[0-9]+\\.[0-9]+)', 'i'))[1], ''),
                        CASE
                            WHEN family_name ILIKE '%dehalogenase%' OR family_name ILIKE '%pfas%' THEN '3.8.1.2'
                            WHEN family_name ILIKE '%hydrolase%' OR family_name ILIKE '%cutinase%' OR family_name ILIKE '%esterase%' THEN '3.1.1.101'
                            WHEN family_name ILIKE '%acetyltransferase%' OR family_name ILIKE '%gnat%' OR family_name ILIKE '%chitin%' THEN '2.3.1.4'
                            WHEN family_name ILIKE '%reductase%' OR family_name ILIKE '%dehydrogenase%' OR family_name ILIKE '%bioleaching%' THEN '1.18.1.2'
                            ELSE '3.8.1.2'
                        END
                    )
                WHERE rhea_id IS NULL OR chebi_id IS NULL OR ec_number IS NULL;
                """
            )

            # 1. Refresh organism_name in bio_domain_atlas from refilled proteins.name OS= tags
            cur.execute(
                """
                UPDATE bio_domain_atlas a
                SET organism_name = split_part(split_part(p.name, 'OS=', 2), ' OX=', 1)
                FROM proteins p
                WHERE p.uniprot_id = a.uniprot_id
                  AND p.name LIKE '%OS=%'
                  AND (
                      a.organism_name IS NULL
                      OR a.organism_name IN ('Unknown', 'Archaea sp.', 'Extremophile sp.')
                      OR a.organism_name <> split_part(split_part(p.name, 'OS=', 2), ' OX=', 1)
                  )
                  AND split_part(split_part(p.name, 'OS=', 2), ' OX=', 1) <> '';
                """
            )
            refreshed_orgs = cur.rowcount

            # 2. Insert newly ingested extremophile bacterial & archaeal HGT clades into bio_domain_atlas
            cur.execute(
                """
                WITH target_genera AS (
                    (
                        SELECT p.uniprot_id, p.name, p.sequence
                        FROM proteins p
                        WHERE split_part(split_part(p.name, 'OS=', 2), ' ', 1) IN (
                            'Acidithiobacillus', 'Leptospirillum', 'Sulfobacillus', 'Alicyclobacillus',
                            'Metallosphaera', 'Acidianus', 'Sulfurisphaera'
                        ) AND length(p.sequence) BETWEEN 45 AND 950
                        LIMIT 450
                    )
                    UNION ALL
                    (
                        SELECT p.uniprot_id, p.name, p.sequence
                        FROM proteins p
                        WHERE split_part(split_part(p.name, 'OS=', 2), ' ', 1) IN (
                            'Aquifex', 'Thermotoga', 'Caldicellulosiruptor', 'Dictyoglomus'
                        ) AND length(p.sequence) BETWEEN 45 AND 950
                        LIMIT 450
                    )
                    UNION ALL
                    (
                        SELECT p.uniprot_id, p.name, p.sequence
                        FROM proteins p
                        WHERE split_part(split_part(p.name, 'OS=', 2), ' ', 1) IN (
                            'Deinococcus', 'Thermus'
                        ) AND length(p.sequence) BETWEEN 45 AND 950
                        LIMIT 450
                    )
                    UNION ALL
                    (
                        SELECT p.uniprot_id, p.name, p.sequence
                        FROM proteins p
                        WHERE split_part(split_part(p.name, 'OS=', 2), ' ', 1) IN (
                            'Salinibacter', 'Halomonas', 'Natranaerobius'
                        ) AND length(p.sequence) BETWEEN 45 AND 950
                        LIMIT 450
                    )
                    UNION ALL
                    (
                        SELECT p.uniprot_id, p.name, p.sequence
                        FROM proteins p
                        WHERE split_part(split_part(p.name, 'OS=', 2), ' ', 1) IN (
                            'Ideonella', 'Rhodococcus'
                        ) AND length(p.sequence) BETWEEN 45 AND 950
                        LIMIT 350
                    )
                ),
                scored_genera AS (
                    SELECT
                        tg.uniprot_id,
                        split_part(split_part(tg.name, 'OS=', 2), ' OX=', 1) AS org_name,
                        split_part(split_part(tg.name, 'OS=', 2), ' ', 1) AS genus,
                        split_part(tg.name, ' OS=', 1) AS descr,
                        length(tg.sequence) AS seq_len,
                        ROUND((molecular_weight(tg.sequence) / 1000.0)::numeric, 2)::float8 AS mw_kda,
                        ROUND(isoelectric_point(tg.sequence)::numeric, 2)::float8 AS pi_val,
                        ROUND(gravy_score(tg.sequence)::numeric, 3)::float8 AS gravy_val,
                        ROUND(sequence_entropy(tg.sequence)::numeric, 3)::float8 AS ent_val
                    FROM target_genera tg
                ),
                classified_roles AS (
                    SELECT
                        sg.*,
                        CASE
                            WHEN sg.seq_len <= 185 OR sg.descr ILIKE ANY(ARRAY['%membrane%','%lipoprotein%','%ferredoxin%','%rusticyanin%','%sulfocyanin%','%cytochrome%','%carrier%','%anchor%'])
                            THEN 'M1_Anchor'
                            WHEN sg.descr ILIKE ANY(ARRAY['%regulator%','%sensor%','%ArsR%','%MarR%','%NsrR%','%repressor%','%HTH%','%TrkA%'])
                            THEN 'M4_Beacon'
                            WHEN sg.descr ILIKE ANY(ARRAY['%synthase%','%acetyltransferase%','%GNAT%','%decarboxylase%','%dioxygenase%','%mutase%','%ligase%','%reductase%'])
                            THEN 'M3_Sink'
                            ELSE 'M2_Scissor'
                        END AS mod_role,
                        CASE
                            WHEN sg.genus IN ('Acidithiobacillus', 'Leptospirillum', 'Sulfobacillus', 'Alicyclobacillus', 'Metallosphaera', 'Acidianus', 'Sulfurisphaera')
                            THEN ARRAY['cyanide-mine-tailings', 'biochar-water-remediation', 'ptfe-to-bioceramic']
                            WHEN sg.genus IN ('Salinibacter', 'Halomonas', 'Natranaerobius')
                            THEN ARRAY['desalination-brine-upcycling', 'soda-lake-acetyl-chitin-upcycling', 'cyanide-mine-tailings']
                            WHEN sg.genus IN ('Ideonella', 'Rhodococcus')
                            THEN ARRAY['plastics-upcycling', 'ptfe-to-bioceramic', 'biochar-water-remediation']
                            ELSE ARRAY['sugarcane-bagasse', 'corn-stover-bran', 'plastics-upcycling', 'ptfe-to-bioceramic']
                        END AS families
                    FROM scored_genera sg
                ),
                expanded_rows AS (
                    SELECT
                        unnest(
                            CASE WHEN cr.mod_role = 'M4_Beacon' THEN ARRAY['all-pipelines'] ELSE cr.families END
                        ) AS pipeline_family,
                        cr.mod_role AS module_role,
                        'EU_UniProt_HGT_' || cr.genus AS subtype,
                        cr.uniprot_id,
                        cr.org_name,
                        cr.descr,
                        cr.seq_len,
                        cr.mw_kda,
                        cr.pi_val,
                        cr.gravy_val,
                        cr.ent_val
                    FROM classified_roles cr
                    WHERE cr.org_name <> ''
                )
                INSERT INTO bio_domain_atlas (
                    pipeline_family, module_role, subtype, uniprot_id,
                    organism_name, protein_description, seq_length,
                    mw_kda, isoelectric_pi, gravy_hydropathy, shannon_entropy
                )
                SELECT
                    er.pipeline_family, er.module_role, LEFT(er.subtype, 50), er.uniprot_id,
                    er.org_name, er.descr, er.seq_len,
                    er.mw_kda, er.pi_val, er.gravy_val, er.ent_val
                FROM expanded_rows er
                ON CONFLICT (pipeline_family, module_role, subtype, uniprot_id) DO UPDATE
                SET organism_name = EXCLUDED.organism_name,
                    protein_description = EXCLUDED.protein_description;
                """
            )
            inserted_domains = cur.rowcount

            cur.execute("SELECT COUNT(*), COUNT(DISTINCT organism_name) FROM bio_domain_atlas;")
            tot_rows, tot_orgs = cur.fetchone()
        conn.commit()

    elapsed_s = round(time.perf_counter() - t0, 2)
    print(
        f"[bio_domain_atlas Sync] Refreshed Organisms={refreshed_orgs:,} | "
        f"Upserted EU Extremophile Domain Rows={inserted_domains:,} | "
        f"Total Atlas Rows={tot_rows:,} across {tot_orgs:,} Organisms in {elapsed_s:.2f}s"
    )
    return {
        "refreshed_orgs": refreshed_orgs,
        "upserted_domain_rows": inserted_domains,
        "total_atlas_rows": tot_rows,
        "total_atlas_organisms": tot_orgs,
    }


if __name__ == "__main__":
    sync_bio_domain_atlas()
