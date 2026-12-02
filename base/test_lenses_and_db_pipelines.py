from __future__ import annotations

import glob
import os
import re
import subprocess
import tempfile

import psycopg
import pytest

from base.pipeline_registry import (
    LENS_CLASSIFICATIONS,
    ensure_pipeline_registry_tables,
    get_scenario_dashboard_payload,
    recommend_lenses_for_context,
    validate_and_list_lenses,
)
from base.swarm_web import DB_URI, app


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def test_no_pipeline_yaml_files_remain():
    yaml_files = sorted(glob.glob(os.path.join(REPO_ROOT, "*", "*.yaml")))
    assert yaml_files == [], f"Pipeline YAML files should have been migrated to PostgreSQL: {yaml_files}"


def test_validated_lenses_and_classifications():
    with psycopg.connect(DB_URI) as conn:
        ensure_pipeline_registry_tables(conn)
        lenses = validate_and_list_lenses(conn)

    assert len(lenses) >= 21
    cls_ids = set(LENS_CLASSIFICATIONS.keys())
    ids = {l["lens_id"] for l in lenses}
    assert "catalog" not in ids, "SQL Function Reference ('catalog') must not be an inspector comparison lens"

    for lens in lenses:
        assert lens["validated"] is True, f"Invalid lens returned: {lens}"
        assert lens["classification"] in cls_ids, f"Unknown lens classification: {lens}"
        lbl = lens["label"]
        assert not re.match(r"^(Phase|Layer)\s+\d+", lbl), f"Stale Phase/Layer prefix in lens label: {lbl!r}"
        assert len(lens.get("required_sql_funcs") or []) >= 1, f"Missing pg_proc functions for lens {lens['lens_id']}"


@pytest.mark.parametrize(
    ("pid", "expected_default", "expected_widget_id"),
    [
        ("kaist-colorectal-cancer-reversion", "benein", "benein_attractor_scan"),
        ("cyanide-mine-tailings", "metallo", "cgr_ood_gate"),
        ("skin-volatile-odor-sink", "cheminfo", "enzref_flux"),
        ("ptfe-to-bioceramic", "pocketvina", "pocketvina_multipocket"),
        ("smorf-hla-immunopeptidomics", "binder", "efo_hygiene_audit"),
    ],
)
def test_pipeline_aware_smart_lenses_and_dashboards(pid: str, expected_default: str, expected_widget_id: str):
    with psycopg.connect(DB_URI) as conn:
        ensure_pipeline_registry_tables(conn)
        recs = recommend_lenses_for_context(conn, pipeline_id=pid)
        dash = get_scenario_dashboard_payload(conn, pid)

    assert recs["default_lens"] == expected_default
    assert dash["default_lens"] == expected_default
    widget_ids = {w["widget_id"] for w in dash["widgets"]}
    preconfig_pills = set(dash["preconfigured_widgets"])
    assert (expected_widget_id in widget_ids) or (expected_widget_id in preconfig_pills), (
        f"Expected '{expected_widget_id}' in dashboard widgets {widget_ids} or pills {preconfig_pills}"
    )


