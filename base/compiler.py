"""Database-driven pg_bio Bioprocess Compiler (PostgreSQL-native, zero YAML dependencies)."""

import os
import time
import psycopg
from rich.console import Console
from rich.table import Table
from rich import box

try:
    from base.pipeline_registry import ensure_pipeline_registry_tables, get_all_pipelines
except ImportError:
    from pipeline_registry import ensure_pipeline_registry_tables, get_all_pipelines

console = Console()
DB_URL = os.getenv("PG_BIO_URL", "postgresql://localhost:28818/bio_demo")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def run_declarative_compiler(rebuild_atlas: bool = False):
    console.print("[bold cyan]🧬 pg_bio Database-Driven Bioprocess Compiler (Layer 7 + Layer 14 + Layer 20 Rust Primitives)[/]")
    console.print("=" * 94)

    t0 = time.perf_counter()

    with psycopg.connect(DB_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.bio_domain_atlas');")
            has_table = cur.fetchone()[0] is not None
            atlas_count = 0
            substrate_count = 0
            if has_table:
                cur.execute("SELECT COUNT(*) FROM bio_domain_atlas;")
                atlas_count = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM bio_substrates;")
                substrate_count = cur.fetchone()[0]

            if rebuild_atlas or atlas_count == 0 or substrate_count < 8:
                schema_sql = open(os.path.join(BASE_DIR, "schema.sql")).read()
                pareto_sql = open(os.path.join(BASE_DIR, "swarm_pareto.sql")).read()
                cur.execute(schema_sql)
                cur.execute(pareto_sql)
                conn.commit()

        # Ensure DB-backed pipeline, regime, lens & dashboard registry is initialized
        ensure_pipeline_registry_tables(conn)
        conn.commit()

        with conn.cursor() as cur:
            # 1. Summarize Universal 4-Module Atlas
            cur.execute(
                """
                SELECT pipeline_family,
                       module_role,
                       subtype,
                       COUNT(*) AS proteins,
                       COUNT(DISTINCT organism_name) AS organisms,
                       ROUND(AVG(mw_kda)::numeric, 1) AS avg_mw,
                       ROUND(AVG(gravy_hydropathy)::numeric, 3) AS avg_gravy
                FROM bio_domain_atlas
                GROUP BY pipeline_family, module_role, subtype
                ORDER BY pipeline_family, module_role;
                """
            )
            rows = cur.fetchall()

            cur.execute("SELECT COUNT(*), COUNT(DISTINCT uniprot_id), COUNT(DISTINCT organism_name) FROM bio_domain_atlas;")
            total_entries, unique_prots, unique_orgs = cur.fetchone()

            table = Table(
                title=f"Universal 4-Module Domain Atlas ({total_entries:,} Entries | {unique_prots:,} Unique Proteins | {unique_orgs:,} Organisms)",
                box=box.SIMPLE_HEAVY,
            )
            table.add_column("Pipeline Family", style="cyan")
            table.add_column("4-Module Role", style="yellow")
            table.add_column("Biocatalytic Subtype", style="white")
            table.add_column("Proteins", justify="right", style="bold green")
            table.add_column("Organisms", justify="right", style="magenta")
            table.add_column("Avg MW (kDa)", justify="right", style="blue")
            table.add_column("Avg GRAVY", justify="right", style="cyan")

            for r in rows:
                table.add_row(r[0], r[1], r[2], f"{r[3]:,}", f"{r[4]:,}", f"{r[5]}", f"{r[6]}")
            console.print(table)

            # 2. Compile active database scenarios & run native Rust Layer 14 + Layer 20 functions
            db_pipelines = [
                p for p in get_all_pipelines(conn, include_hidden=True, include_puzzles=False)
                if p.get("pipeline_kind") in ("compiled_4_of_4", "custom")
            ]
            cur.execute("TRUNCATE bio_chimeric_runs;")

            spec_table = Table(
                title="PostgreSQL Pipeline Compilation & 48h RK4 Cascade Simulation (`pareto_score_domain_pair` + `simulate_cascade_kinetics`)",
                box=box.SIMPLE_HEAVY,
            )
            spec_table.add_column("Pipeline ID", style="bold cyan")
            spec_table.add_column("Reactor", style="white")
            spec_table.add_column("SMILES %", justify="right", style="green")
            spec_table.add_column("Top Pareto Pair (Anchor × Scissor)", style="yellow")
            spec_table.add_column("Pareto Score", justify="right", style="magenta")
            spec_table.add_column("48h RK4 Sink Yield", justify="right", style="bold green")

            for spec in db_pipelines:
                pid = spec["pipeline_id"]
                smiles = spec["smiles"]
                ref_smiles = spec["ref_smiles"] or smiles
                temp_c = float(spec["temp_c"])
                ph = float(spec["ph"])
                linker = (spec.get("linkers") or ["GGGGSGGGGSGGGGS"])[0]
                host = (spec.get("hosts") or ["e_coli"])[0]
                sink_prod = spec.get("sink_name") or "Equilibrium Sink"
                rxn_smiles = spec.get("rxn_smiles") or f"{smiles}>>{ref_smiles}"

                cur.execute(
                    """
                    WITH rxn_roles AS (
                        SELECT
                            sr.reactants_smiles,
                            sr.products_smiles,
                            smiles_to_fingerprint(sr.reactants_smiles) AS r_fp,
                            smiles_to_fingerprint(COALESCE(NULLIF(sr.products_smiles, ''), %s)) AS p_fp
                        FROM bio_split_reaction_roles(%s) sr
                    ),
                    top_anchors AS (
                        SELECT uniprot_id, gravy_hydropathy, shannon_entropy
                        FROM bio_domain_atlas
                        WHERE pipeline_family = %s AND module_role = 'M1_Anchor'
                        ORDER BY gravy_hydropathy DESC, shannon_entropy DESC
                        LIMIT 15
                    ),
                    top_scissors AS (
                        SELECT uniprot_id, mw_kda, isoelectric_pi, shannon_entropy
                        FROM bio_domain_atlas
                        WHERE pipeline_family = %s AND module_role = 'M2_Scissor'
                        ORDER BY shannon_entropy DESC
                        LIMIT 15
                    ),
                    paired AS (
                        SELECT a.uniprot_id AS anchor_id,
                               s.uniprot_id AS scissor_id,
                               a.gravy_hydropathy,
                               s.mw_kda,
                               s.isoelectric_pi,
                               pareto_score_domain_pair(
                                   a.gravy_hydropathy::float8, a.shannon_entropy::float8,
                                   s.mw_kda::float8, s.isoelectric_pi::float8, s.shannon_entropy::float8,
                                   %s::float8
                               ) AS pareto_score,
                               molecule_tanimoto(parse_smiles(%s), parse_smiles(%s)) AS substrate_sim,
                               COALESCE((
                                   SELECT ez.backpressure_risk
                                   FROM proteins p, rxn_roles rr,
                                        LATERAL bio_enzref_kinetics(
                                            p.embedding::vector::real[],
                                            rr.r_fp::integer[]::real[],
                                            rr.p_fp::integer[]::real[]
                                        ) ez
                                   WHERE p.uniprot_id = s.uniprot_id
                                   LIMIT 1
                               ), 0.25::real) AS enzref_bp
                        FROM top_anchors a
                        CROSS JOIN top_scissors s
                    ),
                    ranked AS (
                        SELECT anchor_id, scissor_id, gravy_hydropathy, mw_kda, pareto_score, substrate_sim, enzref_bp
                        FROM paired
                        ORDER BY pareto_score DESC
                        LIMIT 3
                    )
                    SELECT r.anchor_id, r.scissor_id, r.gravy_hydropathy, r.mw_kda, r.pareto_score, r.substrate_sim,
                           (
                               SELECT fractional_conversion
                               FROM simulate_cascade_kinetics(
                                   %s, %s, %s, %s, %s,
                                   GREATEST(3.5, LEAST(14.0, %s + GREATEST(r.gravy_hydropathy, 0.0) * 2.5)),
                                   1000.0,
                                   48.0,
                                   48,
                                   r.enzref_bp::real,
                                   0.45::real
                               )
                               ORDER BY time_hr DESC
                               LIMIT 1
                           ) AS rk4_48h_conversion
                    FROM ranked r;
                    """,
                    (
                        ref_smiles, rxn_smiles, pid, pid,
                        ph, smiles, ref_smiles,
                        float(spec["kcat1"]), float(spec["km1"]),
                        float(spec["kcat2"]), float(spec["km2"]),
                        float(spec["ki"]), float(spec["boost"]),
                    ),
                )
                pareto_hits = cur.fetchall()
                if not pareto_hits:
                    spec_table.add_row(pid, f"{temp_c:.0f}°C / pH {ph}", "—", "(awaiting M1×M2 cohort)", "—", "—")
                    continue

                for rank_idx, hit in enumerate(pareto_hits, start=1):
                    anchor_id, scissor_id, a_gravy, s_mw, p_score, tanimoto, rk4_conv = hit
                    cur.execute(
                        """
                        INSERT INTO bio_chimeric_runs (
                            pipeline_id, candidate_rank, anchor_uniprot, linker_sequence,
                            scissor_uniprot, sink_tag, host_code, anchor_gravy,
                            scissor_mw_kda, composite_pareto_score, predicted_48h_conversion
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                        """,
                        (
                            pid, rank_idx, anchor_id, linker, scissor_id, sink_prod[:40], host,
                            float(a_gravy), float(s_mw), float(p_score), float(rk4_conv),
                        ),
                    )

                top_hit = pareto_hits[0]
                spec_table.add_row(
                    pid,
                    f"{temp_c:.0f}°C / pH {ph}",
                    f"{top_hit[5]:.3f}",
                    f"{top_hit[0]} × {top_hit[1]}",
                    f"{top_hit[4]:.4f}",
                    f"{top_hit[6] * 100:.1f}%",
                )

            # 3. DB-driven Consortium Stoichiometry Optimizer across multi-component scenarios
            stoich_table = Table(
                title="Database Consortium Stoichiometry (`optimize_consortium_stoichiometry`)",
                box=box.SIMPLE_HEAVY,
            )
            stoich_table.add_column("Pipeline Scenario", style="cyan")
            stoich_table.add_column("Feedstock Fractions (F1 : F2 : F3)", style="white")
            stoich_table.add_column("Optimal Enzyme Ratio (w1 : w2 : w3)", style="bold yellow")
            stoich_table.add_column("48h Conversion", justify="right", style="bold green")
            stoich_table.add_column("Balance Index", justify="right", style="magenta")

            for spec in db_pipelines:
                f1, f2, f3 = float(spec["f1"]), float(spec["f2"]), float(spec["f3"])
                cur.execute(
                    "SELECT * FROM optimize_consortium_stoichiometry(%s, %s, %s, 14.0, 18.0, 10.5, 48.0);",
                    (f1, f2, f3),
                )
                w1, w2, w3, conv, bal = cur.fetchone()
                stoich_table.add_row(
                    spec["short_title"],
                    f"{int(round(f1*100))}% : {int(round(f2*100))}% : {int(round(f3*100))}%",
                    f"{w1:.2f} : {w2:.2f} : {w3:.2f}",
                    f"{conv * 100:.1f}%",
                    f"{bal:.4f}",
                )

            conn.commit()
            console.print(spec_table)
            console.print(stoich_table)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    console.print(f"[bold green]⚡ Executed {len(db_pipelines)}-Scenario DB Compiler & Layer 14 Rust Engine in {elapsed_ms:.2f} ms![/]")


if __name__ == "__main__":
    run_declarative_compiler()
