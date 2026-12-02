import os
import psycopg

from base.pipeline_registry import ensure_pipeline_registry_tables, get_pipeline_preset_map

DB_URL = os.getenv("PG_BIO_URL", "postgresql://localhost:28818/bio_demo")


def test_skin_volatile_odor_sink_db_contract():
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        ensure_pipeline_registry_tables(conn)
        spec = get_pipeline_preset_map(conn).get("skin-volatile-odor-sink")
        assert spec is not None, "Missing skin-volatile-odor-sink in bio_pipelines DB"
        assert spec["feedstock_meta"]["delivery_mode"] == "non_penetrating_topical_stratum_corneum_film"
        assert 31.0 <= float(spec["temp_c"]) <= 35.0
        assert 4.7 <= float(spec["ph"]) <= 5.8

        fracs = spec["feedstock_meta"]["volatile_precursor_fractions"]
        total_pct = sum(float(v) for v in fracs.values())
        assert abs(total_pct - 100.0) < 1e-6

        mods = spec["modules"]
        assert mods["module_1_anchor"]["reference_uniprot"] == "P19957"
        assert mods["module_2_scissor"]["reference_uniprot"] == "Q8CMZ0"
        assert mods["module_3_sink"]["reference_uniprot"] == "Q8GGG1"
        assert mods["module_4_beacon"]["regulator_uniprot"] == "P0ACL7"