def test_db_pipeline_crud_settings_state_and_compare_api():
    client = app.test_client()
    tmp_pid = "_pytest_custom_lignin_test"

    # Verify list & lenses endpoints
    cat_res = client.get("/api/pipelines")
    assert cat_res.status_code == 200
    cat_json = cat_res.get_json()
    assert cat_json["compiled_count"] >= 12
    assert len(cat_json["lenses"]) >= 21
    assert all(l["lens_id"] != "catalog" for l in cat_json["lenses"])

    lens_res = client.get("/api/lenses?pipeline=kaist-colorectal-cancer-reversion")
    assert lens_res.status_code == 200
    assert lens_res.get_json()["recommendations"]["default_lens"] == "benein"

    # Verify /api/compare returns Layer 20-27 telemetry + scenario lens recommendations
    cmp_res = client.get("/api/compare/A0A1S8AT22/A0A1H3IA37?pipeline=kaist-colorectal-cancer-reversion")
    assert cmp_res.status_code == 200
    cmp_json = cmp_res.get_json()
    adv = cmp_json.get("advanced_layers") or {}
    for key in ("enzref", "cofolding", "flex3di", "metallo", "pgal", "benein", "binder", "msms"):
        assert key in adv, f"Missing Layer 20-27 section '{key}' in /api/compare (got keys: {list(adv.keys())})"
    assert cmp_json["lens_recommendations"]["default_lens"] == "benein"

    try:
        # 1. Create custom DB pipeline cloned from corn-stover-bran
        create_res = client.post(
            "/api/pipelines",
            json={
                "pipeline_id": tmp_pid,
                "clone_from": "corn-stover-bran",
                "title": "Pytest Custom Vanillate-Muconate Scenario",
                "temp_c": 42.5,
                "ph": 6.2,
                "default_lens": "pgal",
            },
        )
        assert create_res.status_code == 201, create_res.get_data(as_text=True)
        created = create_res.get_json()["pipeline"]
        assert created["pipeline_id"] == tmp_pid
        assert created["default_lens"] == "pgal"

        # 2. Update settings & widgets in PostgreSQL
        upd_res = client.post(
            f"/api/pipelines/{tmp_pid}/settings",
            json={
                "temp_c": 47.0,
                "default_lens": "metallo",
                "preconfigured_widgets": ["metallo_cshm", "cgr_ood", "pgal_allostery"],
            },
        )
        assert upd_res.status_code == 200
        updated = upd_res.get_json()["pipeline"]
        assert abs(updated["temp_c"] - 47.0) < 1e-6
        assert updated["default_lens"] == "metallo"
        assert "metallo_cshm" in updated["preconfigured_widgets"]

        # 3. Pause then resume pipeline state in DB
        pause_res = client.post(f"/api/pipelines/{tmp_pid}/state", json={"is_active": False})
        assert pause_res.status_code == 200
        assert pause_res.get_json()["pipeline"]["is_active"] is False

        resume_res = client.post(f"/api/pipelines/{tmp_pid}/state", json={"is_active": True})
        assert resume_res.status_code == 200
        assert resume_res.get_json()["pipeline"]["is_active"] is True

        # 4. Run live /api/swarm & /api/pipelines/<pid>/dashboard against custom DB pipeline
        sw_res = client.get(f"/api/swarm?pipeline={tmp_pid}")
        assert sw_res.status_code == 200
        sw_json = sw_res.get_json()
        assert sw_json["pipeline"] == tmp_pid
        assert sw_json["pipeline_catalog_meta"]["default_lens"] == "metallo"
        assert len(sw_json["anchors"]) == 12
        assert len(sw_json["scissors"]) == 16
        assert len(sw_json["scenario_dashboard"]["widgets"]) >= 2
    finally:
        # Clean teardown so test scenario never pollutes live registry tables
        with psycopg.connect(DB_URI) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM swarm_pipeline_policies WHERE pipeline_id = %s;", (tmp_pid,))
                cur.execute("DELETE FROM bio_pipelines WHERE pipeline_id = %s;", (tmp_pid,))
            conn.commit()


def test_all_html_routes_controls_and_js_syntax():
    client = app.test_client()

    # Check `/` has DB pipeline selector, start/pause switch, studio dialog & scenario widget card
    home_res = client.get("/")
    assert home_res.status_code == 200
    home_html = home_res.get_data(as_text=True)
    for required_id in (
        'id="pipeline-select"',
        'id="pipe-active-switch"',
        'id="pipeline-studio-dialog"',
        'id="scenario-widgets-card"',
        'id="scenario-lens-bar"',
        'id="scenario-widgets-grid"',
    ):
        assert required_id in home_html, f"Missing UI element {required_id} on /"

    # Check every primary route has valid JS syntax (`node --check`)
    for route in (
        "/",
        "/discovery",
        "/compare?node1=A0A3P3R4S2&node2=A0A897MT85&pipeline=kaist-colorectal-cancer-reversion",
        "/wiki",
        "/cards",
        "/tpp",
        "/telemetry",
        "/hypotheses",
    ):
        res = client.get(route)
        assert res.status_code == 200, f"GET {route} failed with {res.status_code}"
        html = res.get_data(as_text=True)
        scripts = re.findall(r"<script(?![^>]*src=)[^>]*>(.*?)</script>", html, flags=re.S)
        assert len(scripts) >= 1, f"Expected inline script on {route}"
        for idx, sc in enumerate(scripts):
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
                tf.write(sc)
                tf_path = tf.name
            try:
                chk = subprocess.run(["node", "--check", tf_path], capture_output=True, text=True)
                assert chk.returncode == 0, f"JS syntax error on {route}#script{idx}:\n{chk.stderr}"
            finally:
                os.unlink(tf_path)
