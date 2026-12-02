from __future__ import annotations

import json
import time
from typing import Any

import psycopg
from flask import Blueprint, jsonify, render_template_string, request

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

    # Convenience builder when submitted from structured form fields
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
            font-size: 0.82rem;
            font-weight: 700;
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
        .provider-banner {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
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
        .kpi-box .lbl { font-size: 0.73rem; color: var(--text-muted); display: block; }
        .kpi-box .val { font-size: 0.98rem; font-weight: 800; font-family: ui-monospace, monospace; color: var(--emerald); }
        .studio-grid {
            display: grid;
            grid-template-columns: minmax(340px, 1fr) minmax(380px, 1.15fr);
            gap: 1rem;
        }
        @media (max-width: 1024px) {
            .studio-grid { grid-template-columns: 1fr; }
        }
        .card {
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 10px;
            padding: 1rem;
        }
        .card h2 {
            margin: 0 0 0.75rem 0;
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
            grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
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
            margin-block-end: 0.9rem;
        }
        .field-group label {
            font-size: 0.84rem;
            font-weight: 700;
            color: #e2e8f0;
        }
        .hint {
            font-size: 0.75rem;
            color: var(--text-muted);
        }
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
        input:user-invalid {
            border-color: var(--rose);
        }
        .btn-row {
            display: flex;
            gap: 0.5rem;
            flex-wrap: wrap;
            align-items: center;
        }
        button.btn-primary, button.btn-secondary {
            font: inherit;
            font-size: 0.88rem;
            font-weight: 700;
            min-block-size: 44px;
            min-inline-size: 44px;
            padding: 0.5rem 0.95rem;
            border-radius: 6px;
            cursor: pointer;
            border: 1px solid transparent;
        }
        button.btn-primary {
            background: #0284c7;
            border-color: #38bdf8;
            color: #ffffff;
        }
        button.btn-primary:disabled {
            opacity: 0.6;
            cursor: wait;
        }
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
            font-size: 0.76rem;
            font-weight: 700;
            min-block-size: 34px;
            padding: 0.25rem 0.65rem;
            border-radius: 999px;
            border: 1px solid #334155;
            background: #091122;
            color: #bae6fd;
            cursor: pointer;
        }
        .status-banner {
            margin-block-top: 0.65rem;
            padding: 0.55rem 0.75rem;
            border-radius: 6px;
            background: #060d1b;
            border: 1px solid #1e293b;
            font-size: 0.82rem;
            color: #cbd5e1;
        }
        .lfc-meters {
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 0.55rem;
            margin-block: 0.75rem;
        }
        .lfc-box {
            background: var(--bg-panel);
            border: 1px solid #1e293b;
            border-radius: 6px;
            padding: 0.5rem 0.65rem;
        }
        .lfc-box .k { font-size: 0.73rem; color: var(--text-muted); display: block; }
        .lfc-box .v { font-size: 0.95rem; font-weight: 800; font-family: ui-monospace, monospace; }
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
            gap: 0.5rem;
            padding: 0.35rem 0.55rem;
            border-radius: 5px;
            background: #060b16;
            border: 1px solid #1e293b;
            font-size: 0.77rem;
        }
        #trifusion-viewer {
            inline-size: 100%;
            block-size: 360px;
            position: relative;
            border-radius: 8px;
            border: 1px solid #1e293b;
            background: #020617;
            overflow: hidden;
        }
        /* Responsive Data Table per modern-web-guidance */
        .table-wrapper {
            overflow: auto;
            max-inline-size: 100%;
            max-block-size: min(620px, 80vh);
            container-type: inline-size;
            border: 1px solid var(--border);
            border-radius: 8px;
        }
        table.val-table {
            inline-size: 100%;
            border-collapse: separate;
            border-spacing: 0;
            font-size: 0.81rem;
            --label-2: "Mode";
            --label-3: "Triad (M1·M2·M3)";
            --label-4: "3D Flory (2Ch → 3Ch)";
            --label-5: "Synergy / Detox ΔLFC";
            --label-6: "Cell Score";
            --label-7: "Verdict";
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
            z-index: 2;
            background: #0f172a;
        }
        table.val-table th, table.val-table td {
            padding: 0.55rem 0.7rem;
            border-block-end: 1px solid #1e293b;
            text-align: start;
            white-space: nowrap;
        }
        table.val-table tbody th {
            position: sticky;
            inset-inline-start: 0;
            z-index: 1;
            background: #09101f;
            color: var(--accent);
            font-family: ui-monospace, monospace;
        }
        @container (width < 680px) {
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
            }
            table.val-table td:nth-child(2)::before { content: var(--label-2) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(3)::before { content: var(--label-3) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(4)::before { content: var(--label-4) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(5)::before { content: var(--label-5) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(6)::before { content: var(--label-6) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(7)::before { content: var(--label-7) ": "; font-weight: 700; color: #94a3b8; }
            table.val-table td:nth-child(8)::before { content: var(--label-8) ": "; font-weight: 700; color: #94a3b8; }
        }
    </style>
</head>
<body>
    <a href="#main-content" class="skip-link visually-hidden">Skip to main content</a>
    <header class="topbar">
        <h1 id="page-title" tabindex="-1">🧬 Google DeepMind CellGemma · Virtual Cell &amp; Chimera/Trifusion Lab</h1>
        <nav class="primary-nav" aria-label="Primary">
            <a class="nav-link" href="/">🧪 Pipelines</a>
            <a class="nav-link" href="/telemetry">📊 Telemetry &amp; Health</a>
            <a class="nav-link" href="/discovery">🛰️ Swarm</a>
            <a class="nav-link" href="/compare">🔬 3D Lab</a>
            <a class="nav-link" href="/tpp">🌡️ TPP Lab</a>
        </nav>
    </header>

    <main id="main-content">
        <div class="provider-banner" id="provider-banner">
            <div class="kpi-box">
                <span class="lbl">Active CellGemma API Provider</span>
                <span class="val" id="st-provider">Loading…</span>
            </div>
            <div class="kpi-box">
                <span class="lbl">Pure-NumPy Safetensors Decoders</span>
                <span class="val" id="st-decoders">—</span>
            </div>
            <div class="kpi-box">
                <span class="lbl">Cached Perturbations (Live GPU / Total)</span>
                <span class="val" id="st-perts">—</span>
            </div>
            <div class="kpi-box">
                <span class="lbl">12-Pipeline Chimera vs. Trifusion Gate</span>
                <span class="val" id="st-pipes">—</span>
            </div>
        </div>

        <div class="studio-grid">
            <section class="card" aria-labelledby="pert-heading">
                <h2 id="pert-heading">1. Single-Cell Perturbation &amp; Epistasis Predictor (<code>google/cellgemma-e4b</code>)</h2>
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
                            <span id="smiles-hint" class="hint">Evaluated in A549 (Tahoe) + pg_bio ligand descriptors</span>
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

                <div class="lfc-meters">
                    <div class="lfc-box">
                        <span class="k">Proliferation &amp; Nucleolar LFC</span>
                        <span class="v" id="res-prolif">—</span>
                    </div>
                    <div class="lfc-box">
                        <span class="k">Differentiation &amp; MHC-I LFC</span>
                        <span class="v" id="res-diff">—</span>
                    </div>
                    <div class="lfc-box">
                        <span class="k">EMT &amp; Invasion LFC</span>
                        <span class="v" id="res-emt">—</span>
                    </div>
                    <div class="lfc-box">
                        <span class="k">ER / Oxidative Stress LFC</span>
                        <span class="v" id="res-stress">—</span>
                    </div>
                </div>

                <div class="gene-cols">
                    <div>
                        <strong style="font-size:0.8rem;color:var(--emerald);">▲ Top Upregulated Transcripts (+GENE)</strong>
                        <ul class="gene-list" id="list-top-up" role="list"></ul>
                    </div>
                    <div>
                        <strong style="font-size:0.8rem;color:var(--rose);">▼ Top Downregulated Transcripts (-GENE)</strong>
                        <ul class="gene-list" id="list-top-down" role="list"></ul>
                    </div>
                </div>
            </section>

            <section class="card" aria-labelledby="struct-heading">
                <h2 id="struct-heading">2. 3D Chimera (Chain A+B) vs. Triangular Trifusion (Chain A+B+C) Assembly</h2>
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
                <div id="struct-metrics-banner" class="status-banner" role="status" aria-live="polite">
                    Loading 3-chain triangular substrate-channeling assembly…
                </div>
            </section>
        </div>

        <section class="card" aria-labelledby="matrix-heading">
            <h2 id="matrix-heading">3. All-Pipeline Chimera (M1⊕M2) vs. Trifusion (M1⊕M2⊕M3) Validation Ledger</h2>
            <div tabindex="0" role="region" aria-labelledby="cg-val-caption" class="table-wrapper">
                <table class="val-table">
                    <caption id="cg-val-caption">PostgreSQL 18 <code>bio_chimera_trifusion_validations</code> — 3D Globular Flory Compactness &amp; Single-Cell Transcriptomic Epistasis / Detoxification</caption>
                    <thead>
                        <tr>
                            <th scope="col">Pipeline ID</th>
                            <th scope="col">Mode</th>
                            <th scope="col">Triad (M1 · M2 · M3)</th>
                            <th scope="col">3D Flory (2Ch → 3Ch)</th>
                            <th scope="col">Synergy / Detox ΔLFC</th>
                            <th scope="col">Cell Score</th>
                            <th scope="col">Gate Verdict</th>
                            <th scope="col">Actions</th>
                        </tr>
                    </thead>
                    <tbody id="cg-val-tbody"></tbody>
                </table>
            </div>
        </section>
    </main>

    <script>
    (function () {
        "use strict";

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

        // Validation timing per modern-web-guidance forms matrix: clear on input, check on blur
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

        function renderGeneList(ul, entries, isUp) {
            while (ul.firstChild) ul.removeChild(ul.firstChild);
            (entries || []).slice(0, 8).forEach(e => {
                const li = document.createElement("li");
                li.className = "gene-item";
                const left = document.createElement("span");
                left.style.fontFamily = "ui-monospace, monospace";
                left.style.fontWeight = "700";
                left.style.color = isUp ? "#34d399" : "#fb7185";
                left.textContent = e.sym + " · " + (e.nick || e.gene);
                const right = document.createElement("span");
                right.style.fontFamily = "ui-monospace, monospace";
                right.textContent = formatSigned(e.lfc) + " LFC";
                li.appendChild(left);
                li.appendChild(right);
                ul.appendChild(li);
            });
        }

        function setMeter(id, val, invertGood) {
            const el = document.getElementById(id);
            const num = Number(val || 0);
            el.textContent = formatSigned(num);
            const good = invertGood ? (num <= 0) : (num >= 0);
            el.style.color = good ? "#34d399" : "#fbbf24";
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
                    concentration_um: 0.5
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
                liveStatus.textContent = "[" + p.provider_used + " · " + p.inference_mode + "] " + p.verdict_headline + " (" + p.count_up + " up / " + p.count_down + " down)";
                setMeter("res-prolif", p.prolif_lfc_mean, true);
                setMeter("res-diff", p.diff_immune_lfc_mean, false);
                setMeter("res-emt", p.emt_invasion_lfc_mean, true);
                setMeter("res-stress", p.er_stress_tox_lfc_mean, true);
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
            // Chain A: Cyan M2 Scissor, Chain B: Gold M1 Anchor, Chain C: Emerald M3 Sink
            viewer3d.setStyle({ chain: "A" }, { cartoon: { color: "#38bdf8" } });
            viewer3d.setStyle({ chain: "B" }, { cartoon: { color: "#f59e0b" } });
            if (showTrifusion) {
                viewer3d.setStyle({ chain: "C" }, { cartoon: { color: "#34d399" } });
            }
            viewer3d.zoomTo();
            viewer3d.render();

            const cg = current3DPayload.chimera_globular || {};
            const tg = current3DPayload.trifusion_globular || {};
            structBanner.textContent = showTrifusion
                ? ("3-Chain Trifusion (" + current3DPayload.m2_id + " [A Cyan] ⊕ " + current3DPayload.m1_id + " [B Gold] ⊕ " + current3DPayload.m3_id + " [C Emerald]) · Cα=" + tg.ca_count + " · Rg=" + Number(tg.radius_of_gyration || 0).toFixed(1) + "Å · Flory=" + Number(tg.compactness_ratio || 0).toFixed(3) + " · Min Clearance=" + current3DPayload.min_interchain_ca_angstrom + "Å")
                : ("2-Chain Chimera (" + current3DPayload.m2_id + " [A Cyan] ⊕ " + current3DPayload.m1_id + " [B Gold]) · Cα=" + cg.ca_count + " · Rg=" + Number(cg.radius_of_gyration || 0).toFixed(1) + "Å · Flory=" + Number(cg.compactness_ratio || 0).toFixed(3));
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
                    document.getElementById("st-perts").textContent = d.live_gpu_perturbations + " GPU / " + d.cached_perturbations + " Total";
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
                        tdMode.textContent = v.validation_mode === "therapeutic_epistasis" ? "🧬 Epistasis" : "🛡️ Sink Detox";
                        tr.appendChild(tdMode);

                        const tdTriad = document.createElement("td");
                        tdTriad.style.fontFamily = "ui-monospace, monospace";
                        tdTriad.textContent = v.m1_id + " · " + v.m2_id + " · " + v.m3_id;
                        tr.appendChild(tdTriad);

                        const tdFlory = document.createElement("td");
                        tdFlory.style.fontFamily = "ui-monospace, monospace";
                        tdFlory.textContent = Number(v.chimera_flory_ratio).toFixed(2) + " → " + Number(v.trifusion_flory_ratio).toFixed(2);
                        tr.appendChild(tdFlory);

                        const tdDelta = document.createElement("td");
                        tdDelta.style.fontFamily = "ui-monospace, monospace";
                        tdDelta.style.color = "#fde047";
                        tdDelta.textContent = v.validation_mode === "therapeutic_epistasis"
                            ? ("Syn " + formatSigned(v.trifusion_synergy_gain))
                            : ("Detox " + formatSigned(v.stress_detox_relief));
                        tr.appendChild(tdDelta);

                        const tdScore = document.createElement("td");
                        tdScore.style.fontFamily = "ui-monospace, monospace";
                        tdScore.style.fontWeight = "800";
                        tdScore.style.color = "#34d399";
                        tdScore.textContent = Number(v.composite_cellular_score).toFixed(3);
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

        // Initialize from URL query `?pipeline=...` if provided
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
</body>
</html>
"""


@cellgemma_bp.route("/cellgemma")
def page_cellgemma_lab():
    return render_template_string(CELLGEMMA_LAB_HTML)