def test_skin_volatile_odor_sink_sql_pareto_rk4_and_stoichiometry():
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        ensure_pipeline_registry_tables(conn)
        spec = get_pipeline_preset_map(conn)["skin-volatile-odor-sink"]
        pid = spec["pipeline_id"]
        smiles = spec["smiles"]
        ref_smiles = spec["ref_smiles"]
        ph = float(spec["ph"])

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT module_role, COUNT(*)
                FROM bio_domain_atlas
                WHERE pipeline_family = %s
                GROUP BY module_role;
                """,
                (pid,),
            )
            counts = dict(cur.fetchall())
            assert counts.get("M1_Anchor", 0) >= 12, f"Expected >= 12 M1_Anchor rows, got {counts}"
            assert counts.get("M2_Scissor", 0) >= 16, f"Expected >= 16 M2_Scissor rows, got {counts}"
            assert counts.get("M3_Sink", 0) >= 5, f"Expected >= 5 M3_Sink rows, got {counts}"

            # Verify compiled chimeric runs exist and produce strong 48h sink conversion
            cur.execute(
                """
                SELECT anchor_uniprot, scissor_uniprot, composite_pareto_score, predicted_48h_conversion
                FROM bio_chimeric_runs
                WHERE pipeline_id = %s
                ORDER BY candidate_rank ASC;
                """,
                (pid,),
            )
            runs = cur.fetchall()
            assert len(runs) == 3, f"Expected 3 ranked chimeric runs for {pid}, got {len(runs)}"
            assert float(runs[0][2]) > 0.65
            assert float(runs[0][3]) > 0.85

            # Verify RK4 sink rescue over Ki-stalled no-sink control + mass conservation
            cur.execute(
                """
                SELECT time_hr, substrate_u_m, intermediate_u_m, sink_product_u_m, fractional_conversion
                FROM simulate_cascade_kinetics(28.0, 320.0, 55.0, 24.5, 18.5, 9.4, 1000.0, 48.0, 48, 0.0::real, 0.0::real)
                ORDER BY time_hr ASC;
                """
            )
            with_sink = cur.fetchall()
            cur.execute(
                """
                SELECT time_hr, substrate_u_m, intermediate_u_m, sink_product_u_m
                FROM simulate_cascade_kinetics(28.0, 320.0, 0.0, 24.5, 18.5, 9.4, 1000.0, 48.0, 48, 0.0::real, 0.0::real)
                ORDER BY time_hr ASC;
                """
            )
            no_sink = cur.fetchall()

            for row in with_sink:
                mass = float(row[1]) + float(row[2]) + float(row[3])
                assert abs(mass - 1000.0) <= 0.3, f"Mass conservation drift: {mass}"

            sink_48h_pct = float(with_sink[-1][4]) * 100.0
            nosink_48h_pct = (1000.0 - float(no_sink[-1][1])) / 10.0
            assert sink_48h_pct > nosink_48h_pct + 20.0, (
                f"Expected M3 ester/terpene sink ({sink_48h_pct:.1f}%) to rescue Ki-stalled no-sink ({nosink_48h_pct:.1f}%)"
            )

            # Verify 3-enzyme sweat kairomone simplex stoichiometry (0.55 : 0.30 : 0.15)
            cur.execute(
                "SELECT * FROM optimize_consortium_stoichiometry(0.55, 0.30, 0.15, 21.0, 16.5, 13.0, 48.0);"
            )
            w1, w2, w3, conv, bal = cur.fetchone()
            assert abs((float(w1) + float(w2) + float(w3)) - 1.0) < 1e-6
            assert float(conv) > 0.85

            # Verify ligand partitioning jump (sweat L-lactate LogP < 0 -> Geranyl L-lactate LogP > +2.5)
            cur.execute(
                """
                SELECT (compute_ligand_properties_row(%s)).logp,
                       (compute_ligand_properties_row(%s)).logp,
                       (compute_ligand_properties_row(%s)).mw;
                """,
                (smiles, ref_smiles, ref_smiles),
            )
            lac_logp, ester_logp, ester_mw = cur.fetchone()
            assert float(lac_logp) < 0.0
            assert float(ester_logp) > 2.5
            assert 180.0 <= float(ester_mw) <= 280.0
            assert ph == 5.4


def test_skin_volatile_odor_sink_web_endpoints_and_3d_posebusters():
    from base import swarm_web
    from base.validate_swarm_web import min_interchain_distance

    client = swarm_web.app.test_client()

    # 1. Verify /api/swarm 12x16 Pareto matrix & skin-commensal hub inclusion
    resp = client.get("/api/swarm?pipeline=skin-volatile-odor-sink")
    assert resp.status_code == 200
    swarm = resp.get_json()
    assert len(swarm["anchors"]) >= 12
    assert len(swarm["scissors"]) >= 16
    assert len(swarm["matrix_cells"]) == len(swarm["anchors"]) * len(swarm["scissors"])
    assert swarm["max_score"] > swarm["min_score"] + 0.08

    anchor_ids = {a["id"] for a in swarm["anchors"]}
    scissor_ids = {s["id"] for s in swarm["scissors"]}
    assert {"P19957", "P05090", "Q8CP02"}.issubset(anchor_ids)
    assert {"Q8CMZ0", "Q6A9C3", "Q44467"}.issubset(scissor_ids)

    # 2. Verify /api/rk4 exact KPI parity with #1 leaderboard pair
    top = swarm["top_pairs"][0]
    p = swarm["preset"]
    eff_boost = top["effective_boost"]
    eff_ki = top.get("effective_ki", p["ki"])
    rk4_resp = client.get(
        f"/api/rk4?pipeline=skin-volatile-odor-sink&kcat1={p['kcat1']}&km1={p['km1']}"
        f"&kcat2={p['kcat2']}&ki={eff_ki}&boost={eff_boost}"
    )
    assert rk4_resp.status_code == 200
    rk4 = rk4_resp.get_json()
    assert abs(top["yield_pct"] - rk4["sink_48h_pct"]) < 1e-6
    assert rk4["sink_48h_pct"] > rk4["nosink_48h_pct"] + 20.0

    # 3. Verify /api/complex3d 28.0 A clearance, globular compactness & Layer 19 PocketVina/PoseBusters
    c3d_resp = client.get(
        "/api/complex3d?anchor=P19957&scissor=Q8CMZ0&pipeline=skin-volatile-odor-sink"
    )
    assert c3d_resp.status_code == 200
    c3d = c3d_resp.get_json()
    dx = min_interchain_distance(c3d["merged_pdb"])
    assert abs(dx - 28.0) < 0.05
    assert c3d["globular"]["ca_count"] > 350
    pv = c3d.get("pocketvina") or {}
    pb = pv.get("posebusters") or {}
    assert len(pv.get("pockets") or []) >= 1
    assert pb.get("provenance_tag") is not None

