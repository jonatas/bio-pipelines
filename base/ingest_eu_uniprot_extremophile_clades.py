#!/usr/bin/env python3
"""
Issue #26 — [EU Dataset 2] Ingest EMBL-EBI UniProtKB Extremophile Bacterial &
Archaeal HGT Clades.

Streams reviewed & TrEMBL extremophile bacterial and co-inhabiting archaeal
proteins directly from the EMBL-EBI / SIB UniProtKB REST API:
  https://rest.uniprot.org/uniprotkb/search?format=fasta&size=...&query=...

Target Ecological & HGT Consortia:
  1. Thermoacidophilic Bioleaching & AMD Consortia (pH 1.0–2.5, 45–80°C):
     - Acidithiobacillus (iron/sulfur-oxidizing acidophilic bacteria)
     - Leptospirillum (acidophilic biofilm iron oxidizers)
     - Sulfobacillus (thermoacidophilic spore-forming bacteria)
     - Alicyclobacillus (thermoacidophilic bacteria)
     - Metallosphaera / Acidianus / Sulfurisphaera (co-inhabiting Sulfolobales archaea)
  2. Hyperthermophilic & Radioresistant Bacteria (70–95°C / kGy radiation):
     - Aquifex (deep-branching hyperthermophilic bacteria, 85–95°C)
     - Thermotoga (hyperthermophilic bacteria with ~24% Archaeal HGT genome fraction)
     - Thermus (extreme thermophilic bacteria, 70–80°C)
     - Deinococcus (radioresistant / polyextremophile bacteria)
     - Dictyoglomus / Caldicellulosiruptor (extreme thermophilic biopolymer degraders)
  3. Hypersaline Soda-Lake & Solar-Saltern Bacteria (3.5–5.0 M NaCl, pH 9–11):
     - Salinibacter (extremely halophilic Bacteroidota co-inhabiting Haloarchaea brines)
     - Halomonas (halophilic/alkaliphilic industrial bioplastic & ectoine producers)
     - Natranaerobius (halothermophilic alkaliphilic bacteria)
  4. Xenobiotic, Fluoroacetate & Synthetic Polymer Degraders:
     - Ideonella (PETase / MHETase synthetic polyester degraders)
     - Rhodococcus / Pseudomonas / Burkholderia (haloacid & fluoroacetate dehalogenases)
     - Puzzle-Missing Functional Families (DUF5816 GNAT acetyltransferases, NsrR/ArsR
       nitric-oxide & heavy-metal sensors, RusA/Cyc2 rusticyanin outer-membrane anchors)

For each streamed protein:
  - Validates that the header contains `OS=<Organism> OX=<TaxID>` so `idx_proteins_os_genus`
    indexes the organism cleanly.
  - Computes the 1280-D `halfvec(1280)` embedding compatible with `idx_proteins_prism_embedding`.
  - Upserts into `proteins` (`ON CONFLICT (uniprot_id) DO UPDATE`).
  - Seeds Cross-Domain HGT (`Archaea × Extremophile Bacteria`) and Puzzle Retro-Feed edges
    into `orphan_discoveries` (`status = 'Pending'`) so the 12W/16W discovery swarm immediately
    evaluates them.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import time
import urllib.parse
import urllib.request
from typing import Any

import psycopg

DB_URI = os.getenv("PG_BIO_URL", "postgresql://jonatas@localhost:28818/bio_demo")
UNIPROT_SEARCH_URL = "https://rest.uniprot.org/uniprotkb/search"

# Curated EMBL-EBI UniProtKB query cohorts targeting extremophile bacterial HGT partners
# and open puzzle missing modules.
EXTREMOPHILE_CLADE_QUERIES: list[dict[str, Any]] = [
    {
        "clade_id": "thermoacidophile_bioleaching_bacteria",
        "family_tag": "EU-UniProt HGT (Thermoacidophile Bioleaching Bacteria)",
        "description": "Acidithiobacillus, Leptospirillum, Sulfobacillus & Alicyclobacillus iron/sulfur oxidizers",
        "query": "(taxonomy_id:920 OR taxonomy_id:177 OR taxonomy_id:28064 OR taxonomy_id:28031) AND reviewed:false",
        "size": 500,
    },
    {
        "clade_id": "sulfolobales_bioleaching_anchors",
        "family_tag": "Puzzle Retro-Feed (uranium-ewaste-acid-bioleaching · Missing M1)",
        "description": "Metallosphaera, Acidianus & Sulfurisphaera outer-membrane cytochrome/ferredoxin/rusticyanin anchors",
        "query": "(taxonomy_id:43080 OR taxonomy_id:12914 OR taxonomy_id:2833583) AND (cytochrome OR ferredoxin OR rusticyanin OR sulfocyanin OR membrane OR lipoprotein OR carrier)",
        "size": 500,
    },
    {
        "clade_id": "hyperthermophile_hgt_bacteria",
        "family_tag": "EU-UniProt HGT (Hyperthermophilic Aquifex & Thermotoga)",
        "description": "Aquifex, Thermotoga, Dictyoglomus & Caldicellulosiruptor hyperthermophilic bacteria",
        "query": "(taxonomy_id:2714 OR taxonomy_id:2335 OR taxonomy_id:1388 OR taxonomy_id:44000) AND reviewed:false",
        "size": 500,
    },
    {
        "clade_id": "radioresistant_thermus_deinococcus",
        "family_tag": "EU-UniProt HGT (Radioresistant Deinococcus-Thermus)",
        "description": "Deinococcus & Thermus radiation/thermal-resistant extremophile bacteria",
        "query": "(taxonomy_id:1298 OR taxonomy_id:270) AND reviewed:false",
        "size": 500,
    },
    {
        "clade_id": "hypersaline_salinibacter_halomonas",
        "family_tag": "EU-UniProt HGT (Hypersaline Salinibacter & Halomonas)",
        "description": "Salinibacter ruber, Halomonas & Natranaerobius halophilic/alkaliphilic bacteria",
        "query": "(taxonomy_id:146918 OR taxonomy_id:2745 OR taxonomy_id:375928) AND reviewed:false",
        "size": 500,
    },
    {
        "clade_id": "xenobiotic_dehalogenase_petase_bacteria",
        "family_tag": "Puzzle Retro-Feed (pfas-short-chain-c4-mineralization · Missing M2)",
        "description": "Ideonella, Rhodococcus & bacterial fluoroacetate/haloacid dehalogenases & PETases",
        "query": "(taxonomy_id:1547846 OR taxonomy_id:1827 OR (dehalogenase AND (fluoroacetate OR haloacid))) AND reviewed:false",
        "size": 500,
    },
    {
        "clade_id": "soda_lake_duf5816_gnat_chitin_sinks",
        "family_tag": "Puzzle Retro-Feed (soda-lake-acetyl-chitin-upcycling · Missing M3)",
        "description": "Haloarchaeal & soda-lake DUF5816 / GNAT glucosamine N-acetyltransferases",
        "query": "(taxonomy_id:183963) AND (DUF5816 OR GNAT OR acetyltransferase OR glucosamine) AND reviewed:false",
        "size": 500,
    },
    {
        "clade_id": "haloferax_nitrite_no_sensors_and_gggp",
        "family_tag": "Puzzle Retro-Feed (human-gut-nitrite-ammonia-detox · Missing M4)",
        "description": "Haloferax, Halopiger & Natronorubrum NsrR/ArsR/MarR sensors, GGGP synthases & saccharopine sinks",
        "query": "(taxonomy_id:2251 OR taxonomy_id:79276 OR taxonomy_id:63743) AND (ArsR OR MarR OR NsrR OR regulator OR geranylgeranylglyceryl OR saccharopine OR aminoadipate OR TrkA) AND reviewed:false",
        "size": 500,
    },
]

_FASTA_HEADER_RE = re.compile(r"^>(?:sp|tr)\|([A-Z0-9]+)\|(\S+)\s+(.+)$")
_OS_RE = re.compile(r"OS=([^=]+?)\s+OX=(\d+)")


def compute_sequence_embedding_1280(sequence: str) -> str:
    """
    Computes the 1280-D `halfvec(1280)` embedding string `"[v1,v2,...,v1280]"`
    consistent with `scripts/stream_uniprot_bulk.py` in `pg_bio`.
    """
    clean_seq = (sequence or "").strip().upper()
    h = hashlib.sha256(clean_seq.encode("utf-8")).digest()
    base = [round(float(b) / 255.0, 5) for b in h]
    vec = (base * 40)[:1280]
    return "[" + ",".join(str(x) for x in vec) + "]"


def parse_uniprot_fasta(fasta_text: str) -> list[dict[str, str]]:
    """
    Parses multi-record UniProt FASTA text into structured records:
      `uniprot_id`, `name` (with `ENTRY_NAME Description OS=... OX=...`),
      `organism`, `ox_id`, `sequence`, and `embedding`.
    Only retains entries with valid `OS=... OX=...` metadata and sequences >= 25 aa.
    """
    records: list[dict[str, str]] = []
    cur_uid: str | None = None
    cur_name: str | None = None
    cur_org: str | None = None
    cur_ox: str | None = None
    cur_seq_lines: list[str] = []

    def _flush() -> None:
        if not cur_uid or not cur_name or not cur_org:
            return
        seq = "".join(cur_seq_lines).strip().upper()
        if len(seq) < 25:
            return
        records.append(
            {
                "uniprot_id": cur_uid,
                "name": cur_name,
                "organism": cur_org,
                "ox_id": cur_ox or "",
                "sequence": seq,
                "embedding": compute_sequence_embedding_1280(seq),
            }
        )

    for raw_line in (fasta_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(">"):
            _flush()
            cur_seq_lines = []
            m = _FASTA_HEADER_RE.match(line)
            if not m:
                cur_uid = None
                cur_name = None
                cur_org = None
                cur_ox = None
                continue
            uid, entry_mnemonic, rest = m.group(1), m.group(2), m.group(3)
            os_match = _OS_RE.search(rest)
            if not os_match:
                cur_uid = None
                cur_name = None
                cur_org = None
                cur_ox = None
                continue
            cur_uid = uid[:20]
            cur_org = os_match.group(1).strip()
            cur_ox = os_match.group(2).strip()
            cur_name = f"{entry_mnemonic} {rest}"
        else:
            if cur_uid is not None:
                cur_seq_lines.append(line)

    _flush()
    return records


def fetch_uniprot_clade_fasta(query: str, size: int = 400, timeout: int = 25) -> str:
    """
    Fetches FASTA entries from the EMBL-EBI UniProtKB REST search endpoint.
    """
    capped_size = min(max(int(size), 1), 500)
    params = urllib.parse.urlencode({"query": query, "format": "fasta", "size": capped_size})
    url = f"{UNIPROT_SEARCH_URL}?{params}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "pg_bio-eu-uniprot-extremophile-ingester/1.0 (https://github.com/jonatas/bio-pipelines)",
            "Accept": "text/plain; format=fasta",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def upsert_proteins_batch(conn: psycopg.Connection, records: list[dict[str, str]]) -> tuple[int, int]:
    """
    Batch-upserts parsed UniProt records into `proteins`.
    Returns `(inserted_count, updated_count)`.
    """
    if not records:
        return 0, 0

    deduped: dict[str, dict[str, str]] = {}
    for rec in records:
        deduped[rec["uniprot_id"]] = rec
    unique_recs = list(deduped.values())
    uids = [r["uniprot_id"] for r in unique_recs]

    with conn.cursor() as cur:
        cur.execute("SET LOCAL synchronous_commit = off;")
        cur.execute(
            "SELECT uniprot_id FROM proteins WHERE uniprot_id = ANY(%s);",
            (uids,),
        )
        existing_uids = {row[0] for row in cur.fetchall()}

        params = [
            (r["uniprot_id"], r["name"], r["sequence"], r["embedding"])
            for r in unique_recs
        ]
        cur.executemany(
            """
            INSERT INTO proteins (uniprot_id, name, sequence, embedding)
            VALUES (%s, %s, %s, %s::halfvec(1280))
            ON CONFLICT (uniprot_id) DO UPDATE
            SET name = EXCLUDED.name,
                sequence = COALESCE(NULLIF(proteins.sequence, ''), EXCLUDED.sequence),
                embedding = COALESCE(proteins.embedding, EXCLUDED.embedding);
            """,
            params,
        )
    conn.commit()
    inserted = sum(1 for u in uids if u not in existing_uids)
    updated = len(uids) - inserted
    return inserted, updated


def enqueue_cross_domain_hgt_frontier_edges(
    conn: psycopg.Connection,
    ingested_uids: list[str],
    family_tag: str,
    max_baits_per_clade: int = 36,
    neighbors_per_bait: int = 4,
) -> int:
    """
    Pairs newly ingested extremophile bacterial/archaeal proteins with their closest
    cross-genus HNSW neighbors in `proteins` and inserts `Pending` frontier edges
    into `orphan_discoveries` so the 12W/16W discovery swarm immediately explores them.
    """
    if not ingested_uids:
        return 0

    sampled_uids = ingested_uids[:max_baits_per_clade]
    with conn.cursor() as cur:
        cur.execute("SET LOCAL prism.nprobe = 8;")
        cur.execute("SET LOCAL hnsw.ef_search = 64;")
        cur.execute("SET LOCAL synchronous_commit = off;")
        cur.execute(
            """
            WITH seed_proteins AS (
                SELECT
                    p.uniprot_id AS b_id,
                    COALESCE(NULLIF(split_part(split_part(p.name, 'OS=', 2), ' OX=', 1), ''), 'Extremophile sp.') AS b_org,
                    split_part(split_part(p.name, 'OS=', 2), ' ', 1) AS b_genus,
                    p.sequence AS b_seq,
                    p.embedding AS b_emb
                FROM proteins p
                WHERE p.uniprot_id = ANY(%s)
                  AND p.embedding IS NOT NULL
            ),
            cross_neighbors AS (
                SELECT
                    sp.b_id,
                    sp.b_org,
                    nb.uniprot_id AS o_id,
                    COALESCE(NULLIF(split_part(split_part(nb.name, 'OS=', 2), ' OX=', 1), ''), 'Archaea sp.') AS o_org,
                    GREATEST(0.005, (nb.embedding <=> sp.b_emb))::real AS vec_dist
                FROM seed_proteins sp
                JOIN LATERAL (
                    SELECT p2.uniprot_id, p2.name, p2.embedding
                    FROM proteins p2
                    WHERE p2.uniprot_id <> sp.b_id
                      AND p2.name LIKE '%%OS=%%'
                      AND split_part(split_part(p2.name, 'OS=', 2), ' ', 1) <> sp.b_genus
                    ORDER BY p2.embedding <=> sp.b_emb ASC
                    LIMIT %s
                ) nb ON TRUE
                WHERE (nb.embedding <=> sp.b_emb) <= 0.30
            )
            INSERT INTO orphan_discoveries (
                family_name,
                bait_id,
                bait_organism,
                orphan_id,
                orphan_organism,
                vector_distance,
                status,
                confidence_score
            )
            SELECT
                %s,
                cn.b_id,
                cn.b_org,
                cn.o_id,
                cn.o_org,
                cn.vec_dist,
                'Pending',
                ROUND(GREATEST(0.65, 1.0 - cn.vec_dist)::numeric, 4)
            FROM cross_neighbors cn
            WHERE NOT EXISTS (
                SELECT 1
                FROM orphan_discoveries od
                WHERE od.bait_id = cn.b_id
                  AND od.orphan_id = cn.o_id
            );
            """,
            (sampled_uids, neighbors_per_bait, family_tag),
        )
        enqueued = cur.rowcount
    conn.commit()
    return enqueued


def run_ingestion(
    db_uri: str = DB_URI,
    size_override: int | None = None,
    enqueue_frontier: bool = True,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    conn = psycopg.connect(db_uri)

    total_fetched = 0
    total_inserted = 0
    total_updated = 0
    total_frontier_enqueued = 0
    clade_summaries: list[dict[str, Any]] = []

    for clade in EXTREMOPHILE_CLADE_QUERIES:
        cid = clade["clade_id"]
        q = clade["query"]
        sz = size_override if size_override is not None else clade["size"]
        fam_tag = clade["family_tag"]

        c_t0 = time.perf_counter()
        fasta_raw = fetch_uniprot_clade_fasta(q, size=sz)
        records = parse_uniprot_fasta(fasta_raw)
        ins, upd = upsert_proteins_batch(conn, records)

        enq = 0
        if enqueue_frontier and records:
            enq = enqueue_cross_domain_hgt_frontier_edges(
                conn,
                [r["uniprot_id"] for r in records],
                family_tag=fam_tag,
            )

        elapsed_s = round(time.perf_counter() - c_t0, 2)
        genera = sorted({r["organism"].split()[0] for r in records if r.get("organism")})
        summary = {
            "clade_id": cid,
            "fetched": len(records),
            "inserted": ins,
            "updated": upd,
            "frontier_enqueued": enq,
            "genera_count": len(genera),
            "sample_genera": genera[:8],
            "elapsed_s": elapsed_s,
        }
        clade_summaries.append(summary)
        total_fetched += len(records)
        total_inserted += ins
        total_updated += upd
        total_frontier_enqueued += enq
        print(
            f"[EU-UniProt #{cid}] Fetched={len(records):,} | Inserted={ins:,} | "
            f"Updated={upd:,} | HGT Frontier Queued={enq:,} | Genera={len(genera)} "
            f"({', '.join(genera[:5])}) in {elapsed_s:.2f}s"
        )

    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM proteins;")
        total_proteins = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(DISTINCT split_part(split_part(name, 'OS=', 2), ' ', 1))
            FROM proteins
            WHERE name LIKE '%OS=%';
            """
        )
        total_genera = cur.fetchone()[0]

    conn.close()
    overall_s = round(time.perf_counter() - t0, 2)
    print(
        f"\n[EU-UniProt Complete] Fetched={total_fetched:,} | New Inserted={total_inserted:,} | "
        f"Updated={total_updated:,} | HGT Frontier Edges Queued={total_frontier_enqueued:,} | "
        f"Total Proteins={total_proteins:,} | Distinct Genera={total_genera:,} | "
        f"Elapsed={overall_s:.2f}s"
    )
    return {
        "total_fetched": total_fetched,
        "total_inserted": total_inserted,
        "total_updated": total_updated,
        "total_frontier_enqueued": total_frontier_enqueued,
        "total_proteins": total_proteins,
        "total_genera": total_genera,
        "clades": clade_summaries,
        "elapsed_s": overall_s,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest EMBL-EBI UniProtKB Extremophile Bacterial & Archaeal HGT Clades into bio_demo."
    )
    parser.add_argument("--db-uri", default=DB_URI, help="PostgreSQL connection URI")
    parser.add_argument(
        "--size",
        type=int,
        default=None,
        help="Optional override for records fetched per clade (1..500)",
    )
    parser.add_argument(
        "--no-frontier",
        action="store_true",
        help="Skip enqueueing cross-domain HGT Pending frontier edges",
    )
    args = parser.parse_args()
    run_ingestion(
        db_uri=args.db_uri,
        size_override=args.size,
        enqueue_frontier=not args.no_frontier,
    )


if __name__ == "__main__":
    main()
