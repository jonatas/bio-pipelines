from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import psycopg

from base.cellgemma_client import (
    DB_URI,
    PREAMBLE,
    CellGemmaClient,
    SafetensorsExpressionDecoder,
)
from base.cellgemma_validation import (
    PIPELINE_CELLGEMMA_SPECS,
    assemble_chimera_and_trifusion_3d,
    fetch_cached_validations,
    validate_pipeline_chimera_vs_trifusion,
)
from base.swarm_web import app


class _MockVllmHandler(BaseHTTPRequestHandler):
    last_payload: dict | None = None

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        _MockVllmHandler.last_payload = json.loads(raw.decode("utf-8"))
        resp = {
            "id": "cmpl-mock-cellgemma",
            "object": "text_completion",
            "choices": [
                {
                    "index": 0,
                    "text": "+CDKN1A -MYC +H1-0 -NOLC1 +ALAS2 -PTMA +CALR -H1-4 +GYPB -WDR43 +GADD45A -RRP1B",
                    "finish_reason": "stop",
                }
            ],
        }
        body = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


class TestCellGemmaIntegration(unittest.TestCase):
    def setUp(self):
        self.cg = CellGemmaClient()
        self.client = app.test_client()

    def test_01_safetensors_decoders_and_nonnegative_expression(self):
        for dec_name in ("tahoe", "k562", "norman"):
            dec, mean_deltas = self.cg.load_decoder(dec_name)
            self.assertEqual(dec.input_dim, 12)
            self.assertEqual(dec.hidden_dims, [32, 32, 32])
            self.assertGreater(len(mean_deltas), 15000)

        genes, ctrl_expr, baseline = self.cg.get_control_cell("k562", "norman", cell_idx=0)
        recon = self.cg.reconstruct_expression(
            "+GYPB -MYC +CDKN1A -NOLC1 +H1-0 -PTMA +CALR -H1-4",
            genes=genes,
            ctrl_expr=ctrl_expr,
            baseline=baseline,
            decoder_name="norman",
            is_truncated=True,
        )
        self.assertEqual(recon["count_up"], 4)
        self.assertEqual(recon["count_down"], 4)
        self.assertLess(recon["prolif_lfc_mean"], 0.0)
        self.assertGreater(recon["diff_immune_lfc_mean"], 0.0)
        for item in recon["top_up"] + recon["top_down"]:
            self.assertGreaterEqual(item["pred_expr"], -1e-4)

    def test_02_exact_gemma4_prompt_structure_chimera_and_trifusion(self):
        raw_p, wrapped_p, genes, ctrl, base = self.cg.build_prompt(
            [
                {"kind": "crispr", "gene": "FOXA2"},
                {"kind": "crispr", "gene": "HDAC2"},
                {"kind": "crispr", "gene": "MYB"},
            ],
            control_dataset="k562",
            decoder_name="norman",
            cell_idx=0,
        )
        self.assertTrue(wrapped_p.startswith("<bos><|turn>user\n"))
        self.assertTrue(wrapped_p.endswith("Target: <turn|>\n<|turn>model\n"))
        self.assertIn(PREAMBLE, raw_p)
        self.assertEqual(raw_p.count("Gene knockdown:"), 3)
        self.assertIn("Source: ", raw_p)
        self.assertIn("Mean Global prediction: ", raw_p)
        self.assertGreater(len(genes), 18000)

    def test_03_openai_vllm_native_joint_trifusion_provider(self):
        server = HTTPServer(("127.0.0.1", 0), _MockVllmHandler)
        port = server.server_port
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()

        old_url = os.environ.get("CELLGEMMA_API_URL")
        old_key = os.environ.get("CELLGEMMA_API_KEY")
        test_hash = None
        try:
            os.environ["CELLGEMMA_API_URL"] = f"http://127.0.0.1:{port}/v1"
            os.environ["CELLGEMMA_API_KEY"] = "test-local-vllm-key"
            prov = CellGemmaClient.resolve_active_provider()
            self.assertEqual(prov["provider"], "openai_vllm")
            self.assertTrue(prov["supports_native_joint_combinatorial"])

            res = self.cg.predict_perturbation(
                perturbations=[
                    {"kind": "crispr", "gene": "TP53"},
                    {"kind": "crispr", "gene": "KRAS"},
                    {"kind": "crispr", "gene": "STAT3"},
                ],
                control_dataset="k562",
                cell_idx=7,
                label="Test Mock vLLM Joint Trifusion",
                force_refresh=True,
            )
            test_hash = res["perturbation_hash"]
            self.assertEqual(res["provider_used"], "openai_vllm")
            self.assertEqual(res["inference_mode"], "vllm_joint_combinatorial")
            self.assertEqual(res["count_up"], 6)
            self.assertEqual(res["count_down"], 6)
            self.assertIsNotNone(_MockVllmHandler.last_payload)
            sent_prompt = _MockVllmHandler.last_payload["prompt"]
            self.assertIn("Gene knockdown: TP53", sent_prompt)
            self.assertIn("Gene knockdown: KRAS", sent_prompt)
            self.assertIn("Gene knockdown: STAT3", sent_prompt)
        finally:
            if old_url is None:
                os.environ.pop("CELLGEMMA_API_URL", None)
            else:
                os.environ["CELLGEMMA_API_URL"] = old_url
            if old_key is None:
                os.environ.pop("CELLGEMMA_API_KEY", None)
            else:
                os.environ["CELLGEMMA_API_KEY"] = old_key
            server.shutdown()
            server.server_close()
            if test_hash:
                with psycopg.connect(DB_URI, autocommit=True) as conn:
                    with conn.cursor() as cur:
                        cur.execute("DELETE FROM bio_cellgemma_perturbations WHERE perturbation_hash = %s;", (test_hash,))

    def test_04_3d_triangular_trifusion_and_12_pipeline_validations(self):
        with psycopg.connect(DB_URI, autocommit=True) as conn:
            s_res = assemble_chimera_and_trifusion_3d(conn, "Q9Y261", "Q92769", "P10242", clearance_angstroms=28.0)
            chains_chim = sorted({ln[21] for ln in s_res["chimera_pdb"].splitlines() if ln.startswith("ATOM  ") and len(ln) > 21})
            chains_trif = sorted({ln[21] for ln in s_res["trifusion_pdb"].splitlines() if ln.startswith("ATOM  ") and len(ln) > 21})
            self.assertEqual(chains_chim, ["A", "B"])
            self.assertEqual(chains_trif, ["A", "B", "C"])
            self.assertGreaterEqual(s_res["min_interchain_ca_angstrom"], 27.5)
            self.assertLessEqual(s_res["trifusion_flory_ratio"], 2.65)
            self.assertLessEqual(s_res["trifusion_elongation"], 2.20)
            self.assertLess(s_res["trifusion_elongation"], s_res["chimera_elongation"])
            self.assertTrue(s_res["structural_gate_pass"])

            cached = fetch_cached_validations(conn=conn)
            self.assertEqual(len(cached), len(PIPELINE_CELLGEMMA_SPECS))
            by_pid = {r["pipeline_id"]: r for r in cached}
            self.assertEqual(by_pid["kaist-colorectal-cancer-reversion"]["cellular_gate_verdict"], "TRIFUSION_ATTRACTOR_SUPERIOR")
            self.assertGreater(by_pid["ptfe-to-bioceramic"]["stress_detox_relief"], 0.15)

    def test_05_flask_endpoints_and_inline_javascript_syntax(self):
        r_st = self.client.get("/api/cellgemma/status")
        self.assertEqual(r_st.status_code, 200)
        st = r_st.get_json()
        self.assertEqual(st["status"], "ok")
        self.assertEqual(st["validated_pipelines"], 12)

        r_val = self.client.get("/api/cellgemma/validations?pipeline=kaist-colorectal-cancer-reversion")
        self.assertEqual(r_val.status_code, 200)
        v_json = r_val.get_json()
        self.assertEqual(v_json["count"], 1)
        self.assertEqual(v_json["validations"][0]["pipeline_id"], "kaist-colorectal-cancer-reversion")

        r_3d = self.client.get("/api/trifusion_3d?pipeline=kaist-colorectal-cancer-reversion")
        self.assertEqual(r_3d.status_code, 200)
        d3 = r_3d.get_json()
        self.assertIn("ATOM  ", d3["trifusion_pdb"])
        self.assertGreaterEqual(d3["min_interchain_ca_angstrom"], 27.5)

        r_pred = self.client.post(
            "/api/cellgemma/predict",
            json={
                "architecture": "trifusion_3mod",
                "gene_m1": "FOXA2",
                "gene_m2": "HDAC2",
                "gene_m3": "MYB",
            },
        )
        self.assertEqual(r_pred.status_code, 200)
        self.assertEqual(r_pred.get_json()["status"], "ok")

        r_bad = self.client.post(
            "/api/cellgemma/predict",
            json={"architecture": "single_crispr", "gene_m1": "NOT_A_REAL_HUMAN_GENE_999"},
        )
        self.assertEqual(r_bad.status_code, 400)

        # Verify HTML routes + inline JS syntax via `node -c` across `/`, `/telemetry`, and `/cellgemma`
        script_re = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.DOTALL | re.IGNORECASE)
        for route in ("/", "/telemetry", "/cellgemma"):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200, f"Failed GET {route}")
            html = resp.get_data(as_text=True)
            blocks = script_re.findall(html)
            self.assertGreater(len(blocks), 0, f"No inline script blocks found on {route}")
            for idx, js_code in enumerate(blocks):
                if "import(" in js_code and "type=\"module\"" in html:
                    # Valid ES module syntax; check with .mjs extension
                    suffix = ".mjs"
                else:
                    suffix = ".js"
                with tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False, encoding="utf-8") as tf:
                    tf.write(js_code)
                    tmp_path = tf.name
                try:
                    proc = subprocess.run(["node", "-c", tmp_path], capture_output=True, text=True)
                    self.assertEqual(
                        proc.returncode,
                        0,
                        f"JS syntax error on {route} block #{idx}: {proc.stderr}",
                    )
                finally:
                    os.unlink(tmp_path)


if __name__ == "__main__":
    unittest.main()
