from __future__ import annotations

import time
from typing import Any

import psycopg
from flask import Blueprint, jsonify, redirect, render_template_string, request

from base.cellgemma_client import (
    CELLGEMMA_CACHE_DIR,
    DB_URI,
    CellGemmaClient,
    ensure_cellgemma_tables,
)
from base.cellgemma_validation import (
    PIPELINE_CELLGEMMA_SPECS,
    assemble_chimera_and_trifusion_3d,
    fetch_cached_validations,
    resolve_pipeline_lead_triad,
    run_all_pipeline_validations,
    validate_pipeline_chimera_vs_trifusion,
)

cellgemma_bp = Blueprint("cellgemma", __name__)


@cellgemma_bp.route("/api/cellgemma/status")
def api_cellgemma_status():
    prov = CellGemmaClient.resolve_active_provider()
    decoders_present = [
        d for d in ("tahoe", "k562", "norman", "sciplex")
        if (CELLGEMMA_CACHE_DIR / "decoders" / d / "model.safetensors").is_file()
    ]
    kg_ready = (CELLGEMMA_CACHE_DIR / "kg_sentences.json").is_file()
    controls_ready = (CELLGEMMA_CACHE_DIR / "controls_sample.json").is_file()

    with psycopg.connect(DB_URI, autocommit=True) as conn:
        ensure_cellgemma_tables(conn)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*) AS tot_perts,
                    COUNT(*) FILTER (WHERE inference_mode NOT LIKE '%%fallback%%') AS gpu_perts
                FROM bio_cellgemma_perturbations;
                """
            )
            tot_perts, gpu_perts = cur.fetchone()
            cur.execute(
                """
                SELECT
                    COUNT(DISTINCT pipeline_id) AS val_pipes,
                    COUNT(*) FILTER (WHERE structural_gate_pass) AS pass_3d,
                    COALESCE(AVG(composite_cellular_score), 0.0) AS avg_sc
                FROM bio_chimera_trifusion_validations;
                """
            )
            val_pipes, pass_3d, avg_sc = cur.fetchone()

    return jsonify(
        {
            "status": "ok",
            "model_id": "google/cellgemma-e4b",
            "active_provider": prov,
            "decoders_cached": decoders_present,
            "kg_ready": kg_ready,
            "controls_ready": controls_ready,
            "kg_genes_count": 19881 if kg_ready else 0,
            "cached_perturbations": int(tot_perts or 0),
            "live_gpu_perturbations": int(gpu_perts or 0),
            "validated_pipelines": int(val_pipes or 0),
            "total_compiled_pipelines": len(PIPELINE_CELLGEMMA_SPECS),
            "structural_3d_passes": int(pass_3d or 0),
            "mean_composite_score": round(float(avg_sc or 0.0), 4),
            "env_config_guide": {
                "openai_vllm": "CELLGEMMA_API_URL=http://gpu-host:8000/v1 CELLGEMMA_API_KEY=...",
                "hf_endpoint": "CELLGEMMA_HF_ENDPOINT_URL=https://...endpoints.huggingface.cloud HF_TOKEN=hf_...",
                "vertex_ai": "CELLGEMMA_VERTEX_URL=https://...-aiplatform.googleapis.com/... GOOGLE_API_KEY=...",
                "hf_space_zerogpu": "Default zero-key live CUDA Space (set HF_TOKEN for expanded ZeroGPU quota)",
            },
        }
    )


@cellgemma_bp.route("/api/cellgemma/validations")
def api_cellgemma_validations():
    pid = (request.args.get("pipeline") or "").strip() or None
    ensure_flag = (request.args.get("ensure") or "1").strip() not in ("0", "false", "False")

    with psycopg.connect(DB_URI, autocommit=True) as conn:
        rows = fetch_cached_validations(conn=conn, pipeline_id=pid)
        if ensure_flag and not rows:
            if pid and pid in PIPELINE_CELLGEMMA_SPECS:
                rows = [validate_pipeline_chimera_vs_trifusion(pid, conn=conn)]
            elif not pid:
                rows = run_all_pipeline_validations(conn=conn)
    return jsonify(
        {
            "status": "ok",
            "count": len(rows),
            "validations": rows,
        }
    )


@cellgemma_bp.route("/api/cellgemma/validate_pipeline", methods=["POST"])
def api_cellgemma_validate_pipeline():
    payload = request.get_json(silent=True) or {}
    pid = str(payload.get("pipeline_id") or "kaist-colorectal-cancer-reversion").strip()
    if pid not in PIPELINE_CELLGEMMA_SPECS:
        return jsonify({"status": "error", "error": f"Unknown pipeline_id '{pid}'."}), 400

    m1 = (str(payload.get("m1_id") or "").strip() or None)
    m2 = (str(payload.get("m2_id") or "").strip() or None)
    m3 = (str(payload.get("m3_id") or "").strip() or None)
    force_refresh = bool(payload.get("force_refresh", False))
    refresh_fallback = bool(payload.get("refresh_fallback", True))

    res = validate_pipeline_chimera_vs_trifusion(
        pipeline_id=pid,
        m1_override=m1,
        m2_override=m2,
        m3_override=m3,
        force_refresh=force_refresh,
        refresh_fallback=refresh_fallback,
    )
    return jsonify({"status": "ok", "validation": res})


@cellgemma_bp.route("/api/cellgemma/predict", methods=["POST"])
def api_cellgemma_predict():
    payload = request.get_json(silent=True) or {}
    perturbations: list[dict[str, Any]] = payload.get("perturbations") or []

    if not perturbations:
        arch = str(payload.get("architecture") or "single_crispr").strip().lower()
        if arch == "drug_smiles":
            smiles = str(payload.get("smiles") or "").strip()
            if not smiles:
                return jsonify({"status": "error", "error": "Drug SMILES string is required."}), 400
            perturbations = [
                {
                    "kind": "drug",
                    "drug_name": str(payload.get("drug_name") or "Custom Compound")[:60],
                    "smiles": smiles[:200],
                    "concentration_um": float(payload.get("concentration_um") or 0.5),
                }
            ]
        else:
            genes_raw = [
                str(payload.get("gene_m1") or "").strip().upper(),
                str(payload.get("gene_m2") or "").strip().upper(),
                str(payload.get("gene_m3") or "").strip().upper(),
            ]
            if arch == "single_crispr":
                genes_use = [g for g in genes_raw[:1] if g]
            elif arch == "chimera_2mod":
                genes_use = [g for g in genes_raw[:2] if g]
            else:
                genes_use = [g for g in genes_raw[:3] if g]
            if not genes_use:
                return jsonify({"status": "error", "error": "At least one valid human HGNC gene symbol is required."}), 400
            perturbations = [{"kind": "crispr", "gene": g} for g in genes_use]

    dataset = str(payload.get("control_dataset") or "k562").strip().lower()
    cell_idx = max(0, min(99, int(payload.get("cell_idx") or 0)))
    force_refresh = bool(payload.get("force_refresh", False))
    label = str(payload.get("label") or "").strip()

    try:
        cg = CellGemmaClient()
        res = cg.predict_perturbation(
            perturbations=perturbations,
            control_dataset=dataset,
            cell_idx=cell_idx,
            label=label,
            force_refresh=force_refresh,
            refresh_fallback=True,
        )
        return jsonify({"status": "ok", "prediction": res})
    except ValueError as exc:
        return jsonify({"status": "error", "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"status": "error", "error": f"CellGemma inference failed: {exc}"}), 500


@cellgemma_bp.route("/api/trifusion_3d")
def api_trifusion_3d():
    t0 = time.perf_counter()
    pid = (request.args.get("pipeline") or "kaist-colorectal-cancer-reversion").strip()
    if pid not in PIPELINE_CELLGEMMA_SPECS:
        pid = "kaist-colorectal-cancer-reversion"

    with psycopg.connect(DB_URI, autocommit=True) as conn:
        def_m1, def_m2, def_m3 = resolve_pipeline_lead_triad(conn, pid)
        m1_id = (request.args.get("anchor") or "").strip() or def_m1
        m2_id = (request.args.get("scissor") or "").strip() or def_m2
        m3_id = (request.args.get("sink") or "").strip() or def_m3
        res = assemble_chimera_and_trifusion_3d(conn, m1_id, m2_id, m3_id, clearance_angstroms=28.0)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return jsonify(
        {
            "status": "ok",
            "pipeline_id": pid,
            "m1_id": m1_id,
            "m2_id": m2_id,
            "m3_id": m3_id,
            "chimera_pdb": res["chimera_pdb"],
            "trifusion_pdb": res["trifusion_pdb"],
            "chimera_globular": res["chimera_glob"],
            "trifusion_globular": res["trifusion_glob"],
            "min_interchain_ca_angstrom": res["min_interchain_ca_angstrom"],
            "pdb_sources": res.get("pdb_sources", {}),
            "structural_gate_pass": res["structural_gate_pass"],
            "elapsed_ms": elapsed_ms,
        }
    )


CELLGEMMA_LAB_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>CellGemma Virtual Cell &amp; Chimera/Trifusion Lab | pg_bio</title>
    <script src="https://3Dmol.org/build/3Dmol-min.js"></script>
    <style>
        :root {
            color-scheme: dark;
            --bg-main: #030712;
            --bg-card: #0b1120;
            --bg-panel: #060b16;
            --border: #1e293b;
            --text-main: #f8fafc;
            --text-muted: #94a3b8;
            --accent: #38bdf8;
            --emerald: #34d399;
            --amber: #fbbf24;
            --rose: #fb7185;
        }
        * { box-sizing: border-box; }
        /* CRITICAL: Ensure author grid/flex rules never override HTML [hidden] */
        [hidden] { display: none !important; }

        body {
            margin: 0;
            font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background: var(--bg-main);
            color: var(--text-main);
            line-height: 1.5;
        }
        .visually-hidden:where(:not(:focus-within, :active)) {
            position: absolute !important;
            clip-path: inset(50%) !important;
            overflow: hidden !important;
            width: 1px !important;
            height: 1px !important;
            margin: -1px !important;
            padding: 0 !important;
            border: 0 !important;
            white-space: nowrap !important;
        }
        a.skip-link:focus-visible {
            position: fixed;
            inset-block-start: 0.5rem;
            inset-inline-start: 0.5rem;
            z-index: 9999;
            background: #0284c7;
            color: #ffffff;
            padding: 0.6rem 1rem;
            border-radius: 6px;
            font-weight: 700;
            text-decoration: none;
        }
        :where(a:any-link, button, input, select):focus-visible {
            outline: 3px solid var(--accent);
            outline-offset: 2px;
        }
        header.topbar {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 1rem;
            flex-wrap: wrap;
            padding: 0.85rem 1.25rem;
            background: #070d1a;
            border-block-end: 1px solid var(--border);
        }
        header.topbar h1 {
            margin: 0;
            font-size: 1.15rem;
            font-weight: 800;
            color: #f8fafc;
        }
        nav.primary-nav {
            display: flex;
            align-items: center;
            gap: 0.5rem;
            flex-wrap: wrap;
        }
        .nav-link {
            display: inline-flex;
            align-items: center;
            min-block-size: 38px;
            padding: 0.35rem 0.75rem;
            border-radius: 6px;
            border: 1px solid #334155;
            background: #0f172a;
            color: #e2e8f0;
            text-decoration: none;
            font: inherit;
            font-size: 0.82rem;
            font-weight: 700;
            cursor: pointer;
        }
        .nav-link:hover { border-color: var(--accent); color: #ffffff; }
        main {
            max-inline-size: 1560px;
            margin-inline: auto;
            padding: 1rem 1.25rem 2.5rem;
            display: flex;
            flex-direction: column;
            gap: 1rem;
        }

        /* Toggletip `i` buttons & Popovers per modern-web-guidance `interest-triggered-tooltips` */
        [interestfor] {
            --interest-delay-start: 0.14s;
            interest-delay-start: var(--interest-delay-start);
            --interest-delay-end: 0.12s;
            interest-delay-end: var(--interest-delay-end);
        }
        main:has([interestfor]:is(:interest-source, .interest-source)) [interestfor] {
            --interest-delay-start: 0s;
        }
        .info-btn {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            inline-size: 24px;
            block-size: 24px;
            min-inline-size: 24px;
            min-block-size: 24px;
            padding: 0;
            border-radius: 999px;
            border: 1px solid #475569;
            background: rgba(56, 189, 248, 0.14);
            color: #7dd3fc;
            font-family: ui-monospace, monospace;
            font-size: 0.74rem;
            font-weight: 800;
            cursor: pointer;
            vertical-align: middle;
        }
        .info-btn:hover, .info-btn:is(:interest-source, .interest-source) {
            background: #38bdf8;
            color: #020617;
            border-color: #bae6fd;
        }
        .hint-popover {
            max-inline-size: min(390px, 92vw);
            background: #0f172a;
            color: #f8fafc;
            border: 1px solid #38bdf8;
            border-radius: 10px;
            padding: 0.75rem 0.9rem;
            box-shadow: 0 18px 44px rgba(0, 0, 0, 0.85);
            font-size: 0.79rem;
            line-height: 1.48;
            z-index: 9999;
        }
        .hint-popover:is(:popover-open, .\:popover-open) {
            display: block;
        }
        @supports not selector(:popover-open) {
            [popover]:not(.\:popover-open) { display: none; }
        }
        @supports (position-area: block-end) {
            .hint-popover {
                inset: auto;
                margin: 0.35rem 0;
                position-area: block-end span-inline-end;
                position-try-fallbacks: flip-block, flip-inline, flip-block flip-inline;
            }
        }
        .hint-popover code {
            color: #67e8f9;
            background: #020617;
            padding: 0.08rem 0.3rem;
            border-radius: 4px;
            font-size: 0.75rem;
        }
        .formula-pill {
            margin-block-top: 0.45rem;
            padding: 0.35rem 0.55rem;
            background: #020617;
            border: 1px solid #1e293b;
            border-radius: 6px;
            font-family: ui-monospace, monospace;
            font-size: 0.72rem;
            color: #a5f3fc;
        }

        /* 3-Zone Threshold Band + Live Pin (`▲`) Meter (unified with `/` swarm_web.py) */
        .thresh-meter-wrap {
            position: relative;
            inline-size: 100%;
            margin: 0.45rem 0 0.75rem 0;
        }
        .thresh-meter {
            display: grid;
            grid-template-columns: 1fr 1fr 1.2fr;
            column-gap: 2px;
            block-size: 8px;
            border-radius: 999px;
            overflow: hidden;
            background: #020617;
            border: 1px solid #334155;
        }
        .thresh-pin {
            position: absolute;
            inset-block-start: 8px;
            transform: translateX(-50%);
            color: #ffffff;
            font-size: 0.68rem;
            line-height: 1;
            pointer-events: none;
            user-select: none;
            text-shadow: 0 1px 3px rgba(2, 6, 23, 0.98);
        }
        .thresh-legend {
            display: grid;
            grid-template-columns: 1fr 1fr 1.2fr;
            column-gap: 4px;
            font-size: 0.66rem;
            font-family: ui-monospace, monospace;
            line-height: 1.25;
            color: #94a3b8;
        }
        .zone-tag {
            display: inline-block;
            padding: 0.1rem 0.45rem;
            border-radius: 999px;
            font-size: 0.68rem;
            font-weight: 800;
            font-family: ui-monospace, monospace;
        }
        .zone-good { background: rgba(16, 185, 129, 0.18); border: 1px solid #10b981; color: #34d399; }
        .zone-mid  { background: rgba(245, 158, 11, 0.16); border: 1px solid #f59e0b; color: #fbbf24; }
        .zone-bad  { background: rgba(244, 63, 94, 0.18); border: 1px solid #f43f5e; color: #fb7185; }
        .zone-info { background: rgba(56, 189, 248, 0.18); border: 1px solid #38bdf8; color: #7dd3fc; }

        .provider-banner {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
            gap: 0.75rem;
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 10px;
            padding: 0.85rem 1rem;
        }
        .kpi-box {
            background: var(--bg-panel);
            border: 1px solid #1e293b;
            border-radius: 8px;
            padding: 0.6rem 0.8rem;
        }
        .kpi-hdr {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 0.4rem;
        }
        .kpi-box .lbl { font-size: 0.74rem; color: var(--text-muted); font-weight: 600; }
        .kpi-box .val { font-size: 0.96rem; font-weight: 800; font-family: ui-monospace, monospace; color: var(--emerald); display: block; margin-block-top: 0.2rem; }

        .studio-grid {
            display: grid;
            grid-template-columns: minmax(350px, 1.05fr) minmax(380px, 1.1fr);
            gap: 1rem;
        }
        @media (max-width: 1060px) {
            .studio-grid { grid-template-columns: 1fr; }
        }
        .card {
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 10px;
            padding: 1rem;
        }
        .card-hdr-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 0.5rem;
            margin-block-end: 0.75rem;
        }
        .card h2 {
            margin: 0;
            font-size: 1rem;
            color: var(--accent);
        }
        fieldset.arch-fieldset {
            border: 1px solid #334155;
            border-radius: 8px;
            padding: 0.65rem 0.85rem;
            margin: 0 0 1rem 0;
        }
        fieldset.arch-fieldset legend {
            padding: 0 0.4rem;
            font-size: 0.82rem;
            font-weight: 700;
            color: #e2e8f0;
        }
        .radio-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
            gap: 0.45rem;
        }
        .radio-row {
            display: flex;
            align-items: center;
            gap: 0.45rem;
            min-block-size: 40px;
        }
        .radio-row input[type="radio"] {
            accent-color: var(--accent);
            inline-size: 1.1rem;
            block-size: 1.1rem;
            margin: 0;
        }
        .field-group {
            display: flex;
            flex-direction: column;
            gap: 0.25rem;
            margin-block-end: 0.85rem;
        }
        .field-group label {
            font-size: 0.84rem;
            font-weight: 700;
            color: #e2e8f0;
        }
        .hint { font-size: 0.75rem; color: var(--text-muted); }
        .form-row-3 {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
            gap: 0.65rem;
        }
        input[type="text"], select {
            font: inherit;
            font-size: max(1rem, 1em);
            min-block-size: 48px;
            padding: 0.55rem 0.75rem;
            border-radius: 6px;
            border: 1px solid #475569;
            background: #020617;
            color: #f8fafc;
            inline-size: 100%;
        }
        input:user-invalid { border-color: var(--rose); }
        .btn-row {
            display: flex;
            gap: 0.5rem;
            flex-wrap: wrap;
            align-items: center;
        }
        button.btn-primary, button.btn-secondary {
            font: inherit;
            font-size: 0.86rem;
            font-weight: 700;
            min-block-size: 44px;
            min-inline-size: 44px;
            padding: 0.45rem 0.9rem;
            border-radius: 6px;
            cursor: pointer;
            border: 1px solid transparent;
        }
        button.btn-primary {
            background: #0284c7;
            border-color: #38bdf8;
            color: #ffffff;
        }
        button.btn-primary:disabled { opacity: 0.6; cursor: wait; }
        button.btn-secondary {
            background: #0f172a;
            border-color: #334155;
            color: #e2e8f0;
        }
        button.btn-secondary[aria-pressed="true"] {
            background: rgba(16, 185, 129, 0.2);
            border-color: var(--emerald);
            color: var(--emerald);
            text-decoration: underline;
            text-underline-offset: 4px;
        }
        .preset-strip {
            display: flex;
            gap: 0.4rem;
            flex-wrap: wrap;
            margin-block-end: 0.85rem;
        }
        .preset-chip {
            font: inherit;
            font-size: 0.75rem;
            font-weight: 700;
            min-block-size: 34px;
            padding: 0.25rem 0.65rem;
            border-radius: 999px;
            border: 1px solid #334155;
            background: #091122;
            color: #bae6fd;
            cursor: pointer;
        }
        .preset-chip:hover { border-color: var(--accent); color: #ffffff; }
        .status-banner {
            margin-block-top: 0.65rem;
            padding: 0.6rem 0.8rem;
            border-radius: 6px;
            background: #060d1b;
            border: 1px solid #1e293b;
            font-size: 0.8rem;
            color: #cbd5e1;
        }
        .lfc-meters {
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 0.65rem;
            margin-block: 0.75rem;
        }
        @media (max-width: 640px) {
            .lfc-meters { grid-template-columns: 1fr; }
        }
        .lfc-box {
            background: var(--bg-panel);
            border: 1px solid #1e293b;
            border-radius: 8px;
            padding: 0.6rem 0.75rem;
        }
        .lfc-top {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 0.35rem;
        }
        .lfc-box .k { font-size: 0.74rem; color: #cbd5e1; font-weight: 700; }
        .lfc-val-row {
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            gap: 0.4rem;
            margin-block-top: 0.2rem;
        }
        .lfc-box .v { font-size: 1rem; font-weight: 800; font-family: ui-monospace, monospace; }
        .gene-cols {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 0.65rem;
        }
        @media (max-width: 640px) {
            .gene-cols { grid-template-columns: 1fr; }
        }
        .gene-list {
            list-style: none;
            padding: 0;
            margin: 0.35rem 0 0 0;
            display: flex;
            flex-direction: column;
            gap: 0.3rem;
        }
        .gene-item {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 0.5rem;
            padding: 0.35rem 0.55rem;
            border-radius: 5px;
            background: #060b16;
            border: 1px solid #1e293b;
            font-size: 0.76rem;
        }
        #trifusion-viewer {
            inline-size: 100%;
            block-size: 330px;
            position: relative;
            border-radius: 8px;
            border: 1px solid #1e293b;
            background: #020617;
            overflow: hidden;
        }
        .struct-audit-grid {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 0.65rem;
            margin-block-top: 0.65rem;
        }
        @media (max-width: 820px) {
            .struct-audit-grid { grid-template-columns: 1fr; }
        }

        /* Responsive Data Table per modern-web-guidance (fixed sticky column 1 overlap!) */
        .table-wrapper {
            overflow: auto;
            max-inline-size: 100%;
            max-block-size: min(640px, 80vh);
            container-type: inline-size;
            border: 1px solid var(--border);
            border-radius: 8px;
        }
        table.val-table {
            inline-size: 100%;
            border-collapse: separate;
            border-spacing: 0;
            font-size: 0.8rem;
            --label-2: "Mode & Source";
            --label-3: "Triad (M1·M2·M3)";
            --label-4: "3D Flory & Elong (2Ch → 3Ch)";
            --label-5: "Synergy / Detox ΔLFC";
            --label-6: "Cell Score";
            --label-7: "Gate Verdict";
            --label-8: "Actions";
        }
        table.val-table caption {
            text-align: start;
            padding: 0.65rem 0.85rem;
            font-weight: 800;
            color: #e2e8f0;
            background: #070d1a;
            border-block-end: 1px solid var(--border);
        }
        table.val-table thead {
            position: sticky;
            inset-block-start: 0;
            z-index: 3;
            background: #0f172a;
        }
        table.val-table th, table.val-table td {
            padding: 0.55rem 0.7rem;
            border-block-end: 1px solid #1e293b;
            text-align: start;
            white-space: nowrap;
            vertical-align: middle;
        }
        table.val-table thead th:first-child {
            position: sticky;
            inset-inline-start: 0;
            z-index: 4;
            background: #0f172a;
            border-inline-end: 1px solid #334155;
        }
        table.val-table tbody th {
            position: sticky;
            inset-inline-start: 0;
            z-index: 2;
            background: #09101f;
            border-inline-end: 1px solid #334155;
            color: var(--accent);
            font-family: ui-monospace, monospace;
        }
        @container (width < 720px) {
            table.val-table, table.val-table thead, table.val-table tbody, table.val-table tr, table.val-table th, table.val-table td {
                display: block;
                white-space: normal;
            }
            table.val-table thead { display: none; }
            table.val-table tr {
                margin-block-end: 0.85rem;
                border: 1px solid #334155;
                border-radius: 6px;
            }
            table.val-table tbody th {
                position: sticky;
                inset-block-start: 0;
                z-index: 2;
                background: #111c33;
                border-inline-end: none;
            }
            table.val-table td:nth-child(2)::before { content: var(--label-2) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(3)::before { content: var(--label-3) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(4)::before { content: var(--label-4) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(5)::before { content: var(--label-5) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(6)::before { content: var(--label-6) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(7)::before { content: var(--label-7) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(8)::before { content: var(--label-8) ": "; font-weight: 700; color: #94a3b8; }
        }

        dialog#cg-guide-dialog {
            max-inline-size: min(880px, 94vw);
            max-block-size: 88vh;
            overflow-y: auto;
            background: #0b1324;
            color: #f8fafc;
            border: 1px solid #38bdf8;
            border-radius: 12px;
            padding: 1.25rem 1.4rem;
            box-shadow: 0 24px 64px rgba(0, 0, 0, 0.85);
        }
        dialog#cg-guide-dialog::backdrop {
            background: rgba(2, 6, 23, 0.82);
            backdrop-filter: blur(4px);
        }
    </style>
</head>
<body>
    <a href="#main-content" class="skip-link visually-hidden">Skip to main content</a>
    <header class="topbar">
        <h1 id="page-title" tabindex="-1">🧬 Google DeepMind CellGemma · Virtual Cell &amp; Chimera/Trifusion Lab</h1>
        <nav class="primary-nav" aria-label="Primary">
            <button type="button" class="nav-link" style="border-color:#38bdf8;color:#7dd3fc;" commandfor="cg-guide-dialog" command="show-modal">📖 Metric &amp; Threshold Guide</button>
            <a class="nav-link" href="/">🧪 Pipelines</a>
            <a class="nav-link" href="/telemetry">📊 Telemetry &amp; Health</a>
            <a class="nav-link" href="/discovery">🛰️ Swarm</a>
            <a class="nav-link" href="/compare">🔬 3D Lab</a>
            <a class="nav-link" href="/tpp">🌡️ TPP Lab</a>
        </nav>
    </header>

    <main id="main-content">
        <!-- Top 4 KPI Cards with Helper Toggletips -->
        <div class="provider-banner" id="provider-banner">
            <div class="kpi-box">
                <div class="kpi-hdr">
                    <span class="lbl">Active CellGemma API Provider</span>
                    <button type="button" class="info-btn" interestfor="tip-kpi-provider" popovertarget="tip-kpi-provider" popovertargetaction="show" aria-label="Explain Active CellGemma API Provider">i</button>
                    <div id="tip-kpi-provider" popover="hint" class="hint-popover">
                        <strong>Stage-1 Causal LLM Inference Backend</strong><br>
                        Routes prompts to <code>CELLGEMMA_API_URL</code> (OpenAI/vLLM), <code>CELLGEMMA_HF_ENDPOINT_URL</code>, <code>CELLGEMMA_VERTEX_URL</code>, or defaults to Google DeepMind's live ZeroGPU CUDA Space (<code>hf_space_zerogpu</code>). Set <code>HF_TOKEN</code> or <code>CELLGEMMA_API_URL</code> for unlimited live 4B GPU calls without anonymous IP quota limits.
                    </div>
                </div>
                <span class="val" id="st-provider">Loading…</span>
            </div>

            <div class="kpi-box">
                <div class="kpi-hdr">
                    <span class="lbl">Pure-NumPy Safetensors Decoders</span>
                    <button type="button" class="info-btn" interestfor="tip-kpi-decoders" popovertarget="tip-kpi-decoders" popovertargetaction="show" aria-label="Explain Safetensors ExpressionDecoders">i</button>
                    <div id="tip-kpi-decoders" popover="hint" class="hint-popover">
                        <strong>Stage-2 Continuous LFC Reconstruction (Zero PyTorch RAM)</strong><br>
                        CellGemma outputs ranked <code>+GENE / -GENE</code> residual tokens in Stage 1, then maps rank &amp; baseline expression to continuous log<sub>2</sub>(CPM+1) shifts via dataset-specific <code>model.safetensors</code> MLPs (<code>tahoe</code> A549 drugs, <code>k562</code> CRISPR, <code>norman</code> multi-gene epistasis) + 19,881 STRING Knowledge-Graph gene embeddings.
                    </div>
                </div>
                <span class="val" id="st-decoders">—</span>
            </div>

            <div class="kpi-box">
                <div class="kpi-hdr">
                    <span class="lbl">Cached Perturbations (Live GPU / Total)</span>
                    <button type="button" class="info-btn" interestfor="tip-kpi-perts" popovertarget="tip-kpi-perts" popovertargetaction="show" aria-label="Explain Cached Perturbations Provenance">i</button>
                    <div id="tip-kpi-perts" popover="hint" class="hint-popover">
                        <strong>Live GPU vs. Quota-Fallback Transparency</strong><br>
                        • <strong>GPU runs:</strong> Stage-1 tokens generated directly by <code>google/cellgemma-e4b</code> on NVIDIA CUDA.<br>
                        • <strong>Quota-Fallback runs:</strong> When anonymous Hugging Face ZeroGPU hits its ~3-run/IP limit without <code>HF_TOKEN</code>, <code>pg_bio</code> computes ligand descriptors (<code>MW, cLogP, TPSA</code>) + STRING KG edges and decodes via the exact official <code>.safetensors</code> MLP, badged explicitly as <code>🟡 Quota-Fallback</code>.
                    </div>
                </div>
                <span class="val" id="st-perts">—</span>
            </div>

            <div class="kpi-box">
                <div class="kpi-hdr">
                    <span class="lbl">12-Pipeline Chimera vs. Trifusion Gate</span>
                    <button type="button" class="info-btn" interestfor="tip-kpi-gate" popovertarget="tip-kpi-gate" popovertargetaction="show" aria-label="Explain 12-Pipeline Chimera vs Trifusion Gate">i</button>
                    <div id="tip-kpi-gate" popover="hint" class="hint-popover">
                        <strong>Why Validate 3-Domain Trifusion Over 2-Domain Chimera?</strong><br>
                        A 2-domain Chimera (<code>M1⊕M2</code>) cleaves the substrate into intermediate <code>[I](t)</code>, which can accumulate and cause cellular toxicity or product inhibition (<i>K<sub>i</sub></i>). Adding Module 3 (<code>M3_Sink</code>) channels <code>[I](t) → [P](t)</code> (or locks the 3rd transcription factor hub in KAIST BENEIN), verified both in 3D (28 Å clash-free Flory compactness) and single-cell LFC.
                    </div>
                </div>
                <span class="val" id="st-pipes">—</span>
            </div>
        </div>

        <div class="studio-grid">
            <!-- Left Card: Single-Cell Perturbation & Threshold Meters -->
            <section class="card" aria-labelledby="pert-heading">
                <div class="card-hdr-row">
                    <h2 id="pert-heading">1. Single-Cell Perturbation &amp; Epistasis Predictor (<code>google/cellgemma-e4b</code>)</h2>
                    <button type="button" class="info-btn" interestfor="tip-sec-pert" popovertarget="tip-sec-pert" popovertargetaction="show" aria-label="How to read Single-Cell Perturbation LFCs">i</button>
                    <div id="tip-sec-pert" popover="hint" class="hint-popover">
                        <strong>What is LFC (Log<sub>2</sub> Fold-Change)?</strong><br>
                        <code>LFC = Pred_Expr − Ctrl_Expr</code> in <code>log<sub>2</sub>(CPM + 1)</code> units relative to unperturbed control cell #0:<br>
                        • <code>+1.00 LFC</code> = <strong>2.0×</strong> mRNA increase (doubled)<br>
                        • <code>+0.35 LFC</code> = <strong>1.27×</strong> (+27% upregulation)<br>
                        • <code>0.00 LFC</code> = No change from unperturbed baseline<br>
                        • <code>−1.00 LFC</code> = <strong>0.50×</strong> mRNA decrease (halved)
                    </div>
                </div>

                <div class="preset-strip" role="group" aria-label="Quick biological presets">
                    <button type="button" class="preset-chip" data-preset="kaist_trifusion">🧬 KAIST Trifusion (FOXA2+HDAC2+MYB)</button>
                    <button type="button" class="preset-chip" data-preset="kaist_chimera">🔗 KAIST Chimera (FOXA2+HDAC2)</button>
                    <button type="button" class="preset-chip" data-preset="panobinostat">💊 Panobinostat (HDACi SMILES)</button>
                    <button type="button" class="preset-chip" data-preset="ptfe_tfa">⚠️ PTFE Stalled Acid [I](t)</button>
                    <button type="button" class="preset-chip" data-preset="skin_ester">🧴 Skin Geranyl Lactate Sink [P](t)</button>
                </div>

                <form id="cg-predict-form" action="/api/cellgemma/predict" method="post" novalidate>
                    <fieldset class="arch-fieldset">
                        <legend>Perturbation Architecture</legend>
                        <div class="radio-grid">
                            <div class="radio-row">
                                <input type="radio" id="arch-trifusion" name="architecture" value="trifusion_3mod" checked>
                                <label for="arch-trifusion">3-Module Trifusion (M1⊕M2⊕M3)</label>
                            </div>
                            <div class="radio-row">
                                <input type="radio" id="arch-chimera" name="architecture" value="chimera_2mod">
                                <label for="arch-chimera">2-Module Chimera (M1⊕M2)</label>
                            </div>
                            <div class="radio-row">
                                <input type="radio" id="arch-single" name="architecture" value="single_crispr">
                                <label for="arch-single">Single CRISPR Knockdown</label>
                            </div>
                            <div class="radio-row">
                                <input type="radio" id="arch-drug" name="architecture" value="drug_smiles">
                                <label for="arch-drug">Small-Molecule SMILES</label>
                            </div>
                        </div>
                    </fieldset>

                    <div id="gene-inputs-wrap" class="form-row-3">
                        <div class="field-group">
                            <label for="gene-m1">Module 1 Gene (HGNC)</label>
                            <span id="gene-m1-hint" class="hint">e.g. FOXA2, DNMT1</span>
                            <input type="text" id="gene-m1" name="gene_m1" value="FOXA2" required maxlength="20"
                                   aria-describedby="gene-m1-hint" autocorrect="off" autocapitalize="characters" spellcheck="false">
                        </div>
                        <div class="field-group" id="fg-gene-m2">
                            <label for="gene-m2">Module 2 Gene (HGNC)</label>
                            <span id="gene-m2-hint" class="hint">e.g. HDAC2, PSMB8</span>
                            <input type="text" id="gene-m2" name="gene_m2" value="HDAC2" maxlength="20"
                                   aria-describedby="gene-m2-hint" autocorrect="off" autocapitalize="characters" spellcheck="false">
                        </div>
                        <div class="field-group" id="fg-gene-m3">
                            <label for="gene-m3">Module 3 Sink Gene</label>
                            <span id="gene-m3-hint" class="hint">e.g. MYB, MYC</span>
                            <input type="text" id="gene-m3" name="gene_m3" value="MYB" maxlength="20"
                                   aria-describedby="gene-m3-hint" autocorrect="off" autocapitalize="characters" spellcheck="false">
                        </div>
                    </div>

                    <div id="drug-inputs-wrap" hidden>
                        <div class="field-group">
                            <label for="drug-name">Compound / Metabolite Name</label>
                            <input type="text" id="drug-name" name="drug_name" value="Panobinostat" maxlength="60">
                        </div>
                        <div class="field-group">
                            <label for="drug-smiles">Canonical SMILES String</label>
                            <span id="smiles-hint" class="hint">Evaluated in A549 epithelial cells (Tahoe) + pg_bio ligand descriptors</span>
                            <input type="text" id="drug-smiles" name="smiles" value="Cc1[nH]c2ccccc2c1CCNCc1ccc(/C=C/C(=O)NO)cc1"
                                   maxlength="200" aria-describedby="smiles-hint" autocorrect="off" autocapitalize="none" spellcheck="false">
                        </div>
                    </div>

                    <div class="btn-row">
                        <button type="submit" class="btn-primary" id="btn-run-predict">🧬 Run CellGemma Prediction</button>
                    </div>
                </form>

                <div id="cg-live-status" class="status-banner" role="status" aria-live="polite">
                    Ready — select a preset or run any single, Chimera, or Trifusion perturbation.
                </div>

                <!-- 4 Biomarker LFC Cards WITH 3-Zone Threshold Bands & Live Pin (`▲`) -->
                <div class="lfc-meters">
                    <!-- 1. Proliferation -->
                    <div class="lfc-box">
                        <div class="lfc-top">
                            <span class="k">Proliferation &amp; Nucleolar LFC</span>
                            <button type="button" class="info-btn" interestfor="tip-m-prolif" popovertarget="tip-m-prolif" popovertargetaction="show" aria-label="Explain Proliferation and Nucleolar LFC thresholds">i</button>
                            <div id="tip-m-prolif" popover="hint" class="hint-popover">
                                <strong>Mitotic &amp; Ribosome Factory Axis</strong><br>
                                Mean LFC across shifted proliferation drivers (<code>MYC, NOLC1, NCL, NPM1, PTMA, H1-4, MKI67, TOP2A</code>).<br>
                                • <strong>Oncology goal:</strong> Strongly negative (<code>≤ −0.35</code>, e.g. KAIST Trifusion <code>−0.87</code>) shuts down rapid tumor division.<br>
                                • <strong>Biosafety goal:</strong> Near <code>0.00</code> means benign metabolites neither hyper-stimulate nor crash host division.
                                <div class="formula-pill">🟢 ≤ −0.35 Arrest · 🟡 −0.35..+0.10 Neutral · 🔴 &gt; +0.10 Hyper-Growth</div>
                            </div>
                        </div>
                        <div class="lfc-val-row">
                            <span class="v" id="res-prolif">—</span>
                            <span class="zone-tag zone-mid" id="tag-prolif">—</span>
                        </div>
                        <div class="thresh-meter-wrap">
                            <div class="thresh-meter">
                                <div style="background:#10b981;"></div>
                                <div style="background:#f59e0b;"></div>
                                <div style="background:#f43f5e;"></div>
                            </div>
                            <div class="thresh-pin" id="pin-prolif" style="left:50%;">▲</div>
                        </div>
                        <div class="thresh-legend">
                            <span style="color:#34d399;">≤−0.35 Arrest</span>
                            <span style="color:#fbbf24;">−0.35..+0.10</span>
                            <span style="color:#fb7185;">&gt;+0.10 Growth</span>
                        </div>
                    </div>

                    <!-- 2. Differentiation & MHC-I -->
                    <div class="lfc-box">
                        <div class="lfc-top">
                            <span class="k">Differentiation &amp; MHC-I LFC</span>
                            <button type="button" class="info-btn" interestfor="tip-m-diff" popovertarget="tip-m-diff" popovertargetaction="show" aria-label="Explain Differentiation and MHC-I LFC thresholds">i</button>
                            <div id="tip-m-diff" popover="hint" class="hint-popover">
                                <strong>Lineage Maturation &amp; Surface Antigen Presentation</strong><br>
                                Mean LFC across terminal differentiation &amp; T-cell visibility markers (<code>CDKN1A, H1-0, H3-3B, B2M, HLA-A, CALR, ICAM1, GYPB, ALAS2, AQP3</code>).<br>
                                • <strong>Goal:</strong> Positive (<code>≥ +0.25</code>) indicates chromatin unpacking, cell-cycle brake p21, or MHC-I antigen presentation.
                                <div class="formula-pill">🔴 &lt; −0.10 Silenced · 🟡 −0.10..+0.25 Basal · 🟢 ≥ +0.25 Active</div>
                            </div>
                        </div>
                        <div class="lfc-val-row">
                            <span class="v" id="res-diff">—</span>
                            <span class="zone-tag zone-mid" id="tag-diff">—</span>
                        </div>
                        <div class="thresh-meter-wrap">
                            <div class="thresh-meter">
                                <div style="background:#f43f5e;"></div>
                                <div style="background:#f59e0b;"></div>
                                <div style="background:#10b981;"></div>
                            </div>
                            <div class="thresh-pin" id="pin-diff" style="left:50%;">▲</div>
                        </div>
                        <div class="thresh-legend">
                            <span style="color:#fb7185;">&lt;−0.10 Silent</span>
                            <span style="color:#fbbf24;">−0.10..+0.25</span>
                            <span style="color:#34d399;">≥+0.25 Mature</span>
                        </div>
                    </div>

                    <!-- 3. EMT & Invasion -->
                    <div class="lfc-box">
                        <div class="lfc-top">
                            <span class="k">EMT &amp; Invasion LFC</span>
                            <button type="button" class="info-btn" interestfor="tip-m-emt" popovertarget="tip-m-emt" popovertargetaction="show" aria-label="Explain EMT and Invasion LFC thresholds">i</button>
                            <div id="tip-m-emt" popover="hint" class="hint-popover">
                                <strong>Epithelial-to-Mesenchymal Transition &amp; Motility</strong><br>
                                Mean LFC across metastasis &amp; p53-brake genes (<code>VIM, LRP1, SERPINE1, MDM2, SMAD3, SNAI1, MMP2</code>).<br>
                                • <code>0.0000</code> means zero invasion genes were triggered.<br>
                                • Negative (<code>≤ −0.20</code>) actively suppresses tumor motility &amp; MDM2.
                                <div class="formula-pill">🟢 ≤ −0.20 Blocked · 🟡 −0.20..+0.15 Calm · 🔴 &gt; +0.15 Invasive</div>
                            </div>
                        </div>
                        <div class="lfc-val-row">
                            <span class="v" id="res-emt">—</span>
                            <span class="zone-tag zone-mid" id="tag-emt">—</span>
                        </div>
                        <div class="thresh-meter-wrap">
                            <div class="thresh-meter">
                                <div style="background:#10b981;"></div>
                                <div style="background:#f59e0b;"></div>
                                <div style="background:#f43f5e;"></div>
                            </div>
                            <div class="thresh-pin" id="pin-emt" style="left:50%;">▲</div>
                        </div>
                        <div class="thresh-legend">
                            <span style="color:#34d399;">≤−0.20 Block</span>
                            <span style="color:#fbbf24;">−0.20..+0.15</span>
                            <span style="color:#fb7185;">&gt;+0.15 Risk</span>
                        </div>
                    </div>

                    <!-- 4. ER / Oxidative Stress -->
                    <div class="lfc-box">
                        <div class="lfc-top">
                            <span class="k">ER / Oxidative Stress LFC</span>
                            <button type="button" class="info-btn" interestfor="tip-m-stress" popovertarget="tip-m-stress" popovertargetaction="show" aria-label="Explain ER and Oxidative Stress LFC thresholds">i</button>
                            <div id="tip-m-stress" popover="hint" class="hint-popover">
                                <strong>Unfolded-Protein, Redox &amp; Apoptotic Toxicity Gate</strong><br>
                                Mean LFC across cellular stress sensors (<code>DDIT3/CHOP, HSPA5/BiP, ATF4, HMOX1, PMAIP1, BBC3, GDF15</code>).<br>
                                • <strong>Stalled 2-Domain Chimera Intermediate <code>[I](t)</code>:</strong> Reactive acids/aldehydes/cyanide push this into <code>🔴 &gt; +0.22</code>.<br>
                                • <strong>3-Domain Trifusion Sink <code>[P](t)</code>:</strong> Detoxifies <code>[I](t)</code>, pulling stress down into <code>🟢 ≤ +0.05</code>!
                                <div class="formula-pill">🟢 ≤ +0.05 Biosafe · 🟡 +0.05..+0.22 Mild · 🔴 &gt; +0.22 Toxic</div>
                            </div>
                        </div>
                        <div class="lfc-val-row">
                            <span class="v" id="res-stress">—</span>
                            <span class="zone-tag zone-mid" id="tag-stress">—</span>
                        </div>
                        <div class="thresh-meter-wrap">
                            <div class="thresh-meter">
                                <div style="background:#10b981;"></div>
                                <div style="background:#f59e0b;"></div>
                                <div style="background:#f43f5e;"></div>
                            </div>
                            <div class="thresh-pin" id="pin-stress" style="left:50%;">▲</div>
                        </div>
                        <div class="thresh-legend">
                            <span style="color:#34d399;">≤+0.05 Safe</span>
                            <span style="color:#fbbf24;">+0.05..+0.22</span>
                            <span style="color:#fb7185;">&gt;+0.22 Toxic</span>
                        </div>
                    </div>
                </div>

                <div class="gene-cols">
                    <div>
                        <strong style="font-size:0.8rem;color:var(--emerald);">▲ Top Upregulated Transcripts (+GENE, sorted by LFC)</strong>
                        <ul class="gene-list" id="list-top-up" role="list"></ul>
                    </div>
                    <div>
                        <strong style="font-size:0.8rem;color:var(--rose);">▼ Top Downregulated Transcripts (-GENE, sorted by LFC)</strong>
                        <ul class="gene-list" id="list-top-down" role="list"></ul>
                    </div>
                </div>
            </section>

            <!-- Right Card: 3D Chimera vs Triangular Trifusion Viewer & Structural Threshold Meters -->
            <section class="card" aria-labelledby="struct-heading">
                <div class="card-hdr-row">
                    <h2 id="struct-heading">2. 3D Chimera (Chain A+B) vs. Triangular Trifusion (Chain A+B+C) Assembly</h2>
                    <button type="button" class="info-btn" interestfor="tip-sec-struct" popovertarget="tip-sec-struct" popovertargetaction="show" aria-label="Explain 3D Triangular Trifusion vs Linear Fusion">i</button>
                    <div id="tip-sec-struct" popover="hint" class="hint-popover">
                        <strong>Why Triangular 3-Lobe Geometry Instead of 1D Linear Chain?</strong><br>
                        1. <code>Chain A</code> (<span style="color:#38bdf8;">Cyan</span>): <strong>M2 Scissor</strong> catalytic core.<br>
                        2. <code>Chain B</code> (<span style="color:#f59e0b;">Gold</span>): <strong>M1 Anchor</strong> translated 28.0 Å via <code>translate_and_merge_pdb_chains()</code>.<br>
                        3. <code>Chain C</code> (<span style="color:#34d399;">Emerald</span>): <strong>M3 Sink</strong> positioned at the orthogonal channeling vertex ≥28.0 Å from both A &amp; B — keeping Flory compactness globular (~1.4–2.5) instead of stretching into an unfolded 1D rod (&gt;3.0)!
                    </div>
                </div>

                <div class="field-group">
                    <label for="struct-pipeline-select">Inspect Compiled Pipeline 3D Architecture</label>
                    <select id="struct-pipeline-select" name="pipeline_id">
                        <option value="kaist-colorectal-cancer-reversion">kaist-colorectal-cancer-reversion (FOXA2 · HDAC2 · MYB)</option>
                        <option value="smorf-hla-immunopeptidomics">smorf-hla-immunopeptidomics (smORF · PSMB8 · ERAP1)</option>
                        <option value="ptfe-to-bioceramic">ptfe-to-bioceramic (Hydrophobin · Dehalogenase · AMELX)</option>
                        <option value="skin-volatile-odor-sink">skin-volatile-odor-sink (Lipocalin · Acyl-Scissor · WS/DGAT)</option>
                        <option value="cyanide-mine-tailings">cyanide-mine-tailings (S-Layer · MBL-Rhodanese · SCN-Sink)</option>
                        <option value="biochar-water-remediation">biochar-water-remediation (CBM · Laccase/DyP · Catechol-LDH)</option>
                        <option value="plastics-upcycling">plastics-upcycling (Hydrophobin · PETase · PCA-Dioxygenase)</option>
                        <option value="corn-stover-bran">corn-stover-bran (CBM · Feruloyl-Esterase · FDC1-Vanillin)</option>
                        <option value="sugarcane-bagasse">sugarcane-bagasse (CBM · Cellulase · Phosphorylase)</option>
                        <option value="habanero-spicy-fuel">habanero-spicy-fuel (Oleosin · GGPPS · Terpene-Cyclase)</option>
                        <option value="desalination-brine-upcycling">desalination-brine-upcycling (SLayer · GalE · Glf-Mutase)</option>
                        <option value="soda-lake-acetyl-chitin-upcycling">soda-lake-acetyl-chitin-upcycling (CBM · Chitinase · DUF5816)</option>
                    </select>
                </div>

                <div class="btn-row" style="margin-block-end:0.65rem;">
                    <button type="button" class="btn-secondary" id="btn-mode-trifusion" aria-pressed="true">🔺 3-Chain Trifusion (A+B+C · 28 Å)</button>
                    <button type="button" class="btn-secondary" id="btn-mode-chimera" aria-pressed="false">🔗 2-Chain Chimera (A+B · 28 Å)</button>
                </div>

                <div id="trifusion-viewer" role="img" aria-label="Interactive 3D molecular viewer comparing 2-chain Chimera and 3-chain Trifusion protein assemblies"></div>

                <!-- 3D Structural Threshold Band Meters -->
                <div class="struct-audit-grid">
                    <div class="lfc-box">
                        <div class="lfc-top">
                            <span class="k">Flory Compactness Ratio</span>
                            <button type="button" class="info-btn" interestfor="tip-m-flory" popovertarget="tip-m-flory" popovertargetaction="show" aria-label="Explain 3D Flory Compactness Ratio">i</button>
                            <div id="tip-m-flory" popover="hint" class="hint-popover">
                                <strong>PostgreSQL <code>evaluate_globular_compactness(pdb)</code></strong><br>
                                Divides actual Radius of Gyration (<i>R<sub>g</sub></i>) by Flory's ideal single-domain sphere law:
                                <div class="formula-pill">Flory = R<sub>g</sub> / (2.25 · N<sub>Cα</sub><sup>0.38</sup>)</div>
                                • <code>1.00–1.75</code>: Compact globular fold<br>
                                • <code>1.75–2.65</code>: Expected multi-domain Chimera/Trifusion with 28 Å linkers &amp; IDR tails (e.g. human TFs FOXA2/MYB)<br>
                                • <code>&gt; 2.85</code>: Over-stretched 1D train / unfolded spaghetti (rejected)
                            </div>
                        </div>
                        <div class="lfc-val-row">
                            <span class="v" id="st-flory-val">—</span>
                            <span class="zone-tag zone-info" id="st-flory-tag">—</span>
                        </div>
                        <div class="thresh-meter-wrap">
                            <div class="thresh-meter">
                                <div style="background:#10b981;"></div>
                                <div style="background:#38bdf8;"></div>
                                <div style="background:#f43f5e;"></div>
                            </div>
                            <div class="thresh-pin" id="pin-flory" style="left:35%;">▲</div>
                        </div>
                        <div class="thresh-legend">
                            <span style="color:#34d399;">1.0..1.75 Glob</span>
                            <span style="color:#7dd3fc;">1.75..2.65 Tether</span>
                            <span style="color:#fb7185;">&gt;2.65 Loose</span>
                        </div>
                    </div>

                    <div class="lfc-box">
                        <div class="lfc-top">
                            <span class="k">PCA Elongation (√(λ<sub>0</sub>/λ<sub>1</sub>))</span>
                            <button type="button" class="info-btn" interestfor="tip-m-elong" popovertarget="tip-m-elong" popovertargetaction="show" aria-label="Explain PCA Eigenvalue Elongation Ratio">i</button>
                            <div id="tip-m-elong" popover="hint" class="hint-popover">
                                <strong>25-Sweep 3×3 Jacobi Covariance Aspect Ratio</strong><br>
                                Measures 1D collinearity vs. 2D/3D triangular symmetry:
                                <div class="formula-pill">Elongation = √(λ<sub>0</sub> / λ<sub>1</sub>) ≤ 2.20</div>
                                • <code>1.00–1.65</code>: Symmetric 3-lobe triangle (even with IDR pioneer TFs like FOXA2/MYB at <code>1.23</code>!)<br>
                                • <code>1.65–2.20</code>: Balanced multi-domain complex<br>
                                • <code>&gt; 2.20</code>: 1D dumbbell / linear domain train (<code>4.4–4.8</code> on naive rods — rejected on 3Ch!)
                            </div>
                        </div>
                        <div class="lfc-val-row">
                            <span class="v" id="st-elong-val">—</span>
                            <span class="zone-tag zone-good" id="st-elong-tag">—</span>
                        </div>
                        <div class="thresh-meter-wrap">
                            <div class="thresh-meter">
                                <div style="background:#10b981;"></div>
                                <div style="background:#38bdf8;"></div>
                                <div style="background:#f43f5e;"></div>
                            </div>
                            <div class="thresh-pin" id="pin-elong" style="left:25%;">▲</div>
                        </div>
                        <div class="thresh-legend">
                            <span style="color:#34d399;">≤1.65 Triang</span>
                            <span style="color:#7dd3fc;">1.65..2.20 Bal</span>
                            <span style="color:#fb7185;">&gt;2.20 1D Rod</span>
                        </div>
                    </div>

                    <div class="lfc-box">
                        <div class="lfc-top">
                            <span class="k">Inter-Chain Cα Clearance &amp; R<sub>g</sub></span>
                            <button type="button" class="info-btn" interestfor="tip-m-clear" popovertarget="tip-m-clear" popovertargetaction="show" aria-label="Explain 28 Angstrom Inter-Chain Clearance">i</button>
                            <div id="tip-m-clear" popover="hint" class="hint-popover">
                                <strong>Clash-Free Flexible Linker Isolation (≥ 27.5 Å Gate)</strong><br>
                                Minimum pairwise Cα distance between <code>Chain C (M3_Sink)</code> and <code>Chains A+B</code>.<br>
                                • <code>&lt; 18 Å</code>: Steric domain collision / co-translational misfolding risk.<br>
                                • <code>27.5–32.0 Å</code>: Ideal <code>(GGGGS)<sub>3</sub></code> / <code>(EAAAK)<sub>3</sub></code> substrate-channeling zone!
                            </div>
                        </div>
                        <div class="lfc-val-row">
                            <span class="v" id="st-clear-val" style="color:var(--emerald);">—</span>
                            <span class="zone-tag zone-good" id="st-clear-tag">—</span>
                        </div>
                        <div id="st-pdb-prov" class="hint" style="margin-block-top:0.35rem;font-family:ui-monospace,monospace;">PDB provenance: —</div>
                    </div>
                </div>

                <div id="struct-metrics-banner" class="status-banner" role="status" aria-live="polite">
                    Loading 3-chain triangular substrate-channeling assembly…
                </div>
            </section>
        </div>

        <!-- Bottom Section: All-12 Pipeline Validation Ledger with Column Helper Toggletips -->
        <section class="card" aria-labelledby="matrix-heading">
            <div class="card-hdr-row">
                <h2 id="matrix-heading">3. All-Pipeline Chimera (M1⊕M2) vs. Trifusion (M1⊕M2⊕M3) Validation Ledger</h2>
                <span class="hint">Hover or click any <code>i</code> icon in column headers to inspect formulas &amp; acceptance bands</span>
            </div>
            <div tabindex="0" role="region" aria-labelledby="cg-val-caption" class="table-wrapper">
                <table class="val-table">
                    <caption id="cg-val-caption">PostgreSQL 18 <code>bio_chimera_trifusion_validations</code> — Real AlphaFold 3D Compactness &amp; Single-Cell Transcriptomic Epistasis / Detoxification</caption>
                    <thead>
                        <tr>
                            <th scope="col">Pipeline ID</th>
                            <th scope="col">
                                Mode &amp; Source
                                <button type="button" class="info-btn" interestfor="tip-col-mode" popovertarget="tip-col-mode" popovertargetaction="show" aria-label="Explain Mode and Source column">i</button>
                                <div id="tip-col-mode" popover="hint" class="hint-popover">
                                    <strong>Two Biological Validation Modes + Provenance</strong><br>
                                    • <strong>🧬 Epistasis (K562):</strong> Compares 2-gene Chimera vs. 3-gene Trifusion CRISPR knockdown synergy.<br>
                                    • <strong>🛡️ Sink Detox (A549 Tahoe):</strong> Compares stalled cleavage intermediate <code>[I](t)</code> SMILES vs. 3-domain Sink product <code>[P](t)</code> SMILES.<br>
                                    • <strong>Badge:</strong> <code>CUDA</code> = live 4B GPU tokens; <code>Surrogate</code> = pg_bio cheminfo + Safetensors decoder fallback.
                                </div>
                            </th>
                            <th scope="col">Triad (M1 · M2 · M3)</th>
                            <th scope="col">
                                3D Flory &amp; Elong (2Ch → 3Ch)
                                <button type="button" class="info-btn" interestfor="tip-col-flory" popovertarget="tip-col-flory" popovertargetaction="show" aria-label="Explain 3D Flory and PCA Elongation column">i</button>
                                <div id="tip-col-flory" popover="hint" class="hint-popover">
                                    <strong>Dual 3D Gate: Flory Compactness + PCA Elongation</strong><br>
                                    • <code>Flory ≤ 2.65</code>: Allows flexible IDR tails (FOXA2/MYB) while blocking unfolded spaghetti.<br>
                                    • <code>Elong = √(λ<sub>0</sub>/λ<sub>1</sub>) ≤ 2.20</code>: Rejects collinear 1D rods (&gt;4.4) while verifying triangular 3-lobe channeling (<code>1.12–1.89</code> across all 12 pipelines).
                                </div>
                            </th>
                            <th scope="col">
                                Synergy / Detox ΔLFC
                                <button type="button" class="info-btn" interestfor="tip-col-delta" popovertarget="tip-col-delta" popovertargetaction="show" aria-label="Explain Synergy and Detox Delta LFC column">i</button>
                                <div id="tip-col-delta" popover="hint" class="hint-popover">
                                    <strong>Marginal Gain from Adding Module 3 (M3_Sink)</strong><br>
                                    • <strong>Syn (+LFC):</strong> Extra proliferation collapse + differentiation unlocked by 3rd hub over 2-gene Chimera.<br>
                                    • <strong>Detox (+LFC):</strong> <code>Stress([I]) − Stress([P])</code> — drop in ER/oxidative stress LFC when M3 drains toxic intermediate <code>[I](t)</code> into <code>[P](t)</code>! (<code>&gt; +0.08</code> required to verify detox).
                                </div>
                            </th>
                            <th scope="col">
                                Cell Score
                                <button type="button" class="info-btn" interestfor="tip-col-score" popovertarget="tip-col-score" popovertargetaction="show" aria-label="Explain Composite Cell Score column">i</button>
                                <div id="tip-col-score" popover="hint" class="hint-popover">
                                    <strong>Composite Cellular &amp; 3D Score <code>[0.000, 1.000]</code></strong><br>
                                    Combines cellular objective (55% stress relief or 42% proliferation arrest + 38% maturation, 25% homeostatic baseline) with 20% 3D structural gate.<br>
                                    • <code>🟢 ≥ 0.75</code>: Verified Trifusion superiority<br>
                                    • <code>🟡 0.50–0.75</code>: Moderate<br>
                                    • <code>🔴 &lt; 0.50</code>: Needs sink redesign
                                </div>
                            </th>
                            <th scope="col">Gate Verdict</th>
                            <th scope="col">Actions</th>
                        </tr>
                    </thead>
                    <tbody id="cg-val-tbody"></tbody>
                </table>
            </div>
        </section>
    </main>

    <!-- Full Systems-to-Biotech Metric & Threshold Guide Modal -->
    <dialog id="cg-guide-dialog" aria-labelledby="cg-guide-title">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:1rem;border-block-end:1px solid #1e293b;padding-block-end:0.75rem;margin-block-end:1rem;">
            <h2 id="cg-guide-title" style="margin:0;color:#38bdf8;font-size:1.1rem;">📖 Systems-to-Biotech Guide: Understanding Every CellGemma &amp; Trifusion Metric</h2>
            <button type="button" class="btn-secondary" commandfor="cg-guide-dialog" command="close">✕ Close</button>
        </div>
        <div style="display:flex;flex-direction:column;gap:0.85rem;font-size:0.85rem;line-height:1.55;color:#e2e8f0;">
            <div style="background:#060b16;border:1px solid #1e293b;border-radius:8px;padding:0.8rem 1rem;">
                <strong style="color:#34d399;">1. How Google DeepMind CellGemma (<code>google/cellgemma-e4b</code>) Computes Numbers</strong><br>
                CellGemma is a two-stage biological foundation model trained on ~2M perturbed human single cells:
                <ul>
                    <li><strong>Stage 1 (Gemma 4 E4B Causal LM):</strong> Reads top-1,000 expressed control genes + perturbation (CRISPR gene STRING KG embedding or Drug SMILES + µM dose) and emits a ranked residual token stream like <code>+TXNRD1 -HSPA5 +B2M -MYC</code>.</li>
                    <li><strong>Stage 2 (Pure-NumPy <code>SafetensorsExpressionDecoder</code>):</strong> Maps each gene's rank, sign, total token counts, and unperturbed expression through a <code>13 → 32 → 32 → 32 → 1</code> MLP (<code>.safetensors</code>) with ELU lower-bounding so predicted post-perturbation expression is strictly non-negative.</li>
                </ul>
            </div>
            <div style="background:#060b16;border:1px solid #1e293b;border-radius:8px;padding:0.8rem 1rem;">
                <strong style="color:#fde047;">2. How to Read Log<sub>2</sub> Fold-Change (LFC) &amp; Threshold Pins (<code>▲</code>)</strong><br>
                Every transcript card reports <code>LFC = log<sub>2</sub>(CPM<sub>after</sub> + 1) − log<sub>2</sub>(CPM<sub>control</sub> + 1)</code>:
                <ul>
                    <li><strong>Proliferation LFC:</strong> Negative (<code>≤ −0.35</code>) means ribosome &amp; mitotic machinery (<code>MYC, NOLC1, PTMA</code>) collapsed — ideal for cancer reversion (KAIST Trifusion hits <code>−0.87</code>). Near <code>0.00</code> is expected for benign industrial metabolites.</li>
                    <li><strong>ER / Oxidative Stress LFC:</strong> Above <code>+0.22</code> warns that a reactive cleavage intermediate <code>[I](t)</code> (like free cyanide, perfluoro-acid, or furfural) triggers unfolded-protein apoptosis (<code>+DDIT3/CHOP, +HSPA5/BiP, +ATF4</code>). Adding <code>M3_Sink</code> converts <code>[I](t) → [P](t)</code>, dropping Stress LFC below <code>+0.05</code> (<code>Detox ΔLFC ≈ +0.40</code>)!</li>
                </ul>
            </div>
            <div style="background:#060b16;border:1px solid #1e293b;border-radius:8px;padding:0.8rem 1rem;">
                <strong style="color:#7dd3fc;">3. 3D Flory Compactness Ratio &amp; 28.0 Å Triangular Trifusion</strong><br>
                <code>Flory Ratio = R<sub>g</sub> / (2.25 · N<sub>Cα</sub><sup>0.38</sup>)</code> compares your 2-chain or 3-chain protein complex against a single compact sphere (<code>1.0–1.65</code>). Multi-domain chimeras &amp; triangular 3-chain trifusions separated by 28.0 Å flexible linkers naturally land in <code>1.40–2.65</code> (globular lobes without steric clash), whereas naive 1D linear concatenation stretches past <code>3.0+</code>.
            </div>
        </div>
    </dialog>

    <script>
    (function () {
        "use strict";

        // 1. Upfront ARIA & popover="hint" fallback wiring per modern-web-guidance `interest-triggered-tooltips`
        function wireHintPopovers(root) {
            const scope = root || document;
            scope.querySelectorAll("[interestfor]").forEach(trig => {
                const targetId = trig.getAttribute("interestfor");
                const hint = targetId ? document.getElementById(targetId) : null;
                if (!hint || hint.getAttribute("popover") !== "hint") return;
                if (!hint.getAttribute("role")) hint.setAttribute("role", "tooltip");
                const opensOnClick = trig.getAttribute("popovertarget") === targetId;
                if (opensOnClick) {
                    if (!trig.hasAttribute("aria-expanded")) {
                        trig.setAttribute("aria-expanded", "false");
                        trig.dataset.cgOwnsExpanded = "1";
                    }
                } else if (!trig.hasAttribute("aria-describedby")) {
                    trig.setAttribute("aria-describedby", targetId);
                }
            });
        }
        wireHintPopovers(document);

        // If browser treats unrecognized popover="hint" as "manual", upgrade toggletips to "auto" in beforetoggle
        const probeHint = document.createElement("div");
        probeHint.popover = "hint";
        if (probeHint.popover !== "hint") {
            document.addEventListener("beforetoggle", (ev) => {
                const t = ev.target;
                if (t && t.getAttribute && t.getAttribute("popover") === "hint" && ev.newState === "open") {
                    if (document.querySelector('[popovertarget="' + CSS.escape(t.id) + '"]')) {
                        t.popover = "auto";
                    }
                }
            }, true);
        }
        document.addEventListener("toggle", (ev) => {
            const t = ev.target;
            if (!t || !t.id) return;
            const isOpen = (typeof t.matches === "function" && t.matches(":popover-open")) ? "true" : "false";
            document.querySelectorAll('[interestfor="' + CSS.escape(t.id) + '"][data-cg-owns-expanded="1"]').forEach(btn => {
                btn.setAttribute("aria-expanded", isOpen);
            });
        }, true);

        // Piecewise-linear 3-zone pin position matching `.thresh-meter` grid `1fr 1fr 1.2fr` (31.25% | 31.25% | 37.5%)
        function computePiecewisePinPct(val, minV, b1, b2, maxV) {
            const v = Number(val || 0);
            if (v <= minV) return 2.0;
            if (v >= maxV) return 98.0;
            if (v <= b1) {
                return 2.0 + ((v - minV) / Math.max(1e-6, b1 - minV)) * 29.25;
            }
            if (v <= b2) {
                return 31.25 + ((v - b1) / Math.max(1e-6, b2 - b1)) * 31.25;
            }
            return 62.5 + ((v - b2) / Math.max(1e-6, maxV - b2)) * 35.5;
        }

        const form = document.getElementById("cg-predict-form");
        const archRadios = Array.from(document.querySelectorAll('input[name="architecture"]'));
        const geneWrap = document.getElementById("gene-inputs-wrap");
        const drugWrap = document.getElementById("drug-inputs-wrap");
        const fgM2 = document.getElementById("fg-gene-m2");
        const fgM3 = document.getElementById("fg-gene-m3");
        const inpM1 = document.getElementById("gene-m1");
        const inpM2 = document.getElementById("gene-m2");
        const inpM3 = document.getElementById("gene-m3");
        const inpDrugName = document.getElementById("drug-name");
        const inpSmiles = document.getElementById("drug-smiles");
        const btnSubmit = document.getElementById("btn-run-predict");
        const liveStatus = document.getElementById("cg-live-status");
        const listUp = document.getElementById("list-top-up");
        const listDown = document.getElementById("list-top-down");
        const selPipe = document.getElementById("struct-pipeline-select");
        const btnTrif = document.getElementById("btn-mode-trifusion");
        const btnChim = document.getElementById("btn-mode-chimera");
        const structBanner = document.getElementById("struct-metrics-banner");
        const valTbody = document.getElementById("cg-val-tbody");

        let viewer3d = null;
        let current3DPayload = null;
        let showTrifusion = true;

        function getActiveArch() {
            const found = archRadios.find(r => r.checked);
            return found ? found.value : "trifusion_3mod";
        }

        function syncArchVisibility() {
            const arch = getActiveArch();
            const isDrug = arch === "drug_smiles";
            geneWrap.hidden = isDrug;
            drugWrap.hidden = !isDrug;
            inpM1.required = !isDrug;
            inpSmiles.required = isDrug;
            fgM2.hidden = (arch === "single_crispr");
            fgM3.hidden = (arch !== "trifusion_3mod");
        }

        archRadios.forEach(r => r.addEventListener("change", syncArchVisibility));

        [inpM1, inpM2, inpM3, inpSmiles].forEach(inp => {
            inp.addEventListener("input", () => {
                inp.setCustomValidity("");
                inp.removeAttribute("aria-invalid");
            });
            inp.addEventListener("blur", () => {
                if (inp.required && !inp.value.trim()) {
                    inp.setCustomValidity("Please provide a valid gene symbol or SMILES string.");
                    inp.setAttribute("aria-invalid", "true");
                }
            });
        });

        const PRESETS = {
            kaist_trifusion: { arch: "trifusion_3mod", m1: "FOXA2", m2: "HDAC2", m3: "MYB" },
            kaist_chimera: { arch: "chimera_2mod", m1: "FOXA2", m2: "HDAC2", m3: "" },
            panobinostat: { arch: "drug_smiles", drug: "Panobinostat", smiles: "Cc1[nH]c2ccccc2c1CCNCc1ccc(/C=C/C(=O)NO)cc1" },
            ptfe_tfa: { arch: "drug_smiles", drug: "TFA Perfluoro Cleavage Acid [I](t)", smiles: "FC(F)(F)C(=O)O" },
            skin_ester: { arch: "drug_smiles", drug: "Geranyl L-Lactate Sebum Sink [P](t)", smiles: "CC(O)C(=O)OCC=C(C)CCC=C(C)C" }
        };

        document.querySelectorAll(".preset-chip").forEach(btn => {
            btn.addEventListener("click", () => {
                const p = PRESETS[btn.dataset.preset];
                if (!p) return;
                archRadios.forEach(r => { r.checked = (r.value === p.arch); });
                syncArchVisibility();
                if (p.arch === "drug_smiles") {
                    inpDrugName.value = p.drug;
                    inpSmiles.value = p.smiles;
                } else {
                    inpM1.value = p.m1;
                    inpM2.value = p.m2 || "";
                    inpM3.value = p.m3 || "";
                }
                runPrediction();
            });
        });

        function formatSigned(v) {
            const num = Number(v || 0);
            return (num >= 0 ? "+" : "") + num.toFixed(4);
        }

        function updateLfcMeter(kind, rawVal) {
            const v = Number(rawVal || 0);
            if (kind === "prolif") {
                const el = document.getElementById("res-prolif");
                const tag = document.getElementById("tag-prolif");
                const pin = document.getElementById("pin-prolif");
                el.textContent = formatSigned(v);
                pin.style.left = computePiecewisePinPct(v, -1.40, -0.35, 0.10, 0.60).toFixed(1) + "%";
                if (v <= -0.35) {
                    el.style.color = "#34d399"; tag.className = "zone-tag zone-good"; tag.textContent = "ARRESTED";
                } else if (v <= 0.10) {
                    el.style.color = "#fbbf24"; tag.className = "zone-tag zone-mid"; tag.textContent = "NEUTRAL";
                } else {
                    el.style.color = "#fb7185"; tag.className = "zone-tag zone-bad"; tag.textContent = "PROLIF";
                }
            } else if (kind === "diff") {
                const el = document.getElementById("res-diff");
                const tag = document.getElementById("tag-diff");
                const pin = document.getElementById("pin-diff");
                el.textContent = formatSigned(v);
                pin.style.left = computePiecewisePinPct(v, -0.60, -0.10, 0.25, 1.30).toFixed(1) + "%";
                if (v >= 0.25) {
                    el.style.color = "#34d399"; tag.className = "zone-tag zone-good"; tag.textContent = "MATURE / MHC+";
                } else if (v >= -0.10) {
                    el.style.color = "#fbbf24"; tag.className = "zone-tag zone-mid"; tag.textContent = "BASAL";
                } else {
                    el.style.color = "#fb7185"; tag.className = "zone-tag zone-bad"; tag.textContent = "SILENCED";
                }
            } else if (kind === "emt") {
                const el = document.getElementById("res-emt");
                const tag = document.getElementById("tag-emt");
                const pin = document.getElementById("pin-emt");
                el.textContent = formatSigned(v);
                pin.style.left = computePiecewisePinPct(v, -1.00, -0.20, 0.15, 0.70).toFixed(1) + "%";
                if (v <= -0.20) {
                    el.style.color = "#34d399"; tag.className = "zone-tag zone-good"; tag.textContent = "BLOCKED";
                } else if (v <= 0.15) {
                    el.style.color = "#34d399"; tag.className = "zone-tag zone-good"; tag.textContent = "CALM (0)";
                } else {
                    el.style.color = "#fb7185"; tag.className = "zone-tag zone-bad"; tag.textContent = "INVASIVE";
                }
            } else if (kind === "stress") {
                const el = document.getElementById("res-stress");
                const tag = document.getElementById("tag-stress");
                const pin = document.getElementById("pin-stress");
                el.textContent = formatSigned(v);
                pin.style.left = computePiecewisePinPct(v, -0.60, 0.05, 0.22, 0.80).toFixed(1) + "%";
                if (v <= 0.05) {
                    el.style.color = "#34d399"; tag.className = "zone-tag zone-good"; tag.textContent = "BIOSAFE";
                } else if (v <= 0.22) {
                    el.style.color = "#fbbf24"; tag.className = "zone-tag zone-mid"; tag.textContent = "MILD UPR";
                } else {
                    el.style.color = "#fb7185"; tag.className = "zone-tag zone-bad"; tag.textContent = "TOXIC STRESS";
                }
            }
        }

        function renderGeneList(ul, entries, isUp) {
            while (ul.firstChild) ul.removeChild(ul.firstChild);
            const filtered = (entries || []).filter(e => isUp ? Number(e.lfc) > 0 : Number(e.lfc) < 0);
            const listUse = (filtered.length ? filtered : (entries || [])).slice(0, 8);
            listUse.forEach(e => {
                const li = document.createElement("li");
                li.className = "gene-item";
                const left = document.createElement("span");
                left.style.fontFamily = "ui-monospace, monospace";
                left.style.fontWeight = "700";
                left.style.color = isUp ? "#34d399" : "#fb7185";
                left.textContent = e.sym + " · " + (e.nick || e.gene);
                const right = document.createElement("span");
                right.style.fontFamily = "ui-monospace, monospace";
                right.style.whiteSpace = "nowrap";
                const foldMult = Math.pow(2, Number(e.lfc || 0));
                right.textContent = formatSigned(e.lfc) + " LFC (" + foldMult.toFixed(2) + "×)";
                li.appendChild(left);
                li.appendChild(right);
                ul.appendChild(li);
            });
        }

        function renderStatusWithProvenance(p) {
            while (liveStatus.firstChild) liveStatus.removeChild(liveStatus.firstChild);
            const isFallback = String(p.inference_mode || "").includes("fallback") || String(p.inference_mode || "").includes("kg_safetensors");
            const pill = document.createElement("span");
            pill.className = "zone-tag " + (isFallback ? "zone-mid" : "zone-good");
            pill.style.marginInlineEnd = "8px";
            pill.textContent = isFallback
                ? "🟡 QUOTA-FALLBACK SURROGATE (pg_bio + Safetensors)"
                : "🟢 LIVE CUDA 4B (" + p.inference_mode + ")";
            const txt = document.createElement("span");
            txt.textContent = p.verdict_headline + " · (" + p.count_up + " +GENE / " + p.count_down + " -GENE tokens)";
            liveStatus.appendChild(pill);
            liveStatus.appendChild(txt);
        }

        function runPrediction() {
            const arch = getActiveArch();
            if (arch === "drug_smiles" && !inpSmiles.value.trim()) {
                inpSmiles.setCustomValidity("Please enter a canonical SMILES string.");
                inpSmiles.setAttribute("aria-invalid", "true");
                inpSmiles.focus();
                return;
            }
            if (arch !== "drug_smiles" && !inpM1.value.trim()) {
                inpM1.setCustomValidity("Please enter a valid HGNC gene symbol.");
                inpM1.setAttribute("aria-invalid", "true");
                inpM1.focus();
                return;
            }

            btnSubmit.disabled = true;
            fetch("/api/cellgemma/predict", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    architecture: arch,
                    gene_m1: inpM1.value.trim(),
                    gene_m2: inpM2.value.trim(),
                    gene_m3: inpM3.value.trim(),
                    drug_name: inpDrugName.value.trim(),
                    smiles: inpSmiles.value.trim(),
                    concentration_um: 5.0
                })
            })
            .then(r => r.json().then(d => ({ ok: r.ok, d })))
            .then(({ ok, d }) => {
                btnSubmit.disabled = false;
                if (!ok || d.status !== "ok") {
                    liveStatus.textContent = "Error: " + (d.error || "Prediction failed.");
                    return;
                }
                const p = d.prediction;
                renderStatusWithProvenance(p);
                updateLfcMeter("prolif", p.prolif_lfc_mean);
                updateLfcMeter("diff", p.diff_immune_lfc_mean);
                updateLfcMeter("emt", p.emt_invasion_lfc_mean);
                updateLfcMeter("stress", p.er_stress_tox_lfc_mean);
                renderGeneList(listUp, p.top_up, true);
                renderGeneList(listDown, p.top_down, false);
                loadStatus();
            })
            .catch(err => {
                btnSubmit.disabled = false;
                liveStatus.textContent = "Network error: " + String(err);
            });
        }

        form.addEventListener("submit", (ev) => {
            ev.preventDefault();
            runPrediction();
        });

        function render3DModel() {
            if (!current3DPayload || !window.$3Dmol) return;
            if (!viewer3d) {
                viewer3d = window.$3Dmol.createViewer(document.getElementById("trifusion-viewer"), {
                    backgroundColor: "#020617"
                });
            }
            viewer3d.clear();
            const pdbText = showTrifusion ? current3DPayload.trifusion_pdb : current3DPayload.chimera_pdb;
            viewer3d.addModel(pdbText, "pdb");
            viewer3d.setStyle({ chain: "A" }, { cartoon: { color: "#38bdf8" } });
            viewer3d.setStyle({ chain: "B" }, { cartoon: { color: "#f59e0b" } });
            if (showTrifusion) {
                viewer3d.setStyle({ chain: "C" }, { cartoon: { color: "#34d399" } });
            }
            viewer3d.zoomTo();
            viewer3d.render();

            const cg = current3DPayload.chimera_globular || {};
            const tg = current3DPayload.trifusion_globular || {};
            const activeGlob = showTrifusion ? tg : cg;
            const flory = Number(activeGlob.compactness_ratio || 0);
            const floryEl = document.getElementById("st-flory-val");
            const floryTag = document.getElementById("st-flory-tag");
            const floryPin = document.getElementById("pin-flory");
            floryEl.textContent = flory.toFixed(3);
            floryPin.style.left = computePiecewisePinPct(flory, 1.00, 1.75, 2.65, 3.30).toFixed(1) + "%";
            if (flory <= 1.75) {
                floryEl.style.color = "#34d399"; floryTag.className = "zone-tag zone-good"; floryTag.textContent = "COMPACT GLOBULE";
            } else if (flory <= 2.65) {
                floryEl.style.color = "#7dd3fc"; floryTag.className = "zone-tag zone-info"; floryTag.textContent = "TETHERED METABOLON";
            } else {
                floryEl.style.color = "#fb7185"; floryTag.className = "zone-tag zone-bad"; floryTag.textContent = "EXTENDED";
            }

            const elong = Number(activeGlob.elongation || 0);
            const elongEl = document.getElementById("st-elong-val");
            const elongTag = document.getElementById("st-elong-tag");
            const elongPin = document.getElementById("pin-elong");
            elongEl.textContent = elong.toFixed(3);
            elongPin.style.left = computePiecewisePinPct(elong, 1.00, 1.65, 2.20, 4.80).toFixed(1) + "%";
            if (elong <= 1.65) {
                elongEl.style.color = "#34d399"; elongTag.className = "zone-tag zone-good"; elongTag.textContent = "TRIANGULAR SYM";
            } else if (elong <= 2.20) {
                elongEl.style.color = "#7dd3fc"; elongTag.className = "zone-tag zone-info"; elongTag.textContent = "BALANCED";
            } else {
                elongEl.style.color = "#fb7185"; elongTag.className = "zone-tag zone-bad"; elongTag.textContent = showTrifusion ? "1D ROD FAIL" : "2CH DUMBBELL";
            }

            const minClear = Number(current3DPayload.min_interchain_ca_angstrom || 28.0);
            document.getElementById("st-clear-val").textContent = minClear.toFixed(1) + " Å · Rg " + Number(activeGlob.radius_of_gyration || 0).toFixed(1) + " Å";
            const clearTag = document.getElementById("st-clear-tag");
            clearTag.className = "zone-tag " + (minClear >= 27.5 ? "zone-good" : "zone-bad");
            clearTag.textContent = minClear >= 27.5 ? "CLASH-FREE (≥28Å)" : "CLASH RISK";

            const src = current3DPayload.pdb_sources || {};
            document.getElementById("st-pdb-prov").textContent =
                "Cα=" + activeGlob.ca_count + " · Sources: M1=" + (src.m1 || "af") + ", M2=" + (src.m2 || "af") + (showTrifusion ? (", M3=" + (src.m3 || "af")) : "");

            structBanner.textContent = showTrifusion
                ? ("3-Chain Trifusion: Chain A (" + current3DPayload.m2_id + " Cyan Scissor) ⊕ Chain B (" + current3DPayload.m1_id + " Gold Anchor) ⊕ Chain C (" + current3DPayload.m3_id + " Emerald Sink)")
                : ("2-Chain Chimera: Chain A (" + current3DPayload.m2_id + " Cyan Scissor) ⊕ Chain B (" + current3DPayload.m1_id + " Gold Anchor)");
        }

        function load3DForPipeline(pid) {
            fetch("/api/trifusion_3d?pipeline=" + encodeURIComponent(pid))
                .then(r => r.json())
                .then(d => {
                    if (d.status === "ok") {
                        current3DPayload = d;
                        render3DModel();
                    }
                });
        }

        btnTrif.addEventListener("click", () => {
            showTrifusion = true;
            btnTrif.setAttribute("aria-pressed", "true");
            btnChim.setAttribute("aria-pressed", "false");
            render3DModel();
        });
        btnChim.addEventListener("click", () => {
            showTrifusion = false;
            btnTrif.setAttribute("aria-pressed", "false");
            btnChim.setAttribute("aria-pressed", "true");
            render3DModel();
        });
        selPipe.addEventListener("change", () => load3DForPipeline(selPipe.value));

        function loadStatus() {
            fetch("/api/cellgemma/status")
                .then(r => r.json())
                .then(d => {
                    document.getElementById("st-provider").textContent = d.active_provider.provider;
                    document.getElementById("st-decoders").textContent = (d.decoders_cached || []).join(", ") + " (" + d.kg_genes_count.toLocaleString() + " KG)";
                    document.getElementById("st-perts").textContent = d.live_gpu_perturbations + " CUDA / " + d.cached_perturbations + " Total";
                    document.getElementById("st-pipes").textContent = d.validated_pipelines + "/" + d.total_compiled_pipelines + " PASS (mean " + d.mean_composite_score.toFixed(3) + ")";
                });
        }

        function loadValidations() {
            fetch("/api/cellgemma/validations?ensure=1")
                .then(r => r.json())
                .then(d => {
                    while (valTbody.firstChild) valTbody.removeChild(valTbody.firstChild);
                    (d.validations || []).forEach(v => {
                        const tr = document.createElement("tr");

                        const th = document.createElement("th");
                        th.scope = "row";
                        const a = document.createElement("a");
                        a.href = "/?pipeline=" + encodeURIComponent(v.pipeline_id);
                        a.style.color = "#38bdf8";
                        a.textContent = v.pipeline_id;
                        th.appendChild(a);
                        tr.appendChild(th);

                        const tdMode = document.createElement("td");
                        const isCuda = !String(v.provider_used || "").includes("fallback") && !String(v.provider_used || "").includes("kg_safe");
                        const mSpan = document.createElement("span");
                        mSpan.textContent = (v.validation_mode === "therapeutic_epistasis" ? "🧬 Epistasis " : "🛡️ Sink Detox ");
                        const pTag = document.createElement("span");
                        pTag.className = "zone-tag " + (isCuda ? "zone-good" : "zone-mid");
                        pTag.textContent = isCuda ? "CUDA" : "Surrogate";
                        tdMode.appendChild(mSpan);
                        tdMode.appendChild(pTag);
                        tr.appendChild(tdMode);

                        const tdTriad = document.createElement("td");
                        tdTriad.style.fontFamily = "ui-monospace, monospace";
                        tdTriad.textContent = v.m1_id + " · " + v.m2_id + " · " + v.m3_id;
                        tr.appendChild(tdTriad);

                        const tdFlory = document.createElement("td");
                        tdFlory.style.fontFamily = "ui-monospace, monospace";
                        const flSpan = document.createElement("span");
                        flSpan.textContent = "F " + Number(v.chimera_flory_ratio).toFixed(2) + "→" + Number(v.trifusion_flory_ratio).toFixed(2) + " · ";
                        const elBadge = document.createElement("span");
                        const tElong = Number(v.trifusion_elongation || 0);
                        elBadge.className = "zone-tag " + (tElong <= 1.65 ? "zone-good" : (tElong <= 2.20 ? "zone-info" : "zone-bad"));
                        elBadge.textContent = "E " + Number(v.chimera_elongation || 0).toFixed(2) + "→" + tElong.toFixed(2);
                        tdFlory.appendChild(flSpan);
                        tdFlory.appendChild(elBadge);
                        tr.appendChild(tdFlory);

                        const tdDelta = document.createElement("td");
                        tdDelta.style.fontFamily = "ui-monospace, monospace";
                        tdDelta.style.color = "#fde047";
                        tdDelta.textContent = v.validation_mode === "therapeutic_epistasis"
                            ? ("Syn " + formatSigned(v.trifusion_synergy_gain))
                            : ("Detox " + formatSigned(v.stress_detox_relief));
                        tr.appendChild(tdDelta);

                        const tdScore = document.createElement("td");
                        const scVal = Number(v.composite_cellular_score || 0);
                        const scBadge = document.createElement("span");
                        scBadge.className = "zone-tag " + (scVal >= 0.75 ? "zone-good" : (scVal >= 0.50 ? "zone-mid" : "zone-bad"));
                        scBadge.textContent = scVal.toFixed(3);
                        tdScore.appendChild(scBadge);
                        tr.appendChild(tdScore);

                        const tdVerd = document.createElement("td");
                        tdVerd.textContent = (v.structural_gate_pass ? "🟢 " : "⚠️ ") + v.cellular_gate_verdict;
                        tr.appendChild(tdVerd);

                        const tdAct = document.createElement("td");
                        const actWrap = document.createElement("div");
                        actWrap.style.display = "flex";
                        actWrap.style.gap = "6px";

                        const b3d = document.createElement("button");
                        b3d.type = "button";
                        b3d.className = "preset-chip";
                        b3d.textContent = "Inspect 3D";
                        b3d.setAttribute("aria-label", "Inspect 3D for " + v.pipeline_id);
                        b3d.addEventListener("click", () => {
                            selPipe.value = v.pipeline_id;
                            load3DForPipeline(v.pipeline_id);
                            document.getElementById("struct-heading").scrollIntoView({ behavior: "smooth", block: "nearest" });
                        });

                        const bRe = document.createElement("button");
                        bRe.type = "button";
                        bRe.className = "preset-chip";
                        bRe.textContent = "Re-Validate";
                        bRe.setAttribute("aria-label", "Re-Validate " + v.pipeline_id);
                        bRe.addEventListener("click", () => {
                            bRe.disabled = true;
                            fetch("/api/cellgemma/validate_pipeline", {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ pipeline_id: v.pipeline_id, refresh_fallback: true })
                            })
                            .then(() => {
                                bRe.disabled = false;
                                loadValidations();
                                loadStatus();
                            })
                            .catch(() => { bRe.disabled = false; });
                        });

                        actWrap.appendChild(b3d);
                        actWrap.appendChild(bRe);
                        tdAct.appendChild(actWrap);
                        tr.appendChild(tdAct);
                        valTbody.appendChild(tr);
                    });
                });
        }

        const urlParams = new URLSearchParams(window.location.search);
        const initPipe = urlParams.get("pipeline");
        if (initPipe && Array.from(selPipe.options).some(o => o.value === initPipe)) {
            selPipe.value = initPipe;
        }
        syncArchVisibility();
        loadStatus();
        loadValidations();
        load3DForPipeline(selPipe.value);
        runPrediction();
    })();
    </script>
    <script type="module">
        // Conditional polyfills per modern-web-guidance (`declarative-dialog-popover-control` & `interest-triggered-tooltips`)
        if (!Object.hasOwn(HTMLElement.prototype, "popover")) {
            import("https://unpkg.com/@oddbird/popover-polyfill@latest/dist/popover.min.js").catch(() => {});
        }
        if (!("commandForElement" in HTMLButtonElement.prototype)) {
            import("https://esm.run/invokers-polyfill").catch(() => {});
        }
        if (!("interestForElement" in HTMLButtonElement.prototype)) {
            import("https://unpkg.com/interestfor@latest").catch(() => {});
        }
    </script>
</body>
</html>
"""


@cellgemma_bp.route("/cellgemma")
def page_cellgemma_lab():
    return render_template_string(CELLGEMMA_LAB_HTML)


@cellgemma_bp.route("/cellgema")
def page_cellgema_typo_redirect():
    qs = request.query_string.decode("utf-8", errors="ignore")
    return redirect(f"/cellgemma?{qs}" if qs else "/cellgemma", code=302)
