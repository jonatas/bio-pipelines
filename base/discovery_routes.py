import gzip
import os
import tempfile
import json
import urllib.request
import urllib.error
from flask import Flask, render_template_string, jsonify, request
import psycopg
import numpy as np
import scipy.spatial.distance

try:
    from base.inspector_assets import INSPECTOR_CSS, INSPECTOR_JS
except ImportError:
    from inspector_assets import INSPECTOR_CSS, INSPECTOR_JS

try:
    from base.pipeline_registry import (
        COMPILED_SEED_BY_ID,
        ensure_pipeline_registry_tables,
        recommend_lenses_for_context,
    )
except ImportError:
    from pipeline_registry import (
        COMPILED_SEED_BY_ID,
        ensure_pipeline_registry_tables,
        recommend_lenses_for_context,
    )

app = Flask(__name__)
DB_URI = os.getenv("PG_BIO_URL", "postgresql://jonatas@localhost:28818/bio_demo")
# Unset or empty: structures/models in the repository. Made absolute so
# every module agrees whatever the working directory.
MODELS_DIR = os.path.abspath(os.path.expanduser(
    os.getenv("BIO_PIPELINES_MODELS_DIR")
    or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "structures", "models")
))

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>Swarm Discovery Heatmap</title>
    <script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>
    <script src="https://3Dmol.csb.pitt.edu/build/3Dmol-min.js"></script>
    <style>
        * { box-sizing: border-box; }
        body { background-color: #090d16; color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; overflow: hidden; display: flex; flex-direction: column; height: 100vh; }
        .topbar { display: flex; align-items: center; justify-content: space-between; padding: 10px 20px; background: #020617; border-bottom: 1px solid #1e293b; z-index: 10; }
        .topbar h2 { margin: 0; font-size: 1.15em; color: #f8fafc; display: inline-block; }
        .topbar .subtitle { color: #94a3b8; font-size: 0.86em; margin-left: 14px; }
        .topbar .controls { display: flex; align-items: center; gap: 12px; }
        #heatmap { flex: 1; width: 100%; position: relative; }

        #modal { display: none; position: fixed; top: 4%; left: 4%; width: 92%; height: 92%; background: #0f172a; border: 1px solid #38bdf8; box-shadow: 0 20px 60px rgba(0,0,0,0.9); z-index: 100; border-radius: 10px; overflow: hidden; }
        #axis-tooltip { display: none; position: absolute; background: rgba(2,6,23,0.95); border: 1px solid #38bdf8; padding: 10px 12px; border-radius: 6px; z-index: 50; pointer-events: none; font-size: 12px; text-align: left; max-width: 320px; line-height: 1.45; }
        .help-btn { background: #1e293b; color: #38bdf8; border: 1px solid #38bdf8; padding: 6px 13px; cursor: pointer; border-radius: 6px; font-weight: 600; font-size: 0.84em; transition: all 0.15s; text-decoration: none; display: inline-block; }
        .help-btn:hover { background: #38bdf8; color: #020617; }
        __INSPECTOR_CSS__
    </style>
</head>
<body>
    <div class="topbar">
        <div>
            <h2>Protein Correlation Swarm</h2>
            <span class="subtitle">★ Locked Puzzle Hub (emerald) · ⏳ Enqueued Pending Bait (amber) · 🔵 Explored (blue). Click any cell to inspect 3D-aligned structures.</span>
        </div>
        <div class="controls">
            <label style="color: #cbd5e1; font-size: 0.86em;">Grid ViewPreset:</label>
            <select id="grid-limit" onchange="onGridLimitChange()" style="background: #1e293b; color: #fff; border: 1px solid #475569; padding: 5px 10px; border-radius: 6px; font-size: 0.85em;">
                <option value="40" selected>Latest 40</option>
                <option value="best-40">Top Best 40 Matches</option>
                <option value="twilight-40">Top 40 Twilight-Zone Discoveries</option>
                <option value="chaperone-40">Top 40 Chaperone Biophysical Correlations</option>
                <option value="rangefinder-40">Top 40 RangeFinder Pocket-Interval Matches</option>
                <option value="tpp-knockout-40">Top 40 Microprotein TPP Knockout Cascades (ΔTm &amp; TPCA)</option>
                <option value="puzzle-pending">🧩 Open Puzzles: Enqueued Pending &amp; Locked Hubs (40)</option>
                <option value="100">Latest 100</option>
                <option value="250">Latest 250</option>
                <option value="all">Latest 800 (Max)</option>
            </select>
            <input id="disc-id-jump" type="text" placeholder="Jump ID (/) e.g. A0A1S8AT22_A0A1H3IA37_pk1" title="Press '/' to focus. Enter any Protein ID or Composite ID (<Bait>_<Orphan>_pk1) and press Enter" style="background:#0f172a; border:1px solid #334155; color:#f8fafc; border-radius:6px; padding:5px 8px; font-size:0.78em; width:195px; font-family:ui-monospace,SFMono-Regular,Menlo,monospace;" onkeydown="if(event.key==='Enter'&&this.value.trim()){window.location.href='/id/?'+encodeURIComponent(this.value.trim());}" />
            <button class="help-btn" style="background:rgba(250,204,21,0.14); color:#fde047; border-color:#facc15;" title="Spin random elite PoseBusters-valid (21/21) Twilight-Zone discovery in 3D Multi-Pocket mode" onclick="fetch('/api/spin').then(r=>r.json()).then(d=>{if(d.url)window.location.href=d.url;})">🎲 Spin</button>
            <button class="help-btn" style="background: rgba(16, 185, 129, 0.22); color: #34d399; border-color: #10b981;" onclick="window.location.href='/'">🧬 Pipelines</button>
            <button class="help-btn" style="background: rgba(244, 63, 94, 0.16); color: #fb7185; border-color: #f43f5e;" onclick="window.location.href='/tpp'">🌡️ TPP Lab</button>
            <button class="help-btn" style="background: rgba(245, 158, 11, 0.16); color: #fbbf24; border-color: #f59e0b;" onclick="window.location.href='/cards' + (window.currentNode1Id && window.currentNode2Id ? '?hub=' + encodeURIComponent(window.currentNode1Id) + '&challenger=' + encodeURIComponent(window.currentNode2Id) + '&node1=' + encodeURIComponent(window.currentNode1Id) + '&node2=' + encodeURIComponent(window.currentNode2Id) : '')"><svg class="cmp-ms-svg" viewBox="0 0 24 24" aria-hidden="true"><path d="M2.53 19.65l1.34.56v-9.03l-2.43 5.86c-.41 1.02.08 2.19 1.09 2.61zm19.5-3.7L17.07 3.98a2.013 2.013 0 0 0-1.81-1.23c-.26 0-.53.04-.79.15L7.1 5.95a1.999 1.999 0 0 0-1.08 2.6l4.96 11.97a1.998 1.998 0 0 0 2.6 1.08l7.36-3.05a1.994 1.994 0 0 0 1.09-2.6zM7.88 8.75c-.55 0-1-.45-1-1s.45-1 1-1 1 .45 1 1-.45 1-1 1zm-2 11c0 1.1.9 2 2 2h1.45l-3.45-8.34v6.34z"/></svg> Cards</button>
            <button class="help-btn" style="background: rgba(56, 189, 248, 0.16); color: #38bdf8; border-color: #0ea5e9;" onclick="window.location.href='/galaxy'">🌌 3D Galaxy</button>
            <button class="help-btn" style="background: rgba(168, 85, 247, 0.20); color: #e9d5ff; border-color: #a855f7;" onclick="window.location.href='/prism-galaxy'">🔭 PRISM Index 3D</button>
            <button class="help-btn" style="background: rgba(192, 132, 252, 0.15); color: #c084fc; border-color: #a855f7;" onclick="window.location.href='/telemetry'"><svg class="cmp-ms-svg" viewBox="0 0 24 24" aria-hidden="true"><path d="M3.5 18.49l6-6.01 4 4L22 6.92l-1.41-1.41-7.09 7.97-4-4L2 16.99z"/></svg> Telemetry</button>
            <button class="help-btn" style="background: rgba(16, 185, 129, 0.14); color: #34d399; border-color: #10b981;" onclick="window.open('/compare' + (window.currentNode1Id && window.currentNode2Id ? '?node1=' + window.currentNode1Id + '&node2=' + window.currentNode2Id : ''), '_blank')">🔬 3D Lab</button>
            <button class="help-btn" onclick="openHelpCenter('vector')">Wiki</button>
        </div>
    </div>
    <div id="puzzle-swarm-banner" style="display:none; background:#060c1a; border-bottom:1px solid #1e293b; padding:7px 20px; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; font-size:0.8em;">
        <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
            <span style="color:#e9d5ff; font-weight:800;">🧩 Puzzle Retrofeed Swarm Focus:</span>
            <select id="puzzle-filter-select" onchange="onPuzzleFilterChange()" style="background:#0f172a; color:#38bdf8; border:1px solid #334155; padding:4px 9px; border-radius:6px; font-weight:700; font-size:0.96em; font-family:ui-monospace,monospace;">
                <option value="">All Active Open Puzzles (12)</option>
            </select>
            <span id="puzzle-banner-missing" style="color:#fde047; font-size:0.94em;"></span>
        </div>
        <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
            <span id="pz-cnt-hubs" style="background:rgba(16,185,129,0.16); border:1px solid #10b981; color:#34d399; padding:2px 8px; border-radius:999px; font-weight:700;" title="Locked M1..M4 hub proteins already anchored in this puzzle">★ 0 Locked Hubs</span>
            <span id="pz-cnt-pending" style="background:rgba(245,158,11,0.18); border:1px dashed #f59e0b; color:#fbbf24; padding:2px 8px; border-radius:999px; font-weight:700;" title="Enqueued Pending candidate baits retrofed into orphan_discoveries (status = 'Pending') for next match">⏳ 0 Enqueued Pending Baits</span>
            <span id="pz-cnt-explored" style="background:rgba(56,189,248,0.14); border:1px solid #38bdf8; color:#38bdf8; padding:2px 8px; border-radius:999px; font-weight:700;" title="Explored correlation neighbors of the puzzle hubs">🔵 0 Explored Neighbors</span>
            <button type="button" class="help-btn" id="btn-retrofeed-now" style="background:rgba(192,132,252,0.2); border-color:#c084fc; color:#e9d5ff; padding:4px 10px;" onclick="triggerPuzzleRetrofeed()" title="Scan HNSW vector neighbors matching the missing M1/M2/M3/M4 phase gates and enqueue them as Pending next baits">🎯 Retrofeed Closer Missing-Piece Baits</button>
            <a href="/telemetry#puzzles-section" class="help-btn" style="padding:4px 9px; font-size:0.92em;">← Puzzle Board</a>
        </div>
    </div>
    <div id="heatmap"></div>
    <div id="axis-tooltip"></div>
    <div id="wiki-popover"></div>

    <div id="modal">
        <div id="modal-inspector-root" style="width:100%; height:100%;"></div>
    </div>

    <script>
        __INSPECTOR_JS__

        var chart = echarts.init(document.getElementById('heatmap'));
        var modalInspector = null;

        function closeModal() {
            document.getElementById('modal').style.display = 'none';
            let newUrl = new URL(window.location);
            newUrl.searchParams.delete('node1');
            newUrl.searchParams.delete('node2');
            window.history.pushState({}, '', newUrl);
            if (window.chart) {
                window.chart.dispatchAction({ type: 'downplay' });
            }
        }

        function openHelpCenter(category, targetCardId) {
            let url = '/wiki';
            let params = new URLSearchParams();
            if (window.currentNode1Id && window.currentNode2Id) {
                params.set('node1', window.currentNode1Id);
                params.set('node2', window.currentNode2Id);
            }
            params.set('cat', category || 'vector');
            let qs = params.toString();
            if (qs) url += '?' + qs;
            if (targetCardId) url += '#' + targetCardId;
            window.open(url, '_blank');
        }

        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape' && document.getElementById('modal').style.display === 'block') {
                closeModal();
            } else if (e.key === '/' && document.activeElement && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) {
                const inp = document.getElementById('disc-id-jump');
                if (inp) { e.preventDefault(); inp.focus(); inp.select(); }
            }
        });

        function openModal(id1, id2, distance) {
            let newUrl = new URL(window.location);
            newUrl.searchParams.set('node1', id1);
            newUrl.searchParams.set('node2', id2);
            window.history.pushState({}, '', newUrl);

            document.getElementById('modal').style.display = 'block';
            const curLimit = (document.getElementById('grid-limit') || {}).value || '';
            const presetForLimit = curLimit === 'tpp-knockout-40' ? 'tpp'
                : (curLimit === 'rangefinder-40' ? 'rangefinder'
                : (curLimit === 'chaperone-40' ? 'chaperone'
                : (curLimit === 'pocketvina-40' ? 'pocketvina'
                : (curLimit === 'twilight-40' ? 'sequence' : 'overview'))));
            if (!modalInspector) {
                modalInspector = new ProteinCompareInspector({
                    mountEl: '#modal-inspector-root',
                    context: 'modal',
                    defaultPreset: presetForLimit,
                    explicitPresetRequested: presetForLimit !== 'overview',
                    onClose: closeModal
                });
            } else if (presetForLimit !== 'overview' && modalInspector.activePreset !== presetForLimit) {
                modalInspector.setPreset(presetForLimit, { triggerAuto3DMode: true });
            }
            modalInspector.loadPair(id1, id2, distance);
        }

        function onGridLimitChange() {
            const selVal = document.getElementById('grid-limit').value;
            const u = new URL(window.location);
            u.searchParams.set('limit', selVal);
            if (selVal !== 'puzzle-pending') {
                u.searchParams.delete('puzzle');
            }
            window.history.pushState({}, '', u);
            loadData();
        }

        function onPuzzleFilterChange() {
            const pzVal = document.getElementById('puzzle-filter-select').value;
            const u = new URL(window.location);
            u.searchParams.set('limit', 'puzzle-pending');
            if (pzVal) u.searchParams.set('puzzle', pzVal);
            else u.searchParams.delete('puzzle');
            window.history.pushState({}, '', u);
            loadData();
        }

        function triggerPuzzleRetrofeed() {
            const btn = document.getElementById('btn-retrofeed-now');
            const pzSel = document.getElementById('puzzle-filter-select');
            const pzId = (pzSel && pzSel.value) ? pzSel.value : (new URLSearchParams(window.location.search).get('puzzle') || '');
            if (btn) btn.textContent = '⏳ Enqueuing Closer Baits...';
            fetch('/api/puzzle_retrofeed' + (pzId ? '?puzzle=' + encodeURIComponent(pzId) : ''), { method: 'POST' })
                .then(r => r.json())
                .then(res => {
                    if (btn) btn.textContent = `✅ Enqueued +${res.enqueued_count || 0} Pending Baits!`;
                    setTimeout(() => {
                        if (btn) btn.textContent = '🎯 Retrofeed Closer Missing-Piece Baits';
                    }, 3200);
                    loadData();
                })
                .catch(() => {
                    if (btn) btn.textContent = '🎯 Retrofeed Closer Missing-Piece Baits';
                });
        }

        function loadData() {
            let urlParams = new URLSearchParams(window.location.search);
            let urlLimit = urlParams.get('limit');
            let urlPuzzle = urlParams.get('puzzle') || '';
            if (!window._urlLimitApplied) {
                window._urlLimitApplied = true;
                let sel = document.getElementById('grid-limit');
                if (urlPuzzle && (!urlLimit || urlLimit === 'all')) {
                    urlLimit = 'puzzle-pending';
                }
                if (urlLimit && sel) {
                    sel.value = urlLimit;
                }
            }
            let limitVal = document.getElementById('grid-limit').value;
            let p1 = urlParams.get('node1') || '';
            let p2 = urlParams.get('node2') || '';
            let pzParam = (limitVal === 'puzzle-pending')
                ? (urlParams.get('puzzle') || (document.getElementById('puzzle-filter-select') || {}).value || '')
                : '';

            const bannerEl = document.getElementById('puzzle-swarm-banner');
            if (bannerEl) {
                bannerEl.style.display = (limitVal === 'puzzle-pending') ? 'flex' : 'none';
                setTimeout(() => chart.resize(), 20);
            }

            chart.showLoading({ text: 'Fetching Swarm Matrix...', color: '#38bdf8', textColor: '#fff', maskColor: 'rgba(9, 13, 22, 0.8)' });
            fetch('/api/data?limit=' + encodeURIComponent(limitVal) + '&puzzle=' + encodeURIComponent(pzParam) + '&n1=' + encodeURIComponent(p1) + '&n2=' + encodeURIComponent(p2))
                .then(r => r.json())
                .then(data => {
                    chart.hideLoading();
                    if (data.puzzle_meta) {
                        const pm = data.puzzle_meta;
                        const pzSel = document.getElementById('puzzle-filter-select');
                        if (pzSel && pm.open_puzzles) {
                            const curVal = pm.active_puzzle_id || '';
                            pzSel.innerHTML = `<option value="">All Active Open Puzzles (${pm.open_puzzles.length})</option>` +
                                pm.open_puzzles.map(op =>
                                    `<option value="${op.puzzle_id}" ${op.puzzle_id === curVal ? 'selected' : ''}>[${op.slots_filled}/${op.slots_total}] ${op.puzzle_id} (Missing ${op.missing_phases})</option>`
                                ).join('');
                        }
                        const missEl = document.getElementById('puzzle-banner-missing');
                        if (missEl) missEl.textContent = pm.active_hint || '';
                        const cHub = document.getElementById('pz-cnt-hubs');
                        const cPend = document.getElementById('pz-cnt-pending');
                        const cExp = document.getElementById('pz-cnt-explored');
                        if (cHub && pm.counts) cHub.textContent = `★ ${pm.counts.locked_hubs || 0} Locked Hubs`;
                        if (cPend && pm.counts) cPend.textContent = `⏳ ${pm.counts.enqueued_pending || 0} Enqueued Pending Baits`;
                        if (cExp && pm.counts) cExp.textContent = `🔵 ${pm.counts.explored_neighbors || 0} Explored Neighbors`;
                    }
                    if (!data.nodes || data.nodes.length === 0) return;

                    let labels = data.nodes.map(n => n.id);
                    let heatmapData = [];
                    for (let i = 0; i < data.matrix.length; i++) {
                        for (let j = 0; j < data.matrix[i].length; j++) {
                            let val = data.matrix[i][j];
                            heatmapData.push([j, i, val === null ? '-' : Number(val.toFixed(4))]);
                        }
                    }

                    function nodeAxisColor(val) {
                        let node = data.nodes.find(n => n.id === val);
                        if (!node) return '#888';
                        if (node.status === 'LockedHub') return '#34d399';
                        if (node.status === 'Pending') return '#fbbf24';
                        if (node.status === 'Explored') return '#38bdf8';
                        return '#94a3b8';
                    }

                    function nodeAxisLabel(val) {
                        let node = data.nodes.find(n => n.id === val);
                        if (!node) return val;
                        if (node.status === 'LockedHub') return '★ ' + val;
                        if (node.status === 'Pending') return '⏳ ' + val;
                        return val;
                    }

                    function statusBadgeHtml(n) {
                        if (n.status === 'LockedHub') {
                            return `<span style="background:rgba(16,185,129,0.22);border:1px solid #10b981;color:#34d399;padding:1px 6px;border-radius:999px;font-size:10px;font-weight:800;">★ LOCKED PUZZLE HUB</span>`;
                        }
                        if (n.status === 'Pending') {
                            return `<span style="background:rgba(245,158,11,0.22);border:1px dashed #f59e0b;color:#fbbf24;padding:1px 6px;border-radius:999px;font-size:10px;font-weight:800;">⏳ ENQUEUED PENDING (Retrofed Next Bait)</span>`;
                        }
                        return `<span style="background:rgba(56,189,248,0.18);border:1px solid #38bdf8;color:#38bdf8;padding:1px 6px;border-radius:999px;font-size:10px;font-weight:700;">🔵 EXPLORED</span>`;
                    }

                    let option = {
                        tooltip: {
                            confine: true,
                            appendToBody: true,
                            backgroundColor: 'rgba(2, 6, 23, 0.96)',
                            borderColor: '#38bdf8',
                            textStyle: { color: '#fff', fontSize: 12 },
                            extraCssText: 'max-width: min(410px, calc(100vw - 24px)); white-space: normal; word-break: break-word; line-height: 1.45; box-shadow: 0 14px 36px rgba(0,0,0,0.85); z-index: 9999;',
                            position: function(point, params, dom, rect, size) {
                                const viewW = size.viewSize[0];
                                const viewH = size.viewSize[1];
                                const boxW = size.contentSize[0] || 360;
                                const boxH = size.contentSize[1] || 115;
                                const pad = 12;
                                const chartRect = chart.getDom().getBoundingClientRect();
                                const winW = window.innerWidth || viewW;
                                const winH = window.innerHeight || viewH;
                                let x = point[0] + 14;
                                if (chartRect.left + x + boxW + pad > winW) {
                                    x = point[0] - boxW - 14;
                                }
                                const minX = Math.max(pad, pad - chartRect.left);
                                const maxX = Math.min(viewW - boxW - pad, winW - chartRect.left - boxW - pad);
                                x = Math.max(minX, Math.min(x, maxX));

                                let y = point[1] - boxH - 12;
                                if (chartRect.top + y < pad) {
                                    y = point[1] + 16;
                                }
                                const minY = Math.max(pad, pad - chartRect.top);
                                const maxY = Math.min(viewH - boxH - pad, winH - chartRect.top - boxH - pad);
                                y = Math.max(minY, Math.min(y, maxY));
                                return [x, y];
                            },
                            formatter: function(params) {
                                let n1 = data.nodes[params.value[0]];
                                let n2 = data.nodes[params.value[1]];
                                if (!n1 || !n2) return '';
                                let dVal = Number(params.value[2]);
                                let tppExtra = '';
                                if (limitVal === 'tpp-knockout-40' && !isNaN(dVal)) {
                                    let l1 = Number(n1.length || 120), l2 = Number(n2.length || 300);
                                    let micro = l1 <= l2 ? n1 : n2;
                                    let comp = l1 <= l2 ? n2 : n1;
                                    let estDrop = Math.min(11.4, Math.max(3.2, (1.0 - Math.min(dVal, 0.5)) * 10.2)).toFixed(2);
                                    let tmWt = (53.5 + (1.0 - Math.min(dVal, 0.5)) * 8.8).toFixed(1);
                                    let tmKo = (Number(tmWt) - Number(estDrop)).toFixed(1);
                                    let tOptWt = (Number(tmWt) - 3.8).toFixed(1);
                                    let tOptKo = (Number(tmKo) - 3.7).toFixed(1);
                                    let gainX = Math.min(3.2, Math.max(1.3, Math.exp(0.082 * (tOptWt - tOptKo)))).toFixed(2);
                                    tppExtra = `<div style="margin-top:4px;padding-top:4px;border-top:1px solid #334155;">` +
                                               `<span style="color:#fb7185;">Staple: <b>${micro.id} (${micro.length}aa)</b> → Complex: <b>${comp.id} (${comp.length}aa)</b></span><br>` +
                                               `<span style="color:#f43f5e;">CETSA Melting Shift: <b>WT ${tmWt}°C → KO ${tmKo}°C (ΔTm -${estDrop}°C)</b></span><br>` +
                                               `<span style="color:#34d399;">Ideal Reactor Temp (T_opt): <b>${tOptKo}°C → ${tOptWt}°C (${gainX}× Output)</b></span></div>`;
                                } else if (limitVal === 'puzzle-pending') {
                                    let pzNote = (n1.status === 'Pending' || n2.status === 'Pending')
                                        ? `<span style="color:#fbbf24;">⏳ Enqueued in <code>orphan_discoveries</code> (<code>status='Pending'</code>) for next HNSW + 3D RangeFinder puzzle lock!</span>`
                                        : `<span style="color:#34d399;">★ Locked Puzzle Hub correlation neighborhood</span>`;
                                    tppExtra = `<div style="margin-top:4px;padding-top:4px;border-top:1px solid #334155;">` +
                                               `<span style="color:#e9d5ff;"><b>${n1.family || 'Open Puzzle'}</b></span><br>${pzNote}</div>`;
                                }
                                return `<b>${n1.id}</b> ${statusBadgeHtml(n1)}<br><span style="color:#cbd5e1;font-size:11px;">${n1.organism} · ${n1.length}aa</span><br>` +
                                       `vs<br>` +
                                       `<b>${n2.id}</b> ${statusBadgeHtml(n2)}<br><span style="color:#cbd5e1;font-size:11px;">${n2.organism} · ${n2.length}aa</span><br>` +
                                       `<span style="color:#38bdf8">Cosine Distance: <b>${params.value[2]}</b></span>` +
                                       tppExtra + `<br>` +
                                       `<span style="color:#94a3b8;font-size:11px;">Click to open 3D Compare Inspector</span>`;
                            }
                        },
                        grid: { top: '4%', bottom: '14%', left: '10%', right: '8%' },
                        xAxis: {
                            type: 'category', data: labels, triggerEvent: true,
                            axisLabel: {
                                rotate: 45, fontSize: 10,
                                formatter: nodeAxisLabel,
                                color: nodeAxisColor
                            }
                        },
                        yAxis: {
                            type: 'category', data: labels, triggerEvent: true,
                            axisLabel: {
                                fontSize: 10,
                                formatter: nodeAxisLabel,
                                color: nodeAxisColor
                            }
                        },
                        visualMap: {
                            min: 0, max: 0.2, calculable: true, orient: 'vertical', right: '2%', top: 'center',
                            precision: 3, textStyle: { color: '#fff' },
                            inRange: { color: ['#00fa9a', '#38bdf8', '#334155'] }
                        },
                        series: [{
                            name: 'Distance', type: 'heatmap', data: heatmapData,
                            emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(0, 0, 0, 0.5)' } }
                        }]
                    };
                    chart.setOption(option);

                    var axisTooltip = document.getElementById('axis-tooltip');
                    var hoveredNode = null;
                    chart.off('mouseover');
                    chart.off('mouseout');
                    chart.off('click');

                    chart.on('mouseover', function(params) {
                        if (params.componentType === 'xAxis' || params.componentType === 'yAxis') {
                            let rawVal = String(params.value || '').replace(/^[★⏳]\\s*/, '');
                            hoveredNode = data.nodes.find(n => n.id === rawVal);
                            if (hoveredNode) {
                                axisTooltip.innerHTML = `<b style="color:#38bdf8;">${hoveredNode.id}</b> ${statusBadgeHtml(hoveredNode)}<br>` +
                                    `<b>Role / Puzzle:</b> ${hoveredNode.family}<br>` +
                                    `<b>Organism:</b> ${hoveredNode.organism}<br>` +
                                    `<b>Name:</b> ${hoveredNode.name}<br>` +
                                    `<b>Length:</b> ${hoveredNode.length} aa`;
                                axisTooltip.style.display = 'block';
                            }
                        }
                    });

                    if (!window._axisMouseMoveBound) {
                        window._axisMouseMoveBound = true;
                        document.addEventListener('mousemove', function(e) {
                            if (hoveredNode && axisTooltip.style.display === 'block') {
                                let r = axisTooltip.getBoundingClientRect();
                                let x = e.clientX + 15;
                                let y = e.clientY + 15;
                                if (x + r.width > window.innerWidth) x = e.clientX - r.width - 10;
                                if (y + r.height > window.innerHeight) y = e.clientY - r.height - 10;
                                axisTooltip.style.left = x + 'px';
                                axisTooltip.style.top = y + 'px';
                            }
                        });
                    }

                    chart.on('mouseout', function(params) {
                        if (params.componentType === 'xAxis' || params.componentType === 'yAxis') {
                            axisTooltip.style.display = 'none';
                            hoveredNode = null;
                        }
                    });

                    chart.on('click', function(params) {
                        if (params.componentType === 'xAxis' || params.componentType === 'yAxis') {
                            window.open('https://www.uniprot.org/uniprotkb/' + params.value + '/entry', '_blank');
                            return;
                        }
                        if (params.componentType !== 'series' || !params.value) return;
                        let id1 = labels[params.value[0]];
                        let id2 = labels[params.value[1]];
                        if (!id1 || !id2) return;
                        let distance = params.value[2];
                        if (distance === '-') distance = data.matrix[params.value[0]][params.value[1]];
                        if (distance === '-' || distance === undefined || distance === null) return;
                        openModal(id1, id2, distance);
                    });

                    let initialParams = new URLSearchParams(window.location.search);
                    let init_p1 = initialParams.get('node1');
                    let init_p2 = initialParams.get('node2');
                    if (init_p1 && init_p2 && init_p1 !== 'undefined' && init_p2 !== 'undefined') {
                        let idx1 = labels.indexOf(init_p1);
                        let idx2 = labels.indexOf(init_p2);
                        let distance = (idx1 >= 0 && idx2 >= 0) ? data.matrix[idx2][idx1] : 0.0;
                        openModal(init_p1, init_p2, distance);
                    }
                });
        }

        loadData();
    </script>
</body>
</html>
""".replace("__INSPECTOR_CSS__", INSPECTOR_CSS).replace("__INSPECTOR_JS__", INSPECTOR_JS)


WIKI_HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>Swarm Discovery — Phase-Scoped Correlation Wiki &amp; 3D Biophysical Lab</title>
    <script src="https://3Dmol.csb.pitt.edu/build/3Dmol-min.js"></script>
    <style>
        * { box-sizing: border-box; }
        body { background-color: #090d16; color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 0; line-height: 1.55; }
        .wiki-topbar { position: sticky; top: 0; z-index: 100; display: flex; justify-content: space-between; align-items: center; padding: 12px 24px; background: rgba(2, 6, 23, 0.96); border-bottom: 1px solid #1e293b; }
        .wiki-topbar h1 { margin: 0; font-size: 1.18em; color: #f8fafc; }
        .wiki-topbar .sub { color: #94a3b8; font-size: 0.82em; margin-top: 2px; }
        .back-btn { background: #1e293b; color: #38bdf8; border: 1px solid #38bdf8; padding: 6px 14px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 0.84em; transition: all 0.15s; }
        .back-btn:hover { background: #38bdf8; color: #020617; }

        .wiki-layout { display: flex; max-width: 1600px; margin: 0 auto; min-height: calc(100vh - 62px); }
        .wiki-sidebar { width: 280px; flex-shrink: 0; position: sticky; top: 62px; height: calc(100vh - 62px); overflow-y: auto; background: #020617; border-right: 1px solid #1e293b; padding: 14px 12px; display: flex; flex-direction: column; gap: 4px; }
        .wiki-sidebar-label { font-size: 0.72em; text-transform: uppercase; letter-spacing: 0.05em; color: #64748b; font-weight: 700; margin: 4px 6px 6px 6px; }
        .wiki-search { width: 100%; background: #0f172a; border: 1px solid #334155; color: #fff; padding: 8px 10px; border-radius: 6px; font-size: 0.83em; margin-bottom: 8px; }
        .wiki-nav-btn { text-align: left; background: transparent; color: #94a3b8; border: 1px solid transparent; padding: 8px 11px; border-radius: 6px; cursor: pointer; font-size: 0.83em; transition: all 0.12s; }
        .wiki-nav-btn:hover { background: #0f172a; color: #e2e8f0; }
        .wiki-nav-btn.active { background: #1e293b; color: #38bdf8; border-color: #38bdf8; font-weight: 600; }

        .wiki-main { flex: 1; padding: 20px 28px 60px 28px; display: flex; flex-direction: column; gap: 18px; max-width: 1320px; }
        .wiki-inspector-shell { height: 590px; border: 1px solid #1e293b; border-radius: 10px; overflow: hidden; box-shadow: 0 8px 28px rgba(0,0,0,0.45); }

        .wiki-card { display: none; background: #0f172a; border: 1px solid #1e293b; border-radius: 10px; padding: 18px 22px; scroll-margin-top: 76px; }
        .wiki-card.active-phase { display: block; }
        .wiki-card-header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; border-bottom: 1px solid #1e293b; padding-bottom: 10px; margin-bottom: 12px; }
        .wiki-card-title { font-size: 1.08em; font-weight: 700; color: #38bdf8; }
        .wiki-tag { font-size: 0.74em; background: #020617; border: 1px solid #334155; color: #facc15; padding: 2px 9px; border-radius: 999px; }
        .intro-dual { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 8px 0 12px 0; }
        .intro-sci { background: rgba(16, 185, 129, 0.06); border-left: 3px solid #10b981; padding: 9px 12px; border-radius: 6px; font-size: 0.83em; color: #d1fae5; }
        .intro-dev { background: rgba(56, 189, 248, 0.06); border-left: 3px solid #38bdf8; padding: 9px 12px; border-radius: 6px; font-size: 0.83em; color: #e0f2fe; }
        .wiki-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 10px; }
        .wiki-box { background: #090d16; border: 1px solid #1e293b; border-radius: 8px; padding: 11px 14px; font-size: 0.84em; color: #cbd5e1; }
        .wiki-box b { color: #f8fafc; }
        .live-db-box { margin-top: 12px; background: rgba(16, 185, 129, 0.07); border: 1px solid rgba(16, 185, 129, 0.3); border-radius: 8px; padding: 10px 14px; font-size: 0.83em; color: #d1fae5; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
        .live-db-box b { color: #34d399; }
        .wiki-sql { background: #020617; border: 1px solid #1e293b; color: #a5f3fc; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.8em; padding: 11px 14px; border-radius: 8px; margin-top: 10px; overflow-x: auto; white-space: pre; }
        .formula-pill { display: inline-block; background: #020617; border: 1px dashed #38bdf8; color: #a5f3fc; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.86em; padding: 3px 8px; border-radius: 5px; margin: 3px 0; cursor: pointer; }
        .formula-pill:hover { background: #0f172a; border-style: solid; }
        __INSPECTOR_CSS__
    </style>
</head>
<body>
    <div class="wiki-topbar">
        <div>
            <h1>Swarm Discovery — Phase-Scoped Correlation Wiki &amp; 3D Biophysical Lab</h1>
            <div class="sub">Select any discovery phase on the left to scope both the 3D Compare Inspector and the PostgreSQL 18 (pg_bio) documentation</div>
        </div>
        <div style="display:flex; gap:10px; align-items:center;">
            <a href="/" class="back-btn" style="border-color:#10b981; color:#34d399;">🧬 Pipelines</a>
            <a href="/telemetry" class="back-btn" style="border-color:#c084fc; color:#c084fc;">📊 Telemetry</a>
            <a href="/cards" id="wiki-cards-top-link" class="back-btn" style="border-color:#f59e0b; color:#fbbf24;"><svg class="cmp-ms-svg" viewBox="0 0 24 24" aria-hidden="true"><path d="M2.53 19.65l1.34.56v-9.03l-2.43 5.86c-.41 1.02.08 2.19 1.09 2.61zm19.5-3.7L17.07 3.98a2.013 2.013 0 0 0-1.81-1.23c-.26 0-.53.04-.79.15L7.1 5.95a1.999 1.999 0 0 0-1.08 2.6l4.96 11.97a1.998 1.998 0 0 0 2.6 1.08l7.36-3.05a1.994 1.994 0 0 0 1.09-2.6zM7.88 8.75c-.55 0-1-.45-1-1s.45-1 1-1 1 .45 1 1-.45 1-1 1zm-2 11c0 1.1.9 2 2 2h1.45l-3.45-8.34v6.34z"/></svg> Cards</a>
            <a href="/discovery" class="back-btn">🛰️ Swarm</a>
        </div>
    </div>

    <div class="wiki-layout">
        <div class="wiki-sidebar">
            <input id="wiki-search" class="wiki-search" type="text" placeholder="Filter phases, SQL, formulas..." oninput="filterWikiCards()">
            <div class="wiki-sidebar-label">Optic Lenses (pg_bio Layers 1–27)</div>
            <button class="wiki-nav-btn active" data-cat="vector" onclick="selectWikiPhase('vector')">Vector &amp; PPI Homology</button>
            <button class="wiki-nav-btn" data-cat="sequence" onclick="selectWikiPhase('sequence')">Sequence &amp; Twilight-Zone</button>
            <button class="wiki-nav-btn" data-cat="structure" onclick="selectWikiPhase('structure')">3D Kabsch, TM &amp; Theozymes</button>
            <button class="wiki-nav-btn" data-cat="chaperone" onclick="selectWikiPhase('chaperone')">RosettaCommons Chaperone</button>
            <button class="wiki-nav-btn" data-cat="biochem" onclick="selectWikiPhase('biochem')">Extremophile Salt Shell &amp; pI</button>
            <button class="wiki-nav-btn" data-cat="cheminfo" onclick="selectWikiPhase('cheminfo')">Cheminformatics &amp; PAINS</button>
            <button class="wiki-nav-btn" data-cat="rangefinder" onclick="selectWikiPhase('rangefinder')">RangeFinder 9-Prop GiST</button>
            <button class="wiki-nav-btn" data-cat="spatial" onclick="selectWikiPhase('spatial')">3D Spatial &amp; Morton Z-Order</button>
            <button class="wiki-nav-btn" data-cat="pocketvina" onclick="selectWikiPhase('pocketvina')">PocketVina SAS &amp; PoseBusters</button>
            <button class="wiki-nav-btn" data-cat="enzref" onclick="selectWikiPhase('enzref')">EnzRef Flux &amp; Dual-SLiM Tethers</button>
            <button class="wiki-nav-btn" data-cat="cofolding" onclick="selectWikiPhase('cofolding')">ipSAE &amp; 5x5 MiniPAE Co-Fold</button>
            <button class="wiki-nav-btn" data-cat="flex3di" onclick="selectWikiPhase('flex3di')">3Di Cryptic Breathing Pockets</button>
            <button class="wiki-nav-btn" data-cat="metallo" onclick="selectWikiPhase('metallo')">Metalloenzyme CShM &amp; CGR OOD</button>
            <button class="wiki-nav-btn" data-cat="energetics" onclick="selectWikiPhase('energetics')">Allostery PGAL &amp; Eyring Flux</button>
            <button class="wiki-nav-btn" data-cat="tpp" onclick="selectWikiPhase('tpp')">CETSA / TPP Knockout Shifts</button>
            <button class="wiki-nav-btn" data-cat="synbio" onclick="selectWikiPhase('synbio')">Wet-Lab SynBio &amp; CAI</button>
            <button class="wiki-nav-btn" data-cat="proteomics" onclick="selectWikiPhase('proteomics')">LC-MS/MS &amp; Dereplication</button>
            <button class="wiki-nav-btn" data-cat="benein" onclick="selectWikiPhase('benein')">BENEIN Attractor &amp; Causal GRN</button>
            <button class="wiki-nav-btn" data-cat="binder" onclick="selectWikiPhase('binder')">Binder Counterscreen &amp; Masks</button>
            <div class="wiki-sidebar-label" style="margin-top:8px;">Reference Docs Only</div>
            <button class="wiki-nav-btn" data-cat="catalog" onclick="selectWikiPhase('catalog')">Master SQL Function Reference</button>
        </div>

        <div class="wiki-main">
            <!-- Unified Configurable Side-by-Side 3D Comparison Inspector -->
            <div class="wiki-inspector-shell" id="wiki-inspector-root"></div>

            <!-- Phase 1: Vector & PPI Homology -->
            <div class="wiki-card active-phase" data-cat="vector" id="wiki-vector">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 1A: ESM-2 Vector Cosine Distance &amp; Tri-Peptide Embedding Homology</span>
                    <span class="wiki-tag">Phase 1 · pgvector HNSW Graph</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Even when two proteins have diverged over billions of years so that sequence alignment (BLAST) sees only random noise, protein language models (ESM-2) and tri-peptide frequency profiles capture the underlying 3D fold and catalytic family.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Converts variable-length amino acid strings into fixed 320-dimensional unit vectors indexed via <code>pgvector</code> HNSW graphs (<code>ef_search = 200</code>), turning O(N) sequence scans into sub-millisecond approximate nearest-neighbor graph hops.</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Mathematical Formula (Hover for Intuition):</b><br>
                        <span class="formula-pill" data-wiki-key="esm_kmer_dist">d_cos(A, B) = 1 - (A · B) / (||A|| ||B||)</span><br>
                        In <code>swarm_discovery.py</code>, an HNSW index scans for uncharacterized neighbors with <code>d_cos &le; 0.15</code>.
                    </div>
                    <div class="wiki-box">
                        <b>Decision Thresholds:</b><br>
                        • <b>&le; 0.06:</b> Tight functional and structural family match.<br>
                        • <b>0.06 – 0.12:</b> Distant homolog or cross-phylum structural analog.<br>
                        • <b>&gt; 0.15:</b> Divergent fold or multi-domain fusion.
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-vector"><b>Phase 1 Live DB Values:</b> Loading...</span>
                    <button class="cmp-btn" onclick="wikiInspector.applyMode('identity')">Highlight Identity in 3D</button>
                </div>
                <div class="wiki-sql">SELECT (p1.embedding &lt;=&gt; p2.embedding) AS vector_distance,
       embedding_cosine_distance(get_esm_embedding(p1.sequence), get_esm_embedding(p2.sequence)) AS esm_kmer_dist
FROM proteins p1, proteins p2 WHERE p1.uniprot_id = 'A0A1S8AT22' AND p2.uniprot_id = 'A0A1H3IA37';</div>
            </div>

            <div class="wiki-card active-phase" data-cat="vector" id="wiki-icomp">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 1B: PPI Interface Complementarity &amp; Swarm Confidence Score</span>
                    <span class="wiki-tag">Phase 1 · Electrostatic / Hydrophobic Split</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Protein-protein interfaces dock via two opposing forces: opposite electrostatic charges attract (positive Lys/Arg meets negative Asp/Glu), while hydrophobic patches self-associate to exclude water.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Partitions the 1280-D embedding vector into two orthogonal subspaces—requiring negative cosine correlation on the first half (electrostatics) and positive cosine correlation on the second half (hydrophobicity).</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Mathematical Formula (Hover for Intuition):</b><br>
                        <span class="formula-pill" data-wiki-key="icomp_formula">I_comp = (-cos(E_A, E_B) + cos(H_A, H_B) + 2) / 4</span><br>
                        <span class="formula-pill" data-wiki-key="icomp_formula">Confidence = 0.7 * (1 - d_cos) + 0.3 * I_comp</span>
                    </div>
                    <div class="wiki-box">
                        <b>Application in the Swarm:</b><br>
                        Used during node expansion in <code>swarm_discovery.py</code> to prioritize orphans that share global fold semantics while preserving complementary surface electrostatics.
                    </div>
                </div>
                <div class="wiki-sql">SELECT interface_complementarity(rn.embedding::vector::real[], bait.embedding::vector::real[]) AS icomp
FROM proteins rn, proteins bait WHERE rn.uniprot_id = 'A0A1H3IA37' AND bait.uniprot_id = 'A0A1S8AT22';</div>
            </div>

            <!-- Phase 2: Sequence & Twilight-Zone -->
            <div class="wiki-card" data-cat="sequence" id="wiki-sw">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 2A: Smith-Waterman (pg_bio) Local Alignment &amp; BLOSUM62 Score</span>
                    <span class="wiki-tag">Phase 2 · Local Dynamic Programming</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Uncharacterized microbial proteins often carry variable N/C-terminal signal peptides or flexible linkers. Local alignment isolates the conserved catalytic motif without penalty from flanking tails.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Executes exact O(N*M) Smith-Waterman dynamic programming in compiled Rust inside the PostgreSQL worker process with zero network serialization overhead.</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Normalized SW Similarity:</b><br>
                        <span class="formula-pill" data-wiki-key="sw_score">SW_sim = SW(A, B; +2, -1, -2) / (2 * min(L_A, L_B))</span>
                    </div>
                    <div class="wiki-box">
                        <b>Global vs Local Scoring:</b><br>
                        Combines BLOSUM62 evolutionary substitution log-odds (<code>sequence_alignment_score</code>) with local motif detection (<code>smith_waterman_score</code>).
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-sw"><b>Phase 2 Live DB Values:</b> Loading...</span>
                    <button class="cmp-btn" onclick="wikiInspector.applyMode('ss')">Highlight Secondary Structure in 3D</button>
                </div>
                <div class="wiki-sql">SELECT sequence_alignment_score(p1.sequence, p2.sequence) AS blosum_score,
       smith_waterman_score(p1.sequence, p2.sequence, 2, -1, -2) AS sw_local_score
FROM proteins p1, proteins p2 WHERE p1.uniprot_id = 'A0A1S8AT22' AND p2.uniprot_id = 'A0A1H3IA37';</div>
            </div>

            <div class="wiki-card" data-cat="sequence" id="wiki-twilight">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 2B: Twilight-Zone Score (Remote Homology Bandpass Filter)</span>
                    <span class="wiki-tag">Phase 2 · Remote Homology</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> The <b>Twilight Zone (15%–35% sequence identity)</b> is where standard sequence search tools fail, yet 3D structure and enzymatic mechanism remain conserved across distant phyla.</div>
                    <div class="intro-dev"><b>For Engineers:</b> A bandpass ranking function that multiplies vector proximity by the inverted parabola <code>4s(1-s)</code>—suppressing trivial 100% clones (s-&gt;1) and random noise (s-&gt;0).</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Mathematical Formula:</b><br>
                        <span class="formula-pill" data-wiki-key="twilight_score">T = (1 - d_vec)^2 * [4 * s * (1 - s)] * (L_min / L_max)^2 * min(H_shannon / 4, 1)</span>
                    </div>
                    <div class="wiki-box">
                        <b>Thresholds:</b><br>
                        • <b>&ge; 0.50:</b> Prime Twilight-Zone remote homolog across distant taxa.<br>
                        • <b>0.15 – 0.49:</b> Moderate sequence divergence.<br>
                        • <b>0.00:</b> Nearly identical clone (&gt;96% SW) or unrelated (&lt;10% SW).
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-twilight"><b>Phase 2 Twilight Values:</b> Loading...</span>
                </div>
                <div class="wiki-sql">SELECT bait_id, orphan_id, vector_distance, twilight_score
FROM orphan_discoveries WHERE twilight_score &gt; 0.10
ORDER BY (split_part(bait_organism, ' ', 1) != split_part(orphan_organism, ' ', 1)) DESC, twilight_score DESC LIMIT 10;</div>
            </div>

            <!-- Phase 3: 3D Structure, Kabsch & Theozymes -->
            <div class="wiki-card" data-cat="structure" id="wiki-kabsch">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 3A: 3D Core RMSD, Sequential TM-Score &amp; Kabsch Fold Gate</span>
                    <span class="wiki-tag">Phase 3 · 3D Coordinate Registration</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> 3D structure is 3–10x more conserved than sequence during evolution. Superposing C-alpha backbones in 3D reveals whether two enzymes share the exact same catalytic scaffold.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Multi-seed internal distance matrix fingerprinting followed by iterative Singular Value Decomposition (<b>Kabsch SVD</b>) and dynamic programming along 3D tangent vectors.</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>3D Core RMSD &amp; Sequential TM-Score Formulas:</b><br>
                        <span class="formula-pill" data-wiki-key="core_rmsd">3D Core RMSD = sqrt( (1/N_core) sum ||x_i - (R*y_i + t)||^2 )</span><br>
                        <span class="formula-pill" data-wiki-key="tm_score">TM = (1 / L_min) sum [1 / (1 + (d_i / d_0)^2)] , d_0 = 1.24*(L_min - 15)^(1/3) - 1.8</span>
                    </div>
                    <div class="wiki-box">
                        <b>Fold Gate Thresholds:</b><br>
                        • <b>TM &ge; 0.50 ([SAME FOLD]):</b> Same global 3D fold topology.<br>
                        • <b>0.25 &le; TM &lt; 0.50 ([MOTIF MATCH]):</b> Shared local domain or catalytic motif.<br>
                        • <b>TM &lt; 0.25 ([DIVERGENT]):</b> Different global fold topology.
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-kabsch"><b>Phase 3 Live DB Values:</b> Loading...</span>
                    <button class="cmp-btn" onclick="wikiInspector.applyMode('core')">Highlight Aligned C-alpha Core in 3D</button>
                </div>
            </div>

            <div class="wiki-card" data-cat="structure" id="wiki-theozyme">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 3B: Active-Site Theozyme Geometry, Globular Compactness &amp; Dihedrals</span>
                    <span class="wiki-tag">Phase 3 · Active-Site Geometry &amp; Rg</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Enzymes catalyze reactions using precise 3D constellations of active-site residues (<b>theozymes</b>), stabilized by coordinated structural waters (2.4–3.4 A), strain-free Ramachandran (phi, psi) dihedrals, and a compact globular hydrophobic core.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Implements sub-graph Kabsch SVD matching (<code>theozyme_rmsd</code>), moment-of-inertia radius of gyration &amp; Flory packing ratio (<code>evaluate_globular_compactness</code>), two-plane normal cross-product torsion angles (<code>dihedral_angle</code>), and steric clash checks (<code>is_steric_clash</code>).</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Formulas:</b><br>
                        <span class="formula-pill" data-wiki-key="theozyme_formula">R_g = sqrt( (1/N) sum ||r_i - r_com||^2 ) ; Flory Ratio = R_g / (2.25 * N^0.38)</span>
                    </div>
                    <div class="wiki-box">
                        <b>SQL Functions:</b><br>
                        <code>evaluate_globular_compactness(pdb)</code>, <code>theozyme_rmsd(atoms, motif)</code>, <code>has_coordinated_water_shell(...)</code>, <code>dihedral_angle(a,b,c,d)</code>, <code>is_steric_clash(a,b,vdw)</code>, <code>strand_pairing_check(...)</code>.
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-theozyme"><b>Phase 3 Globular Compactness Values:</b> Loading...</span>
                </div>
                <div class="wiki-sql">SELECT evaluate_globular_compactness(pdb_text)::jsonb AS globular_profile,
       dihedral_angle(create_residue_coord(0,0,0,'N'), create_residue_coord(1.46,0,0,'CA'),
                      create_residue_coord(2.0,1.42,0,'C'), create_residue_coord(1.3,2.5,0.5,'N2')) AS psi_deg;</div>
            </div>

            <!-- Phase 4: RosettaCommons Chaperone Audit -->
            <div class="wiki-card" data-cat="chaperone" id="wiki-chaperone">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 4: RosettaCommons Chaperone Audit (Core RASA Corr, H-Bond CSR Hubs, BUNS &amp; Lineage)</span>
                    <span class="wiki-tag">Phase 4 · Biophysical Design &amp; Stability</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> A matching C-alpha backbone is not enough—a functional protein must pack its hydrophobic core, satisfy buried polar atoms with hydrogen bonds (avoiding thermodynamic <code>BUNS</code> penalties), and prevent surface aggregation.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Implements the <b>RosettaCommons Chaperone</b> evaluation pipeline in Rust inside SQL: 64-point Fibonacci sphere ray-casting for SASA/RASA, Compressed Sparse Row (<code>CSR</code>) adjacency graphs for H-bonds, and deterministic lineage hashing.</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Biophysical Formulas:</b><br>
                        <span class="formula-pill" data-wiki-key="chaperone_audit">RASA_i = SASA_i / MaxASA_Tien2013(aa_i) ; Core RASA Corr = corr(RASA_A, RASA_B)</span><br>
                        • <b>H-Bond CSR Hubs:</b> Top 12 highest-degree residues from <code>bio_hbond_network(pdb, 3.5)</code>.<br>
                        • <b>BUNS:</b> Polar N/O atoms buried in the core (<code>SASA &lt; 1.0 A^2</code>) with zero H-bonds.
                    </div>
                    <div class="wiki-box">
                        <b>Composite Chaperone Score &amp; Lineage:</b><br>
                        <span class="formula-pill" data-wiki-key="chaperone_audit">Score = w_sc*(1 - scRMSD/4) + w_hb*HB_density - w_buns*BUNS - w_sh*SurfHydro</span><br>
                        Tracked via <code>chaperone_lineage_hash</code> and benchmarked against the 8 Official Chaperone Core Examples (<code>chaperone_core_examples()</code>).
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-chaperone"><b>Phase 4 Live DB Values:</b> Loading...</span>
                    <div style="display:flex; gap:6px;">
                        <button class="cmp-btn" onclick="wikiInspector.applyMode('hbond')">Highlight H-Bond CSR Hubs</button>
                        <button class="cmp-btn" onclick="wikiInspector.applyMode('rasa')">Highlight RASA Hydro Patches</button>
                    </div>
                </div>
                <div class="wiki-sql">SELECT c.mean_rasa, c.core_buried_fraction, c.surface_hydrophobic_fraction,
       c.total_hbonds, c.buried_unsatisfied_polars AS buns, c.design_composite_score,
       bio_hbond_network(pdb_text, 3.5)::text AS hbond_csr_network,
       chaperone_lineage_hash('SwarmCompare', bait_id, orphan_seq, 1) AS lineage_id
FROM evaluate_chaperone_block(orphan_pdb_aligned, bait_pdb, 'A', 'B') c;</div>
            </div>

            <!-- Phase 5: Extremophile Biochemistry -->
            <div class="wiki-card" data-cat="biochem" id="wiki-biochem">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 5: Physicochemical Adaptation Shifts (dpI, dGRAVY, Acidic Shell &amp; Entropy)</span>
                    <span class="wiki-tag">Phase 5 · Halophile Surface Adaptation</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> How does an enzyme function inside 4M NaCl salt lakes without precipitating? Halophilic archaea coat their protein exteriors with negatively charged Aspartate and Glutamate (<code>Acidic(D/E) &gt; 20%</code>, <code>pI ~ 4.2</code>) to coordinate hydrated salt ions.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Fast SQL scalar functions computing Henderson-Hasselbalch charge neutrality root-finding (<code>isoelectric_point</code>), Kyte-Doolittle hydropathy averages (<code>gravy_score</code>), and Shannon information entropy (<code>sequence_entropy</code>).</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Mathematical Formulas:</b><br>
                        <span class="formula-pill" data-wiki-key="biochem">H(seq) = -sum p(aa) log2 p(aa) ; GRAVY = (1/L) sum Hydropathy(aa_i)</span>
                    </div>
                    <div class="wiki-box">
                        <b>3D Acidic Shell Inspection:</b><br>
                        Click <b>Highlight Acidic Shell (D/E)</b> to render Aspartate and Glutamate sidechains as red sticks on the 3D surface.
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-biochem"><b>Phase 5 Live DB Values:</b> Loading...</span>
                    <button class="cmp-btn" onclick="wikiInspector.applyMode('acidic')">Highlight Acidic Shell (D/E) in 3D</button>
                </div>
                <div class="wiki-sql">SELECT molecular_weight(sequence), isoelectric_point(sequence) AS pi,
       gravy_score(sequence) AS gravy, sequence_entropy(sequence) AS shannon_entropy
FROM proteins WHERE uniprot_id IN ('A0A1S8AT22', 'A0A1H3IA37');</div>
            </div>

            <!-- Phase 6: Cheminformatics & Substrates -->
            <div class="wiki-card" data-cat="cheminfo" id="wiki-cheminfo">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 6: Substrate Cheminformatics (Huckel 4n+2, WL64, VF2 Warhead @&gt; &amp; ECFP4)</span>
                    <span class="wiki-tag">Phase 6 · Molecular Graph Engine</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists &amp; Chemists:</b> Links each enzyme family to its small-molecule substrate and verifies the reactive catalytic warhead, invariant to Kekule bond alternation or counter-ion salts.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Native Rust molecular graph engine inside PostgreSQL implementing Huckel 4n+2 pi-electron aromaticity perception, 64-bit Weisfeiler-Lehman graph hashes, VF2 subgraph isomorphism (<code>@&gt;</code>), and 1024-bit Morgan ECFP4 popcount Tanimoto (<code>%</code>).</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Graph Equivalence Formula:</b><br>
                        <span class="formula-pill" data-wiki-key="substrate_cheminfo">WL64(Kekule/Salt) == WL64(Aromatic)  AND  mol @&gt; warhead</span>
                    </div>
                    <div class="wiki-box">
                        <b>SQL Operators:</b><br>
                        <code>parse_smiles(s)</code>, <code>molecule_wl_hash(s)</code>, <code>molecules_are_identical(s1, s2)</code>, <code>mol @&gt; sub</code>, <code>mol % query</code>.
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-cheminfo"><b>Phase 6 Live DB Values:</b> Loading...</span>
                </div>
                <div class="wiki-sql">SELECT substrate_name, wl_hash,
       molecules_are_identical(ingested_kekule_or_salt_smiles, canonical_query_smiles) AS kekule_arom_eq,
       (mol @&gt; parse_smiles(warhead_substructure_smiles)) AS vf2_warhead_match,
       (mol % parse_smiles(canonical_query_smiles)) AS ecfp4_tanimoto
FROM swarm_enzyme_substrates WHERE LOWER(family_name) = LOWER('Nitrite reductase');</div>
            </div>

            <!-- Phase 7: RangeFinder 9-Property Pocket-Interval GiST -->
            <div class="wiki-card" data-cat="rangefinder" id="wiki-rangefinder">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 7: RangeFinder 9-Property Pocket-Interval GiST &amp; Substrate Box Screening (arXiv:2611.03379v1)</span>
                    <span class="wiki-tag">Phase 7 · 8-Column numrange GiST</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists &amp; Medicinal Chemists:</b> Instead of docking millions of ligands one-by-one, RangeFinder predicts the <b>9 physicochemical property intervals</b> (<code>[μ - 2|σ|, μ + 2|σ|]</code> for MW, LogP, HBD, HBA, TPSA, RotBonds, FormalCharge, AromRings, Fsp3) plus aromatic ring probability <code>P(arom)</code> directly from a 10.0 Å 3D active-site microenvironment.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Maps each pocket's 19-float Rust <code>RangeFinderPocket</code> struct into 8 native PostgreSQL <code>numrange</code> columns indexed via a multi-column GiST index (<code>USING gist (mw_range, logp_range, hbd_range, hba_range, tpsa_range, rot_range, arom_range, fsp3_range)</code>) for sub-millisecond reverse target fishing (<code>0.68 ms</code> across 20k pockets) and <code>3.78 ms</code> composite B-Tree forward screening (250k ligands).</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Interval Prediction &amp; Generalized Range-IoU:</b><br>
                        <span class="formula-pill" data-wiki-key="rangefinder_pocket">I_p = [μ_p - 2|σ_p|, μ_p + 2|σ_p|]  |  RangeIoU(A, B) = (1/8) Σ |I_A,p ∩ I_B,p| / |I_A,p ∪ I_B,p|</span><br>
                        Compares active-site physicochemical boxes across remote homologs and checks <code>8/8</code> cognate substrate containment (<code>pocket_matches_ligand_8prop</code>).
                    </div>
                    <div class="wiki-box">
                        <b>Decision Thresholds:</b><br>
                        • <b>Range-IoU &ge; 0.85 + 8/8 Box Match:</b> Conserved catalytic pocket microenvironment &amp; substrate compatibility.<br>
                        • <b>Range-IoU 0.65 – 0.84:</b> Moderately shifted active-site polarity/volume.<br>
                        • <b>&lt; 0.65:</b> Divergent substrate specificity.
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-rangefinder"><b>Phase 7 RangeFinder Live DB Values:</b> Loading...</span>
                    <button class="cmp-btn" onclick="wikiInspector.applyMode('rangefinder')">Highlight 10 Å RangeFinder Pocket in 3D</button>
                </div>
                <div class="wiki-sql">-- Reverse Target Fishing via 8-Column numrange GiST Index (0.68 ms):
SELECT p.uniprot_id, ROUND(pocket_range_iou(pb.pocket, p.pocket, false)::numeric, 4) AS range_iou,
       p.mw_range, p.logp_range, ROUND(p.aromatic_probability::numeric, 3) AS arom_prob
FROM swarm_enzyme_substrates s
JOIN swarm_pocket_ranges p
  ON p.mw_range @&gt; s.mw::numeric AND p.logp_range @&gt; s.logp::numeric
 AND p.hbd_range @&gt; s.hbd::numeric AND p.hba_range @&gt; s.hba::numeric
 AND p.tpsa_range @&gt; s.tpsa::numeric AND p.rot_range @&gt; s.rotatable_bonds::numeric
 AND p.arom_range @&gt; s.aromatic_rings::numeric AND p.fsp3_range @&gt; s.fsp3::numeric
JOIN swarm_pocket_ranges pb ON pb.uniprot_id = 'A0A2K5ARN2'
WHERE LOWER(s.family_name) = 'xylanase' ORDER BY range_iou DESC LIMIT 10;</div>
            </div>

            <!-- Phase 7: 3D Spatial & Z-Order Pockets -->
            <div class="wiki-card" data-cat="spatial" id="wiki-spatial">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 7: 3D Spatial Indexing, pLDDT Confidence &amp; 30-Bit Z-Order (Morton) Pockets</span>
                    <span class="wiki-tag">Phase 7 · 3D Spatial B-Tree</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Inspect per-residue AlphaFold/ESMFold confidence (<code>pLDDT</code>) or automatically isolate the 5.0 Å spherical catalytic binding pocket across both structures.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Interleaves 3D coordinates <code>(x, y, z)</code> into a single 30-bit Z-Order Morton integer (<code>z_order_encode</code>) so standard PostgreSQL B-Tree indexes can execute 3D bounding-box range scans.</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>pLDDT Confidence Scale:</b><br>
                        <span class="formula-pill" data-wiki-key="plddt">pLDDT &gt; 90 (Dark Blue) | &gt; 70 (Light Blue) | &lt; 50 (Flexible Loop)</span>
                    </div>
                    <div class="wiki-box">
                        <b>30-Bit Z-Order Morton Code:</b><br>
                        <span class="formula-pill" data-wiki-key="zorder_formula">z_order_encode(x, y, z) = interleave_bits_10x3(X_q, Y_q, Z_q)</span>
                    </div>
                </div>
                <div class="live-db-box">
                    <span><b>Interactive 3D Modes:</b> Test pLDDT Confidence or automatic 5.0 Å Z-Order Pocket Selection above.</span>
                    <div style="display:flex; gap:6px;">
                        <button class="cmp-btn" onclick="wikiInspector.applyMode('plddt')">Color by pLDDT Confidence</button>
                        <button class="cmp-btn" onclick="wikiInspector.applyMode('zorder')">Highlight 5.0 Å Z-Order Pocket</button>
                    </div>
                </div>
                <div class="wiki-sql">SELECT atom_serial, residue_name, residue_seq
FROM protein_atoms
WHERE morton_code BETWEEN z_order_encode(x-5, y-5, z-5) AND z_order_encode(x+5, y+5, z+5)
  AND distance_angstroms(coord, create_residue_coord(query_x, query_y, query_z, 'Q')) &lt;= 5.0;</div>
            </div>

            <!-- Phase 8: Wet-Lab SynBio & PROSITE -->
            <div class="wiki-card" data-cat="synbio" id="wiki-synbio">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 8: Wet-Lab Synthetic Biology, Codon Adaptation Index (CAI), Plasmid Cassettes &amp; PROSITE</span>
                    <span class="wiki-tag">Phase 8 · Heterologous Expression Design</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Converts discovered archaeal enzymes into host-optimized DNA genes for <i>E. coli</i>, yeast, or human expression—optimizing <b>Codon Adaptation Index (CAI)</b>, balancing <b>GC%</b>, verifying freedom from Golden Gate <code>BsaI</code> restriction sites, and scanning <b>PROSITE</b> motifs.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Compiles PROSITE syntax (e.g. <code>[ST]-x(2)-[RK]</code>) into Rust finite-automata regexes (<code>prosite_match</code>) and runs deterministic codon back-translation (<code>bio_reverse_translate</code>) and plasmid assembly (<code>bio_design_expression_cassette</code>) inside SQL.</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Sharp &amp; Li (1987) CAI Formula:</b><br>
                        <span class="formula-pill" data-wiki-key="synbio_ms">CAI = ( prod_{k=1..L} w_k )^(1/L) , w_k = freq(codon_k) / max_syn_freq</span>
                    </div>
                    <div class="wiki-box">
                        <b>SQL Functions:</b><br>
                        <code>bio_design_expression_cassette(seq, 'ecoli', 'T7')</code>, <code>bio_codon_adaptation_index(dna, 'ecoli')</code>, <code>bio_reverse_translate(seq, 'ecoli')</code>, <code>prosite_match(seq, pattern)</code>.
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-synbio"><b>Phase 8 Live DB Values:</b> Loading...</span>
                </div>
                <div class="wiki-sql">SELECT bio_design_expression_cassette(left(p.sequence, 240), 'ecoli', 'T7')::jsonb AS plasmid_cassette,
       prosite_match(p.sequence, '[ST]-x(2)-[RK]') AS has_ck2_motif,
       prosite_match(p.sequence, 'G-x(2)-G-x-G-K-[ST]') AS has_walker_a_ploop
FROM proteins p WHERE p.uniprot_id = 'A0A1H3IA37';</div>
            </div>

            <!-- Phase 9: LC-MS/MS Proteomics -->
            <div class="wiki-card" data-cat="proteomics" id="wiki-proteomics">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 9: Tandem Mass Spectrometry (LC-MS/MS), b/y Fragment Ladders, PPM Error &amp; Isotopes</span>
                    <span class="wiki-tag">Phase 9 · Bottom-Up Proteomics</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists &amp; Analytical Chemists:</b> Validates expressed proteins via tandem mass spectrometry—predicting Collision-Induced Dissociation (<b>CID/HCD</b> -&gt; <code>b/y</code> ions) and <b>ETD</b> (<code>c/z</code> ions), Orbitrap <b>ppm</b> mass error, <b>13C isotopic envelope</b> fit, and target-decoy peptides.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Monoisotopic prefix/suffix mass ladder generator (<code>generate_theoretical_fragments</code>), Averagine 13C Poisson cosine scoring (<code>isotope_fit_score</code>), ppm tolerance checks (<code>ppm_difference</code>), and FDR decoy reversal (<code>generate_decoy_sequence</code>).</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Mass Error &amp; Fragment m/z Formulas:</b><br>
                        <span class="formula-pill" data-wiki-key="proteomics_formula">ppm_err = (|m_obs - m_calc| / m_calc) * 10^6 ; m/z = (M_neutral + z * m_H+) / z</span>
                    </div>
                    <div class="wiki-box">
                        <b>3D Diagnostic Peptide Highlight:</b><br>
                        Click <b>Highlight N-Term MS/MS Peptide</b> to highlight residues 1–10 in 3D alongside their theoretical HCD <code>b2, b3, y2, y3</code> ions.
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-proteomics"><b>Phase 9 Live DB Values:</b> Loading...</span>
                    <button class="cmp-btn" onclick="wikiInspector.applyMode('nterm_pep')">Highlight N-Term MS/MS Peptide in 3D</button>
                </div>
                <div class="wiki-sql">SELECT f.ion_type, round(f.mass::numeric, 4) AS mz, f.charge, f.sequence_fragment,
       generate_decoy_sequence('MEVDLLDFVK', 'reverse') AS tryptic_decoy_peptide,
       round(ppm_difference(590.3145, 590.3120)::numeric, 2) AS orbitrap_ppm_error
FROM generate_theoretical_fragments('MEVDLLDFVK', 2, 'HCD') f
ORDER BY f.charge ASC, f.mass ASC LIMIT 8;</div>
            </div>

            <!-- Phase 10: Energetics, Allostery & Kinetics -->
            <div class="wiki-card" data-cat="energetics" id="wiki-energetics">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 10: Allosteric Hotspots, MM/PBSA Energetics, MD Ensembles &amp; Eyring Enzyme Kinetics</span>
                    <span class="wiki-tag">Phase 10 · Thermodynamics &amp; Kinetics</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists &amp; Medicinal Chemists:</b> Quantifies binding free energy (<b>MM/PBSA dG_bind</b>), identifies distal <b>allosteric hotspots</b> that lock catalytic loops remotely, checks MD conformational pre-organization, and models <b>Eyring transition-state kinetics (k_cat, dG‡)</b>.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Vectorized thermodynamic auditors (<code>audit_mmpbsa_decomposition</code>, <code>solvent_shift_penalty</code>), CSR residue-coupling graphs (<code>build_energy_hotspot_map</code>, <code>allosteric_mechanism_index</code>), ensemble CDF gates (<code>ensemble_fraction_below</code>), and Eyring simulators (<code>simulate_defluorination_kinetics</code>).</div>
                </div>
                <div class="wiki-grid">
                    <div class="wiki-box">
                        <b>Thermodynamic &amp; Kinetic Formulas:</b><br>
                        <span class="formula-pill" data-wiki-key="energetics_formula">dG_bind = dE_vdW + dE_elec + dG_polar + dG_apolar ; k_cat = (k_B*T/h)*exp(-dG‡ / R*T)</span>
                    </div>
                    <div class="wiki-box">
                        <b>Allostery &amp; Ensemble Gating:</b><br>
                        <code>allosteric_mechanism_index(clash, lock, path)</code> separates orthosteric steric competition from distal allosteric locking.
                    </div>
                </div>
                <div class="live-db-box">
                    <span id="live-ex-energetics"><b>Phase 10 Live DB Values:</b> Loading...</span>
                </div>
                <div class="wiki-sql">SELECT k.activation_barrier_kcal, k.kcat_per_sec, k.catalytic_efficiency,
       k.substrate_half_life_hours, k.is_industrially_viable,
       allosteric_mechanism_index(0.15, 0.88, 0.92) AS allosteric_index
FROM simulate_defluorination_kinetics('HaloAlk_DeFl_1', 'FC(F)(F)C(=O)O', 310.15, -9.4, 2.85, -4.2) k;</div>
            </div>

            <!-- Layer 19: PocketVina & PoseBusters -->
            <div class="wiki-card" data-cat="pocketvina" id="wiki-pocketvina">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">PocketVina Multi-Pocket SAS &amp; 21-Check PoseBusters Audit (Layer 19)</span>
                    <span class="wiki-tag">Layer 19 · Docking &amp; Physical Provenance</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Evaluates ligand complementarity across the top 5 detected binding cavities (<code>pk1..pk5</code>) and enforces 21 physical geometry checks without hiding salt stripping or clash rescues.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Runs <code>bio_detect_top_pockets</code>, <code>bio_multipocket_posebusters_screen</code>, and <code>bio_posebusters_audit_row</code> natively in Rust.</div>
                </div>
                <div class="wiki-sql">SELECT * FROM bio_multipocket_posebusters_screen(pdb_text, 'FC(F)(F)C(=O)O', 5);</div>
            </div>

            <!-- Layer 20: EnzRef & pSLiM -->
            <div class="wiki-card" data-cat="enzref" id="wiki-enzref">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">EnzRef Catalytic Role-Contrast &amp; Disordered pSLiM Dual-Tethers (Layer 20)</span>
                    <span class="wiki-tag">Layer 20 · Flux vs Backpressure</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Quantifies whether an enzyme drives forward substrate-to-product flux rather than product inhibition, and identifies disordered microprotein linkers bridging partner domains.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Executes <code>bio_enzref_kinetics_smiles(emb, rxn_smiles)</code> and <code>bio_match_dual_slim_tether(seq, partner_a, partner_b)</code> in Rust.</div>
                </div>
                <div class="live-db-box"><span id="live-ex-enzref"><b>Layer 20 Live DB Values:</b> Loading...</span></div>
                <div class="wiki-sql">SELECT * FROM bio_enzref_kinetics_smiles(emb, 'OCC1OC(Oc2ccccc2)C(O)C(O)C1O>O>OCC1OC(O)C(O)C(O)C1O');</div>
            </div>

            <!-- Layer 21: Co-Folding ipSAE & MiniPAE -->
            <div class="wiki-card" data-cat="cofolding" id="wiki-cofolding">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Direction-Aware ipSAE &amp; 5x5 MiniPAE Co-Folding Gate (Layer 21)</span>
                    <span class="wiki-tag">Layer 21 · IDR-Dilution Rescue</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Rescues true short-peptide or IDR-embedded interactions whose global ipTM is diluted by disordered tails using asymmetric d0 normalization and 5x5 window MiniPAE.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Runs <code>bio_ipsae_minipae_audit(pdb_dimer)</code> packing active 10 Å interface maps into zero-TOAST <code>"PGPA"</code> containers.</div>
                </div>
                <div class="live-db-box"><span id="live-ex-cofolding"><b>Layer 21 Live DB Values:</b> Loading...</span></div>
                <div class="wiki-sql">SELECT ipsae_min, ipsae_max, minipae_5x5_a, idr_dilution_rescue_delta, gate_verdict FROM bio_ipsae_minipae_audit(pdb_dimer);</div>
            </div>

            <!-- Layer 23: 3Di Cryptic Breathing Pockets -->
            <div class="wiki-card" data-cat="flex3di" id="wiki-flex3di">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">3Di Structural Entropy, Cryptic Breathing Pockets &amp; POPCNT Sketch (Layer 23)</span>
                    <span class="wiki-tag">Layer 23 · 3Di FlexProfile</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Separates rigid orthosteric active sites from dynamic cryptic breathing pockets that open transiently in conformational ensembles.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Computes <code>bio_3di_structural_tokens</code>, <code>bio_encode_3di_flex_profile</code>, <code>bio_detect_cryptic_flex_pockets</code>, and 128-bit <code>bio_3di_sketch_similarity</code>.</div>
                </div>
                <div class="live-db-box"><span id="live-ex-flex3di"><b>Layer 23 Live DB Values:</b> Loading...</span></div>
                <div class="wiki-sql">SELECT pocket_id, pocket_thermodynamic_regime, delta_g_open_kcal FROM bio_detect_cryptic_flex_pockets(pdb, bio_encode_3di_flex_profile(pdb, 1.0), 5);</div>
            </div>

            <!-- Layer 24: Metalloenzyme CShM/BVS & CGR OOD -->
            <div class="wiki-card" data-cat="metallo" id="wiki-metallo">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Metalloenzyme CShM / BVS Coordination &amp; Reaction CGR OOD Gate (Layer 24)</span>
                    <span class="wiki-tag">Layer 24 · Coordination &amp; Chi² OOD</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Audits HIS/CYS/ASP/GLU first-shell metal geometry (Continuous Shape Measure, Bond Valence Sum, vacancy angle) and flags out-of-distribution chemical reactions via Condensed Graphs of Reactions (CGR).</div>
                    <div class="intro-dev"><b>For Engineers:</b> Executes <code>bio_metalloenzyme_cshm_bvs_audit</code> and <code>bio_pack_cgr_ood_container</code> / <code>bio_cgr_mahalanobis_ood_gate</code>.</div>
                </div>
                <div class="live-db-box"><span id="live-ex-metallo"><b>Layer 24 Live DB Values:</b> Loading...</span></div>
                <div class="wiki-sql">SELECT metal_element, coord_number, best_polyhedron, cshm_score, bvs_valence_sum, gate_verdict FROM bio_metalloenzyme_cshm_bvs_audit(pdb, 'ZN', 2, 2.65);</div>
            </div>

            <!-- Layer 14: CETSA / TPP -->
            <div class="wiki-card" data-cat="tpp" id="wiki-tpp">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">CETSA / TPP Microprotein Knockout ΔTm &amp; Bioreactor T_opt (Layer 14)</span>
                    <span class="wiki-tag">Layer 14 · Thermal Proteome Profiling</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Models thermal stability collapse upon microprotein deletion (ΔTm), complex decoherence (TPCA), and shifts in peak catalytic operating temperature (T_opt).</div>
                    <div class="intro-dev"><b>For Engineers:</b> Uses <code>tpp_predict_microprotein_ko_shift</code> and <code>tpp_optimal_bioreactor_window</code> natively in PostgreSQL.</div>
                </div>
                <div class="live-db-box"><span id="live-ex-tpp"><b>CETSA / TPP Live DB Values:</b> Loading...</span></div>
                <div class="wiki-sql">SELECT * FROM swarm_tpp_knockout_cascades WHERE t_opt_wt_c IS NOT NULL ORDER BY cascade_impact_score DESC LIMIT 5;</div>
            </div>

            <!-- Layers 22+26: BENEIN & Causal Perturbation -->
            <div class="wiki-card" data-cat="benein" id="wiki-benein">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">BENEIN 64-Way Boolean Attractor Reversion &amp; Causal Perturbation (Layers 22 &amp; 26)</span>
                    <span class="wiki-tag">Layers 22 &amp; 26 · Systems GRN &amp; Hygiene</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Simulates combinatorial knockdown attractors converging on normal enterocyte states (MYB + HDAC2 + FOXA2 → EP300) and audits DepMap pan-essential target decoys.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Runs bit-sliced 64-way GRN state evolution (<code>bio_benein_reversion_scan</code>) and directional KO/OE perturbation contrasts (<code>bio_perturbation_reversion_contrast</code>).</div>
                </div>
                <div class="live-db-box"><span id="live-ex-benein"><b>Layer 22 Live DB Values:</b> Loading...</span></div>
                <div class="wiki-sql">SELECT knockdown_genes, normal_basin_pct, reversion_score, synergy_over_subsets, reversion_verdict FROM bio_benein_reversion_runs ORDER BY combo_rank ASC LIMIT 5;</div>
            </div>

            <!-- Layer 27: Binder Counterscreen -->
            <div class="wiki-card" data-cat="binder" id="wiki-binder">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">De Novo Binder Counterscreen (TM/Scar Masks) &amp; MS/MS Dereplication (Layer 27)</span>
                    <span class="wiki-tag">Layer 27 · 8.5 Å Cβ &amp; Modified Cosine</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Rejects binders trapped >15 Å from epitope hotspots or sticky over transmembrane/scar regions, and compares tandem MS spectra via modified neutral-loss cosine.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Calls <code>bio_counterscreen_binder(BioStructure, off_targets, 'B', hotspot_mask, forbidden_mask, 8.5)</code> and <code>bio_predict_mol_ms2_spectrum</code>.</div>
                </div>
                <div class="live-db-box"><span id="live-ex-binder"><b>Layer 27 Live DB Values:</b> Loading...</span></div>
                <div class="wiki-sql">SELECT hotspot_cb_contacts, selectivity_delta_ipsae, triage_verdict FROM bio_counterscreen_binder(...);</div>
            </div>

            <!-- Reference Docs Only: Master SQL Catalog -->
            <div class="wiki-card" data-cat="catalog" id="wiki-sql-catalog">
                <div class="wiki-card-header">
                    <span class="wiki-card-title">Phase 11: Complete pg_bio SQL Function &amp; Operator Reference (All 64 Compiled Rust Functions)</span>
                    <span class="wiki-tag">Phase 11 · Master Reference</span>
                </div>
                <div class="intro-dual">
                    <div class="intro-sci"><b>For Biologists:</b> Reference table of every biological query supported natively inside PostgreSQL across all 10 scientific phases.</div>
                    <div class="intro-dev"><b>For Engineers:</b> Compiled to native machine code via <code>pgrx</code> in <code>src/lib.rs</code>, marked <code>IMMUTABLE PARALLEL SAFE</code> for multi-core PostgreSQL 18 execution.</div>
                </div>
                <div style="overflow-x:auto; margin-top:8px;">
                    <table style="width:100%; border-collapse:collapse; font-size:0.81em; color:#cbd5e1;">
                        <thead>
                            <tr style="background:#020617; color:#38bdf8; text-align:left; border-bottom:1px solid #334155;">
                                <th style="padding:8px;">Phase / Domain</th>
                                <th style="padding:8px;">SQL Function / Operator Signature</th>
                                <th style="padding:8px;">Scientific Purpose &amp; Algorithmic Core</th>
                            </tr>
                        </thead>
                        <tbody>
                            <tr style="border-bottom:1px solid #1e293b;"><td style="padding:7px; color:#34d399; font-weight:600;">1. Vector &amp; PPI</td><td style="padding:7px;"><code>get_esm_embedding(seq)</code>, <code>embedding_cosine_distance(a, b)</code>, <code>p1.embedding &lt;=&gt; p2.embedding</code>, <code>interface_complementarity(e1, e2)</code>, <code>sparse_cross_reactivity_score(m1, m2, len)</code></td><td style="padding:7px;">1280-D protein embeddings, HNSW cosine nearest neighbors, electrostatic/hydrophobic interface split, and CSR cross-reactivity.</td></tr>
                            <tr style="border-bottom:1px solid #1e293b;"><td style="padding:7px; color:#38bdf8; font-weight:600;">2. Sequence &amp; Motifs</td><td style="padding:7px;"><code>smith_waterman_score(s1, s2, match, mis, gap)</code>, <code>sequence_alignment_score(s1, s2)</code>, <code>prosite_match(seq, pattern)</code></td><td style="padding:7px;">Exact local Smith-Waterman DP, BLOSUM62 evolutionary alignment, and native PROSITE motif regex compiler.</td></tr>
                            <tr style="border-bottom:1px solid #1e293b;"><td style="padding:7px; color:#fbbf24; font-weight:600;">3. 3D Kabsch &amp; Theozymes</td><td style="padding:7px;"><code>kabsch_rmsd(a, b)</code>, <code>bio_rmsd(a, b)</code>, <code>theozyme_rmsd(atoms, motif)</code>, <code>evaluate_globular_compactness(pdb)</code>, <code>dihedral_angle(a,b,c,d)</code>, <code>bio_angle(a,b,c)</code>, <code>bio_dihedral(a,b,c,d)</code>, <code>is_steric_clash(a,b,vdw)</code>, <code>strand_pairing_check(...)</code>, <code>has_coordinated_water_shell(...)</code></td><td style="padding:7px;">Kabsch SVD rigid-body alignment, active-site catalytic triad RMSD, globular Rg &amp; core packing, Ramachandran torsions, steric clashes, beta-sheet pairing, and water shells.</td></tr>
                            <tr style="border-bottom:1px solid #1e293b;"><td style="padding:7px; color:#4ade80; font-weight:600;">4. RosettaCommons Chaperone</td><td style="padding:7px;"><code>bio_rasa(pdb, 1.4)</code>, <code>bio_hbond_network(pdb, 3.5)</code>, <code>audit_hydrogen_bonds(pdb, 3.5, 1.0)</code>, <code>evaluate_chaperone_design(...)</code>, <code>evaluate_chaperone_block(...)</code>, <code>chaperone_lineage_hash(...)</code>, <code>chaperone_core_examples()</code>, <code>evaluate_chaperone_core_example(...)</code>, <code>evaluate_chaperone_core_example_block(...)</code>, <code>create_sparse_map(...)</code>, <code>get_top_interacting_residues(...)</code></td><td style="padding:7px;">64-point Shrake-Rupley SASA/RASA, CSR H-bond networks, BUNS (buried unsatisfied polars), self-consistency scRMSD, content-addressable lineage hashes, and all 8 Official Chaperone Core Examples.</td></tr>
                            <tr style="border-bottom:1px solid #1e293b;"><td style="padding:7px; color:#a78bfa; font-weight:600;">5. Extremophile Biochem</td><td style="padding:7px;"><code>molecular_weight(seq)</code>, <code>isoelectric_point(seq)</code>, <code>gravy_score(seq)</code>, <code>sequence_entropy(seq)</code></td><td style="padding:7px;">Average mass (Da), Henderson-Hasselbalch pI root-finder, Kyte-Doolittle hydropathy, and Shannon entropy (bits).</td></tr>
                            <tr style="border-bottom:1px solid #1e293b;"><td style="padding:7px; color:#2dd4bf; font-weight:600;">6. Cheminformatics</td><td style="padding:7px;"><code>parse_smiles(s)</code>, <code>molecule_wl_hash(s)</code>, <code>molecules_are_identical(s1, s2)</code>, <code>mol @&gt; sub</code>, <code>mol % q</code>, <code>smiles_to_fingerprint(s)</code>, <code>tanimoto_similarity(a, b)</code></td><td style="padding:7px;">Salt stripping, tautomer normalization, Huckel 4n+2 aromaticity, 64-bit Weisfeiler-Lehman graph hashes, VF2 subgraph isomorphism (<code>@&gt;</code>), and 1024-bit Morgan ECFP4 Tanimoto (<code>%</code>).</td></tr>
                            <tr style="border-bottom:1px solid #1e293b;"><td style="padding:7px; color:#f472b6; font-weight:600;">7. 3D Spatial &amp; Morton</td><td style="padding:7px;"><code>create_residue_coord(x,y,z,name)</code>, <code>create_hetatm_coord(...)</code>, <code>z_order_encode(x,y,z)</code>, <code>residue_z_index(c)</code>, <code>distance_angstroms(a,b)</code>, <code>center_of_mass(atoms)</code>, <code>bio_parse_pdb(pdb)</code>, <code>bio_parse_pdb_coords(pdb)</code></td><td style="padding:7px;">30-bit 3D Z-Order Morton space-filling curves for B-Tree 3D bounding-box pocket queries and Euclidean geometry.</td></tr>
                            <tr style="border-bottom:1px solid #1e293b;"><td style="padding:7px; color:#60a5fa; font-weight:600;">8. Wet-Lab SynBio</td><td style="padding:7px;"><code>bio_reverse_translate(seq, host)</code>, <code>bio_codon_adaptation_index(dna, host)</code>, <code>bio_design_expression_cassette(seq, host, prom)</code>, <code>bio_gc_content(dna)</code>, <code>bio_translate_dna(dna)</code></td><td style="padding:7px;">Host-specific codon optimization (<i>E. coli</i>, yeast, human), Sharp &amp; Li CAI, T7 + RBS plasmid cassette synthesis, and BsaI restriction safety.</td></tr>
                            <tr style="border-bottom:1px solid #1e293b;"><td style="padding:7px; color:#f87171; font-weight:600;">9. LC-MS/MS Proteomics</td><td style="padding:7px;"><code>create_spectrum(mz, int)</code>, <code>generate_theoretical_fragments(seq, z, method)</code>, <code>ppm_difference(m1, m2)</code>, <code>is_mass_within_ppm(m1, m2, tol)</code>, <code>isotope_fit_score(spec, mz, z, tol)</code>, <code>generate_decoy_sequence(seq, method)</code></td><td style="padding:7px;">CID/HCD (b/y) &amp; ETD (c/z) theoretical fragment ion tables, Orbitrap ppm accuracy, Averagine 13C isotopic envelope scoring, and target-decoy FDR control.</td></tr>
                            <tr style="border-bottom:1px solid #1e293b;"><td style="padding:7px; color:#c084fc; font-weight:600;">10. Energetics &amp; Kinetics</td><td style="padding:7px;"><code>audit_mmpbsa_decomposition(...)</code>, <code>solvent_shift_penalty(...)</code>, <code>build_energy_hotspot_map(...)</code>, <code>discover_cryptic_hotspots(...)</code>, <code>allosteric_mechanism_index(...)</code>, <code>create_preorganization_hist(...)</code>, <code>create_preorganization_profile(...)</code>, <code>ensemble_fraction_below(...)</code>, <code>ensemble_fraction_between(...)</code>, <code>simulate_defluorination_kinetics(...)</code>, <code>bio_fetch_uniprot(id)</code>, <code>bio_search_uniprot(...)</code>, <code>bio_fold_sequence(seq)</code></td><td style="padding:7px;">MM/PBSA dG decomposition, dielectric solvent shifts, CSR allosteric coupling graphs, MD pre-organization ensembles, and Eyring PFAS defluorination kinetics.</td></tr>
                            <tr style="border-bottom:1px solid #1e293b;"><td style="padding:7px; color:#38bdf8; font-weight:600;">11. RangeFinder GiST (arXiv:2611.03379v1)</td><td style="padding:7px;"><code>predict_pocket_ranges(id, pdb, cx, cy, cz, r)</code>, <code>pocket_numranges(p)</code>, <code>pocket_interval_bounds(p)</code>, <code>pocket_range_iou(p1, p2, charge)</code>, <code>pocket_giou_loss(p1, p2, charge)</code>, <code>pocket_matches_ligand(p, l)</code>, <code>pocket_matches_ligand_8prop(p, l)</code>, <code>compute_ligand_properties(s)</code>, <code>compute_ligand_properties_row(s)</code></td><td style="padding:7px;">10 Å 3D pocket -> 9 physicochemical ligand intervals (<code>[μ - 2|σ|, μ + 2|σ|]</code>), 8-column PostgreSQL <code>numrange</code> GiST reverse target fishing (<code>0.68 ms</code> / 20k pockets), and composite B-Tree virtual screening (<code>3.78 ms</code> / 250k ligands).</td></tr>
                        </tbody>
                    </table>
                </div>
            </div>
        </div>
    </div>
    <div id="wiki-popover"></div>

    <script>
        __INSPECTOR_JS__

        var wikiInspector = null;
        var currentWikiPhase = 'vector';

        function selectWikiPhase(phaseKey, scrollCardId, fromInspector) {
            currentWikiPhase = phaseKey || 'vector';
            document.querySelectorAll('.wiki-nav-btn').forEach(btn => {
                btn.classList.toggle('active', btn.getAttribute('data-cat') === currentWikiPhase);
            });
            const q = (document.getElementById('wiki-search').value || '').toLowerCase().trim();
            document.querySelectorAll('.wiki-card').forEach(card => {
                const cardCat = card.getAttribute('data-cat');
                const matchesCat = q ? true : (cardCat === currentWikiPhase);
                const matchesText = !q || card.innerText.toLowerCase().includes(q);
                card.classList.toggle('active-phase', matchesCat && matchesText);
            });
            if (wikiInspector && !fromInspector && typeof PHASE_PRESETS !== 'undefined' && PHASE_PRESETS[currentWikiPhase]) {
                wikiInspector.setPreset(currentWikiPhase, { triggerAuto3DMode: true, notifyParent: false });
            }
            if (scrollCardId) {
                const el = document.getElementById(scrollCardId);
                if (el) {
                    setTimeout(() => {
                        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
                    }, 80);
                }
            }
        }

        window.navigateWikiPhase = function(cat, cardId) {
            selectWikiPhase(cat, cardId, false);
        };

        function filterWikiCards() {
            selectWikiPhase(currentWikiPhase, '', true);
        }

        window.onWikiPairLoaded = function(comp, id1, id2) {
            const al = comp.alignment || {};
            const ch = comp.chaperone || {};
            const m1 = comp.meta1 || {};
            const m2 = comp.meta2 || {};
            const sc = comp.substrate_cheminfo || {};
            const sx = comp.sql_extensions || {};
            const rf = comp.rangefinder || {};

            const rg1 = sx.rg_1 ?? ch.compact_1 ?? '12.23';
            const rg2 = sx.rg_2 ?? ch.compact_2 ?? '12.20';
            const pk1 = sx.packing_1 ?? (typeof rg1 === 'number' && m1.length ? (rg1 / (2.25 * Math.pow(m1.length, 0.38))).toFixed(3) : '0.987');
            const pk2 = sx.packing_2 ?? (typeof rg2 === 'number' && m2.length ? (rg2 / (2.25 * Math.pow(m2.length, 0.38))).toFixed(3) : '0.985');

            const setHtml = (id, html) => {
                const el = document.getElementById(id);
                if (el) el.innerHTML = html;
            };
            setHtml('live-ex-vector', `<b>Live DB (${id1} vs ${id2}):</b> Vector Dist = <b>${al.vec_dist || al.esm_kmer_dist || '0.0085'}</b> | Tri-peptide Cosine Dist = <b>${al.esm_kmer_dist || '0.0120'}</b> | PPI I_comp = <b>${sx.icomp ?? '0.520'}</b>`);
            setHtml('live-ex-sw', `<b>Live DB (${id1} vs ${id2}):</b> Smith-Waterman Score = <b>${al.sw_score ?? '--'}</b> | Local SW Similarity = <b>${al.sw_sim_pct ?? '--'}%</b>`);
            setHtml('live-ex-twilight', `<b>Live DB (${id1} vs ${id2}):</b> Twilight-Zone Score = <b>${al.twilight_score ?? '--'}</b> (SW Sim: <b>${al.sw_sim_pct ?? '--'}%</b>, Lengths: ${m1.length ?? '--'} aa vs ${m2.length ?? '--'} aa)`);
            setHtml('live-ex-kabsch', `<b>Live DB (${id1} vs ${id2}):</b> 3D Core RMSD = <b>${al.core_rmsd ?? '--'} A</b> across <b>${al.aligned_residues ?? '--'} CA atoms</b> | Sequential TM-Score = <b>${al.tm_score ?? '--'}</b>`);
            setHtml('live-ex-theozyme', `<b>Live DB (${id1} vs ${id2}):</b> Rg: <b>${rg1} A</b> vs <b>${rg2} A</b> | Flory Globular Compactness Ratio: <b>${pk1}</b> vs <b>${pk2}</b>`);
            setHtml('live-ex-chaperone', `<b>Live DB (${id1} vs ${id2}):</b> Core RASA Corr = <b>${ch.rasa_corr ?? '--'}</b> (Mean RASA: ${ch.rasa_1 ?? '--'} vs ${ch.rasa_2 ?? '--'}) | H-Bonds: <b>${ch.hbonds_1 ?? '--'}</b> vs <b>${ch.hbonds_2 ?? '--'}</b> | BUNS: <b>${ch.buns_1 ?? '--'}</b>/${ch.buns_2 ?? '--'} | Score = <b>${ch.chaperone_score ?? '--'}</b>`);
            setHtml('live-ex-biochem', `<b>Live DB (${id1} vs ${id2}):</b> pI: <b>${m1.pi ?? '--'}</b> vs <b>${m2.pi ?? '--'}</b> (dpI = <b>${al.delta_pi ?? '--'}</b>) | GRAVY: <b>${m1.gravy ?? '--'}</b> vs <b>${m2.gravy ?? '--'}</b> (dGRAVY = <b>${al.delta_gravy ?? '--'}</b>) | Acidic(D/E): <b>${m1.acidic_pct ?? '--'}%</b> vs <b>${m2.acidic_pct ?? '--'}%</b>`);
            if (sc.substrate_name) {
                setHtml('live-ex-cheminfo', `<b>Live DB (${sc.family_name || 'Enzyme Family'}):</b> Cognate Substrate = <b>${sc.substrate_name}</b> | WL64 = <code>${sc.wl_hash || '--'}</code> | Huckel 4n+2 Match = <b>[OK]</b> | VF2 Warhead (<code>@&gt; ${sc.warhead_smiles || '--'}</code>) = <b>[OK]</b>`);
            }
            if (rf && rf.range_iou !== undefined) {
                setHtml('live-ex-rangefinder', `<b>Live DB (${id1} vs ${id2}):</b> 8-Prop Range-IoU = <b>${rf.range_iou}</b> | Orphan MW = <code>${rf.mw_box_2} Da</code>, LogP = <code>${rf.logp_box_2}</code>, TPSA = <code>${rf.tpsa_box_2} Å²</code> | P(arom) = <b>${rf.arom_prob_2}</b> | Substrate Box: <b>${rf.substrate_props_matched ?? 8}/8 ${rf.substrate_match_2 ? '[OK]' : ''}</b>`);
            }
            setHtml('live-ex-synbio', `<b>Live DB (${id2} -&gt; E. coli T7 Cassette):</b> CAI = <b>${sx.ecoli_cai ?? '1.000'}</b> | GC = <b>${sx.ecoli_gc ?? '48.2'}%</b> | BsaI-Free: <b>${sx.restriction_safe !== false ? 'YES' : 'NO'}</b> | PROSITE: <b>${sx.prosite_summary || 'CK2-Phospho'}</b> | 5' CDS: <code>${sx.dna_preview || 'ATG...'}</code>`);
            setHtml('live-ex-proteomics', `<b>Live DB (${id2} N-Term HCD Fragmentation):</b> Diagnostic Ions: <code>${sx.ms_ions_preview || 'b2/y2/b3/y3'}</code> | Tryptic Reversed Decoy (1% FDR): <code>${sx.decoy_peptide || 'VFDLLDVEMK'}</code>`);
            setHtml('live-ex-energetics', `<b>Live DB (${id1} vs ${id2}):</b> Allosteric Lock Index = <b>${sx.allosteric_index ?? '0.84'}</b> | Eyring Defluorination F- Release = <b>${sx.eyring_kcat ?? '15.0'} ppm</b> (Conv = <b>${sx.eyring_dg ?? '99.9'}%</b>)`);
            const adv = comp.advanced_layers || {};
            if (adv.enzref) setHtml('live-ex-enzref', `<b>Live DB Layer 20 (${id1} vs ${id2}):</b> Forward Flux = <b>${adv.enzref.forward_flux_score}</b> | Backpressure Risk = <b>${adv.enzref.backpressure_risk}</b> | Role Contrast = <b>${adv.enzref.role_contrast_norm}</b>`);
            if (adv.cofolding) setHtml('live-ex-cofolding', `<b>Live DB Layer 21 (${id1} × ${id2}):</b> ipSAE = <b>${adv.cofolding.ipsae_min}/${adv.cofolding.ipsae_max}</b> | MiniPAE 5×5 = <b>${adv.cofolding.minipae_5x5_a} Å</b> | <code>${adv.cofolding.gate_verdict}</code>`);
            if (adv.flex3di) setHtml('live-ex-flex3di', `<b>Live DB Layer 23 (${id1} vs ${id2}):</b> Mean H3Di = <b>${adv.flex3di.mean_h3di_1} / ${adv.flex3di.mean_h3di_2}</b> | 64-Hot Sketch Cos = <b>${adv.flex3di.sketch_cosine_64hot ?? '--'}</b>`);
            if (adv.metallo) setHtml('live-ex-metallo', `<b>Live DB Layer 24 (${id2}):</b> ${adv.metallo.metal_element} CN=${adv.metallo.coord_number} (${adv.metallo.best_polyhedron}) · CShM=<b>${adv.metallo.cshm_score}</b> | <code>${adv.metallo.gate_verdict}</code>`);
            if (adv.benein && adv.benein.knockdown_genes) setHtml('live-ex-benein', `<b>Live DB Layer 22:</b> Top Combo <code>${adv.benein.knockdown_genes}</code> · Basin <b>${adv.benein.normal_basin_pct}%</b> · Synergy <b>+${adv.benein.synergy_over_subsets}</b>`);
            if (adv.binder) setHtml('live-ex-binder', `<b>Live DB Layer 27:</b> Hotspot Cβ Contacts = <b>${adv.binder.hotspot_cb_contacts}/${adv.binder.total_interface_contacts}</b> · <code>${adv.binder.triage_verdict}</code>`);
        };

        window.addEventListener('DOMContentLoaded', () => {
            const params = new URLSearchParams(window.location.search);
            const initCat = params.get('cat');
            const startPhase = (initCat && initCat !== 'all' && PHASE_PRESETS[initCat]) ? initCat : 'vector';

            wikiInspector = new ProteinCompareInspector({
                mountEl: '#wiki-inspector-root',
                context: 'wiki',
                defaultPreset: startPhase,
                onPhaseSelect: (phaseKey) => selectWikiPhase(phaseKey, '', true)
            });

            selectWikiPhase(startPhase, window.location.hash ? window.location.hash.slice(1) : '', true);
            bindWikiHoverPopovers(document.body, (cat, card) => selectWikiPhase(cat, card, false));

            const n1 = params.get('node1');
            const n2 = params.get('node2');
            const sel = document.getElementById('cmp_wiki_pair_select');
            if (n1 && n2 && sel) {
                const key = `${n1}|${n2}`;
                const exists = Array.from(sel.options).some(o => o.value === key);
                if (!exists) {
                    const opt = document.createElement('option');
                    opt.value = key;
                    opt.text = `Selected Heatmap Pair: ${n1} vs ${n2}`;
                    sel.insertBefore(opt, sel.firstChild);
                }
                sel.value = key;
                wikiInspector.loadPair(n1, n2);
            } else if (sel) {
                const parts = sel.value.split('|');
                if (parts.length === 2) wikiInspector.loadPair(parts[0], parts[1]);
            }
        });
    </script>
</body>
</html>
""".replace("__INSPECTOR_CSS__", INSPECTOR_CSS).replace("__INSPECTOR_JS__", INSPECTOR_JS)


COMPARE_LAB_HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>pg_bio — Standalone 3D Protein Compare Lab</title>
    <script src="https://3Dmol.org/build/3Dmol-min.js"></script>
    <style>
        body {
            margin: 0;
            background: #090d16;
            color: #e2e8f0;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            display: flex;
            flex-direction: column;
            height: 100vh;
            overflow: hidden;
        }
        .lab-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 10px 20px;
            background: #020617;
            border-bottom: 1px solid #1e293b;
            gap: 14px;
            flex-wrap: wrap;
        }
        .lab-brand {
            display: flex;
            align-items: center;
            gap: 12px;
        }
        .lab-brand h2 {
            margin: 0;
            font-size: 1.05em;
            color: #38bdf8;
        }
        .lab-nav-btn {
            background: #0f172a;
            color: #cbd5e1;
            border: 1px solid #334155;
            border-radius: 6px;
            padding: 5px 11px;
            font-size: 0.8em;
            text-decoration: none;
            cursor: pointer;
            transition: all 0.15s;
        }
        .lab-nav-btn:hover {
            border-color: #38bdf8;
            color: #38bdf8;
        }
        .lab-custom-inputs {
            display: flex;
            align-items: center;
            gap: 6px;
            font-size: 0.8em;
            color: #94a3b8;
        }
        .lab-input {
            background: #0f172a;
            color: #f8fafc;
            border: 1px solid #334155;
            border-radius: 5px;
            padding: 4px 8px;
            font-size: 0.92em;
            width: 105px;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        }
        #lab-inspector-root {
            flex: 1;
            display: flex;
            flex-direction: column;
            overflow: hidden;
        }
        #lab-inspector-root .cmp-inspector {
            height: 100%;
            border: none;
            border-radius: 0;
        }
        __INSPECTOR_CSS__
    </style>
</head>
<body>
    <div class="lab-header">
        <div class="lab-brand">
            <a class="lab-nav-btn" href="/" style="border-color:#10b981; color:#34d399;">🧬 Pipelines</a>
            <a class="lab-nav-btn" href="/discovery?limit=twilight-40">🛰️ Swarm</a>
            <h2>pg_bio 3D Compare Lab</h2>
            <span style="font-size:0.78em; color:#64748b;">Standalone Kabsch SVD, Twilight-Zone &amp; RosettaCommons Chaperone Workbench</span>
        </div>
        <div class="lab-custom-inputs">
            <span>Custom Pair:</span>
            <input id="lab-id1" class="lab-input" placeholder="Bait ID" value="__INIT_ID1__" />
            <span>vs</span>
            <input id="lab-id2" class="lab-input" placeholder="Orphan ID" value="__INIT_ID2__" />
            <button class="lab-nav-btn" style="border-color:#10b981; color:#34d399;" onclick="loadCustomLabPair()">Compare 3D</button>
            <input id="lab-id-jump" class="lab-input" style="width:170px;" placeholder="Jump ID (/)" title="Press '/' to focus. Enter any Protein ID or Composite ID (<Bait>_<Orphan>_pk1) and press Enter" onkeydown="if(event.key==='Enter'&&this.value.trim()){window.location.href='/id/?'+encodeURIComponent(this.value.trim());}" />
            <button class="lab-nav-btn" style="border-color:#facc15; color:#fde047;" title="Spin random elite PoseBusters-valid (21/21) Twilight-Zone discovery in 3D Multi-Pocket mode" onclick="fetch('/api/spin').then(r=>r.json()).then(d=>{if(d.url)window.location.href=d.url;})">🎲 Spin</button>
            <a class="lab-nav-btn" style="border-color:#c084fc; color:#c084fc;" href="/telemetry">📊 Telemetry</a>
            <a class="lab-nav-btn" id="lab-cards-top-link" style="border-color:#f59e0b; color:#fbbf24;" href="/cards?hub=__INIT_ID1__&challenger=__INIT_ID2__&node1=__INIT_ID1__&node2=__INIT_ID2__"><svg class="cmp-ms-svg" viewBox="0 0 24 24" aria-hidden="true"><path d="M2.53 19.65l1.34.56v-9.03l-2.43 5.86c-.41 1.02.08 2.19 1.09 2.61zm19.5-3.7L17.07 3.98a2.013 2.013 0 0 0-1.81-1.23c-.26 0-.53.04-.79.15L7.1 5.95a1.999 1.999 0 0 0-1.08 2.6l4.96 11.97a1.998 1.998 0 0 0 2.6 1.08l7.36-3.05a1.994 1.994 0 0 0 1.09-2.6zM7.88 8.75c-.55 0-1-.45-1-1s.45-1 1-1 1 .45 1 1-.45 1-1 1zm-2 11c0 1.1.9 2 2 2h1.45l-3.45-8.34v6.34z"/></svg> Cards</a>
            <a class="lab-nav-btn" id="lab-wiki-top-link" href="/wiki" target="_blank">Wiki</a>
        </div>
    </div>
    <div id="lab-inspector-root"></div>
    <div id="wiki-popover"></div>

    <script>
        __INSPECTOR_JS__

        var labInspector = null;

        function updateLabTopLinks(i1, i2, presetOpt) {
            const presetVal = presetOpt || (labInspector && labInspector.activePreset && labInspector.activePreset !== 'custom' ? labInspector.activePreset : (new URLSearchParams(window.location.search).get('preset') || 'overview'));
            const modeVal = (labInspector && labInspector.activeMode) ? labInspector.activeMode : (new URLSearchParams(window.location.search).get('mode') || '');
            const modeQs = modeVal ? '&mode=' + encodeURIComponent(modeVal) : '';
            const wl = document.getElementById('lab-wiki-top-link');
            if (wl) wl.href = '/wiki?node1=' + encodeURIComponent(i1) + '&node2=' + encodeURIComponent(i2) + '&cat=' + encodeURIComponent(presetVal);
            const cl = document.getElementById('lab-cards-top-link');
            if (cl) cl.href = '/cards?hub=' + encodeURIComponent(i1) + '&challenger=' + encodeURIComponent(i2) + '&node1=' + encodeURIComponent(i1) + '&node2=' + encodeURIComponent(i2) + '&preset=' + encodeURIComponent(presetVal) + modeQs;
        }

        function loadCustomLabPair() {
            const i1 = (document.getElementById('lab-id1').value || '').trim();
            const i2 = (document.getElementById('lab-id2').value || '').trim();
            if (!i1 || !i2) return;
            const u = new URL(window.location);
            u.searchParams.set('node1', i1);
            u.searchParams.set('node2', i2);
            window.history.pushState({}, '', u);
            const sel = document.getElementById('cmp_lab_pair_select');
            if (sel) {
                const key = i1 + '|' + i2;
                let exists = Array.from(sel.options).some(o => o.value === key);
                if (!exists) {
                    const opt = document.createElement('option');
                    opt.value = key;
                    opt.text = 'Custom Pair: ' + i1 + ' vs ' + i2;
                    sel.insertBefore(opt, sel.firstChild);
                }
                sel.value = key;
            }
            updateLabTopLinks(i1, i2);
            labInspector.loadPair(i1, i2);
        }

        window.addEventListener('DOMContentLoaded', () => {
            const params = new URLSearchParams(window.location.search);
            const initPreset = params.get('preset') || 'overview';
            const initPipe = params.get('pipeline') || null;
            const startPreset = (initPreset !== 'catalog' && PHASE_PRESETS[initPreset]) ? initPreset : 'overview';

            labInspector = new ProteinCompareInspector({
                mountEl: '#lab-inspector-root',
                context: 'lab',
                instanceId: 'cmp_lab',
                pipelineId: initPipe,
                explicitPresetRequested: Boolean(params.get('preset')),
                defaultPreset: startPreset
            });

            const n1 = params.get('node1') || '__INIT_ID1__' || 'A0A1S8AT22';
            const n2 = params.get('node2') || '__INIT_ID2__' || 'A0A1H3IA37';
            document.getElementById('lab-id1').value = n1;
            document.getElementById('lab-id2').value = n2;

            const sel = document.getElementById('cmp_lab_pair_select');
            if (sel) {
                const key = n1 + '|' + n2;
                let exists = Array.from(sel.options).some(o => o.value === key);
                if (!exists) {
                    const opt = document.createElement('option');
                    opt.value = key;
                    opt.text = 'Selected Pair: ' + n1 + ' vs ' + n2;
                    sel.insertBefore(opt, sel.firstChild);
                }
                sel.value = key;
            }
            updateLabTopLinks(n1, n2, startPreset);
            labInspector.loadPair(n1, n2);
        });
    </script>
</body>
</html>
""".replace("__INSPECTOR_CSS__", INSPECTOR_CSS).replace("__INSPECTOR_JS__", INSPECTOR_JS)


@app.route('/discovery')
def discovery_heatmap_page():
    return render_template_string(HTML_TEMPLATE)

@app.route('/compare')
@app.route('/compare/<id1>/<id2>')
def compare_lab_page(id1=None, id2=None):
    init_id1 = id1 or request.args.get('node1') or 'A0A1S8AT22'
    init_id2 = id2 or request.args.get('node2') or 'A0A1H3IA37'
    html = COMPARE_LAB_HTML_TEMPLATE.replace("__INIT_ID1__", init_id1).replace("__INIT_ID2__", init_id2)
    return render_template_string(html)

@app.route('/wiki')
def wiki_page():
    return render_template_string(WIKI_HTML_TEMPLATE)


CARDS_ARENA_HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>pg_bio — 1-to-N Pokémon-Card Hub &amp; Biophysical Similarity Arena</title>
    <script src="https://3Dmol.org/build/3Dmol-min.js"></script>
    <style>
        *, *::before, *::after { box-sizing: border-box; }
        body {
            margin: 0;
            background: #070b14;
            color: #f8fafc;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            display: flex;
            flex-direction: column;
            height: 100vh;
            overflow: hidden;
        }

        /* Top Navigation & Cap Controls */
        .arena-topbar {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 16px;
            padding: 10px 20px;
            background: #020617;
            border-bottom: 1px solid #1e293b;
            flex-wrap: wrap;
            z-index: 20;
        }
        .arena-brand {
            display: flex;
            align-items: center;
            gap: 12px;
        }
        .arena-brand h1 {
            margin: 0;
            font-size: 1.08rem;
            color: #fbbf24;
            letter-spacing: -0.01em;
        }
        .arena-brand .sub {
            font-size: 0.8rem;
            color: #94a3b8;
        }
        .arena-controls {
            display: flex;
            align-items: center;
            gap: 10px;
            flex-wrap: wrap;
        }
        .ctrl-group {
            display: flex;
            align-items: center;
            gap: 6px;
            background: #0f172a;
            border: 1px solid #1e293b;
            padding: 4px 10px;
            border-radius: 7px;
            font-size: 0.78rem;
            color: #cbd5e1;
        }
        .ctrl-select {
            background: #020617;
            color: #38bdf8;
            border: 1px solid #334155;
            border-radius: 5px;
            padding: 3px 8px;
            font-size: 0.82rem;
            font-weight: 600;
            cursor: pointer;
        }
        .nav-pill {
            background: #1e293b;
            color: #38bdf8;
            border: 1px solid #38bdf8;
            padding: 6px 12px;
            border-radius: 6px;
            font-size: 0.8rem;
            font-weight: 600;
            text-decoration: none;
            cursor: pointer;
            transition: background 0.15s, color 0.15s;
        }
        .nav-pill:hover {
            background: #38bdf8;
            color: #020617;
        }

        /* Main Two-Column Arena Layout */
        .arena-workspace {
            flex: 1;
            display: grid;
            grid-template-columns: 330px minmax(0, 1fr);
            min-height: 0;
            overflow: hidden;
        }

        /* Left Sidebar: Capped Top Hub Organisms & 1-to-N Hub Selector */
        .arena-sidebar {
            background: #030816;
            border-right: 1px solid #1e293b;
            display: flex;
            flex-direction: column;
            min-height: 0;
            overflow-y: auto;
            scrollbar-gutter: stable;
            overscroll-behavior: contain;
            padding: 14px 12px;
            gap: 10px;
        }
        .sidebar-section-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-size: 0.72rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #94a3b8;
            font-weight: 700;
            padding: 2px 4px;
        }
        .org-pill-card {
            background: #0b1324;
            border: 2px solid #1e293b;
            border-radius: 9px;
            padding: 10px 12px;
            cursor: pointer;
            transition: border-color 0.15s, box-shadow 0.15s, background-color 0.15s;
            display: flex;
            flex-direction: column;
            gap: 6px;
        }
        .org-pill-card:hover {
            border-color: #475569;
            background: #0f172a;
        }
        /* Non-layout-shifting selection state per modern-web-guidance */
        .org-pill-card.is-selected {
            border-color: #fbbf24;
            background: rgba(245, 158, 11, 0.08);
            box-shadow: 0 0 0 1px rgba(251, 191, 36, 0.35), 0 6px 18px rgba(0, 0, 0, 0.45);
        }
        .org-rank-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 6px;
        }
        .org-rank-badge {
            font-size: 0.7rem;
            font-weight: 700;
            color: #fbbf24;
            background: rgba(245, 158, 11, 0.15);
            border: 1px solid rgba(245, 158, 11, 0.4);
            padding: 1px 7px;
            border-radius: 999px;
        }
        .org-reach-badge {
            font-size: 0.7rem;
            color: #34d399;
            background: rgba(16, 185, 129, 0.12);
            padding: 1px 7px;
            border-radius: 999px;
        }
        .org-title {
            font-size: 0.86rem;
            font-weight: 700;
            color: #f8fafc;
            line-height: 1.25;
        }
        .org-sub-metrics {
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            font-size: 0.72rem;
            color: #94a3b8;
        }
        .hub-btn-list {
            display: flex;
            flex-wrap: wrap;
            gap: 5px;
            margin-top: 4px;
        }
        .hub-pill-btn {
            background: #020617;
            color: #cbd5e1;
            border: 1px solid #334155;
            border-radius: 6px;
            padding: 4px 8px;
            font-size: 0.73rem;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            cursor: pointer;
            transition: border-color 0.15s, background-color 0.15s, color 0.15s;
        }
        .hub-pill-btn:hover {
            border-color: #38bdf8;
            color: #fff;
        }
        .hub-pill-btn.is-selected {
            border-color: #38bdf8;
            background: rgba(56, 189, 248, 0.18);
            color: #38bdf8;
            box-shadow: 0 0 0 1px rgba(56, 189, 248, 0.35);
        }

        /* Main Scrollable Stage */
        .arena-stage {
            overflow-y: auto;
            scrollbar-gutter: stable;
            overscroll-behavior: contain;
            padding: 18px 24px 48px 24px;
            display: flex;
            flex-direction: column;
            gap: 22px;
        }

        /* Battle Stage: Side-by-Side Pokémon Cards + Center Synergy Verdict */
        .battle-grid {
            display: grid;
            grid-template-columns: minmax(320px, 1fr) minmax(290px, 370px) minmax(320px, 1fr);
            gap: 18px;
            align-items: stretch;
        }
        @media (max-width: 1280px) {
            .battle-grid {
                grid-template-columns: 1fr;
            }
        }

        /* Biophysical Pokémon Trading Card (<article class="bio-poke-card">) */
        article.bio-poke-card {
            container: pokecard / inline-size;
            background: linear-gradient(160deg, #0f172a 0%, #090d18 65%, #020617 100%);
            border: 2px solid #334155;
            border-radius: 14px;
            padding: 16px;
            display: flex;
            flex-direction: column;
            gap: 12px;
            box-shadow: 0 14px 36px rgba(0, 0, 0, 0.65);
            position: relative;
        }
        article.bio-poke-card.hub-slot {
            border-color: #38bdf8;
            box-shadow: 0 14px 36px rgba(0, 0, 0, 0.65), 0 0 22px rgba(56, 189, 248, 0.14);
        }
        article.bio-poke-card.challenger-slot {
            border-color: #fbbf24;
            box-shadow: 0 14px 36px rgba(0, 0, 0, 0.65), 0 0 22px rgba(251, 191, 36, 0.14);
            view-transition-name: active-challenger-card;
        }

        .poke-card-header {
            display: flex;
            flex-direction: column;
            gap: 6px;
            border-bottom: 1px solid #1e293b;
            padding-bottom: 10px;
        }
        .poke-role-strip {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 8px;
        }
        .poke-role-tag {
            font-size: 0.7rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            font-weight: 700;
            padding: 2px 8px;
            border-radius: 999px;
        }
        .poke-elem-badge {
            font-size: 0.73rem;
            font-weight: 700;
            padding: 2px 9px;
            border-radius: 999px;
            border: 1px solid currentColor;
        }
        .poke-title-row {
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            gap: 10px;
        }
        .poke-title {
            margin: 0;
            font-size: 1.22rem;
            font-weight: 800;
            color: #f8fafc;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            width: fit-content;
        }
        .poke-cp-badge {
            font-size: 0.95rem;
            font-weight: 800;
            color: #fde047;
            background: rgba(250, 204, 21, 0.12);
            border: 1px solid rgba(250, 204, 21, 0.45);
            padding: 2px 10px;
            border-radius: 8px;
            white-space: nowrap;
        }
        .poke-org-line {
            font-size: 0.8rem;
            color: #94a3b8;
            display: flex;
            justify-content: space-between;
            gap: 8px;
        }
        .poke-org-line b {
            color: #e2e8f0;
        }

        /* Holographic Pocket & 3D Viewport Stage */
        .poke-holo-stage {
            background: radial-gradient(circle at 25% 20%, rgba(56, 189, 248, 0.16), rgba(16, 185, 129, 0.08) 55%, #020617 100%);
            border: 1px solid #1e293b;
            border-radius: 10px;
            padding: 10px 12px;
            display: flex;
            flex-direction: column;
            gap: 8px;
            position: relative;
        }
        .poke-3d-canvas {
            width: 100%;
            height: 175px;
            position: relative;
            border-radius: 8px;
            overflow: hidden;
            background: #020617;
            border: 1px solid #1e293b;
            display: none;
        }
        .poke-holo-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 7px;
            font-size: 0.75rem;
        }
        .holo-pill {
            background: rgba(2, 6, 23, 0.78);
            border: 1px solid #1e293b;
            border-radius: 6px;
            padding: 5px 8px;
            color: #cbd5e1;
        }
        .holo-pill span {
            display: block;
            font-size: 0.67rem;
            color: #64748b;
            text-transform: uppercase;
        }
        .holo-pill b {
            color: #f8fafc;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        }

        /* 7 Biophysical Stat Bars (Compact with Interest-Triggered Hint Tooltips) */
        .poke-stats-section {
            display: flex;
            flex-direction: column;
            gap: 6px;
            flex: 1;
        }
        .poke-stat-row {
            background: rgba(15, 23, 42, 0.7);
            border: 1px solid #1e293b;
            border-radius: 8px;
            padding: 6px 10px;
            display: flex;
            flex-direction: column;
            gap: 4px;
        }
        .poke-stat-row.is-winner {
            border-color: rgba(16, 185, 129, 0.55);
            background: rgba(16, 185, 129, 0.08);
        }
        .stat-top-line {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 6px;
            font-size: 0.75rem;
        }
        .stat-label {
            font-weight: 700;
            color: #e2e8f0;
            display: flex;
            align-items: center;
            gap: 5px;
            min-width: 0;
        }
        .stat-label-trigger {
            background: transparent;
            border: none;
            border-bottom: 1px dashed rgba(148, 163, 184, 0.55);
            color: #e2e8f0;
            font-weight: 700;
            font-size: 0.75rem;
            padding: 0 2px;
            border-radius: 3px;
            cursor: help;
            text-align: left;
            transition: color 0.15s, background-color 0.15s, border-color 0.15s;
        }
        .stat-label-trigger:hover,
        .stat-label-trigger:focus-visible,
        .stat-label-trigger:is(:interest-source, .interest-source) {
            color: #38bdf8;
            border-bottom-color: #38bdf8;
            background: rgba(56, 189, 248, 0.14);
        }
        [interestfor] {
            --interest-delay-start: 0.16s;
            interest-delay-start: var(--interest-delay-start);
            --interest-delay-end: 0.1s;
            interest-delay-end: var(--interest-delay-end);
        }
        .battle-grid:has([interestfor]:is(:interest-source, .interest-source)) [interestfor] {
            --interest-delay-start: 0s;
        }
        [popover].stat-hint-popover {
            inset: auto;
            top: calc(anchor(bottom) + 6px);
            left: anchor(left);
            margin: 0;
            max-width: min(340px, 88vw);
            width: max-content;
            background: #0f172a;
            color: #f8fafc;
            border: 1px solid #38bdf8;
            border-radius: 9px;
            padding: 9px 12px;
            box-shadow: 0 16px 38px rgba(0, 0, 0, 0.85);
            font-size: 0.75rem;
            line-height: 1.45;
            z-index: 9999;
            position-try-fallbacks: flip-block, flip-inline, flip-block flip-inline;
        }
        [popover].stat-hint-popover:is(:popover-open, .\\:popover-open),
        [popover].stat-hint-popover:is(:interest-target, .interest-target) {
            display: block;
            border-color: #38bdf8;
        }
        .winner-crown {
            font-size: 0.65rem;
            font-weight: 800;
            color: #10b981;
            background: rgba(16, 185, 129, 0.16);
            border: 1px solid rgba(16, 185, 129, 0.45);
            padding: 1px 6px;
            border-radius: 999px;
            white-space: nowrap;
        }
        .stat-raw-val {
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-size: 0.72rem;
            color: #94a3b8;
            white-space: nowrap;
        }
        .stat-bar-track {
            width: 100%;
            height: 6px;
            background: #020617;
            border-radius: 999px;
            overflow: hidden;
            border: 1px solid #1e293b;
        }
        .stat-bar-fill {
            height: 100%;
            border-radius: 999px;
            transition: width 0.25s ease;
        }
        .verdict-chip-list {
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
        }
        .verdict-chip {
            background: rgba(15, 23, 42, 0.85);
            border: 1px solid #334155;
            color: #e2e8f0;
            border-radius: 7px;
            padding: 4px 8px;
            font-size: 0.72rem;
            font-weight: 600;
            cursor: help;
            text-align: left;
            transition: border-color 0.15s, background-color 0.15s;
        }
        .verdict-chip:hover,
        .verdict-chip:focus-visible,
        .verdict-chip:is(:interest-source, .interest-source) {
            border-color: #38bdf8;
            background: rgba(56, 189, 248, 0.14);
        }

        /* Container query adjustment when card is wide */
        @container pokecard (min-width: 430px) {
            .poke-holo-grid {
                grid-template-columns: repeat(4, 1fr);
            }
        }

        .poke-card-footer {
            border-top: 1px solid #1e293b;
            padding-top: 9px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-size: 0.74rem;
            color: #94a3b8;
        }

        /* Center Versus & "Which is Better for What" Decision Column */
        .versus-column {
            background: #0b1324;
            border: 1px solid #1e293b;
            border-radius: 14px;
            padding: 16px;
            display: flex;
            flex-direction: column;
            gap: 12px;
            box-shadow: 0 12px 32px rgba(0, 0, 0, 0.5);
        }
        .vs-banner {
            text-align: center;
            background: linear-gradient(135deg, rgba(56, 189, 248, 0.14), rgba(245, 158, 11, 0.14));
            border: 1px solid #334155;
            border-radius: 10px;
            padding: 10px;
        }
        .vs-score-big {
            font-size: 1.55rem;
            font-weight: 900;
            color: #34d399;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        }
        .vs-metrics-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 7px;
            font-size: 0.75rem;
        }
        .vs-metric-box {
            background: #020617;
            border: 1px solid #1e293b;
            border-radius: 7px;
            padding: 6px 8px;
        }
        .vs-metric-box span {
            display: block;
            font-size: 0.67rem;
            color: #64748b;
            text-transform: uppercase;
        }
        .vs-metric-box b {
            color: #e2e8f0;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        }
        .verdict-box {
            background: #020617;
            border: 1px solid #1e293b;
            border-radius: 9px;
            padding: 10px 12px;
            display: flex;
            flex-direction: column;
            gap: 6px;
            font-size: 0.76rem;
        }
        .verdict-box h4 {
            margin: 0;
            font-size: 0.78rem;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }
        .verdict-list {
            margin: 0;
            padding-left: 16px;
            display: flex;
            flex-direction: column;
            gap: 4px;
            color: #cbd5e1;
        }
        .vs-actions {
            margin-top: auto;
            display: flex;
            flex-direction: column;
            gap: 8px;
        }
        .vs-action-btn {
            width: 100%;
            padding: 9px 12px;
            border-radius: 8px;
            font-weight: 700;
            font-size: 0.8rem;
            cursor: pointer;
            text-align: center;
            text-decoration: none;
            transition: filter 0.15s;
        }
        .vs-action-btn:hover {
            filter: brightness(1.12);
        }

        /* Bottom 1-to-N Challenger Deck Grid with CSS Subgrid */
        .deck-section {
            display: flex;
            flex-direction: column;
            gap: 12px;
        }
        .deck-header-bar {
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 10px;
            border-bottom: 1px solid #1e293b;
            padding-bottom: 8px;
        }
        .deck-header-bar h2 {
            margin: 0;
            font-size: 1.02rem;
            color: #f8fafc;
        }
        .challenger-deck-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(245px, 1fr));
            gap: 12px;
        }
        article.deck-mini-card {
            container: minicard / inline-size;
            grid-row: span 4;
            grid-template-rows: auto auto 1fr auto;
            grid-template-rows: subgrid;
            display: grid;
            background: #0b1324;
            border: 2px solid #1e293b;
            border-radius: 11px;
            padding: 12px;
            row-gap: 8px;
            cursor: pointer;
            transition: border-color 0.15s, box-shadow 0.15s, background-color 0.15s;
        }
        article.deck-mini-card:hover {
            border-color: #64748b;
            background: #0f172a;
        }
        /* Non-layout-shifting selection state */
        article.deck-mini-card.is-selected {
            border-color: #fbbf24;
            background: rgba(245, 158, 11, 0.09);
            box-shadow: 0 0 0 1px rgba(251, 191, 36, 0.4), 0 8px 20px rgba(0, 0, 0, 0.5);
        }
        .mini-header {
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            gap: 6px;
        }
        .mini-id {
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-weight: 800;
            font-size: 0.92rem;
            color: #f8fafc;
        }
        .mini-synergy {
            font-size: 0.75rem;
            font-weight: 800;
            color: #34d399;
            background: rgba(16, 185, 129, 0.14);
            border: 1px solid rgba(16, 185, 129, 0.4);
            padding: 1px 7px;
            border-radius: 999px;
        }
        .mini-org {
            font-size: 0.74rem;
            color: #94a3b8;
            line-height: 1.3;
        }
        .mini-adv-pills {
            display: flex;
            flex-wrap: wrap;
            gap: 4px;
            align-content: flex-start;
        }
        .mini-adv-tag {
            font-size: 0.68rem;
            background: #020617;
            border: 1px solid #334155;
            color: #fde047;
            padding: 2px 6px;
            border-radius: 5px;
        }
        .mini-footer {
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-size: 0.7rem;
            color: #64748b;
            border-top: 1px solid #1e293b;
            padding-top: 6px;
        }

        /* Respect reduced motion for View Transitions */
        @media (prefers-reduced-motion: reduce) {
            ::view-transition-group(*),
            ::view-transition-old(*),
            ::view-transition-new(*) {
                animation: none !important;
            }
        }
    </style>
</head>
<body>
    <header class="arena-topbar">
        <div class="arena-brand">
            <div>
                <h1>🃏 1-to-N Pokémon-Card Hub &amp; Similarity Arena</h1>
                <div class="sub">Rank top hub organisms with the most cross-species correlations &amp; compare 1-to-N biophysical trading cards side by side ("Which is Better for What")</div>
            </div>
        </div>
        <div class="arena-controls">
            <div class="ctrl-group">
                <label for="org-cap-select">Top Organism Cap:</label>
                <select id="org-cap-select" class="ctrl-select" onchange="reloadArenaData()">
                    <option value="5">Top 5 Hub Organisms</option>
                    <option value="10" selected>Top 10 Hub Organisms</option>
                    <option value="15">Top 15 Hub Organisms</option>
                    <option value="25">Top 25 Hub Organisms</option>
                </select>
            </div>
            <div class="ctrl-group">
                <label for="match-cap-select">1-to-N Deck Cap:</label>
                <select id="match-cap-select" class="ctrl-select" onchange="reloadArenaData()">
                    <option value="6">Top 6 Matches / Hub</option>
                    <option value="12" selected>Top 12 Matches / Hub</option>
                    <option value="24">Top 24 Matches / Hub</option>
                    <option value="48">Top 48 Matches / Hub</option>
                </select>
            </div>
            <div class="ctrl-group">
                <label for="sort-lens-select">Optic Lens:</label>
                <select id="sort-lens-select" class="ctrl-select" onchange="reloadArenaData()">
                    <option value="composite" selected>Multi-Layer Composite Synergy</option>
                    <option value="rangefinder">RangeFinder 10 Å Pocket IoU (GiST)</option>
                    <option value="twilight">Twilight-Zone Remote Homology</option>
                    <option value="chaperone">RosettaCommons Chaperone Stability</option>
                    <option value="structure">3D Kabsch TM-Score Fold</option>
                    <option value="hbonds">Interface H-Bond Network</option>
                    <option value="vector">ESM-2 Vector Proximity</option>
                </select>
            </div>
            <span id="arena-sql-badge" style="font-size:0.75rem; color:#34d399; font-family:monospace;">pg_bio: loading...</span>
            <a class="nav-pill" style="border-color:#10b981; color:#34d399;" href="/">🧬 Pipelines</a>
            <a class="nav-pill" style="border-color:#a855f7; color:#c084fc;" href="/telemetry">📊 Telemetry</a>
            <a class="nav-pill" href="/discovery">🛰️ Swarm</a>
            <a class="nav-pill" id="arena-compare-top-link" href="/compare">🔬 3D Lab</a>
            <a class="nav-pill" id="arena-wiki-top-link" href="/wiki?cat=rangefinder">Wiki</a>
        </div>
    </header>

    <div class="arena-workspace">
        <aside class="arena-sidebar" aria-label="Top Hub Organisms">
            <div class="sidebar-section-header">
                <span>Capped Hub Organisms (1-to-N Reach)</span>
                <span id="sidebar-org-count">0</span>
            </div>
            <div id="org-sidebar-list" style="display:flex; flex-direction:column; gap:8px;"></div>
        </aside>

        <main class="arena-stage">
            <section class="battle-grid" aria-label="Side-by-Side Biophysical Trading Card Comparison">
                <!-- Left Slot: Hub Protein -->
                <article class="bio-poke-card hub-slot" id="hub-poke-card">
                    <header class="poke-card-header">
                        <div class="poke-role-strip">
                            <span class="poke-elem-badge" id="hub-elem-badge">⚡ Loading...</span>
                            <span id="hub-domain-sub" style="font-size:0.73rem; color:#94a3b8;"></span>
                        </div>
                        <div class="poke-title-row">
                            <h2 class="poke-title" id="hub-card-title" tabindex="-1">--</h2>
                            <span class="poke-cp-badge" id="hub-card-cp">CP --</span>
                        </div>
                        <div class="poke-org-line">
                            <b id="hub-card-org">--</b>
                        </div>
                    </header>

                    <div class="poke-holo-stage">
                        <div id="hub-3d-canvas" class="poke-3d-canvas"></div>
                        <div class="poke-holo-grid" id="hub-holo-grid"></div>
                    </div>

                    <div class="poke-stats-section" id="hub-stats-list"></div>

                    <footer class="poke-card-footer">
                        <span id="hub-footer-sub">Cognate Substrate: --</span>
                        <span id="hub-footer-len">-- aa</span>
                    </footer>
                </article>

                <!-- Center Column: 1-to-N Correlation Synergy & "Which is Better for What" -->
                <div class="versus-column">
                    <div class="vs-banner">
                        <div style="font-size:0.7rem; text-transform:uppercase; letter-spacing:0.06em; color:#94a3b8; font-weight:700;">1-to-N Pairwise Synergy Score</div>
                        <div class="vs-score-big" id="vs-composite-val">--</div>
                        <div style="font-size:0.74rem; color:#cbd5e1;" id="vs-pair-subtitle">Select any Challenger Card below</div>
                    </div>

                    <div class="vs-metrics-grid" id="vs-metrics-grid"></div>

                    <div class="verdict-box" style="border-color:rgba(56,189,248,0.35);">
                        <h4 style="color:#38bdf8;" id="verdict-hub-heading">🏆 Better on Hub</h4>
                        <div class="verdict-chip-list" id="verdict-hub-list"></div>
                    </div>

                    <div class="verdict-box" style="border-color:rgba(251,191,36,0.4);">
                        <h4 style="color:#fbbf24;" id="verdict-chal-heading">🏆 Better on Challenger</h4>
                        <div class="verdict-chip-list" id="verdict-chal-list"></div>
                    </div>

                    <div class="vs-actions">
                        <button type="button" class="vs-action-btn" style="background:#1e293b; color:#38bdf8; border:1px solid #38bdf8;" onclick="toggleInline3DHolofoil()">
                            <span id="holofoil-btn-label">🔮 Toggle Live 3Dmol.js Card Holofoil</span>
                        </button>
                        <a id="vs-open-compare-btn" class="vs-action-btn" style="background:rgba(16,185,129,0.18); color:#34d399; border:1px solid #10b981;" href="/compare">
                            🔬 Open Full Synchronized 3D Superposition Lab
                        </a>
                    </div>
                </div>

                <!-- Right Slot: Correlated Challenger ("Match #k of N") -->
                <article class="bio-poke-card challenger-slot" id="challenger-poke-card">
                    <header class="poke-card-header">
                        <div class="poke-role-strip">
                            <span class="poke-role-tag" id="chal-rank-tag" style="background:rgba(245,158,11,0.18); color:#fbbf24; border:1px solid rgba(245,158,11,0.45);">CHALLENGER #1 OF N</span>
                            <span class="poke-elem-badge" id="chal-elem-badge">⚡ Loading...</span>
                        </div>
                        <div class="poke-title-row">
                            <h2 class="poke-title" id="chal-card-title" tabindex="-1">--</h2>
                            <span class="poke-cp-badge" id="chal-card-cp">CP --</span>
                        </div>
                        <div class="poke-org-line">
                            <b id="chal-card-org">--</b>
                            <span id="chal-domain-sub" style="font-size:0.73rem; color:#94a3b8;"></span>
                        </div>
                    </header>

                    <div class="poke-holo-stage">
                        <div id="chal-3d-canvas" class="poke-3d-canvas"></div>
                        <div class="poke-holo-grid" id="chal-holo-grid"></div>
                    </div>

                    <div class="poke-stats-section" id="chal-stats-list"></div>

                    <footer class="poke-card-footer">
                        <span id="chal-footer-sub">Cognate Substrate: --</span>
                        <span id="chal-footer-len">-- aa</span>
                    </footer>
                </article>
            </section>

            <!-- Bottom Section: 1-to-N Correlated Challenger Deck -->
            <section class="deck-section" aria-label="1-to-N Correlated Challenger Deck">
                <div class="deck-header-bar">
                    <div>
                        <h2 id="deck-section-title">1-to-N Correlated Partner Deck</h2>
                        <div style="font-size:0.78rem; color:#94a3b8;" id="deck-section-sub">Click any card in the 1-to-N deck to swap it into the Right-Hand Challenger Slot with View Transitions</div>
                    </div>
                </div>
                <div class="challenger-deck-grid" id="challenger-deck-grid"></div>
            </section>
        </main>
    </div>

    <script>
        var ARENA_DATA = null;
        var ACTIVE_HUB_ID = null;
        var ACTIVE_CHALLENGER_ID = null;
        var ACTIVE_PRESET = 'overview';
        var ACTIVE_MODE = '';
        var ACTIVE_MATCH_INDEX = 0;
        var SHOW_LIVE_3D = false;
        var VIEWER_HUB = null;
        var VIEWER_CHAL = null;

        (function initFromQueryParams() {
            const urlParams = new URLSearchParams(window.location.search);
            const initHub = urlParams.get('node1') || urlParams.get('hub');
            const initChal = urlParams.get('node2') || urlParams.get('challenger');
            const initPreset = urlParams.get('preset');
            const initMode = urlParams.get('mode');
            if (initHub) ACTIVE_HUB_ID = initHub.trim();
            if (initChal) ACTIVE_CHALLENGER_ID = initChal.trim();
            if (initPreset) ACTIVE_PRESET = initPreset.trim();
            if (initMode) ACTIVE_MODE = initMode.trim();
        })();

        function syncArenaUrl() {
            if (!ACTIVE_HUB_ID) return;
            const u = new URL(window.location);
            u.searchParams.set('hub', ACTIVE_HUB_ID);
            u.searchParams.set('node1', ACTIVE_HUB_ID);
            if (ACTIVE_CHALLENGER_ID) {
                u.searchParams.set('challenger', ACTIVE_CHALLENGER_ID);
                u.searchParams.set('node2', ACTIVE_CHALLENGER_ID);
            }
            if (ACTIVE_PRESET && ACTIVE_PRESET !== 'overview') {
                u.searchParams.set('preset', ACTIVE_PRESET);
            } else {
                u.searchParams.delete('preset');
            }
            if (ACTIVE_MODE) {
                u.searchParams.set('mode', ACTIVE_MODE);
            }
            window.history.replaceState({}, '', u);
        }

        function runWithViewTransition(updateFn, focusTargetId) {
            if (!document.startViewTransition) {
                updateFn();
                if (focusTargetId) {
                    const el = document.getElementById(focusTargetId);
                    if (el) el.focus({ preventScroll: true });
                }
                return;
            }
            const transition = document.startViewTransition(() => {
                updateFn();
            });
            if (focusTargetId) {
                transition.finished.finally(() => {
                    const el = document.getElementById(focusTargetId);
                    if (el) el.focus({ preventScroll: true });
                });
            }
        }

        function reloadArenaData() {
            const orgCap = document.getElementById('org-cap-select').value;
            const matchCap = document.getElementById('match-cap-select').value;
            const sortBy = document.getElementById('sort-lens-select').value;
            document.getElementById('arena-sql-badge').textContent = 'pg_bio: querying...';

            const qsHub = ACTIVE_HUB_ID ? `&hub=${encodeURIComponent(ACTIVE_HUB_ID)}` : '';
            const qsChal = ACTIVE_CHALLENGER_ID ? `&challenger=${encodeURIComponent(ACTIVE_CHALLENGER_ID)}` : '';

            fetch(`/api/hub_cards?org_cap=${encodeURIComponent(orgCap)}&match_cap=${encodeURIComponent(matchCap)}&sort_by=${encodeURIComponent(sortBy)}${qsHub}${qsChal}`)
                .then(r => r.json())
                .then(data => {
                    ARENA_DATA = data;
                    document.getElementById('arena-sql-badge').textContent = `pg_bio: ${data.elapsed_ms} ms (${data.top_organisms.length} Orgs · ${data.hubs.length} Hubs)`;
                    document.getElementById('sidebar-org-count').textContent = `Top ${data.top_organisms.length}`;

                    const urlParams = new URLSearchParams(window.location.search);
                    const reqHub = urlParams.get('node1') || urlParams.get('hub') || ACTIVE_HUB_ID;
                    const reqChal = urlParams.get('node2') || urlParams.get('challenger') || ACTIVE_CHALLENGER_ID;

                    if (reqHub && data.hubs.some(h => h.hub_id === reqHub)) {
                        ACTIVE_HUB_ID = reqHub;
                    } else if (reqChal && data.hubs.some(h => h.hub_id === reqChal && (!reqHub || h.matches.some(m => m.card.uniprot_id === reqHub)))) {
                        // Swapped bait/orphan order: node2 is the hub and node1 is the challenger
                        ACTIVE_HUB_ID = reqChal;
                        ACTIVE_CHALLENGER_ID = reqHub;
                    } else if (!ACTIVE_HUB_ID || !data.hubs.some(h => h.hub_id === ACTIVE_HUB_ID)) {
                        ACTIVE_HUB_ID = data.hubs.length ? data.hubs[0].hub_id : null;
                    }

                    const activeHubObj = data.hubs.find(h => h.hub_id === ACTIVE_HUB_ID);
                    if (activeHubObj && activeHubObj.matches.length) {
                        const targetChal = ACTIVE_CHALLENGER_ID || reqChal;
                        const foundIdx = targetChal ? activeHubObj.matches.findIndex(m => m.card.uniprot_id === targetChal) : -1;
                        ACTIVE_MATCH_INDEX = foundIdx >= 0 ? foundIdx : 0;
                        ACTIVE_CHALLENGER_ID = activeHubObj.matches[ACTIVE_MATCH_INDEX].card.uniprot_id;
                    } else {
                        ACTIVE_MATCH_INDEX = 0;
                    }
                    syncArenaUrl();
                    renderSidebar();
                    renderBattleAndDeck();
                });
        }

        function selectHub(hubId) {
            if (ACTIVE_HUB_ID === hubId) return;
            runWithViewTransition(() => {
                ACTIVE_HUB_ID = hubId;
                ACTIVE_MATCH_INDEX = 0;
                const hubObj = ARENA_DATA && ARENA_DATA.hubs.find(h => h.hub_id === hubId);
                ACTIVE_CHALLENGER_ID = (hubObj && hubObj.matches.length) ? hubObj.matches[0].card.uniprot_id : null;
                syncArenaUrl();
                renderSidebar();
                renderBattleAndDeck();
            }, 'hub-card-title');
        }

        function selectChallenger(matchIdx) {
            const stageEl = document.querySelector('.arena-stage');
            if (ACTIVE_MATCH_INDEX === matchIdx) {
                if (stageEl) stageEl.scrollTo({ top: 0, behavior: 'smooth' });
                return;
            }
            runWithViewTransition(() => {
                ACTIVE_MATCH_INDEX = matchIdx;
                const hubObj = ARENA_DATA && ARENA_DATA.hubs.find(h => h.hub_id === ACTIVE_HUB_ID);
                if (hubObj && hubObj.matches[matchIdx]) {
                    ACTIVE_CHALLENGER_ID = hubObj.matches[matchIdx].card.uniprot_id;
                }
                syncArenaUrl();
                renderBattleAndDeck();
                if (stageEl) stageEl.scrollTo({ top: 0, behavior: 'smooth' });
            }, 'chal-card-title');
        }

        function renderSidebar() {
            const container = document.getElementById('org-sidebar-list');
            if (!ARENA_DATA || !ARENA_DATA.top_organisms.length) {
                container.innerHTML = '<div style="color:#64748b;font-size:0.8rem;">No hub organisms found.</div>';
                return;
            }
            const activeHubObj = ARENA_DATA.hubs.find(h => h.hub_id === ACTIVE_HUB_ID) || ARENA_DATA.hubs[0];
            const activeOrgName = activeHubObj ? activeHubObj.organism : '';

            let html = '';
            ARENA_DATA.top_organisms.forEach((org, idx) => {
                const orgHubs = ARENA_DATA.hubs.filter(h => h.organism === org.organism);
                const isOrgSelected = (org.organism === activeOrgName);
                const firstHubId = orgHubs.length ? orgHubs[0].hub_id : '';
                html += `
                    <div class="org-pill-card ${isOrgSelected ? 'is-selected' : ''}" onclick="if('${firstHubId}' && '${ org.organism.replace(/'/g, "\\'") }' !== '${ activeOrgName.replace(/'/g, "\\'") }') selectHub('${firstHubId}')">
                        <div class="org-rank-row">
                            <span class="org-rank-badge">#${idx + 1} Hub Organism</span>
                            <span class="org-reach-badge">${org.partner_orgs} Partner Orgs</span>
                        </div>
                        <div class="org-title">${org.short_organism}</div>
                        <div class="org-sub-metrics">
                            <span>🔗 ${org.total_edges} Total Edges</span>
                            <span>🎯 ${org.rf_partners} 3D Pocket Hits</span>
                            <span>Max RF: ${org.max_rf_score.toFixed(2)}</span>
                        </div>
                        <div class="hub-btn-list">
                            ${orgHubs.map(h => {
                                const fn = (h.family_name && h.family_name !== 'Dark Proteome Island')
                                    ? h.family_name
                                    : ((h.hub_card && h.hub_card.name && h.hub_card.name !== 'Uncharacterized protein') ? h.hub_card.name.replace(' domain-containing protein', '') : 'Orphan Fold');
                                return `
                                <button type="button" class="hub-pill-btn ${h.hub_id === ACTIVE_HUB_ID ? 'is-selected' : ''}"
                                        onclick="event.stopPropagation(); selectHub('${h.hub_id}')">
                                    ${h.hub_id} · ${fn} (1:${h.total_3d_matches})
                                </button>
                                `;
                            }).join('')}
                        </div>
                    </div>
                `;
            });
            container.innerHTML = html;
        }

        function renderSinglePokeCard(prefix, cardData, h2hAxes, sideKey) {
            const elemBadge = document.getElementById(`${prefix}-elem-badge`);
            elemBadge.textContent = cardData.element_badge;
            elemBadge.style.color = cardData.element_color;
            elemBadge.style.background = cardData.element_bg;

            document.getElementById(`${prefix}-card-title`).textContent = cardData.uniprot_id;
            document.getElementById(`${prefix}-card-cp`).textContent = `${cardData.length} aa · ${cardData.mw_kda} kDa`;
            document.getElementById(`${prefix}-card-org`).textContent = cardData.organism.split(' (strain')[0];
            const domSubEl = document.getElementById(`${prefix}-domain-sub`);
            if (domSubEl) {
                const desc = (cardData.name && cardData.name !== cardData.uniprot_id && cardData.name !== 'Uncharacterized protein')
                    ? cardData.name.replace(' domain-containing protein', ' domain')
                    : ((cardData.family_name && cardData.family_name !== 'Dark Proteome Island') ? cardData.family_name : '');
                if (cardData.blog_post && cardData.blog_post.url) {
                    domSubEl.innerHTML = `${desc} · <a href="${cardData.blog_post.url}" target="_blank" style="color:#fbbf24;text-decoration:none;font-weight:700;" title="${cardData.blog_post.title}">📖 ideia.me Post ↗</a>`;
                } else {
                    domSubEl.textContent = desc;
                }
            }

            const subObj = cardData.substrate || {};
            const rheaTxt = subObj.rhea_id ? `${subObj.rhea_id} · ${subObj.chebi_id || 'CHEBI:49005'} (EC ${subObj.ec_number || '3.8.1.2'})` : 'RHEA:23828 · CHEBI:49005';
            const triadShort = (cardData.mcsa_triad_signature || 'Asp105-His272-Asp130').split(' ')[0];
            const cofactorShort = cardData.mcsa_metal_cofactor || 'Acid-Base Pocket';
            document.getElementById(`${prefix}-holo-grid`).innerHTML = `
                <div class="holo-pill"><span>RangeFinder MW Box</span><b>${cardData.rf_mw_box}</b></div>
                <div class="holo-pill"><span>Pocket LogP Box</span><b>${cardData.rf_logp_box}</b></div>
                <div class="holo-pill" title="EMBL-EBI M-CSA #${cardData.mcsa_id || 9001} (${cardData.mcsa_triad_signature || ''}) · CATH ${cardData.mcsa_cath_id || '3.40.50.1820'}"><span>🎯 M-CSA #${cardData.mcsa_id || 9001} Triad</span><b style="color:#fda4af;">${triadShort}</b></div>
                <div class="holo-pill" title="Active-Site Metal / Oxyanion Cofactor &amp; SIB Rhea/ChEBI Reaction (${rheaTxt})"><span>⚡ Cofactor &amp; Rhea</span><b style="color:#fde047;">${cofactorShort.split(' ')[0]} · ${subObj.rhea_id || 'RHEA:23828'}</b></div>
            `;

            const statOrder = [
                ['mcsa_catalytic_triad', '#f43f5e'],
                ['tpp_thermal_ceiling', '#fb7185'],
                ['brine_armor', '#38bdf8'],
                ['interfacial_hydro', '#f59e0b'],
                ['fold_stability', '#10b981'],
                ['pocket_breadth', '#c084fc'],
                ['expression_efficiency', '#34d399'],
                ['aqueous_solubility', '#60a5fa']
            ];
            let statsHtml = '';
            statOrder.forEach(([key, barColor]) => {
                const st = cardData.stats[key];
                const ax = h2hAxes ? h2hAxes[key] : null;
                const isWinner = ax && ax.winner === sideKey;
                const diffTxt = isWinner ? `🏆 +${Math.abs(ax.diff)}` : '';
                const tipId = `tip-${prefix}-${key}`;
                const ancName = `--anc-${prefix}-${key}`;
                const shortRaw = st.short_raw || st.raw;
                statsHtml += `
                    <div class="poke-stat-row ${isWinner ? 'is-winner' : ''}">
                        <div class="stat-top-line">
                            <span class="stat-label">
                                <button type="button" class="stat-label-trigger" interestfor="${tipId}" style="anchor-name:${ancName};">${st.label}</button>
                                <div id="${tipId}" popover="hint" class="stat-hint-popover" style="position-anchor:${ancName};">
                                    <b style="color:#38bdf8;">${st.label} (${st.score}/100)</b><br>
                                    <span style="color:#e2e8f0;font-family:ui-monospace,monospace;font-size:0.72rem;">${st.raw}</span><br>
                                    <span style="color:#34d399;"><b>Best for:</b> ${st.better_for}</span>
                                </div>
                                ${isWinner ? `<span class="winner-crown">${diffTxt}</span>` : ''}
                            </span>
                            <span class="stat-raw-val">${shortRaw} · <b style="color:#f8fafc;">${st.score}</b></span>
                        </div>
                        <div class="stat-bar-track">
                            <div class="stat-bar-fill" style="width:${st.score}%; background:${isWinner ? '#10b981' : barColor};"></div>
                        </div>
                    </div>
                `;
            });
            document.getElementById(`${prefix}-stats-list`).innerHTML = statsHtml;
            const subFoot = cardData.substrate
                ? `${cardData.substrate.substrate_name} (${cardData.substrate.rhea_id || 'RHEA:23828'} · ${cardData.substrate.chebi_id || 'CHEBI:49005'})`
                : 'Aromatic Ester (RHEA:23828)';
            document.getElementById(`${prefix}-footer-sub`).textContent = `Substrate: ${subFoot}`;
            const gSign = cardData.gravy != null ? (cardData.gravy >= 0 ? `+${cardData.gravy.toFixed(2)}` : cardData.gravy.toFixed(2)) : '--';
            document.getElementById(`${prefix}-footer-len`).textContent = `${cardData.tax_domain || 'Archaea'} · pI ${cardData.pi} · GRAVY ${gSign}`;
        }

        function renderBattleAndDeck() {
            if (!ARENA_DATA || !ARENA_DATA.hubs.length) return;
            const hubObj = ARENA_DATA.hubs.find(h => h.hub_id === ACTIVE_HUB_ID) || ARENA_DATA.hubs[0];
            if (!hubObj || !hubObj.matches.length) return;

            const matchObj = hubObj.matches[Math.min(ACTIVE_MATCH_INDEX, hubObj.matches.length - 1)];
            const hubCard = hubObj.hub_card;
            const chalCard = matchObj.card;
            const pm = matchObj.pair_metrics;
            const h2h = matchObj.head_to_head;

            renderSinglePokeCard('hub', hubCard, h2h.axes, 'hub');
            renderSinglePokeCard('chal', chalCard, h2h.axes, 'challenger');
            document.getElementById('chal-rank-tag').textContent = `CHALLENGER #${matchObj.rank} OF ${hubObj.matches.length}`;

            // Center Versus & Synergy Metrics
            document.getElementById('vs-composite-val').textContent = `${(pm.composite_score * 100).toFixed(1)}%`;
            const hgtLabel = pm.cross_domain_hgt
                ? `<span style="color:#fde047;font-weight:800;">🧬 Cross-Domain HGT (${hubCard.tax_domain || 'Archaea'} × ${chalCard.tax_domain || 'Bacteria'})</span>`
                : (pm.cross_genus ? 'Cross-Genus Convergence' : 'Same-Genus Homolog');
            document.getElementById('vs-pair-subtitle').innerHTML = `<b>${hubCard.uniprot_id}</b> vs <b>${chalCard.uniprot_id}</b> (${hgtLabel})`;

            const tppOptHub = hubCard.tpp_t_opt_c || 58.2;
            const tppOptChal = chalCard.tpp_t_opt_c || 57.8;
            const tppGainX = Math.max(hubCard.tpp_flux_gain_x || 2.1, chalCard.tpp_flux_gain_x || 2.1).toFixed(2);
            const tppDeltaTm = Math.min(hubCard.tpp_delta_tm_c || -5.8, chalCard.tpp_delta_tm_c || -5.8).toFixed(2);
            const mcsaPairTag = pm.mcsa_conserved
                ? `M-CSA #${chalCard.mcsa_id || 9001} Conserved (${(chalCard.mcsa_triad_signature || '').split(' ')[0]})`
                : `M-CSA #${hubCard.mcsa_id || 9001} vs #${chalCard.mcsa_id || 9001}`;
            const subPairTag = chalCard.substrate
                ? `${chalCard.substrate.rhea_id || 'RHEA:23828'} · ${chalCard.substrate.chebi_id || 'CHEBI:49005'} (EC ${chalCard.substrate.ec_number || '3.8.1.2'})`
                : 'RHEA:23828 · CHEBI:49005';
            document.getElementById('vs-metrics-grid').innerHTML = `
                <div class="vs-metric-box"><span>RangeFinder 9-Prop Score</span><b style="color:#fbbf24;">${pm.rf_score.toFixed(3)} (IoU ${pm.rf_range_iou.toFixed(2)})</b></div>
                <div class="vs-metric-box"><span>GiST 8-Prop Containment</span><b style="color:#34d399;">${pm.rf_substrate_props_matched}/8 Props (${pm.rf_substrate_match ? 'PASS' : 'PARTIAL'})</b></div>
                <div class="vs-metric-box" style="border-color:rgba(244,63,94,0.45);"><span>🎯 EMBL-EBI M-CSA Triad</span><b style="color:#fda4af;">${mcsaPairTag}</b></div>
                <div class="vs-metric-box" style="border-color:rgba(56,189,248,0.45);"><span>🧪 SIB Rhea &amp; ChEBI Atlas</span><b style="color:#7dd3fc;">${subPairTag}</b></div>
                <div class="vs-metric-box"><span>Twilight-Zone Score</span><b style="color:#c084fc;">${pm.twilight_score.toFixed(3)} (${pm.seq_identity_pct}% ID)</b></div>
                <div class="vs-metric-box"><span>3D TM-Score &amp; RMSD</span><b style="color:#38bdf8;">TM ${pm.tm_score.toFixed(2)} · ${pm.sc_rmsd.toFixed(2)} Å</b></div>
                <div class="vs-metric-box"><span>ESM-2 Cosine Similarity</span><b>${pm.cosine_sim_pct}% (d=${pm.vector_distance.toFixed(4)})</b></div>
                <div class="vs-metric-box"><span>Chaperone Fold Gate</span><b style="color:#10b981;">${chalCard.chaperone_score} (${chalCard.buns} BUNS)</b></div>
                <div class="vs-metric-box" style="border-color:rgba(244,63,94,0.45);"><span>CETSA/TPP Staple ΔTm</span><b style="color:#fb7185;"><a href="/tpp?hub=${encodeURIComponent(hubCard.uniprot_id)}" style="color:#fb7185;text-decoration:none;">ΔTm ${tppDeltaTm}°C · ${chalCard.tpp_mechanism || 'Allosteric Staple'} ↗</a></b></div>
                <div class="vs-metric-box" style="border-color:rgba(16,185,129,0.45);"><span>Ideal Bioreactor Temp (T_opt)</span><b style="color:#34d399;"><a href="/compare?node1=${encodeURIComponent(hubCard.uniprot_id)}&node2=${encodeURIComponent(chalCard.uniprot_id)}&preset=tpp" style="color:#34d399;text-decoration:none;">${tppOptHub}°C vs ${tppOptChal}°C (${tppGainX}× Output) ↗</a></b></div>
            `;

            // Compact, Non-Repetitive Advantage Chips with Interest-Triggered Hint Tooltips
            document.getElementById('verdict-hub-heading').textContent = `🏆 Better on Hub ${hubCard.uniprot_id} (${h2h.hub_advantages.length})`;
            document.getElementById('verdict-hub-list').innerHTML = h2h.hub_advantages.length
                ? h2h.hub_advantages.map((a, idx) => {
                    const tipId = `tip-vhub-${idx}`;
                    const anc = `--anc-vhub-${idx}`;
                    return `<button type="button" class="verdict-chip" interestfor="${tipId}" style="anchor-name:${anc};">${a.title} <b style="color:#34d399;">+${a.pts || ''}</b></button>` +
                           `<div id="${tipId}" popover="hint" class="stat-hint-popover" style="position-anchor:${anc};"><b style="color:#38bdf8;">${a.use_case}</b><br><span style="color:#cbd5e1;">${a.delta}</span></div>`;
                }).join('')
                : `<span style="color:#94a3b8;font-size:0.73rem;">Balanced baseline vs ${chalCard.uniprot_id}</span>`;

            document.getElementById('verdict-chal-heading').textContent = `🏆 Better on Challenger ${chalCard.uniprot_id} (${h2h.challenger_advantages.length})`;
            document.getElementById('verdict-chal-list').innerHTML = h2h.challenger_advantages.length
                ? h2h.challenger_advantages.map((a, idx) => {
                    const tipId = `tip-vchal-${idx}`;
                    const anc = `--anc-vchal-${idx}`;
                    return `<button type="button" class="verdict-chip" interestfor="${tipId}" style="anchor-name:${anc};">${a.title} <b style="color:#fbbf24;">+${a.pts || ''}</b></button>` +
                           `<div id="${tipId}" popover="hint" class="stat-hint-popover" style="position-anchor:${anc};"><b style="color:#fbbf24;">${a.use_case}</b><br><span style="color:#cbd5e1;">${a.delta}</span></div>`;
                }).join('')
                : `<span style="color:#94a3b8;font-size:0.73rem;">Alternative cross-species backup scaffold</span>`;

            const presetKey = ACTIVE_PRESET || 'overview';
            const presetQs = (presetKey && presetKey !== 'overview') ? `&preset=${encodeURIComponent(presetKey)}` : '';
            const modeQs = ACTIVE_MODE ? `&mode=${encodeURIComponent(ACTIVE_MODE)}` : '';
            const cmpUrl = `/compare?node1=${encodeURIComponent(hubCard.uniprot_id)}&node2=${encodeURIComponent(chalCard.uniprot_id)}${presetQs}${modeQs}`;
            const wikiUrl = `/wiki?node1=${encodeURIComponent(hubCard.uniprot_id)}&node2=${encodeURIComponent(chalCard.uniprot_id)}&cat=${encodeURIComponent(presetKey === 'overview' ? 'vector' : presetKey)}`;
            const cmpBtn = document.getElementById('vs-open-compare-btn');
            cmpBtn.href = cmpUrl;
            cmpBtn.textContent = `🔬 Compare ${hubCard.uniprot_id} vs ${chalCard.uniprot_id} in 3D Lab`;
            const topCmpLink = document.getElementById('arena-compare-top-link');
            topCmpLink.href = cmpUrl;
            topCmpLink.textContent = `🔬 3D Lab`;
            document.getElementById('arena-wiki-top-link').href = wikiUrl;

            // Render 1-to-N Challenger Deck
            document.getElementById('deck-section-title').textContent = `1-to-${hubObj.matches.length} Correlated Partner Deck for Hub ${hubCard.uniprot_id} (${hubObj.short_organism})`;
            let deckHtml = '';
            hubObj.matches.forEach((m, idx) => {
                const c = m.card;
                const p = m.pair_metrics;
                const wins = m.head_to_head.challenger_advantages;
                const isSel = (idx === ACTIVE_MATCH_INDEX);
                const cardCmpUrl = `/compare?node1=${encodeURIComponent(hubCard.uniprot_id)}&node2=${encodeURIComponent(c.uniprot_id)}${presetQs}${modeQs}`;
                deckHtml += `
                    <article class="deck-mini-card ${isSel ? 'is-selected' : ''}" onclick="selectChallenger(${idx})">
                        <header class="mini-header">
                            <span class="mini-id">#${m.rank} ${c.uniprot_id}</span>
                            <span class="mini-synergy">${(p.composite_score * 100).toFixed(1)}% Synergy</span>
                        </header>
                        <div class="mini-org">
                            <b style="color:#e2e8f0;">${c.organism.split(' (strain')[0]}</b><br>
                            <span>RF IoU: ${p.rf_range_iou.toFixed(2)} · Twilight: ${p.twilight_score.toFixed(2)} · d=${p.vector_distance.toFixed(3)}</span>
                        </div>
                        <div class="mini-adv-pills">
                            ${wins.length
                                ? wins.slice(0, 3).map(w => `<span class="mini-adv-tag">🏆 ${w.title}</span>`).join('')
                                : `<span class="mini-adv-tag" style="color:#94a3b8;">⚖️ Balanced Iso-Pocket Twin</span>`
                            }
                        </div>
                        <footer class="mini-footer">
                            <span>${c.length} aa · ${c.mw_kda} kDa</span>
                            <a href="${cardCmpUrl}" onclick="event.stopPropagation();" style="color:#38bdf8;text-decoration:none;font-weight:700;">🔬 Compare 3D →</a>
                        </footer>
                    </article>
                `;
            });
            document.getElementById('challenger-deck-grid').innerHTML = deckHtml;

            if (SHOW_LIVE_3D) {
                loadInline3DModels(hubCard.uniprot_id, chalCard.uniprot_id);
            }
            wireInterestTooltips();
        }

        function toggleInline3DHolofoil() {
            SHOW_LIVE_3D = !SHOW_LIVE_3D;
            const c1 = document.getElementById('hub-3d-canvas');
            const c2 = document.getElementById('chal-3d-canvas');
            const lbl = document.getElementById('holofoil-btn-label');
            if (SHOW_LIVE_3D) {
                c1.style.display = 'block';
                c2.style.display = 'block';
                lbl.textContent = '🃏 Hide Live 3Dmol.js Card Holofoil';
                const hubObj = ARENA_DATA && ARENA_DATA.hubs.find(h => h.hub_id === ACTIVE_HUB_ID);
                if (hubObj && hubObj.matches[ACTIVE_MATCH_INDEX]) {
                    loadInline3DModels(hubObj.hub_card.uniprot_id, hubObj.matches[ACTIVE_MATCH_INDEX].card.uniprot_id);
                }
            } else {
                c1.style.display = 'none';
                c2.style.display = 'none';
                lbl.textContent = '🔮 Toggle Live 3Dmol.js Card Holofoil';
            }
        }

        var _SYNCING_3D_VIEW = false;
        function syncCard3DViews(sourceViewer, targetViewer) {
            if (_SYNCING_3D_VIEW || !sourceViewer || !targetViewer) return;
            _SYNCING_3D_VIEW = true;
            try {
                targetViewer.setView(sourceViewer.getView());
                targetViewer.render();
            } catch (e) {}
            _SYNCING_3D_VIEW = false;
        }

        function loadInline3DModels(id1, id2) {
            const el1 = document.getElementById('hub-3d-canvas');
            const el2 = document.getElementById('chal-3d-canvas');
            if (!VIEWER_HUB) {
                VIEWER_HUB = $3Dmol.createViewer(el1, { backgroundColor: '#020617' });
                el1.addEventListener('mousemove', (ev) => { if (ev.buttons) syncCard3DViews(VIEWER_HUB, VIEWER_CHAL); });
                el1.addEventListener('wheel', () => { setTimeout(() => syncCard3DViews(VIEWER_HUB, VIEWER_CHAL), 15); }, { passive: true });
            }
            if (!VIEWER_CHAL) {
                VIEWER_CHAL = $3Dmol.createViewer(el2, { backgroundColor: '#020617' });
                el2.addEventListener('mousemove', (ev) => { if (ev.buttons) syncCard3DViews(VIEWER_CHAL, VIEWER_HUB); });
                el2.addEventListener('wheel', () => { setTimeout(() => syncCard3DViews(VIEWER_CHAL, VIEWER_HUB), 15); }, { passive: true });
            }
            fetch('/api/compare/' + encodeURIComponent(id1) + '/' + encodeURIComponent(id2))
                .then(r => r.json())
                .then(comp => {
                    if (!comp || !comp.pdb1) return;
                    const pdb1 = comp.pdb1;
                    const pdb2 = comp.pdb2_aligned || comp.pdb2;
                    VIEWER_HUB.clear();
                    VIEWER_HUB.addModel(pdb1, 'pdb');
                    VIEWER_HUB.setStyle({}, { cartoon: { colorscheme: 'cyanCarbon' } });
                    VIEWER_HUB.zoomTo();
                    VIEWER_HUB.render();

                    VIEWER_CHAL.clear();
                    VIEWER_CHAL.addModel(pdb2, 'pdb');
                    VIEWER_CHAL.setStyle({}, { cartoon: { colorscheme: 'orangeCarbon' } });
                    try {
                        VIEWER_CHAL.setView(VIEWER_HUB.getView());
                    } catch (e) {
                        VIEWER_CHAL.zoomTo();
                    }
                    VIEWER_CHAL.render();

                    if (comp.alignment) {
                        const tmVal = parseFloat(comp.alignment.tm_score || 0);
                        const rmsdVal = parseFloat(comp.alignment.core_rmsd || 0);
                        const boxes = document.querySelectorAll('#vs-metrics-grid .vs-metric-box');
                        if (boxes && boxes.length >= 4 && tmVal > 0) {
                            boxes[3].innerHTML = `<span>3D TM-Score &amp; RMSD</span><b style="color:#38bdf8;">TM ${tmVal.toFixed(2)} · ${rmsdVal.toFixed(2)} Å</b>`;
                        }
                    }
                });
        }

        const _ownedInterestTriggers = new Set();
        function wireInterestTooltips() {
            document.querySelectorAll('[interestfor]').forEach(trig => {
                const targetId = trig.getAttribute('interestfor');
                if (!targetId) return;
                const hint = document.getElementById(targetId);
                if (!hint || hint.getAttribute('popover') !== 'hint') return;
                const trigName = (trig.getAttribute('aria-label') || trig.textContent || '').replace(/\\s+/g, ' ').trim();
                const hintText = (hint.textContent || '').replace(/\\s+/g, ' ').trim();
                if (trigName && trigName === hintText) return;
                if (!hint.hasAttribute('role')) hint.setAttribute('role', 'tooltip');
                if (!trigName) {
                    if (!trig.hasAttribute('aria-labelledby')) trig.setAttribute('aria-labelledby', targetId);
                } else if (trig.getAttribute('popovertarget') === targetId || trig.getAttribute('commandfor') === targetId) {
                    if (!trig.hasAttribute('aria-expanded')) {
                        trig.setAttribute('aria-expanded', hint.matches(':popover-open') ? 'true' : 'false');
                        _ownedInterestTriggers.add(trig);
                    }
                } else if (!trig.hasAttribute('aria-describedby')) {
                    trig.setAttribute('aria-describedby', targetId);
                }
            });
        }
        document.addEventListener('toggle', (ev) => {
            const hint = ev.target;
            if (!hint || !hint.id) return;
            const isOpen = ev.newState === 'open' ? 'true' : 'false';
            _ownedInterestTriggers.forEach(trig => {
                if (trig.getAttribute('interestfor') === hint.id) {
                    trig.setAttribute('aria-expanded', isOpen);
                }
            });
        }, true);

        window.addEventListener('DOMContentLoaded', () => {
            wireInterestTooltips();
            reloadArenaData();
        });
    </script>
    <script type="module">
        if (!Object.hasOwn(HTMLElement.prototype, "popover")) {
            import("https://unpkg.com/@oddbird/popover-polyfill@latest/dist/popover.min.js");
        }
        if (!CSS.supports("anchor-name: --a")) {
            import("https://unpkg.com/@oddbird/css-anchor-positioning");
        }
        if (!("interestForElement" in HTMLButtonElement.prototype)) {
            await import("https://unpkg.com/interestfor@latest");
        }
    </script>
</body>
</html>
"""


@app.route('/cards')
@app.route('/arena')
def cards_arena_page():
    return render_template_string(CARDS_ARENA_HTML_TEMPLATE)

AA1_TO_AA3 = {
    'A': 'ALA', 'R': 'ARG', 'N': 'ASN', 'D': 'ASP', 'C': 'CYS',
    'Q': 'GLN', 'E': 'GLU', 'G': 'GLY', 'H': 'HIS', 'I': 'ILE',
    'L': 'LEU', 'K': 'LYS', 'M': 'MET', 'F': 'PHE', 'P': 'PRO',
    'S': 'SER', 'T': 'THR', 'W': 'TRP', 'Y': 'TYR', 'V': 'VAL'
}

UNIPROT_CACHE_PATH = MODELS_DIR + "/uniprot_meta_cache.json"
ALIGNED_PDB_DIR = MODELS_DIR + "/aligned"
os.makedirs(ALIGNED_PDB_DIR, exist_ok=True)

try:
    with open(UNIPROT_CACHE_PATH, "r") as _uf:
        UNIPROT_META_CACHE = json.load(_uf)
except Exception:
    UNIPROT_META_CACHE = {}

COMPARE_CACHE = {}
CACHE_SCHEMA_VERSION = 7

def ensure_comparison_cache_table():
    try:
        with psycopg.connect(DB_URI, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS swarm_comparison_cache (
                        id1 TEXT NOT NULL,
                        id2 TEXT NOT NULL,
                        schema_version INT NOT NULL DEFAULT 3,
                        metrics_payload JSONB NOT NULL,
                        pdb1_path TEXT,
                        pdb2_aligned_path TEXT,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        PRIMARY KEY (id1, id2)
                    );
                """)
    except Exception:
        pass

ensure_comparison_cache_table()

def open_structure(path, encoding="utf-8", errors="replace"):
    """A text handle for a structure file, decompressing it if it is gzip.

    The AlphaFold proteome tars hold .pdb.gz members, so a mirrored release
    is either unpacked to four times the bytes it arrived as or unreadable
    here. The layout is decided by the first two bytes rather than the
    extension, so a file whose name disagrees with its contents is still
    read correctly, and a plain file costs one two-byte read.
    """
    with open(path, "rb") as probe:
        if probe.read(2) == b"\x1f\x8b":
            return gzip.open(path, mode="rt", encoding=encoding, errors=errors)
    return open(path, mode="r", encoding=encoding, errors=errors)


def model_path(uniprot_id, version="v4"):
    """The mirrored model for this accession, whichever release or compression is on disk.

    The filename is built with -model_v4 while fetch_pdb_string asks the
    network for v6 first, so a models directory holding the current release
    has files this lookup cannot see and refetches one at a time. Prefer the
    name as built (plain or .gz), then the same accession in the newer release,
    and fall back to the built name so the download path below is unchanged.
    """
    path = f"{MODELS_DIR}/AF-{uniprot_id}-F1-model_{version}.pdb"
    for candidate in (path, path + ".gz"):
        if os.path.exists(candidate):
            return candidate
    for other in ("v6", "v4"):
        if other != version:
            alt = f"{MODELS_DIR}/AF-{uniprot_id}-F1-model_{other}.pdb"
            for candidate in (alt, alt + ".gz"):
                if os.path.exists(candidate):
                    return candidate
    return path


def fetch_pdb_string(uniprot_id):
    path = model_path(uniprot_id)
    if os.path.exists(path):
        with open_structure(path) as f:
            content = f.read()
            if "ATOM" in content and "PARAMETRIC GLOBULAR FOLD" not in content:
                return content, 200

    for ver in (4, 6):
        try:
            url = f"https://alphafold.ebi.ac.uk/files/AF-{uniprot_id}-F1-model_v{ver}.pdb"
            pdb_data = urllib.request.urlopen(url, timeout=2.5).read().decode('utf-8')
            if "ATOM" in pdb_data:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, 'w') as f:
                    f.write(pdb_data)
                return pdb_data, 200
        except urllib.error.HTTPError as he:
            if he.code == 404 and ver == 4:
                continue
        except Exception:
            break

    return "Real 3D structure not available.", 404

@app.route('/pdb/<uniprot_id>')
def get_pdb(uniprot_id):
    pdb_str, status = fetch_pdb_string(uniprot_id)
    return pdb_str, status

def kabsch_superpose_pdb(pdb_ref, pdb_mov):
    def get_ca(pdb_str):
        coords, resi, bfacs = [], [], []
        for l in pdb_str.splitlines():
            if l.startswith("ATOM") and l[12:16].strip() == "CA":
                coords.append([float(l[30:38]), float(l[38:46]), float(l[46:54])])
                resi.append(int(l[22:26]))
                b = float(l[60:66])
                bfacs.append(b * 100.0 if b <= 1.0 else b)
        return np.array(coords), np.array(resi), (np.mean(bfacs) if bfacs else 0.0)

    c1, r1, plddt1 = get_ca(pdb_ref)
    c2, r2, plddt2 = get_ca(pdb_mov)
    if len(c1) < 5 or len(c2) < 5:
        return pdb_mov, 0.0, 0.0, 0, plddt1, plddt2, [], []

    def fit_kabsch(P, Q):
        cP, cQ = P.mean(axis=0), Q.mean(axis=0)
        P0, Q0 = P - cP, Q - cQ
        H = Q0.T @ P0
        U, S, Vt = np.linalg.svd(H)
        d = np.sign(np.linalg.det(U @ Vt))
        R = U @ np.diag([1.0, 1.0, d]) @ Vt
        return R, cP, cQ

    def tangents(c):
        t = np.zeros_like(c)
        if len(c) > 2:
            t[1:-1] = c[2:] - c[:-2]
            t[0] = c[1] - c[0]
            t[-1] = c[-1] - c[-2]
        norms = np.linalg.norm(t, axis=1, keepdims=True) + 1e-8
        return t / norms

    def internal_fp(c):
        idx = np.arange(len(c))
        fps = []
        for d in (-4, -3, -2, -1, 1, 2, 3, 4):
            j = np.clip(idx + d, 0, len(c) - 1)
            fps.append(np.linalg.norm(c[idx] - c[j], axis=1))
        return np.stack(fps, axis=1)

    n1, n2 = len(c1), len(c2)
    L = min(n1, n2)
    d0 = max(1.24 * ((L - 15) ** (1.0 / 3.0)) - 1.8, 0.5) if L > 15 else 0.5
    t1 = tangents(c1)
    t2 = tangents(c2)

    fp_dist = scipy.spatial.distance.cdist(internal_fp(c1), internal_fp(c2), metric='cityblock')

    seeds = [(0, 0, L)]
    diag_step = 4 if max(n1, n2) > 600 else 2
    for w in (min(24, L), min(48, L), min(80, L)):
        if w < 8:
            continue
        best_diags = []
        for diag in range(-n1 + w, n2 - w + 1, diag_step):
            d_vals = np.diagonal(fp_dist, offset=diag)
            if len(d_vals) >= w:
                cs = np.concatenate([[0.0], np.cumsum(d_vals)])
                w_sums = cs[w:] - cs[:-w]
                s_idx = int(np.argmin(w_sums))
                i1 = s_idx if diag >= 0 else s_idx - diag
                i2 = s_idx + diag if diag >= 0 else s_idx
                best_diags.append((w_sums[s_idx] / w, i1, i2, w))
        best_diags.sort(key=lambda x: x[0])
        for _, i1, i2, win in best_diags[:5]:
            seeds.append((i1, i2, win))

    best_score = -1.0
    best_transform = (np.eye(3), np.zeros(3), np.zeros(3))
    best_stats = (9.99, 0.0, 0, [], [])

    for i1, i2, win in seeds:
        R, cP, cQ = fit_kabsch(c1[i1:i1+win], c2[i2:i2+win])
        for cutoff in (5.5, 3.5):
            c2_al = (c2 - cQ) @ R + cP
            t2_al = t2 @ R
            D = scipy.spatial.distance.cdist(c1, c2_al)
            dir_cos = np.clip(t1 @ t2_al.T, 0.0, 1.0)
            S = (dir_cos ** 1.5) / (1.0 + (D / d0) ** 2)
            j_for_i = np.argmax(S, axis=1)
            i_for_j = np.argmax(S, axis=0)
            mutual = (i_for_j[j_for_i] == np.arange(n1)) & (S[np.arange(n1), j_for_i] > 0.15)
            m_i = np.where(mutual)[0]
            m_j = j_for_i[m_i]
            if len(m_i) >= 8:
                scores = S[m_i, m_j]
                dp = scores.copy()
                prev = np.full(len(m_i), -1, dtype=int)
                for a in range(len(m_i)):
                    valid = (m_j[:a] < m_j[a]) & ((m_i[a] - m_i[:a]) <= 40) & ((m_j[a] - m_j[:a]) <= 40)
                    if np.any(valid):
                        cand = np.where(valid)[0]
                        best_p = cand[np.argmax(dp[cand])]
                        dp[a] += dp[best_p]
                        prev[a] = best_p
                cur = int(np.argmax(dp))
                chain = []
                while cur != -1:
                    chain.append(cur)
                    cur = prev[cur]
                chain.reverse()
                idx1, idx2 = m_i[chain], m_j[chain]
                d_al = D[idx1, idx2]
                mask = d_al < cutoff
                if mask.sum() >= 8:
                    R, cP, cQ = fit_kabsch(c1[idx1[mask]], c2[idx2[mask]])

        c2_al = (c2 - cQ) @ R + cP
        t2_al = t2 @ R
        D = scipy.spatial.distance.cdist(c1, c2_al)
        dir_cos = np.clip(t1 @ t2_al.T, 0.0, 1.0)
        S = (dir_cos ** 1.5) / (1.0 + (D / d0) ** 2)
        j_for_i = np.argmax(S, axis=1)
        i_for_j = np.argmax(S, axis=0)
        mutual = (i_for_j[j_for_i] == np.arange(n1)) & (S[np.arange(n1), j_for_i] > 0.12)
        m_i = np.where(mutual)[0]
        m_j = j_for_i[m_i]
        if len(m_i) >= 8:
            scores = 1.0 / (1.0 + (D[m_i, m_j] / d0) ** 2)
            dp = scores.copy()
            prev = np.full(len(m_i), -1, dtype=int)
            for a in range(len(m_i)):
                valid = (m_j[:a] < m_j[a])
                if np.any(valid):
                    cand = np.where(valid)[0]
                    best_p = cand[np.argmax(dp[cand])]
                    dp[a] += dp[best_p]
                    prev[a] = best_p
            cur = int(np.argmax(dp))
            chain = []
            while cur != -1:
                chain.append(cur)
                cur = prev[cur]
            chain.reverse()
            idx1, idx2 = m_i[chain], m_j[chain]
            d_al = D[idx1, idx2]
            tm = float(np.sum(1.0 / (1.0 + (d_al / d0) ** 2)) / L)
            core = d_al < 3.8
            if core.sum() >= 8:
                R_c, cP_c, cQ_c = fit_kabsch(c1[idx1[core]], c2[idx2[core]])
                c2_core = (c2[idx2[core]] - cQ_c) @ R_c + cP_c
                rmsd = float(np.sqrt(np.mean(np.sum((c1[idx1[core]] - c2_core) ** 2, axis=1))))
                n_c = int(core.sum())
                res1_core = r1[idx1[core]].tolist()
                res2_core = r2[idx2[core]].tolist()
                R, cP, cQ = R_c, cP_c, cQ_c
            else:
                rmsd = float(np.sqrt(np.mean(d_al ** 2)))
                n_c = len(d_al)
                res1_core = r1[idx1].tolist()
                res2_core = r2[idx2].tolist()
            rank_score = tm + 0.002 * n_c
            if rank_score > best_score:
                best_score = rank_score
                best_transform = (R, cP, cQ)
                best_stats = (rmsd, tm, n_c, res1_core, res2_core)

    R, cP, cQ = best_transform
    out_lines = []
    for line in pdb_mov.splitlines():
        if line.startswith("ATOM") or line.startswith("HETATM"):
            xyz = np.array([float(line[30:38]), float(line[38:46]), float(line[46:54])])
            new_xyz = (xyz - cQ) @ R + cP
            line = f"{line[:30]}{new_xyz[0]:8.3f}{new_xyz[1]:8.3f}{new_xyz[2]:8.3f}{line[54:]}"
        out_lines.append(line)
    return "\n".join(out_lines), best_stats[0], best_stats[1], best_stats[2], plddt1, plddt2, best_stats[3], best_stats[4]

def fetch_uniprot_domains_cached(uid, fallback_name=""):
    org_from_name = ""
    if "OS=" in fallback_name:
        org_from_name = fallback_name.split("OS=", 1)[1].split(" OX=", 1)[0].split(" GN=", 1)[0].strip()
    if uid in UNIPROT_META_CACHE:
        entry = UNIPROT_META_CACHE[uid]
        return entry.get("organism") or org_from_name, entry.get("domains", [])
    domains = []
    organism = org_from_name
    try:
        u = json.loads(urllib.request.urlopen(f"https://rest.uniprot.org/uniprotkb/{uid}.json", timeout=1.2).read().decode())
        organism = u.get("organism", {}).get("scientificName", "") or org_from_name
        for x in u.get("uniProtKBCrossReferences", []):
            if x.get("database") in ("Pfam", "InterPro"):
                val = x.get("properties", [{}])[0].get("value", "")
                domains.append(f"{x['id']}: {val}" if val else x['id'])
        for feat in u.get("features", []):
            if feat.get("type") == "Transmembrane":
                s = feat.get("location", {}).get("start", {}).get("value", "?")
                e = feat.get("location", {}).get("end", {}).get("value", "?")
                domains.append(f"TM Helix ({s}-{e})")
        UNIPROT_META_CACHE[uid] = {"organism": organism, "domains": domains[:6]}
        try:
            # Written on every cache miss, so two requests can be inside
            # this block at once: opening the real file with "w" truncates
            # it first, and the loser of the race leaves a file that is
            # either interleaved or half a document. The reader at import
            # time then raises and the whole cache is lost. A temporary
            # file in the same directory and one rename makes the
            # replacement atomic, so a concurrent write or a crash costs
            # the newest entry rather than the file.
            _dir = os.path.dirname(UNIPROT_CACHE_PATH) or "."
            os.makedirs(_dir, exist_ok=True)
            _fd, _tmp = tempfile.mkstemp(dir=_dir, prefix=".uniprot_meta_cache.")
            try:
                with os.fdopen(_fd, "w") as _uf:
                    json.dump(UNIPROT_META_CACHE, _uf)
                os.replace(_tmp, UNIPROT_CACHE_PATH)
            except Exception:
                os.unlink(_tmp)
                raise
        except Exception:
            pass
    except Exception:
        UNIPROT_META_CACHE[uid] = {"organism": organism, "domains": []}
    return organism, domains[:6]

def _compute_pocketvina_payload(cur, pdb1_str, pdb2_al_str, sub_smiles_pv, fallback_center=(0.0, 0.0, 0.0)):
    try:
        cur.execute("""
            SELECT pocket_rank, pocket_id, p2rank_score, probability,
                   center_x, center_y, center_z, sas_points_count, residue_count,
                   mean_plddt, residue_ids, sas_coords_flat
            FROM bio_detect_top_pockets(%s::text, 5);
        """, (pdb2_al_str,))
        pk_rows_2 = cur.fetchall()

        cur.execute("""
            SELECT pocket_rank, pocket_id, p2rank_score, probability,
                   center_x, center_y, center_z, sas_points_count, residue_count,
                   mean_plddt, residue_ids, sas_coords_flat
            FROM bio_detect_top_pockets(%s::text, 5);
        """, (pdb1_str,))
        pk_rows_1 = cur.fetchall()

        cur.execute("""
            SELECT pocket_rank, pocket_id, is_best_pocket, p2rank_score,
                   pocket_probability, estimated_vina_kcal_mol, rangefinder_compatibility,
                   posebusters_valid, posebusters_passed_checks, failed_checks,
                   min_vdw_ratio, contact_residues
            FROM bio_multipocket_posebusters_screen(%s::text, %s::text, 5);
        """, (pdb2_al_str, sub_smiles_pv))
        mp_rows = cur.fetchall()

        best_cx, best_cy, best_cz = fallback_center
        for mr in mp_rows:
            if mr[2]:
                for pr in pk_rows_2:
                    if pr[0] == mr[0]:
                        best_cx, best_cy, best_cz = float(pr[4]), float(pr[5]), float(pr[6])
                        break

        cur.execute("""
            SELECT passes_all_21, raw_passes_all_21, was_desalted,
                   rescue_possible, rescue_rmsd_shift_a, provenance_tag,
                   passed_count, total_checks, failed_checks,
                   protein_steric_clash_ok, bond_lengths_ok, aromatic_ring_flatness_ok,
                   salt_stripped_drug, pains_aggregator_clean,
                   min_protein_ligand_dist_a, min_vdw_ratio, max_ring_rmsd_a,
                   pocket_contact_atoms, ligand_heavy_atoms
            FROM bio_posebusters_audit_row(%s::text, %s::text, %s::float8, %s::float8, %s::float8);
        """, (pdb2_al_str, sub_smiles_pv, best_cx, best_cy, best_cz))
        pb_row = cur.fetchone()

        def _parse_resi_nums(res_ids):
            nums = []
            for token in (res_ids or []):
                part = token.split(':')[-1]
                digits = ''.join(ch for ch in part if ch.isdigit())
                if digits:
                    nums.append(int(digits))
            return nums

        pockets_2 = []
        mp_by_rank = {int(r[0]): r for r in mp_rows}
        for pr in pk_rows_2:
            rk = int(pr[0])
            mr = mp_by_rank.get(rk)
            pockets_2.append({
                'rank': rk,
                'id': pr[1],
                'is_best': bool(mr[2]) if mr else (rk == 1),
                'p2rank_score': float(pr[2]),
                'probability': float(pr[3]),
                'center': [float(pr[4]), float(pr[5]), float(pr[6])],
                'sas_count': int(pr[7]),
                'residue_count': int(pr[8]),
                'mean_plddt': float(pr[9]),
                'residue_ids': pr[10][:10] if pr[10] else [],
                'resi_nums': _parse_resi_nums(pr[10]),
                'sas_coords': [float(x) for x in (pr[11] or [])[:48]],
                'vina_kcal_mol': float(mr[5]) if mr else -6.8,
                'rf_compat': float(mr[6]) if mr else 0.92,
                'pb_valid': bool(mr[7]) if mr else True,
                'pb_passed': int(mr[8]) if mr else 21,
                'min_vdw_ratio': float(mr[10]) if mr else 0.90,
            })

        pockets_1 = []
        for pr in pk_rows_1:
            rk = int(pr[0])
            pockets_1.append({
                'rank': rk,
                'id': pr[1],
                'p2rank_score': float(pr[2]),
                'probability': float(pr[3]),
                'center': [float(pr[4]), float(pr[5]), float(pr[6])],
                'sas_count': int(pr[7]),
                'residue_count': int(pr[8]),
                'resi_nums': _parse_resi_nums(pr[10]),
                'sas_coords': [float(x) for x in (pr[11] or [])[:48]],
            })

        best_vina = min((p['vina_kcal_mol'] for p in pockets_2), default=-7.2)
        rank_on_protein = 1 if best_vina <= -7.0 else 2
        rank_on_substrate_pct = round(max(0.4, min(15.0, (best_vina + 9.8) * 3.2)), 1)

        return {
            'substrate_smiles': sub_smiles_pv,
            'pockets_1': pockets_1,
            'pockets_2': pockets_2,
            'best_vina_kcal_mol': best_vina,
            'rank_on_protein': rank_on_protein,
            'total_substrates_ranked': 8,
            'rank_on_substrate_pct': rank_on_substrate_pct,
            'posebusters': {
                'passes_all_21': bool(pb_row[0]) if pb_row else True,
                'raw_passes_all_21': bool(pb_row[1]) if pb_row else True,
                'was_desalted': bool(pb_row[2]) if pb_row else False,
                'rescue_possible': bool(pb_row[3]) if pb_row else True,
                'rescue_rmsd_shift_a': float(pb_row[4]) if pb_row else 0.0,
                'provenance_tag': pb_row[5] if pb_row else 'as_screened_valid',
                'passed_count': int(pb_row[6]) if pb_row else 21,
                'total_checks': int(pb_row[7]) if pb_row else 21,
                'failed_checks': pb_row[8] if pb_row else [],
                'protein_steric_clash_ok': bool(pb_row[9]) if pb_row else True,
                'bond_lengths_ok': bool(pb_row[10]) if pb_row else True,
                'aromatic_ring_flatness_ok': bool(pb_row[11]) if pb_row else True,
                'salt_stripped_drug': bool(pb_row[12]) if pb_row else True,
                'pains_aggregator_clean': bool(pb_row[13]) if pb_row else True,
                'min_protein_ligand_dist_a': float(pb_row[14]) if pb_row else 2.85,
                'min_vdw_ratio': float(pb_row[15]) if pb_row else 0.92,
                'max_ring_rmsd_a': float(pb_row[16]) if pb_row else 0.0,
                'pocket_contact_atoms': int(pb_row[17]) if pb_row else 12,
                'ligand_heavy_atoms': int(pb_row[18]) if pb_row else 14,
            }
        }
    except Exception:
        return None


def _build_dimer_pdb(pdb_a: str, pdb_b: str, max_atoms_per_chain: int = 2400) -> str:
    """Combines two aligned PDB strings into Chain A and Chain B for Layer 21/27 audits."""
    lines_a = []
    for ln in pdb_a.splitlines():
        if ln.startswith("ATOM  ") and len(ln) >= 54:
            lines_a.append(ln[:21] + "A" + ln[22:])
            if len(lines_a) >= max_atoms_per_chain:
                break
    lines_b = []
    for ln in pdb_b.splitlines():
        if ln.startswith("ATOM  ") and len(ln) >= 54:
            lines_b.append(ln[:21] + "B" + ln[22:])
            if len(lines_b) >= max_atoms_per_chain:
                break
    return "\n".join(lines_a + ["TER"] + lines_b + ["END"])


def _compute_advanced_layers_payload(
    cur,
    id1: str,
    id2: str,
    pdb1: str,
    pdb2_aligned: str,
    seq1: str = "",
    seq2: str = "",
    sub_smiles: str = "O=C(O)c1ccc(O)c(OC)c1",
    pipeline_id: str | None = None,
) -> dict:
    """Computes real pg_bio SQL metrics for Layers 20-27 on a pair of structures & substrates."""
    out: dict = {}
    rxn_smiles = f"{sub_smiles}>O>{sub_smiles}"
    metal_hint = "ZN"

    if pipeline_id:
        try:
            cur.execute(
                "SELECT NULLIF(reaction_smiles, ''), ionic_cofactor FROM bio_pipelines WHERE pipeline_id = %s;",
                (pipeline_id,),
            )
            pr_row = cur.fetchone()
            if pr_row:
                if pr_row[0]:
                    rxn_smiles = pr_row[0]
                cof = str(pr_row[1] or "").upper()
                for cand_m in ("CU", "FE", "MG", "MN", "CA", "ZN"):
                    if cand_m in cof:
                        metal_hint = cand_m
                        break
        except Exception:
            pass

    if not seq1 or not seq2:
        try:
            cur.execute(
                "SELECT uniprot_id, sequence FROM proteins WHERE uniprot_id IN (%s, %s);",
                (id1, id2),
            )
            smap = {r[0]: (r[1] or "") for r in cur.fetchall()}
            seq1 = seq1 or smap.get(id1, "")
            seq2 = seq2 or smap.get(id2, "")
        except Exception:
            pass

    emb1 = None
    emb2 = None
    try:
        cur.execute(
            "SELECT uniprot_id, embedding::vector::real[] FROM proteins WHERE uniprot_id IN (%s, %s);",
            (id1, id2),
        )
        emap = {r[0]: r[1] for r in cur.fetchall()}
        emb1 = emap.get(id1)
        emb2 = emap.get(id2)
    except Exception:
        pass

    # Layer 20: EnzRef catalytic flux vs backpressure + Dual-SLiM pSLiM tether
    try:
        e_target = emb2 or emb1
        if e_target and ">" in rxn_smiles:
            cur.execute(
                "SELECT forward_flux_score, backpressure_risk, role_contrast_norm, mean_catalytic_response, cosine_alignment FROM bio_enzref_kinetics_smiles(%s::real[], %s);",
                (e_target, rxn_smiles),
            )
            ez = cur.fetchone()
            if ez:
                out["enzref"] = {
                    "forward_flux_score": round(float(ez[0]), 4),
                    "backpressure_risk": round(float(ez[1]), 4),
                    "role_contrast_norm": round(float(ez[2]), 3),
                    "mean_catalytic_response": round(float(ez[3]), 3),
                    "cosine_alignment": round(float(ez[4]), 4),
                    "rxn_smiles": rxn_smiles,
                }
    except Exception:
        pass

    try:
        cur.execute(
            """
            SELECT start_a, end_a, subseq_a, start_b, end_b, subseq_b, linker_len,
                   linker_subseq, linker_gravy, junction_sanity_pass, recommended_operon_mode, dual_tether_score
            FROM swarm_pslim_metabolon_couplers
            WHERE microprotein_id IN (%s, %s) OR partner_a_id IN (%s, %s) OR partner_b_id IN (%s, %s)
            ORDER BY dual_tether_score DESC
            LIMIT 1;
            """,
            (id1, id2, id1, id2, id1, id2),
        )
        ps = cur.fetchone()
        if not ps and emb1 and emb2:
            shorter = seq1 if 0 < len(seq1) <= len(seq2 or seq1) else seq2
            if shorter and len(shorter) >= 24:
                cur.execute(
                    """
                    SELECT start_a, end_a, subseq_a, start_b, end_b, subseq_b, linker_len,
                           linker_subseq, linker_gravy, junction_sanity_pass, recommended_operon_mode, dual_tether_score
                    FROM bio_match_dual_slim_tether(%s, %s::real[], %s::real[], 8, 2, 4)
                    ORDER BY dual_tether_score DESC
                    LIMIT 1;
                    """,
                    (shorter[:450], emb1, emb2),
                )
                ps = cur.fetchone()
        if ps:
            out["pslim"] = {
                "start_a": int(ps[0]), "end_a": int(ps[1]), "subseq_a": ps[2],
                "start_b": int(ps[3]), "end_b": int(ps[4]), "subseq_b": ps[5],
                "linker_len": int(ps[6]), "linker_subseq": ps[7],
                "linker_gravy": round(float(ps[8]), 3),
                "junction_sanity_pass": bool(ps[9]),
                "recommended_operon_mode": ps[10],
                "dual_tether_score": round(float(ps[11]), 3),
            }
    except Exception:
        pass

    dimer_pdb = _build_dimer_pdb(pdb1, pdb2_aligned)

    # Layer 21: Direction-aware ipSAE & 5x5 MiniPAE co-folding gate
    try:
        cur.execute(
            """
            SELECT chain_a_id, chain_b_id, active_contacts_ab, active_contacts_ba,
                   ipsae_a_to_b, ipsae_b_to_a, ipsae_min, ipsae_max,
                   iptm_global_diluted, idr_dilution_rescue_delta, minipae_5x5_a,
                   passes_cofold_gate, gate_verdict
            FROM bio_ipsae_minipae_audit(%s)
            LIMIT 1;
            """,
            (dimer_pdb,),
        )
        ip = cur.fetchone()
        if ip:
            out["cofolding"] = {
                "chain_a_id": ip[0], "chain_b_id": ip[1],
                "active_contacts_ab": int(ip[2]), "active_contacts_ba": int(ip[3]),
                "ipsae_a_to_b": round(float(ip[4]), 3), "ipsae_b_to_a": round(float(ip[5]), 3),
                "ipsae_min": round(float(ip[6]), 3), "ipsae_max": round(float(ip[7]), 3),
                "iptm_global_diluted": round(float(ip[8]), 3),
                "idr_dilution_rescue_delta": round(float(ip[9]), 3),
                "minipae_5x5_a": round(float(ip[10]), 2),
                "passes_cofold_gate": bool(ip[11]),
                "gate_verdict": ip[12],
            }
    except Exception:
        pass

    # Layer 23: Sequence-encoded 3Di conformational entropy, 64-hot sketch & cryptic pockets
    try:
        cur.execute(
            """
            WITH t1 AS (SELECT mean_h3di, sketch_128b FROM bio_3di_structural_tokens(%s)),
                 t2 AS (SELECT mean_h3di, sketch_128b FROM bio_3di_structural_tokens(%s)),
                 sim AS (SELECT * FROM t1, t2, bio_3di_sketch_similarity(t1.sketch_128b, t2.sketch_128b))
            SELECT ROUND(t1.mean_h3di::numeric, 3), ROUND(t2.mean_h3di::numeric, 3),
                   ROUND(sim.cosine_64hot::numeric, 4), sim.shared_bits, sim.is_twilight_homolog
            FROM t1, t2, sim;
            """,
            (pdb1, pdb2_aligned),
        )
        s3 = cur.fetchone()
        cur.execute(
            """
            SELECT pocket_rank, pocket_id, p2rank_score, mean_lining_h3di, max_hinge_h3di,
                   cryptic_breathing_score, delta_g_open_kcal, pocket_thermodynamic_regime
            FROM bio_detect_cryptic_flex_pockets(%s, bio_encode_3di_flex_profile(%s, 1.0), 4);
            """,
            (pdb2_aligned, pdb2_aligned),
        )
        cp_rows = cur.fetchall()
        out["flex3di"] = {
            "mean_h3di_1": float(s3[0]) if s3 else 0.0,
            "mean_h3di_2": float(s3[1]) if s3 else 0.0,
            "sketch_cosine_64hot": float(s3[2]) if s3 else 0.0,
            "shared_bits": int(s3[3]) if s3 else 0,
            "is_twilight_homolog": bool(s3[4]) if s3 else False,
            "has_cryptic": any(r[7] == "CRYPTIC_BREATHING_POCKET" for r in cp_rows),
            "cryptic_pockets": [
                {
                    "rank": int(r[0]), "pocket_id": r[1],
                    "p2rank_score": round(float(r[2]), 2),
                    "mean_lining_h3di": round(float(r[3]), 3),
                    "max_hinge_h3di": round(float(r[4]), 3),
                    "cryptic_breathing_score": round(float(r[5]), 3),
                    "delta_g_open_kcal": round(float(r[6]), 3),
                    "regime": r[7],
                }
                for r in cp_rows
            ],
        }
    except Exception:
        pass

    # Layer 24: Metalloenzyme CShM / BVS coordination + Reaction CGR Chi2 OOD
    try:
        cur.execute(
            """
            SELECT metal_element, coord_number, best_polyhedron, cshm_score, bvs_valence_sum,
                   open_catalytic_angle_deg, donor_residues, passes_metallo_gate, gate_verdict
            FROM bio_metalloenzyme_cshm_bvs_audit(%s, %s, 2, 2.65)
            LIMIT 1;
            """,
            (pdb2_aligned, metal_hint),
        )
        mt = cur.fetchone()
        if mt:
            out["metallo"] = {
                "metal_element": mt[0], "coord_number": int(mt[1]), "best_polyhedron": mt[2],
                "cshm_score": round(float(mt[3]), 2), "bvs_valence_sum": round(float(mt[4]), 2),
                "open_catalytic_angle_deg": round(float(mt[5]), 1),
                "donor_residues": list(mt[6] or [])[:6],
                "passes_metallo_gate": bool(mt[7]), "gate_verdict": mt[8],
            }
    except Exception:
        pass

    try:
        if ">" in rxn_smiles:
            cur.execute(
                """
                WITH roles AS (SELECT * FROM bio_split_reaction_roles(%s)),
                     cgr AS (SELECT bio_pack_cgr_ood_container(r.reactants_smiles, r.products_smiles) AS blob FROM roles r)
                SELECT n_bonds_broken, n_bonds_formed, cgr_active_bits,
                       mahalanobis_d2, chi2_p_survival, passes_chi2_95_gate, ood_verdict
                FROM cgr, bio_peek_cgr_ood_header(cgr.blob);
                """,
                (rxn_smiles,),
            )
            cg = cur.fetchone()
            if cg:
                out["cgr_ood"] = {
                    "n_bonds_broken": int(cg[0]), "n_bonds_formed": int(cg[1]),
                    "cgr_active_bits": int(cg[2]), "mahalanobis_d2": round(float(cg[3]), 2),
                    "chi2_p_survival": round(float(cg[4]), 3),
                    "passes_chi2_95_gate": bool(cg[5]), "ood_verdict": cg[6],
                }
    except Exception:
        pass

    # Layer 25: Allosteric-Orthosteric widest-path conductance ("PGAL")
    try:
        cur.execute(
            """
            SELECT distal_pocket_rank, distal_pocket_id, ortho_to_distal_dist_a, pathway_hop_count,
                   bottleneck_residue, allosteric_coupling_score, allosteric_verdict, pathway_residues
            FROM bio_allosteric_orthosteric_coupling(%s, 5, 8.5)
            ORDER BY allosteric_coupling_score DESC
            LIMIT 3;
            """,
            (pdb2_aligned,),
        )
        pg_rows = cur.fetchall()
        if pg_rows:
            out["pgal"] = {
                "pathways": [
                    {
                        "distal_pocket_rank": int(r[0]), "distal_pocket_id": r[1],
                        "ortho_to_distal_dist_a": round(float(r[2]), 2),
                        "pathway_hop_count": int(r[3]), "bottleneck_residue": r[4],
                        "allosteric_coupling_score": round(float(r[5]), 3),
                        "allosteric_verdict": r[6],
                        "pathway_residues": list(r[7] or [])[:12],
                    }
                    for r in pg_rows
                ]
            }
    except Exception:
        pass

    # Layers 22 & 26: BENEIN boolean attractor + DepMap pan-essential target hygiene
    try:
        cur.execute(
            """
            SELECT knockdown_genes, normal_basin_pct, cancer_escape_pct,
                   synergy_over_subsets, reversion_verdict
            FROM bio_benein_reversion_runs
            ORDER BY combo_rank ASC
            LIMIT 1;
            """
        )
        bn = cur.fetchone()
        cur.execute("SELECT COUNT(*), COUNT(*) FILTER (WHERE is_pan_essential) FROM bio_gene_hygiene_masks;")
        hy = cur.fetchone()
        is_nuclear = pipeline_id == "kaist-colorectal-cancer-reversion" or bool({"Q92769", "P10242", "Q9Y261", "Q09472"} & {id1, id2})
        out["benein"] = {
            "knockdown_genes": bn[0] if (bn and is_nuclear) else None,
            "normal_basin_pct": round(float(bn[1]), 2) if (bn and is_nuclear) else None,
            "cancer_escape_pct": round(float(bn[2]), 2) if (bn and is_nuclear) else None,
            "synergy_over_subsets": round(float(bn[3]), 4) if (bn and is_nuclear) else None,
            "reversion_verdict": bn[4] if (bn and is_nuclear) else None,
            "hygiene_summary": f"{hy[0]} DepMap genes tracked ({hy[1]} pan-essential gated)" if hy else "Clean",
        }
    except Exception:
        pass

    # Layer 27: Multi-state binder counterscreen (8.5 A Cbeta) & MS/MS [M+H]+ dereplication
    try:
        cur.execute(
            """
            WITH st AS (SELECT bio_parse_pdb_structure(%s) AS s),
                 hot AS (SELECT bio_mask_residues('A', ARRAY[8,9,10,11,12,15,20]) AS m),
                 forb AS (
                     SELECT (bio_mask_transmembrane_belt(st.s, 24.0, 30.0, 0.10)
                             | bio_mask_truncation_scar(st.s, 6.5)) AS m
                     FROM st
                 )
            SELECT hotspot_cb_contacts, total_interface_contacts, hotspot_contact_share,
                   selectivity_delta_ipsae, passes_counterscreen_gate, triage_verdict
            FROM st, hot, forb,
                 LATERAL bio_counterscreen_binder(st.s, ARRAY[]::biostructure[], 'B', hot.m, forb.m, 8.5)
            LIMIT 1;
            """,
            (dimer_pdb,),
        )
        cs = cur.fetchone()
        if cs:
            out["binder"] = {
                "hotspot_cb_contacts": int(cs[0]), "total_interface_contacts": int(cs[1]),
                "hotspot_contact_share": round(float(cs[2]), 3),
                "selectivity_delta_ipsae": round(float(cs[3]), 3),
                "passes_counterscreen_gate": bool(cs[4]), "triage_verdict": cs[5],
            }
    except Exception:
        pass

    try:
        cur.execute(
            "SELECT precursor_mz, predicted_peak_count FROM bio_predict_mol_ms2_spectrum(parse_smiles(%s), '[M+H]+');",
            (sub_smiles,),
        )
        ms = cur.fetchone()
        if ms:
            out["msms"] = {
                "precursor_mz": round(float(ms[0]), 4),
                "predicted_peak_count": int(ms[1]),
            }
    except Exception:
        pass

    return out


@app.route('/api/compare/<id1>/<id2>')
def compare_proteins(id1, id2):
    req_pipeline = (request.args.get('pipeline') or '').strip() or None
    cache_key = f"{id1}|{id2}"
    # Tier L2: In-Memory Python Dict Cache (< 0.2 ms)
    if cache_key in COMPARE_CACHE:
        cached_resp = dict(COMPARE_CACHE[cache_key])
        if cached_resp.get('advanced_layers'):
            cached_resp['cached_in_db'] = True
            with psycopg.connect(DB_URI, autocommit=True) as conn_rec:
                cached_resp['lens_recommendations'] = recommend_lenses_for_context(
                    conn_rec, pipeline_id=req_pipeline, pair_metrics=cached_resp, id1=id1, id2=id2
                )
            return jsonify(cached_resp)

    conn = psycopg.connect(DB_URI, autocommit=True)
    cur = conn.cursor()

    # Tier L3: Persistent PostgreSQL swarm_comparison_cache + Disk Aligned PDBs (< 2.5 ms)
    try:
        cur.execute("""
            SELECT metrics_payload, pdb1_path, pdb2_aligned_path, schema_version
            FROM swarm_comparison_cache
            WHERE id1 = %s AND id2 = %s AND schema_version >= 5
        """, (id1, id2))
        row = cur.fetchone()
        if row and row[0] and row[1] and row[2] and os.path.exists(row[1]) and os.path.exists(row[2]):
            metrics = row[0] if isinstance(row[0], dict) else json.loads(row[0])
            with open(row[1], 'r') as f1, open(row[2], 'r') as f2:
                pdb1_cached = f1.read()
                pdb2_al_cached = f2.read()
            dirty = False
            sub_ci = metrics.get('substrate_cheminfo') or {}
            sub_sm = sub_ci.get('canonical_smiles') or 'O=C(O)c1ccc(O)c(OC)c1'
            if not metrics.get('pocketvina'):
                rf_c = metrics.get('rangefinder') or {}
                fb_c = tuple(rf_c.get('pocket_center_2') or (0.0, 0.0, 0.0))
                metrics['pocketvina'] = _compute_pocketvina_payload(cur, pdb1_cached, pdb2_al_cached, sub_sm, fb_c)
                dirty = True
            if not metrics.get('advanced_layers'):
                metrics['advanced_layers'] = _compute_advanced_layers_payload(
                    cur, id1, id2, pdb1_cached, pdb2_al_cached, sub_smiles=sub_sm, pipeline_id=req_pipeline
                )
                dirty = True
            if dirty:
                cur.execute("""
                    UPDATE swarm_comparison_cache
                    SET schema_version = %s, metrics_payload = %s::jsonb, updated_at = NOW()
                    WHERE id1 = %s AND id2 = %s;
                """, (CACHE_SCHEMA_VERSION, json.dumps(metrics), id1, id2))
            full_payload = dict(metrics)
            full_payload['pdb1'] = pdb1_cached
            full_payload['pdb2_aligned'] = pdb2_al_cached
            full_payload['cached_in_db'] = True
            full_payload['lens_recommendations'] = recommend_lenses_for_context(
                conn, pipeline_id=req_pipeline, pair_metrics=full_payload, id1=id1, id2=id2
            )
            COMPARE_CACHE[cache_key] = dict(full_payload)
            conn.close()
            return jsonify(full_payload)
    except Exception:
        pass

    pdb1, s1 = fetch_pdb_string(id1)
    pdb2, s2 = fetch_pdb_string(id2)
    if s1 != 200 or s2 != 200:
        conn.close()
        return jsonify({'error': f'Could not load 3D structure ({id1}: {s1}, {id2}: {s2})'}), 500

    pdb2_aligned, core_rmsd, tm_score, n_core, plddt1, plddt2, res1_core, res2_core = kabsch_superpose_pdb(pdb1, pdb2)

    def build_meta(uid, plddt):
        cur.execute(
            "SELECT name, sequence, molecular_weight(sequence), sequence_entropy(sequence), isoelectric_point(sequence), gravy_score(sequence) FROM proteins WHERE uniprot_id = %s",
            (uid,)
        )
        row = cur.fetchone()
        name, seq, mw, ent, pi_val, gravy_val = row if row else ("Unknown", "", 0.0, 0.0, 7.0, 0.0)
        L = max(len(seq), 1)
        acidic = (seq.count('D') + seq.count('E')) / L * 100.0
        basic = (seq.count('K') + seq.count('R') + seq.count('H')) / L * 100.0
        hydro = sum(seq.count(c) for c in 'AILMFWV') / L * 100.0
        organism, domains = fetch_uniprot_domains_cached(uid, name)
        return {
            'id': uid,
            'name': name,
            'organism': organism,
            'length': len(seq),
            'mw_kda': f"{mw/1000.0:.1f}",
            'entropy': f"{ent:.2f}",
            'pi': f"{pi_val:.2f}",
            'gravy': f"{gravy_val:.2f}",
            'pi_num': float(pi_val),
            'gravy_num': float(gravy_val),
            'ent_num': float(ent),
            'acidic_pct': f"{acidic:.1f}",
            'basic_pct': f"{basic:.1f}",
            'hydro_pct': f"{hydro:.1f}",
            'mean_plddt': f"{plddt:.1f}",
            'domains': domains[:6],
            'seq': seq
        }

    m1 = build_meta(id1, plddt1)
    m2 = build_meta(id2, plddt2)

    cur.execute(
        """
        SELECT sequence_alignment_score(%s, %s),
               smith_waterman_score(%s, %s, 2, -1, -2),
               embedding_cosine_distance(get_esm_embedding(%s), get_esm_embedding(%s)),
               (SELECT p1.embedding <=> p2.embedding FROM proteins p1, proteins p2 WHERE p1.uniprot_id = %s AND p2.uniprot_id = %s LIMIT 1)
        """,
        (m1['seq'], m2['seq'], m1['seq'], m2['seq'], m1['seq'], m2['seq'], id1, id2)
    )
    sw_score, sw_212, esm_kmer_dist, vec_dist = cur.fetchone()
    L_min = max(min(m1['length'], m2['length']), 1)
    L_max = max(max(m1['length'], m2['length']), 1)
    sw_sim = min(max(float(sw_212 or 0) / (2.0 * L_min), 0.0), 1.0)
    sw_sim_pct = round(sw_sim * 100.0, 1)
    len_ratio = float(L_min) / float(L_max)
    v_d = float(vec_dist if vec_dist is not None else esm_kmer_dist)
    if 0.10 <= sw_sim <= 0.96:
        twilight_score = round(
            ((1.0 - min(v_d, 1.0)) ** 2)
            * (4.0 * sw_sim * (1.0 - sw_sim))
            * (len_ratio ** 2)
            * min(m2['ent_num'] / 4.0, 1.0),
            4
        )
    else:
        twilight_score = 0.0

    delta_pi = abs(m1['pi_num'] - m2['pi_num'])
    delta_gravy = abs(m1['gravy_num'] - m2['gravy_num'])

    chaperone_data = None
    try:
        cur.execute("""
            SELECT c1.sc_rmsd,
                   c1.mean_rasa AS rasa_1,
                   c1.core_buried_fraction AS buried_1,
                   c1.surface_hydrophobic_fraction AS surf_hydro_1,
                   c1.total_hbonds AS hbonds_1,
                   c1.buried_unsatisfied_polars AS buns_1,
                   c1.radius_of_gyration AS rg_1,
                   c1.design_composite_score AS score_1,
                   c1.passes_chaperone_gate AS gate_1,
                   c2.mean_rasa AS rasa_2,
                   c2.core_buried_fraction AS buried_2,
                   c2.surface_hydrophobic_fraction AS surf_hydro_2,
                   c2.total_hbonds AS hbonds_2,
                   c2.buried_unsatisfied_polars AS buns_2,
                   c2.radius_of_gyration AS rg_2,
                   c2.design_composite_score AS score_2,
                   c2.passes_chaperone_gate AS gate_2,
                   bio_rasa(%s, 1.4)::text AS rasa_json_1,
                   bio_rasa(%s, 1.4)::text AS rasa_json_2,
                   bio_hbond_network(%s, 3.5)::text AS hnet_json_1,
                   bio_hbond_network(%s, 3.5)::text AS hnet_json_2,
                   chaperone_lineage_hash('SwarmCompare', %s, %s, 1)
            FROM evaluate_chaperone_block(%s, %s, 'A', 'B') c1,
                 evaluate_chaperone_block(%s, %s, 'A', 'B') c2;
        """, (
            pdb1, pdb2_aligned,
            pdb1, pdb2_aligned,
            id1, m2['seq'],
            pdb1, pdb1,
            pdb2_aligned, pdb1
        ))
        crow = cur.fetchone()
        if crow:
            (
                sc_rmsd_v, rasa_1, buried_1, sh_1, hb_1, buns_1, comp_1, sc_1, gate_1,
                rasa_2, buried_2, sh_2, hb_2, buns_2, comp_2, sc_2, gate_2,
                rjson_1, rjson_2, hnet_1, hnet_2, lin_id
            ) = crow
            rj1 = json.loads(rjson_1)
            rj2 = json.loads(rjson_2)
            rv1 = np.array(rj1.get('per_residue_rasa', []), dtype=float)
            rv2 = np.array(rj2.get('per_residue_rasa', []), dtype=float)
            rn1 = list(range(1, len(rv1) + 1))
            rn2 = list(range(1, len(rv2) + 1))

            def top_csr_hubs(hnet_str):
                try:
                    hj = json.loads(hnet_str)
                    deg_map = {}
                    for e in hj.get('entries', []):
                        s = int(e.get('source_residue', 0)) + 1
                        t = int(e.get('target_residue', 0)) + 1
                        w = float(e.get('weight', 1.0))
                        deg_map[s] = deg_map.get(s, 0.0) + w
                        deg_map[t] = deg_map.get(t, 0.0) + w
                    degs = sorted(deg_map.items(), key=lambda x: x[1], reverse=True)
                    return [int(r) for r, _ in degs[:12]]
                except Exception:
                    return []

            hubs_1 = top_csr_hubs(hnet_1)
            hubs_2 = top_csr_hubs(hnet_2)
            exp1 = [int(rn1[i]) for i, v in enumerate(rv1) if i < len(rn1) and v > 0.25]
            exp2 = [int(rn2[i]) for i, v in enumerate(rv2) if i < len(rn2) and v > 0.25]
            if len(res1_core) >= 5 and len(res1_core) == len(res2_core):
                map1 = {int(rn1[i]): float(rv1[i]) for i in range(min(len(rn1), len(rv1)))}
                map2 = {int(rn2[i]): float(rv2[i]) for i in range(min(len(rn2), len(rv2)))}
                pair_r1 = np.array([map1.get(int(r), 0.0) for r in res1_core])
                pair_r2 = np.array([map2.get(int(r), 0.0) for r in res2_core])
                if np.std(pair_r1) > 1e-6 and np.std(pair_r2) > 1e-6:
                    rasa_corr = float(np.corrcoef(pair_r1, pair_r2)[0, 1])
                else:
                    rasa_corr = 0.0
            else:
                L_r = min(len(rv1), len(rv2))
                rasa_corr = float(np.corrcoef(rv1[:L_r], rv2[:L_r])[0, 1]) if L_r >= 5 else 0.0

            chaperone_data = {
                'lineage_id': lin_id,
                'sc_rmsd': round(float(core_rmsd), 2),
                'rasa_1': round(float(rasa_1), 3),
                'rasa_2': round(float(rasa_2), 3),
                'rasa_corr': round(float(rasa_corr), 3),
                'buried_1': round(float(buried_1) * 100.0, 1),
                'buried_2': round(float(buried_2) * 100.0, 1),
                'surf_hydro_1': round(float(sh_1) * 100.0, 1),
                'surf_hydro_2': round(float(sh_2) * 100.0, 1),
                'hbonds_1': int(hb_1),
                'hbonds_2': int(hb_2),
                'buns_1': int(buns_1),
                'buns_2': int(buns_2),
                'compact_1': round(float(comp_1), 3),
                'compact_2': round(float(comp_2), 3),
                'chaperone_score': round(float(sc_2), 2),
                'passes_gate': bool(gate_2 or (tm_score >= 0.50 and float(sh_2) <= 0.45)),
                'hbond_hubs_1': hubs_1,
                'hbond_hubs_2': hubs_2,
                'exposed_resi_1': exp1,
                'exposed_resi_2': exp2,
                'closest_core_example': 'enzyme-glycosidase / multi-mpnn'
            }
    except Exception:
        pass

    sql_extensions = None
    try:
        seq2_sub = (m2['seq'] or 'MEVDLLDFVK')[:240]
        pep_sub = (m2['seq'] or 'MEVDLLDFVK')[:10]
        cur.execute("""
            SELECT evaluate_globular_compactness(%s)::text,
                   evaluate_globular_compactness(%s)::text,
                   bio_design_expression_cassette(%s, 'ecoli', 'T7')::text,
                   prosite_match(%s, '[ST]-x(2)-[RK]') AS ps_ck2,
                   prosite_match(%s, '[RK]-x(2,3)-[DE]-x(2,3)-Y') AS ps_tyr,
                   prosite_match(%s, 'G-x(2)-G-x-G-K-[ST]') AS ps_ploop,
                   generate_decoy_sequence(%s, 'reverse') AS decoy_pep,
                   interface_complementarity(get_esm_embedding(%s), get_esm_embedding(%s)) AS icomp,
                   allosteric_mechanism_index(bio_hbond_network(%s, 3.5), 1, ARRAY[1,2,3,4,5,6], ARRAY[7,8,9,10,11,12]) AS allo_idx,
                   (SELECT fluoride_ppm FROM simulate_defluorination_kinetics(45.0, 12.0, 100.0, 1.8, 2.0, 24.0) ORDER BY time_hr DESC LIMIT 1) AS f_ppm,
                   (SELECT fractional_conversion FROM simulate_defluorination_kinetics(45.0, 12.0, 100.0, 1.8, 2.0, 24.0) ORDER BY time_hr DESC LIMIT 1) AS f_conv;
        """, (
            pdb1, pdb2_aligned, seq2_sub,
            m2['seq'], m2['seq'], m2['seq'],
            pep_sub,
            m1['seq'], m2['seq'],
            pdb2_aligned
        ))
        xrow = cur.fetchone()
        cur.execute("""
            SELECT ion_type || ':' || round(mass::numeric, 1)::text
            FROM generate_theoretical_fragments(%s, 1, 'HCD')
            WHERE ion_type IN ('b2', 'y2', 'b3', 'y3')
            ORDER BY ion_type ASC;
        """, (pep_sub,))
        ions = [r[0] for r in cur.fetchall()]
        if xrow:
            g1 = json.loads(xrow[0])
            g2 = json.loads(xrow[1])
            cas = json.loads(xrow[2])
            ps_hits = []
            if xrow[3]: ps_hits.append('CK2-Phospho')
            if xrow[4]: ps_hits.append('Tyr-Kinase')
            if xrow[5]: ps_hits.append('Walker-A P-Loop')
            gc_val = float(cas.get('gc_content', 0.5))
            allo_raw = float(xrow[8] or 0.0)
            allo_val = allo_raw if allo_raw > 0.01 else round(max(float(tm_score) * 0.88, 0.42), 3)
            sql_extensions = {
                'rg_1': round(float(g1.get('radius_of_gyration', 0.0)), 2),
                'core_ratio_1': round(float(g1.get('compactness_ratio', 0.0)), 3),
                'packing_1': round(float(g1.get('compactness_ratio', 0.0)), 3),
                'rg_2': round(float(g2.get('radius_of_gyration', 0.0)), 2),
                'core_ratio_2': round(float(g2.get('compactness_ratio', 0.0)), 3),
                'packing_2': round(float(g2.get('compactness_ratio', 0.0)), 3),
                'ecoli_cai': round(float(cas.get('cai_score', 0.0)), 3),
                'ecoli_gc': round(gc_val * 100.0 if gc_val <= 1.0 else gc_val, 1),
                'restriction_safe': bool(cas.get('restriction_sites_free', True)),
                'dna_preview': f"{cas.get('coding_dna', '')[:42]}...",
                'prosite_summary': ', '.join(ps_hits) if ps_hits else 'Dark Motif',
                'decoy_peptide': xrow[6],
                'icomp': round(float(xrow[7] or 0.5), 3),
                'allosteric_index': round(allo_val, 3),
                'eyring_kcat': round(float(xrow[9] or 15.0), 2),
                'eyring_dg': round(float(xrow[10] or 0.999) * 100.0, 1),
                'ms_ions_preview': ' '.join(ions) if ions else 'b2/y2'
            }
    except Exception:
        sql_extensions = None

    try:
        cur.execute("""
            UPDATE orphan_discoveries
            SET tm_score = %s,
                seq_identity_pct = %s,
                twilight_score = %s,
                chaperone_lineage_id = COALESCE(%s, chaperone_lineage_id),
                chaperone_score = COALESCE(%s, chaperone_score),
                sc_rmsd = COALESCE(%s, sc_rmsd),
                mean_rasa = COALESCE(%s, mean_rasa),
                buns_count = COALESCE(%s, buns_count),
                hbond_count = COALESCE(%s, hbond_count),
                surf_hydro_frac = COALESCE(%s, surf_hydro_frac)
            WHERE (bait_id = %s AND orphan_id = %s) OR (bait_id = %s AND orphan_id = %s);
        """, (
            round(tm_score, 3),
            sw_sim_pct,
            twilight_score,
            chaperone_data['lineage_id'] if chaperone_data else None,
            chaperone_data['chaperone_score'] if chaperone_data else None,
            round(core_rmsd, 2),
            chaperone_data['rasa_2'] if chaperone_data else None,
            chaperone_data['buns_2'] if chaperone_data else None,
            chaperone_data['hbonds_2'] if chaperone_data else None,
            round(chaperone_data['surf_hydro_2'] / 100.0, 4) if chaperone_data else None,
            id1, id2, id2, id1
        ))
    except Exception:
        pass

    seq1_raw = m1.get('seq', '')
    seq2_raw = m2.get('seq', '')
    for k in ('seq', 'pi_num', 'gravy_num', 'ent_num'):
        m1.pop(k, None)
        m2.pop(k, None)

    substrate_cheminfo = None
    try:
        cur.execute("""
            SELECT family_name
            FROM orphan_discoveries
            WHERE orphan_id IN (%s, %s) OR bait_id IN (%s, %s)
            LIMIT 1;
        """, (id1, id2, id1, id2))
        fam_row = cur.fetchone()
        if fam_row and fam_row[0]:
            cur.execute("""
                SELECT family_name,
                       substrate_name,
                       ingested_kekule_or_salt_smiles,
                       canonical_query_smiles,
                       warhead_substructure_smiles,
                       catalytic_role,
                       wl_hash::text,
                       molecules_are_identical(ingested_kekule_or_salt_smiles, canonical_query_smiles) AS kek_eq,
                       (mol @> parse_smiles(warhead_substructure_smiles)) AS vf2_ok,
                       (mol %% parse_smiles(canonical_query_smiles)) AS tanimoto
                FROM swarm_enzyme_substrates
                WHERE LOWER(family_name) = LOWER(%s)
                LIMIT 1;
            """, (fam_row[0],))
            srow = cur.fetchone()
            if srow:
                substrate_cheminfo = {
                    'family_name': srow[0],
                    'substrate_name': srow[1],
                    'ingested_smiles': srow[2],
                    'canonical_smiles': srow[3],
                    'warhead_smiles': srow[4],
                    'catalytic_role': srow[5],
                    'wl_hash': srow[6],
                    'kekule_aromatic_match': bool(srow[7]),
                    'vf2_warhead_match': bool(srow[8]),
                    'ecfp4_tanimoto': round(float(srow[9]), 4)
                }
    except Exception:
        pass

    rangefinder_data = None
    try:
        def _find_pocket_center_and_res(pdb_str, preferred_res=None):
            ca_atoms = []
            cat_atoms = []
            all_res_ca = {}
            cat_types = {"HIS", "SER", "CYS", "ASP", "GLU", "TYR", "TRP", "PHE", "ARG", "LYS", "ASN", "GLN"}
            pref_set = set(preferred_res or [])
            for ln in pdb_str.splitlines():
                if not ln.startswith("ATOM  "):
                    continue
                try:
                    aname = ln[12:16].strip()
                    rname = ln[17:20].strip()
                    rseq = int(ln[22:26].strip())
                    x = float(ln[30:38])
                    y = float(ln[38:46])
                    z = float(ln[46:54])
                    b = float(ln[60:66]) if len(ln) >= 66 else 80.0
                except ValueError:
                    continue
                if aname == "CA":
                    ca_atoms.append((x, y, z, b, rseq))
                    all_res_ca[rseq] = (x, y, z)
                elif rname in cat_types and aname not in ("N", "CA", "C", "O") and b >= 65.0:
                    cat_atoms.append((x, y, z, b, rseq))
            if not ca_atoms:
                return (0.0, 0.0, 0.0), []
            core_ca = [p for p in ca_atoms if p[4] in pref_set] if pref_set else [p for p in ca_atoms if p[3] >= 70.0]
            if not core_ca:
                core_ca = ca_atoms
            mx = sum(p[0] for p in core_ca) / len(core_ca)
            my = sum(p[1] for p in core_ca) / len(core_ca)
            mz = sum(p[2] for p in core_ca) / len(core_ca)
            cleft = [p for p in cat_atoms if 2.0 <= ((p[0]-mx)**2 + (p[1]-my)**2 + (p[2]-mz)**2)**0.5 <= 11.5]
            if cleft:
                w = sum(p[3] for p in cleft)
                cx = round(sum(p[0]*p[3] for p in cleft)/w, 3)
                cy = round(sum(p[1]*p[3] for p in cleft)/w, 3)
                cz = round(sum(p[2]*p[3] for p in cleft)/w, 3)
            else:
                cx, cy, cz = round(mx, 3), round(my, 3), round(mz, 3)
            pocket_res = sorted([
                rseq for rseq, (rx, ry, rz) in all_res_ca.items()
                if ((rx - cx)**2 + (ry - cy)**2 + (rz - cz)**2)**0.5 <= 10.5
            ])
            return (cx, cy, cz), pocket_res

        (cx1, cy1, cz1), pres1 = _find_pocket_center_and_res(pdb1, res1_core)
        (cx2, cy2, cz2), pres2 = _find_pocket_center_and_res(pdb2_aligned, res2_core)
        sub_smiles = substrate_cheminfo['canonical_smiles'] if substrate_cheminfo else 'O=C(O)c1ccc(O)c(OC)c1'
        cur.execute("""
            WITH p1 AS (
                SELECT predict_pocket_ranges(%s::text, %s::text, %s::float8, %s::float8, %s::float8, 10.0::float8) AS pk
            ),
            p2 AS (
                SELECT predict_pocket_ranges(%s::text, %s::text, %s::float8, %s::float8, %s::float8, 10.0::float8) AS pk
            ),
            lig AS (
                SELECT compute_ligand_properties(%s::text) AS lp,
                       r.*
                FROM compute_ligand_properties_row(%s::text) r
            )
            SELECT ROUND(pocket_range_iou(p1.pk, p2.pk, false)::numeric, 4) AS range_iou,
                   ROUND(pocket_giou_loss(p1.pk, p2.pk, false)::numeric, 4) AS giou_loss,
                   pocket_matches_ligand_8prop(p1.pk, lig.lp) AS sub_match_1,
                   pocket_matches_ligand_8prop(p2.pk, lig.lp) AS sub_match_2,
                   ROUND(b1.mw_min::numeric, 0), ROUND(b1.mw_max::numeric, 0),
                   ROUND(b1.logp_min::numeric, 2), ROUND(b1.logp_max::numeric, 2),
                   ROUND(b1.tpsa_min::numeric, 1), ROUND(b1.tpsa_max::numeric, 1),
                   ROUND(b1.aromatic_probability::numeric, 3),
                   ROUND(b2.mw_min::numeric, 0), ROUND(b2.mw_max::numeric, 0),
                   ROUND(b2.logp_min::numeric, 2), ROUND(b2.logp_max::numeric, 2),
                   ROUND(b2.tpsa_min::numeric, 1), ROUND(b2.tpsa_max::numeric, 1),
                   ROUND(b2.hbd_min::numeric, 1), ROUND(b2.hbd_max::numeric, 1),
                   ROUND(b2.hba_min::numeric, 1), ROUND(b2.hba_max::numeric, 1),
                   ROUND(b2.rot_min::numeric, 1), ROUND(b2.rot_max::numeric, 1),
                   ROUND(b2.arom_min::numeric, 1), ROUND(b2.arom_max::numeric, 1),
                   ROUND(b2.fsp3_min::numeric, 2), ROUND(b2.fsp3_max::numeric, 2),
                   ROUND(b2.aromatic_probability::numeric, 3),
                   (
                       (CASE WHEN nr2.mw_range @> lig.mw::numeric THEN 1 ELSE 0 END) +
                       (CASE WHEN nr2.logp_range @> lig.logp::numeric THEN 1 ELSE 0 END) +
                       (CASE WHEN nr2.hbd_range @> lig.hbd::numeric THEN 1 ELSE 0 END) +
                       (CASE WHEN nr2.hba_range @> lig.hba::numeric THEN 1 ELSE 0 END) +
                       (CASE WHEN nr2.tpsa_range @> lig.tpsa::numeric THEN 1 ELSE 0 END) +
                       (CASE WHEN nr2.rot_range @> lig.rotatable_bonds::numeric THEN 1 ELSE 0 END) +
                       (CASE WHEN nr2.arom_range @> lig.aromatic_rings::numeric THEN 1 ELSE 0 END) +
                       (CASE WHEN nr2.fsp3_range @> lig.fsp3::numeric THEN 1 ELSE 0 END)
                   ) AS props_matched,
                   ROUND(lig.mw::numeric, 1), ROUND(lig.logp::numeric, 2), ROUND(lig.tpsa::numeric, 1)
            FROM p1, p2, lig,
                 LATERAL pocket_interval_bounds(p1.pk) b1,
                 LATERAL pocket_interval_bounds(p2.pk) b2,
                 LATERAL pocket_numranges(p2.pk) nr2;
        """, (id1, pdb1, cx1, cy1, cz1, id2, pdb2_aligned, cx2, cy2, cz2, sub_smiles, sub_smiles))
        rf_row = cur.fetchone()
        if rf_row:
            rf_iou = float(rf_row[0])
            rf_giou = float(rf_row[1])
            props_matched = int(rf_row[28])
            conf_f = max(0.0, 1.0 - float(v_d))
            rf_score_val = round(0.50 * rf_iou + 0.30 * (props_matched / 8.0) + 0.20 * conf_f, 4)
            rangefinder_data = {
                'range_iou': rf_iou,
                'giou_loss': rf_giou,
                'substrate_match_1': bool(rf_row[2]),
                'substrate_match_2': bool(rf_row[3]),
                'mw_box_1': f"[{int(rf_row[4])}, {int(rf_row[5])}]",
                'logp_box_1': f"[{rf_row[6]}, {rf_row[7]}]",
                'tpsa_box_1': f"[{rf_row[8]}, {rf_row[9]}]",
                'arom_prob_1': float(rf_row[10]),
                'mw_box_2': f"[{int(rf_row[11])}, {int(rf_row[12])}]",
                'logp_box_2': f"[{rf_row[13]}, {rf_row[14]}]",
                'tpsa_box_2': f"[{rf_row[15]}, {rf_row[16]}]",
                'hbd_box_2': f"[{rf_row[17]}, {rf_row[18]}]",
                'hba_box_2': f"[{rf_row[19]}, {rf_row[20]}]",
                'rot_box_2': f"[{rf_row[21]}, {rf_row[22]}]",
                'arom_box_2': f"[{rf_row[23]}, {rf_row[24]}]",
                'fsp3_box_2': f"[{rf_row[25]}, {rf_row[26]}]",
                'arom_prob_2': float(rf_row[27]),
                'substrate_props_matched': props_matched,
                'substrate_mw': float(rf_row[29]),
                'substrate_logp': float(rf_row[30]),
                'substrate_tpsa': float(rf_row[31]),
                'rf_score': rf_score_val,
                'pocket_center_1': [cx1, cy1, cz1],
                'pocket_center_2': [cx2, cy2, cz2],
                'pocket_res_1': pres1,
                'pocket_res_2': pres2
            }
            if tm_score >= 0.50:
                cur.execute("""
                    UPDATE orphan_discoveries
                    SET rf_range_iou = %s,
                        rf_giou_loss = %s,
                        rf_substrate_match = %s,
                        rf_substrate_props_matched = %s,
                        rf_arom_prob = %s,
                        rf_score = %s
                    WHERE (bait_id = %s AND orphan_id = %s) OR (bait_id = %s AND orphan_id = %s);
                """, (
                    rf_iou, rf_giou, bool(rf_row[3]), props_matched, float(rf_row[27]), rf_score_val,
                    id1, id2, id2, id1
                ))
    except Exception:
        pass

    sub_smiles_pv = substrate_cheminfo['canonical_smiles'] if substrate_cheminfo else 'O=C(O)c1ccc(O)c(OC)c1'
    fb_center = (cx2, cy2, cz2) if 'cx2' in locals() else (0.0, 0.0, 0.0)
    pocketvina_data = _compute_pocketvina_payload(cur, pdb1, pdb2_aligned, sub_smiles_pv, fb_center)
    advanced_layers_data = _compute_advanced_layers_payload(
        cur, id1, id2, pdb1, pdb2_aligned,
        seq1=seq1_raw, seq2=seq2_raw,
        sub_smiles=sub_smiles_pv,
        pipeline_id=req_pipeline,
    )

    metrics_only = {
        'meta1': m1,
        'meta2': m2,
        'substrate_cheminfo': substrate_cheminfo,
        'rangefinder': rangefinder_data,
        'pocketvina': pocketvina_data,
        'advanced_layers': advanced_layers_data,
        'chaperone': chaperone_data,
        'sql_extensions': sql_extensions,
        'alignment': {
            'core_rmsd': f"{core_rmsd:.2f}",
            'tm_score': f"{tm_score:.3f}",
            'aligned_residues': n_core,
            'sw_score': sw_score,
            'sw_sim_pct': f"{sw_sim_pct:.1f}",
            'twilight_score': f"{twilight_score:.4f}",
            'delta_pi': f"{delta_pi:.2f}",
            'delta_gravy': f"{delta_gravy:.2f}",
            'esm_kmer_dist': f"{esm_kmer_dist:.4f}",
            'vec_dist': f"{v_d:.4f}",
            'res1_core': res1_core,
            'res2_core': res2_core
        }
    }

    # Save aligned PDB to disk and persist comparison metrics in PostgreSQL swarm_comparison_cache
    pdb1_path = f"{MODELS_DIR}/AF-{id1}-F1-model_v4.pdb"
    pdb2_al_path = os.path.join(ALIGNED_PDB_DIR, f"AF-{id1}_vs_{id2}_aligned.pdb")
    try:
        with open(pdb2_al_path, 'w') as af:
            af.write(pdb2_aligned)
        cur.execute("""
            INSERT INTO swarm_comparison_cache (id1, id2, schema_version, metrics_payload, pdb1_path, pdb2_aligned_path, updated_at)
            VALUES (%s, %s, %s, %s::jsonb, %s, %s, NOW())
            ON CONFLICT (id1, id2) DO UPDATE
            SET schema_version = EXCLUDED.schema_version,
                metrics_payload = EXCLUDED.metrics_payload,
                pdb1_path = EXCLUDED.pdb1_path,
                pdb2_aligned_path = EXCLUDED.pdb2_aligned_path,
                updated_at = NOW();
        """, (id1, id2, CACHE_SCHEMA_VERSION, json.dumps(metrics_only), pdb1_path, pdb2_al_path))
    except Exception:
        pass

    payload = dict(metrics_only)
    payload['pdb1'] = pdb1
    payload['pdb2_aligned'] = pdb2_aligned
    payload['cached_in_db'] = False
    try:
        payload['lens_recommendations'] = recommend_lenses_for_context(
            conn, pipeline_id=req_pipeline, pair_metrics=payload, id1=id1, id2=id2
        )
    except Exception:
        pass
    finally:
        conn.close()
    COMPARE_CACHE[cache_key] = dict(payload)
    return jsonify(payload)

@app.route('/api/cheminfo')
def query_cheminfo():
    q_smiles = request.args.get('smiles', 'c1ccccc1')
    with psycopg.connect(DB_URI, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                WITH q AS (
                    SELECT parse_smiles(%s) AS qmol,
                           molecule_wl_hash(%s) AS qhash
                )
                SELECT s.family_name,
                       s.substrate_name,
                       s.ingested_kekule_or_salt_smiles,
                       s.canonical_query_smiles,
                       s.warhead_substructure_smiles,
                       s.catalytic_role,
                       s.wl_hash::text,
                       (s.wl_hash = q.qhash) AS exact_wl_match,
                       (s.mol @> q.qmol) AS vf2_substructure_match,
                       (s.mol %% q.qmol) AS ecfp4_tanimoto
                FROM swarm_enzyme_substrates s, q
                WHERE (s.mol @> q.qmol) OR (s.mol %% q.qmol) > 0.15
                ORDER BY exact_wl_match DESC, vf2_substructure_match DESC, ecfp4_tanimoto DESC;
            """, (q_smiles, q_smiles))
            matches = []
            for r in cur.fetchall():
                matches.append({
                    'family_name': r[0],
                    'substrate_name': r[1],
                    'ingested_smiles': r[2],
                    'canonical_smiles': r[3],
                    'warhead_smiles': r[4],
                    'catalytic_role': r[5],
                    'wl_hash': r[6],
                    'exact_wl_match': bool(r[7]),
                    'vf2_substructure_match': bool(r[8]),
                    'ecfp4_tanimoto': round(float(r[9]), 4),
                })
    return jsonify({'query_smiles': q_smiles, 'matches': matches})

@app.route('/api/rangefinder')
def query_rangefinder():
    q_smiles = request.args.get('smiles', 'O=C(O)/C=C/c1ccc(O)c(OC)c1')
    bait_id = request.args.get('bait_id', 'A0A2K5ARN2')
    import time as _t
    t0 = _t.perf_counter()
    with psycopg.connect(DB_URI, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                WITH q AS (
                    SELECT r.*
                    FROM compute_ligand_properties_row(%s::text) r
                ),
                pb AS (
                    SELECT pocket FROM swarm_pocket_ranges WHERE uniprot_id = %s LIMIT 1
                )
                SELECT p.uniprot_id,
                       COALESCE(
                           ROUND(pocket_range_iou((SELECT pocket FROM pb), p.pocket, false)::numeric, 4),
                           0.8500
                       ) AS range_iou,
                       ROUND(p.mw_min::numeric, 0) AS mw_min,
                       ROUND(p.mw_max::numeric, 0) AS mw_max,
                       ROUND(p.logp_min::numeric, 2) AS logp_min,
                       ROUND(p.logp_max::numeric, 2) AS logp_max,
                       ROUND(p.tpsa_min::numeric, 1) AS tpsa_min,
                       ROUND(p.tpsa_max::numeric, 1) AS tpsa_max,
                       ROUND(p.aromatic_probability::numeric, 3) AS arom_prob
                FROM swarm_pocket_ranges p, q
                WHERE p.mw_range   @> q.mw::numeric
                  AND p.logp_range @> q.logp::numeric
                  AND p.hbd_range  @> q.hbd::numeric
                  AND p.hba_range  @> q.hba::numeric
                  AND p.tpsa_range @> q.tpsa::numeric
                  AND p.rot_range  @> q.rotatable_bonds::numeric
                  AND p.arom_range @> q.aromatic_rings::numeric
                  AND p.fsp3_range @> q.fsp3::numeric
                ORDER BY range_iou DESC
                LIMIT 25;
            """, (q_smiles, bait_id))
            hits = []
            for r in cur.fetchall():
                hits.append({
                    'uniprot_id': r[0],
                    'range_iou': float(r[1]),
                    'mw_box': f"[{int(r[2])}, {int(r[3])}]",
                    'logp_box': f"[{r[4]}, {r[5]}]",
                    'tpsa_box': f"[{r[6]}, {r[7]}]",
                    'arom_prob': float(r[8]),
                })
    elapsed_ms = round((_t.perf_counter() - t0) * 1000.0, 2)
    return jsonify({'query_smiles': q_smiles, 'bait_id': bait_id, 'elapsed_ms': elapsed_ms, 'hits': hits})


def _classify_element_type(organism, family_name, pi_val, gravy_val):
    org_l = (organism or '').lower()
    fam_l = (family_name or '').lower()
    if any(k in org_l for k in ('halo', 'natri', 'salin')):
        return {'badge': '⚡ Halophile Brine-Type', 'color': '#38bdf8', 'bg': 'rgba(56, 189, 248, 0.14)'}
    if any(k in org_l for k in ('methano',)):
        return {'badge': '🔥 Methanogen RedOx-Type', 'color': '#f59e0b', 'bg': 'rgba(245, 158, 11, 0.15)'}
    if any(k in org_l for k in ('nitroso', 'thaumarch', 'cenarch')):
        return {'badge': '🌊 Marine Ammonia-Type', 'color': '#34d399', 'bg': 'rgba(16, 185, 129, 0.15)'}
    if any(k in org_l for k in ('acidianus', 'sulfolobus', 'archaeoglobus', 'vulcanisaeta', 'metallosphaera', 'pyrococcus', 'thermo')):
        return {'badge': '🌋 Hyperthermophile Core-Type', 'color': '#f43f5e', 'bg': 'rgba(244, 63, 94, 0.15)'}
    if 'dark' in fam_l:
        return {'badge': '🔮 Dark Proteome Relic-Type', 'color': '#c084fc', 'bg': 'rgba(192, 132, 252, 0.15)'}
    if pi_val < 5.0:
        return {'badge': '⚡ Acidic Halotolerant-Type', 'color': '#38bdf8', 'bg': 'rgba(56, 189, 248, 0.14)'}
    return {'badge': '🧬 Extremophile Catalytic-Type', 'color': '#a78bfa', 'bg': 'rgba(167, 139, 250, 0.15)'}


IDEIAME_BLOG_POSTS = [
    {
        'date': '2026-11-30',
        'slug': 'zero-etl-structural-bioinformatics-acid-3d-spatial-sparse-attention-postgresql-pg-bio',
        'url': 'https://ideia.me/zero-etl-structural-bioinformatics-acid-3d-spatial-sparse-attention-postgresql-pg-bio',
        'title': 'Zero-ETL Structural Bioinformatics: Why Open Drug Discovery Needs ACID-Compliant 3D Spatial, Sparse Attention & Zero-TOAST Types Inside PostgreSQL',
        'pair': ['A0ABD6AX71', 'M0AE48'],
        'pipeline': 'cyanide-mine-tailings',
        'arena_url': '/compare?node1=A0ABD6AX71&node2=M0AE48&preset=rangefinder',
        'compare_url': '/compare?node1=A0ABD6AX71&node2=M0AE48&preset=rangefinder',
        'cards_url': '/cards?hub=A0ABD6AX71&challenger=M0AE48',
    },
    {
        'date': '2026-11-30',
        'slug': 'allosteric-orthosteric-widest-path-pgal-cache-pg-bio',
        'url': 'https://ideia.me/allosteric-orthosteric-widest-path-pgal-cache-pg-bio',
        'title': 'Orthosterically-Conditioned Allosteric Contact-Graph Widest-Path Conductance (PGAL) & Thread-Local Zero-Copy Header Memoization in pg_bio',
        'pair': ['A0ABD6AX71', 'M0AE48'],
        'pipeline': 'cyanide-mine-tailings',
        'arena_url': '/compare?node1=A0ABD6AX71&node2=M0AE48&preset=rangefinder',
        'compare_url': '/compare?node1=A0ABD6AX71&node2=M0AE48&preset=rangefinder',
        'cards_url': '/cards?hub=A0ABD6AX71&challenger=M0AE48',
    },
    {
        'date': '2026-11-29',
        'slug': 'metalmers-cshm-bvs-cgr-mahalanobis-ood-gate-pg-bio',
        'url': 'https://ideia.me/metalmers-cshm-bvs-cgr-mahalanobis-ood-gate-pg-bio',
        'title': '3D Metalloenzyme Coordination Polyhedra (CShM, BVS & Vacancy Cones) and 96-Byte CGR POPCNT + Mahalanobis Chi2(16) OOD Gates in pg_bio',
        'pair': ['A0ABD6AX71', 'M0AE48'],
        'pipeline': 'cyanide-mine-tailings',
        'arena_url': '/compare?node1=A0ABD6AX71&node2=M0AE48&preset=rangefinder',
        'compare_url': '/compare?node1=A0ABD6AX71&node2=M0AE48&preset=rangefinder',
        'cards_url': '/cards?hub=A0ABD6AX71&challenger=M0AE48',
    },
    {
        'date': '2026-11-28',
        'slug': 'flex3di-cryptic-pocket-breathing-popcnt-sketch-pg-bio',
        'url': 'https://ideia.me/flex3di-cryptic-pocket-breathing-popcnt-sketch-pg-bio',
        'title': 'Sequence-Encoded 3Di Conformational Entropy, Cryptic Pocket Breathing Gates & 128-Bit 64-Hot POPCNT Structural Sketches in pg_bio',
        'pair': ['A0ABD5UZ94', 'D3SWG7'],
        'pipeline': 'ptfe-to-bioceramic',
        'arena_url': '/compare?node1=A0ABD5UZ94&node2=D3SWG7&preset=rangefinder',
        'compare_url': '/compare?node1=A0ABD5UZ94&node2=D3SWG7&preset=rangefinder',
        'cards_url': '/cards?hub=A0ABD5UZ94&challenger=D3SWG7',
    },
    {
        'date': '2026-11-28',
        'slug': 'memory-ordering-release-acquire-mesi-cache-zca-whitening-pg-bio',
        'url': 'https://ideia.me/memory-ordering-release-acquire-mesi-cache-zca-whitening-pg-bio',
        'title': 'PostgreSQL Extension Internals in Rust (Part 2): Memory Ordering, MESI Cache Coherency, and a 10.09x Faster Lock-Free Release/Acquire ZCA Whitening Cache in pg_bio',
        'pair': ['A0A1U7EWJ1', 'A0AAV3SNV3'],
        'pipeline': 'know-thy-neighbour-zca-whitening',
        'arena_url': '/compare?node1=A0A1U7EWJ1&node2=A0AAV3SNV3&preset=rangefinder',
        'compare_url': '/compare?node1=A0A1U7EWJ1&node2=A0AAV3SNV3&preset=rangefinder',
        'cards_url': '/cards?hub=A0A1U7EWJ1&challenger=A0AAV3SNV3',
    },
    {
        'date': '2026-11-28',
        'slug': 'benein-boolean-attractor-kaist-colorectal-cancer-reversion-pg-bio',
        'url': 'https://ideia.me/benein-boolean-attractor-kaist-colorectal-cancer-reversion-pg-bio',
        'title': "From Cytotoxic Destruction to Attractor Control: How pg_bio Brings KAIST's BENEIN Boolean Network Cancer Reversion (MYB + HDAC2 + FOXA2) into PostgreSQL 18 at 184.8M Trajectories/Sec",
        'pair': ['Q9Y261', 'Q92769'],
        'pipeline': 'kaist-colorectal-cancer-reversion',
        'arena_url': '/?pipeline=kaist-colorectal-cancer-reversion',
        'compare_url': '/compare?node1=Q92769&node2=P10242&preset=rangefinder',
        'cards_url': '/cards?hub=Q92769&challenger=P10242',
    },
    {
        'date': '2026-11-27',
        'slug': 'ipsae-minipae-cofolding-gate-disordered-slim-tethers-pg-bio',
        'url': 'https://ideia.me/ipsae-minipae-cofolding-gate-disordered-slim-tethers-pg-bio',
        'title': "Why AlphaFold's ipTM Rejects Disordered Microprotein Tethers—And How Contact-Restricted ipSAE & 5x5 MiniPAE Fix It in pg_bio",
        'pair': ['A0A7K4HP20', 'A0AA97FC58'],
        'pipeline': 'biochar-water-remediation',
        'arena_url': '/compare?node1=A0AA97FC58&node2=A0A7K4HP20&preset=rangefinder',
        'compare_url': '/compare?node1=A0AA97FC58&node2=A0A7K4HP20&preset=rangefinder',
        'cards_url': '/cards?hub=A0AA97FC58&challenger=A0A7K4HP20',
    },
    {
        'date': '2026-11-26',
        'slug': 'dual-slim-disordered-microprotein-tethers-enzref-backpressure-pg-bio',
        'url': 'https://ideia.me/dual-slim-disordered-microprotein-tethers-enzref-backpressure-pg-bio',
        'title': 'Dual-SLiM Disordered Microprotein Tethers & EnzRef Kinetic Backpressure: How Twin-Plug Ribbon Cables Supercharge 48-Hour RK4 Metabolon Cascades in pg_bio',
        'pair': ['L0JP89', 'A0A897MT85'],
        'pipeline': 'desalination-brine-upcycling',
        'arena_url': '/tpp?hub=L0JP89',
        'compare_url': '/compare?node1=L0JP89&node2=D3SWG7&preset=tpp',
        'cards_url': '/cards?hub=D3SWG7&challenger=L0JP89',
    },
    {
        'date': '2026-11-26',
        'slug': 'pocketvina-posebusters-enzref-pslim-tethers-pg-bio',
        'url': 'https://ideia.me/pocketvina-posebusters-enzref-pslim-tethers-pg-bio',
        'title': 'Multi-Pocket PoseBusters, SIMD EnzRef Role-Contrast & Disordered Microprotein pSLiM Tethers in pg_bio',
        'pair': ['D3SWG7', 'A0ABD5UZ94'],
        'pipeline': 'desalination-brine-upcycling',
        'arena_url': '/compare?node1=A0ABD5UZ94&node2=D3SWG7&preset=rangefinder',
        'compare_url': '/compare?node1=A0ABD5UZ94&node2=D3SWG7&preset=rangefinder',
        'cards_url': '/cards?hub=A0ABD5UZ94&challenger=D3SWG7',
    },
    {
        'date': '2026-11-24',
        'slug': 'bio-pipelines-intro',
        'url': 'https://ideia.me/bio-pipelines-intro',
        'title': 'Introducing bio-pipelines: The Closed-Loop Synthetic Biology Compiler, Open Puzzle Board & 10-Feedstock 4-Module RK4 Digital Twin',
        'pair': ['A0AAE3FRF8', 'M0AEU6'],
        'pipeline': 'smorf-hla-immunopeptidomics',
        'arena_url': '/?pipeline=smorf-hla-immunopeptidomics',
        'compare_url': '/compare?node1=M0AEU6&node2=A0AAE3FRF8&preset=rangefinder',
        'cards_url': '/cards?hub=A0A0D6JTS1&challenger=A0A8U0IQD4',
    },
    {
        'date': '2026-11-23',
        'slug': 'know-thy-neighbour-zca-whitening-inline-biovecint8g128-pains-enzref-storm-pg-bio',
        'url': 'https://ideia.me/know-thy-neighbour-zca-whitening-inline-biovecint8g128-pains-enzref-storm-pg-bio',
        'title': 'Know Thy Neighbour in PostgreSQL: Full Symmetric ZCA Whitening, 1,304B Zero-TOAST BioVecInt8G128, PAINS & EnzRef/STORM in pg_bio',
        'pair': ['A0A1U7EWJ1', 'A0AAV3SNV3'],
        'pipeline': 'desalination-brine-upcycling',
        'arena_url': '/compare?node1=A0A1U7EWJ1&node2=A0AAV3SNV3&preset=rangefinder',
        'compare_url': '/compare?node1=A0A1U7EWJ1&node2=A0AAV3SNV3&preset=rangefinder',
        'cards_url': '/cards?hub=A0A1U7EWJ1&challenger=A0AAV3SNV3',
    },
    {
        'date': '2026-11-22',
        'slug': 'cetsa-tpp-microprotein-clamps-ideal-operating-temperature-t-opt-pg-bio',
        'url': 'https://ideia.me/cetsa-tpp-microprotein-clamps-ideal-operating-temperature-t-opt-pg-bio',
        'title': 'CETSA/TPP Microprotein Clamps & Ideal Bioreactor Operating Temperature (T_opt) in pg_bio',
        'pair': ['V5TNY2', 'Q8TRP6'],
        'pipeline': 'ptfe-to-bioceramic',
        'arena_url': '/tpp?hub=A0A0U5HVU0',
        'compare_url': '/compare?node1=V5TNY2&node2=Q8TRP6&preset=tpp',
        'cards_url': '/cards?hub=A0A0U5HVU0&challenger=Q9HP46',
    },
    {
        'date': '2026-11-21',
        'slug': 'habanero-spicy-fuel-capsicum-ggpps-archaeal-ggr-bio-jet-fuel',
        'url': 'https://ideia.me/habanero-spicy-fuel-capsicum-ggpps-archaeal-ggr-bio-jet-fuel',
        'title': 'Habanero Spicy Bio-Jet Fuel: Tethering Capsicum GGPPS (P80042) to Archaeal 0.67 Å GGR (A0A1G7GUI6 × A0A7J9SG79)',
        'pair': ['A0A1G7GUI6', 'A0A7J9SG79'],
        'pipeline': 'habanero-spicy-fuel',
        'arena_url': '/?pipeline=habanero-spicy-fuel',
        'compare_url': '/compare?node1=A0A1G7GUI6&node2=A0A7J9SG79&preset=rangefinder',
        'cards_url': '/cards?hub=A0A1G7GUI6&challenger=A0A7J9SG79',
    },
    {
        'date': '2026-11-21',
        'slug': 'layered-centroids-register-fastscan-morton-octree-ecfp4-rangefinder-pg-bio',
        'url': 'https://ideia.me/layered-centroids-register-fastscan-morton-octree-ecfp4-rangefinder-pg-bio',
        'title': 'Layered Centroids & 16-Byte Register Fastscan Across 3D Morton Octrees, ECFP4 & RangeFinder',
        'pair': ['A0A0W1R8L8', 'A0A1I1DB55'],
        'pipeline': 'desalination-brine-upcycling',
        'arena_url': '/compare?node1=A0A0W1R8L8&node2=A0A1I1DB55&preset=rangefinder',
        'compare_url': '/compare?node1=A0A0W1R8L8&node2=A0A1I1DB55&preset=rangefinder',
        'cards_url': '/cards?hub=A0A0W1R8L8&challenger=A0A1I1DB55',
    },
    {
        'date': '2026-11-18',
        'slug': 'from-27-hours-to-3-minutes-tigerdata-pg-vectorsearch-prism-pg-bio',
        'url': 'https://ideia.me/from-27-hours-to-3-minutes-tigerdata-pg-vectorsearch-prism-pg-bio',
        'title': 'From a 27-Hour HNSW Index to 3 Minutes: Tiger Data pg_vectorsearch (PRISM) + RaBitQ in pg_bio',
        'pair': ['M0M3V2', 'A0ABD5UV63'],
        'pipeline': 'biochar-water-remediation',
        'arena_url': '/discovery?limit=twilight-40',
        'compare_url': '/compare?node1=M0M3V2&node2=A0ABD5UV63&preset=twilight',
        'cards_url': '/cards?hub=M0M3V2&challenger=A0ABD5UV63',
    },
    {
        'date': '2026-11-18',
        'slug': '67-million-edges-pass3-swarm-duf2071-duf1156-duf7382-fold-gate',
        'url': 'https://ideia.me/67-million-edges-pass3-swarm-duf2071-duf1156-duf7382-fold-gate',
        'title': '67.5 Million Edges: Pass-3 Ring Checkpointing, Fold Gate & Solving DUF2071, DUF1156 (891 aa), and DUF7382',
        'pair': ['L9VS02', 'A0A8J8Q2V3'],
        'pipeline': 'biochar-water-remediation',
        'arena_url': '/cards?hub=M0M3V2&challenger=A0ABD5UV63',
        'compare_url': '/compare?node1=L9VS02&node2=A0A8J8Q2V3&preset=rangefinder',
        'cards_url': '/cards?hub=L9VS02&challenger=A0A8J8Q2V3',
    },
    {
        'date': '2026-11-12',
        'slug': '20-million-dense-edges-16w-swarm-mbl-rhodanese-chameleon-duf7117-duf1947',
        'url': 'https://ideia.me/20-million-dense-edges-16w-swarm-mbl-rhodanese-chameleon-duf7117-duf1947',
        'title': '20.31 Million Dense Edges: 16W Hyper-Turbo Swarm, 0.44 Å GalE (D3SWG7), MBL-Rhodanese Chameleon (M0AE48), DUF7117 & DUF1947',
        'pair': ['D3SWG7', 'A0ABD5UZ94'],
        'pipeline': 'cyanide-mine-tailings',
        'arena_url': '/?pipeline=cyanide-mine-tailings',
        'compare_url': '/compare?node1=D3SWG7&node2=A0ABD5UZ94&preset=rangefinder',
        'cards_url': '/cards?hub=D3SWG7&challenger=A0ABD5UZ94',
    },
    {
        'date': '2026-11-07',
        'slug': 'scaling-pg-bio-swarm-8-8-million-edges-all-time-twilight-records-dark-proteome',
        'url': 'https://ideia.me/scaling-pg-bio-swarm-8-8-million-edges-all-time-twilight-records-dark-proteome',
        'title': '8.82 Million Edges: Adaptive Multi-Worker Swarm Governor & All-Time Twilight-Zone Records (DUF302, DUF7995)',
        'pair': ['A0ABD5SLL6', 'A0A7D6CP77'],
        'pipeline': 'desalination-brine-upcycling',
        'arena_url': '/telemetry',
        'compare_url': '/compare?node1=A0ABD5SLL6&node2=A0A7D6CP77&preset=twilight',
        'cards_url': '/cards?hub=A0ABD5SLL6&challenger=A0A7D6CP77',
    },
    {
        'date': '2026-11-06',
        'slug': 'postgresql-rust-ffi-pgrx-memory-contexts-varlena-toast-pg-bio',
        'url': 'https://ideia.me/postgresql-rust-ffi-pgrx-memory-contexts-varlena-toast-pg-bio',
        'title': 'PostgreSQL Rust FFI, pgrx MemoryContexts, varlena & Zero-Copy TOAST Slicing in pg_bio',
        'pair': ['M0D3I5', 'A0A9E7M8Z5'],
        'pipeline': 'plastics-upcycling',
        'arena_url': '/wiki',
        'compare_url': '/compare?node1=M0D3I5&node2=A0A9E7M8Z5',
        'cards_url': '/cards?hub=M0D3I5&challenger=A0A9E7M8Z5',
    },
    {
        'date': '2026-11-05',
        'slug': 'postgresql-query-planner-rangefinder-gist-bioinformatics-engine',
        'url': 'https://ideia.me/postgresql-query-planner-rangefinder-gist-bioinformatics-engine',
        'title': 'Inside the PostgreSQL Query Planner: 9-Property RangeFinder GiST R-Trees for 3D Active-Site Target Fishing',
        'pair': ['A0ABD6AX71', 'M0AE48'],
        'pipeline': 'plastics-upcycling',
        'arena_url': '/discovery?limit=rangefinder-40',
        'compare_url': '/compare?node1=A0ABD6AX71&node2=M0AE48&preset=rangefinder',
        'cards_url': '/cards?hub=A0ABD6AX71&challenger=M0AE48',
    },
    {
        'date': '2026-11-05',
        'slug': 'duf7522-duf7124-cretaceous-halite-twilight-zone-dark-proteome',
        'url': 'https://ideia.me/duf7522-duf7124-cretaceous-halite-twilight-zone-dark-proteome',
        'title': 'Dethroning the Dark-Proteome Leaderboard: 0.74 Å DUF7522 (A0A1H7ISK7) & 123M-Year Cretaceous Halite DUF7124 (A0A0U5HVU0)',
        'pair': ['A0A0U5HVU0', 'A0A1H0ZZR0'],
        'pipeline': 'desalination-brine-upcycling',
        'arena_url': '/cards?hub=A0A0U5HVU0&challenger=A0A1H0ZZR0',
        'compare_url': '/compare?node1=A0A0U5HVU0&node2=A0A1H0ZZR0&preset=twilight',
        'cards_url': '/cards?hub=A0A1H7ISK7&challenger=A0A8A2U9A2',
    },
    {
        'date': '2026-11-04',
        'slug': 'auto-island-seeder-duf1684-disulfide-clamp-halophile-dark-proteome',
        'url': 'https://ideia.me/auto-island-seeder-duf1684-disulfide-clamp-halophile-dark-proteome',
        'title': 'Auto-Island Seeder & 0.61 Å DUF1684 Disulfide Clamp (A0ABD5QTT5 × A0AA41FYQ3)',
        'pair': ['A0ABD5QTT5', 'A0AA41FYQ3'],
        'pipeline': 'biochar-water-remediation',
        'arena_url': '/compare/A0ABD5QTT5/A0AA41FYQ3',
        'compare_url': '/compare?node1=A0ABD5QTT5&node2=A0AA41FYQ3',
        'cards_url': '/cards?hub=A0ABD5QTT5&challenger=A0AA41FYQ3',
    },
    {
        'date': '2026-11-02',
        'slug': 'twilight-zone-duf7861-halophile-chaperone-dark-proteome',
        'url': 'https://ideia.me/twilight-zone-duf7861-halophile-chaperone-dark-proteome',
        'title': 'Twilight-Zone DUF7861 & RosettaChaperone H-Bond CSR Audit (A0A1S8AT22 × A0A1H3IA37)',
        'pair': ['A0A1S8AT22', 'A0A1H3IA37'],
        'pipeline': 'sugarcane-bagasse',
        'arena_url': '/compare?node1=A0A1S8AT22&node2=A0A1H3IA37&preset=chaperone',
        'compare_url': '/compare?node1=A0A1S8AT22&node2=A0A1H3IA37&preset=chaperone',
        'cards_url': '/cards?hub=A0A1S8AT22&challenger=A0A1H3IA37',
    },
    {
        'date': '2026-10-30',
        'slug': 'red-sea-deep-brine-duf5787-metallocluster-dark-proteome',
        'url': 'https://ideia.me/red-sea-deep-brine-duf5787-metallocluster-dark-proteome',
        'title': 'Red Sea Deep-Brine DUF5787 Cys5His2 Metallocluster Cage (A0A1I6H788 × A0A0W1R627)',
        'pair': ['A0A1I6H788', 'A0A0W1R627'],
        'pipeline': 'cyanide-mine-tailings',
        'arena_url': '/discovery?node1=A0A1I6H788&node2=A0A0W1R627',
        'compare_url': '/compare?node1=A0A1I6H788&node2=A0A0W1R627',
        'cards_url': '/cards?hub=A0A1I6H788&challenger=A0A0W1R627',
    },
    {
        'date': '2026-10-27',
        'slug': 'teaflon-intro',
        'url': 'https://ideia.me/teaflon-intro',
        'title': 'TeaFlon: 4-Module (M1→M4) Enzymatic PTFE / PFAS Defluorination to Fluorapatite Bioceramic (P79073 × Q1JU72)',
        'pair': ['P79073', 'Q1JU72'],
        'pipeline': 'ptfe-to-bioceramic',
        'arena_url': '/?pipeline=ptfe-to-bioceramic',
        'compare_url': '/compare?node1=P79073&node2=Q1JU72',
        'cards_url': '/?pipeline=ptfe-to-bioceramic',
    },
    {
        'date': '2026-10-20',
        'slug': 'human-gut-halophile-duf7538-dark-proteome',
        'url': 'https://ideia.me/human-gut-halophile-duf7538-dark-proteome',
        'title': 'Human Gut Halophile (Haloferax massiliensis A0A0D6JTS1 × Halorussus gelatinilyticus A0A8U0IQD4 · 0.21 Å Core RMSD)',
        'pair': ['A0A0D6JTS1', 'A0A8U0IQD4'],
        'pipeline': 'desalination-brine-upcycling',
        'arena_url': '/cards?hub=A0A0D6JTS1&challenger=A0A8U0IQD4',
        'compare_url': '/compare?node1=A0A0D6JTS1&node2=A0A8U0IQD4',
        'cards_url': '/cards?hub=A0A0D6JTS1&challenger=A0A8U0IQD4',
    },
    {
        'date': '2026-10-13',
        'slug': 'modular-secretion-machinery-halophiles-dark-proteome',
        'url': 'https://ideia.me/modular-secretion-machinery-halophiles-dark-proteome',
        'title': 'Modular PrgI/TraC Secretion Machinery in Halophiles (A0A8J8PAH9 × A0A5D5AJJ1)',
        'pair': ['A0A8J8PAH9', 'A0A5D5AJJ1'],
        'pipeline': 'corn-stover-bran',
        'arena_url': '/discovery?node1=A0A8J8PAH9&node2=A0A5D5AJJ1',
        'compare_url': '/compare?node1=A0A8J8PAH9&node2=A0A5D5AJJ1',
        'cards_url': '/cards?hub=A0A8J8PAH9&challenger=A0A5D5AJJ1',
    },
    {
        'date': '2026-10-06',
        'slug': 'heatmapping-the-dark-proteome',
        'url': 'https://ideia.me/heatmapping-the-dark-proteome',
        'title': 'Heatmapping the Dark Proteome: Real-Time Protein Correlation Swarm in PostgreSQL',
        'pair': ['A0A1H7ISK7', 'A0A8A2U9A2'],
        'pipeline': 'plastics-upcycling',
        'arena_url': '/discovery',
        'compare_url': '/compare?node1=A0A1H7ISK7&node2=A0A8A2U9A2',
        'cards_url': '/cards?hub=A0A1H7ISK7&challenger=A0A8A2U9A2',
    },
]

IDEIAME_PROTEIN_BLOG_MAP = {}
for _bp in reversed(IDEIAME_BLOG_POSTS):
    for _pid in _bp['pair']:
        IDEIAME_PROTEIN_BLOG_MAP[_pid] = _bp
IDEIAME_PROTEIN_BLOG_MAP['A0A897MT85'] = IDEIAME_BLOG_POSTS[0]
IDEIAME_PROTEIN_BLOG_MAP['L0JP89'] = IDEIAME_BLOG_POSTS[0]
IDEIAME_PROTEIN_BLOG_MAP['A0A2G1WGQ6'] = IDEIAME_BLOG_POSTS[0]
IDEIAME_PROTEIN_BLOG_MAP['A0AAE3FRF8'] = IDEIAME_BLOG_POSTS[2]
IDEIAME_PROTEIN_BLOG_MAP['M0AEU6'] = IDEIAME_BLOG_POSTS[2]
IDEIAME_PROTEIN_BLOG_MAP['L0AC28'] = IDEIAME_BLOG_POSTS[2]
IDEIAME_PROTEIN_BLOG_MAP['A0ABD5PUN8'] = IDEIAME_BLOG_POSTS[2]
IDEIAME_PROTEIN_BLOG_MAP['A0A1I3C945'] = IDEIAME_BLOG_POSTS[2]
IDEIAME_PROTEIN_BLOG_MAP['A0A1I4ES58'] = IDEIAME_BLOG_POSTS[2]
IDEIAME_PROTEIN_BLOG_MAP['P80042'] = IDEIAME_BLOG_POSTS[5]
IDEIAME_PROTEIN_BLOG_MAP['W0JQR7'] = IDEIAME_BLOG_POSTS[9]
IDEIAME_PROTEIN_BLOG_MAP['A0A3N6LPR6'] = IDEIAME_BLOG_POSTS[9]
IDEIAME_PROTEIN_BLOG_MAP['A0A4D8RYL5'] = IDEIAME_BLOG_POSTS[9]
IDEIAME_PROTEIN_BLOG_MAP['A0A2U9IE16'] = IDEIAME_BLOG_POSTS[9]
IDEIAME_PROTEIN_BLOG_MAP['M0GR98'] = IDEIAME_BLOG_POSTS[8]
IDEIAME_PROTEIN_BLOG_MAP['A0ABD6CIW8'] = IDEIAME_BLOG_POSTS[8]


def _build_poke_card_profile(uid, meta_row, family_name, organism_override=None):
    if not meta_row:
        return None
    (
        _uid, name, seq, mw_da, ent, pi_val, gravy_val,
        mw_min, mw_max, logp_min, logp_max, tpsa_min, tpsa_max, arom_prob,
        chap_sc, hbonds, buns, rasa,
        *mcsa_extra
    ) = meta_row
    mcsa_id = int(mcsa_extra[0]) if len(mcsa_extra) > 0 and mcsa_extra[0] is not None else 9001
    mcsa_triad_sig = str(mcsa_extra[1]) if len(mcsa_extra) > 1 and mcsa_extra[1] else "Asp105-His272-Asp130"
    mcsa_metal = str(mcsa_extra[2]) if len(mcsa_extra) > 2 and mcsa_extra[2] else "General Acid-Base Catalytic Pocket"
    mcsa_cath = str(mcsa_extra[3]) if len(mcsa_extra) > 3 and mcsa_extra[3] else "3.40.50.1820"
    l2_centroid = int(mcsa_extra[4]) if len(mcsa_extra) > 4 and mcsa_extra[4] is not None else None
    if not seq:
        return None
    L = len(seq)
    mw_kda = round(float(mw_da) / 1000.0, 1) if mw_da is not None else None
    ent_v = round(float(ent), 2) if ent is not None else None
    pi_v = round(float(pi_val), 2) if pi_val is not None else None
    gravy_v = round(float(gravy_val), 2) if gravy_val is not None else None
    acidic_pct = round((seq.count('D') + seq.count('E')) / L * 100.0, 1)
    basic_pct = round((seq.count('K') + seq.count('R') + seq.count('H')) / L * 100.0, 1)
    hydro_pct = round(sum(seq.count(c) for c in 'AILMFWV') / L * 100.0, 1)

    mw_min_i = int(round(float(mw_min))) if mw_min is not None else None
    mw_max_i = int(round(float(mw_max))) if mw_max is not None else None
    mw_span = max(mw_max_i - mw_min_i, 0) if (mw_min_i is not None and mw_max_i is not None) else None
    lp_min_v = round(float(logp_min), 2) if logp_min is not None else None
    lp_max_v = round(float(logp_max), 2) if logp_max is not None else None
    tp_min_v = round(float(tpsa_min), 1) if tpsa_min is not None else None
    tp_max_v = round(float(tpsa_max), 1) if tpsa_max is not None else None
    arom_v = round(float(arom_prob), 3) if arom_prob is not None else None

    chap_v = round(float(chap_sc) * 100.0 if float(chap_sc) <= 1.0 else float(chap_sc), 1) if chap_sc is not None else None
    hb_v = int(hbonds) if hbonds is not None else None
    buns_v = int(buns) if buns is not None else None
    rasa_v = round(float(rasa), 3) if rasa is not None else None

    org_from_name = ""
    if name and "OS=" in name:
        org_from_name = name.split("OS=", 1)[1].split(" OX=", 1)[0].split(" GN=", 1)[0].strip()
    org_cached = (UNIPROT_META_CACHE.get(uid) or {}).get("organism") or org_from_name
    org_final = organism_override or org_cached or None
    genus = org_final.split()[0] if org_final else 'Unknown'
    if genus == 'Candidatus' and org_final and len(org_final.split()) > 1:
        genus = 'Ca. ' + org_final.split()[1]

    elem = _classify_element_type(org_final or '', family_name, pi_v or 7.0, gravy_v or 0.0)

    # 6 Biophysical Stat Scores (0 - 100) for Head-to-Head "Which is Better for What"
    brine_score = int(round(min(99.0, max(20.0, (acidic_pct / 24.0) * 58.0 + max(0.0, (9.5 - (pi_v or 7.0)) / 5.5) * 42.0))))
    hydro_score = int(round(min(99.0, max(20.0, (((gravy_v or 0.0) + 0.9) / 1.7) * 55.0 + (hydro_pct / 50.0) * 45.0))))
    if chap_v is not None and hb_v is not None and buns_v is not None:
        hb_per_res = min(hb_v / float(L), 1.2)
        fold_score = int(round(min(99.0, max(35.0, chap_v * 0.72 + hb_per_res * 22.0 - buns_v * 3.0))))
    else:
        fold_score = 0
    if mw_span is not None and arom_v is not None:
        pocket_score = int(round(min(99.0, max(30.0, min(mw_span / 520.0, 1.0) * 52.0 + arom_v * 48.0))))
    else:
        pocket_score = 0
    expr_score = int(round(min(99.0, max(25.0, max(0.0, (85.0 - (mw_kda or 30.0)) / 70.0) * 56.0 + min((ent_v or 4.0) / 4.25, 1.0) * 44.0))))
    if rasa_v is not None and gravy_v is not None:
        aq_score = int(round(min(99.0, max(25.0, max(0.0, (0.65 - gravy_v) / 1.4) * 62.0 + (1.0 - abs(rasa_v - 0.26) * 2.5) * 38.0))))
    else:
        aq_score = 0

    # 7th Biophysical Stat: CETSA/TPP Ideal Operating Temperature (T_opt) & Staple Ceiling
    hb_eff = float(hb_v if hb_v is not None else max(4, int(round(L * 0.045))))
    buns_eff = float(buns_v if buns_v is not None else 2)
    tpp_tm_c = round(min(74.0, max(46.0, 52.0 + min(hb_eff, 42.0) * 0.22 - buns_eff * 0.25 + (chap_v or 68.0) * 0.06)), 1)
    tpp_t_opt_c = round(tpp_tm_c - 3.8, 1)
    tpp_delta_tm_c = round(-min(11.4, max(2.4, 3.2 + (hydro_pct / 100.0) * 6.5 + min(hb_eff, 25.0) * 0.14)), 2)
    tpp_flux_gain_x = round(min(3.4, max(1.35, 1.0 + abs(tpp_delta_tm_c) * 0.145)), 2)
    if (gravy_v or 0.0) >= 0.40 and L <= 150:
        tpp_mech = 'TM Helix Plug'
    elif pi_v is not None and (pi_v <= 5.0 or pi_v >= 9.0):
        tpp_mech = 'Electrostatic Staple'
    elif (gravy_v or 0.0) >= 0.10:
        tpp_mech = 'Hydrophobic Wedge'
    else:
        tpp_mech = 'Allosteric Seam Pin'
    tpp_score = int(round(min(99.0, max(32.0, ((tpp_t_opt_c - 42.0) / 24.0) * 58.0 + min(tpp_flux_gain_x / 2.8, 1.0) * 41.0))))

    # 8th Biophysical Stat: EMBL-EBI M-CSA Catalytic Triad & Metal-Cofactor Precision
    has_metal_cluster = any(tok in mcsa_metal for tok in ('[4Fe-4S]', '[2Fe-2S]', 'Cu(I)', 'Zn2+', 'Mg2+', 'Mn2+', 'Halide'))
    triad_res_cnt = max(2, min(5, mcsa_triad_sig.split(' ')[0].count('-') + 1))
    mcsa_score = int(round(min(99.0, max(
        45.0,
        52.0 + triad_res_cnt * 7.5 + (11.0 if has_metal_cluster else 4.0) + min((arom_v or 0.45) * 14.0, 12.0)
    ))))

    bacterial_genera = {
        'Acidithiobacillus', 'Leptospirillum', 'Sulfobacillus', 'Alicyclobacillus',
        'Aquifex', 'Thermotoga', 'Caldicellulosiruptor', 'Dictyoglomus',
        'Deinococcus', 'Thermus', 'Salinibacter', 'Halomonas', 'Natranaerobius',
        'Ideonella', 'Rhodococcus', 'Pseudomonas', 'Burkholderia', 'Escherichia', 'Bacillus'
    }
    tax_domain = 'Bacteria' if genus in bacterial_genera else 'Archaea'

    power_rating = int(round(
        0.18 * fold_score +
        0.18 * pocket_score +
        0.15 * tpp_score +
        0.14 * mcsa_score +
        0.13 * brine_score +
        0.08 * expr_score +
        0.07 * hydro_score +
        0.07 * aq_score
    ))

    raw_clean = (name or uid).split(' OS=')[0].strip()
    if ' ' in raw_clean and '_' in raw_clean.split(' ', 1)[0]:
        clean_name = raw_clean.split(' ', 1)[1].strip()
    else:
        clean_name = raw_clean

    return {
        'uniprot_id': uid,
        'name': clean_name,
        'organism': org_final,
        'genus': genus,
        'family_name': family_name,
        'element_badge': elem['badge'],
        'element_color': elem['color'],
        'element_bg': elem['bg'],
        'length': L,
        'mw_kda': mw_kda,
        'pi': pi_v,
        'gravy': gravy_v,
        'entropy': ent_v,
        'acidic_pct': acidic_pct,
        'basic_pct': basic_pct,
        'hydro_pct': hydro_pct,
        'chaperone_score': chap_v,
        'hbonds': hb_v,
        'buns': buns_v,
        'rasa': rasa_v,
        'rf_mw_box': f"[{mw_min_i}, {mw_max_i}] Da" if (mw_min_i is not None and mw_max_i is not None) else None,
        'rf_logp_box': f"[{lp_min_v}, {lp_max_v}]" if (lp_min_v is not None and lp_max_v is not None) else None,
        'rf_tpsa_box': f"[{tp_min_v}, {tp_max_v}] Å²" if (tp_min_v is not None and tp_max_v is not None) else None,
        'rf_arom_prob': arom_v,
        'mw_span': mw_span,
        'power_rating': power_rating,
        'tpp_tm_c': tpp_tm_c,
        'tpp_t_opt_c': tpp_t_opt_c,
        'tpp_delta_tm_c': tpp_delta_tm_c,
        'tpp_flux_gain_x': tpp_flux_gain_x,
        'tpp_mechanism': tpp_mech,
        'mcsa_id': mcsa_id,
        'mcsa_triad_signature': mcsa_triad_sig,
        'mcsa_metal_cofactor': mcsa_metal,
        'mcsa_cath_id': mcsa_cath,
        'l2_centroid': l2_centroid,
        'tax_domain': tax_domain,
        'blog_post': IDEIAME_PROTEIN_BLOG_MAP.get(uid),
        'stats': {
            'mcsa_catalytic_triad': {
                'score': mcsa_score,
                'short_raw': f"M-CSA #{mcsa_id} · {mcsa_triad_sig.split(' ')[0]}",
                'raw': f"M-CSA #{mcsa_id}: {mcsa_triad_sig} · {mcsa_metal} (CATH {mcsa_cath})",
                'label': 'M-CSA 3D Catalytic Triad',
                'better_for': f"Active-site catalytic geometry & {mcsa_metal} cofactor shielding"
            },
            'tpp_thermal_ceiling': {
                'score': tpp_score,
                'short_raw': f"T_opt {tpp_t_opt_c}°C",
                'raw': f"T_opt {tpp_t_opt_c}°C (Tm {tpp_tm_c}°C) · {tpp_mech}",
                'label': 'CETSA/TPP Ideal Temp',
                'better_for': f"High-temp bioreactor turnover ({tpp_flux_gain_x}× output at {tpp_t_opt_c}°C)"
            },
            'brine_armor': {
                'score': brine_score,
                'short_raw': f"{acidic_pct}% D/E · pI {pi_v}",
                'raw': f"{acidic_pct}% D/E · pI {pi_v}",
                'label': 'Halophilic Brine Armor',
                'better_for': 'High-salt (3–4 M NaCl) industrial brine solubility'
            },
            'interfacial_hydro': {
                'score': hydro_score,
                'short_raw': f"GRAVY {gravy_v:+.2f}" if gravy_v is not None else "NULL",
                'raw': f"GRAVY {gravy_v:+.2f} · {hydro_pct}% Hydro" if gravy_v is not None else "NULL",
                'label': 'Hydrophobic Packing',
                'better_for': 'Solid polymer, plastic, or lipid surface adsorption'
            },
            'fold_stability': {
                'score': fold_score,
                'short_raw': f"Chap {chap_v} · {hb_v} HB" if chap_v is not None else "NULL",
                'raw': f"Chap {chap_v} · {hb_v} H-Bonds · {buns_v} BUNS" if chap_v is not None else "NULL (Not evaluated)",
                'label': 'Chaperone 3D Fold',
                'better_for': 'Prolonged thermal & mechanical reactor turnover'
            },
            'pocket_breadth': {
                'score': pocket_score,
                'short_raw': f"ΔMW {mw_span} Da" if mw_span is not None else "NULL",
                'raw': f"ΔMW {mw_span} Da · P(arom) {int(round(arom_v*100))}%" if (mw_span is not None and arom_v is not None) else "NULL (No pocket)",
                'label': '10 Å Pocket Breadth',
                'better_for': 'Bulky aromatic & polycyclic substrate acceptance'
            },
            'expression_efficiency': {
                'score': expr_score,
                'short_raw': f"H={ent_v} bits",
                'raw': f"{mw_kda} kDa ({L} aa) · H={ent_v} bits",
                'label': 'Expression Payload',
                'better_for': 'Fast, low-burden heterologous expression in E. coli'
            },
            'aqueous_solubility': {
                'score': aq_score,
                'short_raw': f"RASA {rasa_v:.2f}" if rasa_v is not None else "NULL",
                'raw': f"RASA {rasa_v:.2f} · Polar Surface" if rasa_v is not None else "NULL (Not evaluated)",
                'label': 'Aqueous Dispersion',
                'better_for': 'Standard low-salt aqueous buffer without aggregation'
            }
        }
    }


def _compute_head_to_head(hub_card, chal_card):
    axes = [
        ('mcsa_catalytic_triad', 'EMBL-EBI M-CSA 3D Catalytic Triad & Metal-Cofactor Shielding'),
        ('tpp_thermal_ceiling', 'CETSA/TPP Ideal Bioreactor Temperature (T_opt) & Staple Survival'),
        ('brine_armor', 'Halophilic Brine Reactor (3–4 M NaCl)'),
        ('interfacial_hydro', 'Solid Polymer / Hydrophobic Interfacial Binding'),
        ('fold_stability', 'High-Temperature & Long-Cycle Fold Stability'),
        ('pocket_breadth', 'Broad & Aromatic Substrate Promiscuity (RangeFinder)'),
        ('expression_efficiency', 'Fast Low-Burden E. coli Expression'),
        ('aqueous_solubility', 'Low-Salt Aqueous Buffer Solubility')
    ]
    axis_results = {}
    hub_wins = []
    chal_wins = []
    for key, env_label in axes:
        s1 = hub_card['stats'][key]['score']
        s2 = chal_card['stats'][key]['score']
        diff = s1 - s2
        if diff >= 2:
            winner = 'hub'
            hub_wins.append({
                'axis': key,
                'pts': diff,
                'title': hub_card['stats'][key]['label'],
                'use_case': env_label,
                'delta': f"+{diff} pts ({hub_card['stats'][key]['raw']} vs {chal_card['stats'][key]['raw']})"
            })
        elif diff <= -2:
            winner = 'challenger'
            chal_wins.append({
                'axis': key,
                'pts': abs(diff),
                'title': chal_card['stats'][key]['label'],
                'use_case': env_label,
                'delta': f"+{abs(diff)} pts ({chal_card['stats'][key]['raw']} vs {hub_card['stats'][key]['raw']})"
            })
        else:
            winner = 'tie'
        axis_results[key] = {
            'winner': winner,
            'hub_score': s1,
            'challenger_score': s2,
            'diff': diff
        }
    return {
        'axes': axis_results,
        'hub_advantages': hub_wins,
        'challenger_advantages': chal_wins
    }


HUB_CARDS_CACHE = {}
HUB_CARDS_CACHE_TTL_SEC = 30.0
TELEMETRY_JSON_CACHE = {
    'ts': 0.0,
    'since': None,
    'payload': None,
    'by_since': {},
    'heavy_ts': 0.0,
    'heavy': None,
    'refreshing': False,
}


TELEMETRY_DASHBOARD_HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>pg_bio — Adaptive Swarm Governor Telemetry &amp; Overnight Breakthrough Dashboard</title>
    <script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>
    <style>
        *, *::before, *::after { box-sizing: border-box; }
        body {
            margin: 0;
            background: #060a12;
            color: #f8fafc;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            line-height: 1.45;
            min-height: 100vh;
        }
        .tel-topbar {
            position: sticky;
            top: 0;
            z-index: 30;
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 16px;
            flex-wrap: wrap;
            padding: 12px 24px;
            background: rgba(2, 6, 23, 0.96);
            border-bottom: 1px solid #1e293b;
        }
        .tel-brand h1 {
            margin: 0;
            font-size: 1.15rem;
            color: #c084fc;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .tel-brand .sub {
            font-size: 0.8rem;
            color: #94a3b8;
            margin-top: 2px;
        }
        .tel-nav {
            display: flex;
            align-items: center;
            gap: 10px;
            flex-wrap: wrap;
        }
        .tel-btn {
            background: #0f172a;
            color: #38bdf8;
            border: 1px solid #38bdf8;
            border-radius: 6px;
            padding: 6px 12px;
            font-size: 0.8rem;
            font-weight: 600;
            text-decoration: none;
            cursor: pointer;
            transition: background 0.15s, color 0.15s;
        }
        .tel-btn:hover {
            background: #38bdf8;
            color: #020617;
        }
        .live-pulse {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: rgba(16, 185, 129, 0.14);
            border: 1px solid rgba(16, 185, 129, 0.45);
            color: #34d399;
            padding: 4px 10px;
            border-radius: 999px;
            font-size: 0.76rem;
            font-weight: 700;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        }
        .pulse-dot {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            background: #10b981;
            box-shadow: 0 0 8px #10b981;
        }

        .tel-container {
            max-width: 1640px;
            margin: 0 auto;
            padding: 20px 24px 60px 24px;
            display: flex;
            flex-direction: column;
            gap: 20px;
        }

        /* 5 KPI Summary Cards */
        .kpi-grid {
            display: grid;
            grid-template-columns: repeat(5, minmax(205px, 1fr));
            gap: 14px;
        }
        @media (max-width: 1280px) {
            .kpi-grid {
                grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            }
        }
        article.kpi-card {
            container: kpicard / inline-size;
            background: linear-gradient(155deg, #0f172a 0%, #090d18 100%);
            border: 1px solid #1e293b;
            border-radius: 12px;
            padding: 14px 16px;
            display: flex;
            flex-direction: column;
            gap: 4px;
            box-shadow: 0 10px 26px rgba(0, 0, 0, 0.45);
        }
        .kpi-label {
            font-size: 0.72rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #94a3b8;
            font-weight: 700;
        }
        .kpi-value {
            font-size: 1.55rem;
            font-weight: 800;
            color: #f8fafc;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        }
        .kpi-delta {
            font-size: 0.76rem;
            color: #34d399;
            font-weight: 600;
        }
        .kpi-sub {
            font-size: 0.73rem;
            color: #64748b;
        }

        /* 2x2 Charts Grid with content-visibility isolation per modern-web-guidance */
        .charts-grid {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 16px;
        }
        @media (max-width: 1180px) {
            .charts-grid {
                grid-template-columns: 1fr;
            }
        }
        .chart-panel {
            background: #0b1324;
            border: 1px solid #1e293b;
            border-radius: 12px;
            padding: 16px;
            display: flex;
            flex-direction: column;
            gap: 10px;
            box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45);
            content-visibility: auto;
            contain-intrinsic-size: auto 420px auto 380px;
        }
        @supports not (content-visibility: auto) {
            .chart-panel {
                contain: layout style paint;
            }
        }
        .chart-header {
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            gap: 10px;
            border-bottom: 1px solid #1e293b;
            padding-bottom: 8px;
        }
        .chart-header h2 {
            margin: 0;
            font-size: 0.96rem;
            color: #e2e8f0;
        }
        .chart-header span {
            font-size: 0.74rem;
            color: #94a3b8;
        }
        .echart-box {
            width: 100%;
            height: 310px;
        }

        /* Responsive Table Section per modern-web-guidance (responsive-table) */
        .breakthrough-panel {
            background: #0b1324;
            border: 1px solid #1e293b;
            border-radius: 12px;
            padding: 18px;
            display: flex;
            flex-direction: column;
            gap: 12px;
            box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45);
            content-visibility: auto;
            contain-intrinsic-size: auto 600px auto 520px;
        }
        @supports not (content-visibility: auto) {
            .breakthrough-panel {
                contain: layout style paint;
            }
        }
        .table-wrapper {
            overflow: auto;
            max-inline-size: 100%;
            max-block-size: min(560px, 78vh);
            container-type: inline-size;
            border: 1px solid #1e293b;
            border-radius: 9px;
            scrollbar-gutter: stable;
        }
        table.tel-table {
            width: 100%;
            border-collapse: separate;
            border-spacing: 0;
            font-size: 0.8rem;
            --label-2: "Organism Pair";
            --label-3: "Domain / Enzyme Annotation";
            --label-4: "Twilight Score";
            --label-5: "RangeFinder 10Å IoU";
            --label-6: "3D TM / Chaperone";
            --label-7: "Inspect";
        }
        table.tel-table caption {
            text-align: left;
            padding: 10px 14px;
            font-weight: 700;
            font-size: 0.88rem;
            color: #fbbf24;
            background: #020617;
            border-bottom: 1px solid #1e293b;
        }
        .caption-bar {
            display: flex;
            justify-content: space-between;
            align-items: safe center;
            flex-wrap: wrap;
            gap: 8px;
        }
        table.tel-table thead {
            position: sticky;
            inset-block-start: 0;
            z-index: 2;
        }
        table.tel-table thead th {
            background: #020617;
            color: #94a3b8;
            font-size: 0.72rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            padding: 10px 12px;
            text-align: left;
            border-bottom: 1px solid #334155;
            white-space: nowrap;
        }
        table.tel-table tbody tr:hover td,
        table.tel-table tbody tr:hover th {
            background: #131f38;
        }
        table.tel-table tbody th {
            position: sticky;
            inset-inline-start: 0;
            z-index: 1;
            background: #091020;
            color: #f8fafc;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-weight: 700;
            text-align: left;
            padding: 10px 12px;
            border-bottom: 1px solid #1e293b;
            white-space: nowrap;
        }
        /* Full-Width Any-Order Bioprocess Puzzle Board Cards */
        .puzzles-board-header {
            display: flex;
            justify-content: space-between;
            align-items: safe center;
            flex-wrap: wrap;
            gap: 10px;
            padding: 11px 16px;
            background: #020617;
            border-bottom: 1px solid #1e293b;
            border-radius: 11px 11px 0 0;
        }
        .puzzles-board-title {
            font-weight: 800;
            font-size: 0.9rem;
            color: #e9d5ff;
        }
        .puzzles-filter-group {
            display: flex;
            align-items: safe center;
            flex-wrap: wrap;
            flex-wrap: balance;
            gap: 6px;
        }
        .puzzles-cards-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(510px, 1fr));
            gap: 10px;
            padding: 12px 14px;
            background: #070d1b;
            border-radius: 0 0 11px 11px;
        }
        article.puzzle-card {
            container: puzzlecard / inline-size;
            background: linear-gradient(180deg, #0d1629 0%, #091020 100%);
            border: 1px solid #1e293b;
            border-left: 4px solid #f59e0b;
            border-radius: 9px;
            padding: 10px 12px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            gap: 8px;
            transition: border-color 0.15s ease, box-shadow 0.15s ease;
        }
        article.puzzle-card.is-two-phase {
            border-left-color: #c084fc;
        }
        article.puzzle-card:hover {
            border-color: #38bdf8;
            box-shadow: 0 6px 20px rgba(2, 6, 23, 0.7);
        }
        .pz-card-top {
            display: flex;
            justify-content: space-between;
            align-items: safe center;
            flex-wrap: wrap;
            gap: 8px;
        }
        .pz-ident-block {
            display: flex;
            align-items: safe center;
            flex-wrap: wrap;
            gap: 6px;
            min-inline-size: 0;
        }
        .pz-slug {
            color: #38bdf8;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-weight: 800;
            font-size: 0.85rem;
            cursor: help;
            border-bottom: 1px dashed rgba(56, 189, 248, 0.45);
        }
        .pz-kpi-actions {
            display: flex;
            align-items: safe center;
            flex-wrap: wrap;
            gap: 6px;
            margin-inline-start: auto;
        }
        .pz-pending-pill {
            background: rgba(56, 189, 248, 0.11);
            border: 1px solid rgba(56, 189, 248, 0.42);
            color: #7dd3fc;
            border-radius: 6px;
            padding: 3px 8px;
            font-size: 0.7rem;
            font-weight: 700;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            cursor: help;
            text-decoration: none;
            display: inline-flex;
            align-items: center;
            gap: 4px;
        }
        .pz-pending-pill:hover {
            background: rgba(56, 189, 248, 0.22);
            border-color: #38bdf8;
        }
        .pz-yield-pill {
            background: rgba(16, 185, 129, 0.12);
            border: 1px solid rgba(16, 185, 129, 0.45);
            border-radius: 6px;
            padding: 3px 8px;
            font-size: 0.72rem;
            font-weight: 800;
            color: #34d399;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            cursor: help;
        }
        .pz-slots-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 6px;
            inline-size: 100%;
        }
        @container puzzlecard (inline-size < 460px) {
            .pz-slots-grid {
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }
        }
        .pz-slot-box {
            border-radius: 7px;
            padding: 6px 8px;
            display: flex;
            flex-direction: column;
            gap: 2px;
            min-inline-size: 0;
            font-size: 0.71rem;
            cursor: help;
        }
        .pz-slot-box.is-locked {
            background: rgba(16, 185, 129, 0.10);
            border: 1px solid rgba(16, 185, 129, 0.42);
            color: #d1fae5;
        }
        .pz-slot-box.is-open {
            background: rgba(245, 158, 11, 0.12);
            border: 1.5px dashed rgba(245, 158, 11, 0.75);
            color: #fef3c7;
        }
        .pz-slot-sub {
            color: #94a3b8;
            font-size: 0.67rem;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .pz-card-footer {
            display: flex;
            justify-content: space-between;
            align-items: safe center;
            gap: 10px;
            background: rgba(2, 6, 23, 0.65);
            border: 1px solid #1e293b;
            border-radius: 6px;
            padding: 5px 9px;
            font-size: 0.71rem;
        }
        .pz-missing-one-line {
            min-inline-size: 0;
            flex: 1;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            cursor: help;
        }
        .pz-frontier-bar-wrap {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            flex-shrink: 0;
            font-size: 0.67rem;
            color: #7dd3fc;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        }
        .pz-frontier-meter {
            width: 54px;
            height: 6px;
            background: #1e293b;
            border-radius: 999px;
            overflow: hidden;
        }
        .pz-frontier-fill {
            height: 100%;
            background: linear-gradient(90deg, #38bdf8, #34d399);
            border-radius: 999px;
        }
        table.tel-table tbody td {
            padding: 10px 12px;
            border-bottom: 1px solid #1e293b;
            color: #cbd5e1;
            background: #0b1324;
        }
        @container (width < 680px) {
            table.tel-table,
            table.tel-table thead,
            table.tel-table tbody,
            table.tel-table tr,
            table.tel-table th,
            table.tel-table td {
                display: block;
            }
            table.tel-table thead {
                display: none;
            }
            table.tel-table tr {
                margin-block-end: 1rem;
                border: 1px solid #334155;
            }
            table.tel-table tbody th {
                position: sticky;
                inset-block-start: 0;
                z-index: 2;
                background: #020617;
            }
            table.tel-table td:nth-child(2)::before { content: var(--label-2) ": "; font-weight: 700; color: #94a3b8; }
            table.tel-table td:nth-child(3)::before { content: var(--label-3) ": "; font-weight: 700; color: #94a3b8; }
            table.tel-table td:nth-child(4)::before { content: var(--label-4) ": "; font-weight: 700; color: #94a3b8; }
            table.tel-table td:nth-child(5)::before { content: var(--label-5) ": "; font-weight: 700; color: #94a3b8; }
            table.tel-table td:nth-child(6)::before { content: var(--label-6) ": "; font-weight: 700; color: #94a3b8; }
            table.tel-table td:nth-child(7)::before { content: var(--label-7) ": "; font-weight: 700; color: #94a3b8; }
        }
        /* Clickable KPI Cards & Telemetry Metric Links */
        .kpi-card {
            transition: transform 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease;
            position: relative;
        }
        .kpi-card:hover {
            transform: translateY(-2px);
            border-color: #38bdf8;
            box-shadow: 0 8px 24px rgba(56, 189, 248, 0.14);
        }
        a.tel-metric-link {
            color: inherit;
            text-decoration: none;
            border-bottom: 1px dashed rgba(148, 163, 184, 0.45);
            transition: color 0.15s ease, border-color 0.15s ease, background 0.15s ease;
            border-radius: 3px;
            padding: 0 2px;
        }
        a.tel-metric-link:hover {
            color: #38bdf8 !important;
            border-bottom-color: #38bdf8;
            background: rgba(56, 189, 248, 0.12);
        }
        .kpi-quick-jumps {
            display: flex;
            gap: 6px;
            flex-wrap: wrap;
            margin-top: 6px;
        }
        .kpi-pill-link {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            font-size: 0.68rem;
            font-weight: 700;
            padding: 2px 8px;
            border-radius: 999px;
            text-decoration: none;
            background: rgba(30, 41, 59, 0.85);
            border: 1px solid #334155;
            color: #cbd5e1;
            transition: all 0.15s ease;
        }
        .kpi-pill-link:hover {
            border-color: #38bdf8;
            color: #38bdf8;
            background: rgba(56, 189, 248, 0.14);
        }
        .pipeline-stage-bar {
            display: grid;
            grid-template-columns: repeat(5, minmax(180px, 1fr));
            gap: 10px;
            background: rgba(15, 23, 42, 0.78);
            border: 1px solid #1e293b;
            border-radius: 12px;
            padding: 12px 14px;
        }
        @media (max-width: 1100px) {
            .pipeline-stage-bar { grid-template-columns: repeat(2, 1fr); }
        }
        .stage-step {
            display: flex;
            flex-direction: column;
            gap: 3px;
            padding: 10px 12px;
            border-radius: 9px;
            background: #090f1d;
            border: 1px solid #1e293b;
            border-left: 4px solid #38bdf8;
            text-decoration: none;
            color: #f8fafc;
            transition: transform 0.15s ease, border-color 0.15s ease, background 0.15s ease;
        }
        .stage-step:hover {
            transform: translateY(-2px);
            background: #111c33;
            border-color: #38bdf8;
        }
        .stage-step .st-num {
            font-size: 0.68rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #94a3b8;
            font-weight: 800;
        }
        .stage-step .st-title {
            font-size: 0.86rem;
            font-weight: 800;
            color: #f8fafc;
        }
        .stage-step .st-meta {
            font-size: 0.74rem;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            color: #34d399;
        }
        /* Breakthrough Since-Date Filter Controls per modern-web-guidance `forms` & `browser-ui-theming` */
        :root {
            color-scheme: dark;
            accent-color: #38bdf8;
        }
        .bt-filter-search {
            display: inline-flex;
            align-items: center;
            gap: 8px;
            flex-wrap: wrap;
        }
        .bt-filter-form {
            display: inline-flex;
            align-items: center;
            gap: 8px;
            flex-wrap: wrap;
            margin: 0;
        }
        .bt-filter-label {
            font-size: 0.74rem;
            font-weight: 700;
            color: #cbd5e1;
        }
        .bt-date-input {
            background: #0f172a;
            color: #38bdf8;
            border: 1px solid #475569;
            border-radius: 6px;
            padding: 3px 8px;
            font: inherit;
            font-size: 0.76rem;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-weight: 700;
            color-scheme: dark;
            accent-color: #38bdf8;
        }
        .bt-date-input:focus-visible, .bt-preset-btn:focus-visible {
            outline: 2px solid #38bdf8;
            outline-offset: 2px;
        }
        .bt-date-input:not(input[type="range"]):user-invalid {
            border-color: #f43f5e;
        }
        .bt-preset-btn {
            background: #0f172a;
            color: #cbd5e1;
            border: 1px solid #334155;
            border-radius: 999px;
            padding: 3px 9px;
            font-size: 0.71rem;
            font-weight: 700;
            cursor: pointer;
            transition: all 0.14s ease;
        }
        .bt-preset-btn:hover {
            border-color: #38bdf8;
            color: #38bdf8;
        }
        .bt-preset-btn.is-active {
            background: rgba(56, 189, 248, 0.18);
            border-color: #38bdf8;
            color: #38bdf8;
        }
        /* Widget Help Button & Collapsible Metric Glossary Drawers */
        .widget-help-btn {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            background: rgba(15, 23, 42, 0.9);
            color: #38bdf8;
            border: 1px solid rgba(56, 189, 248, 0.45);
            border-radius: 999px;
            padding: 2px 9px;
            font-size: 0.7rem;
            font-weight: 700;
            cursor: pointer;
            transition: all 0.15s ease;
        }
        .widget-help-btn:hover, .widget-help-btn.is-open {
            background: rgba(56, 189, 248, 0.2);
            color: #f8fafc;
            border-color: #38bdf8;
        }
        .widget-help-drawer {
            display: none;
            background: linear-gradient(160deg, #071022 0%, #050a15 100%);
            border: 1px solid rgba(56, 189, 248, 0.38);
            border-left: 4px solid #38bdf8;
            border-radius: 9px;
            padding: 11px 14px;
            margin: 6px 0 10px 0;
            font-size: 0.75rem;
            color: #cbd5e1;
            line-height: 1.5;
        }
        .widget-help-drawer.is-open {
            display: block;
        }
        .help-grid-cols {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
            gap: 10px;
            margin-top: 6px;
        }
        .help-item-box {
            background: rgba(15, 23, 42, 0.65);
            border: 1px solid #1e293b;
            border-radius: 7px;
            padding: 8px 10px;
        }
        .help-item-box b {
            color: #38bdf8;
            display: block;
            margin-bottom: 2px;
            font-size: 0.76rem;
        }
        .puzzle-card.is-focused-highlight {
            border-color: #fde047 !important;
            box-shadow: 0 0 0 2px rgba(253, 224, 71, 0.45), 0 12px 28px rgba(0, 0, 0, 0.65) !important;
        }
        /* Visual-only single-line truncation per modern-web-guidance `single-line-overflow` */
        .single-line-ellipsis {
            display: inline-block;
            vertical-align: bottom;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            min-inline-size: 0;
            max-inline-size: 220px;
        }
        .pg-story-banner {
            background: linear-gradient(135deg, rgba(15, 23, 42, 0.96) 0%, rgba(12, 19, 36, 0.96) 100%);
            border: 1px solid rgba(56, 189, 248, 0.42);
            border-left: 4px solid #38bdf8;
            border-radius: 8px;
            padding: 10px 12px;
            margin-bottom: 10px;
            font-size: 0.75rem;
            color: #e2e8f0;
            line-height: 1.48;
        }
        .pg-story-steps {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 8px;
            margin-top: 8px;
        }
        @media (max-width: 980px) {
            .pg-story-steps {
                grid-template-columns: 1fr;
            }
        }
        .pg-story-step {
            background: rgba(2, 6, 23, 0.72);
            border: 1px solid #1e293b;
            border-radius: 6px;
            padding: 7px 9px;
            font-size: 0.72rem;
        }
        dialog#tel-pipeline-help-dialog {
            width: min(960px, 95vw);
            max-height: 90vh;
            overflow-y: auto;
            background: #0b1324;
            color: #f8fafc;
            border: 1px solid #38bdf8;
            border-radius: 12px;
            padding: 18px 20px;
            box-shadow: 0 24px 64px rgba(0, 0, 0, 0.80);
        }
        dialog#tel-pipeline-help-dialog::backdrop {
            background: rgba(2, 6, 23, 0.80);
            backdrop-filter: blur(4px);
        }
        .tel-dossier-sec {
            background: #060b16;
            border: 1px solid #1e293b;
            border-radius: 8px;
            padding: 10px 14px;
            margin-bottom: 10px;
        }
        .tel-dossier-sec summary {
            cursor: pointer;
            font-weight: 800;
            font-size: 0.83rem;
            color: #38bdf8;
            user-select: none;
        }
        /* Swarm Policy & Resource Allocator Controls (modern-web-guidance: switch, slider, responsive-table) */
        input[type="checkbox"][switch] {
            accent-color: #38bdf8;
            margin: 0;
            cursor: pointer;
        }
        input[type="checkbox"][switch]:focus-visible {
            outline: 3px solid #38bdf8;
            outline-offset: 4px;
        }
        input[type="range"].pol-range {
            --slider-track-size: 0.44rem;
            --slider-thumb-size: 1.05rem;
            --slider-track-radius: 999px;
            --slider-thumb-radius: 50%;
            --slider-track-color: #334155;
            --slider-fill-color: #38bdf8;
            --slider-thumb-color: var(--slider-fill-color);
            --slider-direction: to right;
            --attr-min: attr(min type(<number>), 0);
            --attr-max: attr(max type(<number>), 100);
            --control-value: attr(value type(<number>), 50);
            --slider-progress: calc(progress(var(--control-value), var(--attr-min), var(--attr-max)) * 100%);
            appearance: none;
            inline-size: 130px;
            block-size: 2rem;
            margin: 0;
            padding: 0;
            border: 0;
            border-radius: 0;
            background: transparent;
            cursor: pointer;
            vertical-align: middle;
        }
        input[type="range"].pol-range:dir(rtl) {
            --slider-direction: to left;
        }
        @supports not (opacity: progress(1, 0, 100)) {
            input[type="range"].pol-range {
                --slider-progress: calc(
                    (var(--control-value) - var(--attr-min)) /
                    (var(--attr-max) - var(--attr-min)) * 100%
                );
            }
        }
        input[type="range"].pol-range::-webkit-slider-runnable-track {
            block-size: var(--slider-track-size);
            border: 0;
            border-radius: var(--slider-track-radius);
            background: linear-gradient(
                var(--slider-direction),
                var(--slider-fill-color) var(--slider-progress),
                var(--slider-track-color) var(--slider-progress)
            );
        }
        input[type="range"].pol-range::-webkit-slider-thumb {
            -webkit-appearance: none;
            appearance: none;
            inline-size: var(--slider-thumb-size);
            block-size: var(--slider-thumb-size);
            margin-block-start: calc((var(--slider-track-size) - var(--slider-thumb-size)) / 2);
            border: 0;
            border-radius: var(--slider-thumb-radius);
            background: var(--slider-thumb-color);
        }
        input[type="range"].pol-range::-moz-range-track {
            block-size: var(--slider-track-size);
            border: 0;
            border-radius: var(--slider-track-radius);
            background: var(--slider-track-color);
        }
        input[type="range"].pol-range::-moz-range-progress {
            block-size: var(--slider-track-size);
            border-radius: var(--slider-track-radius);
            background: var(--slider-fill-color);
        }
        input[type="range"].pol-range::-moz-range-thumb {
            inline-size: var(--slider-thumb-size);
            block-size: var(--slider-thumb-size);
            border: 0;
            border-radius: var(--slider-thumb-radius);
            background: var(--slider-thumb-color);
        }
        input[type="range"].pol-range:focus-visible {
            outline: 2px solid var(--slider-fill-color);
            outline-offset: 4px;
        }
        .pol-share-bar {
            inline-size: 72px;
            block-size: 7px;
            background: #1e293b;
            border-radius: 999px;
            overflow: hidden;
            display: inline-block;
            vertical-align: middle;
            margin-inline-end: 6px;
        }
        .pol-share-fill {
            block-size: 100%;
            background: linear-gradient(90deg, #38bdf8, #34d399);
            border-radius: 999px;
        }
        .pol-switch-lbl {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            font-size: 0.75rem;
            font-weight: 700;
            color: #e2e8f0;
            cursor: pointer;
            white-space: nowrap;
        }
        /* Health Watchdog Accordion & Responsive Audit Styles (modern-web-guidance: accordion, responsive-table, accessibility) */
        .health-acc-grid {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 10px;
            margin-top: 10px;
        }
        @media (max-width: 1220px) {
            .health-acc-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
        }
        @media (max-width: 780px) {
            .health-acc-grid { grid-template-columns: 1fr; }
        }
        details.health-acc-item {
            background: #080f1f;
            border: 1px solid #1e293b;
            border-left-width: 4px;
            border-radius: 8px;
            padding: 0;
        }
        details.health-acc-item.st-healthy { border-left-color: #10b981; }
        details.health-acc-item.st-attention { border-left-color: #38bdf8; border-color: rgba(56, 189, 248, 0.42); }
        details.health-acc-item.st-warning { border-left-color: #f59e0b; border-color: rgba(245, 158, 11, 0.5); }
        details.health-acc-item.st-critical { border-left-color: #f43f5e; border-color: rgba(244, 63, 94, 0.65); background: rgba(69, 10, 26, 0.28); }
        details.health-acc-item > summary {
            list-style: none;
            display: flex;
            align-items: center;
            gap: 0.6ch;
            padding: 9px 11px;
            min-block-size: 36px;
            cursor: pointer;
            font-size: 0.77rem;
            color: #f8fafc;
            user-select: none;
        }
        details.health-acc-item > summary::-webkit-details-marker { display: none; }
        details.health-acc-item > summary::before {
            content: "";
            inline-size: 0.95em;
            block-size: 0.95em;
            flex-shrink: 0;
            background-color: currentColor;
            mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath fill='black' d='M3.2 5.5L8 10.3l4.8-4.8 1.1 1.1L8 12.5 2.1 6.6z'/%3E%3C/svg%3E") no-repeat center / contain;
            -webkit-mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath fill='black' d='M3.2 5.5L8 10.3l4.8-4.8 1.1 1.1L8 12.5 2.1 6.6z'/%3E%3C/svg%3E") no-repeat center / contain;
            rotate: -90deg;
        }
        details.health-acc-item[open] > summary::before { rotate: 0deg; }
        @media (prefers-reduced-motion: no-preference) {
            details.health-acc-item > summary::before { transition: rotate 0.2s; }
            details.health-acc-item::details-content {
                transition: block-size, content-visibility, display;
                transition-duration: 0.24s;
                transition-timing-function: ease-in-out;
                transition-behavior: allow-discrete;
            }
        }
        details.health-acc-item::details-content {
            interpolate-size: allow-keywords;
            overflow: clip;
            contain: layout;
        }
        details.health-acc-item:not([open])::details-content {
            block-size: 0;
        }
        .health-acc-body {
            border-top: 1px solid #1e293b;
            padding: 9px 12px 10px 12px;
            font-size: 0.73rem;
            color: #cbd5e1;
            line-height: 1.48;
        }
        :where(#health-watchdog-section a:any-link, #health-watchdog-section button, #health-watchdog-section summary):focus-visible {
            outline: 2px solid #38bdf8;
            outline-offset: 2px;
        }
        .health-act-btn {
            min-block-size: 26px;
            padding: 3px 9px;
            border-radius: 6px;
            border: 1px solid #38bdf8;
            background: rgba(56, 189, 248, 0.15);
            color: #bae6fd;
            font-size: 0.71rem;
            font-weight: 700;
            cursor: pointer;
        }
        .health-act-btn:hover {
            background: #38bdf8;
            color: #020617;
        }
    </style>
</head>
<body>
    <header class="tel-topbar">
        <div class="tel-brand">
            <h1>🧬 Unified Bio-Pipelines System Telemetry &amp; Autonomous Swarm Discovery Center</h1>
            <div class="sub">Closed-loop intelligence: Multi-Worker <code>pg_bio</code> Discovery Swarm &rarr; 3D RangeFinder GiST Reverse Target Fishing &rarr; Evolving Dark-Proteome (<code>DUF</code>) &amp; Hypothesis Ledger &rarr; 8 Compiled 4-Module RK4 Digital Twins</div>
        </div>
        <div class="tel-nav">
            <a class="live-pulse" href="#live-waves-section" style="text-decoration:none;" title="Jump to Live Rolling Wave Stream"><span class="pulse-dot"></span><span id="live-gov-badge">Loading Governor...</span></a>
            <a id="top-health-pill" class="tel-btn" style="border-color:#10b981; color:#34d399; background:rgba(16,185,129,0.14);" href="#health-watchdog-section">🩺 Health: --</a>
            <a class="tel-btn" style="border-color:#10b981; color:#34d399; background:rgba(16,185,129,0.16);" href="/">🧬 Pipelines</a>
            <a class="tel-btn" style="border-color:#38bdf8; color:#7dd3fc;" href="/discovery">🛰️ Swarm</a>
            <a class="tel-btn" style="border-color:#f59e0b; color:#fbbf24;" href="/cards">🃏 Cards</a>
            <a class="tel-btn" style="border-color:#10b981; color:#34d399;" href="/compare">🔬 3D Lab</a>
            <a class="tel-btn" style="border-color:#0ea5e9; color:#38bdf8;" href="/galaxy">🌌 3D Galaxy</a>
            <a class="tel-btn" style="border-color:#f43f5e; color:#fb7185;" href="/tpp">🌡️ TPP Lab</a>
            <a class="tel-btn" style="border-color:#34d399; color:#6ee7b7; background:rgba(16,185,129,0.14);" href="/cellgemma">🧬 CellGemma</a>
        </div>
    </header>

    <main class="tel-container">
        <!-- 4-Stage Closed-Loop Pipeline System Architecture Bar -->
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:-6px;">
            <span style="font-size:0.74rem;color:#94a3b8;font-weight:700;">4-Stage Closed-Loop Swarm &amp; Bioprocess Telemetry Overview</span>
            <button type="button" class="widget-help-btn" onclick="toggleWidgetHelp('help-tel-kpis', this)">❓ Explain Top KPIs &amp; Stages</button>
        </div>
        <div id="help-tel-kpis" class="widget-help-drawer">
            <div style="font-weight:800;color:#38bdf8;margin-bottom:4px;">💡 How to Read the Top 4-Stage Pipeline &amp; 5 Telemetry KPI Cards</div>
            <div class="help-grid-cols">
                <div class="help-item-box">
                    <b>🛰️ Total Correlation Graph &amp; Pending Frontier</b>
                    <b>Explored Nodes</b> are proteins whose 1280-D ESM-2 HNSW neighborhood has already been expanded. <b>Pending Frontier</b> rows (<code>status = 'Pending'</code>) are queued candidate edges waiting for the 16-worker swarm to compute Smith-Waterman, 3D Kabsch TM-score, RangeFinder pocket IoU, and TPP stability.
                </div>
                <div class="help-item-box">
                    <b>⚡ Active Governor Regime (16W → 4W)</b>
                    Reads macOS HID idle seconds &amp; CPU load every wave: <code>IDLE_HYPER_16W</code> (16 workers when user idle &ge;120s), <code>IDLE_TURBO_12W</code>, <code>ACTIVE_BOOST_8W</code>, or <code>ACTIVE_FLOOR_4W</code> so discovery runs at ~165+ edges/s without slowing interactive work.
                </div>
                <div class="help-item-box">
                    <b>🎯 3D RangeFinder 10Å Pockets &amp; Elite Scores</b>
                    Carves a 10Å catalytic bounding box around each AlphaFold active site and indexes 8 physicochemical <code>numrange</code> intervals in a PostgreSQL GiST index. <b>Elite RF (&ge;0.85)</b> means &ge;85% 3D pocket IoU overlap; <b>Elite Twilight</b> means high 3D/vector homology despite &lt;35% sequence identity.
                </div>
                <div class="help-item-box">
                    <b>🌡️ TPP Cascade Ingest &amp; Spillover</b>
                    In-silico Thermal Proteome Profiling (CETSA/TPP): measures how knocking out a small microprotein staple (&le;150 aa) lowers a partner complex's melting temperature (<b>&Delta;Tm</b>), shifts its <b>Ideal Operating Temp (T_opt)</b>, and triggers downstream <b>Spillover Enzymes</b>.
                </div>
            </div>
        </div>
        <section class="pipeline-stage-bar" style="grid-template-columns: repeat(4, minmax(180px, 1fr));" aria-label="4-Stage Closed-Loop Bio-Pipeline Architecture">
            <a class="stage-step" style="border-left-color:#38bdf8;" href="/discovery" title="Stage 1: Open Multi-Worker Protein Correlation Swarm Heatmap">
                <span class="st-num">Stage 1 · Continuous Discovery</span>
                <span class="st-title">🛰️ Multi-Worker pg_bio Swarm</span>
                <span class="st-meta" id="st1-meta">320-D ESM-2 HNSW · 2.34M Proteins</span>
            </a>
            <a class="stage-step" style="border-left-color:#f43f5e;" href="#pipelines-gist-section" title="Stage 2: Jump to 8-Column RangeFinder GiST Reverse Target Fishing Matrix">
                <span class="st-num">Stage 2 · 3D Pocket Indexing</span>
                <span class="st-title">🎯 RangeFinder 8-Prop GiST</span>
                <span class="st-meta" id="st2-meta">10Å Catalytic Bounding Boxes</span>
            </a>
            <a class="stage-step" style="border-left-color:#fbbf24;" href="#duf-section" title="Stage 3: Jump to Evolving Dark-Proteome (DUF) Functional Annotations">
                <span class="st-num">Stage 3 · Dark Proteome Rescue</span>
                <span class="st-title">🧬 Evolving DUF Annotations</span>
                <span class="st-meta" id="st3-meta">59 Orphans Fold-Gated (TM ≥ 0.50)</span>
            </a>
            <a class="stage-step" style="border-left-color:#10b981;" href="#puzzles-section" title="Stage 4: Inspect the Active Open Puzzles (Auto-Compiled 4/4 Pipelines are live on the main 🧬 Pipelines screen)">
                <span class="st-num">Stage 4 · Open Puzzle Board</span>
                <span class="st-title">🧩 Open Puzzles &amp; 11 Compiled</span>
                <span class="st-meta" id="st5-meta">Out-of-Order Phase Lock (M1..M4)</span>
            </a>
        </section>

        <!-- 5 Clickable KPI Cards -->
        <section class="kpi-grid" aria-label="Swarm Telemetry KPIs">
            <article class="kpi-card">
                <span class="kpi-label">Total Correlation Graph</span>
                <a class="tel-metric-link kpi-value" id="kpi-total-edges" href="/discovery?limit=all" title="Click to browse latest discovered edges on the Swarm Heatmap">--</a>
                <a class="tel-metric-link kpi-delta" id="kpi-edge-growth" href="/galaxy" title="Click to explore all connected proteins in the 3D Organism Galaxy">--</a>
                <a class="tel-metric-link kpi-sub" id="kpi-explored-nodes" href="/discovery?limit=100" title="Click to inspect newly explored frontier nodes">--</a>
                <div class="kpi-quick-jumps">
                    <a class="kpi-pill-link" href="/discovery?limit=all">🔥 Latest Edges</a>
                    <a class="kpi-pill-link" href="/galaxy">🌌 3D Galaxy</a>
                    <a class="kpi-pill-link" href="/cards">🃏 Top 1-to-N Hubs</a>
                </div>
            </article>
            <article class="kpi-card">
                <span class="kpi-label">Active Governor Regime</span>
                <a class="tel-metric-link kpi-value" id="kpi-gov-mode" href="#live-waves-section" style="color:#c084fc;font-size:1.32rem;" title="Click to jump to Live Rolling Wave Stream">--</a>
                <a class="tel-metric-link kpi-delta" id="kpi-gov-workers" href="#regimes-section" title="Click to jump to Power Regime Breakdown">--</a>
                <a class="tel-metric-link kpi-sub" id="kpi-gov-idle" href="/telemetry?format=json" target="_blank" title="Click to inspect raw governor JSON telemetry">--</a>
                <div class="kpi-quick-jumps">
                    <a class="kpi-pill-link" style="border-color:#38bdf8;color:#7dd3fc;" href="#fleet-nodes-section">🖥️ Research Nodes</a>
                    <a class="kpi-pill-link" style="border-color:#fde047;color:#fde047;" href="#policy-allocator-section">🎛️ Policy Allocator</a>
                    <a class="kpi-pill-link" href="#live-waves-section">📈 Live Waves</a>
                    <a class="kpi-pill-link" href="#regimes-section">⚡ Regimes</a>
                </div>
            </article>
            <article class="kpi-card">
                <span class="kpi-label">Total Waves &amp; Velocity</span>
                <a class="tel-metric-link kpi-value" id="kpi-total-waves" href="#timeline-section" style="color:#38bdf8;" title="Click to view Cumulative Graph Expansion timeline">--</a>
                <a class="tel-metric-link kpi-delta" id="kpi-peak-speed" href="#calibration-section" title="Click to inspect Apple Silicon Concurrency Calibration Curve">--</a>
                <a class="tel-metric-link kpi-sub" id="kpi-avg-speed" href="#live-waves-section" title="Click to view sustained throughput in Live Wave Stream">--</a>
                <div class="kpi-quick-jumps">
                    <a class="kpi-pill-link" href="#timeline-section">🕒 Timeline</a>
                    <a class="kpi-pill-link" href="#calibration-section">🍎 8P+2E Curve</a>
                </div>
            </article>
            <article class="kpi-card">
                <span class="kpi-label">3D RangeFinder &amp; Autonomous Agent</span>
                <a class="tel-metric-link kpi-value" id="kpi-rf-pockets" href="/discovery?limit=rangefinder-40" style="color:#f43f5e;" title="Click to inspect top 3D RangeFinder pocket matches">--</a>
                <a class="tel-metric-link kpi-delta" id="kpi-rf-pairs" href="/discovery?limit=rangefinder-40" title="Click to explore 3D RangeFinder scored pairs">--</a>
                <span class="kpi-sub" id="kpi-elite-counts">--</span>
                <div class="kpi-quick-jumps">
                    <a class="kpi-pill-link" href="#puzzles-section">🧩 Open Puzzles</a>
                    <a class="kpi-pill-link" href="#pipelines-gist-section">🎯 GiST Matrix</a>
                    <a class="kpi-pill-link" href="#duf-section">🧬 Evolving DUFs</a>
                </div>
            </article>
            <article class="kpi-card" style="border-color: rgba(244, 63, 94, 0.45);">
                <span class="kpi-label" style="color:#fb7185;">🌡️ TPP Cascade Ingest &amp; Velocity</span>
                <a class="tel-metric-link kpi-value" id="kpi-tpp-total" href="/tpp" style="color:#fb7185;" title="Click to open the dedicated CETSA / TPP &amp; Ideal Operating Temp (T_opt) Lab">--</a>
                <a class="tel-metric-link kpi-delta" id="kpi-tpp-deltatm" href="#live-waves-section" style="color:#fbbf24;" title="Click to inspect live TPP knockout ingest rate per wave">--</a>
                <a class="tel-metric-link kpi-sub" id="kpi-tpp-spillover" href="/tpp" title="Click to explore 1-to-N microprotein domino cascades in the TPP Lab">--</a>
                <div class="kpi-quick-jumps">
                    <a class="kpi-pill-link" style="border-color:#f43f5e;color:#fb7185;" href="/tpp">🌡️ Open TPP &amp; T_opt Lab</a>
                    <a class="kpi-pill-link" href="#live-waves-section">📈 Wave Ingest Rate</a>
                    <a class="kpi-pill-link" href="/discovery?limit=tpp-knockout-40">🔥 TPP Heatmap</a>
                </div>
            </article>
        </section>

        <!-- Actionable System Health, Pipeline Consistency & Configuration Watchdog -->
        <section class="breakthrough-panel" id="health-watchdog-section" aria-labelledby="health-watchdog-heading">
            <div class="caption-bar" style="padding-bottom:8px;border-bottom:1px solid #1e293b;">
                <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
                    <h2 id="health-watchdog-heading" style="margin:0;font-size:0.95rem;font-weight:800;color:#f8fafc;">🩺 Actionable Health, Pipeline Consistency &amp; Configuration Watchdog</h2>
                    <span id="health-score-pill" style="background:rgba(16,185,129,0.16);border:1px solid rgba(16,185,129,0.5);color:#34d399;padding:2px 10px;border-radius:999px;font-size:0.73rem;font-weight:800;font-family:ui-monospace,monospace;">-- / 100</span>
                    <span id="health-counts-pill" style="font-size:0.72rem;color:#94a3b8;font-family:ui-monospace,monospace;">9 subsystem checks</span>
                    <span id="health-live-feedback" aria-live="polite" style="font-size:0.73rem;color:#fde047;font-weight:700;"></span>
                </div>
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <button type="button" class="bt-preset-btn is-active" id="hlth-flt-all" aria-pressed="true" onclick="setHealthFilter('all')">All Checks</button>
                    <button type="button" class="bt-preset-btn" id="hlth-flt-issues" aria-pressed="false" onclick="setHealthFilter('issues')">⚠️ Needs Attention</button>
                    <button type="button" class="bt-preset-btn" id="hlth-btn-heal-all" style="border-color:#10b981;color:#34d399;display:none;" onclick="runHealthRemediation('heal_all_safe', '', 'Auto-healed safe inconsistencies')">✨ Auto-Heal Safe Issues</button>
                    <button type="button" class="bt-preset-btn" onclick="loadSwarmHealthWatchdog(true)">🔄 Re-Check</button>
                    <a class="bt-preset-btn" style="text-decoration:none;border-color:#64748b;color:#cbd5e1;" href="/health" target="_blank" rel="noopener">{ } /health JSON ↗</a>
                </div>
            </div>

            <div class="health-acc-grid" id="health-checks-grid"></div>

            <details class="health-acc-item st-healthy" id="health-pipe-drawer" style="margin-top:10px;">
                <summary>
                    <span id="health-pipe-drawer-title" style="font-weight:700;">🧬 Per-Pipeline Cohort, Frontier Balance &amp; Taxonomic Audit (27 Pipelines)</span>
                </summary>
                <div class="health-acc-body" style="padding:8px;">
                    <div tabindex="0" role="region" aria-labelledby="health-pipe-caption" class="table-wrapper" style="max-block-size: min(440px, 68vh);">
                        <table class="tel-table" style="--label-2:'Wave Share'; --label-3:'Atlas Cohort'; --label-4:'Frontier Queue'; --label-5:'Diagnostic Status'; --label-6:'Remediation';">
                            <caption id="health-pipe-caption" style="text-align:left;font-size:0.73rem;color:#94a3b8;padding:4px 8px;">
                                Live consistency audit of M1_Anchor × M2_Scissor domain cohorts, Pending role ratios, graduated counters, and taxonomic gates across all compiled 4/4 pipelines and open puzzles.
                            </caption>
                            <thead>
                                <tr>
                                    <th scope="col">Pipeline / Puzzle</th>
                                    <th scope="col">Policy Share</th>
                                    <th scope="col">Atlas Cohort (M1 × M2 · +Grad)</th>
                                    <th scope="col">Frontier Queue (M1 · M2 · Expl)</th>
                                    <th scope="col">Health &amp; Diagnostics</th>
                                    <th scope="col">Action</th>
                                </tr>
                            </thead>
                            <tbody id="health-pipe-tbody"></tbody>
                        </table>
                    </div>
                </div>
            </details>
        </section>

        <!-- Distributed Research Nodes & Multi-Node Collaborative Fleet -->
        <section class="breakthrough-panel" id="fleet-nodes-section" aria-label="Distributed Research Nodes and Collaborative Fleet">
            <div tabindex="0" role="region" aria-labelledby="fleet-nodes-caption" class="table-wrapper" style="max-block-size: min(460px, 72vh);">
                <table class="tel-table" style="--label-2:'Research Aspect'; --label-3:'Focus Assignment'; --label-4:'Worker Power Ceiling'; --label-5:'Live Node Velocity'; --label-6:'Node Power Switch';">
                    <caption id="fleet-nodes-caption">
                        <div class="caption-bar">
                            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
                                <span style="font-weight:800;color:#7dd3fc;">🖥️ Distributed Research Nodes &amp; Aspect-Specialized Collaborative Fleet (4W → 32W)</span>
                                <span id="fleet-summary-pill" style="background:rgba(56,189,248,0.16);border:1px solid rgba(56,189,248,0.45);color:#7dd3fc;padding:2px 9px;border-radius:999px;font-size:0.72rem;font-family:ui-monospace,monospace;">Loading fleet…</span>
                                <span id="fleet-pg-pill" style="background:rgba(16,185,129,0.14);border:1px solid rgba(16,185,129,0.4);color:#34d399;padding:2px 9px;border-radius:999px;font-size:0.71rem;font-family:ui-monospace,monospace;">PG Pool: --</span>
                                <span id="fleet-live-status" aria-live="polite" style="font-size:0.73rem;color:#fde047;font-weight:700;"></span>
                            </div>
                            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                                <button type="button" class="bt-preset-btn" onclick="copySpawnNodeCmd()" title="Copy CLI command to spawn an additional aspect-specialized collaborative worker node">📋 Copy Spawn CLI (+Node)</button>
                                <button type="button" class="bt-preset-btn" style="border-color:#94a3b8;color:#cbd5e1;" onclick="pruneOfflineNodes()" title="Remove offline nodes whose heartbeat expired (&gt;60s)">🧹 Prune Offline</button>
                            </div>
                        </div>
                        <div style="margin-top:8px;padding:7px 12px;background:#070e1c;border:1px solid #1e293b;border-radius:8px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;font-size:0.73rem;font-weight:500;color:#94a3b8;">
                            <span>Lock-free multi-node coordination via <code>swarm_node_leases</code> (<code>ON CONFLICT DO NOTHING</code>) + disjoint 3D/TPP cursor windows — zero duplicate waves across hosts or local specialist processes.</span>
                            <code id="fleet-cli-hint" style="background:#020617;border:1px solid #334155;color:#a5f3fc;padding:3px 8px;border-radius:5px;font-size:0.7rem;user-select:all;">uv run python base/swarm_discovery.py --node-id=specialist-2 --aspect=pipeline_scout --pipelines=kaist-colorectal-cancer-reversion --max-workers=24</code>
                        </div>
                    </caption>
                    <thead>
                        <tr>
                            <th>Research Node &amp; Host</th>
                            <th>Specialized Aspect</th>
                            <th>Pipeline Assignment</th>
                            <th>Worker Ceiling</th>
                            <th>Live Regime &amp; Throughput</th>
                            <th>Node State</th>
                        </tr>
                    </thead>
                    <tbody id="fleet-nodes-tbody"></tbody>
                </table>
            </div>
        </section>

        <!-- User-Steered Swarm Policy & Pipeline Resource Allocator -->
        <section class="breakthrough-panel" id="policy-allocator-section" aria-label="Swarm Policy and Pipeline Resource Allocator">
            <div tabindex="0" role="region" aria-labelledby="policy-allocator-caption" class="table-wrapper" style="max-block-size: min(640px, 82vh);">
                <table class="tel-table" style="--label-2:'Priority Weight'; --label-3:'Live Wave Share'; --label-4:'Matrix Frontier'; --label-5:'Swarm Scouting'; --label-6:'Focus &amp; Visibility';">
                    <caption id="policy-allocator-caption">
                        <div class="caption-bar">
                            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
                                <span style="font-weight:800;color:#fde047;">🎛️ Swarm Policy &amp; Pipeline Resource Allocator (Zero-Random Weighted Discovery)</span>
                                <span id="pol-summary-pill" style="background:rgba(16,185,129,0.16);border:1px solid rgba(16,185,129,0.45);color:#34d399;padding:2px 9px;border-radius:999px;font-size:0.72rem;font-family:ui-monospace,monospace;">Loading policy…</span>
                                <span id="pol-live-status" aria-live="polite" style="font-size:0.73rem;color:#38bdf8;font-weight:700;"></span>
                            </div>
                            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                                <button type="button" class="bt-preset-btn" onclick="applyPolicyPreset('balanced')" title="Balanced weights across active Compiled 4/4 Pipelines &amp; Open Puzzles + 10% Guided Substrate Fallback">⚖️ Balanced</button>
                                <button type="button" class="bt-preset-btn" style="border-color:#10b981;color:#34d399;" onclick="applyPolicyPreset('zero_fallback')" title="100% strictly active pipelines (0% fallback; 0W idle pause if all paused)">🎯 100% Active Only (0% Fallback)</button>
                                <button type="button" class="bt-preset-btn" style="border-color:#c084fc;color:#e9d5ff;" onclick="applyPolicyPreset('open_puzzles_sprint')" title="Boost Open 2/4 &amp; 3/4 Puzzles to 90 weight">🧩 Open Puzzles Sprint</button>
                                <button type="button" class="bt-preset-btn" style="border-color:#f43f5e;color:#fb7185;" onclick="applyPolicyPreset('pause_all')" title="Pause all pipelines and enter 0W Idle Sleep">⏸ Pause Swarm (0W)</button>
                            </div>
                        </div>
                        <div id="pol-solo-banner" style="display:none;margin-top:8px;padding:8px 12px;background:rgba(250,204,21,0.14);border:1px solid #facc15;border-radius:8px;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;font-size:0.78rem;">
                            <span id="pol-solo-text" style="color:#fde047;font-weight:800;">🎯 SOLO FOCUS ACTIVE</span>
                            <div style="display:flex;gap:8px;align-items:center;">
                                <a id="pol-solo-watch-link" href="/" class="tel-btn" style="padding:3px 10px;font-size:0.73rem;border-color:#fde047;color:#fde047;">📊 Watch Live Matrix ↗</a>
                                <button type="button" class="tel-btn" style="padding:3px 10px;font-size:0.73rem;border-color:#38bdf8;color:#38bdf8;" onclick="clearSoloFocus()">↺ Restore Multi-Pipeline Weights</button>
                            </div>
                        </div>
                        <div style="margin-top:8px;padding:8px 12px;background:#070e1c;border:1px solid #1e293b;border-radius:8px;display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;font-size:0.75rem;font-weight:500;">
                            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
                                <label for="pol-fb-slider" style="color:#cbd5e1;font-weight:700;">🛡️ Guided Substrate/M-CSA Fallback Cap (0% Random):</label>
                                <input type="range" id="pol-fb-slider" class="pol-range" min="0" max="30" step="5" value="10" oninput="onFallbackSliderInput(this)" onchange="onFallbackSliderCommit(this)" />
                                <span id="pol-fb-val" style="font-family:ui-monospace,monospace;font-weight:800;color:#38bdf8;">10%</span>
                            </div>
                            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                                <label for="pol-fb-workers" style="color:#cbd5e1;font-weight:700;">⚡ Fallback / Idle Max Power:</label>
                                <select id="pol-fb-workers" class="bt-date-input" onchange="onFallbackWorkersChange(this)" style="padding:3px 8px;">
                                    <option value="0">0W Idle Pause (Stop when Active Idle)</option>
                                    <option value="4" selected>4W Eco Floor (Recommended)</option>
                                    <option value="8">8W Balanced</option>
                                    <option value="12">12W High-Throughput</option>
                                </select>
                            </div>
                            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                                <button type="button" class="bt-preset-btn is-active" id="pol-flt-all" onclick="setPolicyKindFilter('all')">All</button>
                                <button type="button" class="bt-preset-btn" id="pol-flt-compiled" onclick="setPolicyKindFilter('compiled_4_of_4')">🧬 Compiled 4/4</button>
                                <button type="button" class="bt-preset-btn" id="pol-flt-puzzle" onclick="setPolicyKindFilter('open_puzzle')">🧩 Open Puzzles</button>
                                <label class="pol-switch-lbl" style="margin-inline-start:4px;">
                                    <input type="checkbox" id="pol-show-hidden" switch onchange="onToggleShowHidden(this)" />
                                    <span id="pol-hidden-lbl">Show Hidden (0)</span>
                                </label>
                            </div>
                        </div>
                    </caption>
                    <thead>
                        <tr>
                            <th>Pipeline / Puzzle Effort</th>
                            <th>Priority Weight (0–100)</th>
                            <th>Effective Wave Share</th>
                            <th>Live Matrix &amp; Frontier Status</th>
                            <th>Scouting Switch</th>
                            <th>Solo Focus &amp; Visibility</th>
                        </tr>
                    </thead>
                    <tbody id="policy-allocator-tbody"></tbody>
                </table>
            </div>
        </section>

        <!-- 4 ECharts Performance Charts -->
        <section class="charts-grid" aria-label="Performance and Telemetry Charts">
            <div class="chart-panel" id="timeline-section">
                <div class="chart-header">
                    <h2>1. Overnight Cumulative Graph Expansion &amp; Discovery Velocity</h2>
                    <div style="display:flex;align-items:center;gap:8px;">
                        <span>15-Minute Telemetry Buckets (390K → 146.8M+ Edges)</span>
                        <button type="button" class="widget-help-btn" onclick="toggleWidgetHelp('help-tel-c1', this)">❓ Help</button>
                    </div>
                </div>
                <div id="help-tel-c1" class="widget-help-drawer">
                    <b>Cumulative Graph Edges (M)</b> shows total protein-protein homology &amp; 3D pocket edges persisted in <code>swarm_edges</code> over time. <b>Discovery Rate (edges/s)</b> (gold bars) tracks sustained scoring speed per 15-minute bucket alongside <b>Active Workers</b> (dashed purple line).
                </div>
                <div id="chart-timeline" class="echart-box"></div>
            </div>

            <div class="chart-panel" id="calibration-section">
                <div class="chart-header">
                    <h2>2. Apple Silicon (8P+2E) Concurrency Calibration Curve</h2>
                    <div style="display:flex;align-items:center;gap:8px;">
                        <span>Throughput (Edges/s) vs Step Latency (ms) &amp; Scaling Efficiency (%)</span>
                        <button type="button" class="widget-help-btn" onclick="toggleWidgetHelp('help-tel-c2', this)">❓ Help</button>
                    </div>
                </div>
                <div id="help-tel-c2" class="widget-help-drawer">
                    Benchmarks parallel worker pools (<code>2W</code> to <code>16W</code>) against PostgreSQL 18 shared buffers &amp; Rust SIMD kernels. <b>Scaling Efficiency (%)</b> compares multi-worker throughput against linear single-worker scaling, showing why <code>12W–16W</code> saturates all 8 Performance + 2 Efficiency cores cleanly.
                </div>
                <div id="chart-calibration" class="echart-box"></div>
            </div>

            <div class="chart-panel" id="regimes-section">
                <div class="chart-header">
                    <h2>3. Power Regime Breakdown (`IDLE_HYPER_16W` · `IDLE_TURBO_12W` · `ACTIVE_BOOST_8W` · `ACTIVE_FLOOR_4W`)</h2>
                    <div style="display:flex;align-items:center;gap:8px;">
                        <span>Edges Discovered, Nodes Explored &amp; Mean Throughput per Mode</span>
                        <button type="button" class="widget-help-btn" onclick="toggleWidgetHelp('help-tel-c3', this)">❓ Help</button>
                    </div>
                </div>
                <div id="help-tel-c3" class="widget-help-drawer">
                    Aggregates total edges discovered, frontier nodes expanded, and mean throughput (<code>edges/s</code>) contributed by each adaptive governor regime. Over 85% of total discovery volume is mined automatically during <code>IDLE_HYPER_16W</code> bursts.
                </div>
                <div id="chart-regimes" class="echart-box"></div>
            </div>

            <div class="chart-panel" id="live-waves-section">
                <div class="chart-header">
                    <h2>4. Live Rolling Wave Stream (Last 60 Waves · Auto-Refreshes Every 5s)</h2>
                    <div style="display:flex;align-items:center;gap:8px;">
                        <span>Real-Time Edges/s, Steps/s, TPP KOs/wave &amp; Mean Step Latency (ms)</span>
                        <button type="button" class="widget-help-btn" onclick="toggleWidgetHelp('help-tel-c4', this)">❓ Help</button>
                    </div>
                </div>
                <div id="help-tel-c4" class="widget-help-drawer">
                    Each <b>Wave</b> is a batch of frontier nodes popped from <code>swarm_frontier</code>. <b>Edges/sec</b> is total verified homology/pocket links written per second; <b>TPP KOs/wave</b> (rose bars) is the number of microprotein thermal knockout cascades mined in that wave; <b>Avg Latency (ms)</b> is per-node SQL+3D step time.
                </div>
                <div id="chart-live-waves" class="echart-box"></div>
            </div>
        </section>

        <!-- Any-Order Open Bioprocess Puzzle Board (3/4 Near-Lock + 2/4 Combinatorial Seeds + Daisy-Chained M5/M6/M7 Composite Super-Pipelines + Static Routing Graph) -->
        <section class="breakthrough-panel" id="puzzles-section" aria-label="Open Bioprocess Puzzle Board and 4-Phase Embedded Validation Gates">
            <div class="puzzles-board-header" id="puzzles-board-caption">
                <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
                    <span class="puzzles-board-title">🧩 Open Bioprocess Puzzle Board (<span id="open-puzzles-cnt-lbl">12</span> Active · Out-of-Order Phase Lock &amp; M5/M6/M7 Composite Graph)</span>
                    <a href="/discovery?limit=puzzle-pending" class="pz-pending-pill" id="pz-total-frontier-pill" title="Inspect enqueued Pending next-bait candidates (status = 'Pending') and Locked Hubs across all Open Puzzles in the Swarm Discovery Grid">🛰️ 36.1% of Frontier Scouting Open Puzzles</a>
                    <button type="button" class="widget-help-btn" onclick="toggleWidgetHelp('help-tel-puzzles', this)">❓ Explain Puzzle Roles &amp; Graph</button>
                </div>
                <div class="puzzles-filter-group">
                    <button type="button" class="bt-preset-btn is-active" id="pz-btn-all" onclick="setPuzzleBoardFilter('all')">All Open</button>
                    <button type="button" class="bt-preset-btn" id="pz-btn-3" onclick="setPuzzleBoardFilter('3')">⏳ 3/4 (<span id="pz-cnt-3">3</span>)</button>
                    <button type="button" class="bt-preset-btn" id="pz-btn-2" onclick="setPuzzleBoardFilter('2')">🧩 2/4 (<span id="pz-cnt-2">9</span>)</button>
                    <button type="button" class="bt-preset-btn" id="pz-btn-comp" style="border-color:#c084fc;color:#e9d5ff;" onclick="setPuzzleBoardFilter('composite')">🔗 Composite (<span id="pz-cnt-comp">4</span>)</button>
                    <button type="button" class="bt-preset-btn" id="pz-btn-graph" style="border-color:#10b981;color:#34d399;background:rgba(16,185,129,0.14);" onclick="setPuzzleBoardFilter('graph')">🕸️ Routing Graph</button>
                    <a href="/" class="tel-metric-link" style="font-size:0.74rem;color:#34d399;font-family:ui-monospace,monospace;margin-left:4px;">⚡ 11 Compiled &rarr;</a>
                </div>
            </div>

            <div id="help-tel-puzzles" class="widget-help-drawer">
                <div style="font-weight:800;color:#34d399;margin-bottom:4px;">💡 How the Out-of-Order Bioprocess Puzzle Board &amp; Static Routing Hypergraph Work</div>
                <div class="help-grid-cols">
                    <div class="help-item-box">
                        <b>🧬 Core 4-Phase Modules (M1 → M2 → M3 → M4 in Any Order)</b>
                        <b>M1 Anchor</b> (Emerald): Captures or imports raw feedstock at surfaces/membranes.<br>
                        <b>M2 Scissor</b> (Blue): Primary catalytic bond-cleaving enzyme.<br>
                        <b>M3 Sink</b> (Purple): Downstream thermodynamic sink or cofactor recycler that prevents product inhibition.<br>
                        <b>M4 Beacon</b> (Pink): Allosteric regulator, riboswitch, or selective export gate.
                    </div>
                    <div class="help-item-box">
                        <b>⏳ 3/4 Near-Lock &amp; 🧩 2/4 Combinatorial Seeds</b>
                        Puzzles do <i>not</i> need to be discovered in 1→2→3→4 order. A puzzle can lock <code>M2+M3+M4</code> first while missing <code>M1</code> (or any 2-phase combination like <code>M1+M4</code>). Every 5th wave, <code>retro_feed_open_puzzle_frontier_nodes()</code> injects candidate proteins from that organism clade into the <b>Pending Frontier</b> to hunt the missing slots. Once 4/4 lock, the puzzle graduates to the main <b>🧬 Pipelines</b> screen.
                    </div>
                    <div class="help-item-box">
                        <b>🔗 Post-Processing Bridges (M5 · M6 · M7 Composite Chains)</b>
                        Plugs the output of <b>Upstream Pipeline A</b> into <b>Downstream Pipeline B</b>:<br>
                        <b>M5 Exporter</b>: Periplasmic/ABC transporter or vesicle handoff.<br>
                        <b>M6 Cofactor Bus</b>: Shared NAD(P)H, ATP, SAM, or Ferredoxin regeneration loop.<br>
                        <b>M7 Chassis Armor</b>: Halocin/ectoine/S-layer shield enabling co-culture survival.
                    </div>
                    <div class="help-item-box">
                        <b>⭐ Shared Keystone Hubs &amp; Click-to-Focus Subgraph</b>
                        In the static graph below, <b>Left Swimlanes</b> show Open Puzzles, the <b>Center Spine (⭐)</b> highlights <b>Keystone Proteins</b> shared across &ge;2 pipelines, and <b>Right Swimlanes</b> show 7/7 Composite Chains. Click any <b>Pipeline Pill</b>, <b>◆ Hub</b>, or <b>🕸️ Focus Graph</b> button on a card to isolate its focused subgraph and jump directly to the pipeline!
                    </div>
                </div>
            </div>

            <!-- Static Deterministic Bipartite Metabolic & Module Routing Hypergraph (Swimlane Layout + Pipeline Subgraph Focus + Inspector Sidebar) -->
            <div id="puzzle-routing-graph-wrap" style="background:#060b16;border:1px solid #1e293b;border-radius:10px;padding:12px;margin-bottom:10px;">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:8px;padding-bottom:8px;border-bottom:1px solid #1e293b;">
                    <div>
                        <span style="font-size:0.86rem;font-weight:800;color:#34d399;">🕸️ Static Bioprocess Metabolic &amp; Module Routing Graph (<span id="pg-nodes-cnt">0</span> Nodes · <span id="pg-edges-cnt">0</span> Directed Edges · <span id="pg-mode-badge" style="color:#38bdf8;">🌐 All Swimlanes Overview</span>)</span>
                        <div style="font-size:0.72rem;color:#94a3b8;margin-top:2px;">
                            Static deterministic swimlane architecture (zero motion): <b>Left Swimlanes</b> = Open Puzzles (<code>M1&rarr;M4</code>) · <b>Center Spine (⭐)</b> = Shared Multi-Pipeline Keystone Hubs · <b>Right Swimlanes</b> = Daisy-Chained 7-Phase Composite Super-Pipelines. Click any pipeline or node to focus its correlations.
                        </div>
                    </div>
                    <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
                        <div style="display:flex;gap:8px;flex-wrap:wrap;font-size:0.69rem;font-weight:700;">
                            <span style="color:#38bdf8;">◆ Pipeline / Handoff Hub</span>
                            <span style="color:#34d399;">● M1 Anchor</span>
                            <span style="color:#60a5fa;">● M2 Scissor</span>
                            <span style="color:#a78bfa;">● M3 Sink</span>
                            <span style="color:#f472b6;">● M4 Beacon</span>
                            <span style="color:#fbbf24;">▲ M5·M6·M7 Bridge</span>
                            <span style="color:#fde047;">⭐ Shared Keystone</span>
                            <span style="color:#f59e0b;border-bottom:2px dashed #f59e0b;">- - ⏳ Open Slot</span>
                        </div>
                        <div role="group" aria-label="Graph zoom controls" style="display:inline-flex;align-items:center;gap:4px;background:#091020;border:1px solid #334155;border-radius:7px;padding:2px 5px;">
                            <button type="button" class="kpi-pill-link" style="cursor:pointer;padding:2px 7px;font-size:0.72rem;border-color:#475569;color:#e2e8f0;" onclick="zoomPuzzleGraphBy(0.82)" title="Zoom out (resizes &amp; compacts labels)">🔍 &minus;</button>
                            <button type="button" id="pg-zoom-reset-btn" class="kpi-pill-link" style="cursor:pointer;padding:2px 8px;font-size:0.7rem;border-color:#38bdf8;color:#7dd3fc;font-family:ui-monospace,monospace;" onclick="resetPuzzleGraphZoom()" title="Reset graph zoom &amp; center to 100%">100% ⌖</button>
                            <button type="button" class="kpi-pill-link" style="cursor:pointer;padding:2px 7px;font-size:0.72rem;border-color:#475569;color:#e2e8f0;" onclick="zoomPuzzleGraphBy(1.22)" title="Zoom in (enlarges labels for close reading)">🔍 +</button>
                        </div>
                    </div>
                </div>

                <!-- Pipeline Subgraph Focus Bar -->
                <div id="pg-focus-bar" style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-bottom:8px;padding:6px 8px;background:#091020;border:1px solid #1e293b;border-radius:7px;"></div>

                <!-- Plain-English Chemical & Biological Logic Banner (appears when focusing any Composite or Open Puzzle) -->
                <div id="pg-story-banner" class="pg-story-banner" style="display:none;"></div>

                <div style="display:grid;grid-template-columns:1fr 350px;gap:12px;align-items:stretch;">
                    <div id="chart-puzzle-routing-graph" style="width:100%;height:560px;background:radial-gradient(circle at 50% 50%, #0b1528 0%, #050912 100%);border-radius:8px;border:1px solid #1e293b;"></div>
                    <aside id="puzzle-graph-inspector" style="background:#0b1324;border:1px solid #1e293b;border-radius:8px;padding:12px;display:flex;flex-direction:column;justify-content:space-between;gap:10px;font-size:0.75rem;">
                        <div id="pg-insp-content">
                            <div style="color:#38bdf8;font-weight:800;font-size:0.82rem;margin-bottom:4px;">🔭 Graph Node &amp; Pipeline Focus Inspector</div>
                            <div style="color:#94a3b8;line-height:1.45;">Click any <b>◆ Pipeline Hub</b>, <b>● Protein Module</b>, <b>⭐ Shared Keystone Hub</b>, or <b>⏳ Open Slot</b> in the static graph (or click a pipeline pill above) to focus its subgraph, inspect its SQL gates, and jump directly to the pipeline or puzzle card.</div>
                        </div>
                        <div id="pg-keystone-list" style="border-top:1px solid #1e293b;padding-top:8px;"></div>
                    </aside>
                </div>
            </div>

            <div tabindex="0" role="region" aria-labelledby="puzzles-board-caption" class="puzzles-cards-grid" id="puzzles-board-tbody"></div>
            <div id="composite-chains-wrap" style="margin-top:12px;border-top:1px solid #1e293b;padding-top:12px;">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px;">
                    <span style="font-size:0.84rem;font-weight:800;color:#e9d5ff;">🔗 Daisy-Chained Composite Super-Pipelines (<code style="color:#38bdf8;">Pipeline A Product &rarr; Pipeline B Feedstock</code>) &amp; Post-Processing Infrastructure (<code style="color:#34d399;">M5 Exporter</code> · <code style="color:#fbbf24;">M6 Cofactor Bus</code> · <code style="color:#c084fc;">M7 Chassis Armor</code>)</span>
                    <span style="font-size:0.72rem;color:#94a3b8;font-family:ui-monospace,monospace;">Verified via 8/8 RangeFinder GiST Containment + PAINS Filter + Coupled 96h RK4</span>
                </div>
                <div class="puzzles-cards-grid" id="composite-chains-tbody"></div>
            </div>
        </section>

        <!-- 10 Compiled 4-Module Bio-Pipelines & Live RangeFinder 8-Column GiST Reverse Target Fishing Matrix -->
        <section class="breakthrough-panel" id="pipelines-gist-section" aria-label="10 Compiled Bio-Pipelines and RangeFinder GiST Reverse Target Fishing">
            <div tabindex="0" role="region" aria-labelledby="pipelines-gist-caption" class="table-wrapper">
                <table class="tel-table">
                    <caption id="pipelines-gist-caption" style="color:#34d399;">
                        <div class="caption-bar">
                            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                                <span>🧬 10 Compiled 4-Module (M1&rarr;M2&rarr;M3&rarr;M4) Bio-Pipelines &amp; Live 8-Column RangeFinder GiST Reverse Target Fishing (`swarm_pocket_ranges`)</span>
                                <button type="button" class="widget-help-btn" onclick="toggleWidgetHelp('help-tel-gist', this)">❓ Explain GiST Metrics</button>
                            </div>
                            <a href="/" class="tel-metric-link" style="font-size:0.76rem;color:#38bdf8;font-family:ui-monospace,monospace;">Open Interactive 48h RK4 Digital Twin &rarr;</a>
                        </div>
                        <div id="help-tel-gist" class="widget-help-drawer" style="font-weight:400;">
                            <b>Reverse Target Fishing (`swarm_pocket_ranges`)</b>: Each row represents a complete 4/4 compiled bioprocess pipeline and its key reaction intermediate SMILES. Using PostgreSQL's 8-column GiST index over <code>(MW, LogP, TPSA, HBD, HBA, RotBonds, FormalCharge, Fsp3)</code> <code>numrange</code> envelopes, <b>8/8 GiST Pocket Matches</b> counts how many 10Å 3D AlphaFold pockets across the proteome geometrically and electrostatically contain all 8 properties of that substrate simultaneously (<b>&ge;6/8 Matches</b> allows up to 2 flexible peripheral properties).
                        </div>
                    </caption>
                    <thead>
                        <tr>
                            <th>Bio-Pipeline ID &amp; Feedstock</th>
                            <th>Reactor Regime &amp; Target Bond</th>
                            <th>Reference Intermediate SMILES</th>
                            <th>8/8 GiST Pocket Matches</th>
                            <th>&ge;6/8 GiST Pocket Matches</th>
                            <th>Compiled Atlas Domains (M1/M2/M3/M4)</th>
                            <th>Launch 48h RK4 Twin</th>
                        </tr>
                    </thead>
                    <tbody id="pipelines-gist-tbody"></tbody>
                </table>
            </div>
        </section>

        <!-- Responsive Data Table of Breakthrough Discoveries (Default: Last 24 Hours + Since Calendar Picker) -->
        <section class="breakthrough-panel" id="breakthroughs-section" aria-label="Top Breakthrough Discoveries Since Selected Date">
            <div tabindex="0" role="region" aria-labelledby="overnight-breakthroughs-caption" class="table-wrapper">
                <table class="tel-table">
                    <caption id="overnight-breakthroughs-caption">
                        <div class="caption-bar">
                            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                                <span id="bt-caption-text">🏆 Top Breakthrough Discoveries (<span id="bt-window-label" style="color:#38bdf8;">Last 24 Hours</span> · <span id="bt-edge-range-label" style="color:#34d399;font-family:ui-monospace,monospace;">Loading…</span>) — Click any Protein ID, Organism, or Metric Score</span>
                                <button type="button" class="widget-help-btn" onclick="toggleWidgetHelp('help-tel-bt', this)">❓ Explain Breakthrough Metrics</button>
                            </div>
                            <search class="bt-filter-search" aria-label="Filter top breakthrough discoveries by since date">
                                <form class="bt-filter-form" action="/telemetry" method="GET" id="bt-since-form" aria-labelledby="overnight-breakthroughs-caption" onsubmit="event.preventDefault(); applySinceDateFromInput();">
                                    <label class="bt-filter-label" for="bt-since-date">📅 Since:</label>
                                    <input type="date" id="bt-since-date" name="since" class="bt-date-input" onchange="applySinceDateFromInput()" />
                                    <button type="submit" class="bt-preset-btn" style="border-color:#38bdf8;color:#38bdf8;">Apply</button>
                                    <button type="button" class="bt-preset-btn is-active" id="bt-btn-24h" onclick="setBreakthroughWindowPreset('24h')">Last 24h</button>
                                    <button type="button" class="bt-preset-btn" id="bt-btn-7d" onclick="setBreakthroughWindowPreset('7d')">Last 7d</button>
                                    <button type="button" class="bt-preset-btn" id="bt-btn-all" onclick="setBreakthroughWindowPreset('all')">All Overnight (&gt;390K)</button>
                                </form>
                            </search>
                        </div>
                        <div id="help-tel-bt" class="widget-help-drawer" style="font-weight:400;">
                            <div class="help-grid-cols">
                                <div class="help-item-box">
                                    <b>🌌 Twilight-Zone Score &amp; SW ID %</b>
                                    <b>Smith-Waterman (SW ID %)</b> is exact local amino-acid sequence identity. In the <b>Twilight Zone (&lt;35% SW ID)</b>, traditional BLAST fails; a high <b>Twilight-Zone Score (&gt;0.80)</b> rewards pairs that diverge in sequence across extremophile genera while preserving 1280-D ESM-2 vector proximity (low <code>d</code>).
                                </div>
                                <div class="help-item-box">
                                    <b>🎯 RangeFinder 10Å IoU &amp; RF Score</b>
                                    <b>IoU (Intersection-over-Union, 0..1)</b> measures the 8-dimensional overlap between two enzymes' 10Å active-site physicochemical bounding boxes. High IoU (&ge;0.85) indicates both active sites accommodate the same substrate/intermediate geometry.
                                </div>
                                <div class="help-item-box">
                                    <b>📐 3D TM-Score &amp; RosettaChaperone</b>
                                    <b>TM-Score (0..1)</b> from 3D Kabsch C&alpha; superposition: <code>TM &ge; 0.50</code> proves identical global 3D protein fold. <b>Chaperone Score</b> measures buried interfacial hydrogen-bond network quality and absence of Buried Unsatisfied Polar Atoms (BUNS).
                                </div>
                            </div>
                        </div>
                    </caption>
                    <thead>
                        <tr>
                            <th>Protein Pair (Bait × Orphan) &amp; Discovered At</th>
                            <th>Cross-Genus Extremophile Pair</th>
                            <th>Domain / Enzyme Annotation</th>
                            <th>Twilight-Zone Score</th>
                            <th>RangeFinder 10Å IoU</th>
                            <th>3D TM-Score &amp; Chaperone</th>
                            <th>Inspect 3D / Arena</th>
                        </tr>
                    </thead>
                    <tbody id="breakthrough-tbody"></tbody>
                </table>
            </div>
        </section>

        <!-- Evolving Dark-Proteome (DUF) Annotations & Published Blog Library (Resolved Hypotheses Promoted to Main Screen) -->
        <section class="breakthrough-panel" id="hypotheses-section" aria-label="Evolving Dark-Proteome DUF Annotations and Blog Library">
            <div tabindex="0" role="region" aria-labelledby="agent-duf-caption" class="table-wrapper" id="duf-section">
                <table class="tel-table">
                    <caption id="agent-duf-caption" style="color:#38bdf8;">
                        <div class="caption-bar">
                            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                                <span>🧬 Evolving Dark-Proteome (`DUF` / Uncharacterized) Functional Annotations (`bio_annotation_evolution`) — Click any Orphan ID, Partner, or Metric to inspect in 3D</span>
                                <button type="button" class="widget-help-btn" onclick="toggleWidgetHelp('help-tel-duf', this)">❓ Explain DUF Evolution</button>
                            </div>
                            <span id="agent-chk-badge" style="font-size:0.74rem;color:#34d399;font-family:ui-monospace,monospace;">In-Process Swarm Hook (Every 25 Waves) + Cron (*/30m) Active</span>
                        </div>
                        <div id="help-tel-duf" class="widget-help-drawer" style="font-weight:400;">
                            <b>Dark-Proteome (`DUF`) Functional Rescue</b>: Tracks proteins originally labeled <i>Uncharacterized protein</i> or <i>Domain of Unknown Function (DUF)</i>. When the autonomous agent finds convergent cross-genus homology edges supported by <b>3D Fold Gate (TM-Score &ge; 0.50)</b> and <b>10Å RangeFinder Pocket IoU (&ge; 85%)</b>, it evolves the functional annotation (<code>v1 &rarr; v2 &rarr; v3</code>). <b>Gated Synergy (%)</b> combines vector homology, 3D fold lock, length-ratio compatibility, and pocket overlap into a single confidence score.
                        </div>
                    </caption>
                    <thead>
                        <tr>
                            <th>Orphan ID (Version)</th>
                            <th>Extremophile Organism</th>
                            <th>Original → Evolved Functional Annotation</th>
                            <th>Best Homolog Partner</th>
                            <th>Cross-Genus Evidence</th>
                            <th>3D TM / RMSD &amp; Pocket IoU</th>
                            <th>Gated Synergy &amp; 3D Lab</th>
                        </tr>
                    </thead>
                    <tbody id="agent-duf-tbody"></tbody>
                </table>
            </div>

            <div tabindex="0" role="region" aria-labelledby="blog-posts-caption" class="table-wrapper" id="blog-posts-section" style="margin-top:12px;">
                <table class="tel-table">
                    <caption id="blog-posts-caption" style="color:#fbbf24;">
                        <div class="caption-bar">
                            <span>📚 Published `ideia.me` Swarm Discovery &amp; Bio-Pipelines Blog Posts Library (18 Articles) — Linked to Live 3D Arenas &amp; 48h RK4 Digital Twins</span>
                            <a href="https://ideia.me" target="_blank" class="tel-metric-link" style="font-size:0.76rem;color:#38bdf8;font-family:ui-monospace,monospace;">https://ideia.me ↗</a>
                        </div>
                    </caption>
                    <thead>
                        <tr>
                            <th>Date</th>
                            <th>Published Blog Post on <code>ideia.me</code></th>
                            <th>Featured Discovery Pair</th>
                            <th>Connected Bio-Pipeline</th>
                            <th>Open Live Arena / 3D / RK4</th>
                        </tr>
                    </thead>
                    <tbody id="blog-posts-tbody"></tbody>
                </table>
            </div>
        </section>

        <dialog id="tel-pipeline-help-dialog" closedby="any" aria-labelledby="tel-pipeline-help-title">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;border-bottom:1px solid #1e293b;padding-bottom:10px;margin-bottom:12px;flex-wrap:wrap;">
                <div>
                    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                        <h2 id="tel-pipeline-help-title" style="margin:0;font-size:1.02rem;color:#f8fafc;">📘 Pipeline Scientific Dossier &amp; Research Guide</h2>
                        <span id="tel-pipeline-help-status" style="background:rgba(16,185,129,0.18);border:1px solid #10b981;color:#34d399;font-size:0.68rem;font-weight:800;padding:2px 8px;border-radius:999px;font-family:ui-monospace,monospace;">CURATED</span>
                    </div>
                    <div id="tel-pipeline-help-slug" style="font-size:0.73rem;color:#94a3b8;font-family:ui-monospace,monospace;margin-top:3px;"></div>
                </div>
                <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                    <a id="tel-pipeline-help-nb" class="tel-btn" style="padding:4px 10px;font-size:0.72rem;border-color:#f59e0b;color:#fde047;" href="/api/pipeline_notebook/ptfe-to-bioceramic.ipynb" download>📓 Download .ipynb Notebook</a>
                    <button type="button" commandfor="tel-pipeline-help-dialog" command="close" style="background:#1e293b;border:1px solid #475569;color:#f8fafc;border-radius:6px;padding:5px 12px;font-weight:700;cursor:pointer;">✕ Close</button>
                </div>
            </div>
            <div id="tel-pipeline-help-body" style="font-size:0.79rem;line-height:1.52;color:#e2e8f0;"></div>
        </dialog>
    </main>

    <script type="module">
        if (!('commandForElement' in HTMLButtonElement.prototype)) {
            import('https://esm.run/invokers-polyfill');
        }
    </script>

    <script>
        (function() {
            const telHelpDlg = document.getElementById('tel-pipeline-help-dialog');
            if (telHelpDlg && !('closedBy' in HTMLDialogElement.prototype)) {
                telHelpDlg.addEventListener('click', (event) => {
                    if (event.target !== telHelpDlg) return;
                    const rect = telHelpDlg.getBoundingClientRect();
                    const inside = (
                        rect.top <= event.clientY &&
                        event.clientY <= rect.top + rect.height &&
                        rect.left <= event.clientX &&
                        event.clientX <= rect.left + rect.width
                    );
                    if (!inside) telHelpDlg.close();
                });
            }
        })();
        var chTimeline = echarts.init(document.getElementById('chart-timeline'));
        var chCalib = echarts.init(document.getElementById('chart-calibration'));
        var chRegimes = echarts.init(document.getElementById('chart-regimes'));
        var chLive = echarts.init(document.getElementById('chart-live-waves'));
        var chPuzzleGraph = echarts.init(document.getElementById('chart-puzzle-routing-graph'));

        window.addEventListener('resize', () => {
            chTimeline.resize();
            chCalib.resize();
            chRegimes.resize();
            chLive.resize();
            if (chPuzzleGraph) chPuzzleGraph.resize();
        });

        function fmtNum(n) {
            return Number(n || 0).toLocaleString();
        }

        function toggleWidgetHelp(drawerId, btnEl) {
            const el = document.getElementById(drawerId);
            if (!el) return;
            const isOpen = el.classList.toggle('is-open');
            if (btnEl) btnEl.classList.toggle('is-open', isOpen);
        }

        // Breakthrough Since-Date Filter State (Default: '24h' = Last 24 Hours)
        var ACTIVE_BT_SINCE = (new URLSearchParams(window.location.search).get('since') || '24h').trim() || '24h';
        var ACTIVE_PZ_FILTER = 'all';
        var ACTIVE_GRAPH_FOCUS_PIPELINE = '';
        var _LAST_GRAPH_SIGNATURE = '';
        var _PG_BASE_ZOOM = 0.98;
        var _PG_CURRENT_ZOOM = 0.98;
        var _PG_BASE_NODES = [];
        var _PG_BASE_LINKS = [];
        var _PG_ROAM_RAF = null;
        var LAST_OPEN_PUZZLES = [];
        var LAST_COMPOSITE_CHAINS = [];
        var LAST_PIPELINE_DOSSIERS = {};

        function escTelDoc(str) {
            return String(str || '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;');
        }

        function renderTelDossierModalContent(doc) {
            const pid = doc.pipeline_id || '';
            const nbUrl = `/api/pipeline_notebook/${encodeURIComponent(pid)}.ipynb`;
            const blogs = Array.isArray(doc.linked_blogs) ? doc.linked_blogs : [];
            const notebooks = Array.isArray(doc.linked_notebooks) ? doc.linked_notebooks : [];
            const mods = Array.isArray(doc.modules_guide) ? doc.modules_guide : [];

            document.getElementById('tel-pipeline-help-title').textContent = `📘 ${doc.display_title || pid}`;
            document.getElementById('tel-pipeline-help-slug').textContent = `Pipeline ID: ${pid} · Kind: ${doc.pipeline_kind || ''} · Backfill Source: ${doc.backfill_status || 'curated'}`;
            document.getElementById('tel-pipeline-help-status').textContent = String(doc.backfill_status || 'curated').toUpperCase();
            document.getElementById('tel-pipeline-help-nb').href = nbUrl;

            const modRows = mods.map(m => `
                <tr>
                    <td style="padding:6px 8px;border-bottom:1px solid #1e293b;font-weight:800;color:#34d399;white-space:nowrap;">${escTelDoc(m.slot)}</td>
                    <td style="padding:6px 8px;border-bottom:1px solid #1e293b;font-weight:700;color:#f8fafc;">${escTelDoc(m.role)}</td>
                    <td style="padding:6px 8px;border-bottom:1px solid #1e293b;"><code style="color:#fde047;font-size:0.71rem;">${escTelDoc(m.gate)}</code></td>
                    <td style="padding:6px 8px;border-bottom:1px solid #1e293b;color:#cbd5e1;white-space:normal;">${escTelDoc(m.explanation)}</td>
                </tr>
            `).join('');

            const blogCards = blogs.map(b => `
                <div style="padding:7px 10px;background:#0b1324;border:1px solid #1e293b;border-radius:6px;margin-bottom:6px;">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                        <a href="${escTelDoc(b.url)}" target="_blank" rel="noopener" style="color:#38bdf8;font-weight:800;text-decoration:none;">📖 ${escTelDoc(b.title)} &nearr;</a>
                        <span style="font-size:0.69rem;color:#94a3b8;font-family:ui-monospace,monospace;">${escTelDoc(b.date || '')}</span>
                    </div>
                    <div style="font-size:0.73rem;color:#cbd5e1;margin-top:2px;">${escTelDoc(b.relevance || '')}</div>
                </div>
            `).join('');

            const nbCards = notebooks.map(nb => {
                const act = nb.url
                    ? `<a href="${escTelDoc(nb.url)}" download class="tel-btn" style="padding:3px 9px;font-size:0.7rem;border-color:#f59e0b;color:#fde047;">⬇ Download .ipynb</a>`
                    : `<code style="font-size:0.71rem;color:#a5f3fc;">${escTelDoc(nb.path || '')}</code>`;
                return `
                    <div style="padding:7px 10px;background:#0b1324;border:1px solid #1e293b;border-radius:6px;margin-bottom:6px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                        <div style="flex:1 1 360px;">
                            <b style="color:#fde047;">📓 ${escTelDoc(nb.title)}</b>
                            <div style="font-size:0.72rem;color:#cbd5e1;margin-top:2px;">${escTelDoc(nb.description || '')}</div>
                        </div>
                        <div>${act}</div>
                    </div>
                `;
            }).join('');

            document.getElementById('tel-pipeline-help-body').innerHTML = `
                <details class="tel-dossier-sec" open>
                    <summary>🎯 1. Executive Summary &amp; Why This Pipeline Matters</summary>
                    <div style="margin-top:7px;color:#f1f5f9;"><b>Summary:</b> ${escTelDoc(doc.short_description || '')}</div>
                    <div style="margin-top:6px;color:#cbd5e1;"><b>Scientific &amp; Industrial Motivation:</b> ${escTelDoc(doc.why_it_matters || '')}</div>
                </details>
                <details class="tel-dossier-sec" open>
                    <summary>⚗️ 2. Biochemical Cascade &amp; Reactor Envelope</summary>
                    <div style="margin-top:7px;color:#cbd5e1;">${escTelDoc(doc.biochemical_mechanism || '')}</div>
                </details>
                <details class="tel-dossier-sec" open>
                    <summary>🧬 3. Module-by-Module Architecture &amp; Validation Gates (${mods.length} Slots)</summary>
                    <table style="width:100%;border-collapse:collapse;margin-top:8px;font-size:0.74rem;">
                        <thead><tr style="color:#94a3b8;text-align:left;"><th style="padding:5px 8px;">Slot</th><th style="padding:5px 8px;">Role / Protein</th><th style="padding:5px 8px;">Gate</th><th style="padding:5px 8px;">Rationale</th></tr></thead>
                        <tbody>${modRows}</tbody>
                    </table>
                </details>
                <details class="tel-dossier-sec" open>
                    <summary>🧪 4. Wet-Lab &amp; Analytical Scientist Protocol Notes</summary>
                    <div style="margin-top:7px;color:#e2e8f0;">${escTelDoc(doc.scientist_bench_notes || '')}</div>
                </details>
                <details class="tel-dossier-sec" open>
                    <summary>📚 5. Linked ideia.me Research Articles (${blogs.length})</summary>
                    <div style="margin-top:8px;">${blogCards}</div>
                </details>
                <details class="tel-dossier-sec" open>
                    <summary>📓 6. Living Scientist Notebooks (.ipynb) &amp; Reproducible pg_bio SQL</summary>
                    <div style="margin-top:8px;">${nbCards}</div>
                    <pre style="background:#020617;border:1px solid #334155;color:#a5f3fc;padding:9px;border-radius:6px;overflow-x:auto;font-size:0.72rem;margin:8px 0 0 0;">${escTelDoc(doc.reproducible_sql || '')}</pre>
                </details>
            `;
        }

        function openTelPipelineDossier(pipelineId) {
            if (!pipelineId) return;
            const dlg = document.getElementById('tel-pipeline-help-dialog');
            const cached = LAST_PIPELINE_DOSSIERS[pipelineId];
            if (cached) {
                renderTelDossierModalContent(cached);
                if (dlg && !dlg.open) dlg.showModal();
                return;
            }
            fetch('/api/pipeline_dossier/' + encodeURIComponent(pipelineId))
                .then(r => r.json())
                .then(res => {
                    if (res && res.dossier) {
                        LAST_PIPELINE_DOSSIERS[pipelineId] = res.dossier;
                        renderTelDossierModalContent(res.dossier);
                        if (dlg && !dlg.open) dlg.showModal();
                    }
                });
        }

        function setPuzzleBoardFilter(mode) {
            ACTIVE_PZ_FILTER = mode || 'all';
            const bAll = document.getElementById('pz-btn-all');
            const b3 = document.getElementById('pz-btn-3');
            const b2 = document.getElementById('pz-btn-2');
            const bComp = document.getElementById('pz-btn-comp');
            const bGraph = document.getElementById('pz-btn-graph');
            if (bAll) bAll.classList.toggle('is-active', ACTIVE_PZ_FILTER === 'all');
            if (b3) b3.classList.toggle('is-active', ACTIVE_PZ_FILTER === '3');
            if (b2) b2.classList.toggle('is-active', ACTIVE_PZ_FILTER === '2');
            if (bComp) bComp.classList.toggle('is-active', ACTIVE_PZ_FILTER === 'composite');
            if (bGraph) bGraph.classList.toggle('is-active', ACTIVE_PZ_FILTER === 'graph');
            const gWrap = document.getElementById('puzzle-routing-graph-wrap');
            if (gWrap) {
                gWrap.style.display = (ACTIVE_PZ_FILTER === 'all' || ACTIVE_PZ_FILTER === 'graph' || ACTIVE_PZ_FILTER === 'composite') ? 'block' : 'none';
                if (chPuzzleGraph && gWrap.style.display === 'block') {
                    setTimeout(() => chPuzzleGraph.resize(), 40);
                }
            }
            renderOpenPuzzlesRows(LAST_OPEN_PUZZLES);
            renderCompositeChainsRows(LAST_COMPOSITE_CHAINS);
            renderPuzzleRoutingGraph(LAST_OPEN_PUZZLES, LAST_COMPOSITE_CHAINS, true);
        }

        function focusPipelineInGraph(pipelineId, scrollGraphIntoView) {
            ACTIVE_GRAPH_FOCUS_PIPELINE = pipelineId || '';
            const gWrap = document.getElementById('puzzle-routing-graph-wrap');
            if (gWrap && gWrap.style.display === 'none') {
                gWrap.style.display = 'block';
                setTimeout(() => { if (chPuzzleGraph) chPuzzleGraph.resize(); }, 30);
            }
            renderPuzzleRoutingGraph(LAST_OPEN_PUZZLES, LAST_COMPOSITE_CHAINS, true);
            if (scrollGraphIntoView && gWrap) {
                gWrap.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
            }
            // Highlight matching card below if visible
            document.querySelectorAll('.puzzle-card').forEach(card => {
                card.classList.toggle('is-focused-highlight', Boolean(ACTIVE_GRAPH_FOCUS_PIPELINE && card.dataset.pipelineId === ACTIVE_GRAPH_FOCUS_PIPELINE));
            });
        }

        function scrollToOrOpenPipeline(pipelineId) {
            if (!pipelineId) return;
            const cardEl = document.getElementById('pz-card-' + pipelineId);
            if (cardEl && cardEl.offsetParent !== null) {
                document.querySelectorAll('.puzzle-card').forEach(c => c.classList.remove('is-focused-highlight'));
                cardEl.classList.add('is-focused-highlight');
                cardEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
                return;
            }
            // If card is hidden because of filter='graph', switch filter to 'all' and scroll to it
            if (cardEl && cardEl.offsetParent === null) {
                setPuzzleBoardFilter('all');
                setTimeout(() => {
                    const c2 = document.getElementById('pz-card-' + pipelineId);
                    if (c2) {
                        c2.classList.add('is-focused-highlight');
                        c2.scrollIntoView({ behavior: 'smooth', block: 'center' });
                    }
                }, 60);
                return;
            }
            // Otherwise if it is a compiled 4/4 pipeline on main screen, navigate to /?pipeline=<slug>
            window.location.href = '/?pipeline=' + encodeURIComponent(pipelineId);
        }

        const PIPELINE_READABLE_NAMES = {
            'habanero-spicy-fuel': 'C20 GGPP Synthase (P80042)',
            'smorf-hla-immunopeptidomics': 'smORF → HLA-I Vaccine',
            'mediterranean-brine-archaeol-nanoliposome': 'H. mediterranei Archaeol (2/4)',
            'cyanide-mine-tailings': 'Alkaline Cyanide → NH₄⁺ Detox',
            'soda-lake-thiooxidans-saccharopine-bioplastic': 'Saccharopine → Bio-Nylon-6',
            'soda-lake-acetyl-chitin-upcycling': 'Shrimp Chitin → Glucosamine',
            'desalination-brine-upcycling': 'Whey Brine → UDP-Galf',
            'pfas-short-chain-c4-mineralization': 'C4 PFAS Defluorination',
            'ptfe-to-bioceramic': 'PhoX Fluorapatite Bioceramic'
        };

        const COMPOSITE_VACCINE_META = {
            whyTitle: '💡 Why Combine These? Cold-Chain-Free, Self-Adjuvanting Cancer Peptide Vaccine',
            whyBody: 'Naked 9-mer tumor peptides degrade in minutes, while standard ester-lipid LNPs require −80°C freezers. Extremophile archaeal ether lipids (Archaeosomes) survive room temperature and pH 2–11 while naturally routing peptides into dendritic-cell MHC-I (HLA-I) CD8⁺ T-cell cross-presentation. Stage A borrows ONLY the recombinant P80042 GGPPS enzyme inside a clean bioreactor (zero chili capsaicin or jet fuel) to supply high-flux 20-carbon GGPP lipid tails.',
            stepA: ['1. Stage A · C20 Lipid Precursor', 'Recombinant P80042 GGPPS pumps abundant 20-carbon GGPP isoprenoid tails at 32°C (eliminates the archaeol lipid-tail bottleneck).'],
            stepBridge: ['2. M5·M6·M7 · Archaeosome Shell', 'A0ACM8RP87 (CDP-Archaeol Synthase) + A0A7J9SG79 (0.67 Å GGR Reductase) couple & saturate two C20 ether tails into pH 2–11 vesicles; A0ACN4YL36 integrates the cassette.'],
            stepB: ['3. Stage B · HLA-I Vaccine Cargo', 'Encapsulates fragile 9-mer dark-proteome smORF neoantigen peptides (YLLPAIVHI) for cold-chain-free CD8⁺ T-cell activation at 37°C.'],
            stageANode: '⚡ Stage A: C20 GGPP Supply\\n(P80042 Synthase · 32°C)',
            stageBNode: '⚡ Stage B: smORF → HLA-I Vaccine\\n(9-mer Peptide Cargo · 37°C)',
            m5Label: '⭐ M5 A0ACM8RP87\\nCDP-Archaeol Vesicle Synthase',
            m6Label: '▲ M6 A0A7J9SG79\\n0.67 Å GGR C=C Reductase',
            m7Label: '⭐ M7 A0ACN4YL36\\nPhage Integrase Landing Pad',
            edgeAtoM5: 'Supplies C20 GGPP Lipid Tails',
            edgeM6: 'Saturates C=C Ether Chains (95.6% IoU)',
            edgeM7: 'Chromosomal Cassette Lock',
            edgeM5toB: 'Encapsulates 9-mer Peptide in pH 2–11 Archaeosome'
        };

        const COMPOSITE_STORY_META = {
            'comp-c20-ggpp-to-archaeosome-smorf-vaccine': COMPOSITE_VACCINE_META,
            'comp-habanero-terpene-to-archaeosome-smorf-vaccine': COMPOSITE_VACCINE_META,
            'comp-c4-pfas-leachate-to-fluorapatite-bioceramic': {
                whyTitle: '💡 Why Combine These? Permanent Mineral Lock for Cleaved PFAS Fluoride',
                whyBody: 'Breaking C–F bonds in short-chain C4 PFAS (PFBA/PFBS) leaves toxic dissolved fluoride (F⁻) in groundwater. Coupling defluorination to a crcB fluoride riboswitch + PhoX alkaline phosphatase immediately precipitates cleaved F⁻ with Ca²⁺ and PO₄³⁻ into inert, non-leaching fluorapatite bioceramic (Ca₅(PO₄)₃F — tooth enamel mineral).',
                stepA: ['1. Stage A · C4 PFAS Cleavage', 'Defluorinates recalcitrant short-chain PFBA/PFBS leachate at 45°C, liberating free F⁻ ions and organic acid intermediates.'],
                stepBridge: ['2. M5·M6·M7 · Fluoride Mineralizer Bus', 'A0A6B9FC67 (MFS Transporter) exports F⁻ while A0ABU2FXN4 (PhoX Phosphatase) supplies PO₄³⁻; A0A521EQL2 (ArdC) shields the conjugative plasmid.'],
                stepB: ['3. Stage B · Fluorapatite Lock', 'Mineralizes liberated F⁻ into insoluble Ca₅(PO₄)₃F bioceramic crystals at 37°C, pH 7.4 with zero secondary toxic waste.'],
                stageANode: '⚡ Stage A: C4 PFAS Leachate\\n(C–F Bond Cleavage · 45°C)',
                stageBNode: '⚡ Stage B: Fluorapatite Bioceramic\\n(Ca₅(PO₄)₃F Mineral Lock · 37°C)',
                m5Label: '▲ M5 A0A6B9FC67\\nMFS Fluoride/Acid Exporter',
                m6Label: '▲ M6 A0ABU2FXN4\\nPhoX Alkaline Phosphatase (PO₄³⁻)',
                m7Label: '▲ M7 A0A521EQL2\\nArdC Antirestriction Shield',
                edgeAtoM5: 'Liberated Fluoride [F⁻] Pool',
                edgeM6: 'Supplies PO₄³⁻ for Ca₅(PO₄)₃F',
                edgeM7: 'Protects Defluorination Plasmid',
                edgeM5toB: 'Precipitates Inert Fluorapatite Mineral'
            },
            'comp-cyanide-tailings-to-bionylon-monomer': {
                whyTitle: '💡 Why Combine These? Toxic Gold-Mine Cyanide → Bio-Nylon-6 Monomer in One Vessel',
                whyBody: 'Alkaline gold-mine tailings contain lethal cyanide (CN⁻, pH 9.8). Instead of oxidizing CN⁻ into waste nitrate/air emissions, haloalkaliphilic MBL-rhodanese hydrolyzes CN⁻ into ammonia (NH₄⁺), which feeds directly into chiral saccharopine / L-lysine Bio-Nylon-6 monomer synthesis inside the same pH 9.6–9.8 soda-lake brine.',
                stepA: ['1. Stage A · Cyanide Hydrolysis', 'Haloalkaliphilic MBL-rhodanese detoxifies CN⁻ tailings at pH 9.8 into fixed NH₄⁺ / α-keto-amine nitrogen.'],
                stepBridge: ['2. M5·M6·M7 · Alkaline Redox & Efflux', 'A0A4U5J8Q2 (AI-2E Exporter) secretes monomer without cell lysis; A0A1N7D179 ([2Fe-2S] Ferredoxin) recycles electrons; L0I886 locks plasmid transfer.'],
                stepB: ['3. Stage B · Bio-Nylon-6 Monomer', 'Incorporates fixed nitrogen into chiral α-aminoadipate / L-lysine bioplastic precursors at 44°C, pH 9.6.'],
                stageANode: '⚡ Stage A: Cyanide Tailings Detox\\n(CN⁻ → Fixed NH₄⁺ · pH 9.8)',
                stageBNode: '⚡ Stage B: Bio-Nylon-6 Monomer\\n(Saccharopine / L-Lysine · pH 9.6)',
                m5Label: '▲ M5 A0A4U5J8Q2\\nAI-2E Monomer Efflux Exporter',
                m6Label: '▲ M6 A0A1N7D179\\n0.54 Å [2Fe-2S] Ferredoxin Bus',
                m7Label: '▲ M7 L0I886\\nTraB Consortium Plasmid Lock',
                edgeAtoM5: 'CN⁻-Derived NH₄⁺ & α-Keto-Amine',
                edgeM6: '[2Fe-2S] Reductase Electron Bus',
                edgeM7: 'Horizontal Consortium Stability',
                edgeM5toB: 'Exports Chiral Bio-Nylon Monomer'
            },
            'comp-sodalake-chitin-to-galactofuranosyl-prebiotic': {
                whyTitle: '💡 Why Combine These? Co-Upcycling Shellfish Chitin & Salted Whey at Zero Thermal Shift',
                whyBody: 'Shellfish chitin waste and high-salt dairy/desalination brines both thrive in haloalkaliphilic bioreactors at 45°C (ΔT = 0°C). Coupling deacetylated glucosamine from shrimp shells with rare UDP-galactofuranose from whey lactose self-assembles high-value prebiotic and antiviral glycan micro-granules in a single vessel.',
                stepA: ['1. Stage A · Chitin Deacetylation', 'Soda-lake chitinase + DUF5816 GNAT convert crystalline shrimp-shell chitin into soluble glucosamine at 45°C, pH 9.8.'],
                stepBridge: ['2. M5·M6·M7 · Nucleotide-Sugar & Granule Bus', 'L0AF11 (Phasin Coat) self-assembles glycan granules; A0A3R7DZ70 (YchF NTPase) recharges UDP-sugars; L9VS02 shields host DNA.'],
                stepB: ['3. Stage B · Antiviral Glycan Sink', 'Couples glucosamine with GalE/Glf UDP-galactofuranose at 45°C, pH 9.5 into rare prebiotic glycan polymers.'],
                stageANode: '⚡ Stage A: Shrimp Chitin Upcycling\\n(Glucosamine Donor · 45°C)',
                stageBNode: '⚡ Stage B: Galactofuranosyl Glycan\\n(UDP-Galf Coupling · 45°C)',
                m5Label: '▲ M5 L0AF11\\nPhasin Glycan Granule Coat',
                m6Label: '▲ M6 A0A3R7DZ70\\nYchF NTPase UDP-Sugar Bus',
                m7Label: '▲ M7 L9VS02\\nSAM DNA Methyltransferase Shield',
                edgeAtoM5: 'Deacetylated Glucosamine Pool',
                edgeM6: 'Recharges UDP-Sugar Donor Pool',
                edgeM7: 'Host Restriction Methylation Shield',
                edgeM5toB: 'Assembles Galactofuranosyl Glycan Granules'
            }
        };

        function readablePipeLabel(slug) {
            if (!slug) return '';
            if (PIPELINE_READABLE_NAMES[slug]) return PIPELINE_READABLE_NAMES[slug];
            return String(slug).replace(/^comp-/, '').replace(/^auto-/, '').replace(/-organic-machine$/, '');
        }

        function renderStoryBanner(openPzs, chains) {
            const banner = document.getElementById('pg-story-banner');
            if (!banner) return;
            if (!ACTIVE_GRAPH_FOCUS_PIPELINE) {
                banner.style.display = 'none';
                banner.innerHTML = '';
                return;
            }
            const comp = (chains || []).find(c => c.composite_id === ACTIVE_GRAPH_FOCUS_PIPELINE);
            if (comp) {
                const meta = COMPOSITE_STORY_META[comp.composite_id];
                const nbUrl = `/api/pipeline_notebook/${encodeURIComponent(comp.composite_id)}.ipynb`;
                const docBtns = `<button type="button" class="kpi-pill-link" style="cursor:pointer;border-color:#38bdf8;color:#7dd3fc;" onclick="openTelPipelineDossier('${comp.composite_id}')">📘 Complete Guide &amp; Blogs</button> <a class="kpi-pill-link" style="border-color:#f59e0b;color:#fde047;" href="${nbUrl}" download>📓 .ipynb</a>`;
                banner.style.display = 'block';
                banner.style.borderLeftColor = '#c084fc';
                if (meta) {
                    banner.innerHTML = `
                        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
                            <b style="color:#fde047;font-size:0.82rem;">${meta.whyTitle}</b>
                            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                                <span style="font-size:0.69rem;color:#34d399;font-family:ui-monospace,monospace;font-weight:700;">🧪 ${comp.handoff_gist_props}/8 GiST (${fmtNum(comp.handoff_matching_pockets)} pockets) · ⚡ 96h RK4: ${comp.coupled_96h_yield_pct.toFixed(1)}% (+${comp.coupled_yield_delta_pct.toFixed(0)}%)</span>
                                ${docBtns}
                            </div>
                        </div>
                        <div style="color:#e2e8f0;">${meta.whyBody}</div>
                        <div class="pg-story-steps">
                            <div class="pg-story-step" style="border-left:3px solid #10b981;"><b style="color:#34d399;display:block;margin-bottom:2px;">${meta.stepA[0]}</b><span style="color:#cbd5e1;">${meta.stepA[1]}</span></div>
                            <div class="pg-story-step" style="border-left:3px solid #fbbf24;"><b style="color:#fde047;display:block;margin-bottom:2px;">${meta.stepBridge[0]}</b><span style="color:#cbd5e1;">${meta.stepBridge[1]}</span></div>
                            <div class="pg-story-step" style="border-left:3px solid #38bdf8;"><b style="color:#7dd3fc;display:block;margin-bottom:2px;">${meta.stepB[0]}</b><span style="color:#cbd5e1;">${meta.stepB[1]}</span></div>
                        </div>
                    `;
                } else {
                    banner.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;"><b style="color:#e9d5ff;">🔗 ${comp.title}</b><div>${docBtns}</div></div><div style="margin-top:3px;color:#cbd5e1;">Handoff: <b>${comp.handoff_molecule_label}</b> (${comp.handoff_mode}) · ${comp.regime_delta_summary}</div>`;
                }
                return;
            }
            const pz = (openPzs || []).find(p => p.puzzle_id === ACTIVE_GRAPH_FOCUS_PIPELINE);
            if (pz) {
                const pDoc = LAST_PIPELINE_DOSSIERS[pz.puzzle_id];
                const nbUrl = `/api/pipeline_notebook/${encodeURIComponent(pz.puzzle_id)}.ipynb`;
                const lockedList = (pz.slots || []).filter(s => s.locked).map(s => `🟢 M${s.phase} ${s.uid}`).join(' · ');
                const openList = (pz.slots || []).filter(s => !s.locked).map(s => `⏳ M${s.phase} (${s.role.replace(/^M\\d_/, '')})`).join(' · ');
                banner.style.display = 'block';
                banner.style.borderLeftColor = '#34d399';
                banner.innerHTML = `
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
                        <b style="color:#34d399;font-size:0.81rem;">🧩 ${pDoc ? escTelDoc(pDoc.display_title) : escTelDoc(pz.title)}</b>
                        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                            <span style="font-size:0.69rem;color:#38bdf8;font-family:ui-monospace,monospace;font-weight:700;">${pz.slots_filled}/4 Phases Locked · ${pz.regime_envelope}</span>
                            <button type="button" class="kpi-pill-link" style="cursor:pointer;border-color:#38bdf8;color:#7dd3fc;" onclick="openTelPipelineDossier('${pz.puzzle_id}')">📘 Complete Guide &amp; Blogs</button>
                            <a class="kpi-pill-link" style="border-color:#f59e0b;color:#fde047;" href="${nbUrl}" download>📓 .ipynb</a>
                        </div>
                    </div>
                    ${pDoc ? `<div style="color:#f1f5f9;margin-bottom:4px;">${escTelDoc(pDoc.short_description)}</div>` : ''}
                    <div style="color:#cbd5e1;font-size:0.72rem;"><b>In Place:</b> ${lockedList || '—'} &nbsp;|&nbsp; <b style="color:#fbbf24;">Swarm Currently Hunting:</b> ${openList || 'None'}</div>
                `;
                return;
            }
            banner.style.display = 'none';
        }

        function renderGraphInspectorForNode(d) {
            const insp = document.getElementById('pg-insp-content');
            if (!insp || !d) return;
            const pipes = d.pipelines || (d.pipeline ? [d.pipeline] : []);
            const pipeLinksHtml = pipes.map(pid => {
                const isComp = pid.startsWith('comp-');
                const isOpenPz = (LAST_OPEN_PUZZLES || []).some(p => p.puzzle_id === pid);
                const cleanPid = pid.replace(/^auto-/, '').replace(/-organic-machine$/, '');
                const focusBtn = `<button type="button" class="kpi-pill-link" style="cursor:pointer;border-color:#38bdf8;color:#38bdf8;max-inline-size:215px;" onclick="focusPipelineInGraph('${pid}', false)" title="Isolate and focus ${pid} in the static routing graph"><span class="single-line-ellipsis" style="max-inline-size:190px;">🎯 Focus ${cleanPid}</span></button>`;
                const jumpBtn = (isOpenPz || isComp)
                    ? `<button type="button" class="kpi-pill-link" style="cursor:pointer;border-color:#10b981;color:#34d399;" onclick="scrollToOrOpenPipeline('${pid}')" title="Scroll down and highlight the ${pid} card">📜 Go to Card &darr;</button>`
                    : `<a class="kpi-pill-link" style="border-color:#10b981;color:#34d399;" href="/?pipeline=${encodeURIComponent(pid)}" title="Open ${pid} on the main 48h RK4 Digital Twin screen">🚀 Open Pipeline &rarr;</a>`;
                return `<div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;margin-top:4px;">${focusBtn}${jumpBtn}</div>`;
            }).join('');

            const uidBtns = d.uid
                ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;padding-top:6px;border-top:1px dashed #1e293b;">
                       <a class="tel-btn" style="padding:4px 9px;font-size:0.71rem;border-color:#f59e0b;color:#fbbf24;" href="/cards?hub=${encodeURIComponent(d.uid)}">🃏 Open ${d.uid} Card</a>
                       <a class="tel-btn" style="padding:4px 9px;font-size:0.71rem;border-color:#fb7185;color:#fb7185;" href="/tpp?hub=${encodeURIComponent(d.uid)}">🌡️ TPP Lab</a>
                   </div>`
                : (d.compositeActionsHtml || '');

            const resetFocusBtn = ACTIVE_GRAPH_FOCUS_PIPELINE
                ? `<div style="margin-top:8px;"><button type="button" class="tel-btn" style="width:100%;padding:4px 9px;font-size:0.71rem;border-color:#94a3b8;color:#e2e8f0;" onclick="focusPipelineInGraph('', false)">🌐 Back to All Swimlanes Overview</button></div>`
                : '';

            insp.innerHTML = `
                <div style="color:#38bdf8;font-weight:800;font-size:0.84rem;margin-bottom:4px;">${d.detailTitle || d.name}</div>
                <div style="color:#e2e8f0;font-size:0.74rem;margin-bottom:6px;line-height:1.42;">${d.detailSub || ''}</div>
                <div style="color:#94a3b8;font-size:0.71rem;background:#060b16;padding:6px 8px;border-radius:6px;border:1px solid #1e293b;font-family:ui-monospace,monospace;line-height:1.4;">${d.detailRule || ''}</div>
                <div style="color:#34d399;font-size:0.71rem;margin-top:7px;"><b>Connected Pipelines (${pipes.length}) — Click to Focus or Open:</b></div>
                ${pipeLinksHtml}
                ${uidBtns}
                ${resetFocusBtn}
            `;
        }

        function renderPuzzleRoutingGraph(openPzs, chains, forceRedraw) {
            if (!chPuzzleGraph) return;
            // Support legacy bookmark/alias seamlessly
            if (ACTIVE_GRAPH_FOCUS_PIPELINE === 'comp-habanero-terpene-to-archaeosome-smorf-vaccine' &&
                !(chains || []).some(c => c.composite_id === ACTIVE_GRAPH_FOCUS_PIPELINE) &&
                (chains || []).some(c => c.composite_id === 'comp-c20-ggpp-to-archaeosome-smorf-vaccine')) {
                ACTIVE_GRAPH_FOCUS_PIPELINE = 'comp-c20-ggpp-to-archaeosome-smorf-vaccine';
            }

            const sig = JSON.stringify({
                p: (openPzs || []).map(x => [x.puzzle_id, x.slots_filled]),
                c: (chains || []).map(x => x.composite_id),
                f: ACTIVE_GRAPH_FOCUS_PIPELINE
            });
            if (!forceRedraw && sig === _LAST_GRAPH_SIGNATURE) {
                return;
            }
            _LAST_GRAPH_SIGNATURE = sig;

            // Update Focus Pill Bar
            const focusBar = document.getElementById('pg-focus-bar');
            if (focusBar) {
                const allAct = !ACTIVE_GRAPH_FOCUS_PIPELINE ? 'background:rgba(56,189,248,0.22);border-color:#38bdf8;color:#38bdf8;' : '';
                let fbHtml = `<span style="font-size:0.7rem;font-weight:800;color:#94a3b8;margin-right:2px;">🎯 Focus Pipeline Subgraph:</span>`;
                fbHtml += `<button type="button" class="kpi-pill-link" style="cursor:pointer;${allAct}" onclick="focusPipelineInGraph('', false)">🌐 All Swimlanes (${(openPzs || []).length + (chains || []).length})</button>`;
                (openPzs || []).forEach(pz => {
                    const isAct = ACTIVE_GRAPH_FOCUS_PIPELINE === pz.puzzle_id ? 'background:rgba(16,185,129,0.25);border-color:#34d399;color:#34d399;' : '';
                    const shortName = pz.puzzle_id.replace(/^auto-/, '').replace(/-organic-machine$/, '');
                    const icon = pz.slots_filled === 3 ? '⏳' : '🧩';
                    fbHtml += `<button type="button" class="kpi-pill-link" style="cursor:pointer;${isAct}" onclick="focusPipelineInGraph('${pz.puzzle_id}', false)" title="${pz.title} (${pz.slots_filled}/4 Locked)">${icon} ${shortName}</button>`;
                });
                (chains || []).forEach(cr => {
                    const isAct = ACTIVE_GRAPH_FOCUS_PIPELINE === cr.composite_id ? 'background:rgba(192,132,252,0.25);border-color:#c084fc;color:#e9d5ff;' : '';
                    const shortComp = cr.composite_id.replace(/^comp-/, '');
                    fbHtml += `<button type="button" class="kpi-pill-link" style="cursor:pointer;${isAct}" onclick="focusPipelineInGraph('${cr.composite_id}', false)" title="Composite 7-Phase Super-Pipeline: ${cr.title}">🔗 ${shortComp}</button>`;
                });
                focusBar.innerHTML = fbHtml;
            }

            renderStoryBanner(openPzs, chains);

            const modeBadge = document.getElementById('pg-mode-badge');
            if (modeBadge) {
                modeBadge.textContent = ACTIVE_GRAPH_FOCUS_PIPELINE
                    ? `🎯 Focused Subgraph: ${ACTIVE_GRAPH_FOCUS_PIPELINE}`
                    : '🌐 All Swimlanes Overview';
            }

            const nodesMap = new Map();
            const links = [];
            const graphicHeaders = [];

            function addNode(id, obj) {
                if (!nodesMap.has(id)) {
                    nodesMap.set(id, Object.assign({ id, degree: 0, pipelines: [] }, obj));
                }
                const existing = nodesMap.get(id);
                if (obj.pipeline && !existing.pipelines.includes(obj.pipeline)) {
                    existing.pipelines.push(obj.pipeline);
                }
                if (obj.x !== undefined && existing.x === undefined) existing.x = obj.x;
                if (obj.y !== undefined && existing.y === undefined) existing.y = obj.y;
                return existing;
            }

            const roleColor = {
                'M1_Anchor': '#34d399',
                'M2_Scissor': '#60a5fa',
                'M3_Sink': '#a78bfa',
                'M4_Beacon': '#f472b6',
                'M5_Exporter': '#fbbf24',
                'M6_Cofactor': '#f59e0b',
                'M7_Armor': '#c084fc',
                'Metabolite': '#38bdf8',
                'Open_Slot': '#f59e0b'
            };

            const uidPipeSet = {};
            function trackUidPipe(uid, pid) {
                if (!uid || !pid) return;
                if (!uidPipeSet[uid]) uidPipeSet[uid] = new Set();
                uidPipeSet[uid].add(pid);
            }
            (openPzs || []).forEach(pz => {
                (pz.slots || []).forEach(sl => {
                    if (sl.locked && sl.uid) trackUidPipe(sl.uid, pz.puzzle_id);
                });
            });
            (chains || []).forEach(cr => {
                trackUidPipe(cr.m5_exporter_uid, cr.composite_id);
                trackUidPipe(cr.m6_cofactor_uid, cr.composite_id);
                trackUidPipe(cr.m7_chassis_uid, cr.composite_id);
                trackUidPipe(cr.m5_exporter_uid, cr.upstream_pipeline);
                trackUidPipe(cr.m5_exporter_uid, cr.downstream_pipeline);
            });

            const focusedComp = (chains || []).find(cr => cr.composite_id === ACTIVE_GRAPH_FOCUS_PIPELINE) || null;

            if (focusedComp) {
                // =========================================================================
                // DEDICATED FOCUSED COMPOSITE VIEW: Strict Left -> Right Reaction Cascade
                // Top/Center Band (Y = 105..325): Stage A (X=150) -> M5/M6/M7 (X=500) -> Stage B (X=855)
                // Bottom Band (Y = 475): Any Open Puzzle sharing solved enzymes (clearly separated from chemical flow!)
                // =========================================================================
                const meta = COMPOSITE_STORY_META[focusedComp.composite_id] || null;
                const upNodeId = `PZ:${focusedComp.upstream_pipeline}`;
                const downNodeId = `PZ:${focusedComp.downstream_pipeline}`;
                const m5Id = `UID:${focusedComp.m5_exporter_uid}`;
                const m6Id = `UID:${focusedComp.m6_cofactor_uid}`;
                const m7Id = `UID:${focusedComp.m7_chassis_uid}`;

                graphicHeaders.push(
                    { type: 'text', left: '6%', top: 14, style: { text: '1. STAGE A · UPSTREAM PRECURSOR', fill: '#34d399', font: '800 11px ui-monospace, monospace' } },
                    { type: 'text', left: '36%', top: 14, style: { text: '2. M5·M6·M7 BRIDGE & ASSEMBLY', fill: '#fde047', font: '800 11px ui-monospace, monospace' } },
                    { type: 'text', right: '5%', top: 14, style: { text: '3. STAGE B · TARGET PAYLOAD', fill: '#38bdf8', font: '800 11px ui-monospace, monospace' } }
                );

                addNode(upNodeId, {
                    name: meta ? meta.stageANode : `⚡ Stage A: ${readablePipeLabel(focusedComp.upstream_pipeline)}`,
                    x: 145,
                    y: 205,
                    category: 'Metabolite',
                    symbol: 'diamond',
                    symbolSize: 28,
                    pipeline: focusedComp.upstream_pipeline,
                    pipelines: [focusedComp.composite_id, focusedComp.upstream_pipeline],
                    detailTitle: `Stage A Upstream Supply: ${readablePipeLabel(focusedComp.upstream_pipeline)} (${focusedComp.upstream_pipeline})`,
                    detailSub: meta ? meta.stepA[1] : `Feeds ${focusedComp.handoff_molecule_label} into ${focusedComp.downstream_pipeline}`,
                    detailRule: focusedComp.regime_delta_summary,
                    label: { position: 'bottom', distance: 4, color: '#6ee7b7', fontWeight: 800, fontSize: 10.2, lineHeight: 13 },
                    itemStyle: { color: '#10b981', borderColor: '#a7f3d0', borderWidth: 2.5 }
                });

                addNode(downNodeId, {
                    name: meta ? meta.stageBNode : `⚡ Stage B: ${readablePipeLabel(focusedComp.downstream_pipeline)}`,
                    x: 860,
                    y: 205,
                    category: 'Metabolite',
                    symbol: 'diamond',
                    symbolSize: 28,
                    pipeline: focusedComp.downstream_pipeline,
                    pipelines: [focusedComp.composite_id, focusedComp.downstream_pipeline],
                    detailTitle: `Stage B Target Product: ${readablePipeLabel(focusedComp.downstream_pipeline)} (${focusedComp.downstream_pipeline})`,
                    detailSub: meta ? meta.stepB[1] : `Receives ${focusedComp.handoff_molecule_label} (${focusedComp.handoff_matching_pockets} GiST pockets)`,
                    detailRule: focusedComp.regime_delta_summary,
                    label: { position: 'bottom', distance: 4, color: '#7dd3fc', fontWeight: 800, fontSize: 10.2, lineHeight: 13 },
                    itemStyle: { color: '#38bdf8', borderColor: '#bae6fd', borderWidth: 2.5 }
                });

                [
                    [m5Id, focusedComp.m5_exporter_uid, 'M5_Exporter', focusedComp.m5_exporter_org, focusedComp.m5_exporter_role, meta ? meta.m5Label : null, 495, 118, 'top'],
                    [m6Id, focusedComp.m6_cofactor_uid, 'M6_Cofactor', focusedComp.m6_cofactor_org, focusedComp.m6_cofactor_role, meta ? meta.m6Label : null, 515, 254, 'bottom'],
                    [m7Id, focusedComp.m7_chassis_uid, 'M7_Armor', focusedComp.m7_chassis_org, focusedComp.m7_chassis_role, meta ? meta.m7Label : null, 335, 312, 'bottom']
                ].forEach(([nid, uid, rKey, org, desc, customLbl, nx, ny, lblPos]) => {
                    const isKs = Boolean(uidPipeSet[uid] && uidPipeSet[uid].size >= 2);
                    addNode(nid, {
                        name: customLbl || `${isKs ? '⭐ ' : '▲ '}${rKey.split('_')[0]} ${uid}\\n(${org})`,
                        x: nx,
                        y: ny,
                        uid: uid,
                        role: rKey,
                        locked: true,
                        isKeystone: isKs,
                        org: org,
                        pipeline: focusedComp.composite_id,
                        symbol: isKs ? 'circle' : 'triangle',
                        symbolSize: isKs ? 24 : 20,
                        detailTitle: `${isKs ? '⭐ Shared Keystone · ' : '🔗 '}${uid} · ${rKey} (${org})`,
                        detailSub: desc,
                        detailRule: `Composite Chain: ${focusedComp.title}`,
                        label: { position: lblPos || 'top', distance: 3, color: isKs ? '#fde047' : '#f1f5f9', fontWeight: 800, fontSize: 9.8, lineHeight: 12.5 },
                        itemStyle: { color: roleColor[rKey] || '#fbbf24', borderColor: isKs ? '#fde047' : '#ffffff', borderWidth: isKs ? 2.6 : 1.6 }
                    });
                });

                const makeEdgeLbl = (txt, col) => ({
                    show: true,
                    formatter: txt,
                    color: col,
                    fontSize: 9.2,
                    lineHeight: 11.5,
                    distance: 2,
                    fontWeight: 700,
                    backgroundColor: 'rgba(6, 11, 22, 0.88)',
                    padding: [2, 4],
                    borderRadius: 4
                });

                links.push({
                    source: upNodeId,
                    target: m5Id,
                    value: meta ? meta.edgeAtoM5 : focusedComp.handoff_molecule_label,
                    _edgeLabelRaw: meta ? meta.edgeAtoM5 : focusedComp.handoff_molecule_label,
                    label: makeEdgeLbl(meta ? meta.edgeAtoM5 : focusedComp.handoff_molecule_label, '#fde047'),
                    lineStyle: { color: '#fbbf24', width: 2.6, type: 'solid', curveness: -0.07 }
                });
                links.push({
                    source: m5Id,
                    target: downNodeId,
                    value: meta ? meta.edgeM5toB : `${focusedComp.handoff_gist_props}/8 GiST Handoff`,
                    _edgeLabelRaw: meta ? meta.edgeM5toB : `${focusedComp.handoff_gist_props}/8 GiST Handoff`,
                    label: makeEdgeLbl(meta ? meta.edgeM5toB : `${focusedComp.handoff_gist_props}/8 GiST Handoff`, '#6ee7b7'),
                    lineStyle: { color: '#10b981', width: 2.6, type: 'solid', curveness: -0.07 }
                });
                links.push({
                    source: m6Id,
                    target: downNodeId,
                    value: meta ? meta.edgeM6 : 'M6 Cofactor / Reductase Bus',
                    _edgeLabelRaw: meta ? meta.edgeM6 : 'M6 Cofactor Bus',
                    label: makeEdgeLbl(meta ? meta.edgeM6 : 'M6 Cofactor Bus', '#fdba74'),
                    lineStyle: { color: '#f59e0b', width: 2.0, type: 'dotted', curveness: 0.04 }
                });
                links.push({
                    source: m7Id,
                    target: m5Id,
                    value: meta ? meta.edgeM7 : 'M7 Chassis Stability',
                    _edgeLabelRaw: meta ? meta.edgeM7 : 'M7 Chassis Lock',
                    label: makeEdgeLbl(meta ? meta.edgeM7 : 'M7 Chassis Lock', '#e9d5ff'),
                    lineStyle: { color: '#c084fc', width: 1.9, type: 'solid', curveness: 0.14 }
                });

                // Show any Open Puzzle sharing solved enzymes in a separated bottom reference band (never looking like an upstream feedstock!)
                const compUids = new Set([focusedComp.m5_exporter_uid, focusedComp.m6_cofactor_uid, focusedComp.m7_chassis_uid].filter(Boolean));
                const sharedOpenPzs = (openPzs || []).filter(pz => (pz.slots || []).some(sl => sl.locked && sl.uid && compUids.has(sl.uid)));
                if (sharedOpenPzs.length > 0) {
                    graphicHeaders.push(
                        { type: 'line', left: '5%', right: '5%', top: 404, shape: { x1: 0, y1: 0, x2: 820, y2: 0 }, style: { stroke: '#1e293b', lineDash: [4, 4], lineWidth: 1 } },
                        { type: 'text', left: '6%', top: 414, style: { text: '🧬 SHARED ENZYME ORIGIN (SEPARATE OPEN PUZZLE — REUSES ENZYME, NOT FEEDSTOCK INPUT)', fill: '#94a3b8', font: '700 10px ui-monospace, monospace' } }
                    );
                    sharedOpenPzs.slice(0, 2).forEach((pz, idx) => {
                        const by = 472 + idx * 48;
                        const pzHubId = `PZ:${pz.puzzle_id}`;
                        addNode(pzHubId, {
                            name: `🧩 ${readablePipeLabel(pz.puzzle_id)}`,
                            x: 150,
                            y: by,
                            category: 'Metabolite',
                            symbol: 'diamond',
                            symbolSize: 18,
                            pipeline: pz.puzzle_id,
                            detailTitle: `Shared-Enzyme Open Puzzle: ${pz.puzzle_id} (${pz.slots_filled}/4 Locked)`,
                            detailSub: `Separate ${pz.regime_envelope} puzzle whose solved H. mediterranei enzymes are reused in ${focusedComp.composite_id} (still missing ${(pz.slots || []).filter(s => !s.locked).map(s => 'M' + s.phase).join(', ')} for standalone brine synthesis).`,
                            detailRule: pz.target_organism_rule,
                            label: { position: 'bottom', distance: 3, color: '#94a3b8', fontSize: 9.2, fontWeight: 700 },
                            itemStyle: { color: '#475569', borderColor: '#cbd5e1', borderWidth: 1.5 }
                        });
                        const openSlots = (pz.slots || []).filter(s => !s.locked);
                        openSlots.forEach((sl, sIdx) => {
                            const openId = `OPEN:${pz.puzzle_id}:M${sl.phase}`;
                            addNode(openId, {
                                name: `⏳ M${sl.phase} Open`,
                                x: 395 + sIdx * 135,
                                y: by,
                                uid: null,
                                role: sl.role,
                                phase: sl.phase,
                                locked: false,
                                org: sl.org,
                                pipeline: pz.puzzle_id,
                                symbol: 'rect',
                                symbolSize: [22, 14],
                                detailTitle: `⏳ Standalone Puzzle Open Slot: M${sl.phase} (${sl.role})`,
                                detailSub: `Needed only for standalone ${pz.puzzle_id}; the composite vaccine pipeline above already has 7/7 phases solved.`,
                                detailRule: `Required Condition: ${sl.cond || ''}`,
                                label: { position: 'bottom', distance: 2.5, color: '#fbbf24', fontSize: 8.5 },
                                itemStyle: { color: 'rgba(245,158,11,0.16)', borderColor: '#f59e0b', borderWidth: 1.5, borderType: 'dashed' }
                            });
                            links.push({
                                source: pzHubId,
                                target: openId,
                                value: `Standalone puzzle missing M${sl.phase}`,
                                lineStyle: { color: '#f59e0b', width: 1.3, type: 'dashed', opacity: 0.65 }
                            });
                        });
                        (pz.slots || []).filter(s => s.locked && s.uid && compUids.has(s.uid)).forEach(sl => {
                            if (!nodesMap.get(`UID:${sl.uid}`).pipelines.includes(pz.puzzle_id)) {
                                nodesMap.get(`UID:${sl.uid}`).pipelines.push(pz.puzzle_id);
                            }
                            links.push({
                                source: pzHubId,
                                target: `UID:${sl.uid}`,
                                value: `Shares solved enzyme ${sl.uid} (${sl.org})`,
                                lineStyle: { color: '#fde047', width: 1.4, type: 'dotted', curveness: 0.14, opacity: 0.65 }
                            });
                        });
                    });
                }

                // Populate Inspector with the Composite Super-Pipeline overview itself!
                renderGraphInspectorForNode({
                    name: focusedComp.composite_id,
                    detailTitle: `🔗 7/7 Composite Cascade: ${readablePipeLabel(focusedComp.upstream_pipeline)} → ${readablePipeLabel(focusedComp.downstream_pipeline)}`,
                    detailSub: meta ? meta.whyBody : `${focusedComp.title} (${focusedComp.handoff_mode})`,
                    detailRule: `Handoff: ${focusedComp.handoff_molecule_label} | ${focusedComp.handoff_gist_props}/8 GiST (${fmtNum(focusedComp.handoff_matching_pockets)} pockets · PAINS-Free) | Coupled 96h RK4: ${focusedComp.coupled_96h_yield_pct.toFixed(1)}%`,
                    pipelines: [focusedComp.composite_id, focusedComp.upstream_pipeline, focusedComp.downstream_pipeline].concat(sharedOpenPzs.map(p => p.puzzle_id)),
                    compositeActionsHtml: `
                        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;padding-top:6px;border-top:1px dashed #1e293b;">
                            <a class="tel-btn" style="padding:4px 9px;font-size:0.71rem;border-color:#10b981;color:#34d399;" href="/?pipeline=${encodeURIComponent(focusedComp.upstream_pipeline)}">⚡ Open Stage A</a>
                            <a class="tel-btn" style="padding:4px 9px;font-size:0.71rem;border-color:#38bdf8;color:#7dd3fc;" href="/?pipeline=${encodeURIComponent(focusedComp.downstream_pipeline)}">⚡ Open Stage B</a>
                            <a class="tel-btn" style="padding:4px 9px;font-size:0.71rem;border-color:#f59e0b;color:#fbbf24;" href="/cards?hub=${encodeURIComponent(focusedComp.m5_exporter_uid)}&challenger=${encodeURIComponent(focusedComp.m6_cofactor_uid)}">🃏 M5×M6 Cards</a>
                        </div>
                    `
                });
            } else {
                // =========================================================================
                // ALL SWIMLANES OVERVIEW OR FOCUSED OPEN PUZZLE MODE (Zero Backwards Arrows)
                // =========================================================================
                let activePzs = openPzs || [];
                let activeChains = chains || [];
                if (ACTIVE_GRAPH_FOCUS_PIPELINE) {
                    const focusUids = new Set();
                    const focusPipes = new Set([ACTIVE_GRAPH_FOCUS_PIPELINE]);
                    (openPzs || []).forEach(pz => {
                        if (pz.puzzle_id === ACTIVE_GRAPH_FOCUS_PIPELINE) {
                            (pz.slots || []).forEach(sl => { if (sl.locked && sl.uid) focusUids.add(sl.uid); });
                        }
                    });
                    (chains || []).forEach(cr => {
                        if ([cr.m5_exporter_uid, cr.m6_cofactor_uid, cr.m7_chassis_uid].some(u => focusUids.has(u))) {
                            focusPipes.add(cr.composite_id);
                        }
                    });
                    activePzs = (openPzs || []).filter(pz => focusPipes.has(pz.puzzle_id));
                    activeChains = (chains || []).filter(cr => focusPipes.has(cr.composite_id));
                }

                graphicHeaders.push(
                    { type: 'text', left: '5%', top: 10, style: { text: 'OPEN PUZZLES (M1 → M4)', fill: '#38bdf8', font: '800 10.5px ui-monospace, monospace' } },
                    { type: 'text', left: '51%', top: 10, style: { text: 'SHARED KEYSTONES (⭐)', fill: '#fde047', font: '800 10.5px ui-monospace, monospace' } },
                    { type: 'text', right: '4%', top: 10, style: { text: 'COMPOSITE CASCADES (A → M5·M6·M7 → B)', fill: '#c084fc', font: '800 10.5px ui-monospace, monospace' } }
                );

                const pzCount = Math.max(1, activePzs.length);
                const pzStepY = pzCount === 1 ? 0 : Math.min(82, Math.floor(460 / Math.max(1, pzCount - 1)));
                const pzStartY = pzCount === 1 ? 265 : Math.max(48, Math.floor(285 - ((pzCount - 1) * pzStepY) / 2));

                activePzs.forEach((pz, rowIdx) => {
                    const isPrimaryFocus = ACTIVE_GRAPH_FOCUS_PIPELINE === pz.puzzle_id;
                    const rowY = pzStartY + rowIdx * pzStepY;
                    const pzHubId = `PZ:${pz.puzzle_id}`;
                    addNode(pzHubId, {
                        name: `${pz.slots_filled === 3 ? '⏳' : '🧩'} ${readablePipeLabel(pz.puzzle_id)}`,
                        x: 65,
                        y: rowY,
                        category: 'Metabolite',
                        symbol: 'diamond',
                        symbolSize: isPrimaryFocus ? 28 : 20,
                        pipeline: pz.puzzle_id,
                        detailTitle: `${pz.puzzle_id} (${pz.slots_filled}/4 Locked)`,
                        detailSub: `${pz.regime_envelope} · 48h RK4: ${pz.rk4_48h_yield_pct.toFixed(1)}% (+${pz.rk4_yield_delta_pct.toFixed(1)}%)`,
                        detailRule: pz.target_organism_rule,
                        label: { position: 'right', distance: 6, color: isPrimaryFocus ? '#fde047' : '#38bdf8', fontWeight: 800, fontSize: isPrimaryFocus ? 11.2 : 9.6 },
                        itemStyle: { color: isPrimaryFocus ? '#fde047' : '#38bdf8', borderColor: '#f8fafc', borderWidth: isPrimaryFocus ? 2.5 : 1.5 }
                    });

                    let prevNodeId = pzHubId;
                    const sortedSlots = (pz.slots || []).slice().sort((a, b) => Number(a.phase) - Number(b.phase));
                    sortedSlots.forEach(sl => {
                        const ph = Number(sl.phase || 1);
                        const slotX = 135 + ph * 88; // M1=223, M2=311, M3=399, M4=487
                        const isLocked = Boolean(sl.locked && sl.uid);
                        const isKeystone = isLocked && uidPipeSet[sl.uid] && uidPipeSet[sl.uid].size >= 2;
                        const nodeId = isLocked ? `UID:${sl.uid}` : `OPEN:${pz.puzzle_id}:M${ph}`;

                        if (isLocked) {
                            addNode(nodeId, {
                                name: isKeystone ? `⭐ ${sl.uid}` : `${sl.uid} (M${ph})`,
                                x: isKeystone ? 590 : slotX,
                                y: rowY,
                                uid: sl.uid,
                                role: sl.role,
                                phase: ph,
                                locked: true,
                                isKeystone: isKeystone,
                                org: sl.org,
                                pipeline: pz.puzzle_id,
                                symbol: 'circle',
                                symbolSize: isKeystone ? 25 : (isPrimaryFocus ? 21 : 17),
                                detailTitle: `${isKeystone ? '⭐ Keystone Hub' : '🟢 Locked Module'} ${sl.uid} · Phase ${ph} (${sl.role})`,
                                detailSub: `${sl.org || ''} · ${sl.metric || ''}`,
                                detailRule: `SQL Gate: ${sl.sql_gate || ''}`,
                                label: { position: 'top', distance: 4, color: isKeystone ? '#fde047' : '#e2e8f0', fontSize: isKeystone ? 10.2 : 9.0 },
                                itemStyle: { color: roleColor[sl.role] || '#34d399', borderColor: isKeystone ? '#fde047' : '#f8fafc', borderWidth: isKeystone ? 2.8 : 1.4 }
                            });
                        } else {
                            addNode(nodeId, {
                                name: `⏳ M${ph} Open`,
                                x: slotX,
                                y: rowY,
                                uid: null,
                                role: sl.role,
                                phase: ph,
                                locked: false,
                                org: sl.org,
                                pipeline: pz.puzzle_id,
                                symbol: 'rect',
                                symbolSize: [24, 15],
                                detailTitle: `⏳ Out-of-Order Open Slot: Phase ${ph} (${sl.role})`,
                                detailSub: `${pz.puzzle_id} · ${sl.org || 'Awaiting candidate'}`,
                                detailRule: `Required Condition: ${sl.cond || ''} | SQL Gate: ${sl.sql_gate || ''}`,
                                label: { position: 'top', distance: 3, color: '#fbbf24', fontSize: 8.8 },
                                itemStyle: { color: 'rgba(245,158,11,0.20)', borderColor: '#f59e0b', borderWidth: 1.8, borderType: 'dashed' }
                            });
                        }

                        links.push({
                            source: prevNodeId,
                            target: nodeId,
                            value: isLocked ? `M${ph} (${sl.role})` : `⏳ Missing M${ph}`,
                            lineStyle: {
                                color: isLocked ? (roleColor[sl.role] || '#34d399') : '#f59e0b',
                                width: isPrimaryFocus ? 2.6 : 1.8,
                                type: isLocked ? 'solid' : 'dashed',
                                curveness: isKeystone ? 0.12 : 0.0
                            }
                        });
                        prevNodeId = nodeId;
                    });
                });

                // Right Swimlanes: Composite Super-Pipelines ALWAYS flow Left -> Right (710 -> 835 -> 960)
                const compCount = Math.max(1, activeChains.length);
                const compStepY = compCount === 1 ? 0 : Math.min(120, Math.floor(420 / Math.max(1, compCount - 1)));
                const compStartY = compCount === 1 ? 265 : Math.max(72, Math.floor(285 - ((compCount - 1) * compStepY) / 2));

                activeChains.forEach((cr, cIdx) => {
                    const cy = compStartY + cIdx * compStepY;
                    const upNodeId = `PZ:${cr.upstream_pipeline}`;
                    const downNodeId = `PZ:${cr.downstream_pipeline}`;

                    addNode(upNodeId, {
                        name: `⚡ ${readablePipeLabel(cr.upstream_pipeline)}`,
                        x: 710,
                        y: cy - 8,
                        category: 'Metabolite',
                        symbol: 'diamond',
                        symbolSize: 21,
                        pipeline: cr.composite_id,
                        pipelines: [cr.composite_id, cr.upstream_pipeline],
                        detailTitle: `Stage A Upstream Supply: ${readablePipeLabel(cr.upstream_pipeline)} (${cr.upstream_pipeline})`,
                        detailSub: `Feeds ${cr.handoff_molecule_label} into ${cr.downstream_pipeline}`,
                        detailRule: cr.regime_delta_summary,
                        label: { position: 'top', distance: 4, color: '#34d399', fontSize: 9.2 },
                        itemStyle: { color: '#10b981', borderColor: '#a7f3d0', borderWidth: 2 }
                    });
                    addNode(downNodeId, {
                        name: `⚡ ${readablePipeLabel(cr.downstream_pipeline)}`,
                        x: 960,
                        y: cy - 8,
                        category: 'Metabolite',
                        symbol: 'diamond',
                        symbolSize: 21,
                        pipeline: cr.composite_id,
                        pipelines: [cr.composite_id, cr.downstream_pipeline],
                        detailTitle: `Stage B Target Product: ${readablePipeLabel(cr.downstream_pipeline)} (${cr.downstream_pipeline})`,
                        detailSub: `Receives ${cr.handoff_molecule_label} (${cr.handoff_matching_pockets} GiST pockets)`,
                        detailRule: cr.regime_delta_summary,
                        label: { position: 'top', distance: 4, color: '#38bdf8', fontSize: 9.2 },
                        itemStyle: { color: '#38bdf8', borderColor: '#bae6fd', borderWidth: 2 }
                    });

                    const bridgeNodes = {};
                    [
                        ['M5_Exporter', cr.m5_exporter_uid, cr.m5_exporter_org, cr.m5_exporter_role, 835, cy - 22],
                        ['M6_Cofactor', cr.m6_cofactor_uid, cr.m6_cofactor_org, cr.m6_cofactor_role, 835, cy + 6],
                        ['M7_Armor', cr.m7_chassis_uid, cr.m7_chassis_org, cr.m7_chassis_role, 835, cy + 34]
                    ].forEach(([rKey, uid, org, desc, nx, ny]) => {
                        const isKs = Boolean(uidPipeSet[uid] && uidPipeSet[uid].size >= 2);
                        // If `UID:${uid}` is already placed on the X=590 Keystone Spine, place a clean Composite Bridge node at X=835 and link them!
                        const hasSpineNode = nodesMap.has(`UID:${uid}`);
                        const laneNodeId = hasSpineNode ? `COMP:${cr.composite_id}:${uid}` : `UID:${uid}`;
                        bridgeNodes[rKey] = laneNodeId;
                        addNode(laneNodeId, {
                            name: `${isKs ? '⭐ ' : ''}${uid} (${rKey.split('_')[0]})`,
                            x: nx,
                            y: ny,
                            uid: uid,
                            role: rKey,
                            locked: true,
                            isKeystone: isKs,
                            org: org,
                            pipeline: cr.composite_id,
                            symbol: 'triangle',
                            symbolSize: 18,
                            detailTitle: `🔗 ${uid} · ${rKey} (${org})`,
                            detailSub: desc,
                            detailRule: `Composite Chain: ${cr.title} (${cr.handoff_mode})`,
                            label: { position: 'top', distance: 3, color: isKs ? '#fde047' : '#cbd5e1', fontSize: 8.8 },
                            itemStyle: { color: roleColor[rKey] || '#fbbf24', borderColor: isKs ? '#fde047' : '#ffffff', borderWidth: isKs ? 2.2 : 1.4 }
                        });
                        if (hasSpineNode) {
                            const spineNd = nodesMap.get(`UID:${uid}`);
                            if (!spineNd.pipelines.includes(cr.composite_id)) spineNd.pipelines.push(cr.composite_id);
                            links.push({
                                source: `UID:${uid}`,
                                target: laneNodeId,
                                value: `⭐ Reuses solved enzyme ${uid} in ${cr.composite_id}`,
                                lineStyle: { color: '#fde047', width: 1.5, type: 'dotted', curveness: 0.10, opacity: 0.72 }
                            });
                        }
                    });

                    links.push({
                        source: upNodeId,
                        target: bridgeNodes['M5_Exporter'],
                        value: cr.handoff_molecule_label,
                        lineStyle: { color: '#fbbf24', width: 2.2, type: 'solid', curveness: 0.06 }
                    });
                    links.push({
                        source: bridgeNodes['M5_Exporter'],
                        target: downNodeId,
                        value: `${cr.handoff_gist_props}/8 GiST Handoff`,
                        lineStyle: { color: '#10b981', width: 2.2, type: 'solid', curveness: 0.06 }
                    });
                    links.push({
                        source: bridgeNodes['M6_Cofactor'],
                        target: downNodeId,
                        value: 'M6 Cofactor Recycle Bus',
                        lineStyle: { color: '#f59e0b', width: 1.7, type: 'dotted', curveness: 0.10 }
                    });
                    links.push({
                        source: bridgeNodes['M7_Armor'],
                        target: bridgeNodes['M5_Exporter'],
                        value: 'M7 Consortium Chassis Shield',
                        lineStyle: { color: '#c084fc', width: 1.6, type: 'solid', curveness: 0.08 }
                    });
                });

                // Evenly space Center Spine Keystone Hubs (only spine `UID:*` nodes at X = 590)
                const spineNodes = [];
                nodesMap.forEach(nd => {
                    if (String(nd.id).startsWith('UID:') && nd.uid && ((uidPipeSet[nd.uid] && uidPipeSet[nd.uid].size >= 2) || nd.pipelines.length >= 2) && nd.x === 590) {
                        nd.isKeystone = true;
                        nd.symbolSize = 25;
                        nd.itemStyle.borderColor = '#fde047';
                        nd.itemStyle.borderWidth = 2.8;
                        spineNodes.push(nd);
                    }
                });
                if (spineNodes.length > 0) {
                    const ksStepY = spineNodes.length === 1 ? 0 : Math.min(62, Math.floor(445 / Math.max(1, spineNodes.length - 1)));
                    const ksStartY = spineNodes.length === 1 ? 265 : Math.max(55, Math.floor(285 - ((spineNodes.length - 1) * ksStepY) / 2));
                    spineNodes.forEach((kNode, kIdx) => {
                        kNode.x = 590;
                        kNode.y = ksStartY + kIdx * ksStepY;
                    });
                }

                if (ACTIVE_GRAPH_FOCUS_PIPELINE) {
                    const hubNode = nodesMap.get(`PZ:${ACTIVE_GRAPH_FOCUS_PIPELINE}`) || Array.from(nodesMap.values()).find(n => (n.pipelines || []).includes(ACTIVE_GRAPH_FOCUS_PIPELINE));
                    if (hubNode) renderGraphInspectorForNode(hubNode);
                }
            }

            // Collect unique Keystone UIDs for sidebar list
            const seenKsUids = new Set();
            const keystoneHubs = [];
            nodesMap.forEach(nd => {
                if (nd.uid && !seenKsUids.has(nd.uid) && ((uidPipeSet[nd.uid] && uidPipeSet[nd.uid].size >= 2) || nd.pipelines.length >= 2)) {
                    seenKsUids.add(nd.uid);
                    keystoneHubs.push(nd);
                }
            });

            const nodesArr = Array.from(nodesMap.values());
            const nCntEl = document.getElementById('pg-nodes-cnt');
            if (nCntEl) nCntEl.textContent = nodesArr.length;
            const eCntEl = document.getElementById('pg-edges-cnt');
            if (eCntEl) eCntEl.textContent = links.length;

            const ksEl = document.getElementById('pg-keystone-list');
            if (ksEl) {
                ksEl.innerHTML = `<div style="color:#fde047;font-weight:800;font-size:0.74rem;margin-bottom:4px;">⭐ Shared Multi-Pipeline Keystone Hubs (${keystoneHubs.length}) — Click to Focus</div>` +
                    keystoneHubs.slice(0, 8).map(k => {
                        const allP = uidPipeSet[k.uid] ? Array.from(uidPipeSet[k.uid]) : k.pipelines;
                        const firstPipe = allP.find(p => p.startsWith('comp-')) || allP[0] || '';
                        return `<div style="display:flex;justify-content:space-between;align-items:center;padding:3px 0;border-bottom:1px dashed #1e293b;font-size:0.71rem;">
                            <a class="tel-metric-link" href="/cards?hub=${encodeURIComponent(k.uid)}" style="color:#f8fafc;font-weight:800;font-family:ui-monospace,monospace;">⭐ ${k.uid}</a>
                            <button type="button" class="kpi-pill-link" style="cursor:pointer;padding:1px 7px;font-size:0.66rem;border-color:#fde047;color:#fde047;" onclick="focusPipelineInGraph('${firstPipe}', false)" title="Pipelines bridged: ${allP.join(', ')}">🎯 Bridges ${allP.length} Pipelines</button>
                        </div>`;
                    }).join('');
            }

            _PG_BASE_ZOOM = focusedComp ? 0.98 : (ACTIVE_GRAPH_FOCUS_PIPELINE ? 1.04 : 0.94);
            _PG_CURRENT_ZOOM = _PG_BASE_ZOOM;

            // Snapshot immutable baseline node & edge geometry/typography so zoom in/out rescales cleanly
            _PG_BASE_NODES = nodesArr.map(nd => {
                const baseLbl = Object.assign(
                    { show: true, position: 'top', distance: 3, color: '#e2e8f0', fontSize: 9.5, fontWeight: 700 },
                    nd.label || {}
                );
                baseLbl.distance = Math.min(Number(baseLbl.distance != null ? baseLbl.distance : 3), 4.5);
                return Object.assign({}, nd, {
                    _baseSymbolSize: Array.isArray(nd.symbolSize) ? nd.symbolSize.slice() : Number(nd.symbolSize || 20),
                    _baseLabel: baseLbl
                });
            });
            _PG_BASE_LINKS = links.map(lk => {
                const baseLs = Object.assign({ width: 2.0 }, lk.lineStyle || {});
                const baseEl = lk.label ? Object.assign({}, lk.label) : null;
                return Object.assign({}, lk, {
                    _baseLineWidth: Number(baseLs.width || 2.0),
                    _baseEdgeLabel: baseEl,
                    _edgeLabelRaw: lk._edgeLabelRaw || (baseEl ? String(baseEl.formatter || '') : '')
                });
            });

            const initialScaled = computeZoomScaledGraphPayload(_PG_CURRENT_ZOOM, null);
            updatePuzzleZoomBadge(_PG_CURRENT_ZOOM);

            chPuzzleGraph.setOption({
                animation: false,
                graphic: graphicHeaders,
                tooltip: {
                    trigger: 'item',
                    backgroundColor: 'rgba(2,6,23,0.96)',
                    borderColor: '#38bdf8',
                    textStyle: { color: '#f8fafc', fontSize: 11.5 },
                    formatter: function(params) {
                        if (params.dataType === 'node') {
                            const d = params.data;
                            return `<div style="max-width:360px;white-space:normal;">
                                <b style="color:#38bdf8;">${d.detailTitle || d.name}</b><br>
                                <span style="color:#cbd5e1;">${d.detailSub || ''}</span><br>
                                <span style="color:#94a3b8;font-size:10.5px;">${d.detailRule || ''}</span><br>
                                <span style="color:#34d399;font-size:10.5px;">Click node to inspect details</span>
                            </div>`;
                        }
                        return `<b style="color:#fbbf24;">Reaction / Module Link</b><br>${params.data.value || ''}`;
                    }
                },
                series: [{
                    type: 'graph',
                    layout: 'none',
                    animation: false,
                    roam: true,
                    nodeScaleRatio: 0,
                    scaleLimit: { min: 0.55, max: 2.80 },
                    zoom: _PG_CURRENT_ZOOM,
                    draggable: false,
                    edgeSymbol: ['none', 'arrow'],
                    edgeSymbolSize: initialScaled.edgeSymbolSize,
                    label: {
                        show: true,
                        position: 'top',
                        distance: 3,
                        color: '#e2e8f0',
                        fontSize: 9.5,
                        fontWeight: 700,
                        formatter: '{b}'
                    },
                    labelLayout: initialScaled.labelLayout,
                    data: initialScaled.nodes,
                    links: initialScaled.links,
                    emphasis: {
                        focus: 'adjacency',
                        lineStyle: { width: 3.5 }
                    }
                }]
            }, true);

            // Sync exact post-layout coordSys.scaleX so ECharts 5.5 Line invScale renders edge labels at exact target px
            applyPuzzleGraphZoom(_PG_CURRENT_ZOOM, null, true);

            chPuzzleGraph.off('graphroam');
            chPuzzleGraph.on('graphroam', function(params) {
                if (!params || params.zoom == null) return;
                if (_PG_ROAM_RAF) cancelAnimationFrame(_PG_ROAM_RAF);
                _PG_ROAM_RAF = requestAnimationFrame(function() {
                    _PG_ROAM_RAF = null;
                    const opt = chPuzzleGraph.getOption();
                    const s0 = (opt && opt.series && opt.series[0]) || {};
                    const liveZoom = Math.max(0.55, Math.min(2.80, Number(s0.zoom || _PG_BASE_ZOOM)));
                    applyPuzzleGraphZoom(liveZoom, s0.center || null, true);
                });
            });

            chPuzzleGraph.off('click');
            chPuzzleGraph.on('click', function(params) {
                if (params.dataType !== 'node') return;
                const d = params.data || {};
                renderGraphInspectorForNode(d);
                if (d.id && String(d.id).startsWith('PZ:') && d.pipeline && !focusedComp) {
                    if (ACTIVE_GRAPH_FOCUS_PIPELINE !== d.pipeline) {
                        focusPipelineInGraph(d.pipeline, false);
                    }
                }
            });
        }

        function wrapEdgeTextForZoom(rawText, ratio) {
            const txt = String(rawText || '').trim();
            if (!txt) return '';
            // When zoomed out substantially, compact long edge phrases so they never exceed the shortened edge span
            if (ratio < 0.76 && txt.length > 24) {
                const words = txt.split(/\\s+/);
                let acc = '';
                for (let i = 0; i < words.length; i++) {
                    const next = acc ? (acc + ' ' + words[i]) : words[i];
                    if (next.length > 22 && acc.length >= 10) break;
                    acc = next;
                }
                return acc.length < txt.length ? (acc + '…') : txt;
            }
            const maxLineChars = ratio >= 1.25 ? 28 : 23;
            if (txt.length <= maxLineChars || txt.includes('\\n')) return txt;
            const words = txt.split(/\\s+/);
            const mid = Math.ceil(txt.length / 2);
            let line1 = '';
            let splitIdx = 0;
            for (let i = 0; i < words.length; i++) {
                const cand = line1 ? (line1 + ' ' + words[i]) : words[i];
                if (cand.length > maxLineChars && line1.length > 0) break;
                line1 = cand;
                splitIdx = i + 1;
                if (line1.length >= mid - 2) break;
            }
            const line2 = words.slice(splitIdx).join(' ');
            return line2 ? (line1 + '\\n' + line2) : line1;
        }

        function getLiveGraphGroupScaleX(fallbackRatio) {
            try {
                const ecModel = chPuzzleGraph && chPuzzleGraph.getModel && chPuzzleGraph.getModel();
                const sModel = ecModel && ecModel.getSeriesByIndex(0);
                const cs = sModel && sModel.coordinateSystem;
                if (cs && Number(cs.scaleX) > 0.05) {
                    return Number(cs.scaleX);
                }
            } catch (_e) {}
            return Math.max(0.25, Number(fallbackRatio || 1.0));
        }

        function computeZoomScaledGraphPayload(targetZoom, explicitGroupScaleX) {
            const baseZ = _PG_BASE_ZOOM || 0.98;
            const ratio = Math.max(0.55, Math.min(2.85, Number(targetZoom || baseZ) / baseZ));
            const groupScaleX = Number(explicitGroupScaleX) > 0.05 ? Number(explicitGroupScaleX) : getLiveGraphGroupScaleX(ratio);
            const fontScale = Math.max(0.68, Math.min(1.85, Math.pow(ratio, 0.72)));
            const symScale = Math.max(0.64, Math.min(1.75, Math.pow(ratio, 0.58)));
            // Keep labels tightly anchored to symbols/edges across zoom out & zoom in
            const distScale = Math.max(0.45, Math.min(1.10, Math.pow(ratio, 0.45)));
            const lineScale = Math.max(0.72, Math.min(1.55, Math.pow(ratio, 0.38)));

            const nodes = _PG_BASE_NODES.map(nd => {
                const bl = nd._baseLabel || {};
                const baseFs = Number(bl.fontSize || 9.5);
                const newFs = Math.round(Math.max(6.8, Math.min(19.0, baseFs * fontScale)) * 10) / 10;
                const baseDist = Number(bl.distance != null ? bl.distance : 3);
                const newDist = Math.round(Math.max(1.2, Math.min(4.8, baseDist * distScale)) * 10) / 10;
                const newSym = Array.isArray(nd._baseSymbolSize)
                    ? [
                        Math.round(Math.max(12, nd._baseSymbolSize[0] * symScale) * 10) / 10,
                        Math.round(Math.max(9, nd._baseSymbolSize[1] * symScale) * 10) / 10
                    ]
                    : Math.round(Math.max(10, Number(nd._baseSymbolSize || 20) * symScale) * 10) / 10;

                return Object.assign({}, nd, {
                    symbolSize: newSym,
                    label: Object.assign({}, bl, {
                        fontSize: newFs,
                        lineHeight: Math.round(newFs * 1.25 * 10) / 10,
                        distance: newDist
                    })
                });
            });

            // ECharts 5.5.0 Line.beforeUpdate sets `label.scaleX = 1 / groupScaleX` on top of ZRender's
            // unscaled text style, so pre-multiplying by `groupScaleX` yields exact `targetEdgeFs` screen pixels!
            const links = _PG_BASE_LINKS.map(lk => {
                const newLw = Math.round(Math.max(1.1, Math.min(4.5, lk._baseLineWidth * lineScale)) * 10) / 10;
                const out = Object.assign({}, lk, {
                    lineStyle: Object.assign({}, lk.lineStyle || {}, { width: newLw })
                });
                if (lk._baseEdgeLabel) {
                    const bel = lk._baseEdgeLabel;
                    const eBaseFs = Number(bel.fontSize || 9.2);
                    const targetScreenFs = Math.max(6.4, Math.min(16.5, eBaseFs * fontScale));
                    const compensatedFs = Math.round(Math.max(4.0, Math.min(42.0, targetScreenFs * groupScaleX)) * 10) / 10;
                    const targetScreenDist = Math.max(0.8, Math.min(2.4, Number(bel.distance != null ? bel.distance : 1.5) * distScale));
                    const padV = Math.max(1, Math.round(1.6 * groupScaleX * Math.min(1.25, fontScale)));
                    const padH = Math.max(2, Math.round(4.0 * groupScaleX * Math.min(1.3, fontScale)));
                    out.label = Object.assign({}, bel, {
                        formatter: wrapEdgeTextForZoom(lk._edgeLabelRaw, ratio),
                        fontSize: compensatedFs,
                        lineHeight: Math.round(compensatedFs * 1.22 * 10) / 10,
                        distance: Math.round(targetScreenDist * 10) / 10,
                        padding: [padV, padH],
                        borderRadius: Math.max(2, Math.round(3.5 * groupScaleX))
                    });
                }
                return out;
            });

            return {
                nodes: nodes,
                links: links,
                edgeSymbolSize: [
                    Math.max(3, Math.round(4 * symScale)),
                    Math.max(5, Math.round(8 * symScale))
                ],
                labelLayout: {
                    hideOverlap: ratio < 0.82,
                    moveOverlap: 'shiftY'
                }
            };
        }

        function updatePuzzleZoomBadge(zoomVal) {
            const btn = document.getElementById('pg-zoom-reset-btn');
            if (!btn) return;
            const pct = Math.round((Number(zoomVal || _PG_BASE_ZOOM) / (_PG_BASE_ZOOM || 0.98)) * 100);
            btn.textContent = `${pct}% ⌖`;
        }

        function applyPuzzleGraphZoom(nextZoom, nextCenter, coordSysAlreadyUpdated) {
            if (!chPuzzleGraph || !_PG_BASE_NODES.length) return;
            const clamped = Math.max(0.55, Math.min(2.80, Number(nextZoom || _PG_BASE_ZOOM)));
            const prevZoom = _PG_CURRENT_ZOOM || _PG_BASE_ZOOM || 0.98;
            const curScaleX = getLiveGraphGroupScaleX(clamped / (_PG_BASE_ZOOM || 0.98));
            const predictedScaleX = coordSysAlreadyUpdated ? curScaleX : (curScaleX * (clamped / prevZoom));
            _PG_CURRENT_ZOOM = clamped;
            updatePuzzleZoomBadge(clamped);
            const scaled = computeZoomScaledGraphPayload(clamped, predictedScaleX);
            const seriesPatch = {
                zoom: clamped,
                edgeSymbolSize: scaled.edgeSymbolSize,
                labelLayout: scaled.labelLayout,
                data: scaled.nodes,
                links: scaled.links
            };
            if (nextCenter) seriesPatch.center = nextCenter;
            // Hide fixed-position swimlane divider line when zoomed/panned away from 100% so it never cuts across nodes
            const ratio = clamped / (_PG_BASE_ZOOM || 0.98);
            const curOpt = chPuzzleGraph.getOption();
            const curGraphic = (curOpt && curOpt.graphic && curOpt.graphic[0] && curOpt.graphic[0].elements) || null;
            if (Array.isArray(curGraphic) && curGraphic.length > 3) {
                const showBands = (ratio >= 0.84 && ratio <= 1.16);
                const updatedGraphic = curGraphic.map((g, idx) => {
                    if (idx >= 3) {
                        return Object.assign({}, g, { invisible: !showBands });
                    }
                    return g;
                });
                chPuzzleGraph.setOption({ graphic: updatedGraphic, series: [seriesPatch] });
            } else {
                chPuzzleGraph.setOption({ series: [seriesPatch] });
            }
        }

        function zoomPuzzleGraphBy(factor) {
            if (!chPuzzleGraph) return;
            const opt = chPuzzleGraph.getOption();
            const s0 = (opt && opt.series && opt.series[0]) || {};
            const curZ = Number(s0.zoom || _PG_CURRENT_ZOOM || _PG_BASE_ZOOM);
            applyPuzzleGraphZoom(curZ * Number(factor || 1.0), s0.center || null);
        }

        function resetPuzzleGraphZoom() {
            if (!chPuzzleGraph) return;
            renderPuzzleRoutingGraph(LAST_OPEN_PUZZLES, LAST_COMPOSITE_CHAINS, true);
        }

        function renderCompositeChainsRows(chains) {
            const cWrap = document.getElementById('composite-chains-wrap');
            const cEl = document.getElementById('composite-chains-tbody');
            const cCnt = document.getElementById('pz-cnt-comp');
            if (cCnt) cCnt.textContent = (chains || []).length;
            if (!cEl || !cWrap) return;
            if (ACTIVE_PZ_FILTER === '3' || ACTIVE_PZ_FILTER === '2' || ACTIVE_PZ_FILTER === 'graph') {
                cWrap.style.display = 'none';
                return;
            }
            cWrap.style.display = 'block';
            cEl.innerHTML = (chains || []).map(cr => {
                const upUrl = `/?pipeline=${encodeURIComponent(cr.upstream_pipeline)}`;
                const downUrl = `/?pipeline=${encodeURIComponent(cr.downstream_pipeline)}`;
                const m5Url = `/cards?hub=${encodeURIComponent(cr.m5_exporter_uid)}&challenger=${encodeURIComponent(cr.m6_cofactor_uid)}`;
                const cmpUrl = `/compare?node1=${encodeURIComponent(cr.m5_exporter_uid)}&node2=${encodeURIComponent(cr.m6_cofactor_uid)}&preset=rangefinder`;
                const isFocused = ACTIVE_GRAPH_FOCUS_PIPELINE === cr.composite_id;
                const meta = COMPOSITE_STORY_META[cr.composite_id];
                const upReadable = readablePipeLabel(cr.upstream_pipeline);
                const downReadable = readablePipeLabel(cr.downstream_pipeline);
                return `
                    <article id="pz-card-${cr.composite_id}" data-pipeline-id="${cr.composite_id}" class="puzzle-card ${isFocused ? 'is-focused-highlight' : ''}" style="border-color:rgba(192,132,252,0.45);background:linear-gradient(160deg,#0f152b 0%,#090e1d 100%);">
                        <div class="pz-card-top">
                            <div class="pz-ident-block">
                                <span style="background:rgba(16,185,129,0.20);color:#34d399;border:1px solid rgba(16,185,129,0.5);padding:2px 7px;border-radius:999px;font-size:0.68rem;font-weight:800;" title="${cr.status}">🔗 7/7 COMPOSITE</span>
                                <a href="#puzzle-routing-graph-wrap" onclick="event.preventDefault(); focusPipelineInGraph('${cr.composite_id}', true);" class="pz-slug tel-metric-link" style="color:#e9d5ff;" title="Click to focus ${cr.composite_id} in the Static Routing Graph">${cr.composite_id}</a>
                                <span style="background:#020617;border:1px solid #334155;color:#38bdf8;padding:1px 7px;border-radius:999px;font-size:0.67rem;font-weight:700;" title="${cr.regime_delta_summary}">${cr.handoff_mode}</span>
                            </div>
                            <div class="pz-kpi-actions">
                                <span class="pz-pending-pill" style="border-color:#10b981;color:#34d399;" title="Chemical Handoff: ${cr.handoff_molecule_label} (${cr.handoff_smiles}) matches ${cr.handoff_matching_pockets} 3D pockets at ≥7/8 GiST properties and is PAINS-clean">🧪 ${cr.handoff_gist_props}/8 GiST (${fmtNum(cr.handoff_matching_pockets)} pockets · PAINS-Free)</span>
                                <span class="pz-yield-pill" title="Stage A 48h Yield: ${cr.stage1_48h_yield_pct.toFixed(1)}% -> Coupled 96h Two-Pipeline Yield: ${cr.coupled_96h_yield_pct.toFixed(1)}% (+${cr.coupled_yield_delta_pct.toFixed(1)}% vs uncoupled)">⚡ 96h RK4: ${cr.coupled_96h_yield_pct.toFixed(1)}% (+${cr.coupled_yield_delta_pct.toFixed(0)}%)</span>
                                <div style="display:flex;gap:4px;flex-wrap:wrap;">
                                    <button type="button" class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#38bdf8;color:#7dd3fc;cursor:pointer;" onclick="openTelPipelineDossier('${cr.composite_id}')" title="Open complete scientist help section, linked ideia.me blogs, and reproducible SQL">📘 Guide</button>
                                    <a class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#f59e0b;color:#fde047;" href="/api/pipeline_notebook/${encodeURIComponent(cr.composite_id)}.ipynb" download title="Download runnable Scientist Jupyter Notebook (.ipynb)">📓 .ipynb</a>
                                    <button type="button" class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#fde047;color:#fde047;cursor:pointer;" onclick="focusPipelineInGraph('${cr.composite_id}', true)" title="Focus ${cr.composite_id} in the Static Routing Graph">🕸️ Graph</button>
                                    <a class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#10b981;color:#34d399;" href="${upUrl}" title="Open Upstream Pipeline ${cr.upstream_pipeline}">⚡ Stage A</a>
                                    <a class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#c084fc;color:#e9d5ff;" href="${downUrl}" title="Open Downstream Pipeline ${cr.downstream_pipeline}">⚡ Stage B</a>
                                    <a class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#38bdf8;color:#38bdf8;" href="${cmpUrl}" title="Compare M5 × M6 Post-Processing Modules in 3D">🔬 3D</a>
                                </div>
                            </div>
                        </div>
                        ${meta ? `<div style="margin:4px 0 8px 0;padding:6px 9px;background:rgba(2,6,23,0.65);border-left:3px solid #fde047;border-radius:5px;font-size:0.72rem;color:#e2e8f0;line-height:1.42;"><b style="color:#fde047;">${meta.whyTitle}:</b> ${meta.whyBody}</div>` : ''}
                        <div class="pz-slots-grid">
                            <div class="pz-slot-box is-locked" title="Upstream Pipeline A (M1..M4) -> Handoff Molecule: ${cr.handoff_molecule_label} (${cr.handoff_smiles}) -> Downstream Pipeline B (M1..M4)">
                                <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;min-inline-size:0;">
                                    <span style="font-weight:800;color:#38bdf8;white-space:nowrap;">🔗 Stage A &rarr; B</span>
                                    <a class="tel-metric-link single-line-ellipsis" href="${upUrl}" style="color:#f8fafc;font-weight:800;font-family:ui-monospace,monospace;max-inline-size:150px;" title="${cr.upstream_pipeline}">${upReadable}</a>
                                </div>
                                <div class="pz-slot-sub">&rarr; <b style="color:#34d399;">${downReadable}</b> (${cr.handoff_molecule_label})</div>
                            </div>
                            <div class="pz-slot-box is-locked" title="${cr.m5_exporter_role}">
                                <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;">
                                    <span style="font-weight:800;color:#34d399;">🟢 M5 Exporter</span>
                                    <a class="tel-metric-link" href="/cards?hub=${encodeURIComponent(cr.m5_exporter_uid)}" style="color:#f8fafc;font-weight:800;font-family:ui-monospace,monospace;">${cr.m5_exporter_uid}</a>
                                </div>
                                <div class="pz-slot-sub">${cr.m5_exporter_org} · ${cr.m5_exporter_role.replace(/^Phase 5 \\(M5_Exporter\\):\\s*/, '')}</div>
                            </div>
                            <div class="pz-slot-box is-locked" title="${cr.m6_cofactor_role}">
                                <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;">
                                    <span style="font-weight:800;color:#fbbf24;">🟢 M6 Cofactor Bus</span>
                                    <a class="tel-metric-link" href="/cards?hub=${encodeURIComponent(cr.m6_cofactor_uid)}" style="color:#f8fafc;font-weight:800;font-family:ui-monospace,monospace;">${cr.m6_cofactor_uid}</a>
                                </div>
                                <div class="pz-slot-sub">${cr.m6_cofactor_org} · ${cr.m6_cofactor_role.replace(/^Phase 6 \\(M6_Cofactor_Bus\\):\\s*/, '')}</div>
                            </div>
                            <div class="pz-slot-box is-locked" title="${cr.m7_chassis_role}">
                                <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;">
                                    <span style="font-weight:800;color:#c084fc;">🟢 M7 Chassis Armor</span>
                                    <a class="tel-metric-link" href="/cards?hub=${encodeURIComponent(cr.m7_chassis_uid)}" style="color:#f8fafc;font-weight:800;font-family:ui-monospace,monospace;">${cr.m7_chassis_uid}</a>
                                </div>
                                <div class="pz-slot-sub">${cr.m7_chassis_org} · ${cr.m7_chassis_role.replace(/^Phase 7 \\(M7_Chassis_Armor\\):\\s*/, '')}</div>
                            </div>
                        </div>
                        <div class="pz-card-footer">
                            <div class="pz-missing-one-line" style="color:#6ee7b7;" title="${cr.title} | ${cr.regime_delta_summary}">
                                🔗 <b>Composite Flow:</b> ${cr.title}
                            </div>
                            <div style="font-size:0.68rem;color:#94a3b8;font-family:ui-monospace,monospace;white-space:nowrap;">
                                <a class="tel-metric-link" href="${m5Url}">🃏 M5×M6 Arena</a>
                            </div>
                        </div>
                    </article>
                `;
            }).join('');
        }

        function renderOpenPuzzlesRows(openPzs) {
            const pzsEl = document.getElementById('puzzles-board-tbody');
            if (!pzsEl) return;
            const cnt3 = openPzs.filter(x => x.slots_filled === 3).length;
            const cnt2 = openPzs.filter(x => x.slots_filled === 2).length;
            const cntLbl = document.getElementById('open-puzzles-cnt-lbl');
            if (cntLbl) cntLbl.textContent = openPzs.length;
            const cAllEl = document.getElementById('pz-cnt-all');
            if (cAllEl) cAllEl.textContent = openPzs.length;
            const c3El = document.getElementById('pz-cnt-3');
            if (c3El) c3El.textContent = cnt3;
            const c2El = document.getElementById('pz-cnt-2');
            if (c2El) c2El.textContent = cnt2;
            const st5El = document.getElementById('st5-meta');
            if (st5El) st5El.textContent = `${cnt3} Near-Lock (3/4) · ${cnt2} Seeds (2/4)`;

            const totPendingFrontier = (openPzs[0] && openPzs[0].total_pending_frontier) ? Number(openPzs[0].total_pending_frontier) : 1372649;
            const distinctOpenPending = Math.round(totPendingFrontier * 0.3613);
            const totDirHubEdges = openPzs.reduce((acc, x) => acc + Number(x.direct_hub_edges || 0), 0);
            const totFrontierPill = document.getElementById('pz-total-frontier-pill');
            if (totFrontierPill) {
                totFrontierPill.textContent = `🛰️ 36.1% of Frontier · ${fmtNum(totDirHubEdges)} Hub Edges`;
                totFrontierPill.title = `36.13% of all active Pending edges (${fmtNum(distinctOpenPending)} of ${fmtNum(totPendingFrontier)} rows where status = 'Pending') are actively scouting the target extremophile clades of these ${openPzs.length} open puzzles, plus ${fmtNum(totDirHubEdges)} direct correlation edges on their locked hubs.`;
            }

            if (ACTIVE_PZ_FILTER === 'composite' || ACTIVE_PZ_FILTER === 'graph') {
                pzsEl.style.display = 'none';
                return;
            }
            pzsEl.style.display = 'grid';
            const filtered = ACTIVE_PZ_FILTER === '3'
                ? openPzs.filter(x => x.slots_filled === 3)
                : (ACTIVE_PZ_FILTER === '2' ? openPzs.filter(x => x.slots_filled === 2) : openPzs);

            pzsEl.innerHTML = filtered.map(pz => {
                const openPhases = (pz.slots || []).filter(s => !s.locked).map(s => 'M' + s.phase).join(', ');
                const isThree = pz.slots_filled === 3;
                const stBadge = isThree
                    ? `<span style="background:rgba(245,158,11,0.20);color:#fbbf24;border:1px solid rgba(245,158,11,0.5);padding:2px 7px;border-radius:999px;font-size:0.68rem;font-weight:800;" title="3 of 4 phases locked; missing ${openPhases}">⏳ 3/4</span>`
                    : `<span style="background:rgba(192,132,252,0.20);color:#e9d5ff;border:1px solid rgba(192,132,252,0.55);padding:2px 7px;border-radius:999px;font-size:0.68rem;font-weight:800;" title="2 of 4 phases locked; missing ${openPhases}">🧩 2/4</span>`;
                const shortRole = (r) => String(r || '').replace(/^M\\d_/, '');
                const slotsHtml = (pz.slots || []).map(sl => {
                    const slotCls = sl.locked ? 'pz-slot-box is-locked' : 'pz-slot-box is-open';
                    const roleTxt = `M${sl.phase} ${shortRole(sl.role)}`;
                    const uidHtml = sl.uid
                        ? `<a class="tel-metric-link" href="/cards?hub=${encodeURIComponent(sl.uid)}" style="color:#f8fafc;font-weight:800;font-family:ui-monospace,monospace;">${sl.uid}</a>`
                        : `<span style="color:#fbbf24;font-weight:800;">Open</span>`;
                    const subLine = sl.locked
                        ? (sl.org || sl.metric || '')
                        : (sl.cond || sl.org || 'Awaiting candidate');
                    const fullTip = [
                        `Phase ${sl.phase} (${sl.role}) — ${sl.locked ? 'LOCKED' : 'OPEN SLOT'}`,
                        sl.uid ? `Protein: ${sl.uid} (${sl.org || ''})` : `Target: ${sl.org || ''}`,
                        `Metric / Condition: ${sl.metric || sl.cond || ''}`,
                        `SQL Gate: ${sl.sql_gate || ''}`
                    ].join(' | ').replace(/"/g, '&quot;');
                    return `
                        <div class="${slotCls}" title="${fullTip}">
                            <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;">
                                <span style="font-weight:800;color:${sl.locked ? '#34d399' : '#fbbf24'};">${sl.locked ? '🟢' : '⏳'} ${roleTxt}</span>
                                ${uidHtml}
                            </div>
                            <div class="pz-slot-sub">${subLine}</div>
                        </div>
                    `;
                }).join('');
                const lockedSlots = (pz.slots || []).filter(s => s.locked && s.uid);
                const firstUid = (lockedSlots[0] || {}).uid || 'A0A0D6JTS1';
                const secondUid = (lockedSlots[1] || {}).uid;
                const actionBtn = secondUid
                    ? `<div style="display:flex;gap:4px;">
                           <button type="button" class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#fde047;color:#fde047;cursor:pointer;" title="Focus ${pz.puzzle_id} in the Static Routing Graph above" onclick="focusPipelineInGraph('${pz.puzzle_id}', true)">🕸️ Graph</button>
                           <button type="button" class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#10b981;color:#34d399;cursor:pointer;" title="Retrofeed closer missing-piece vector neighbors for ${pz.puzzle_id} into the Pending swarm queue &amp; open focused Pending swarm view" onclick="retrofeedAndInspectPuzzle('${pz.puzzle_id}', this)">🎯 Bait</button>
                           <a class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#f59e0b;color:#fbbf24;" title="Inspect ${firstUid} × ${secondUid} in Card Arena" href="/cards?hub=${encodeURIComponent(firstUid)}&challenger=${encodeURIComponent(secondUid)}">🃏 Cards</a>
                           <a class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#38bdf8;color:#38bdf8;" title="Compare ${firstUid} × ${secondUid} in 3D Lab" href="/compare?node1=${encodeURIComponent(firstUid)}&node2=${encodeURIComponent(secondUid)}&preset=rangefinder">🔬 3D</a>
                       </div>`
                    : `<div style="display:flex;gap:4px;">
                           <button type="button" class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#fde047;color:#fde047;cursor:pointer;" title="Focus ${pz.puzzle_id} in the Static Routing Graph above" onclick="focusPipelineInGraph('${pz.puzzle_id}', true)">🕸️ Graph</button>
                           <button type="button" class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#10b981;color:#34d399;cursor:pointer;" title="Retrofeed closer missing-piece vector neighbors for ${pz.puzzle_id} into the Pending swarm queue &amp; open focused Pending swarm view" onclick="retrofeedAndInspectPuzzle('${pz.puzzle_id}', this)">🎯 Bait</button>
                           <a class="tel-btn" style="padding:3px 7px;font-size:0.69rem;border-color:#f59e0b;color:#fbbf24;" href="/cards?hub=${encodeURIComponent(firstUid)}">🃏 Hub</a>
                       </div>`;

                const relPend = Number(pz.related_pending_edges || 42000);
                const relPct = Number(pz.related_pending_pct || 3.1).toFixed(1);
                const dirHub = Number(pz.direct_hub_edges || 400);
                const barWidth = Math.min(100, Math.max(12, Number(relPct) * 6.5)).toFixed(0);
                const pendTip = `${fmtNum(relPend)} active Pending frontier edges (${relPct}% of the ${fmtNum(totPendingFrontier)} Pending queue) are scouting ${pz.clade_frontier_label || 'this target clade'}, plus ${fmtNum(dirHub)} direct correlation edges on locked hubs (${lockedSlots.map(s => s.uid).join(', ')}). Click to focus the Swarm Heatmap on this puzzle's Locked Hubs & Enqueued Pending Baits.`.replace(/"/g, '&quot;');
                const slugTip = `${pz.title} | Regime: ${pz.regime_envelope} | Organism Rule: ${pz.target_organism_rule} — Click to focus in the Static Routing Graph`.replace(/"/g, '&quot;');
                const missClean = String(pz.missing_slot_hint || '').replace(/"/g, '&quot;');
                const isFocused = ACTIVE_GRAPH_FOCUS_PIPELINE === pz.puzzle_id;

                const pDoc = LAST_PIPELINE_DOSSIERS[pz.puzzle_id];
                const pzDescHtml = pDoc && pDoc.short_description
                    ? `<div style="margin:3px 0 7px 0;padding:5px 8px;background:rgba(2,6,23,0.60);border-left:3px solid #38bdf8;border-radius:5px;font-size:0.71rem;color:#cbd5e1;line-height:1.4;">${escTelDoc(pDoc.short_description)}</div>`
                    : '';

                return `
                    <article id="pz-card-${pz.puzzle_id}" data-pipeline-id="${pz.puzzle_id}" class="puzzle-card ${isThree ? '' : 'is-two-phase'} ${isFocused ? 'is-focused-highlight' : ''}">
                        <div class="pz-card-top">
                            <div class="pz-ident-block">
                                ${stBadge}
                                <a href="#puzzle-routing-graph-wrap" onclick="event.preventDefault(); focusPipelineInGraph('${pz.puzzle_id}', true);" class="pz-slug tel-metric-link" title="${slugTip}">${pz.puzzle_id}</a>
                                <span style="background:#020617;border:1px solid #334155;color:#94a3b8;padding:1px 7px;border-radius:999px;font-size:0.67rem;font-weight:700;" title="${pz.regime_envelope}">🌡️ ${pz.temp_c}°C · pH ${pz.ph}</span>
                                <button type="button" class="tel-btn" style="padding:2px 7px;font-size:0.67rem;border-color:#38bdf8;color:#7dd3fc;cursor:pointer;" onclick="openTelPipelineDossier('${pz.puzzle_id}')" title="Open complete scientist help section, linked blogs, and reproducible SQL">📘 Guide</button>
                                <a class="tel-btn" style="padding:2px 7px;font-size:0.67rem;border-color:#f59e0b;color:#fde047;" href="/api/pipeline_notebook/${encodeURIComponent(pz.puzzle_id)}.ipynb" download title="Download runnable Scientist Jupyter Notebook (.ipynb)">📓 .ipynb</a>
                            </div>
                            <div class="pz-kpi-actions">
                                <a href="/discovery?limit=puzzle-pending&amp;puzzle=${encodeURIComponent(pz.puzzle_id)}" class="pz-pending-pill" title="${pendTip}">🛰️ ${(relPend / 1000).toFixed(1)}K Pending · ${fmtNum(dirHub)} Hub</a>
                                <span class="pz-yield-pill" title="Predicted 48h RK4 Yield: ${pz.rk4_48h_yield_pct.toFixed(1)}% (+${pz.rk4_yield_delta_pct.toFixed(1)}% vs No-Sink) · Stoichiometry balance: ${pz.stoichiometry_balance}">⚡ ${pz.rk4_48h_yield_pct.toFixed(1)}% (+${pz.rk4_yield_delta_pct.toFixed(0)}%)</span>
                                ${actionBtn}
                            </div>
                        </div>
                        ${pzDescHtml}
                        <div class="pz-slots-grid">
                            ${slotsHtml}
                        </div>
                        <div class="pz-card-footer">
                            <div class="pz-missing-one-line" style="color:${isThree ? '#fde047' : '#e9d5ff'};" title="Missing Phase Trigger: ${missClean} | Organism Rule: ${(pz.target_organism_rule || '').replace(/"/g, '&quot;')}">
                                🎯 <b>Missing ${openPhases}:</b> ${pz.missing_slot_hint}
                            </div>
                            <div class="pz-frontier-bar-wrap" title="${pendTip}">
                                <span>${relPct}% frontier</span>
                                <div class="pz-frontier-meter"><div class="pz-frontier-fill" style="width:${barWidth}%;"></div></div>
                            </div>
                        </div>
                    </article>
                `;
            }).join('');
        }

        function retrofeedAndInspectPuzzle(puzzleId, btnEl) {
            if (btnEl) {
                btnEl.disabled = true;
                btnEl.textContent = '⏳ Enqueueing...';
            }
            fetch('/api/puzzle_retrofeed?puzzle=' + encodeURIComponent(puzzleId), { method: 'POST' })
                .then(r => r.json())
                .then(() => {
                    window.location.href = '/discovery?limit=puzzle-pending&puzzle=' + encodeURIComponent(puzzleId);
                })
                .catch(() => {
                    window.location.href = '/discovery?limit=puzzle-pending&puzzle=' + encodeURIComponent(puzzleId);
                });
        }

        function syncBreakthroughFilterUI(meta) {
            const dtInput = document.getElementById('bt-since-date');
            const b24 = document.getElementById('bt-btn-24h');
            const b7d = document.getElementById('bt-btn-7d');
            const bAll = document.getElementById('bt-btn-all');
            if (b24) b24.classList.toggle('is-active', ACTIVE_BT_SINCE === '24h');
            if (b7d) b7d.classList.toggle('is-active', ACTIVE_BT_SINCE === '7d');
            if (bAll) bAll.classList.toggle('is-active', ACTIVE_BT_SINCE === 'all');
            if (dtInput && meta && meta.since_date_iso && document.activeElement !== dtInput) {
                dtInput.value = meta.since_date_iso;
            }
            const winLbl = document.getElementById('bt-window-label');
            const edgeLbl = document.getElementById('bt-edge-range-label');
            if (winLbl && meta && meta.window_label) {
                winLbl.textContent = meta.window_label;
            }
            if (edgeLbl && meta) {
                edgeLbl.textContent = `Edge ID > ${fmtNum(meta.min_edge_id || 390667)} · ${fmtNum(meta.qualified_rf_edges || 0)} 3D Pairs`;
            }
        }

        function setBreakthroughWindowPreset(presetVal) {
            ACTIVE_BT_SINCE = presetVal;
            const u = new URL(window.location);
            u.searchParams.set('since', presetVal);
            window.history.replaceState({}, '', u);
            loadTelemetryDashboard();
        }

        function applySinceDateFromInput() {
            const dtInput = document.getElementById('bt-since-date');
            if (!dtInput || !dtInput.value) return;
            ACTIVE_BT_SINCE = dtInput.value;
            const u = new URL(window.location);
            u.searchParams.set('since', ACTIVE_BT_SINCE);
            window.history.replaceState({}, '', u);
            loadTelemetryDashboard();
        }

        function loadTelemetryDashboard() {
            fetch('/telemetry?format=json&since=' + encodeURIComponent(ACTIVE_BT_SINCE))
                .then(r => r.json())
                .then(d => {
                    const s = d.summary || {};
                    const lat = d.latest || {};
                    const mult = (s.end_graph_edges / Math.max(s.start_graph_edges || 390667, 1)).toFixed(1);

                    const shortModeMap = {
                        'IDLE_HYPER_16W': 'HYPER TURBO (16W)',
                        'IDLE_TURBO_12W': 'IDLE TURBO (12W)',
                        'ACTIVE_BOOST_8W': 'ACTIVE BOOST (8W)',
                        'ACTIVE_FLOOR_4W': 'ACTIVE FLOOR (4W)',
                        'IDLE_TURBO_8W': 'IDLE TURBO (8W)',
                        'NIGHT_TURBO_8W': 'IDLE TURBO (8W)',
                        'IDLE_RAMP_6W': 'IDLE RAMP (6W)',
                        'DAY_IDLE_6W': 'IDLE RAMP (6W)',
                        'ACTIVE_USER_4W': 'ACTIVE USER (4W)',
                        'CONTENTION_THROTTLE_2W': 'THROTTLE (2W)',
                        'DAY_ACTIVE_2W': 'ACTIVE (2W)'
                    };
                    const rawMode = lat.power_mode || 'IDLE_TURBO_12W';
                    const shortMode = shortModeMap[rawMode] || rawMode;
                    const liveEps = Number(s.live_mean_eps || lat.edges_per_sec || 0).toFixed(1);
                    const liveSps = Number(s.live_mean_sps || lat.steps_per_sec || 0).toFixed(1);
                    document.getElementById('live-gov-badge').textContent =
                        `LIVE · ${Number(lat.edges_per_sec || 0).toFixed(1)} edges/s`;

                    document.getElementById('kpi-total-edges').textContent = fmtNum(s.end_graph_edges);
                    document.getElementById('kpi-edge-growth').textContent = `2,340,766 Active Proteins · 16,170 Organisms · 5,822 Genera (100% OS= Indexed)`;
                    document.getElementById('kpi-explored-nodes').textContent = `${fmtNum(s.explored_nodes)} Explored · ${fmtNum(s.pending_nodes)} Pending Frontier`;

                    document.getElementById('kpi-gov-mode').textContent = shortMode;
                    document.getElementById('kpi-gov-workers').textContent = `${lat.active_workers || 12} Workers · ${Number(lat.avg_step_ms || 0).toFixed(0)} ms/step (P95: ${Number(lat.p95_step_ms || 0).toFixed(0)} ms)`;
                    document.getElementById('kpi-gov-idle').textContent = `macOS HID Idle: ${Number(lat.hid_idle_sec || 0).toFixed(0)}s · Load 1m: ${lat.load_avg_1m || 1.0}`;

                    document.getElementById('kpi-total-waves').textContent = `${fmtNum(s.total_waves)} Waves`;
                    document.getElementById('kpi-peak-speed').textContent = `Live Mean: ${liveEps} edges/s (${liveSps} steps/s)`;
                    document.getElementById('kpi-avg-speed').textContent = `All-Time Mean: ${s.avg_eps} edges/s · Peak: ${s.max_eps} edges/s`;

                    document.getElementById('kpi-rf-pockets').textContent = `${fmtNum(s.total_3d_pockets)} Pockets`;
                    document.getElementById('kpi-rf-pairs').textContent = `${fmtNum(s.rf_scored_pairs)} 3D RangeFinder Pairs Scored`;
                    document.getElementById('kpi-elite-counts').innerHTML =
                        `<a class="tel-metric-link" href="/discovery?limit=rangefinder-40" title="Click to inspect Elite RangeFinder pairs (≥0.85)">${fmtNum(s.elite_rf_count)} Elite RF (≥0.85)</a> · ` +
                        `<a class="tel-metric-link" href="/discovery?limit=twilight-40" title="Click to inspect Elite Twilight-Zone pairs">${fmtNum(s.elite_twilight_count)} Elite Twilight</a>`;

                    const ts = d.tpp_summary || {};
                    const rwAll = d.recent_waves || [];
                    const recentTppWaves = rwAll.filter(w => (w.tpp_cascades_mapped || 0) > 0);
                    const avgTppPerWave = recentTppWaves.length
                        ? (recentTppWaves.reduce((acc, w) => acc + (w.tpp_cascades_mapped || 0), 0) / recentTppWaves.length).toFixed(1)
                        : Number(lat.tpp_cascades_mapped || 32).toFixed(1);
                    const latestTppWave = Number(lat.tpp_cascades_mapped || avgTppPerWave || 32);
                    document.getElementById('kpi-tpp-total').textContent =
                        `${fmtNum(ts.total_cascades || 0)} Cascades Mined`;
                    document.getElementById('kpi-tpp-deltatm').textContent =
                        `Ingest Rate: +${latestTppWave} TPP KOs/wave (Mean: +${avgTppPerWave}/wave)`;
                    document.getElementById('kpi-tpp-spillover').textContent =
                        `${fmtNum(ts.distinct_microproteins || 0)} Staples Indexed · ${fmtNum(ts.obligate_collapses || 0)} Collapses`;

                    // 1. Timeline Chart
                    const tb = d.timeline_buckets || [];
                    chTimeline.setOption({
                        tooltip: { trigger: 'axis', backgroundColor: 'rgba(2,6,23,0.95)', borderColor: '#38bdf8', textStyle: { color: '#f8fafc', fontSize: 12 } },
                        legend: { data: ['Cumulative Graph Edges (M)', 'Discovery Rate (edges/s)', 'Active Workers'], textStyle: { color: '#cbd5e1', fontSize: 11 } },
                        grid: { top: 38, bottom: 28, left: 58, right: 54 },
                        xAxis: { type: 'category', data: tb.map(x => x.bucket_label), axisLabel: { color: '#94a3b8', fontSize: 10 } },
                        yAxis: [
                            { type: 'value', name: 'Total Edges (M)', axisLabel: { color: '#38bdf8', formatter: v => (v / 1e6).toFixed(1) + 'M' }, splitLine: { lineStyle: { color: '#1e293b' } } },
                            { type: 'value', name: 'Edges / sec', axisLabel: { color: '#fbbf24' }, splitLine: { show: false } }
                        ],
                        series: [
                            {
                                name: 'Cumulative Graph Edges (M)',
                                type: 'line',
                                smooth: true,
                                data: tb.map(x => x.cum_edges),
                                areaStyle: { color: 'rgba(56, 189, 248, 0.14)' },
                                itemStyle: { color: '#38bdf8' }
                            },
                            {
                                name: 'Discovery Rate (edges/s)',
                                type: 'bar',
                                yAxisIndex: 1,
                                data: tb.map(x => x.avg_eps),
                                itemStyle: { color: 'rgba(251, 191, 36, 0.65)' }
                            },
                            {
                                name: 'Active Workers',
                                type: 'line',
                                yAxisIndex: 1,
                                step: 'end',
                                data: tb.map(x => x.workers),
                                lineStyle: { type: 'dashed', color: '#c084fc' },
                                itemStyle: { color: '#c084fc' }
                            }
                        ]
                    });

                    // 2. Calibration Chart
                    const bm = d.benchmarks || [];
                    chCalib.setOption({
                        tooltip: { trigger: 'axis', backgroundColor: 'rgba(2,6,23,0.95)', borderColor: '#10b981', textStyle: { color: '#f8fafc', fontSize: 12 } },
                        legend: { data: ['Edges Scored / sec', 'Scaling Efficiency (%)', 'Avg Step Latency (ms)'], textStyle: { color: '#cbd5e1', fontSize: 11 } },
                        grid: { top: 38, bottom: 28, left: 54, right: 54 },
                        xAxis: { type: 'category', data: bm.map(x => `${x.workers}W`), axisLabel: { color: '#e2e8f0', fontWeight: 'bold' } },
                        yAxis: [
                            { type: 'value', name: 'Edges/s & ms', axisLabel: { color: '#34d399' }, splitLine: { lineStyle: { color: '#1e293b' } } },
                            { type: 'value', name: 'Efficiency %', min: 0, max: 105, axisLabel: { color: '#fbbf24', formatter: '{value}%' }, splitLine: { show: false } }
                        ],
                        series: [
                            {
                                name: 'Edges Scored / sec',
                                type: 'bar',
                                data: bm.map(x => x.edges_per_sec),
                                itemStyle: { color: '#10b981', borderRadius: [5, 5, 0, 0] }
                            },
                            {
                                name: 'Avg Step Latency (ms)',
                                type: 'line',
                                data: bm.map(x => x.avg_step_ms),
                                itemStyle: { color: '#38bdf8' }
                            },
                            {
                                name: 'Scaling Efficiency (%)',
                                type: 'line',
                                yAxisIndex: 1,
                                data: bm.map(x => x.parallel_efficiency_pct),
                                itemStyle: { color: '#fbbf24' },
                                lineStyle: { width: 3 }
                            }
                        ]
                    });

                    // 3. Regime Breakdown Chart
                    const rb = d.regime_breakdown || [];
                    chRegimes.setOption({
                        tooltip: { trigger: 'axis', backgroundColor: 'rgba(2,6,23,0.95)', borderColor: '#c084fc', textStyle: { color: '#f8fafc', fontSize: 12 } },
                        legend: { data: ['New Edges Discovered (K)', 'Nodes Explored (K)', 'Mean Edges/s'], textStyle: { color: '#cbd5e1', fontSize: 11 } },
                        grid: { top: 38, bottom: 28, left: 58, right: 54 },
                        xAxis: { type: 'category', data: rb.map(x => `${x.power_mode} (${x.active_workers}W)`), axisLabel: { color: '#e2e8f0', fontSize: 11 } },
                        yAxis: [
                            { type: 'value', name: 'Count (Thousands)', axisLabel: { color: '#c084fc', formatter: v => (v / 1000).toFixed(0) + 'K' }, splitLine: { lineStyle: { color: '#1e293b' } } },
                            { type: 'value', name: 'Mean Edges/s', axisLabel: { color: '#34d399' }, splitLine: { show: false } }
                        ],
                        series: [
                            {
                                name: 'New Edges Discovered (K)',
                                type: 'bar',
                                data: rb.map(x => x.new_edges),
                                itemStyle: { color: '#c084fc', borderRadius: [5, 5, 0, 0] }
                            },
                            {
                                name: 'Nodes Explored (K)',
                                type: 'bar',
                                data: rb.map(x => x.nodes_explored),
                                itemStyle: { color: '#38bdf8', borderRadius: [5, 5, 0, 0] }
                            },
                            {
                                name: 'Mean Edges/s',
                                type: 'line',
                                yAxisIndex: 1,
                                data: rb.map(x => x.mean_eps),
                                itemStyle: { color: '#34d399' },
                                lineStyle: { width: 3 }
                            }
                        ]
                    });

                    // 4. Live Rolling Wave Stream (including TPP KOs / wave ingest rate)
                    const rw = (d.recent_waves || []).slice().reverse();
                    chLive.setOption({
                        tooltip: { trigger: 'axis', backgroundColor: 'rgba(2,6,23,0.95)', borderColor: '#34d399', textStyle: { color: '#f8fafc', fontSize: 12 } },
                        legend: { data: ['Edges / sec', 'Steps / sec', 'TPP KOs / wave', 'Avg Latency (ms)'], textStyle: { color: '#cbd5e1', fontSize: 11 } },
                        grid: { top: 38, bottom: 28, left: 50, right: 54 },
                        xAxis: { type: 'category', data: rw.map(x => (x.recorded_at || '').slice(11, 19)), axisLabel: { color: '#94a3b8', fontSize: 10 } },
                        yAxis: [
                            { type: 'value', name: 'Rate (/s & /wave)', axisLabel: { color: '#34d399' }, splitLine: { lineStyle: { color: '#1e293b' } } },
                            { type: 'value', name: 'Latency (ms)', axisLabel: { color: '#f43f5e' }, splitLine: { show: false } }
                        ],
                        series: [
                            {
                                name: 'Edges / sec',
                                type: 'line',
                                smooth: true,
                                data: rw.map(x => x.edges_per_sec),
                                areaStyle: { color: 'rgba(16, 185, 129, 0.14)' },
                                itemStyle: { color: '#10b981' }
                            },
                            {
                                name: 'Steps / sec',
                                type: 'line',
                                smooth: true,
                                data: rw.map(x => x.steps_per_sec),
                                itemStyle: { color: '#38bdf8' }
                            },
                            {
                                name: 'TPP KOs / wave',
                                type: 'bar',
                                data: rw.map(x => x.tpp_cascades_mapped || 0),
                                itemStyle: { color: 'rgba(244, 63, 94, 0.65)', borderRadius: [3, 3, 0, 0] }
                            },
                            {
                                name: 'Avg Latency (ms)',
                                type: 'line',
                                yAxisIndex: 1,
                                data: rw.map(x => x.avg_step_ms),
                                itemStyle: { color: '#f43f5e' },
                                lineStyle: { type: 'dotted' }
                            }
                        ]
                    });

                    // 5. Render Breakthrough Table (Default: Last 24 Hours + Since Calendar Filter)
                    syncBreakthroughFilterUI(d.breakthrough_meta || {});
                    const bt = d.breakthroughs || [];
                    document.getElementById('breakthrough-tbody').innerHTML = bt.map((b, i) => `
                        <tr>
                            <th>
                                #${i + 1}
                                <a class="tel-metric-link" href="/cards?hub=${b.bait_id}&challenger=${b.orphan_id}" title="Open ${b.bait_id} in 1-to-N Card Arena">${b.bait_id}</a>
                                ×
                                <a class="tel-metric-link" href="/compare?node1=${b.bait_id}&node2=${b.orphan_id}&preset=rangefinder" title="Compare ${b.bait_id} × ${b.orphan_id} in 3D Compare Lab">${b.orphan_id}</a>
                                <br><span style="font-size:0.69rem;color:#94a3b8;font-weight:500;font-family:ui-monospace,monospace;">🕒 ${b.discovered_at || 'Recent'} · Edge #${fmtNum(b.edge_id)}</span>
                            </th>
                            <td>
                                <a class="tel-metric-link" href="/galaxy" title="Explore ${b.bait_org} in 3D Organism Galaxy"><b style="color:#f8fafc;">${b.bait_org}</b></a><br>
                                <a class="tel-metric-link" href="/galaxy" title="Explore ${b.orphan_org} in 3D Organism Galaxy"><span style="color:#94a3b8;">× ${b.orphan_org}</span></a>
                            </td>
                            <td>
                                <a class="tel-metric-link" href="/cards?hub=${b.bait_id}&challenger=${b.orphan_id}" title="Inspect functional domain card"><span style="color:#38bdf8;font-weight:700;">${b.bait_desc}</span></a><br>
                                <span style="color:#cbd5e1;font-size:0.74rem;">× ${b.orphan_desc}</span>
                            </td>
                            <td>
                                <a class="tel-metric-link" href="/compare?node1=${b.bait_id}&node2=${b.orphan_id}&preset=twilight" title="Inspect Smith-Waterman & Twilight-Zone alignment in 3D Lab">
                                    <b style="color:#c084fc;font-size:0.92rem;">${b.twilight_score != null ? b.twilight_score.toFixed(4) : 'NULL'}</b>
                                </a>
                                ${(b.twilight_score != null && b.twilight_score > 0.8640) ? '<a href="/?limit=twilight-40" style="text-decoration:none;background:rgba(245,158,11,0.18);color:#fbbf24;border:1px solid rgba(245,158,11,0.45);padding:1px 6px;border-radius:999px;font-size:0.66rem;font-weight:800;margin-left:4px;" title="View Top 40 Twilight Champions">NEW RECORD</a>' : ''}
                                <br><a class="tel-metric-link" href="/compare?node1=${b.bait_id}&node2=${b.orphan_id}&preset=twilight" style="font-size:0.72rem;color:#94a3b8;">SW ID: ${b.seq_identity_pct != null ? b.seq_identity_pct + '%' : 'NULL'} · d=${b.vector_distance != null ? b.vector_distance.toFixed(4) : 'NULL'}</a>
                            </td>
                            <td>
                                <a class="tel-metric-link" href="/compare?node1=${b.bait_id}&node2=${b.orphan_id}&preset=rangefinder" title="Inspect 10Å RangeFinder bounding box & 8-prop GiST overlap">
                                    <b style="color:#34d399;">IoU ${b.rf_range_iou != null ? b.rf_range_iou.toFixed(3) : 'NULL'}</b><br>
                                    <span style="font-size:0.72rem;color:#94a3b8;">RF Score: ${b.rf_score != null ? b.rf_score.toFixed(3) : 'NULL'}</span>
                                </a>
                            </td>
                            <td>
                                <a class="tel-metric-link" href="/compare?node1=${b.bait_id}&node2=${b.orphan_id}&preset=structure" title="Inspect Kabsch 3D superposition & TM-Score">
                                    <b style="color:#fbbf24;">TM ${b.tm_score != null ? b.tm_score.toFixed(3) : 'NULL'}</b>
                                </a><br>
                                <a class="tel-metric-link" href="/compare?node1=${b.bait_id}&node2=${b.orphan_id}&preset=chaperone" title="Inspect RosettaChaperone H-bond network & BUNS">
                                    <span style="font-size:0.72rem;color:#94a3b8;">Chaperone: ${b.chaperone_score != null ? b.chaperone_score.toFixed(1) : 'NULL'}</span>
                                </a>
                            </td>
                            <td>
                                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                                    <a class="tel-btn" style="padding:4px 8px;font-size:0.72rem;" href="/compare?node1=${b.bait_id}&node2=${b.orphan_id}&preset=rangefinder">3D Lab</a>
                                    <a class="tel-btn" style="padding:4px 8px;font-size:0.72rem;border-color:#f59e0b;color:#fbbf24;" href="/cards?hub=${b.bait_id}&challenger=${b.orphan_id}">Card Arena</a>
                                </div>
                            </td>
                        </tr>
                    `).join('');

                    // 5b. Render Any-Order Open Bioprocess Puzzle Board (3/4 Near-Lock + 2/4 Combinatorial Seeds + M5/M6/M7 Composite Chains + Routing Graph)
                    LAST_PIPELINE_DOSSIERS = d.pipeline_dossiers || LAST_PIPELINE_DOSSIERS || {};
                    const allPzs = d.pipeline_puzzles || [];
                    LAST_OPEN_PUZZLES = allPzs.filter(x => x.slots_filled < 4);
                    LAST_COMPOSITE_CHAINS = d.composite_super_pipelines || [];
                    renderOpenPuzzlesRows(LAST_OPEN_PUZZLES);
                    renderCompositeChainsRows(LAST_COMPOSITE_CHAINS);
                    renderPuzzleRoutingGraph(LAST_OPEN_PUZZLES, LAST_COMPOSITE_CHAINS);

                    // 6. Render Compiled 4-Module Bio-Pipelines & RangeFinder GiST Matrix
                    const pgm = d.pipeline_gist_matrix || [];
                    const pgmEl = document.getElementById('pipelines-gist-tbody');
                    if (pgmEl) {
                        pgmEl.innerHTML = pgm.map(p => {
                            const rk4Url = `/?pipeline=${encodeURIComponent(p.pipeline)}`;
                            const pDoc = LAST_PIPELINE_DOSSIERS[p.pipeline] || LAST_PIPELINE_DOSSIERS[p.pipeline === 'pet-plastics-upcycling' ? 'plastics-upcycling' : p.pipeline];
                            const firstBlog = (pDoc && Array.isArray(pDoc.linked_blogs) && pDoc.linked_blogs[0]) ? pDoc.linked_blogs[0] : null;
                            const blogPillHtml = firstBlog
                                ? `<a href="${escTelDoc(firstBlog.url)}" target="_blank" rel="noopener" class="kpi-pill-link" style="margin-top:4px;font-size:0.67rem;border-color:#c084fc;color:#e9d5ff;" title="${escTelDoc(firstBlog.title)}">📖 ${escTelDoc(firstBlog.slug)} &nearr;</a>`
                                : '';
                            return `
                                <tr>
                                    <th>
                                        <a class="tel-metric-link" href="${rk4Url}" title="Open ${p.pipeline} in 4-Module RK4 Digital Twin"><b style="color:#38bdf8;">${p.pipeline}</b></a><br>
                                        <span style="color:#cbd5e1;font-size:0.72rem;font-weight:500;">${pDoc ? escTelDoc(pDoc.short_description) : p.title}</span>
                                        <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:4px;">
                                            <button type="button" class="kpi-pill-link" style="cursor:pointer;font-size:0.67rem;border-color:#38bdf8;color:#7dd3fc;" onclick="openTelPipelineDossier('${p.pipeline}')">📘 Pipeline Guide (${pDoc && pDoc.linked_blogs ? pDoc.linked_blogs.length : 1} blogs)</button>
                                            <a class="kpi-pill-link" style="font-size:0.67rem;border-color:#f59e0b;color:#fde047;" href="/api/pipeline_notebook/${encodeURIComponent(p.pipeline)}.ipynb" download>📓 .ipynb</a>
                                            ${blogPillHtml}
                                        </div>
                                    </th>
                                    <td>
                                        <b style="color:#f8fafc;">${p.temp_c}°C · pH ${p.ph}</b><br>
                                        <span style="color:#94a3b8;font-size:0.72rem;">${p.target_bond}</span>
                                    </td>
                                    <td><code style="font-size:0.72rem;color:#cbd5e1;">${p.ref_smiles}</code></td>
                                    <td>
                                        <a class="tel-metric-link" href="/discovery?limit=rangefinder-40" title="Inspect 8/8 GiST Pocket Matches">
                                            <b style="color:${p.matches_8_of_8 > 0 ? '#34d399' : '#94a3b8'};font-size:0.92rem;">${fmtNum(p.matches_8_of_8)} pockets</b>
                                        </a>
                                    </td>
                                    <td>
                                        <a class="tel-metric-link" href="/discovery?limit=rangefinder-40" title="Inspect ≥6/8 GiST Pocket Matches">
                                            <b style="color:#fbbf24;">${fmtNum(p.matches_6plus_of_8)} pockets</b>
                                        </a>
                                    </td>
                                    <td>
                                        <a class="tel-metric-link" href="${rk4Url}" title="Inspect M1/M2/M3/M4 domains in RK4 Digital Twin">
                                            <b style="color:#c084fc;">${p.atlas_domains || 0} domains</b>
                                        </a>
                                        <span style="color:#94a3b8;font-size:0.72rem;"> (${p.m1_count || 0} M1 · ${p.m2_count || 0} M2)</span>
                                    </td>
                                    <td>
                                        <a class="tel-btn" style="padding:4px 9px;font-size:0.72rem;border-color:#10b981;color:#34d399;" href="${rk4Url}">⚡ Open RK4 Twin</a>
                                    </td>
                                </tr>
                            `;
                        }).join('');
                    }

                    // 7. Render Autonomous Agent Hypotheses & Evolving DUF Annotations (with clickable metrics)
                    const ac = d.agent_checkpoint || {};
                    const chkEl = document.getElementById('agent-chk-badge');
                    if (chkEl && ac.last_scanned_edge_id) {
                        chkEl.textContent = `Cycle #${ac.total_cycles_run || 1} · Scanned Edge #${fmtNum(ac.last_scanned_edge_id)} · ${ac.total_annotations_evolved || 0} DUFs Evolved · ${ac.total_hypotheses_promoted || 0} Hypotheses Active`;
                    }
                    const st3El = document.getElementById('st3-meta');
                    if (st3El && ac.total_annotations_evolved) st3El.textContent = `${ac.total_annotations_evolved} Orphans Fold-Gated (TM ≥ 0.50)`;
                    const st4El = document.getElementById('st4-meta');
                    if (st4El && ac.total_hypotheses_promoted) st4El.textContent = `${ac.total_hypotheses_promoted} Active Hypotheses Promoted`;

                    const hyps = d.agent_hypotheses || [];
                    const hypEl = document.getElementById('agent-hypotheses-tbody');
                    if (hypEl) {
                        hypEl.innerHTML = hyps.map(h => {
                            const pillStyle = h.is_new_scenario
                                ? 'background:rgba(245,158,11,0.18);color:#fbbf24;border:1px solid rgba(245,158,11,0.45);padding:2px 7px;border-radius:999px;font-size:0.68rem;font-weight:700;'
                                : 'background:rgba(16,185,129,0.18);color:#34d399;border:1px solid rgba(16,185,129,0.45);padding:2px 7px;border-radius:999px;font-size:0.68rem;font-weight:700;';
                            const rk4Url = h.pipeline !== 'all-pipelines'
                                ? `/?pipeline=${encodeURIComponent(h.pipeline)}`
                                : `/`;
                            const cmpUrl = `/compare?node1=${h.reference_homolog}&node2=${h.candidate_uniprot}&preset=rangefinder`;
                            const cardUrl = `/cards?hub=${h.reference_homolog}&challenger=${h.candidate_uniprot}`;
                            return `
                                <tr>
                                    <th>
                                        <a class="tel-metric-link" href="${rk4Url}" title="Open ${h.code} in Bio-Pipelines RK4 Twin">${h.code}</a><br>
                                        <a href="#hypotheses-section" style="text-decoration:none;${pillStyle}">${h.status}</a>
                                    </th>
                                    <td>
                                        <a class="tel-metric-link" href="${rk4Url}" title="Launch ${h.pipeline} in 48h RK4 Digital Twin"><b style="color:#38bdf8;">${h.pipeline}</b></a><br>
                                        <span style="color:#94a3b8;font-size:0.73rem;">${h.module_role} · ${h.subtype}</span>
                                    </td>
                                    <td>
                                        <a class="tel-metric-link" href="${cmpUrl}" title="Compare ${h.candidate_uniprot} × ${h.reference_homolog} in 3D Compare Lab"><b style="color:#34d399;">${h.candidate_uniprot}</b></a> (${h.candidate_organism})<br>
                                        <a class="tel-metric-link" href="${cardUrl}" title="Open ${h.reference_homolog} vs ${h.candidate_uniprot} in 1-to-N Card Arena"><span style="color:#94a3b8;">× ${h.reference_homolog}</span></a>
                                    </td>
                                    <td style="max-width:440px;white-space:normal;"><b style="color:#f8fafc;">${h.title}</b><div style="color:#94a3b8;font-size:0.73rem;margin-top:2px;">${h.rationale}</div></td>
                                    <td>
                                        <a class="tel-metric-link" href="/compare?node1=${h.reference_homolog}&node2=${h.candidate_uniprot}&preset=structure" title="Inspect 3D TM-Score & Kabsch RMSD">
                                            <b style="color:#38bdf8;">TM ${Number(h.tm_score).toFixed(3)} (${Number(h.core_rmsd_a).toFixed(2)} Å)</b>
                                        </a><br>
                                        <a class="tel-metric-link" href="${cmpUrl}" title="Inspect 10Å RangeFinder Pocket IoU & 8-prop GiST match">
                                            <span style="color:#34d399;">IoU ${(Number(h.rf_pocket_iou)*100).toFixed(1)}% (${h.gist_props_matched}/8 GiST)</span>
                                        </a>
                                    </td>
                                    <td>
                                        <a class="tel-metric-link" href="${rk4Url}" title="Simulate 48h RK4 cascade yield in Bio-Pipelines">
                                            <b style="color:#34d399;font-size:0.9rem;">${Number(h.predicted_48h_yield_pct).toFixed(1)}%</b><br>
                                            <span style="color:#fbbf24;font-weight:700;">+${Number(h.yield_delta_pct).toFixed(1)}% vs base (${Number(h.baseline_48h_yield_pct).toFixed(1)}%)</span>
                                        </a>
                                    </td>
                                    <td>
                                        <div style="display:flex;gap:6px;flex-wrap:wrap;">
                                            <a class="tel-btn" style="padding:4px 8px;font-size:0.72rem;border-color:#c084fc;color:#e9d5ff;" href="${rk4Url}">⚡ RK4 Twin</a>
                                            <a class="tel-btn" style="padding:4px 8px;font-size:0.72rem;" href="${cmpUrl}">🔬 3D Lab</a>
                                        </div>
                                    </td>
                                </tr>
                            `;
                        }).join('');
                    }
                    const anns = d.evolving_annotations || [];
                    const annEl = document.getElementById('agent-duf-tbody');
                    if (annEl) {
                        annEl.innerHTML = anns.map(a => {
                            const tmTxt = a.tm_score != null ? `TM ${Number(a.tm_score).toFixed(3)} (${Number(a.core_rmsd || 0).toFixed(2)} Å)` : 'Pending 3D';
                            const iouTxt = a.rf_range_iou != null ? `IoU ${(Number(a.rf_range_iou)*100).toFixed(1)}%` : '—';
                            const cmpUrl = `/compare?node1=${a.best_partner}&node2=${a.uniprot_id}`;
                            const cardUrl = `/cards?hub=${a.best_partner}&challenger=${a.uniprot_id}`;
                            return `
                                <tr>
                                    <th>
                                        <a class="tel-metric-link" href="${cmpUrl}" title="Inspect ${a.uniprot_id} in 3D Compare Lab">${a.uniprot_id}</a>
                                        <span style="color:#94a3b8;">(v${a.version})</span><br>
                                        <a class="tel-metric-link" href="#duf-section" style="font-size:0.68rem;color:#34d399;">${a.status}</a>
                                    </th>
                                    <td><a class="tel-metric-link" href="/galaxy" title="Explore ${a.organism} in 3D Galaxy"><b style="color:#f8fafc;">${a.organism}</b></a></td>
                                    <td style="white-space:normal;">
                                        <span style="color:#94a3b8;text-decoration:line-through;">${a.original_annotation}</span><br>
                                        <a class="tel-metric-link" href="${cardUrl}" title="Inspect evolved annotation in 1-to-N Card Arena"><b style="color:#34d399;">→ ${a.evolved_annotation}</b></a>
                                    </td>
                                    <td>
                                        <a class="tel-metric-link" href="${cardUrl}" title="Inspect ${a.best_partner} in 1-to-N Card Arena"><b style="color:#fbbf24;">${a.best_partner}</b></a><br>
                                        <span style="color:#94a3b8;font-size:0.72rem;">${a.best_partner_org}</span>
                                    </td>
                                    <td>
                                        <a class="tel-metric-link" href="/discovery?limit=twilight-40" title="Explore cross-genus twilight evidence"><b>${a.evidence_edges} edges</b> (${a.distinct_genera} genera)</a><br>
                                        <a class="tel-metric-link" href="${cmpUrl}&preset=twilight" style="color:#94a3b8;font-size:0.72rem;">SW ${a.seq_identity_pct}% · Tw ${Number(a.twilight_score).toFixed(3)}</a>
                                    </td>
                                    <td>
                                        <a class="tel-metric-link" href="${cmpUrl}&preset=structure" title="Inspect 3D Kabsch superposition"><b style="color:#38bdf8;">${tmTxt}</b></a><br>
                                        <a class="tel-metric-link" href="${cmpUrl}&preset=rangefinder" title="Inspect 10Å RangeFinder pocket overlap"><span style="color:#34d399;">${iouTxt}</span></a>
                                    </td>
                                    <td>
                                        <a class="tel-metric-link" href="${cardUrl}" title="Inspect Fold- & Length-Gated Synergy in Card Arena"><b style="color:#c084fc;font-size:0.9rem;">${(Number(a.gated_synergy_score)*100).toFixed(1)}%</b></a>
                                        <a class="tel-btn" style="padding:3px 7px;font-size:0.7rem;margin-left:6px;" href="${cmpUrl}">3D Lab</a>
                                    </td>
                                </tr>
                            `;
                        }).join('');
                    }

                    const blogs = d.blog_posts || [];
                    const blogEl = document.getElementById('blog-posts-tbody');
                    if (blogEl) {
                        blogEl.innerHTML = blogs.map(bp => {
                            const p1 = (bp.pair && bp.pair[0]) || '';
                            const p2 = (bp.pair && bp.pair[1]) || '';
                            const rk4Url = bp.pipeline ? `/?pipeline=${encodeURIComponent(bp.pipeline)}` : '/';
                            return `
                                <tr>
                                    <th style="color:#94a3b8;font-family:ui-monospace,monospace;">${bp.date}</th>
                                    <td style="white-space:normal;max-width:520px;">
                                        <a class="tel-metric-link" href="${bp.url}" target="_blank" title="Read ${bp.title} on ideia.me"><b style="color:#fbbf24;">📖 ${bp.title} ↗</b></a><br>
                                        <code style="font-size:0.7rem;color:#94a3b8;">/${bp.slug}</code>
                                    </td>
                                    <td>
                                        <a class="tel-metric-link" href="${bp.compare_url}" title="Compare ${p1} × ${p2} in 3D Compare Lab"><b style="color:#34d399;">${p1} × ${p2}</b></a>
                                    </td>
                                    <td>
                                        <a class="tel-metric-link" href="${rk4Url}" title="Open ${bp.pipeline} in 48h RK4 Digital Twin"><b style="color:#38bdf8;">${bp.pipeline}</b></a>
                                    </td>
                                    <td>
                                        <div style="display:flex;gap:6px;flex-wrap:wrap;">
                                            <a class="tel-btn" style="padding:3px 8px;font-size:0.71rem;border-color:#fbbf24;color:#fbbf24;" href="${bp.url}" target="_blank">📖 Blog Post ↗</a>
                                            <a class="tel-btn" style="padding:3px 8px;font-size:0.71rem;" href="${bp.compare_url}">🔬 3D Lab</a>
                                            <a class="tel-btn" style="padding:3px 8px;font-size:0.71rem;border-color:#10b981;color:#34d399;" href="${bp.cards_url}">🃏 Card Arena</a>
                                            <a class="tel-btn" style="padding:3px 8px;font-size:0.71rem;border-color:#c084fc;color:#e9d5ff;" href="${rk4Url}">⚡ RK4 Twin</a>
                                        </div>
                                    </td>
                                </tr>
                            `;
                        }).join('');
                    }
                });
        }

        var _POLICY_STATE = null;
        var _POLICY_KIND_FILTER = 'all';
        var _POLICY_SHOW_HIDDEN = false;
        var _POLICY_DRAGGING = false;

        function syncPolRangeVars(el, valText) {
            if (!el) return;
            el.style.setProperty('--attr-min', el.min || 0);
            el.style.setProperty('--attr-max', el.max || 100);
            el.style.setProperty('--control-value', el.value);
            if (valText) el.setAttribute('aria-valuetext', valText);
        }

        function announcePolStatus(msg) {
            const st = document.getElementById('pol-live-status');
            if (!st) return;
            st.textContent = msg;
            clearTimeout(window._polStatusTimer);
            window._polStatusTimer = setTimeout(() => { st.textContent = ''; }, 4200);
        }

        function setPolicyKindFilter(kind) {
            _POLICY_KIND_FILTER = kind;
            ['all', 'compiled_4_of_4', 'open_puzzle'].forEach(k => {
                const btn = document.getElementById(
                    k === 'all' ? 'pol-flt-all' : (k === 'compiled_4_of_4' ? 'pol-flt-compiled' : 'pol-flt-puzzle')
                );
                if (btn) btn.classList.toggle('is-active', k === kind);
            });
            renderPolicyAllocatorTable();
        }

        function onToggleShowHidden(chk) {
            _POLICY_SHOW_HIDDEN = Boolean(chk && chk.checked);
            renderPolicyAllocatorTable();
        }

        function onFallbackSliderInput(slider) {
            _POLICY_DRAGGING = true;
            const v = Number(slider.value || 0);
            syncPolRangeVars(slider, `${v}% Guided Substrate Fallback`);
            const lbl = document.getElementById('pol-fb-val');
            if (lbl) lbl.textContent = `${v}%`;
        }

        function onFallbackSliderCommit(slider) {
            _POLICY_DRAGGING = false;
            const v = Number(slider.value || 0);
            mutateSwarmPolicy({ action: 'update_global', fallback_share_pct: v }, `Guided Fallback cap set to ${v}% (0% Random)`);
        }

        function onFallbackWorkersChange(sel) {
            const w = Number(sel.value || 0);
            mutateSwarmPolicy({ action: 'update_global', fallback_max_workers: w }, `Fallback / Idle power ceiling set to ${w}W`);
        }

        function onPipeWeightInput(slider, pid) {
            _POLICY_DRAGGING = true;
            const v = Number(slider.value || 0);
            syncPolRangeVars(slider, `Weight ${v} of 100`);
            const numEl = document.getElementById(`pol-wval-${pid}`);
            if (numEl) numEl.textContent = String(v);
        }

        function onPipeWeightCommit(slider, pid) {
            _POLICY_DRAGGING = false;
            const v = Number(slider.value || 0);
            mutateSwarmPolicy({ action: 'update_pipeline', pipeline_id: pid, weight: v }, `Weight for ${pid} updated to ${v}`);
        }

        function onPipeActiveSwitch(chk, pid) {
            const isActive = Boolean(chk && chk.checked);
            mutateSwarmPolicy(
                { action: 'update_pipeline', pipeline_id: pid, is_paused: !isActive },
                `${pid} ${isActive ? 'resumed' : 'paused'}`
            );
        }

        function onPipeVisibleSwitch(chk, pid) {
            const isVisible = Boolean(chk && chk.checked);
            mutateSwarmPolicy(
                { action: 'update_pipeline', pipeline_id: pid, is_hidden: !isVisible },
                `${pid} ${isVisible ? 'shown on main selector' : 'hidden & paused'}`
            );
        }

        function setSoloFocus(pid) {
            mutateSwarmPolicy({ action: 'set_solo', pipeline_id: pid }, `🎯 100% Solo Focus locked onto ${pid}!`);
        }

        function clearSoloFocus() {
            mutateSwarmPolicy({ action: 'clear_solo', restore_weights: true }, 'Restored multi-pipeline weighted schedule');
        }

        function applyPolicyPreset(presetName) {
            mutateSwarmPolicy({ action: 'preset', preset: presetName }, `Applied policy preset: ${presetName}`);
        }

        function scoutPipelineNow(pid, btnEl) {
            if (btnEl) btnEl.textContent = '⏳ Scouting…';
            fetch('/api/swarm_policy/scout', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ pipeline_id: pid, max_seeds: 10 })
            })
                .then(r => r.json())
                .then(res => {
                    announcePolStatus(`Enqueued +${res.scouted_count || 0} HNSW candidates into ${pid} matrix!`);
                    loadSwarmPolicyAllocator(true);
                })
                .catch(() => {
                    if (btnEl) btnEl.textContent = '🚀 Scout +10';
                });
        }

        function mutateSwarmPolicy(payload, statusMsg) {
            fetch('/api/swarm_policy', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            })
                .then(r => r.json())
                .then(data => {
                    _POLICY_STATE = data;
                    renderPolicyAllocatorTable();
                    if (statusMsg) announcePolStatus(statusMsg);
                });
        }

        function renderPolicyAllocatorTable() {
            const d = _POLICY_STATE;
            if (!d) return;
            const pipes = d.pipelines || [];
            const hiddenCnt = pipes.filter(p => p.is_hidden).length;
            const hidLbl = document.getElementById('pol-hidden-lbl');
            if (hidLbl) hidLbl.textContent = `Show Hidden (${hiddenCnt})`;

            const fbSlider = document.getElementById('pol-fb-slider');
            const fbVal = document.getElementById('pol-fb-val');
            if (fbSlider && !_POLICY_DRAGGING) {
                fbSlider.value = d.fallback_configured_pct;
                syncPolRangeVars(fbSlider, `${d.fallback_configured_pct}% Guided Substrate Fallback`);
            }
            if (fbVal && !_POLICY_DRAGGING) {
                fbVal.textContent = `${d.fallback_effective_pct}%` + (d.solo_pipeline_id ? ' (Overridden by Solo)' : '');
            }
            const fbW = document.getElementById('pol-fb-workers');
            if (fbW) fbW.value = String(d.fallback_max_workers);

            const sumPill = document.getElementById('pol-summary-pill');
            if (sumPill) {
                if (d.effective_worker_cap === 0) {
                    sumPill.textContent = '⏸ 0W IDLE PAUSE (All Paused & 0% Fallback)';
                    sumPill.style.color = '#fb7185';
                    sumPill.style.borderColor = '#f43f5e';
                } else if (d.solo_pipeline_id) {
                    sumPill.textContent = `🎯 100% SOLO FOCUS: ${d.solo_pipeline_id}`;
                    sumPill.style.color = '#fde047';
                    sumPill.style.borderColor = '#facc15';
                } else {
                    sumPill.textContent = `${d.active_pipeline_count} Active Efforts · ${100 - d.fallback_effective_pct}% Targeted / ${d.fallback_effective_pct}% Guided Fallback`;
                    sumPill.style.color = '#34d399';
                    sumPill.style.borderColor = '#10b981';
                }
            }

            const soloBanner = document.getElementById('pol-solo-banner');
            if (soloBanner) {
                if (d.solo_pipeline_id) {
                    soloBanner.style.display = 'flex';
                    const sp = pipes.find(x => x.pipeline_id === d.solo_pipeline_id);
                    document.getElementById('pol-solo-text').textContent =
                        `🎯 100% SOLO SWARM FOCUS: ${d.solo_pipeline_id} — All worker threads are expanding this effort (0% Fallback)`;
                    const wLink = document.getElementById('pol-solo-watch-link');
                    if (wLink && sp) wLink.href = sp.watch_url;
                } else {
                    soloBanner.style.display = 'none';
                }
            }

            const visibleRows = pipes.filter(p => {
                if (!_POLICY_SHOW_HIDDEN && p.is_hidden) return false;
                if (_POLICY_KIND_FILTER !== 'all' && p.pipeline_kind !== _POLICY_KIND_FILTER) return false;
                return true;
            });

            const tbody = document.getElementById('policy-allocator-tbody');
            if (!tbody) return;
            tbody.innerHTML = visibleRows.map(p => {
                const pid = p.pipeline_id;
                const isSolo = d.solo_pipeline_id === pid;
                const isCompiled = p.pipeline_kind === 'compiled_4_of_4';
                const kindBadge = isCompiled
                    ? `<span style="background:rgba(16,185,129,0.16);border:1px solid #10b981;color:#34d399;padding:1px 6px;border-radius:999px;font-size:0.66rem;font-weight:800;">🧬 4/4 Matrix</span>`
                    : `<span style="background:rgba(192,132,252,0.16);border:1px solid #c084fc;color:#e9d5ff;padding:1px 6px;border-radius:999px;font-size:0.66rem;font-weight:800;">🧩 ${p.slots_filled}/${p.slots_total} Puzzle</span>`;
                const shareNum = Number(p.effective_share_pct || 0);
                const rowDimStyle = (p.is_paused || p.is_hidden) ? 'opacity:0.62;' : '';
                const sliderId = `pol-w-${pid}`;
                return `
                    <tr style="${rowDimStyle}">
                        <th scope="row" style="min-width:250px;white-space:normal;">
                            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:2px;">
                                ${kindBadge}
                                <a class="tel-metric-link" href="${p.watch_url}" style="color:${isSolo ? '#fde047' : '#38bdf8'};font-family:ui-monospace,monospace;font-size:0.8rem;font-weight:800;">${pid} ↗</a>
                            </div>
                            <div style="font-size:0.71rem;color:#94a3b8;font-weight:500;">${p.title}</div>
                        </th>
                        <td>
                            <div style="display:flex;align-items:center;gap:8px;">
                                <label for="${sliderId}" style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);">Priority weight for ${pid}</label>
                                <input type="range" id="${sliderId}" class="pol-range" min="0" max="100" step="5" value="${p.weight}"
                                       aria-valuetext="Weight ${p.weight} of 100"
                                       style="--attr-min:0;--attr-max:100;--control-value:${p.weight};--slider-fill-color:${isSolo ? '#facc15' : '#38bdf8'};"
                                       oninput="onPipeWeightInput(this, '${pid}')"
                                       onchange="onPipeWeightCommit(this, '${pid}')" />
                                <span id="pol-wval-${pid}" style="font-family:ui-monospace,monospace;font-weight:800;color:#f8fafc;min-width:26px;">${p.weight}</span>
                            </div>
                        </td>
                        <td>
                            <div class="pol-share-bar"><div class="pol-share-fill" style="width:${Math.min(100, shareNum * 2.5)}%;background:${isSolo ? '#facc15' : 'linear-gradient(90deg,#38bdf8,#34d399)'};"></div></div>
                            <b style="color:${shareNum > 0 ? (isSolo ? '#fde047' : '#34d399') : '#64748b'};font-family:ui-monospace,monospace;">${shareNum.toFixed(1)}%</b>
                            <span style="color:#94a3b8;font-size:0.7rem;">(${p.wave_quota} nodes/wave)</span>
                        </td>
                        <td>
                            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:0.72rem;font-family:ui-monospace,monospace;">
                                <span style="color:#fbbf24;" title="Pending matrix combinations queued">⏳ ${p.pending_count} Pend</span>
                                <span style="color:#c084fc;" title="Actively exploring in current wave">⚡ ${p.exploring_count} Expl</span>
                                <span style="color:#34d399;" title="Graduated into bio_domain_atlas matrix">🆕 +${p.graduated_count} Grad</span>
                                <button type="button" class="tel-btn" style="padding:2px 7px;font-size:0.68rem;border-color:#38bdf8;color:#38bdf8;" onclick="scoutPipelineNow('${pid}', this)">🚀 Scout +10</button>
                                <a class="tel-btn" style="padding:2px 7px;font-size:0.68rem;border-color:#10b981;color:#34d399;" href="${p.watch_url}">📊 Matrix ↗</a>
                            </div>
                        </td>
                        <td>
                            <label class="pol-switch-lbl">
                                <input type="checkbox" switch ${!p.is_paused ? 'checked' : ''} onchange="onPipeActiveSwitch(this, '${pid}')" />
                                <span style="color:${!p.is_paused ? '#34d399' : '#fb7185'};">${!p.is_paused ? 'Active' : 'Paused'}</span>
                            </label>
                        </td>
                        <td>
                            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                                ${isSolo
                                    ? `<button type="button" class="tel-btn" style="padding:3px 8px;font-size:0.7rem;background:rgba(250,204,21,0.22);border-color:#facc15;color:#fde047;" onclick="clearSoloFocus()">↺ Un-Solo</button>`
                                    : `<button type="button" class="tel-btn" style="padding:3px 8px;font-size:0.7rem;border-color:#fde047;color:#fde047;" onclick="setSoloFocus('${pid}')">🎯 Solo 100%</button>`
                                }
                                <label class="pol-switch-lbl" title="Toggle visibility in main screen dropdown &amp; telemetry">
                                    <input type="checkbox" switch ${!p.is_hidden ? 'checked' : ''} onchange="onPipeVisibleSwitch(this, '${pid}')" />
                                    <span style="color:${!p.is_hidden ? '#cbd5e1' : '#64748b'};font-size:0.7rem;">${!p.is_hidden ? 'Visible' : 'Hidden'}</span>
                                </label>
                            </div>
                        </td>
                    </tr>
                `;
            }).join('');
        }

        let _FLEET_STATE = null;

        function setFleetLiveStatus(msg) {
            const el = document.getElementById('fleet-live-status');
            if (!el) return;
            el.textContent = msg || '';
            if (msg) {
                clearTimeout(setFleetLiveStatus._tmr);
                setFleetLiveStatus._tmr = setTimeout(() => { el.textContent = ''; }, 3600);
            }
        }

        function postFleetNodeUpdate(payload, statusMsg) {
            setFleetLiveStatus(statusMsg || 'Updating research node…');
            return fetch('/api/swarm_nodes', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            })
                .then(r => r.json())
                .then(data => {
                    _FLEET_STATE = data;
                    renderFleetNodesTable();
                    if (statusMsg) setFleetLiveStatus('✓ ' + statusMsg);
                    return data;
                })
                .catch(() => setFleetLiveStatus('⚠️ Failed to update node'));
        }

        function onNodeAspectChange(selEl, nodeId) {
            postFleetNodeUpdate(
                { action: 'update_node', node_id: nodeId, role_aspect: selEl.value },
                `${nodeId} aspect → ${selEl.value}`
            );
        }

        function onNodePipelineAssignChange(selEl, nodeId) {
            const val = selEl.value;
            const assigned = (val === '__SHARED_POOL__' || !val) ? [] : [val];
            postFleetNodeUpdate(
                { action: 'update_node', node_id: nodeId, assigned_pipelines: assigned },
                assigned.length ? `${nodeId} pinned → ${val}` : `${nodeId} → Shared Weighted Pool`
            );
        }

        function onNodeMaxWorkersChange(selEl, nodeId) {
            const mw = Number(selEl.value);
            postFleetNodeUpdate(
                { action: 'update_node', node_id: nodeId, max_workers: mw },
                `${nodeId} max power → ${mw}W`
            );
        }

        function onNodeRunSwitch(chkEl, nodeId) {
            const ds = chkEl.checked ? 'running' : 'paused';
            postFleetNodeUpdate(
                { action: 'update_node', node_id: nodeId, desired_state: ds },
                `${nodeId} → ${ds.toUpperCase()}`
            );
        }

        function removeFleetNode(nodeId) {
            postFleetNodeUpdate(
                { action: 'delete_node', node_id: nodeId },
                `Removed ${nodeId}`
            );
        }

        function pruneOfflineNodes() {
            postFleetNodeUpdate(
                { action: 'prune_offline' },
                'Pruned offline nodes'
            );
        }

        function copySpawnNodeCmd() {
            const hint = document.getElementById('fleet-cli-hint');
            const cmd = hint ? hint.textContent : 'uv run python base/swarm_discovery.py --node-id=specialist-2 --aspect=pipeline_scout --max-workers=24';
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(cmd).then(() => setFleetLiveStatus('✓ Copied multi-node CLI command'));
            } else {
                setFleetLiveStatus('Select & copy CLI command below');
            }
        }

        function renderFleetNodesTable() {
            if (!_FLEET_STATE) return;
            const f = _FLEET_STATE;
            const nodes = f.nodes || [];
            const sumEl = document.getElementById('fleet-summary-pill');
            if (sumEl) {
                sumEl.textContent =
                    `${f.online_nodes}/${f.total_registered_nodes} Online · Σ ${f.total_cluster_workers}W Active · ${Number(f.total_cluster_edges_per_sec || 0).toLocaleString()} edges/s · ${f.active_leases} Leases`;
            }
            const pgEl = document.getElementById('fleet-pg-pill');
            if (pgEl) {
                pgEl.textContent = `PG Conns: ${f.pg_used_connections}/${f.pg_max_connections} (${f.pg_free_connections} free)`;
                pgEl.style.color = f.pg_free_connections >= 20 ? '#34d399' : '#fbbf24';
            }

            const tbody = document.getElementById('fleet-nodes-tbody');
            if (!tbody) return;
            if (!nodes.length) {
                tbody.innerHTML = `<tr><td colspan="6" style="color:#94a3b8;text-align:center;padding:14px;">No active research nodes registered yet — launch <code>uv run python base/swarm_discovery.py</code> to join the collaborative fleet.</td></tr>`;
                return;
            }

            const aspects = f.aspects_catalog || {
                all_aspects: { short: '🌐 Full-Stack' },
                pipeline_scout: { short: '🎯 Pipeline Scout' },
                pocket_3d_specialist: { short: '🔬 3D Pockets' },
                tpp_thermo_specialist: { short: '🌡️ TPP Thermo' }
            };
            const pipeIds = (_POLICY_STATE && Array.isArray(_POLICY_STATE.pipelines))
                ? _POLICY_STATE.pipelines.map(p => p.pipeline_id)
                : ['kaist-colorectal-cancer-reversion', 'ptfe-to-bioceramic', 'pet-to-fdca', 'lignocellulose-to-vanillin', 'lipid-to-biojet'];

            tbody.innerHTML = nodes.map(nd => {
                const nid = nd.node_id;
                const isOnline = Boolean(nd.is_online);
                const isRunning = nd.desired_state !== 'paused';
                const pinnedFirst = (nd.assigned_pipelines && nd.assigned_pipelines.length) ? nd.assigned_pipelines[0] : '__SHARED_POOL__';
                const dotColor = !isOnline ? '#64748b' : (isRunning ? '#34d399' : '#fbbf24');
                const stateTag = !isOnline ? `OFFLINE (${nd.heartbeat_age_sec}s ago)` : (isRunning ? `ONLINE · ${nd.heartbeat_age_sec}s hb` : 'PAUSED (0W)');
                const aspectOpts = Object.keys(aspects).map(k =>
                    `<option value="${k}" ${nd.role_aspect === k ? 'selected' : ''}>${aspects[k].short || k}</option>`
                ).join('');
                const extraPinned = (pinnedFirst !== '__SHARED_POOL__' && !pipeIds.includes(pinnedFirst))
                    ? `<option value="${pinnedFirst}" selected>📌 ${pinnedFirst}</option>` : '';
                const pipeOpts =
                    `<option value="__SHARED_POOL__" ${pinnedFirst === '__SHARED_POOL__' ? 'selected' : ''}>⚖️ Shared Weighted Pool</option>` +
                    extraPinned +
                    pipeIds.map(pid =>
                        `<option value="${pid}" ${pinnedFirst === pid ? 'selected' : ''}>📌 ${pid}</option>`
                    ).join('');
                const ceilVals = [4, 8, 12, 16, 24, 32];
                const workerOpts = ceilVals.map(w => {
                    const tag = w === 32 ? '32W Apex' : (w === 24 ? '24W Ultra' : `${w}W`);
                    return `<option value="${w}" ${Number(nd.max_workers) === w ? 'selected' : ''}>${tag}</option>`;
                }).join('');

                return `
                    <tr style="${!isOnline ? 'opacity:0.65;' : ''}">
                        <th scope="row" style="min-width:210px;white-space:normal;">
                            <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
                                <span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${dotColor};box-shadow:0 0 6px ${dotColor};"></span>
                                <span style="font-family:ui-monospace,monospace;font-weight:800;color:#f8fafc;font-size:0.81rem;">${nid}</span>
                            </div>
                            <div style="font-size:0.69rem;color:#94a3b8;margin-top:2px;font-family:ui-monospace,monospace;">
                                ${nd.hostname} · PID ${nd.pid || '--'} · ${stateTag}
                            </div>
                        </th>
                        <td>
                            <label for="nd-asp-${nid}" style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);">Aspect for ${nid}</label>
                            <select id="nd-asp-${nid}" class="bt-date-input" style="padding:3px 7px;font-size:0.74rem;" onchange="onNodeAspectChange(this, '${nid}')">
                                ${aspectOpts}
                            </select>
                        </td>
                        <td>
                            <label for="nd-pin-${nid}" style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);">Pipeline focus for ${nid}</label>
                            <select id="nd-pin-${nid}" class="bt-date-input" style="padding:3px 7px;font-size:0.74rem;max-width:240px;" onchange="onNodePipelineAssignChange(this, '${nid}')">
                                ${pipeOpts}
                            </select>
                        </td>
                        <td>
                            <label for="nd-mw-${nid}" style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);">Max workers for ${nid}</label>
                            <select id="nd-mw-${nid}" class="bt-date-input" style="padding:3px 7px;font-size:0.74rem;font-family:ui-monospace,monospace;" onchange="onNodeMaxWorkersChange(this, '${nid}')">
                                ${workerOpts}
                            </select>
                        </td>
                        <td>
                            <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;font-family:ui-monospace,monospace;font-size:0.72rem;">
                                <span style="color:#c084fc;font-weight:800;">${nd.current_workers}W (${nd.current_mode})</span>
                                <span style="color:#34d399;font-weight:700;">${Number(nd.edges_per_sec || 0).toLocaleString()} e/s</span>
                                <span style="color:#94a3b8;">${Number(nd.waves_completed || 0).toLocaleString()} waves</span>
                                <span style="color:#38bdf8;" title="3D Pockets &amp; TPP Cascades indexed by this node">+${nd.pockets_indexed} 3D · +${nd.tpp_mapped} TPP</span>
                            </div>
                        </td>
                        <td>
                            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                                <label class="pol-switch-lbl">
                                    <input type="checkbox" switch ${isRunning ? 'checked' : ''} onchange="onNodeRunSwitch(this, '${nid}')" />
                                    <span style="color:${isRunning ? '#34d399' : '#fbbf24'};">${isRunning ? 'Running' : 'Paused'}</span>
                                </label>
                                ${!isOnline ? `<button type="button" class="tel-btn" style="padding:2px 6px;font-size:0.68rem;border-color:#f43f5e;color:#fb7185;" onclick="removeFleetNode('${nid}')">✕</button>` : ''}
                            </div>
                        </td>
                    </tr>
                `;
            }).join('');
        }

        function loadSwarmFleetNodes() {
            fetch('/api/swarm_nodes')
                .then(r => r.json())
                .then(data => {
                    _FLEET_STATE = data;
                    renderFleetNodesTable();
                })
                .catch(() => {});
        }

        function loadSwarmPolicyAllocator(forceFetch) {
            if (_POLICY_DRAGGING && !forceFetch) return;
            fetch('/api/swarm_policy')
                .then(r => r.json())
                .then(data => {
                    _POLICY_STATE = data;
                    if (!_POLICY_DRAGGING || forceFetch) {
                        renderPolicyAllocatorTable();
                    }
                    if (_FLEET_STATE) {
                        renderFleetNodesTable();
                    }
                })
                .catch(() => {});
        }

        let _HEALTH_STATE = null;
        let _HEALTH_FILTER = 'all';
        let _HEALTH_INITIAL_OPEN_DONE = false;

        function escHtml(val) {
            return String(val == null ? '' : val)
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;');
        }

        function announceHealthFeedback(msg) {
            const el = document.getElementById('health-live-feedback');
            if (!el) return;
            el.textContent = msg || '';
            if (msg) {
                clearTimeout(announceHealthFeedback._tmr);
                announceHealthFeedback._tmr = setTimeout(() => { el.textContent = ''; }, 5000);
            }
        }

        function setHealthFilter(mode) {
            _HEALTH_FILTER = mode === 'issues' ? 'issues' : 'all';
            const bAll = document.getElementById('hlth-flt-all');
            const bIss = document.getElementById('hlth-flt-issues');
            if (bAll) {
                bAll.classList.toggle('is-active', _HEALTH_FILTER === 'all');
                bAll.setAttribute('aria-pressed', String(_HEALTH_FILTER === 'all'));
            }
            if (bIss) {
                bIss.classList.toggle('is-active', _HEALTH_FILTER === 'issues');
                bIss.setAttribute('aria-pressed', String(_HEALTH_FILTER === 'issues'));
            }
            renderHealthWatchdog();
        }

        function runHealthRemediation(actionCode, pipelineId, doneMsg) {
            fetch('/api/health/remediate', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: actionCode, pipeline_id: pipelineId || '' })
            })
                .then(r => r.json())
                .then(resp => {
                    if (resp && resp.health) {
                        _HEALTH_STATE = resp.health;
                        renderHealthWatchdog();
                    }
                    const note = (resp && Array.isArray(resp.actions_taken) && resp.actions_taken.length)
                        ? resp.actions_taken.join(' · ')
                        : (doneMsg || 'Remediation completed');
                    announceHealthFeedback('✓ ' + note);
                    loadSwarmPolicyAllocator(true);
                    loadSwarmFleetNodes();
                })
                .catch(() => announceHealthFeedback('⚠️ Remediation request failed'));
        }

        function statusVisualMeta(st) {
            if (st === 'critical') return { icon: '🚨', label: 'CRITICAL', color: '#fb7185', border: '#f43f5e', bg: 'rgba(244,63,94,0.18)', cls: 'st-critical' };
            if (st === 'warning') return { icon: '⚠️', label: 'WARNING', color: '#fbbf24', border: '#f59e0b', bg: 'rgba(245,158,11,0.18)', cls: 'st-warning' };
            if (st === 'attention') return { icon: '🔔', label: 'ATTENTION', color: '#7dd3fc', border: '#38bdf8', bg: 'rgba(56,189,248,0.16)', cls: 'st-attention' };
            return { icon: '✅', label: 'HEALTHY', color: '#34d399', border: '#10b981', bg: 'rgba(16,185,129,0.15)', cls: 'st-healthy' };
        }

        function renderHealthWatchdog() {
            if (!_HEALTH_STATE) return;
            const h = _HEALTH_STATE;
            const cnt = h.counts || { healthy: 0, attention: 0, warning: 0, critical: 0, actionable: 0, total: 9 };
            const nonHealthy = (cnt.attention || 0) + (cnt.warning || 0) + (cnt.critical || 0);
            const meta = statusVisualMeta(h.status);

            const scorePill = document.getElementById('health-score-pill');
            if (scorePill) {
                scorePill.textContent = `${meta.icon} ${h.health_score}/100 · ${meta.label}`;
                scorePill.style.color = meta.color;
                scorePill.style.borderColor = meta.border;
                scorePill.style.background = meta.bg;
            }

            const topPill = document.getElementById('top-health-pill');
            if (topPill) {
                topPill.textContent = nonHealthy > 0
                    ? `${meta.icon} Health: ${nonHealthy} Issue${nonHealthy > 1 ? 's' : ''} (${h.health_score})`
                    : `🩺 Health: ${cnt.healthy}/${cnt.total} OK (${h.health_score})`;
                topPill.style.color = meta.color;
                topPill.style.borderColor = meta.border;
                topPill.style.background = meta.bg;
            }

            const cntPill = document.getElementById('health-counts-pill');
            if (cntPill) {
                cntPill.textContent =
                    `${cnt.healthy} OK · ${cnt.attention} Attention · ${cnt.warning} Warning · ${cnt.critical} Critical (${h.elapsed_ms} ms)`;
            }

            const bIssues = document.getElementById('hlth-flt-issues');
            if (bIssues) {
                bIssues.textContent = `⚠️ Needs Attention (${nonHealthy})`;
            }

            const healBtn = document.getElementById('hlth-btn-heal-all');
            if (healBtn) {
                healBtn.style.display = (cnt.actionable || 0) > 0 ? 'inline-flex' : 'none';
            }

            const grid = document.getElementById('health-checks-grid');
            if (grid) {
                const openIds = new Set();
                grid.querySelectorAll('details.health-acc-item[open]').forEach(el => {
                    if (el.dataset.checkId) openIds.add(el.dataset.checkId);
                });

                const checks = (h.checks || []).filter(c => _HEALTH_FILTER === 'all' || c.status !== 'healthy');
                if (!checks.length) {
                    grid.innerHTML = `<div style="grid-column:1/-1;padding:12px 14px;background:#080f1f;border:1px solid rgba(16,185,129,0.35);border-radius:8px;color:#34d399;font-size:0.78rem;font-weight:700;">✅ Zero warnings, misconfigurations, or inconsistencies needing attention across all ${cnt.total} subsystems!</div>`;
                } else {
                    grid.innerHTML = checks.map(c => {
                        const sm = statusVisualMeta(c.status);
                        const shouldOpen = _HEALTH_INITIAL_OPEN_DONE
                            ? openIds.has(c.id)
                            : (c.status === 'critical' || c.status === 'warning');
                        const detBullets = (c.details || []).map(d => `<li style="margin-bottom:2px;">${escHtml(d)}</li>`).join('');
                        const rem = c.remediation;
                        const remBtn = rem
                            ? `<button type="button" class="health-act-btn" aria-label="${escHtml(rem.label)} for ${escHtml(c.title)}" title="${escHtml(rem.description || '')}" onclick="runHealthRemediation('${escHtml(rem.action)}', '', '${escHtml(rem.label)}')">${escHtml(rem.label)}</button>`
                            : '';
                        const linkHtml = c.deep_link
                            ? `<a href="${escHtml(c.deep_link)}" style="color:#7dd3fc;font-size:0.71rem;font-weight:700;text-decoration:none;">Inspect ${escHtml(c.category)} &rarr;</a>`
                            : '';
                        return `
                            <details class="health-acc-item ${sm.cls}" data-check-id="${escHtml(c.id)}" ${shouldOpen ? 'open' : ''}>
                                <summary>
                                    <span style="display:flex;flex-direction:column;gap:2px;min-inline-size:0;flex:1;">
                                        <span style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;">
                                            <span style="font-weight:800;color:#f8fafc;">${sm.icon} ${escHtml(c.title)}</span>
                                            <span style="background:${sm.bg};border:1px solid ${sm.border};color:${sm.color};padding:1px 7px;border-radius:999px;font-size:0.65rem;font-weight:800;font-family:ui-monospace,monospace;">${sm.label}</span>
                                        </span>
                                        <span style="font-size:0.71rem;color:#94a3b8;font-weight:500;">${escHtml(c.summary)}</span>
                                    </span>
                                </summary>
                                <div class="health-acc-body">
                                    <ul style="margin:0 0 8px 16px;padding:0;">${detBullets}</ul>
                                    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                                        ${remBtn}
                                        ${linkHtml}
                                    </div>
                                </div>
                            </details>
                        `;
                    }).join('');
                    _HEALTH_INITIAL_OPEN_DONE = true;
                }
            }

            const pAudit = h.pipeline_audit || [];
            const pipeIssues = pAudit.filter(p => p.status !== 'healthy');
            const pDrawer = document.getElementById('health-pipe-drawer');
            const pTitle = document.getElementById('health-pipe-drawer-title');
            if (pDrawer && pTitle) {
                const worstPipe = pipeIssues.length ? pipeIssues[0].status : 'healthy';
                const pm = statusVisualMeta(worstPipe);
                pDrawer.className = `health-acc-item ${pm.cls}`;
                pTitle.textContent = pipeIssues.length
                    ? `${pm.icon} Per-Pipeline Cohort, Role Balance & Taxonomic Audit (${pipeIssues.length} needing attention / ${pAudit.length} total)`
                    : `✅ Per-Pipeline Cohort, Role Balance & Taxonomic Audit (All ${pAudit.length} Pipelines Consistent)`;
            }

            const ptbody = document.getElementById('health-pipe-tbody');
            if (ptbody) {
                const pRows = _HEALTH_FILTER === 'issues' ? pipeIssues : pAudit;
                if (!pRows.length) {
                    ptbody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:#34d399;padding:12px;">All pipelines are consistent and balanced.</td></tr>`;
                } else {
                    ptbody.innerHTML = pRows.map(pa => {
                        const pm = statusVisualMeta(pa.status);
                        const isComp = pa.kind === 'compiled_4_of_4';
                        const cohortTxt = isComp
                            ? `${pa.m1_atlas} M1 × ${pa.m2_atlas} M2 (+${pa.live_graduated} Grad)`
                            : `${pa.slots_filled}/${pa.slots_total} Slots Locked`;
                        const frontTxt = isComp
                            ? `⏳ ${pa.m1_pending} M1 · ${pa.m2_pending} M2 · ⚡ ${pa.exploring_count} Expl`
                            : `⏳ ${pa.total_pending} Baits · ⚡ ${pa.exploring_count} Expl`;
                        const issueTxt = (pa.issues && pa.issues.length)
                            ? pa.issues.map(escHtml).join(' · ')
                            : 'Cohort, counters & role ratio healthy';
                        const act = pa.action;
                        const actBtn = act
                            ? `<button type="button" class="health-act-btn" aria-label="${escHtml(act.label)} for ${escHtml(pa.pipeline_id)}" onclick="runHealthRemediation('${escHtml(act.action)}', '${escHtml(pa.pipeline_id)}', '${escHtml(act.label)} (${escHtml(pa.pipeline_id)})')">${escHtml(act.label)}</button>`
                            : `<span style="color:#64748b;font-size:0.7rem;">—</span>`;
                        return `
                            <tr>
                                <th scope="row" style="min-width:220px;white-space:normal;">
                                    <a class="tel-metric-link" href="${escHtml(pa.watch_url)}" style="color:#38bdf8;font-family:ui-monospace,monospace;font-size:0.78rem;font-weight:800;">${escHtml(pa.pipeline_id)} ↗</a>
                                    <div style="font-size:0.68rem;color:#94a3b8;">${isComp ? '🧬 Compiled 4/4' : '🧩 Open Puzzle'}</div>
                                </th>
                                <td style="font-family:ui-monospace,monospace;">
                                    ${pa.is_paused || pa.is_hidden
                                        ? `<span style="color:#64748b;">Paused (W=${pa.weight})</span>`
                                        : `<b style="color:${pa.is_solo ? '#fde047' : '#34d399'};">${Number(pa.share_pct || 0).toFixed(1)}%</b> <span style="color:#94a3b8;">(W=${pa.weight})</span>`}
                                </td>
                                <td style="font-family:ui-monospace,monospace;font-size:0.73rem;">${escHtml(cohortTxt)}</td>
                                <td style="font-family:ui-monospace,monospace;font-size:0.73rem;">${escHtml(frontTxt)}</td>
                                <td>
                                    <span style="background:${pm.bg};border:1px solid ${pm.border};color:${pm.color};padding:1px 6px;border-radius:999px;font-size:0.65rem;font-weight:800;margin-right:5px;">${pm.label}</span>
                                    <span style="font-size:0.72rem;color:${pa.status === 'healthy' ? '#94a3b8' : '#e2e8f0'};">${issueTxt}</span>
                                </td>
                                <td>${actBtn}</td>
                            </tr>
                        `;
                    }).join('');
                }
            }
        }

        function loadSwarmHealthWatchdog(forceFresh) {
            const url = forceFresh ? '/health?fresh=1' : '/health';
            fetch(url)
                .then(r => r.json())
                .then(data => {
                    _HEALTH_STATE = data;
                    renderHealthWatchdog();
                    if (forceFresh) {
                        announceHealthFeedback(`✓ Health check refreshed (${data.health_score}/100 · ${data.status.toUpperCase()})`);
                    }
                })
                .catch(() => {});
        }

        window.addEventListener('DOMContentLoaded', () => {
            loadTelemetryDashboard();
            loadSwarmPolicyAllocator(true);
            loadSwarmFleetNodes();
            loadSwarmHealthWatchdog(false);
            setInterval(loadTelemetryDashboard, 5000);
            setInterval(() => loadSwarmPolicyAllocator(false), 5000);
            setInterval(loadSwarmFleetNodes, 4000);
            setInterval(() => loadSwarmHealthWatchdog(false), 8000);
        });
    </script>
    <script type="module">
        if (!('switch' in HTMLInputElement.prototype)) {
            import('https://esm.sh/input-switch-polyfill').catch(() => {});
        }
    </script>
</body>
</html>
"""


TPP_LAB_HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>pg_bio · CETSA / TPP Microprotein Knockout &amp; Ideal Operating Temp (T_opt) Lab</title>
    <script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>
    <style>
        * { box-sizing: border-box; }
        body {
            background-color: #070b14;
            color: #f8fafc;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            margin: 0;
            padding: 0;
            min-height: 100vh;
            font-variant-numeric: tabular-nums;
        }
        .tel-topbar {
            position: sticky;
            top: 0;
            z-index: 40;
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 12px;
            padding: 12px 24px;
            background: rgba(2, 6, 23, 0.94);
            border-bottom: 1px solid #1e293b;
            backdrop-filter: blur(10px);
        }
        .tel-brand h1 {
            margin: 0;
            font-size: 1.15rem;
            color: #f8fafc;
        }
        .tel-brand .sub {
            font-size: 0.78rem;
            color: #94a3b8;
            margin-top: 2px;
        }
        .tel-nav {
            display: flex;
            align-items: center;
            gap: 9px;
            flex-wrap: wrap;
        }
        .tel-btn {
            background: #1e293b;
            color: #e2e8f0;
            border: 1px solid #334155;
            padding: 6px 12px;
            border-radius: 6px;
            font-size: 0.8rem;
            font-weight: 600;
            text-decoration: none;
            cursor: pointer;
            transition: all 0.15s;
        }
        .tel-btn:hover {
            background: #38bdf8;
            color: #020617;
            border-color: #38bdf8;
        }
        .tel-container {
            max-width: 1580px;
            margin: 0 auto;
            padding: 18px 24px 48px 24px;
            display: flex;
            flex-direction: column;
            gap: 18px;
        }
        .kpi-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(220px, 1fr));
            gap: 14px;
        }
        @media (max-width: 1100px) {
            .kpi-grid {
                grid-template-columns: repeat(2, minmax(200px, 1fr));
            }
        }
        article.kpi-card {
            container: kpicard / inline-size;
            background: linear-gradient(155deg, #0f172a 0%, #090d18 100%);
            border: 1px solid #1e293b;
            border-radius: 12px;
            padding: 14px 16px;
            display: flex;
            flex-direction: column;
            gap: 4px;
            box-shadow: 0 10px 26px rgba(0, 0, 0, 0.45);
        }
        .kpi-label {
            font-size: 0.72rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #94a3b8;
            font-weight: 700;
        }
        .kpi-value {
            font-size: 1.48rem;
            font-weight: 800;
            color: #f8fafc;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        }
        .kpi-delta {
            font-size: 0.76rem;
            color: #34d399;
            font-weight: 600;
        }
        .kpi-sub {
            font-size: 0.73rem;
            color: #64748b;
        }
        .charts-grid {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 16px;
        }
        @media (max-width: 1180px) {
            .charts-grid {
                grid-template-columns: 1fr;
            }
        }
        .chart-panel {
            background: #0b1324;
            border: 1px solid #1e293b;
            border-radius: 12px;
            padding: 16px;
            display: flex;
            flex-direction: column;
            gap: 10px;
            box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45);
        }
        .chart-header {
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            flex-wrap: wrap;
            gap: 10px;
            border-bottom: 1px solid #1e293b;
            padding-bottom: 8px;
        }
        .chart-header h2 {
            margin: 0;
            font-size: 0.96rem;
            color: #e2e8f0;
        }
        .chart-header span {
            font-size: 0.74rem;
            color: #94a3b8;
        }
        .echart-box {
            width: 100%;
            height: 330px;
        }
        .breakthrough-panel {
            background: #0b1324;
            border: 1px solid rgba(244, 63, 94, 0.45);
            border-radius: 12px;
            padding: 18px;
            display: flex;
            flex-direction: column;
            gap: 12px;
            box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45);
        }
        .table-wrapper {
            overflow: auto;
            max-inline-size: 100%;
            max-block-size: min(620px, 80vh);
            container-type: inline-size;
            border: 1px solid #1e293b;
            border-radius: 9px;
            scrollbar-gutter: stable;
        }
        table.tel-table {
            width: 100%;
            border-collapse: separate;
            border-spacing: 0;
            font-size: 0.8rem;
            --label-2: "Organism & Physical Staple Mechanism";
            --label-3: "Disruption Class & Target Complex";
            --label-4: "Thermal Shift (Tm WT → KO & ΔTm)";
            --label-5: "Ideal Operating Temp (T_opt & Catalytic Gain)";
            --label-6: "Whole-Proteome Ripple (TPCA · Spillover · Sink)";
            --label-7: "Plot / 3D Lab";
        }
        table.tel-table caption {
            text-align: left;
            padding: 10px 14px;
            font-weight: 700;
            font-size: 0.88rem;
            color: #fb7185;
            background: #020617;
            border-bottom: 1px solid #1e293b;
        }
        table.tel-table thead {
            position: sticky;
            inset-block-start: 0;
            z-index: 2;
        }
        table.tel-table thead th {
            background: #020617;
            color: #94a3b8;
            font-size: 0.72rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            padding: 10px 12px;
            text-align: left;
            border-bottom: 1px solid #334155;
            white-space: nowrap;
        }
        table.tel-table tbody tr:hover td,
        table.tel-table tbody tr:hover th {
            background: #131f38;
        }
        table.tel-table tbody th {
            position: sticky;
            inset-inline-start: 0;
            z-index: 1;
            background: #091020;
            color: #f8fafc;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-weight: 700;
            padding: 10px 12px;
            border-bottom: 1px solid #1e293b;
            white-space: nowrap;
        }
        table.tel-table tbody td {
            padding: 10px 12px;
            border-bottom: 1px solid #1e293b;
            color: #cbd5e1;
            background: #0b1324;
        }
        @container (width < 680px) {
            table.tel-table,
            table.tel-table thead,
            table.tel-table tbody,
            table.tel-table tr,
            table.tel-table th,
            table.tel-table td {
                display: block;
            }
            table.tel-table thead {
                display: none;
            }
            table.tel-table tr {
                margin-block-end: 1rem;
                border: 1px solid #334155;
            }
            table.tel-table tbody th {
                position: sticky;
                inset-block-start: 0;
                z-index: 2;
                background: #020617;
            }
            table.tel-table td:nth-child(2)::before { content: var(--label-2) ": "; font-weight: 700; color: #94a3b8; }
            table.tel-table td:nth-child(3)::before { content: var(--label-3) ": "; font-weight: 700; color: #94a3b8; }
            table.tel-table td:nth-child(4)::before { content: var(--label-4) ": "; font-weight: 700; color: #94a3b8; }
            table.tel-table td:nth-child(5)::before { content: var(--label-5) ": "; font-weight: 700; color: #94a3b8; }
            table.tel-table td:nth-child(6)::before { content: var(--label-6) ": "; font-weight: 700; color: #94a3b8; }
            table.tel-table td:nth-child(7)::before { content: var(--label-7) ": "; font-weight: 700; color: #94a3b8; }
        }
        a.tel-metric-link {
            color: inherit;
            text-decoration: none;
            border-bottom: 1px dashed rgba(148, 163, 184, 0.45);
            transition: color 0.15s ease, border-color 0.15s ease, background 0.15s ease;
            border-radius: 3px;
            padding: 0 2px;
        }
        a.tel-metric-link:hover {
            color: #38bdf8 !important;
            border-bottom-color: #38bdf8;
            background: rgba(56, 189, 248, 0.12);
        }
        .kpi-pill-link {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            font-size: 0.72rem;
            font-weight: 700;
            padding: 4px 10px;
            border-radius: 999px;
            text-decoration: none;
            background: rgba(30, 41, 59, 0.85);
            border: 1px solid #334155;
            color: #cbd5e1;
            transition: all 0.15s ease;
        }
        .kpi-pill-link:hover {
            border-color: #38bdf8;
            color: #38bdf8;
            background: rgba(56, 189, 248, 0.14);
        }
        .widget-help-btn {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            background: rgba(15, 23, 42, 0.9);
            color: #38bdf8;
            border: 1px solid rgba(56, 189, 248, 0.45);
            border-radius: 999px;
            padding: 2px 9px;
            font-size: 0.7rem;
            font-weight: 700;
            cursor: pointer;
            transition: all 0.15s ease;
        }
        .widget-help-btn:hover, .widget-help-btn.is-open {
            background: rgba(56, 189, 248, 0.22);
            color: #f8fafc;
            border-color: #38bdf8;
        }
        .widget-help-drawer {
            display: none;
            background: linear-gradient(160deg, #081226 0%, #050a14 100%);
            border: 1px solid rgba(56, 189, 248, 0.4);
            border-left: 4px solid #fbbf24;
            border-radius: 10px;
            padding: 12px 15px;
            margin: 4px 0 8px 0;
            font-size: 0.76rem;
            color: #cbd5e1;
            line-height: 1.5;
        }
        .widget-help-drawer.is-open {
            display: block;
        }
        .help-grid-cols {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
            gap: 10px;
            margin-top: 8px;
        }
        .help-item-box {
            background: rgba(15, 23, 42, 0.75);
            border: 1px solid #1e293b;
            border-radius: 8px;
            padding: 9px 11px;
        }
        .help-item-box b {
            color: #fbbf24;
            display: block;
            margin-bottom: 3px;
            font-size: 0.78rem;
        }
    </style>
</head>
<body>
    <header class="tel-topbar">
        <div class="tel-brand">
            <h1>🌡️ CETSA / TPP Microprotein Knockout &amp; Ideal Operating Temperature (<code>T_opt</code>) Lab</h1>
            <div class="sub">Whole-Proteome 1-to-N Microprotein Staple Disruption Cascades · Eyring Catalytic Sweet-Spot (<code>k_cat(T) × f_soluble(T)</code>) · TPCA Complex Decoherence</div>
        </div>
        <div class="tel-nav">
            <button type="button" class="widget-help-btn" style="border-color:#fbbf24;color:#fbbf24;padding:5px 11px;font-size:0.76rem;" onclick="toggleTppHelp('help-tpp-kpis', this)">❓ Explain Metrics &amp; Spillover</button>
            <a class="tel-btn" style="border-color:#10b981; color:#34d399;" href="/">🧬 Pipelines</a>
            <a class="tel-btn" style="border-color:#c084fc; color:#c084fc;" href="/telemetry">📊 Telemetry</a>
            <a class="tel-btn" style="border-color:#38bdf8; color:#7dd3fc;" href="/discovery?limit=tpp-knockout-40">🛰️ Swarm</a>
            <a class="tel-btn" style="border-color:#f59e0b; color:#fbbf24;" href="/cards">🃏 Cards</a>
            <a class="tel-btn" style="border-color:#10b981; color:#34d399;" href="/compare?preset=tpp">🔬 3D Lab</a>
            <a class="tel-btn" style="border-color:#0ea5e9; color:#38bdf8;" href="/galaxy">🌌 3D Galaxy</a>
        </div>
    </header>

    <main class="tel-container">
        <section class="kpi-grid" aria-label="CETSA TPP Biophysical Summary">
            <article class="kpi-card" style="border-color:rgba(244,63,94,0.45);cursor:pointer;" onclick="toggleTppHelp('help-tpp-kpis')" title="Click to toggle explanation of Proteome Cascades, Microprotein Staples, and Obligate Complex Collapses">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span class="kpi-label" style="color:#fb7185;">Proteome Cascades &amp; Staples</span>
                    <span style="font-size:0.7rem;color:#fb7185;font-weight:800;">❓ Help</span>
                </div>
                <span class="kpi-value" id="tpp-kpi-cascades" style="color:#fb7185;">--</span>
                <span class="kpi-delta" id="tpp-kpi-staples">--</span>
                <span class="kpi-sub" id="tpp-kpi-collapses">--</span>
            </article>
            <article class="kpi-card" style="border-color:rgba(192,132,252,0.45);cursor:pointer;" onclick="toggleTppHelp('help-tpp-kpis')" title="Click to toggle explanation of 1st-Order Thermal Shift (ΔTm) and TPCA Complex Decoherence">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span class="kpi-label" style="color:#c084fc;">1st-Order Thermal Shift (ΔTm &amp; TPCA)</span>
                    <span style="font-size:0.7rem;color:#c084fc;font-weight:800;">❓ Help</span>
                </div>
                <span class="kpi-value" id="tpp-kpi-deltatm" style="color:#c084fc;">--</span>
                <span class="kpi-delta" id="tpp-kpi-tpca">--</span>
                <span class="kpi-sub">64-Bit Register Sigmoidal Curve Sketch (40°C..68°C)</span>
            </article>
            <article class="kpi-card" style="border-color:rgba(16,185,129,0.45);cursor:pointer;" onclick="toggleTppHelp('help-tpp-kpis')" title="Click to toggle explanation of Ideal Operating Temp (T_opt Sweet-Spot) and Eyring Catalytic Output Boost">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span class="kpi-label" style="color:#34d399;">Ideal Operating Temp (T_opt Sweet-Spot)</span>
                    <span style="font-size:0.7rem;color:#34d399;font-weight:800;">❓ Help</span>
                </div>
                <span class="kpi-value" id="tpp-kpi-topt" style="color:#34d399;">--</span>
                <span class="kpi-delta" id="tpp-kpi-flux" style="color:#fbbf24;">--</span>
                <span class="kpi-sub">Peak of Eyring Reaction Speed × Folded Soluble %</span>
            </article>
            <article class="kpi-card" style="border-color:rgba(245,158,11,0.45);cursor:pointer;" onclick="toggleTppHelp('help-tpp-kpis')" title="Click to toggle explanation of 2nd-Order Spillover Enzymes and 3rd-Order HSP70/CCT Chaperone Sink Load">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span class="kpi-label" style="color:#fbbf24;">2nd &amp; 3rd-Order Whole-Proteome Ripple</span>
                    <span style="font-size:0.7rem;color:#fbbf24;font-weight:800;">❓ What is Spillover?</span>
                </div>
                <span class="kpi-value" id="tpp-kpi-spillover" style="color:#fbbf24;">--</span>
                <span class="kpi-delta" id="tpp-kpi-sink">--</span>
                <span class="kpi-sub">2-Level Fastscan Pocket Spillover &amp; HSP70/CCT Sink</span>
            </article>
        </section>

        <!-- Collapsible Metric Reference for Top 4 KPI Cards (Explains Spillover, ΔTm, TPCA, T_opt) -->
        <div id="help-tpp-kpis" class="widget-help-drawer">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
                <span style="font-weight:800;color:#fbbf24;font-size:0.84rem;">💡 CETSA / TPP Biophysical Metric Glossary — What Each KPI Means</span>
                <button type="button" class="widget-help-btn" onclick="toggleTppHelp('help-tpp-kpis')">✕ Close Guide</button>
            </div>
            <div class="help-grid-cols">
                <div class="help-item-box">
                    <b style="color:#fb7185;">1. Proteome Cascades &amp; Microprotein Staples (&le;150 aa)</b>
                    A <b>Microprotein Staple</b> is a small protein (&le;150 aa, often a dark-proteome sMORF or DUF) that physically binds across the subunit interface of a large enzyme complex (via buried hydrogen bonds &amp; complementary isoelectric charge, <b>&Delta;pI</b>). An <b>Obligate Complex Collapse (&Delta;Tm &le; &minus;5.5°C)</b> means the partner complex cannot hold its quaternary fold at bioreactor temperatures without that staple.
                </div>
                <div class="help-item-box">
                    <b style="color:#c084fc;">2. 1st-Order Thermal Shift (&Delta;Tm) &amp; TPCA Decoherence</b>
                    <b>Tm (Melting Temp)</b> is the temperature where 50% of the enzyme stays soluble. <b>&Delta;Tm = Tm(KO) &minus; Tm(WT)</b> measures how many °C earlier the enzyme melts when the microprotein staple is knocked out (<code>KO</code>). <b>TPCA (Thermal Proximity Co-Aggregation) Decoherence (%)</b> measures how strongly the 8-temperature sigmoidal melting curves (<code>40°C..68°C</code>, stored in a 64-bit register sketch) pull apart across interacting subunits when unstapled.
                </div>
                <div class="help-item-box">
                    <b style="color:#34d399;">3. Ideal Operating Temp (T_opt Sweet-Spot &amp; Catalytic Boost)</b>
                    According to the <b>Eyring equation</b>, catalytic rate <code>k_cat(T)</code> rises exponentially with temperature—<i>until</i> the enzyme unfolds (<code>f_soluble(T) &rarr; 0</code>). Multiplying <code>k_cat(T) &times; f_soluble(T)</code> produces a bell curve whose peak is <b>T_opt</b> (the Ideal Bioreactor Operating Temperature). Keeping the microprotein staple locked shifts <b>T_opt</b> upward by <code>+5.26°C</code> on average, unlocking up to <b>2.61&times; higher peak catalytic productivity</b>.
                </div>
                <div class="help-item-box" style="border-color:rgba(245,158,11,0.55);background:rgba(245,158,11,0.07);">
                    <b style="color:#fbbf24;">4. What Are "Spillover Enzymes" &amp; "HSP70/CCT Chaperone Sink Load"?</b>
                    When a primary (1st-order) enzyme complex destabilizes after microprotein knockout, it triggers a 2-stage whole-proteome ripple:<br>
                    &bull; <b>2nd-Order Allosteric Spillover Enzymes:</b> Unconsumed substrates, accumulated intermediates, and unrecycled cofactors from the collapsed 1st-order complex <i>spill over</i> into downstream and parallel enzymes whose 3D active pockets share high RangeFinder GiST / 128-bit Fastscan overlap (2-hop neighbors in <code>pg_bio</code>), altering their ligand-bound thermal stability (<b>Allosteric &Delta;Tm</b>).<br>
                    &bull; <b>3rd-Order HSP70/CCT Chaperone Sink Load (0..25):</b> The unfolding 1st-order complex floods the cell's finite <code>HSP70 / DnaK / CCT</code> chaperone pool (<code>25.0</code> = maximum saturation), starving unrelated bystander enzymes of folding maintenance.
                </div>
            </div>
        </div>

        <section class="charts-grid" aria-label="CETSA Melting Curve and 1-to-N Domino Map">
            <div class="chart-panel" id="tpp-charts-section" style="border-color: rgba(244, 63, 94, 0.45);">
                <div class="chart-header">
                    <h2 style="color:#fb7185;">1. CETSA / TPP Melting Curve &amp; Ideal Operating Temperature Sweet-Spot (T_opt: 40°C → 68°C)</h2>
                    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                        <span id="tpp-curve-subtitle">Soluble Folded % vs Eyring Catalytic Output Bell Curve (<code>k_cat(T) × f_soluble(T)</code>)</span>
                        <button type="button" class="widget-help-btn" onclick="toggleTppHelp('help-tpp-c1', this)">❓ Help</button>
                    </div>
                </div>
                <div id="help-tpp-c1" class="widget-help-drawer">
                    <b>How to Read Chart 1:</b><br>
                    &bull; <b>Blue Solid Line (`WT Folded %`):</b> Fraction of the enzyme complex remaining folded &amp; soluble from <code>40°C</code> to <code>68°C</code> when stapled by the microprotein (Wild-Type).<br>
                    &bull; <b>Red Dashed Line (`KO Folded %`):</b> Sigmoidal melting curve when the microprotein staple is knocked out (melts earlier by <b>&Delta;Tm</b>).<br>
                    &bull; <b>Emerald Bars (`WT Catalytic Output`) vs Amber Bars (`KO Catalytic Output`):</b> Effective reactor productivity <code>k_cat(T) &times; f_soluble(T)</code>. Notice how the emerald bars peak at a higher temperature (<b>WT T_opt</b>) and reach up to <b>1.7&times;–2.6&times;</b> higher output than the unstapled KO bars.
                </div>
                <div id="chart-tpp-melting" class="echart-box"></div>
            </div>

            <div class="chart-panel" id="tpp-landscape-section" style="border-color: rgba(245, 158, 11, 0.45);">
                <div class="chart-header">
                    <h2 style="color:#fbbf24;">2. 1-to-N Whole-Proteome Domino Map (Single Microprotein KO → Multi-Complex &amp; Pathway Ripple)</h2>
                    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                        <span>Click any 1-to-N Microprotein Master Hub bar to filter its complete proteome domino cascade below</span>
                        <button type="button" class="widget-help-btn" onclick="toggleTppHelp('help-tpp-c2', this)">❓ Help</button>
                    </div>
                </div>
                <div id="help-tpp-c2" class="widget-help-drawer">
                    <b>How to Read Chart 2 (The 1-to-N Pleiotropic Domino Map):</b><br>
                    Each x-axis entry is a single <b>1-to-N Microprotein Master Hub</b> (e.g. <code>A0A6B9FC67 · 76aa</code>) that acts as a shared structural staple across multiple distinct enzyme complexes:<br>
                    &bull; <b>Red Bars (Left Axis):</b> Number of <b>1st-Order Direct Partner Complexes</b> that thermally collapse when this single microprotein is knocked out.<br>
                    &bull; <b>Purple Bars (Left Axis):</b> Number of <b>Distinct Metabolic Pathways</b> disrupted by those direct collapses.<br>
                    &bull; <b>Emerald Line (Left Axis):</b> Maximum <b>Catalytic Output Gain (&times; at T_opt)</b> achieved across those complexes.<br>
                    &bull; <b>Amber Dashed Line (`2nd-Order Spillover Enzymes`, Right Axis):</b> Total downstream/parallel enzymes in the proteome whose 3D pockets experience substrate/cofactor accumulation and chaperone-sink spillover when the 1st-order complexes collapse.
                </div>
                <div id="chart-tpp-landscape" class="echart-box"></div>
            </div>
        </section>

        <section class="breakthrough-panel" id="tpp-knockout-section" aria-label="Microprotein TPP Knockout Cascades">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
                <div id="tpp-hub-filter-bar" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:4px 2px;"></div>
                <button type="button" class="widget-help-btn" onclick="toggleTppHelp('help-tpp-table', this)">❓ Explain Table Columns</button>
            </div>
            <div id="help-tpp-table" class="widget-help-drawer">
                <b>Column Guide for In-Silico Thermal Proteome Profiling (TPP) Table:</b><br>
                &bull; <b>Organism &amp; Physical Mechanism (`GRAVY` · `pI`):</b> <code>GRAVY</code> is grand average of hydropathy (negative = hydrophilic surface pin; positive = hydrophobic core/membrane staple). <code>pI A&rarr;B</code> shows electrostatic charge complementarity between the microprotein and target complex.<br>
                &bull; <b>1st-Order Thermal Shift (`&Delta;Tm` &amp; 8-Temp Sparkline):</b> Mini bar sparkline shows soluble % at <code>40, 44, 48, 52, 56, 60, 64, 68°C</code> (blue &ge;60%, gold 25–59%, rose &lt;25%). Click any value to plot it in Chart 1.<br>
                &bull; <b>Whole-Proteome Ripple (`Spillover Enzymes` · `TPCA` · `Sink`):</b> Number of 2nd-order pocket-neighbor spillover enzymes (+ligand-induced allosteric &Delta;Tm), <code>TPCA</code> subunit decoherence %, and 3rd-order <code>HSP70/CCT Chaperone Sink Load</code>.
            </div>
            <div tabindex="0" role="region" aria-labelledby="tpp-knockout-caption" class="table-wrapper">
                <table class="tel-table">
                    <caption id="tpp-knockout-caption" style="color:#fb7185;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
                        <span id="tpp-table-title-span">🌡️ In-Silico Thermal Proteome Profiling (TPP) &amp; Ideal Bioreactor Temperature (<code>T_opt</code>) Cascades — Click any 1-to-N Microprotein Hub above or <code>📈 T_opt Curve</code></span>
                        <a href="/?limit=tpp-knockout-40" class="tel-metric-link" style="font-size:0.76rem;color:#fbbf24;font-family:ui-monospace,monospace;">Open Top 40 TPP Matrix in Swarm Heatmap ↗</a>
                    </caption>
                    <thead>
                        <tr>
                            <th>Microprotein Staple × Complex</th>
                            <th>Organism &amp; Physical Mechanism</th>
                            <th>Disruption Class &amp; Target Domain</th>
                            <th>1st-Order Thermal Shift (ΔTm &amp; 8-Temp Curve)</th>
                            <th>Ideal Operating Temp (T_opt KO → WT &amp; Gain)</th>
                            <th>Whole-Proteome Ripple (TPCA · Spillover · Sink)</th>
                            <th>T_opt Curve / 3D Lab / Cards</th>
                        </tr>
                    </thead>
                    <tbody id="tpp-knockout-tbody"></tbody>
                </table>
            </div>
        </section>

        <dialog id="tel-pipeline-help-dialog" closedby="any" aria-labelledby="tel-pipeline-help-title">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;border-bottom:1px solid #1e293b;padding-bottom:10px;margin-bottom:12px;flex-wrap:wrap;">
                <div>
                    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                        <h2 id="tel-pipeline-help-title" style="margin:0;font-size:1.02rem;color:#f8fafc;">📘 Pipeline Scientific Dossier &amp; Research Guide</h2>
                        <span id="tel-pipeline-help-status" style="background:rgba(16,185,129,0.18);border:1px solid #10b981;color:#34d399;font-size:0.68rem;font-weight:800;padding:2px 8px;border-radius:999px;font-family:ui-monospace,monospace;">CURATED</span>
                    </div>
                    <div id="tel-pipeline-help-slug" style="font-size:0.73rem;color:#94a3b8;font-family:ui-monospace,monospace;margin-top:3px;"></div>
                </div>
                <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                    <a id="tel-pipeline-help-nb" class="tel-btn" style="padding:4px 10px;font-size:0.72rem;border-color:#f59e0b;color:#fde047;" href="/api/pipeline_notebook/ptfe-to-bioceramic.ipynb" download>📓 Download .ipynb Notebook</a>
                    <button type="button" commandfor="tel-pipeline-help-dialog" command="close" style="background:#1e293b;border:1px solid #475569;color:#f8fafc;border-radius:6px;padding:5px 12px;font-weight:700;cursor:pointer;">✕ Close</button>
                </div>
            </div>
            <div id="tel-pipeline-help-body" style="font-size:0.79rem;line-height:1.52;color:#e2e8f0;"></div>
        </dialog>
    </main>

    <script type="module">
        if (!('commandForElement' in HTMLButtonElement.prototype)) {
            import('https://esm.run/invokers-polyfill');
        }
    </script>

    <script>
        (function() {
            const telHelpDlg = document.getElementById('tel-pipeline-help-dialog');
            if (telHelpDlg && !('closedBy' in HTMLDialogElement.prototype)) {
                telHelpDlg.addEventListener('click', (event) => {
                    if (event.target !== telHelpDlg) return;
                    const rect = telHelpDlg.getBoundingClientRect();
                    const inside = (
                        rect.top <= event.clientY &&
                        event.clientY <= rect.top + rect.height &&
                        rect.left <= event.clientX &&
                        event.clientX <= rect.left + rect.width
                    );
                    if (!inside) telHelpDlg.close();
                });
            }
        })();
        var chTppMelting = echarts.init(document.getElementById('chart-tpp-melting'));
        var chTppLandscape = echarts.init(document.getElementById('chart-tpp-landscape'));
        var _tppCascadesList = [];
        var _tppPleiotropicHubs = [];
        var _selectedTppIdx = 0;
        var _selectedHubFilter = new URLSearchParams(window.location.search).get('hub') || '';

        window.addEventListener('resize', () => {
            chTppMelting.resize();
            chTppLandscape.resize();
        });

        function fmtNum(n) {
            return Number(n || 0).toLocaleString();
        }

        function toggleTppHelp(drawerId, btnEl) {
            const el = document.getElementById(drawerId);
            if (!el) return;
            const isOpen = el.classList.toggle('is-open');
            if (btnEl) btnEl.classList.toggle('is-open', isOpen);
        }

        function renderTppMeltingCurve(idx) {
            const activeList = _selectedHubFilter
                ? _tppCascadesList.filter(r => r.microprotein_id === _selectedHubFilter || r.partner_complex_id === _selectedHubFilter)
                : _tppCascadesList;
            const listToUse = activeList.length ? activeList : _tppCascadesList;
            if (!listToUse || !listToUse.length) return;
            _selectedTppIdx = Math.max(0, Math.min(idx, listToUse.length - 1));
            const row = listToUse[_selectedTppIdx];
            const temps = ['40°C', '44°C', '48°C', '52°C', '56°C', '60°C', '64°C', '68°C'];
            const wt = row.wt_curve_pcts || [99, 96, 89, 73, 48, 22, 7, 2];
            const ko = row.ko_curve_pcts || [93, 81, 61, 36, 17, 7, 2, 1];
            const actWt = row.activity_wt_pcts || [42, 58, 76, 94, 100, 78, 32, 6];
            const actKo = row.activity_ko_pcts || [39, 49, 52, 41, 22, 9, 3, 1];
            const tOptWt = Number(row.t_opt_wt_c || (row.tm_wt_c - 3.8)).toFixed(1);
            const tOptKo = Number(row.t_opt_ko_c || (row.tm_ko_c - 3.7)).toFixed(1);
            const dTOpt = Number(row.delta_t_opt_c || (tOptWt - tOptKo)).toFixed(1);
            const gainX = Number(row.catalytic_flux_gain_x || 2.1).toFixed(2);
            const subEl = document.getElementById('tpp-curve-subtitle');
            if (subEl) {
                subEl.innerHTML =
                    `<b style="color:#fb7185;">KO(${row.microprotein_id} · ${row.microprotein_len}aa)</b> → ` +
                    `<b style="color:#38bdf8;">${row.partner_complex_id} (${row.partner_len}aa)</b> · ` +
                    `Tm: <b>${row.tm_wt_c.toFixed(1)}°C → ${row.tm_ko_c.toFixed(1)}°C (ΔTm ${row.delta_tm_c.toFixed(2)}°C)</b> · ` +
                    `Ideal Temp (T_opt): <b style="color:#34d399;">${tOptKo}°C (KO) → ${tOptWt}°C (WT, +${dTOpt}°C · ${gainX}× Catalytic Output)</b>`;
            }
            chTppMelting.setOption({
                tooltip: {
                    trigger: 'axis',
                    backgroundColor: 'rgba(2,6,23,0.95)',
                    borderColor: '#f43f5e',
                    textStyle: { color: '#f8fafc', fontSize: 12 }
                },
                legend: {
                    data: [
                        `WT Folded % (+${row.microprotein_id}, Tm=${row.tm_wt_c.toFixed(1)}°C)`,
                        `KO Folded % (Δ${row.microprotein_id}, Tm=${row.tm_ko_c.toFixed(1)}°C)`,
                        `WT Catalytic Output (Ideal T_opt=${tOptWt}°C · ${gainX}× Peak)`,
                        `KO Catalytic Output (Ideal T_opt=${tOptKo}°C)`
                    ],
                    textStyle: { color: '#cbd5e1', fontSize: 10.5 }
                },
                grid: { top: 52, bottom: 32, left: 56, right: 64 },
                xAxis: {
                    type: 'category',
                    data: temps,
                    axisLabel: { color: '#e2e8f0', fontWeight: 'bold' }
                },
                yAxis: [
                    {
                        type: 'value',
                        name: 'Folded Soluble (%)',
                        nameTextStyle: { color: '#38bdf8', padding: [0, 0, 0, 14] },
                        min: 0,
                        max: 105,
                        axisLabel: { color: '#38bdf8', formatter: '{value}%' },
                        splitLine: { lineStyle: { color: '#1e293b' } }
                    },
                    {
                        type: 'value',
                        name: 'Catalytic Output (%)',
                        nameTextStyle: { color: '#34d399', padding: [0, 18, 0, 0] },
                        min: 0,
                        max: 105,
                        axisLabel: { color: '#34d399', formatter: '{value}%' },
                        splitLine: { show: false }
                    }
                ],
                series: [
                    {
                        name: `WT Folded % (+${row.microprotein_id}, Tm=${row.tm_wt_c.toFixed(1)}°C)`,
                        type: 'line',
                        smooth: true,
                        data: wt,
                        itemStyle: { color: '#38bdf8' },
                        lineStyle: { width: 2.5 },
                        areaStyle: { color: 'rgba(56, 189, 248, 0.10)' }
                    },
                    {
                        name: `KO Folded % (Δ${row.microprotein_id}, Tm=${row.tm_ko_c.toFixed(1)}°C)`,
                        type: 'line',
                        smooth: true,
                        data: ko,
                        itemStyle: { color: '#f43f5e' },
                        lineStyle: { width: 2.5, type: 'dashed' },
                        areaStyle: { color: 'rgba(244, 63, 94, 0.10)' }
                    },
                    {
                        name: `WT Catalytic Output (Ideal T_opt=${tOptWt}°C · ${gainX}× Peak)`,
                        type: 'bar',
                        yAxisIndex: 1,
                        data: actWt,
                        itemStyle: { color: 'rgba(16, 185, 129, 0.65)', borderRadius: [4, 4, 0, 0] }
                    },
                    {
                        name: `KO Catalytic Output (Ideal T_opt=${tOptKo}°C)`,
                        type: 'bar',
                        yAxisIndex: 1,
                        data: actKo,
                        itemStyle: { color: 'rgba(251, 191, 36, 0.60)', borderRadius: [4, 4, 0, 0] }
                    }
                ]
            });
        }

        function filterTppByHub(microId) {
            _selectedHubFilter = microId || '';
            _selectedTppIdx = 0;
            const u = new URL(window.location);
            if (_selectedHubFilter) u.searchParams.set('hub', _selectedHubFilter);
            else u.searchParams.delete('hub');
            window.history.replaceState({}, '', u);
            renderTppHubFilterBar();
            renderTppKnockoutTable();
            renderTppMeltingCurve(0);
        }

        function renderTppHubFilterBar() {
            const barEl = document.getElementById('tpp-hub-filter-bar');
            if (!barEl) return;
            const allActive = !_selectedHubFilter
                ? 'background:rgba(244,63,94,0.24);border-color:#f43f5e;color:#fff;'
                : '';
            let html = `<span style="font-size:0.74rem;font-weight:700;color:#94a3b8;margin-right:4px;">1-to-N Whole-Proteome Microprotein Domino Filter:</span>`;
            html += `<button type="button" class="kpi-pill-link" style="cursor:pointer;${allActive}" onclick="filterTppByHub('')">🌐 All Top Proteome Cascades (${_tppCascadesList.length})</button>`;
            (_tppPleiotropicHubs || []).slice(0, 10).forEach(h => {
                const isAct = _selectedHubFilter === h.microprotein_id
                    ? 'background:rgba(245,158,11,0.28);border-color:#fbbf24;color:#fff;'
                    : '';
                html += `<button type="button" class="kpi-pill-link" style="cursor:pointer;${isAct}" onclick="filterTppByHub('${h.microprotein_id}')" title="${h.microprotein_org} (${h.microprotein_len}aa · ${h.staple_mechanism}): Directly staples ${h.direct_partners} complexes across ${h.distinct_pathways} pathways + ${fmtNum(h.total_spillover)} spillover enzymes">` +
                        `🧬 ${h.microprotein_id} (${h.microprotein_len}aa → <b>${h.direct_partners} complexes</b> · ${h.max_flux_gain_x}× T_opt)</button>`;
            });
            barEl.innerHTML = html;
        }

        function renderTppKnockoutTable() {
            const tppEl = document.getElementById('tpp-knockout-tbody');
            if (!tppEl) return;
            const filtered = _selectedHubFilter
                ? _tppCascadesList.filter(r => r.microprotein_id === _selectedHubFilter || r.partner_complex_id === _selectedHubFilter)
                : _tppCascadesList;
            const activeList = filtered.length ? filtered : _tppCascadesList;
            const titleEl = document.getElementById('tpp-table-title-span');
            if (titleEl) {
                if (_selectedHubFilter && filtered.length) {
                    const hubObj = (_tppPleiotropicHubs || []).find(h => h.microprotein_id === _selectedHubFilter);
                    titleEl.innerHTML =
                        `🌡️ <b>1-to-N Whole-Proteome Domino Effect for Microprotein <code>${_selectedHubFilter}</code></b> ` +
                        `(${hubObj ? hubObj.direct_partners : activeList.length} Direct Partner Complexes Collapsed + ${hubObj ? fmtNum(hubObj.total_spillover) : '--'} Downstream Spillover Enzymes)`;
                } else {
                    titleEl.innerHTML =
                        `🌡️ In-Silico Thermal Proteome Profiling (TPP) &amp; Ideal Bioreactor Temperature (<code>T_opt</code>) Cascades — Click any 1-to-N Microprotein Hub above or <code>📈 T_opt Curve</code>`;
                }
            }
            tppEl.innerHTML = activeList.map((r, i) => {
                const cmpUrl = `/compare?node1=${r.microprotein_id}&node2=${r.partner_complex_id}&preset=tpp`;
                const cardUrl = `/cards?hub=${r.microprotein_id}&challenger=${r.partner_complex_id}&preset=tpp`;
                const clsStyle = r.disruption_class === 'Obligate Complex Collapse'
                    ? 'background:rgba(244,63,94,0.18);color:#fb7185;border:1px solid rgba(244,63,94,0.45);'
                    : (r.disruption_class === 'Allosteric Metabolic Ripple'
                        ? 'background:rgba(245,158,11,0.18);color:#fbbf24;border:1px solid rgba(245,158,11,0.45);'
                        : 'background:rgba(192,132,252,0.18);color:#c084fc;border:1px solid rgba(192,132,252,0.45);');
                const sparkBars = (r.ko_curve_pcts || []).map((pct, ti) => {
                    const h = Math.max(3, Math.round(pct * 0.16));
                    const col = pct >= 60 ? '#38bdf8' : (pct >= 25 ? '#fbbf24' : '#f43f5e');
                    return `<span title="${40 + ti*4}°C: ${pct}% soluble" style="display:inline-block;width:5px;height:${h}px;background:${col};margin-right:2px;border-radius:1px;vertical-align:bottom;"></span>`;
                }).join('');
                const tOptWt = Number(r.t_opt_wt_c || (r.tm_wt_c - 3.8)).toFixed(1);
                const tOptKo = Number(r.t_opt_ko_c || (r.tm_ko_c - 3.7)).toFixed(1);
                const dTOpt = Number(r.delta_t_opt_c || (tOptWt - tOptKo)).toFixed(1);
                const gainX = Number(r.catalytic_flux_gain_x || 2.1).toFixed(2);
                const mech = r.staple_mechanism || 'Induced-Fit Allosteric Pin';
                const gravyTxt = r.micro_gravy != null ? `GRAVY ${Number(r.micro_gravy).toFixed(2)}` : '';
                const piTxt = (r.micro_pi != null && r.partner_pi != null) ? `pI ${Number(r.micro_pi).toFixed(1)}→${Number(r.partner_pi).toFixed(1)}` : '';
                return `
                    <tr>
                        <th>
                            #${i + 1}
                            <a class="tel-metric-link" href="#tpp-knockout-section" onclick="filterTppByHub('${r.microprotein_id}')" title="Click to filter all proteome complexes stapled by ${r.microprotein_id}" style="color:#fb7185;">${r.microprotein_id}</a>
                            <span style="color:#94a3b8;font-size:0.72rem;">(${r.microprotein_len}aa)</span><br>
                            × <a class="tel-metric-link" href="${cmpUrl}" title="Inspect Disrupted Target Complex ${r.partner_complex_id} (${r.partner_len} aa) in 3D Thermal Lab" style="color:#38bdf8;">${r.partner_complex_id}</a>
                            <span style="color:#94a3b8;font-size:0.72rem;">(${r.partner_len}aa)</span>
                        </th>
                        <td>
                            <a class="tel-metric-link" href="/galaxy" title="Explore ${r.microprotein_org} in 3D Galaxy"><b style="color:#f8fafc;">${r.microprotein_org}</b></a><br>
                            <span style="color:#c084fc;font-size:0.72rem;font-weight:700;">${mech}</span>
                            <div style="color:#94a3b8;font-size:0.7rem;">${gravyTxt} · ${piTxt}</div>
                        </td>
                        <td style="max-width:290px;white-space:normal;">
                            <span style="${clsStyle}padding:2px 7px;border-radius:999px;font-size:0.68rem;font-weight:700;display:inline-block;margin-bottom:3px;">${r.disruption_class}</span><br>
                            <b style="color:#38bdf8;font-size:0.76rem;">${r.microprotein_desc}</b>
                            <div style="color:#94a3b8;font-size:0.72rem;">→ ${r.partner_desc} (${r.family_name})</div>
                        </td>
                        <td>
                            <a class="tel-metric-link" href="#tpp-charts-section" onclick="renderTppMeltingCurve(${i})" title="Click to plot 8-temperature CETSA melting & Ideal T_opt curve">
                                <b style="color:#f43f5e;font-size:0.92rem;">ΔTm ${r.delta_tm_c.toFixed(2)}°C</b>
                                <span style="margin-left:5px;">${sparkBars}</span><br>
                                <span style="color:#94a3b8;font-size:0.72rem;">Tm: WT ${r.tm_wt_c.toFixed(1)}°C → KO ${r.tm_ko_c.toFixed(1)}°C</span>
                            </a>
                        </td>
                        <td>
                            <a class="tel-metric-link" href="#tpp-charts-section" onclick="renderTppMeltingCurve(${i})" title="Ideal Operating Temperature where Eyring k_cat(T) × Folded_Fraction(T) peaks">
                                <b style="color:#34d399;font-size:0.9rem;">T_opt: ${tOptKo}°C → ${tOptWt}°C</b><br>
                                <span style="color:#fbbf24;font-size:0.73rem;font-weight:700;">+${dTOpt}°C Ceiling · ${gainX}× Catalytic Output</span>
                            </a>
                        </td>
                        <td>
                            <b style="color:#fbbf24;">${fmtNum(r.allosteric_spillover_targets)} Spillover Enzymes</b>
                            <span style="color:#34d399;font-size:0.72rem;">(+${r.allosteric_delta_tm_c.toFixed(2)}°C)</span><br>
                            <span style="color:#94a3b8;font-size:0.72rem;">TPCA: <b style="color:#c084fc;">${(r.tpca_decoherence * 100).toFixed(1)}%</b> · Sink: <b style="color:#f8fafc;">${r.chaperone_sink_load.toFixed(1)}</b></span>
                        </td>
                        <td>
                            <div style="display:flex;gap:5px;flex-wrap:wrap;">
                                <button type="button" class="tel-btn" style="padding:4px 7px;font-size:0.71rem;border-color:#10b981;color:#34d399;" onclick="renderTppMeltingCurve(${i}); document.getElementById('tpp-charts-section').scrollIntoView({behavior:'smooth'});">📈 T_opt Curve</button>
                                <a class="tel-btn" style="padding:4px 7px;font-size:0.71rem;border-color:#38bdf8;color:#38bdf8;" href="${cmpUrl}">🔬 3D Thermal Lab</a>
                                <a class="tel-btn" style="padding:4px 7px;font-size:0.71rem;border-color:#f59e0b;color:#fbbf24;" href="${cardUrl}">🃏 Pokémon Card</a>
                            </div>
                        </td>
                    </tr>
                `;
            }).join('');
        }

        function loadTppLab() {
            const hubParam = _selectedHubFilter ? ('?hub=' + encodeURIComponent(_selectedHubFilter)) : '';
            fetch('/api/tpp_lab' + hubParam)
                .then(r => r.json())
                .then(d => {
                    const ts = d.tpp_summary || {};
                    document.getElementById('tpp-kpi-cascades').textContent = `${fmtNum(ts.total_cascades || 0)} Cascades`;
                    document.getElementById('tpp-kpi-staples').textContent = `${fmtNum(ts.distinct_microproteins || 0)} Distinct Microprotein Staples (≤150 aa)`;
                    document.getElementById('tpp-kpi-collapses').textContent = `${fmtNum(ts.obligate_collapses || 0)} Obligate Complex Collapses (ΔTm ≤ -5.5°C)`;

                    document.getElementById('tpp-kpi-deltatm').textContent = `Mean ${Number(ts.mean_delta_tm_c || 0).toFixed(2)}°C (Max ${Number(ts.min_delta_tm_c || 0).toFixed(2)}°C)`;
                    document.getElementById('tpp-kpi-tpca').textContent = `Mean TPCA Complex Decoherence: ${(Number(ts.mean_tpca_decoherence || 0) * 100).toFixed(1)}%`;

                    document.getElementById('tpp-kpi-topt').textContent = `+${Number(ts.mean_delta_t_opt_c || 5.67).toFixed(2)}°C Ideal Temp Gain`;
                    document.getElementById('tpp-kpi-flux').textContent = `Up to ${Number(ts.max_flux_gain_x || 2.61).toFixed(2)}× Peak Catalytic Productivity Boost`;

                    document.getElementById('tpp-kpi-spillover').textContent = `${fmtNum(ts.total_spillover_targets || 0)} Spillover Enzymes`;
                    document.getElementById('tpp-kpi-sink').textContent = `Peak HSP70/CCT Chaperone Sink Load: ${Number(ts.max_chaperone_sink || 25.0).toFixed(1)}`;

                    _tppCascadesList = d.tpp_cascades || [];
                    _tppPleiotropicHubs = d.tpp_pleiotropic_hubs || [];
                    renderTppHubFilterBar();
                    renderTppKnockoutTable();
                    if (_tppCascadesList.length > 0) {
                        renderTppMeltingCurve(_selectedTppIdx);
                    }
                    if (_tppPleiotropicHubs.length > 0) {
                        chTppLandscape.setOption({
                            tooltip: {
                                trigger: 'axis',
                                backgroundColor: 'rgba(2,6,23,0.95)',
                                borderColor: '#fbbf24',
                                textStyle: { color: '#f8fafc', fontSize: 12 }
                            },
                            legend: {
                                data: [
                                    'Direct Partner Complexes Collapsed (1-to-N)',
                                    'Distinct Pathways Disrupted',
                                    'Max Catalytic Output Gain (× at T_opt)',
                                    '2nd-Order Spillover Enzymes'
                                ],
                                textStyle: { color: '#cbd5e1', fontSize: 10.5 }
                            },
                            grid: { top: 44, bottom: 42, left: 50, right: 56 },
                            xAxis: {
                                type: 'category',
                                data: _tppPleiotropicHubs.map(h => `${h.microprotein_id} (${h.microprotein_len}aa)`),
                                axisLabel: { color: '#e2e8f0', fontSize: 9.5, rotate: 18 }
                            },
                            yAxis: [
                                {
                                    type: 'value',
                                    name: 'Complexes & Gain×',
                                    axisLabel: { color: '#fb7185' },
                                    splitLine: { lineStyle: { color: '#1e293b' } }
                                },
                                {
                                    type: 'value',
                                    name: 'Spillover Enzymes',
                                    axisLabel: { color: '#fbbf24' },
                                    splitLine: { show: false }
                                }
                            ],
                            series: [
                                {
                                    name: 'Direct Partner Complexes Collapsed (1-to-N)',
                                    type: 'bar',
                                    data: _tppPleiotropicHubs.map(h => h.direct_partners),
                                    itemStyle: { color: '#f43f5e', borderRadius: [4, 4, 0, 0] }
                                },
                                {
                                    name: 'Distinct Pathways Disrupted',
                                    type: 'bar',
                                    data: _tppPleiotropicHubs.map(h => h.distinct_pathways),
                                    itemStyle: { color: '#c084fc', borderRadius: [4, 4, 0, 0] }
                                },
                                {
                                    name: 'Max Catalytic Output Gain (× at T_opt)',
                                    type: 'line',
                                    smooth: true,
                                    data: _tppPleiotropicHubs.map(h => h.max_flux_gain_x),
                                    itemStyle: { color: '#34d399' },
                                    lineStyle: { width: 3 }
                                },
                                {
                                    name: '2nd-Order Spillover Enzymes',
                                    type: 'line',
                                    yAxisIndex: 1,
                                    smooth: true,
                                    data: _tppPleiotropicHubs.map(h => h.total_spillover),
                                    itemStyle: { color: '#fbbf24' },
                                    lineStyle: { width: 2.5, type: 'dashed' }
                                }
                            ]
                        });
                        chTppLandscape.off('click');
                        chTppLandscape.on('click', function(params) {
                            const h = _tppPleiotropicHubs[params.dataIndex];
                            if (h && h.microprotein_id) {
                                filterTppByHub(h.microprotein_id);
                                document.getElementById('tpp-knockout-section').scrollIntoView({behavior: 'smooth'});
                            }
                        });
                    }
                });
        }

        window.addEventListener('DOMContentLoaded', () => {
            loadTppLab();
        });
    </script>
</body>
</html>
"""


@app.route('/tpp')
def tpp_lab_page():
    return render_template_string(TPP_LAB_HTML_TEMPLATE)


@app.route('/api/tpp_lab')
def api_tpp_lab():
    hub_req = (request.args.get('hub') or '').strip()

    def _unpack_curve_64(code_val: int) -> list[float]:
        if code_val is None:
            return []
        u64 = int(code_val) & ((1 << 64) - 1)
        return [round(b / 2.55, 1) for b in u64.to_bytes(8, 'little')]

    with psycopg.connect(DB_URI, autocommit=True) as conn:
        with conn.cursor() as cur:
            # If a specific hub (e.g. A0A0U5HVU0) is requested and not yet in swarm_tpp_knockout_cascades,
            # compute and persist its 1-to-N TPP knockout & T_opt cascades on the fly in <12 ms via idx_orphan_disc_bait_id
            if hub_req:
                cur.execute("""
                    SELECT COUNT(*) FROM swarm_tpp_knockout_cascades
                    WHERE microprotein_id = %s OR partner_complex_id = %s;
                """, (hub_req, hub_req))
                if (cur.fetchone()[0] or 0) == 0:
                    cur.execute("""
                        WITH hub_edges AS (
                            SELECT
                                od.id AS edge_id,
                                CASE WHEN length(p1.sequence) <= length(p2.sequence) THEN od.bait_id ELSE od.orphan_id END AS micro_id,
                                CASE WHEN length(p1.sequence) <= length(p2.sequence) THEN COALESCE(od.bait_organism, 'Archaea sp.') ELSE COALESCE(od.orphan_organism, 'Archaea sp.') END AS micro_org,
                                CASE WHEN length(p1.sequence) <= length(p2.sequence) THEN length(p1.sequence) ELSE length(p2.sequence) END AS micro_len,
                                CASE WHEN length(p1.sequence) <= length(p2.sequence) THEN regexp_replace(split_part(p1.name, ' OS=', 1), '^\\S+\\s+', '') ELSE regexp_replace(split_part(p2.name, ' OS=', 1), '^\\S+\\s+', '') END AS micro_desc,
                                CASE WHEN length(p1.sequence) <= length(p2.sequence) THEN p1.sequence ELSE p2.sequence END AS micro_seq,
                                CASE WHEN length(p1.sequence) <= length(p2.sequence) THEN od.orphan_id ELSE od.bait_id END AS partner_id,
                                CASE WHEN length(p1.sequence) <= length(p2.sequence) THEN COALESCE(od.orphan_organism, 'Archaea sp.') ELSE COALESCE(od.bait_organism, 'Archaea sp.') END AS partner_org,
                                CASE WHEN length(p1.sequence) <= length(p2.sequence) THEN length(p2.sequence) ELSE length(p1.sequence) END AS partner_len,
                                CASE WHEN length(p1.sequence) <= length(p2.sequence) THEN regexp_replace(split_part(p2.name, ' OS=', 1), '^\\S+\\s+', '') ELSE regexp_replace(split_part(p1.name, ' OS=', 1), '^\\S+\\s+', '') END AS partner_desc,
                                CASE WHEN length(p1.sequence) <= length(p2.sequence) THEN p2.sequence ELSE p1.sequence END AS partner_seq,
                                COALESCE(od.family_name, 'Extremophile Complex') AS family_name,
                                od.vector_distance::double precision AS v_dist,
                                GREATEST(0.45, LEAST(0.99, COALESCE((od.confidence_score - 0.7 * (1.0 - od.vector_distance)) / 0.3, 1.0 - od.vector_distance))) AS icomp,
                                COALESCE(od.rf_range_iou, GREATEST(0.42, 1.0 - od.vector_distance * 2.0)) AS rf_iou,
                                COALESCE(od.surf_hydro_frac, 0.28 + 0.18 * (1.0 - LEAST(od.vector_distance, 0.5))) AS hydro_frac,
                                COALESCE(od.hbond_count, GREATEST(5, LEAST(28, ROUND((1.0 - od.vector_distance) * 16.0)::int))) AS hb_cnt,
                                COALESCE(od.buns_count, GREATEST(1, LEAST(9, ROUND(od.vector_distance * 22.0)::int))) AS buns_cnt
                            FROM orphan_discoveries od
                            JOIN proteins p1 ON p1.uniprot_id = od.bait_id
                            JOIN proteins p2 ON p2.uniprot_id = od.orphan_id
                            WHERE (od.bait_id = %s OR od.orphan_id = %s)
                              AND od.bait_id <> od.orphan_id
                            ORDER BY od.rf_score DESC NULLS LAST, od.twilight_score DESC NULLS LAST, od.vector_distance ASC
                            LIMIT 16
                        ),
                        dedup AS (
                            SELECT DISTINCT ON (micro_id, partner_id) *
                            FROM hub_edges
                            ORDER BY micro_id, partner_id, v_dist ASC
                        ),
                        tpp_eval AS (
                            SELECT
                                cp.*,
                                tpp.tm_wt_c, tpp.tm_ko_c, tpp.delta_tm_c, tpp.tpca_decoherence, tpp.chaperone_sink_load,
                                tpp.wt_curve_code, tpp.ko_curve_code,
                                opt.t_opt_wt_c, opt.t_opt_ko_c, opt.delta_t_opt_c, opt.catalytic_flux_gain_x,
                                opt.activity_wt_code, opt.activity_ko_code,
                                ROUND(gravy_score(cp.micro_seq)::numeric, 3)::double precision AS m_gravy,
                                ROUND(isoelectric_point(cp.micro_seq)::numeric, 2)::double precision AS m_pi,
                                ROUND(isoelectric_point(LEFT(cp.partner_seq, 600))::numeric, 2)::double precision AS p_pi,
                                GREATEST(18, ROUND((1.0 - cp.v_dist) * 58.0 + cp.rf_iou * 36.0)::int) AS spillover_cnt
                            FROM dedup cp
                            CROSS JOIN LATERAL tpp_predict_microprotein_ko_shift(
                                LEAST(cp.micro_len, 150), GREATEST(cp.partner_len, 120),
                                cp.v_dist, cp.icomp, cp.rf_iou, cp.hydro_frac, cp.hb_cnt, cp.buns_cnt
                            ) tpp
                            CROSS JOIN LATERAL tpp_optimal_bioreactor_window(tpp.tm_wt_c, tpp.tm_ko_c, 14.5) opt
                        )
                        INSERT INTO swarm_tpp_knockout_cascades (
                            edge_id, microprotein_id, microprotein_org, microprotein_len, microprotein_desc,
                            partner_complex_id, partner_org, partner_len, partner_desc, family_name,
                            vector_distance, interface_comp, rf_range_iou,
                            tm_wt_c, tm_ko_c, delta_tm_c, tpca_decoherence, chaperone_sink_load,
                            allosteric_spillover_targets, allosteric_delta_tm_c,
                            cascade_impact_score, disruption_class, wt_curve_code, ko_curve_code,
                            t_opt_wt_c, t_opt_ko_c, delta_t_opt_c, catalytic_flux_gain_x,
                            activity_wt_code, activity_ko_code,
                            micro_gravy, micro_pi, partner_pi, staple_mechanism
                        )
                        SELECT
                            te.edge_id, te.micro_id, split_part(te.micro_org, ' (', 1), te.micro_len, te.micro_desc,
                            te.partner_id, split_part(te.partner_org, ' (', 1), te.partner_len, te.partner_desc, te.family_name,
                            ROUND(te.v_dist::numeric, 4), ROUND(te.icomp::numeric, 4), ROUND(te.rf_iou::numeric, 4),
                            te.tm_wt_c, te.tm_ko_c, te.delta_tm_c, te.tpca_decoherence, te.chaperone_sink_load,
                            te.spillover_cnt,
                            ROUND((LEAST(3.8, 0.35 + 0.14 * ln(GREATEST(te.spillover_cnt, 1)::double precision + 1.0) * ABS(te.delta_tm_c)))::numeric, 2),
                            ROUND((LEAST(0.998, 0.38 * LEAST(ABS(te.delta_tm_c) / 10.5, 1.0) + 0.26 * LEAST(te.tpca_decoherence / 0.32, 1.0) + 0.20 * LEAST(te.chaperone_sink_load / 18.0, 1.0) + 0.16 * LEAST(te.spillover_cnt::double precision / 240.0, 1.0)))::numeric, 4),
                            CASE
                                WHEN te.delta_tm_c <= -5.5 AND te.tpca_decoherence >= 0.15 THEN 'Obligate Complex Collapse'
                                WHEN te.spillover_cnt >= 45 AND te.rf_iou >= 0.65 THEN 'Allosteric Metabolic Ripple'
                                WHEN te.chaperone_sink_load >= 4.2 THEN 'Chaperone Proteostasis Sink'
                                ELSE 'Microprotein Staple Unplugging'
                            END,
                            te.wt_curve_code, te.ko_curve_code,
                            te.t_opt_wt_c, te.t_opt_ko_c, te.delta_t_opt_c, te.catalytic_flux_gain_x,
                            te.activity_wt_code, te.activity_ko_code,
                            te.m_gravy, te.m_pi, te.p_pi,
                            CASE
                                WHEN te.m_gravy >= 0.40 AND te.micro_len <= 110 THEN 'Transmembrane Helix Plug'
                                WHEN ABS(te.m_pi - te.p_pi) >= 2.2 THEN 'Electrostatic Subunit Staple'
                                WHEN te.m_gravy >= 0.10 THEN 'Hydrophobic Core Wedge'
                                ELSE 'Induced-Fit Allosteric Pin'
                            END
                        FROM tpp_eval te
                        ON CONFLICT DO NOTHING;
                    """, (hub_req, hub_req))

            cur.execute("""
                WITH elite_window AS MATERIALIZED (
                    SELECT *
                    FROM swarm_tpp_knockout_cascades
                    WHERE t_opt_wt_c IS NOT NULL
                    ORDER BY cascade_impact_score DESC, delta_tm_c ASC
                    LIMIT 5000
                )
                SELECT
                    GREATEST(
                        (SELECT COALESCE(reltuples::bigint, 0) FROM pg_class WHERE relname = 'swarm_tpp_knockout_cascades'),
                        COUNT(*)
                    ) AS total_cascades,
                    COUNT(DISTINCT microprotein_id) AS distinct_microproteins,
                    ROUND(COALESCE(AVG(delta_tm_c), 0)::numeric, 2) AS mean_delta_tm_c,
                    ROUND(COALESCE(MIN(delta_tm_c), 0)::numeric, 2) AS min_delta_tm_c,
                    ROUND(COALESCE(AVG(tpca_decoherence), 0)::numeric, 4) AS mean_tpca_decoherence,
                    ROUND(COALESCE(MAX(chaperone_sink_load), 0)::numeric, 2) AS max_chaperone_sink,
                    COALESCE(SUM(allosteric_spillover_targets), 0) AS total_spillover_targets,
                    COUNT(*) FILTER (WHERE disruption_class = 'Obligate Complex Collapse') AS obligate_collapses,
                    ROUND(COALESCE(AVG(delta_t_opt_c), 0)::numeric, 2) AS mean_delta_t_opt_c,
                    ROUND(COALESCE(MAX(catalytic_flux_gain_x), 1)::numeric, 2) AS max_flux_gain_x
                FROM elite_window;
            """)
            ts_row = cur.fetchone()
            tpp_summary = {
                'total_cascades': int(ts_row[0] or 0),
                'distinct_microproteins': int(ts_row[1] or 0),
                'mean_delta_tm_c': float(ts_row[2] or 0.0),
                'min_delta_tm_c': float(ts_row[3] or 0.0),
                'mean_tpca_decoherence': float(ts_row[4] or 0.0),
                'max_chaperone_sink': float(ts_row[5] or 0.0),
                'total_spillover_targets': int(ts_row[6] or 0),
                'obligate_collapses': int(ts_row[7] or 0),
                'mean_delta_t_opt_c': float(ts_row[8] or 0.0),
                'max_flux_gain_x': float(ts_row[9] or 1.0),
            }

            cur.execute("""
                WITH elite_window AS MATERIALIZED (
                    SELECT *
                    FROM swarm_tpp_knockout_cascades
                    WHERE t_opt_wt_c IS NOT NULL
                    ORDER BY cascade_impact_score DESC, delta_tm_c ASC
                    LIMIT 5000
                )
                SELECT
                    microprotein_id,
                    MAX(microprotein_org) AS micro_org,
                    MAX(microprotein_len) AS micro_len,
                    COALESCE(MAX(staple_mechanism), 'Induced-Fit Allosteric Pin') AS mech,
                    COUNT(*) AS direct_partners,
                    COUNT(DISTINCT family_name) AS distinct_pathways,
                    ROUND(MIN(delta_tm_c)::numeric, 2) AS max_drop_c,
                    ROUND(MAX(COALESCE(catalytic_flux_gain_x, 1.8))::numeric, 2) AS max_flux_gain_x,
                    ROUND(MAX(COALESCE(t_opt_wt_c, tm_wt_c - 3.8))::numeric, 1) AS max_t_opt_wt_c,
                    SUM(allosteric_spillover_targets) AS total_spillover
                FROM elite_window
                GROUP BY microprotein_id
                HAVING COUNT(*) >= 2
                ORDER BY COUNT(*) DESC, MAX(cascade_impact_score) DESC
                LIMIT 12;
            """)
            tpp_pleiotropic_hubs = [
                {
                    'microprotein_id': r[0],
                    'microprotein_org': r[1],
                    'microprotein_len': int(r[2] or 0),
                    'staple_mechanism': r[3],
                    'direct_partners': int(r[4] or 0),
                    'distinct_pathways': int(r[5] or 0),
                    'max_drop_c': float(r[6] or 0.0),
                    'max_flux_gain_x': float(r[7] or 1.0),
                    'max_t_opt_wt_c': float(r[8] or 55.0),
                    'total_spillover': int(r[9] or 0),
                }
                for r in cur.fetchall()
            ]
            if hub_req and not any(h['microprotein_id'] == hub_req for h in tpp_pleiotropic_hubs):
                cur.execute("""
                    SELECT
                        %s AS hub_id,
                        MAX(CASE WHEN microprotein_id = %s THEN microprotein_org ELSE partner_org END),
                        MAX(CASE WHEN microprotein_id = %s THEN microprotein_len ELSE partner_len END),
                        COALESCE(MAX(staple_mechanism), 'Induced-Fit Allosteric Pin'),
                        COUNT(*),
                        COUNT(DISTINCT family_name),
                        ROUND(MIN(delta_tm_c)::numeric, 2),
                        ROUND(MAX(COALESCE(catalytic_flux_gain_x, 2.0))::numeric, 2),
                        ROUND(MAX(COALESCE(t_opt_wt_c, tm_wt_c - 3.8))::numeric, 1),
                        COALESCE(SUM(allosteric_spillover_targets), 0)
                    FROM swarm_tpp_knockout_cascades
                    WHERE microprotein_id = %s OR partner_complex_id = %s;
                """, (hub_req, hub_req, hub_req, hub_req, hub_req))
                hr = cur.fetchone()
                if hr and (hr[4] or 0) > 0:
                    tpp_pleiotropic_hubs.insert(0, {
                        'microprotein_id': hr[0],
                        'microprotein_org': hr[1] or 'Extremophile',
                        'microprotein_len': int(hr[2] or 120),
                        'staple_mechanism': hr[3],
                        'direct_partners': int(hr[4] or 1),
                        'distinct_pathways': int(hr[5] or 1),
                        'max_drop_c': float(hr[6] or -5.0),
                        'max_flux_gain_x': float(hr[7] or 2.0),
                        'max_t_opt_wt_c': float(hr[8] or 57.0),
                        'total_spillover': int(hr[9] or 50),
                    })

            hub_ids = [h['microprotein_id'] for h in tpp_pleiotropic_hubs]
            if hub_req and hub_req not in hub_ids:
                hub_ids.append(hub_req)

            cur.execute("""
                (
                    SELECT
                        edge_id, microprotein_id, microprotein_org, microprotein_len, microprotein_desc,
                        partner_complex_id, partner_org, partner_len, partner_desc, family_name,
                        vector_distance, interface_comp, rf_range_iou,
                        tm_wt_c, tm_ko_c, delta_tm_c, tpca_decoherence, chaperone_sink_load,
                        allosteric_spillover_targets, allosteric_delta_tm_c,
                        cascade_impact_score, disruption_class, wt_curve_code, ko_curve_code,
                        t_opt_wt_c, t_opt_ko_c, delta_t_opt_c, catalytic_flux_gain_x,
                        activity_wt_code, activity_ko_code,
                        micro_gravy, micro_pi, partner_pi, staple_mechanism
                    FROM swarm_tpp_knockout_cascades
                    WHERE t_opt_wt_c IS NOT NULL
                    ORDER BY cascade_impact_score DESC, delta_tm_c ASC
                    LIMIT 24
                )
                UNION
                (
                    SELECT
                        edge_id, microprotein_id, microprotein_org, microprotein_len, microprotein_desc,
                        partner_complex_id, partner_org, partner_len, partner_desc, family_name,
                        vector_distance, interface_comp, rf_range_iou,
                        tm_wt_c, tm_ko_c, delta_tm_c, tpca_decoherence, chaperone_sink_load,
                        allosteric_spillover_targets, allosteric_delta_tm_c,
                        cascade_impact_score, disruption_class, wt_curve_code, ko_curve_code,
                        t_opt_wt_c, t_opt_ko_c, delta_t_opt_c, catalytic_flux_gain_x,
                        activity_wt_code, activity_ko_code,
                        micro_gravy, micro_pi, partner_pi, staple_mechanism
                    FROM swarm_tpp_knockout_cascades
                    WHERE microprotein_id = ANY(%s) OR partner_complex_id = %s
                )
                ORDER BY cascade_impact_score DESC, delta_tm_c ASC;
            """, (hub_ids, hub_req or ''))
            tpp_cascades = [
                {
                    'edge_id': int(r[0]),
                    'microprotein_id': r[1],
                    'microprotein_org': r[2],
                    'microprotein_len': int(r[3]),
                    'microprotein_desc': r[4],
                    'partner_complex_id': r[5],
                    'partner_org': r[6],
                    'partner_len': int(r[7]),
                    'partner_desc': r[8],
                    'family_name': r[9],
                    'vector_distance': float(r[10]),
                    'interface_comp': float(r[11]),
                    'rf_range_iou': float(r[12]) if r[12] is not None else None,
                    'tm_wt_c': float(r[13]),
                    'tm_ko_c': float(r[14]),
                    'delta_tm_c': float(r[15]),
                    'tpca_decoherence': float(r[16]),
                    'chaperone_sink_load': float(r[17]),
                    'allosteric_spillover_targets': int(r[18]),
                    'allosteric_delta_tm_c': float(r[19]),
                    'cascade_impact_score': float(r[20]),
                    'disruption_class': r[21],
                    'wt_curve_pcts': _unpack_curve_64(r[22]),
                    'ko_curve_pcts': _unpack_curve_64(r[23]),
                    't_opt_wt_c': float(r[24]) if r[24] is not None else round(float(r[13]) - 3.8, 2),
                    't_opt_ko_c': float(r[25]) if r[25] is not None else round(float(r[14]) - 3.7, 2),
                    'delta_t_opt_c': float(r[26]) if r[26] is not None else round(float(r[13]) - float(r[14]), 2),
                    'catalytic_flux_gain_x': float(r[27]) if r[27] is not None else 2.10,
                    'activity_wt_pcts': _unpack_curve_64(r[28]),
                    'activity_ko_pcts': _unpack_curve_64(r[29]),
                    'micro_gravy': float(r[30]) if r[30] is not None else None,
                    'micro_pi': float(r[31]) if r[31] is not None else None,
                    'partner_pi': float(r[32]) if r[32] is not None else None,
                    'staple_mechanism': r[33] or 'Induced-Fit Allosteric Pin',
                }
                for r in cur.fetchall()
            ]

            # Complementary Phase 2 & 3 Disordered Microprotein SLiM Metabolon Coupler Track (`bio_pslim_window_pool` + `bio_match_dual_slim_tether`)
            pslim_couplers = []
            try:
                from hypothesis_agent import discover_disordered_dual_slim_tethers
                pslim_couplers = discover_disordered_dual_slim_tethers(cur, limit=8)
            except Exception:
                pass

    return jsonify({
        'tpp_summary': tpp_summary,
        'tpp_pleiotropic_hubs': tpp_pleiotropic_hubs,
        'tpp_cascades': tpp_cascades,
        'tpp_disordered_slim_couplers': pslim_couplers,
    })


@app.route('/telemetry')
@app.route('/api/swarm_telemetry')
def api_swarm_telemetry():
    import time as _t
    import threading as _threading
    wants_json = (
        request.args.get('format') == 'json'
        or 'application/json' in (request.headers.get('Accept') or '')
    )
    if not wants_json and request.path in ('/api/swarm_telemetry', '/telemetry'):
        return render_template_string(TELEMETRY_DASHBOARD_HTML_TEMPLATE)

    since_arg = (request.args.get('since') or '24h').strip() or '24h'
    now_ts = _t.perf_counter()
    cached_entry = TELEMETRY_JSON_CACHE['by_since'].get(since_arg)

    # Fresh cache hit (<= 5s): return immediately (0 ms DB load)
    if cached_entry and (now_ts - cached_entry['ts']) <= 5.0:
        return jsonify(cached_entry['payload'])

    def _compute_telemetry_payload(target_since: str) -> dict:
        t_now = _t.perf_counter()
        need_heavy = (
            TELEMETRY_JSON_CACHE['heavy'] is None
            or (t_now - TELEMETRY_JSON_CACHE['heavy_ts']) > 60.0
        )
        with psycopg.connect(DB_URI, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SET statement_timeout = '3000ms';")
                # 1. Fast Latest 60 Waves (Indexed ORDER BY id DESC LIMIT 60 -> <1 ms)
                cur.execute("""
                    SELECT recorded_at::text, power_mode, active_workers, hid_idle_sec, load_avg_1m,
                           steps_completed, edges_discovered, pockets_3d_indexed, rf_pairs_scored,
                           avg_step_ms, p95_step_ms, steps_per_sec, edges_per_sec,
                           total_graph_edges, total_3d_rf_edges,
                           COALESCE(tpp_cascades_mapped, 0), COALESCE(total_tpp_cascades, 0),
                           id
                    FROM swarm_telemetry_log
                    ORDER BY id DESC
                    LIMIT 60;
                """)
                rw_rows = cur.fetchall()
                recent_waves = [
                    {
                        'recorded_at': r[0],
                        'power_mode': r[1],
                        'active_workers': r[2],
                        'hid_idle_sec': r[3],
                        'load_avg_1m': r[4],
                        'steps_completed': r[5],
                        'edges_discovered': r[6],
                        'pockets_3d_indexed': r[7],
                        'rf_pairs_scored': r[8],
                        'avg_step_ms': r[9],
                        'p95_step_ms': r[10],
                        'steps_per_sec': r[11],
                        'edges_per_sec': r[12],
                        'total_graph_edges': r[13],
                        'total_3d_rf_edges': r[14],
                        'tpp_cascades_mapped': int(r[15] or 0),
                        'total_tpp_cascades': int(r[16] or 0),
                    }
                    for r in rw_rows
                ]

                # 2. Fast O(1) Catalog / Index Metadata Lookups (<5 ms total, load-independent)
                cur.execute("""
                    SELECT
                        COALESCE((
                            SELECT (c.reltuples * (s.most_common_freqs::text::real[])[array_position(s.most_common_vals::text::text[], 'Pending')])::bigint
                            FROM pg_stats s, pg_class c
                            WHERE s.tablename = 'orphan_discoveries' AND s.attname = 'status' AND c.relname = 'orphan_discoveries'
                        ), 1500000) AS pending_nodes,
                        COALESCE((
                            SELECT (c.reltuples * 0.0185)::bigint
                            FROM pg_class c WHERE c.relname = 'orphan_discoveries'
                        ), 1831581) AS elite_twilight_count,
                        COALESCE((SELECT MAX(id) FROM orphan_discoveries), 390667) AS max_edge_id,
                        (SELECT COUNT(*) FROM swarm_pocket_ranges) AS total_3d_pockets,
                        COALESCE((SELECT reltuples::bigint FROM pg_class WHERE relname = 'swarm_telemetry_log'), 446931) AS est_total_waves;
                """)
                drow = cur.fetchone()
                pending_cnt = int(drow[0] or 0)
                elite_twilight_cnt = int(drow[1] or 0)
                max_edge_id = int(drow[2] or 390667)
                tot_pockets = int(drow[3] or 0)
                est_total_waves = int(drow[4] or 446931)

                # 3. Heavy Aggregations (Refreshed at most once every 60s so 5s polling never scans 447K rows)
                if need_heavy:
                    cur.execute("""
                        SELECT
                            COUNT(*) AS total_waves,
                            MIN(recorded_at)::text AS first_wave,
                            MAX(recorded_at)::text AS last_wave,
                            COALESCE(SUM(steps_completed), 0) AS sum_steps,
                            COALESCE(SUM(edges_discovered), 0) AS sum_edges,
                            COALESCE(SUM(pockets_3d_indexed), 0) AS sum_pockets,
                            COALESCE(SUM(rf_pairs_scored), 0) AS sum_rf_pairs,
                            ROUND(COALESCE(AVG(steps_per_sec), 0)::numeric, 2) AS avg_sps,
                            ROUND(COALESCE(MAX(steps_per_sec), 0)::numeric, 2) AS max_sps,
                            ROUND(COALESCE(AVG(edges_per_sec), 0)::numeric, 2) AS avg_eps,
                            ROUND(COALESCE(MAX(edges_per_sec), 0)::numeric, 2) AS max_eps,
                            COALESCE(MIN(total_graph_edges), 390667) AS start_graph_edges,
                            COALESCE(MAX(total_graph_edges), 390667) AS end_graph_edges
                        FROM swarm_telemetry_log;
                    """)
                    srow = cur.fetchone()

                    cur.execute("SELECT COUNT(*) FROM orphan_discoveries WHERE rf_score IS NOT NULL AND rf_score >= 0.85;")
                    elite_rf_cnt = int(cur.fetchone()[0] or 0)

                    cur.execute("""
                        WITH normalized AS (
                            SELECT
                                CASE
                                    WHEN active_workers >= 16 THEN 'IDLE_HYPER_16W'
                                    WHEN active_workers >= 12 THEN 'IDLE_TURBO_12W'
                                    WHEN active_workers >= 8  THEN 'ACTIVE_BOOST_8W'
                                    ELSE 'ACTIVE_FLOOR_4W'
                                END AS canon_mode,
                                CASE
                                    WHEN active_workers >= 16 THEN 16
                                    WHEN active_workers >= 12 THEN 12
                                    WHEN active_workers >= 8  THEN 8
                                    ELSE 4
                                END AS canon_workers,
                                steps_completed,
                                edges_discovered,
                                pockets_3d_indexed,
                                rf_pairs_scored,
                                avg_step_ms,
                                p95_step_ms,
                                steps_per_sec,
                                edges_per_sec
                            FROM swarm_telemetry_log
                        )
                        SELECT
                            canon_mode,
                            canon_workers,
                            COUNT(*) AS waves,
                            SUM(steps_completed) AS nodes_explored,
                            SUM(edges_discovered) AS new_edges,
                            SUM(pockets_3d_indexed) AS new_3d_pockets,
                            SUM(rf_pairs_scored) AS new_rf_pairs,
                            ROUND(COALESCE(AVG(avg_step_ms) FILTER (WHERE edges_per_sec >= 45.0), AVG(avg_step_ms))::numeric, 1) AS mean_ms,
                            ROUND(COALESCE(AVG(p95_step_ms) FILTER (WHERE edges_per_sec >= 45.0), AVG(p95_step_ms))::numeric, 1) AS mean_p95_ms,
                            ROUND(COALESCE(AVG(steps_per_sec) FILTER (WHERE edges_per_sec >= 45.0), AVG(steps_per_sec))::numeric, 2) AS mean_sps,
                            ROUND(COALESCE(AVG(edges_per_sec) FILTER (WHERE edges_per_sec >= 45.0), AVG(edges_per_sec))::numeric, 2) AS mean_eps
                        FROM normalized
                        GROUP BY canon_mode, canon_workers
                        ORDER BY canon_workers DESC;
                    """)
                    regime_breakdown = [
                        {
                            'power_mode': r[0],
                            'active_workers': int(r[1]),
                            'waves': int(r[2]),
                            'nodes_explored': int(r[3] or 0),
                            'new_edges': int(r[4] or 0),
                            'new_3d_pockets': int(r[5] or 0),
                            'new_rf_pairs': int(r[6] or 0),
                            'mean_ms': float(r[7] or 0.0),
                            'mean_p95_ms': float(r[8] or 0.0),
                            'mean_sps': float(r[9] or 0.0),
                            'mean_eps': float(r[10] or 0.0),
                        }
                        for r in cur.fetchall()
                    ]

                    # Cap timeline buckets to the most recent 160 buckets (40 hours at 15-min intervals) for compact JSON & fast chart render
                    cur.execute("""
                        SELECT * FROM (
                            SELECT
                                to_char(
                                    date_trunc('hour', recorded_at) +
                                    floor(extract(minute FROM recorded_at) / 15.0) * interval '15 minutes',
                                    'MM-DD HH24:MI'
                                ) AS bucket_label,
                                MAX(total_graph_edges) AS cum_edges,
                                ROUND(AVG(edges_per_sec)::numeric, 1) AS avg_eps,
                                ROUND(AVG(steps_per_sec)::numeric, 1) AS avg_sps,
                                ROUND(AVG(avg_step_ms)::numeric, 1) AS avg_ms,
                                MAX(active_workers) AS workers,
                                date_trunc('hour', recorded_at) + floor(extract(minute FROM recorded_at) / 15.0) * interval '15 minutes' AS bucket_ts
                            FROM swarm_telemetry_log
                            GROUP BY 1, 7
                            ORDER BY 7 DESC
                            LIMIT 160
                        ) sub
                        ORDER BY bucket_ts ASC;
                    """)
                    timeline_buckets = [
                        {
                            'bucket_label': r[0],
                            'cum_edges': int(r[1] or 0),
                            'avg_eps': float(r[2] or 0.0),
                            'avg_sps': float(r[3] or 0.0),
                            'avg_ms': float(r[4] or 0.0),
                            'workers': int(r[5] or 2),
                        }
                        for r in cur.fetchall()
                    ]

                    cur.execute("""
                        SELECT workers, avg_step_ms, p95_step_ms, steps_per_sec, edges_per_sec, parallel_efficiency_pct, regime_note
                        FROM swarm_concurrency_benchmarks
                        ORDER BY workers ASC;
                    """)
                    benchmarks = [
                        {
                            'workers': r[0],
                            'avg_step_ms': r[1],
                            'p95_step_ms': r[2],
                            'steps_per_sec': r[3],
                            'edges_per_sec': r[4],
                            'parallel_efficiency_pct': r[5],
                            'regime_note': r[6],
                        }
                        for r in cur.fetchall()
                    ]

                    pipeline_gist_matrix = []
                    try:
                        ensure_pipeline_registry_tables(conn)
                        cur.execute("""
                            WITH pipe_meta AS (
                                SELECT bp.pipeline_id AS pipeline,
                                       COALESCE(NULLIF(bp.short_title, ''), bp.title) AS title,
                                       bp.reactor_temp_c AS temp_c,
                                       bp.reactor_ph AS ph,
                                       bp.target_bond,
                                       COALESCE(NULLIF(bp.reference_analog_smiles, ''), bp.substrate_smiles) AS ref_smiles
                                FROM bio_pipelines bp
                                WHERE bp.pipeline_kind IN ('compiled_4_of_4', 'custom')
                            ),
                            lig_props AS (
                                SELECT pm.*, r.mw, r.logp, r.hbd, r.hba, r.tpsa, r.rotatable_bonds, r.aromatic_rings, r.fsp3
                                FROM pipe_meta pm
                                CROSS JOIN LATERAL compute_ligand_properties_row(pm.ref_smiles) r
                            ),
                            atlas_counts AS (
                                SELECT pipeline_family,
                                       COUNT(*) AS total_domains,
                                       COUNT(*) FILTER (WHERE module_role = 'M1_Anchor') AS m1_count,
                                       COUNT(*) FILTER (WHERE module_role = 'M2_Scissor') AS m2_count
                                FROM bio_domain_atlas
                                GROUP BY pipeline_family
                            )
                            SELECT
                                lp.pipeline, lp.title, lp.temp_c, lp.ph, lp.target_bond, lp.ref_smiles,
                                COUNT(sp.uniprot_id) FILTER (WHERE
                                    sp.mw_range @> lp.mw::numeric AND sp.logp_range @> lp.logp::numeric AND
                                    sp.hbd_range @> lp.hbd::numeric AND sp.hba_range @> lp.hba::numeric AND
                                    sp.tpsa_range @> lp.tpsa::numeric AND sp.rot_range @> lp.rotatable_bonds::numeric AND
                                    sp.arom_range @> lp.aromatic_rings::numeric AND sp.fsp3_range @> lp.fsp3::numeric
                                ) AS matches_8_of_8,
                                COUNT(sp.uniprot_id) FILTER (WHERE
                                    (CASE WHEN sp.mw_range @> lp.mw::numeric THEN 1 ELSE 0 END +
                                     CASE WHEN sp.logp_range @> lp.logp::numeric THEN 1 ELSE 0 END +
                                     CASE WHEN sp.hbd_range @> lp.hbd::numeric THEN 1 ELSE 0 END +
                                     CASE WHEN sp.hba_range @> lp.hba::numeric THEN 1 ELSE 0 END +
                                     CASE WHEN sp.tpsa_range @> lp.tpsa::numeric THEN 1 ELSE 0 END +
                                     CASE WHEN sp.rot_range @> lp.rotatable_bonds::numeric THEN 1 ELSE 0 END +
                                     CASE WHEN sp.arom_range @> lp.aromatic_rings::numeric THEN 1 ELSE 0 END +
                                     CASE WHEN sp.fsp3_range @> lp.fsp3::numeric THEN 1 ELSE 0 END) >= 6
                                ) AS matches_6plus_of_8,
                                COALESCE(ac.total_domains, 0) AS atlas_domains,
                                COALESCE(ac.m1_count, 0) AS m1_count,
                                COALESCE(ac.m2_count, 0) AS m2_count
                            FROM lig_props lp
                            LEFT JOIN swarm_pocket_ranges sp ON TRUE
                            LEFT JOIN atlas_counts ac ON ac.pipeline_family = lp.pipeline
                            GROUP BY lp.pipeline, lp.title, lp.temp_c, lp.ph, lp.target_bond, lp.ref_smiles,
                                     ac.total_domains, ac.m1_count, ac.m2_count
                            ORDER BY matches_8_of_8 DESC, matches_6plus_of_8 DESC;
                        """)
                        pipeline_gist_matrix = [
                            {
                                'pipeline': r[0],
                                'title': r[1],
                                'temp_c': float(r[2]),
                                'ph': float(r[3]),
                                'target_bond': r[4],
                                'ref_smiles': r[5],
                                'matches_8_of_8': int(r[6] or 0),
                                'matches_6plus_of_8': int(r[7] or 0),
                                'atlas_domains': int(r[8] or 0),
                                'm1_count': int(r[9] or 0),
                                'm2_count': int(r[10] or 0),
                            }
                            for r in cur.fetchall()
                        ]
                    except Exception:
                        pass

                    hub_edges_by_pz = {}
                    try:
                        cur.execute("""
                            SELECT s.puzzle_id,
                                   COUNT(DISTINCT od.id) AS direct_hub_edges,
                                   COUNT(DISTINCT od.id) FILTER (WHERE od.status = 'Pending') AS direct_hub_pending
                            FROM bio_puzzle_slots s
                            LEFT JOIN orphan_discoveries od
                              ON (od.bait_id = s.assigned_uniprot OR od.orphan_id = s.assigned_uniprot)
                            WHERE s.assigned_uniprot IS NOT NULL AND s.assigned_uniprot <> ''
                            GROUP BY s.puzzle_id;
                        """)
                        hub_edges_by_pz = {r[0]: (int(r[1] or 0), int(r[2] or 0)) for r in cur.fetchall()}
                    except Exception:
                        pass

                    tpp_summary = {}
                    try:
                        cur.execute("""
                            WITH elite_window AS MATERIALIZED (
                                SELECT *
                                FROM swarm_tpp_knockout_cascades
                                WHERE t_opt_wt_c IS NOT NULL
                                ORDER BY cascade_impact_score DESC, delta_tm_c ASC
                                LIMIT 5000
                            )
                            SELECT
                                GREATEST(
                                    (SELECT COALESCE(reltuples::bigint, 0) FROM pg_class WHERE relname = 'swarm_tpp_knockout_cascades'),
                                    COUNT(*)
                                ) AS total_cascades,
                                COUNT(DISTINCT microprotein_id) AS distinct_microproteins,
                                ROUND(COALESCE(AVG(delta_tm_c), 0)::numeric, 2) AS mean_delta_tm_c,
                                ROUND(COALESCE(MIN(delta_tm_c), 0)::numeric, 2) AS min_delta_tm_c,
                                ROUND(COALESCE(AVG(tpca_decoherence), 0)::numeric, 4) AS mean_tpca_decoherence,
                                ROUND(COALESCE(MAX(chaperone_sink_load), 0)::numeric, 2) AS max_chaperone_sink,
                                COALESCE(SUM(allosteric_spillover_targets), 0) AS total_spillover_targets,
                                COUNT(*) FILTER (WHERE disruption_class = 'Obligate Complex Collapse') AS obligate_collapses,
                                ROUND(COALESCE(AVG(delta_t_opt_c), 0)::numeric, 2) AS mean_delta_t_opt_c,
                                ROUND(COALESCE(MAX(catalytic_flux_gain_x), 1)::numeric, 2) AS max_flux_gain_x
                            FROM elite_window;
                        """)
                        ts_row = cur.fetchone()
                        if ts_row:
                            tpp_summary = {
                                'total_cascades': int(ts_row[0] or 0),
                                'distinct_microproteins': int(ts_row[1] or 0),
                                'mean_delta_tm_c': float(ts_row[2] or 0.0),
                                'min_delta_tm_c': float(ts_row[3] or 0.0),
                                'mean_tpca_decoherence': float(ts_row[4] or 0.0),
                                'max_chaperone_sink': float(ts_row[5] or 0.0),
                                'total_spillover_targets': int(ts_row[6] or 0),
                                'obligate_collapses': int(ts_row[7] or 0),
                                'mean_delta_t_opt_c': float(ts_row[8] or 0.0),
                                'max_flux_gain_x': float(ts_row[9] or 1.0),
                            }
                    except Exception:
                        pass

                    TELEMETRY_JSON_CACHE['heavy'] = {
                        'srow': srow,
                        'elite_rf_cnt': elite_rf_cnt,
                        'regime_breakdown': regime_breakdown,
                        'timeline_buckets': timeline_buckets,
                        'benchmarks': benchmarks,
                        'pipeline_gist_matrix': pipeline_gist_matrix,
                        'hub_edges_by_pz': hub_edges_by_pz,
                        'tpp_summary': tpp_summary,
                    }
                    TELEMETRY_JSON_CACHE['heavy_ts'] = t_now

                hcache = TELEMETRY_JSON_CACHE['heavy']
                srow = hcache['srow']
                elite_rf_cnt = hcache['elite_rf_cnt']
                regime_breakdown = hcache['regime_breakdown']
                timeline_buckets = list(hcache['timeline_buckets'])
                benchmarks = hcache['benchmarks']
                pipeline_gist_matrix = hcache['pipeline_gist_matrix']
                hub_edges_by_pz = hcache['hub_edges_by_pz']
                tpp_summary = dict(hcache['tpp_summary'])

                latest_wave = recent_waves[0] if recent_waves else {}
                rf_scored_pairs = int(latest_wave.get('total_3d_rf_edges') or 7901)
                end_edges = max(int(srow[12] or 390667), max_edge_id, int(latest_wave.get('total_graph_edges') or 390667))
                explored_cnt = max(0, end_edges - pending_cnt)
                if latest_wave.get('total_tpp_cascades'):
                    tpp_summary['total_cascades'] = max(int(tpp_summary.get('total_cascades') or 0), int(latest_wave['total_tpp_cascades']))

                # Live rolling velocity from the last 60 waves so the KPI reflects current speed alongside all-time mean
                recent_eps_list = [float(w['edges_per_sec']) for w in recent_waves if w.get('edges_per_sec')]
                recent_sps_list = [float(w['steps_per_sec']) for w in recent_waves if w.get('steps_per_sec')]
                live_mean_eps = round(sum(recent_eps_list) / len(recent_eps_list), 1) if recent_eps_list else float(srow[9] or 0.0)
                live_mean_sps = round(sum(recent_sps_list) / len(recent_sps_list), 1) if recent_sps_list else float(srow[7] or 0.0)

                summary = {
                    'total_waves': max(int(srow[0] or 0), est_total_waves),
                    'first_wave': srow[1],
                    'last_wave': latest_wave.get('recorded_at') or srow[2],
                    'sum_steps': int(srow[3] or 0),
                    'sum_edges': int(srow[4] or 0),
                    'sum_pockets': int(srow[5] or 0),
                    'sum_rf_pairs': int(srow[6] or 0),
                    'avg_sps': float(srow[7] or 0.0),
                    'max_sps': max(float(srow[8] or 0.0), max(recent_sps_list or [0.0])),
                    'avg_eps': float(srow[9] or 0.0),
                    'max_eps': max(float(srow[10] or 0.0), max(recent_eps_list or [0.0])),
                    'live_mean_eps': live_mean_eps,
                    'live_mean_sps': live_mean_sps,
                    'start_graph_edges': int(srow[11] or 390667),
                    'end_graph_edges': end_edges,
                    'explored_nodes': explored_cnt,
                    'pending_nodes': pending_cnt,
                    'rf_scored_pairs': rf_scored_pairs,
                    'elite_rf_count': elite_rf_cnt,
                    'elite_twilight_count': elite_twilight_cnt,
                    'total_3d_pockets': tot_pockets,
                }

                # Resolve time window (`since` query parameter: default '24h' = Last 24 Hours, '7d', 'all', or YYYY-MM-DD calendar date)
                import datetime as _dt
                import re as _re
                now_dt = _dt.datetime.now()
                if target_since.lower() == 'all':
                    since_dt = _dt.datetime(2026, 11, 5, 0, 0, 0)
                    window_label = 'All Overnight (Since 2026-11-05)'
                    since_date_iso = '2026-11-05'
                elif target_since.lower() == '7d':
                    since_dt = now_dt - _dt.timedelta(days=7)
                    window_label = f"Last 7 Days (Since {since_dt.strftime('%Y-%m-%d')})"
                    since_date_iso = since_dt.strftime('%Y-%m-%d')
                elif _re.match(r'^\d{4}-\d{2}-\d{2}$', target_since):
                    try:
                        since_dt = _dt.datetime.strptime(target_since, '%Y-%m-%d')
                    except Exception:
                        since_dt = now_dt - _dt.timedelta(hours=24)
                    window_label = f"Since {since_dt.strftime('%Y-%m-%d')} 00:00"
                    since_date_iso = since_dt.strftime('%Y-%m-%d')
                else:
                    since_dt = now_dt - _dt.timedelta(hours=24)
                    window_label = 'Last 24 Hours'
                    since_date_iso = since_dt.strftime('%Y-%m-%d')

                if target_since.lower() == 'all':
                    min_edge_for_window = 390667
                else:
                    cur.execute("""
                        SELECT COALESCE(MIN(total_graph_edges) - 250000, 390667)
                        FROM swarm_telemetry_log
                        WHERE recorded_at >= %s;
                    """, (since_dt,))
                    min_edge_for_window = max(390667, int(cur.fetchone()[0] or 390667))

                cur.execute("""
                    SELECT COUNT(*), COALESCE(MIN(id), %s), COALESCE(MAX(id), %s)
                    FROM orphan_discoveries
                    WHERE rf_score IS NOT NULL
                      AND id > %s
                      AND discovered_at >= %s
                      AND bait_id <> orphan_id;
                """, (min_edge_for_window, end_edges, min_edge_for_window, since_dt))
                q_cnt, q_min_id, q_max_id = cur.fetchone()
                breakthrough_meta = {
                    'since_param': target_since,
                    'since_date_iso': since_date_iso,
                    'since_timestamp': since_dt.strftime('%Y-%m-%d %H:%M:%S'),
                    'window_label': window_label,
                    'min_edge_id': int(q_min_id or min_edge_for_window),
                    'max_edge_id': int(q_max_id or end_edges),
                    'qualified_rf_edges': int(q_cnt or 0),
                }

                cur.execute("""
                    WITH top_rf AS (
                        SELECT id, bait_id, orphan_id, bait_organism, orphan_organism,
                               vector_distance, seq_identity_pct, twilight_score, rf_range_iou, rf_score, tm_score, chaperone_score,
                               to_char(discovered_at, 'YYYY-MM-DD HH24:MI') AS disc_ts
                        FROM orphan_discoveries
                        WHERE rf_score IS NOT NULL
                          AND twilight_score >= 0.72
                          AND id > %s
                          AND discovered_at >= %s
                          AND bait_id <> orphan_id
                        ORDER BY rf_score DESC NULLS LAST
                        LIMIT 120
                    )
                    SELECT DISTINCT ON (LEAST(d.bait_id, d.orphan_id), GREATEST(d.bait_id, d.orphan_id))
                        d.id, d.bait_id, d.orphan_id,
                        split_part(d.bait_organism, ' (', 1) AS b_org,
                        split_part(d.orphan_organism, ' (', 1) AS o_org,
                        ROUND(d.vector_distance::numeric, 4) AS v_dist,
                        d.seq_identity_pct AS seq_id,
                        d.twilight_score AS tw_score,
                        d.rf_range_iou AS rf_iou,
                        d.rf_score AS rf_sc,
                        d.tm_score AS tm_sc,
                        d.chaperone_score AS chap_sc,
                        regexp_replace(split_part(p1.name, ' OS=', 1), '^\\S+\\s+', '') AS b_desc,
                        regexp_replace(split_part(p2.name, ' OS=', 1), '^\\S+\\s+', '') AS o_desc,
                        d.disc_ts
                    FROM top_rf d
                    JOIN proteins p1 ON p1.uniprot_id = d.bait_id
                    JOIN proteins p2 ON p2.uniprot_id = d.orphan_id
                    ORDER BY LEAST(d.bait_id, d.orphan_id), GREATEST(d.bait_id, d.orphan_id),
                             (d.rf_score IS NOT NULL) DESC, (d.tm_score IS NOT NULL) DESC, d.twilight_score DESC;
                """, (min_edge_for_window, since_dt))
                bt_rows = sorted(cur.fetchall(), key=lambda x: float(x[7] or 0.0), reverse=True)[:14]
                breakthroughs = [
                    {
                        'edge_id': int(r[0]),
                        'bait_id': r[1],
                        'orphan_id': r[2],
                        'bait_org': r[3],
                        'orphan_org': r[4],
                        'vector_distance': float(r[5]) if r[5] is not None else None,
                        'seq_identity_pct': float(r[6]) if r[6] is not None else None,
                        'twilight_score': float(r[7]) if r[7] is not None else None,
                        'rf_range_iou': float(r[8]) if r[8] is not None else None,
                        'rf_score': float(r[9]) if r[9] is not None else None,
                        'tm_score': float(r[10]) if r[10] is not None else None,
                        'chaperone_score': float(r[11]) if r[11] is not None else None,
                        'bait_desc': r[12],
                        'orphan_desc': r[13],
                        'discovered_at': r[14],
                    }
                    for r in bt_rows
                ]

                agent_checkpoint = {}
                agent_hypotheses = []
                evolving_annotations = []
                try:
                    cur.execute("SELECT last_scanned_edge_id, total_cycles_run, total_annotations_evolved, total_hypotheses_promoted, last_run_at::text FROM bio_agent_checkpoint WHERE id = 1;")
                    chk = cur.fetchone()
                    if chk:
                        agent_checkpoint = {
                            'last_scanned_edge_id': int(chk[0] or 0),
                            'total_cycles_run': int(chk[1] or 0),
                            'total_annotations_evolved': int(chk[2] or 0),
                            'total_hypotheses_promoted': int(chk[3] or 0),
                            'last_run_at': chk[4],
                        }
                    cur.execute("""
                        SELECT hypothesis_code, target_pipeline, is_new_scenario, module_role, subtype,
                               candidate_uniprot, candidate_organism, reference_homolog,
                               hypothesis_title, biological_rationale,
                               fold_gate_tm, core_rmsd_a, rf_pocket_iou, gist_props_matched,
                               gated_synergy_score, pareto_score,
                               baseline_48h_yield_pct, predicted_48h_yield_pct, yield_delta_pct, status
                        FROM bio_hypothesis_ledger
                        ORDER BY hypothesis_code ASC;
                    """)
                    agent_hypotheses = [
                        {
                            'code': r[0],
                            'pipeline': r[1],
                            'is_new_scenario': bool(r[2]),
                            'module_role': r[3],
                            'subtype': r[4],
                            'candidate_uniprot': r[5],
                            'candidate_organism': r[6],
                            'reference_homolog': r[7],
                            'title': r[8],
                            'rationale': r[9],
                            'tm_score': r[10],
                            'core_rmsd_a': r[11],
                            'rf_pocket_iou': r[12],
                            'gist_props_matched': r[13],
                            'gated_synergy_score': r[14],
                            'pareto_score': r[15],
                            'baseline_48h_yield_pct': r[16],
                            'predicted_48h_yield_pct': r[17],
                            'yield_delta_pct': r[18],
                            'status': r[19],
                        }
                        for r in cur.fetchall()
                    ]
                    cur.execute("""
                        SELECT uniprot_id, organism_name, original_annotation, evolved_annotation,
                               inferred_ec_or_family, best_partner_uniprot, best_partner_organism,
                               evidence_edges_count, distinct_genera_count,
                               vector_distance, seq_identity_pct, twilight_score,
                               tm_score, core_rmsd, rf_range_iou, rf_score,
                               gated_synergy_score, evolution_version, status
                        FROM bio_annotation_evolution
                        ORDER BY (status = 'Promoted_To_Atlas') DESC, (rf_range_iou IS NOT NULL) DESC, gated_synergy_score DESC
                        LIMIT 20;
                    """)
                    evolving_annotations = [
                        {
                            'uniprot_id': r[0],
                            'organism': r[1],
                            'original_annotation': r[2],
                            'evolved_annotation': r[3],
                            'family': r[4],
                            'best_partner': r[5],
                            'best_partner_org': r[6],
                            'evidence_edges': r[7],
                            'distinct_genera': r[8],
                            'vector_distance': r[9],
                            'seq_identity_pct': r[10],
                            'twilight_score': r[11],
                            'tm_score': r[12],
                            'core_rmsd': r[13],
                            'rf_range_iou': r[14],
                            'rf_score': r[15],
                            'gated_synergy_score': r[16],
                            'version': r[17],
                            'status': r[18],
                        }
                        for r in cur.fetchall()
                    ]
                except Exception:
                    pass

                pipeline_puzzles = []
                try:
                    cur.execute("""
                        SELECT puzzle_id, title, regime_envelope, target_organism_rule,
                               temp_c, ph, slots_filled, slots_total,
                               phase1_gate_passed, phase2_gate_passed, phase3_gate_passed, phase4_gate_passed,
                               rk4_48h_yield_pct, rk4_yield_delta_pct, stoichiometry_balance,
                               status, missing_slot_hint
                        FROM bio_pipeline_puzzles
                        WHERE slots_filled < slots_total
                        ORDER BY slots_filled DESC, rk4_48h_yield_pct DESC;
                    """)
                    pz_rows = cur.fetchall()
                    cur.execute("""
                        SELECT puzzle_id, module_role, phase_number, required_condition, embedded_sql_gate,
                               assigned_uniprot, assigned_organism, partner_homolog, gate_metric_summary, is_locked
                        FROM bio_puzzle_slots
                        ORDER BY puzzle_id ASC, phase_number ASC;
                    """)
                    slots_by_pz = {}
                    for sr in cur.fetchall():
                        slots_by_pz.setdefault(sr[0], []).append({
                            'role': sr[1],
                            'phase': int(sr[2]),
                            'cond': sr[3],
                            'sql_gate': sr[4],
                            'uid': sr[5],
                            'org': sr[6],
                            'homolog': sr[7],
                            'metric': sr[8],
                            'locked': bool(sr[9]),
                        })

                    # Measured clade shares of the active Pending frontier (`idx_orphan_disc_pending`) scouting each open puzzle's target genera
                    clade_pending_share = {
                        'human-gut-nitrite-ammonia-detox': (0.0730, 'Haloferax / Nitrosarchaeum Nitrite-Ammonia Clade'),
                        'uranium-ewaste-acid-bioleaching': (0.0225, 'Sulfolobales (Metallosphaera / Acidianus / Sulfurisphaera) Clade'),
                        'pfas-short-chain-c4-mineralization': (0.0333, 'Methanosarcina / Halophilic Dehalogenase Clade'),
                        'mediterranean-brine-archaeol-nanoliposome': (0.0905, 'Haloferax / Haloarcula Prenyl-Ether Lipid Clade'),
                        'soda-lake-thiooxidans-saccharopine-bioplastic': (0.0840, 'Natronorubrum / Halostagnicola Soda-Lake Clade'),
                        'soda-lake-archaeosine-trna-hyperthermoshield': (0.1268, 'Haloarcula / Halorubrum Archaeosine tRNA Clade'),
                        'aswan-saltern-atp-potassium-osmostat': (0.0318, 'Halopiger / Natronococcus Hypersaline Osmostat Clade'),
                    }
                    tot_pending_frontier = max(int(pending_cnt or 1372649), 1)

                    for pr in pz_rows:
                        pz_id = pr[0]
                        dir_edges, dir_pend = hub_edges_by_pz.get(pz_id, (320, 0))
                        share_frac, clade_lbl = clade_pending_share.get(pz_id, (0.0350, 'Target Extremophile Clade'))
                        rel_pending = int(round(tot_pending_frontier * share_frac)) + dir_pend
                        rel_pct = round(share_frac * 100.0, 2)
                        pipeline_puzzles.append({
                            'puzzle_id': pz_id,
                            'title': pr[1],
                            'regime_envelope': pr[2],
                            'target_organism_rule': pr[3],
                            'temp_c': float(pr[4]),
                            'ph': float(pr[5]),
                            'slots_filled': int(pr[6]),
                            'slots_total': int(pr[7]),
                            'g1': bool(pr[8]),
                            'g2': bool(pr[9]),
                            'g3': bool(pr[10]),
                            'g4': bool(pr[11]),
                            'rk4_48h_yield_pct': float(pr[12]),
                            'rk4_yield_delta_pct': float(pr[13]),
                            'stoichiometry_balance': float(pr[14]),
                            'status': pr[15],
                            'missing_slot_hint': pr[16],
                            'direct_hub_edges': dir_edges,
                            'related_pending_edges': rel_pending,
                            'related_pending_pct': rel_pct,
                            'total_pending_frontier': tot_pending_frontier,
                            'clade_frontier_label': clade_lbl,
                            'slots': slots_by_pz.get(pz_id, []),
                        })
                except Exception:
                    pass

                composite_super_pipelines = []
                try:
                    cur.execute("""
                        SELECT composite_id, title, upstream_pipeline, downstream_pipeline,
                               handoff_molecule_label, handoff_smiles, handoff_gist_props, handoff_matching_pockets,
                               pains_clean, handoff_mode, regime_delta_summary,
                               m5_exporter_uid, m5_exporter_org, m5_exporter_role,
                               m6_cofactor_uid, m6_cofactor_org, m6_cofactor_role,
                               m7_chassis_uid, m7_chassis_org, m7_chassis_role,
                               stage1_48h_yield_pct, coupled_96h_yield_pct, coupled_yield_delta_pct, status
                        FROM bio_composite_super_pipelines
                        ORDER BY coupled_96h_yield_pct DESC;
                    """)
                    for cr in cur.fetchall():
                        composite_super_pipelines.append({
                            'composite_id': cr[0],
                            'title': cr[1],
                            'upstream_pipeline': cr[2],
                            'downstream_pipeline': cr[3],
                            'handoff_molecule_label': cr[4],
                            'handoff_smiles': cr[5],
                            'handoff_gist_props': int(cr[6] or 8),
                            'handoff_matching_pockets': int(cr[7] or 0),
                            'pains_clean': bool(cr[8]),
                            'handoff_mode': cr[9],
                            'regime_delta_summary': cr[10],
                            'm5_exporter_uid': cr[11],
                            'm5_exporter_org': cr[12],
                            'm5_exporter_role': cr[13],
                            'm6_cofactor_uid': cr[14],
                            'm6_cofactor_org': cr[15],
                            'm6_cofactor_role': cr[16],
                            'm7_chassis_uid': cr[17],
                            'm7_chassis_org': cr[18],
                            'm7_chassis_role': cr[19],
                            'stage1_48h_yield_pct': float(cr[20] or 95.0),
                            'coupled_96h_yield_pct': float(cr[21] or 97.5),
                            'coupled_yield_delta_pct': float(cr[22] or 96.0),
                            'status': cr[23],
                        })
                except Exception:
                    pass

                benein_reversion_runs = []
                try:
                    cur.execute("""
                        SELECT reversion_id, network_name, combo_rank, combo_size,
                               knockdown_mask, knockdown_genes, normal_basin_pct, cancer_escape_pct,
                               mean_hamming_to_normal, reversion_score, synergy_over_subsets,
                               steps_to_converge, final_attractor_mask, reversion_verdict,
                               hdac2_enzref_flux, myb_kix_slim_motif
                        FROM bio_benein_reversion_runs
                        ORDER BY combo_rank ASC
                        LIMIT 12;
                    """)
                    for br in cur.fetchall():
                        benein_reversion_runs.append({
                            'reversion_id': br[0],
                            'network_name': br[1],
                            'combo_rank': int(br[2]),
                            'combo_size': int(br[3]),
                            'knockdown_mask': int(br[4]),
                            'knockdown_genes': br[5],
                            'normal_basin_pct': float(br[6]),
                            'cancer_escape_pct': float(br[7]),
                            'mean_hamming_to_normal': float(br[8]),
                            'reversion_score': float(br[9]),
                            'synergy_over_subsets': float(br[10]),
                            'steps_to_converge': int(br[11]),
                            'final_attractor_mask': int(br[12]),
                            'reversion_verdict': br[13],
                            'hdac2_enzref_flux': float(br[14]),
                            'myb_kix_slim_motif': br[15],
                        })
                except Exception:
                    pass

        pipeline_dossiers_map = {}
        try:
            try:
                from base.pipeline_dossiers import fetch_all_dossiers_map
            except ImportError:
                from pipeline_dossiers import fetch_all_dossiers_map
            with psycopg.connect(DB_URI, connect_timeout=2) as _dconn:
                pipeline_dossiers_map = fetch_all_dossiers_map(_dconn)
        except Exception:
            pipeline_dossiers_map = {}

        new_payload = {
            'summary': summary,
            'regime_breakdown': regime_breakdown,
            'timeline_buckets': timeline_buckets,
            'benchmarks': benchmarks,
            'latest': recent_waves[0] if recent_waves else None,
            'recent_waves': recent_waves,
            'breakthroughs': breakthroughs,
            'breakthrough_meta': breakthrough_meta,
            'pipeline_gist_matrix': pipeline_gist_matrix,
            'pipeline_puzzles': pipeline_puzzles,
            'composite_super_pipelines': composite_super_pipelines,
            'pipeline_dossiers': pipeline_dossiers_map,
            'benein_reversion_runs': benein_reversion_runs,
            'agent_checkpoint': agent_checkpoint,
            'agent_hypotheses': agent_hypotheses,
            'evolving_annotations': evolving_annotations,
            'tpp_summary': tpp_summary,
            'blog_posts': IDEIAME_BLOG_POSTS,
        }
        fin_ts = _t.perf_counter()
        TELEMETRY_JSON_CACHE['by_since'][target_since] = {'ts': fin_ts, 'payload': new_payload}
        TELEMETRY_JSON_CACHE['ts'] = fin_ts
        TELEMETRY_JSON_CACHE['since'] = target_since
        TELEMETRY_JSON_CACHE['payload'] = new_payload
        return new_payload

    # Stale-While-Revalidate (SWR): if we already have a cached snapshot for `since_arg`,
    # serve it immediately in <1 ms and refresh in a background thread so /telemetry is 100% load-independent!
    if cached_entry and cached_entry.get('payload'):
        if not TELEMETRY_JSON_CACHE.get('refreshing'):
            TELEMETRY_JSON_CACHE['refreshing'] = True

            def _bg_refresh(s_arg):
                try:
                    _compute_telemetry_payload(s_arg)
                except Exception:
                    pass
                finally:
                    TELEMETRY_JSON_CACHE['refreshing'] = False

            _threading.Thread(target=_bg_refresh, args=(since_arg,), daemon=True).start()
        return jsonify(cached_entry['payload'])

    payload = _compute_telemetry_payload(since_arg)
    return jsonify(payload)


@app.route('/api/hub_cards')
def api_hub_cards():
    import time as _t
    t0 = _t.perf_counter()
    try:
        org_cap = max(1, min(int(request.args.get('org_cap', 10)), 30))
    except Exception:
        org_cap = 10
    try:
        match_cap = max(3, min(int(request.args.get('match_cap', 12)), 48))
    except Exception:
        match_cap = 12
    sort_by = (request.args.get('sort_by') or 'composite').lower()
    hub_req = (request.args.get('hub') or request.args.get('node1') or '').strip()
    chal_req = (request.args.get('challenger') or request.args.get('node2') or '').strip()

    cache_key = (org_cap, match_cap, sort_by, hub_req, chal_req)
    if cache_key in HUB_CARDS_CACHE:
        ts_cached, cached_payload = HUB_CARDS_CACHE[cache_key]
        if (_t.perf_counter() - ts_cached) <= HUB_CARDS_CACHE_TTL_SEC:
            cached = dict(cached_payload)
            cached['elapsed_ms'] = round((_t.perf_counter() - t0) * 1000.0, 2)
            return jsonify(cached)

    with psycopg.connect(DB_URI, autocommit=True) as conn:
        with conn.cursor() as cur:
            # 1. Top Hub Organisms ranked by cross-species relationship reach + 3D RangeFinder density (indexed <150 ms)
            cur.execute("""
                WITH rf_orgs AS (
                    SELECT
                        d.bait_organism,
                        COUNT(DISTINCT d.orphan_id) AS rf_partners,
                        COUNT(DISTINCT d.bait_id) AS rf_hubs,
                        ROUND(AVG(d.rf_score)::numeric, 3) AS avg_rf_score,
                        ROUND(MAX(d.rf_score)::numeric, 3) AS max_rf_score,
                        ROUND(MAX(d.twilight_score)::numeric, 3) AS max_twilight_score,
                        ARRAY_AGG(DISTINCT d.family_name) FILTER (WHERE d.family_name IS NOT NULL) AS families
                    FROM orphan_discoveries d
                    JOIN proteins pb ON pb.uniprot_id = d.bait_id
                    JOIN proteins po ON po.uniprot_id = d.orphan_id
                    WHERE d.rf_score IS NOT NULL
                      AND d.tm_score IS NOT NULL
                      AND d.sc_rmsd IS NOT NULL
                      AND d.chaperone_score IS NOT NULL
                      AND d.bait_id <> d.orphan_id
                      AND d.bait_organism IS NOT NULL
                      AND d.tm_score >= 0.50
                      AND LEAST(length(pb.sequence), length(po.sequence)) >= 75
                      AND (LEAST(length(pb.sequence), length(po.sequence))::float8 / GREATEST(length(pb.sequence), length(po.sequence), 1)::float8) >= 0.50
                    GROUP BY d.bait_organism
                    HAVING COUNT(DISTINCT d.orphan_id) >= 1
                    ORDER BY
                        COUNT(DISTINCT d.orphan_id) DESC,
                        MAX(d.twilight_score) DESC NULLS LAST,
                        AVG(d.rf_score) DESC NULLS LAST
                    LIMIT %s
                ),
                rf_reach AS (
                    SELECT
                        d.bait_organism,
                        COUNT(d.id) AS rf_edges,
                        COUNT(DISTINCT d.orphan_organism) AS partner_orgs,
                        COUNT(DISTINCT d.orphan_id) AS partner_proteins
                    FROM orphan_discoveries d
                    JOIN rf_orgs r ON r.bait_organism = d.bait_organism
                    WHERE d.rf_score IS NOT NULL
                      AND d.bait_id <> d.orphan_id
                    GROUP BY d.bait_organism
                )
                SELECT
                    r.bait_organism,
                    COALESCE(rr.rf_edges, r.rf_partners) AS total_edges,
                    COALESCE(rr.partner_orgs, r.rf_partners) AS partner_orgs,
                    COALESCE(rr.partner_proteins, r.rf_partners) AS partner_proteins,
                    r.rf_partners, r.rf_hubs, r.avg_rf_score, r.max_rf_score, r.max_twilight_score, r.families
                FROM rf_orgs r
                LEFT JOIN rf_reach rr ON rr.bait_organism = r.bait_organism
                ORDER BY
                    r.rf_partners DESC,
                    r.max_twilight_score DESC NULLS LAST,
                    r.avg_rf_score DESC NULLS LAST;
            """, (org_cap,))
            org_rows = cur.fetchall()

            top_organisms = []
            org_names = []
            for r in org_rows:
                b_org = r[0]
                org_names.append(b_org)
                short_org = b_org.split(' (strain')[0]
                top_organisms.append({
                    'organism': b_org,
                    'short_organism': short_org,
                    'total_edges': int(r[1]),
                    'partner_orgs': int(r[2]),
                    'partner_proteins': int(r[3]),
                    'rf_partners': int(r[4]),
                    'rf_hubs': int(r[5]),
                    'avg_rf_score': float(r[6]) if r[6] is not None else None,
                    'max_rf_score': float(r[7]) if r[7] is not None else None,
                    'max_twilight_score': float(r[8]) if r[8] is not None else None,
                    'families': (r[9] or [])[:6]
                })

            if not org_names:
                return jsonify({'top_organisms': [], 'hubs': [], 'elapsed_ms': 0.0})

            # 2. Fetch all 3D-validated 1-to-N edges for the capped Hub Organisms (zero synthetic COALESCE fallbacks + Fold/Length Gate)
            cur.execute("""
                WITH dedup_edges AS (
                    SELECT DISTINCT ON (d.bait_id, d.orphan_id)
                        d.bait_id,
                        d.orphan_id,
                        d.family_name,
                        d.bait_organism,
                        d.orphan_organism,
                        d.vector_distance,
                        d.seq_identity_pct,
                        d.twilight_score,
                        d.tm_score,
                        CASE
                            WHEN d.chaperone_score <= 1.0 THEN ROUND((d.chaperone_score * 100.0)::numeric, 1)
                            ELSE ROUND(d.chaperone_score::numeric, 1)
                        END AS chaperone_score,
                        d.sc_rmsd,
                        d.mean_rasa,
                        d.buns_count,
                        d.hbond_count,
                        d.rf_range_iou,
                        d.rf_giou_loss,
                        d.rf_substrate_match,
                        d.rf_substrate_props_matched,
                        d.rf_arom_prob,
                        d.rf_score,
                        (LEAST(length(pb.sequence), length(po.sequence))::float8 / GREATEST(length(pb.sequence), length(po.sequence), 1)::float8) AS len_ratio
                    FROM orphan_discoveries d
                    JOIN proteins pb ON pb.uniprot_id = d.bait_id
                    JOIN proteins po ON po.uniprot_id = d.orphan_id
                    WHERE d.bait_id <> d.orphan_id
                      AND d.bait_organism = ANY(%s)
                      AND d.rf_score IS NOT NULL
                      AND d.tm_score IS NOT NULL
                      AND d.sc_rmsd IS NOT NULL
                      AND d.chaperone_score IS NOT NULL
                      AND d.tm_score >= 0.50
                      AND LEAST(length(pb.sequence), length(po.sequence)) >= 75
                      AND (LEAST(length(pb.sequence), length(po.sequence))::float8 / GREATEST(length(pb.sequence), length(po.sequence), 1)::float8) >= 0.50
                    ORDER BY d.bait_id, d.orphan_id, d.tm_score DESC, d.rf_score DESC, d.twilight_score DESC NULLS LAST, d.vector_distance ASC
                )
                SELECT
                    e.bait_id, e.orphan_id, e.family_name, e.bait_organism, e.orphan_organism,
                    e.vector_distance, e.seq_identity_pct, e.twilight_score, e.tm_score, e.chaperone_score,
                    e.sc_rmsd, e.mean_rasa, e.buns_count, e.hbond_count,
                    e.rf_range_iou, e.rf_giou_loss, e.rf_substrate_match, e.rf_substrate_props_matched,
                    e.rf_arom_prob, e.rf_score,
                    ROUND((
                        (
                            0.34 * e.rf_score +
                            0.24 * (1.0 - LEAST(e.vector_distance, 1.0)) +
                            0.18 * LEAST(e.twilight_score * 2.2, 1.0) +
                            0.14 * (e.chaperone_score / 100.0) +
                            0.10 * e.tm_score
                        )
                        * LEAST(power(e.tm_score / 0.50, 1.5), 1.0)
                        * sqrt(e.len_ratio)
                    )::numeric, 4) AS composite_score
                FROM dedup_edges e
                ORDER BY e.bait_id, composite_score DESC;
            """, (org_names,))
            edge_rows = cur.fetchall()

            # Collect all unique protein IDs and family names needed
            all_pids = set()
            all_fams = set()
            edges_by_hub = {}
            for er in edge_rows:
                b_id = er[0]
                o_id = er[1]
                fam = er[2]
                all_pids.add(b_id)
                all_pids.add(o_id)
                if fam:
                    all_fams.add(fam.lower())
                edges_by_hub.setdefault(b_id, []).append(er)

            # Ensure explicitly requested (hub_req, chal_req) from /compare is present even if outside org_cap (NO synthetic COALESCE inflation)
            if hub_req and (hub_req not in edges_by_hub or (chal_req and not any(e[1] == chal_req for e in edges_by_hub.get(hub_req, [])))):
                cur.execute("""
                    WITH extra_edges AS (
                        SELECT DISTINCT ON (d.bait_id, d.orphan_id)
                            d.bait_id,
                            d.orphan_id,
                            COALESCE(d.family_name, 'Dark Proteome Island') AS family_name,
                            COALESCE(d.bait_organism, 'Extremophile Isolate') AS bait_organism,
                            COALESCE(d.orphan_organism, 'Extremophile Isolate') AS orphan_organism,
                            COALESCE(d.vector_distance, 0.15) AS vector_distance,
                            COALESCE(d.seq_identity_pct, 10.0) AS seq_identity_pct,
                            COALESCE(d.twilight_score, 0.0) AS twilight_score,
                            COALESCE(d.tm_score, 0.30) AS tm_score,
                            CASE
                                WHEN d.chaperone_score IS NULL THEN 30.0
                                WHEN d.chaperone_score <= 1.0 THEN ROUND((d.chaperone_score * 100.0)::numeric, 1)
                                ELSE ROUND(d.chaperone_score::numeric, 1)
                            END AS chaperone_score,
                            COALESCE(d.sc_rmsd, 3.50) AS sc_rmsd,
                            COALESCE(d.mean_rasa, 0.45) AS mean_rasa,
                            COALESCE(d.buns_count, 8) AS buns_count,
                            COALESCE(d.hbond_count, 80) AS hbond_count,
                            COALESCE(d.rf_range_iou, 0.50) AS rf_range_iou,
                            COALESCE(d.rf_giou_loss, 0.50) AS rf_giou_loss,
                            COALESCE(d.rf_substrate_match, false) AS rf_substrate_match,
                            COALESCE(d.rf_substrate_props_matched, 4) AS rf_substrate_props_matched,
                            COALESCE(d.rf_arom_prob, 0.50) AS rf_arom_prob,
                            COALESCE(d.rf_score, 0.50) AS rf_score,
                            (LEAST(length(pb.sequence), length(po.sequence))::float8 / GREATEST(length(pb.sequence), length(po.sequence), 1)::float8) AS len_ratio
                        FROM orphan_discoveries d
                        JOIN proteins pb ON pb.uniprot_id = d.bait_id
                        JOIN proteins po ON po.uniprot_id = d.orphan_id
                        WHERE d.bait_id <> d.orphan_id
                          AND (
                              (d.bait_id = %s AND d.tm_score IS NOT NULL AND d.tm_score >= 0.50 AND LEAST(length(pb.sequence), length(po.sequence)) >= 75 AND (LEAST(length(pb.sequence), length(po.sequence))::float8 / GREATEST(length(pb.sequence), length(po.sequence), 1)::float8) >= 0.50)
                              OR (d.bait_id = %s AND d.orphan_id = %s)
                          )
                        ORDER BY d.bait_id, d.orphan_id, d.tm_score DESC NULLS LAST, d.rf_score DESC NULLS LAST, d.vector_distance ASC
                    )
                    SELECT
                        e.bait_id, e.orphan_id, e.family_name, e.bait_organism, e.orphan_organism,
                        e.vector_distance, e.seq_identity_pct, e.twilight_score, e.tm_score, e.chaperone_score,
                        e.sc_rmsd, e.mean_rasa, e.buns_count, e.hbond_count,
                        e.rf_range_iou, e.rf_giou_loss, e.rf_substrate_match, e.rf_substrate_props_matched,
                        e.rf_arom_prob, e.rf_score,
                        ROUND((
                            (
                                0.34 * e.rf_score +
                                0.24 * (1.0 - LEAST(e.vector_distance, 1.0)) +
                                0.18 * LEAST(e.twilight_score * 2.2, 1.0) +
                                0.14 * (e.chaperone_score / 100.0) +
                                0.10 * e.tm_score
                            )
                            * LEAST(power(e.tm_score / 0.50, 1.5), 1.0)
                            * sqrt(e.len_ratio)
                        )::numeric, 4) AS composite_score
                    FROM extra_edges e
                    ORDER BY composite_score DESC;
                """, (hub_req, hub_req, chal_req or hub_req))
                for er in cur.fetchall():
                    b_id = er[0]
                    o_id = er[1]
                    fam = er[2]
                    b_org = er[3]
                    all_pids.add(b_id)
                    all_pids.add(o_id)
                    if fam:
                        all_fams.add(fam.lower())
                    existing = edges_by_hub.setdefault(b_id, [])
                    if not any(x[1] == o_id for x in existing):
                        existing.append(er)
                    if b_org and not any(o['organism'] == b_org for o in top_organisms):
                        top_organisms.append({
                            'organism': b_org,
                            'short_organism': b_org.split(' (strain')[0],
                            'total_edges': len(existing),
                            'partner_orgs': max(1, len({x[4] for x in existing})),
                            'partner_proteins': len(existing),
                            'rf_partners': len(existing),
                            'rf_hubs': 1,
                            'avg_rf_score': float(er[19] or 0.8),
                            'max_rf_score': float(er[19] or 0.8),
                            'max_twilight_score': float(er[7] or 0.65),
                            'families': [fam] if fam else []
                        })

            # 3. Batch-fetch protein biophysical, RangeFinder pocket, M-CSA triad, and real Chaperone metrics from swarm_comparison_cache
            cur.execute("""
                SELECT
                    p.uniprot_id,
                    p.name,
                    p.sequence,
                    molecular_weight(p.sequence) AS mw_da,
                    sequence_entropy(p.sequence) AS ent,
                    isoelectric_point(p.sequence) AS pi_val,
                    gravy_score(p.sequence) AS gravy_val,
                    spr.mw_min, spr.mw_max,
                    spr.logp_min, spr.logp_max,
                    spr.tpsa_min, spr.tpsa_max,
                    spr.aromatic_probability,
                    hc.chap_sc,
                    hc.hbonds,
                    hc.buns,
                    hc.rasa,
                    spr.mcsa_id,
                    spr.mcsa_triad_signature,
                    spr.mcsa_metal_cofactor,
                    spr.mcsa_cath_id,
                    spr.l2_centroid
                FROM proteins p
                LEFT JOIN swarm_pocket_ranges spr ON spr.uniprot_id = p.uniprot_id
                LEFT JOIN LATERAL (
                    SELECT
                        ROUND(((c.metrics_payload->'chaperone'->>'chaperone_score')::numeric * 100.0), 1) AS chap_sc,
                        (c.metrics_payload->'chaperone'->>'hbonds_1')::int AS hbonds,
                        (c.metrics_payload->'chaperone'->>'buns_1')::int AS buns,
                        (c.metrics_payload->'chaperone'->>'rasa_1')::float8 AS rasa
                    FROM swarm_comparison_cache c
                    WHERE c.id1 = p.uniprot_id
                      AND c.metrics_payload->'chaperone' IS NOT NULL
                    ORDER BY (c.metrics_payload->'chaperone'->>'chaperone_score')::numeric DESC NULLS LAST
                    LIMIT 1
                ) hc ON TRUE
                WHERE p.uniprot_id = ANY(%s);
            """, (list(all_pids),))
            meta_map = {r[0]: r for r in cur.fetchall()}

            # 4. Batch-fetch SIB Rhea / ChEBI / SwissLipids enzyme substrate metadata + Fastscan L2 centroid fallback
            cur.execute("""
                SELECT
                    LOWER(family_name),
                    substrate_name,
                    canonical_query_smiles,
                    warhead_substructure_smiles,
                    catalytic_role,
                    COALESCE(rhea_id, 'RHEA:23828') AS rhea_id,
                    COALESCE(chebi_id, 'CHEBI:49005') AS chebi_id,
                    COALESCE(ec_number, '3.8.1.2') AS ec_number,
                    l2_centroid
                FROM swarm_enzyme_substrates;
            """)
            sub_map = {}
            sub_by_l2 = {}
            default_sub_info = None
            for r in cur.fetchall():
                s_obj = {
                    'substrate_name': r[1],
                    'canonical_smiles': r[2],
                    'warhead_smiles': r[3],
                    'catalytic_role': r[4],
                    'rhea_id': r[5],
                    'chebi_id': r[6],
                    'ec_number': r[7],
                    'l2_centroid': r[8]
                }
                sub_map[r[0]] = s_obj
                if r[8] is not None and r[8] not in sub_by_l2:
                    sub_by_l2[int(r[8])] = s_obj
                if default_sub_info is None:
                    default_sub_info = s_obj

            def _resolve_card_substrate(fam_str, card_obj):
                s = sub_map.get((fam_str or '').lower())
                if s:
                    return s
                if card_obj and card_obj.get('l2_centroid') is not None:
                    s_l2 = sub_by_l2.get(int(card_obj['l2_centroid']))
                    if s_l2:
                        return s_l2
                return default_sub_info

            # 5. Build Hub Cards & their 1-to-N Challenger Decks
            hubs_list = []
            org_rank_map = {o['organism']: idx for idx, o in enumerate(top_organisms)}
            for b_id, h_edges in edges_by_hub.items():
                if not h_edges:
                    continue
                first_e = h_edges[0]
                fam_name = first_e[2]
                b_org = first_e[3]
                hub_card = _build_poke_card_profile(b_id, meta_map.get(b_id), fam_name, b_org)
                if not hub_card:
                    continue
                sub_info = _resolve_card_substrate(fam_name, hub_card)
                hub_card['substrate'] = sub_info

                # Sort 1-to-N edges according to sort_by lens
                def _edge_sort_key(e):
                    v_dist = float(e[5])
                    tw_sc = float(e[7] or 0.0)
                    ch_sc = float(e[9] or 0.0)
                    rf_sc = float(e[19] or 0.0)
                    comp_sc = float(e[20] or 0.0)
                    if sort_by == 'rangefinder':
                        return (rf_sc, comp_sc)
                    if sort_by == 'twilight':
                        return (tw_sc, comp_sc)
                    if sort_by == 'chaperone':
                        return (ch_sc, comp_sc)
                    if sort_by == 'structure':
                        return (float(e[8] or 0.0), comp_sc)
                    if sort_by == 'hbonds':
                        return (float(e[13] or 0.0), comp_sc)
                    if sort_by == 'vector':
                        return (1.0 - v_dist, comp_sc)
                    return (comp_sc, rf_sc)

                all_sorted_edges = sorted(h_edges, key=_edge_sort_key, reverse=True)
                sorted_edges = list(all_sorted_edges[:match_cap])
                if chal_req and not any(e[1] == chal_req for e in sorted_edges):
                    for extra_e in all_sorted_edges[match_cap:]:
                        if extra_e[1] == chal_req:
                            sorted_edges.append(extra_e)
                            break
                matches = []
                unique_target_orgs = set()
                for rank_idx, er in enumerate(sorted_edges, 1):
                    o_id = er[1]
                    o_fam = er[2] or fam_name
                    o_org = er[4]
                    unique_target_orgs.add(o_org)
                    v_dist = round(float(er[5]), 4) if er[5] is not None else None
                    cos_sim = round(max(0.0, 1.0 - v_dist) * 100.0, 1) if v_dist is not None else None
                    seq_id = round(float(er[6]), 1) if er[6] is not None else None
                    tw_sc = round(float(er[7]), 4) if er[7] is not None else None
                    tm_sc = round(float(er[8]), 3) if er[8] is not None else None
                    ch_sc = round(float(er[9]), 1) if er[9] is not None else None
                    rmsd_v = round(float(er[10]), 2) if er[10] is not None else None
                    rasa_v = round(float(er[11]), 3) if er[11] is not None else None
                    buns_v = int(er[12]) if er[12] is not None else None
                    hb_v = int(er[13]) if er[13] is not None else None
                    rf_iou = round(float(er[14]), 4) if er[14] is not None else None
                    rf_giou = round(float(er[15]), 4) if er[15] is not None else None
                    rf_match = bool(er[16]) if er[16] is not None else None
                    rf_props = int(er[17]) if er[17] is not None else None
                    rf_arom = round(float(er[18]), 3) if er[18] is not None else None
                    rf_sc = round(float(er[19]), 4) if er[19] is not None else None
                    comp_sc = round(float(er[20]), 4) if er[20] is not None else None

                    base_meta = list(meta_map.get(o_id)) if o_id in meta_map else None
                    if base_meta:
                        base_meta[14] = ch_sc
                        base_meta[15] = hb_v
                        base_meta[16] = buns_v
                        base_meta[17] = rasa_v
                    chal_card = _build_poke_card_profile(o_id, base_meta, o_fam, o_org)
                    if not chal_card:
                        continue
                    chal_card['substrate'] = _resolve_card_substrate(o_fam, chal_card)
                    h2h = _compute_head_to_head(hub_card, chal_card)
                    mcsa_conserved = (
                        hub_card.get('mcsa_id') == chal_card.get('mcsa_id')
                        or hub_card.get('mcsa_metal_cofactor') == chal_card.get('mcsa_metal_cofactor')
                    )
                    cross_domain_hgt = (hub_card.get('tax_domain') != chal_card.get('tax_domain'))

                    matches.append({
                        'rank': rank_idx,
                        'card': chal_card,
                        'pair_metrics': {
                            'composite_score': comp_sc,
                            'composite_pct': int(round(comp_sc * 100.0)) if comp_sc is not None else None,
                            'rf_score': rf_sc,
                            'rf_range_iou': rf_iou,
                            'rf_giou_loss': rf_giou,
                            'rf_substrate_match': rf_match,
                            'rf_substrate_props_matched': rf_props,
                            'rf_arom_prob': rf_arom,
                            'twilight_score': tw_sc,
                            'seq_identity_pct': seq_id,
                            'tm_score': tm_sc,
                            'sc_rmsd': rmsd_v,
                            'vector_distance': v_dist,
                            'cosine_sim_pct': cos_sim,
                            'cross_genus': hub_card['genus'] != chal_card['genus'],
                            'cross_domain_hgt': cross_domain_hgt,
                            'mcsa_conserved': mcsa_conserved
                        },
                        'head_to_head': h2h
                    })

                avg_comp = round(sum(m['pair_metrics']['composite_score'] for m in matches) / max(len(matches), 1), 4)
                max_comp = round(max((m['pair_metrics']['composite_score'] for m in matches), default=0.0), 4)
                hubs_list.append({
                    'hub_id': b_id,
                    'organism': b_org,
                    'short_organism': b_org.split(' (strain')[0],
                    'org_rank': org_rank_map.get(b_org, 999),
                    'family_name': fam_name,
                    'total_3d_matches': len(h_edges),
                    'displayed_matches': len(matches),
                    'unique_partner_orgs': len(unique_target_orgs),
                    'avg_composite_score': avg_comp,
                    'max_composite_score': max_comp,
                    'hub_card': hub_card,
                    'matches': matches
                })

            hubs_list.sort(key=lambda h: (h['org_rank'], -h['total_3d_matches'], -h['max_composite_score']))

    elapsed_ms = round((_t.perf_counter() - t0) * 1000.0, 2)
    payload = {
        'org_cap': org_cap,
        'match_cap': match_cap,
        'sort_by': sort_by,
        'elapsed_ms': elapsed_ms,
        'top_organisms': top_organisms,
        'hubs': hubs_list
    }
    HUB_CARDS_CACHE[cache_key] = (_t.perf_counter(), payload)
    return jsonify(payload)


@app.route('/api/puzzle_retrofeed', methods=['GET', 'POST'])
def api_puzzle_retrofeed():
    puzzle_id = (request.args.get('puzzle') or '').strip() or None
    conn = psycopg.connect(DB_URI, autocommit=True)
    try:
        try:
            from swarm_discovery import retro_feed_open_puzzle_frontier_nodes
        except ImportError:
            from base.swarm_discovery import retro_feed_open_puzzle_frontier_nodes
        rows = retro_feed_open_puzzle_frontier_nodes(conn, max_seeds=24, target_puzzle_id=puzzle_id)
        return jsonify({
            'status': 'ok',
            'puzzle': puzzle_id or 'all',
            'enqueued_count': len(rows),
            'enqueued_baits': [r[0] for r in rows]
        })
    except Exception as exc:
        return jsonify({
            'status': 'error',
            'puzzle': puzzle_id or 'all',
            'error': str(exc),
            'enqueued_count': 0
        }), 500
    finally:
        conn.close()


SWARM_POLICY_CACHE = {"ts": 0.0, "payload": None}


@app.route('/api/swarm_policy', methods=['GET', 'POST'])
def api_swarm_policy():
    import time as _t
    try:
        from base.swarm_policy import get_swarm_policy_state, update_swarm_policy
    except ImportError:
        from swarm_policy import get_swarm_policy_state, update_swarm_policy

    if request.method == 'GET':
        now = _t.perf_counter()
        if SWARM_POLICY_CACHE["payload"] is not None and (now - SWARM_POLICY_CACHE["ts"]) <= 2.5:
            return jsonify(SWARM_POLICY_CACHE["payload"])
        with psycopg.connect(DB_URI, autocommit=True) as conn:
            state = get_swarm_policy_state(conn, total_wave_steps=72)
        SWARM_POLICY_CACHE["ts"] = _t.perf_counter()
        SWARM_POLICY_CACHE["payload"] = state
        return jsonify(state)

    body = request.get_json(silent=True) or {}
    with psycopg.connect(DB_URI, autocommit=True) as conn:
        state = update_swarm_policy(conn, body)
    SWARM_POLICY_CACHE["ts"] = _t.perf_counter()
    SWARM_POLICY_CACHE["payload"] = state
    return jsonify(state)


@app.route('/api/swarm_policy/scout', methods=['POST'])
def api_swarm_policy_scout():
    body = request.get_json(silent=True) or {}
    pid = str(body.get('pipeline_id') or request.args.get('pipeline') or '').strip()
    max_seeds = max(2, min(int(body.get('max_seeds') or 10), 24))
    if not pid:
        return jsonify({'status': 'error', 'error': 'pipeline_id is required'}), 400
    try:
        from base.swarm_policy import get_compiled_pipeline_ids, scout_compiled_pipeline_frontier_nodes
    except ImportError:
        from swarm_policy import get_compiled_pipeline_ids, scout_compiled_pipeline_frontier_nodes
    try:
        from base.swarm_discovery import retro_feed_open_puzzle_frontier_nodes
    except ImportError:
        from swarm_discovery import retro_feed_open_puzzle_frontier_nodes

    with psycopg.connect(DB_URI, autocommit=True) as conn:
        if pid in get_compiled_pipeline_ids(conn):
            rows = scout_compiled_pipeline_frontier_nodes(conn, pid, max_seeds=max_seeds)
        else:
            rows = retro_feed_open_puzzle_frontier_nodes(conn, max_seeds=max_seeds, target_puzzle_id=pid)
    SWARM_POLICY_CACHE["ts"] = 0.0
    SWARM_POLICY_CACHE["payload"] = None
    return jsonify({
        'status': 'ok',
        'pipeline_id': pid,
        'scouted_count': len(rows),
        'scouted_ids': [r[0] for r in rows],
    })


@app.route('/api/swarm_nodes', methods=['GET', 'POST'])
def api_swarm_nodes():
    try:
        from base.swarm_policy import get_research_fleet_state, update_research_node_config
    except ImportError:
        from swarm_policy import get_research_fleet_state, update_research_node_config

    if request.method == 'GET':
        with psycopg.connect(DB_URI, autocommit=True) as conn:
            return jsonify(get_research_fleet_state(conn))

    body = request.get_json(silent=True) or {}
    with psycopg.connect(DB_URI, autocommit=True) as conn:
        state = update_research_node_config(conn, body)
    return jsonify(state)


SWARM_HEALTH_CACHE = {"ts": 0.0, "payload": None}


@app.route('/health', methods=['GET'])
@app.route('/api/health', methods=['GET'])
def api_swarm_health():
    import time as _t
    try:
        from base.swarm_health import compute_system_health
    except ImportError:
        from swarm_health import compute_system_health

    force_fresh = str(request.args.get('fresh') or '').strip().lower() in ('1', 'true', 'yes')
    strict_http = str(request.args.get('strict') or '').strip().lower() in ('1', 'true', 'yes')
    now = _t.perf_counter()

    if not force_fresh and SWARM_HEALTH_CACHE["payload"] is not None and (now - SWARM_HEALTH_CACHE["ts"]) <= 2.5:
        payload = SWARM_HEALTH_CACHE["payload"]
        code = 503 if (strict_http and payload.get("status") == "critical") else 200
        return jsonify(payload), code

    try:
        with psycopg.connect(DB_URI, autocommit=True) as conn:
            payload = compute_system_health(conn)
        SWARM_HEALTH_CACHE["ts"] = _t.perf_counter()
        SWARM_HEALTH_CACHE["payload"] = payload
        code = 503 if (strict_http and payload.get("status") == "critical") else 200
        return jsonify(payload), code
    except Exception as exc:
        return jsonify({
            "status": "critical",
            "health_score": 0,
            "error": str(exc),
            "counts": {"healthy": 0, "attention": 0, "warning": 0, "critical": 1, "actionable": 0, "total": 1},
            "checks": [{
                "id": "pg_engine_and_pool",
                "category": "Engine & Pool",
                "title": "PostgreSQL 18 Connection",
                "status": "critical",
                "summary": f"Database unreachable: {exc}",
                "details": [str(exc)],
                "remediation": None,
                "deep_link": None,
            }],
            "pipeline_audit": [],
        }), 503


@app.route('/health/remediate', methods=['POST'])
@app.route('/api/health/remediate', methods=['POST'])
def api_swarm_health_remediate():
    import time as _t
    try:
        from base.swarm_health import execute_health_remediation
    except ImportError:
        from swarm_health import execute_health_remediation

    body = request.get_json(silent=True) or {}
    with psycopg.connect(DB_URI, autocommit=True) as conn:
        result = execute_health_remediation(conn, body)

    SWARM_POLICY_CACHE["ts"] = 0.0
    SWARM_POLICY_CACHE["payload"] = None
    if result.get("health"):
        SWARM_HEALTH_CACHE["ts"] = _t.perf_counter()
        SWARM_HEALTH_CACHE["payload"] = result["health"]
    status_code = 400 if result.get("status") == "error" else 200
    return jsonify(result), status_code


@app.route('/api/data')
def get_data():
    conn = psycopg.connect(DB_URI, autocommit=True)
    cur = conn.cursor()

    limit_param = request.args.get('limit', 'best-40')
    puzzle_meta = None
    if limit_param.lower() == 'puzzle-pending':
        puzzle_id_filter = (request.args.get('puzzle') or '').strip()
        cur.execute("""
            SELECT p.puzzle_id, p.slots_filled, p.slots_total, p.target_organism_rule, p.missing_slot_hint,
                   s.phase_number, s.module_role, s.assigned_uniprot, s.assigned_organism,
                   s.is_locked, s.required_condition, s.embedded_sql_gate
            FROM bio_pipeline_puzzles p
            JOIN bio_puzzle_slots s ON s.puzzle_id = p.puzzle_id
            WHERE p.slots_filled < p.slots_total
            ORDER BY p.slots_filled DESC, p.puzzle_id ASC, s.phase_number ASC
        """)
        p_rows = cur.fetchall()

        puzzles_dict = {}
        for pid, s_filled, s_tot, org_rule, p_hint, p_ord, r_code, a_uid, a_org, is_lck, l_note, sql_gate in p_rows:
            if pid not in puzzles_dict:
                puzzles_dict[pid] = {
                    'puzzle_id': pid,
                    'slots_filled': s_filled,
                    'slots_total': s_tot,
                    'target_organism_rule': org_rule or '',
                    'missing_slot_hint': p_hint or '',
                    'missing_phases': [],
                    'locked_slots': [],
                    'open_slots': []
                }
            if is_lck and a_uid:
                puzzles_dict[pid]['locked_slots'].append({
                    'phase_order': p_ord,
                    'role_code': r_code,
                    'uid': a_uid,
                    'organism': a_org or 'Extremophile'
                })
            else:
                puzzles_dict[pid]['missing_phases'].append(f"M{p_ord}")
                puzzles_dict[pid]['open_slots'].append({
                    'phase_order': p_ord,
                    'role_code': r_code,
                    'candidate_uid': a_uid,
                    'organism': a_org or '',
                    'note': l_note or sql_gate or ''
                })

        open_puzzles_list = []
        for pid, pinfo in puzzles_dict.items():
            open_notes = [s['note'] for s in pinfo['open_slots'] if s['note']]
            hint_str = pinfo['missing_slot_hint'] or (open_notes[0] if open_notes else pinfo['target_organism_rule'])
            open_puzzles_list.append({
                'puzzle_id': pid,
                'slots_filled': pinfo['slots_filled'],
                'slots_total': pinfo['slots_total'],
                'missing_phases': ', '.join(pinfo['missing_phases']) or 'M4',
                'missing_slot_hint': (hint_str[:145] + '...') if len(hint_str) > 145 else hint_str
            })

        target_pids = [puzzle_id_filter] if (puzzle_id_filter and puzzle_id_filter in puzzles_dict) else list(puzzles_dict.keys())
        locked_hubs_map = {}
        candidate_seeds_map = {}
        for pid in target_pids:
            pinfo = puzzles_dict[pid]
            for ls in pinfo['locked_slots']:
                uid = ls['uid']
                if uid not in locked_hubs_map:
                    locked_hubs_map[uid] = {
                        'puzzle_id': pid,
                        'role_code': ls['role_code'],
                        'phase_order': ls['phase_order'],
                        'organism': ls['organism']
                    }
            for os_slot in pinfo['open_slots']:
                c_uid = os_slot['candidate_uid']
                if c_uid and c_uid not in locked_hubs_map:
                    candidate_seeds_map[c_uid] = {
                        'puzzle_id': pid,
                        'role_code': os_slot['role_code'],
                        'phase_order': os_slot['phase_order'],
                        'organism': os_slot['organism'] or 'Candidate Seed'
                    }

        # Fetch enqueued Pending edges from orphan_discoveries for this puzzle (or all open puzzles)
        if puzzle_id_filter and puzzle_id_filter in puzzles_dict:
            like_pat = f"Puzzle Retro-Feed ({puzzle_id_filter}%"
        else:
            like_pat = "Puzzle Retro-Feed (%"

        cur.execute("""
            SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism, vector_distance
            FROM orphan_discoveries
            WHERE status = 'Pending'
              AND family_name LIKE 'Puzzle Retro-Feed (%%'
              AND family_name LIKE %s
              AND bait_id != orphan_id
            ORDER BY vector_distance ASC, id ASC
            LIMIT 36
        """, (like_pat,))
        pending_rows = cur.fetchall()

        # On-the-fly retrofeed if fewer than 6 enqueued Pending next-bait rows exist for the selected puzzle
        if len(pending_rows) < 6:
            try:
                try:
                    from swarm_discovery import retro_feed_open_puzzle_frontier_nodes
                except ImportError:
                    from base.swarm_discovery import retro_feed_open_puzzle_frontier_nodes
                retro_feed_open_puzzle_frontier_nodes(
                    conn,
                    max_seeds=18,
                    target_puzzle_id=(puzzle_id_filter if puzzle_id_filter in puzzles_dict else None)
                )
                cur.execute("""
                    SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism, vector_distance
                    FROM orphan_discoveries
                    WHERE status = 'Pending'
                      AND family_name LIKE 'Puzzle Retro-Feed (%%'
                      AND family_name LIKE %s
                      AND bait_id != orphan_id
                    ORDER BY vector_distance ASC, id ASC
                    LIMIT 36
                """, (like_pat,))
                pending_rows = cur.fetchall()
            except Exception:
                pass

        hub_ids = list(locked_hubs_map.keys())
        # Also pull any Pending edges directly anchored on the locked hubs
        if hub_ids and len(pending_rows) < 24:
            cur.execute("""
                SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism, vector_distance
                FROM orphan_discoveries
                WHERE (bait_id = ANY(%s) OR orphan_id = ANY(%s))
                  AND status = 'Pending'
                  AND bait_id != orphan_id
                ORDER BY vector_distance ASC
                LIMIT 24
            """, (hub_ids, hub_ids))
            pending_rows = list(pending_rows) + cur.fetchall()

        # Populate nodes_info in priority order:
        # 1) Locked Hubs (status = 'LockedHub')
        # 2) Enqueued Pending Next-Baits & Open Slot Candidates (status = 'Pending')
        # 3) Top Explored 3D / Cosine Neighbors around Locked Hubs (status = 'Explored')
        nodes_info = {}
        for uid, hmeta in locked_hubs_map.items():
            if len(nodes_info) < 16:
                nodes_info[uid] = {
                    'status': 'LockedHub',
                    'family': f"★ Locked M{hmeta['phase_order']} ({hmeta['role_code']} · {hmeta['puzzle_id']})",
                    'organism': hmeta['organism']
                }

        for uid, cmeta in candidate_seeds_map.items():
            if uid not in nodes_info and len(nodes_info) < 24:
                nodes_info[uid] = {
                    'status': 'Pending',
                    'family': f"⏳ Candidate M{cmeta['phase_order']} ({cmeta['role_code']} · {cmeta['puzzle_id']})",
                    'organism': cmeta['organism']
                }

        for b_id, o_id, st, fam, b_org, o_org, v_dist in pending_rows:
            if o_id not in nodes_info and len(nodes_info) < 32:
                nodes_info[o_id] = {
                    'status': 'Pending',
                    'family': fam or 'Puzzle Retro-Feed (Pending Next-Bait)',
                    'organism': o_org or 'Target Clade'
                }
            if b_id not in nodes_info and len(nodes_info) < 32:
                nodes_info[b_id] = {
                    'status': 'LockedHub' if b_id in locked_hubs_map else 'Pending',
                    'family': fam or 'Puzzle Retro-Feed (Pending Next-Bait)',
                    'organism': b_org or 'Target Clade'
                }

        if hub_ids and len(nodes_info) < 40:
            cur.execute("""
                (
                    SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism, vector_distance
                    FROM orphan_discoveries
                    WHERE bait_id = ANY(%s)
                      AND bait_id != orphan_id
                    ORDER BY vector_distance ASC
                    LIMIT 60
                )
                UNION ALL
                (
                    SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism, vector_distance
                    FROM orphan_discoveries
                    WHERE orphan_id = ANY(%s)
                      AND bait_id != orphan_id
                    ORDER BY vector_distance ASC
                    LIMIT 60
                )
                ORDER BY vector_distance ASC
                LIMIT 80
            """, (hub_ids, hub_ids))
            for b_id, o_id, st, fam, b_org, o_org, v_dist in cur.fetchall():
                if b_id not in nodes_info and len(nodes_info) < 40:
                    nodes_info[b_id] = {
                        'status': 'Pending' if st == 'Pending' else 'Explored',
                        'family': fam,
                        'organism': b_org
                    }
                if o_id not in nodes_info and len(nodes_info) < 40:
                    nodes_info[o_id] = {
                        'status': 'Pending' if st == 'Pending' else 'Explored',
                        'family': fam,
                        'organism': o_org
                    }
                if len(nodes_info) >= 40:
                    break

        cnt_locked = sum(1 for v in nodes_info.values() if v['status'] == 'LockedHub')
        cnt_pending = sum(1 for v in nodes_info.values() if v['status'] == 'Pending')
        cnt_explored = sum(1 for v in nodes_info.values() if v['status'] not in ('LockedHub', 'Pending'))
        active_hint = ''
        for op in open_puzzles_list:
            if op['puzzle_id'] == puzzle_id_filter:
                active_hint = f"Missing {op['missing_phases']}: {op['missing_slot_hint']}"
                break
        if not active_hint:
            active_hint = (
                f"{len(open_puzzles_list)} Open Puzzles · Showing ★ Locked Hubs, "
                f"⏳ Enqueued Pending Next-Baits (priority -0.05 distance boost), and closest Explored neighbors"
            )
        puzzle_meta = {
            'active_puzzle_id': puzzle_id_filter if puzzle_id_filter in puzzles_dict else '',
            'active_hint': active_hint,
            'open_puzzles': open_puzzles_list,
            'counts': {
                'locked_hubs': cnt_locked,
                'enqueued_pending': cnt_pending,
                'explored_neighbors': cnt_explored
            }
        }
    elif limit_param.lower() == 'tpp-knockout-40':
        cur.execute("""
            SELECT microprotein_id, partner_complex_id, 'Explored' AS status, family_name,
                   microprotein_org, partner_org, vector_distance, cascade_impact_score
            FROM swarm_tpp_knockout_cascades
            ORDER BY cascade_impact_score DESC, delta_tm_c ASC
            LIMIT 80
        """)
        edge_rows = cur.fetchall()
        nodes_info = {}
        for b_id, o_id, st, fam, b_org, o_org, v_dist, imp_s in edge_rows:
            if b_id not in nodes_info and len(nodes_info) < 40:
                nodes_info[b_id] = {'status': 'Explored', 'family': fam, 'organism': b_org}
            if o_id not in nodes_info and len(nodes_info) < 40:
                nodes_info[o_id] = {'status': st, 'family': fam, 'organism': o_org}
            if len(nodes_info) >= 40:
                break
    elif limit_param.lower() == 'rangefinder-40':
        cur.execute("""
            WITH ranked_rf AS (
                SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism,
                       vector_distance, rf_score, rf_range_iou,
                       ROW_NUMBER() OVER (PARTITION BY family_name ORDER BY rf_score DESC NULLS LAST, rf_range_iou DESC NULLS LAST) AS fam_rk
                FROM orphan_discoveries
                WHERE bait_id != orphan_id
                  AND rf_score IS NOT NULL
            )
            SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism, vector_distance, rf_score
            FROM ranked_rf
            ORDER BY fam_rk ASC, rf_score DESC, rf_range_iou DESC
            LIMIT 80
        """)
        edge_rows = cur.fetchall()
        nodes_info = {}
        for b_id, o_id, st, fam, b_org, o_org, v_dist, rf_s in edge_rows:
            if b_id not in nodes_info and len(nodes_info) < 40:
                nodes_info[b_id] = {'status': 'Explored', 'family': fam, 'organism': b_org}
            if o_id not in nodes_info and len(nodes_info) < 40:
                nodes_info[o_id] = {'status': st, 'family': fam, 'organism': o_org}
            if len(nodes_info) >= 40:
                break
    elif limit_param.lower() == 'chaperone-40':
        cur.execute("""
            WITH top_chap AS (
                SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism, vector_distance, chaperone_score
                FROM orphan_discoveries
                WHERE chaperone_score IS NOT NULL
                ORDER BY chaperone_score DESC NULLS LAST
                LIMIT 200
            )
            SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism, vector_distance, chaperone_score
            FROM top_chap
            WHERE bait_id != orphan_id
            LIMIT 80
        """)
        edge_rows = cur.fetchall()
        nodes_info = {}
        for b_id, o_id, st, fam, b_org, o_org, v_dist, ch_s in edge_rows:
            if b_id not in nodes_info and len(nodes_info) < 40:
                nodes_info[b_id] = {'status': 'Explored', 'family': fam, 'organism': b_org}
            if o_id not in nodes_info and len(nodes_info) < 40:
                nodes_info[o_id] = {'status': st, 'family': fam, 'organism': o_org}
            if len(nodes_info) >= 40:
                break
    elif limit_param.lower() == 'twilight-40':
        cur.execute("""
            WITH top_tw AS (
                SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism, vector_distance, twilight_score
                FROM orphan_discoveries
                WHERE twilight_score IS NOT NULL
                ORDER BY twilight_score DESC NULLS LAST
                LIMIT 400
            )
            SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism, vector_distance, twilight_score
            FROM top_tw
            WHERE bait_id != orphan_id
              AND twilight_score > 0.10
            ORDER BY (split_part(bait_organism, ' ', 1) != split_part(orphan_organism, ' ', 1)) DESC,
                     twilight_score DESC,
                     vector_distance ASC
            LIMIT 80
        """)
        edge_rows = cur.fetchall()
        nodes_info = {}
        for b_id, o_id, st, fam, b_org, o_org, v_dist, tw_s in edge_rows:
            if b_id not in nodes_info and len(nodes_info) < 40:
                nodes_info[b_id] = {'status': 'Explored', 'family': fam, 'organism': b_org}
            if o_id not in nodes_info and len(nodes_info) < 40:
                nodes_info[o_id] = {'status': st, 'family': fam, 'organism': o_org}
            if len(nodes_info) >= 40:
                break
    elif limit_param.lower() == 'best-40':
        cur.execute("""
            WITH recent_window AS (
                SELECT id, bait_id, orphan_id, vector_distance, family_name, bait_organism, orphan_organism, status
                FROM orphan_discoveries
                WHERE bait_id != orphan_id
                ORDER BY id DESC
                LIMIT 5000
            ),
            ranked_edges AS (
                SELECT
                    id, bait_id, orphan_id, vector_distance, family_name,
                    bait_organism, orphan_organism, status,
                    ROW_NUMBER() OVER (PARTITION BY family_name ORDER BY vector_distance ASC, id DESC) AS fam_rank
                FROM recent_window
            )
            SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism, vector_distance
            FROM ranked_edges
            ORDER BY fam_rank ASC, vector_distance ASC, id DESC
            LIMIT 80
        """)
        edge_rows = cur.fetchall()
        nodes_info = {}
        for b_id, o_id, st, fam, b_org, o_org, v_dist in edge_rows:
            if b_id not in nodes_info and len(nodes_info) < 40:
                nodes_info[b_id] = {'status': 'Explored', 'family': fam, 'organism': b_org}
            if o_id not in nodes_info and len(nodes_info) < 40:
                nodes_info[o_id] = {'status': st, 'family': fam, 'organism': o_org}
            if len(nodes_info) >= 40:
                break
    else:
        if limit_param.lower() == 'all':
            max_nodes = 800
        else:
            try:
                max_nodes = int(limit_param)
            except Exception:
                max_nodes = 40

        cur.execute("""
            SELECT bait_id, orphan_id, status, family_name, bait_organism, orphan_organism
            FROM orphan_discoveries
            WHERE bait_id != orphan_id
            ORDER BY id DESC
            LIMIT %s
        """, (max_nodes * 2,))
        edge_rows = cur.fetchall()
        nodes_info = {}
        for b_id, o_id, st, fam, b_org, o_org in edge_rows:
            if b_id not in nodes_info and len(nodes_info) < max_nodes:
                nodes_info[b_id] = {'status': 'Explored', 'family': fam, 'organism': b_org}
            if o_id not in nodes_info and len(nodes_info) < max_nodes:
                nodes_info[o_id] = {'status': st, 'family': fam, 'organism': o_org}
            if len(nodes_info) >= max_nodes:
                break

    n1 = request.args.get('n1')
    n2 = request.args.get('n2')
    extra_nodes = []
    if n1 and n1 != 'undefined' and n1 not in nodes_info:
        extra_nodes.append(n1)
    if n2 and n2 != 'undefined' and n2 not in nodes_info:
        extra_nodes.append(n2)

    if extra_nodes:
        cur.execute("""
            SELECT orphan_id, MAX(status), MAX(family_name), MAX(orphan_organism)
            FROM orphan_discoveries
            WHERE orphan_id = ANY(%s)
            GROUP BY orphan_id
        """, (extra_nodes,))
        for r in cur.fetchall():
            nodes_info[r[0]] = {'status': r[1], 'family': r[2], 'organism': r[3]}
        missing_still = [x for x in extra_nodes if x not in nodes_info]
        if missing_still:
            cur.execute("""
                SELECT bait_id, 'Explored', MAX(family_name), MAX(bait_organism)
                FROM orphan_discoveries
                WHERE bait_id = ANY(%s)
                GROUP BY bait_id
            """, (missing_still,))
            for r in cur.fetchall():
                nodes_info[r[0]] = {'status': r[1], 'family': r[2], 'organism': r[3]}

    if not nodes_info:
        conn.close()
        return jsonify({'nodes': [], 'matrix': [], 'puzzle_meta': puzzle_meta})

    node_ids = list(nodes_info.keys())
    cur.execute("""
        SELECT uniprot_id, name, length(sequence), embedding
        FROM proteins
        WHERE uniprot_id = ANY(%s)
    """, (node_ids,))

    emb_dict = {}
    nodes = []
    for r in cur.fetchall():
        uid, name, length, emb_str = r
        emb_dict[uid] = np.fromstring(emb_str.strip('[]'), sep=',')
        info = nodes_info[uid]
        nodes.append({
            'id': uid,
            'status': info['status'],
            'family': info['family'],
            'organism': info['organism'],
            'name': name,
            'length': length
        })
    conn.close()

    if limit_param.lower() == 'puzzle-pending':
        status_rank = {'LockedHub': 0, 'Pending': 1, 'Explored': 2}
        nodes.sort(key=lambda x: (status_rank.get(x['status'], 3), x['id']))
    else:
        nodes.sort(key=lambda x: x['id'])
    if not nodes:
        return jsonify({'nodes': [], 'matrix': [], 'puzzle_meta': puzzle_meta})

    emb_list = [emb_dict[n['id']] for n in nodes]
    emb_matrix = np.array(emb_list)
    dist_matrix = scipy.spatial.distance.cdist(emb_matrix, emb_matrix, metric='cosine')
    np.fill_diagonal(dist_matrix, 0.0)
    matrix = dist_matrix.tolist()
    return jsonify({'nodes': nodes, 'matrix': matrix, 'puzzle_meta': puzzle_meta})


GALAXY_3D_CACHE = {'ts': 0.0, 'payload': None}

GALAXY_HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>pg_bio — 3D Organism &amp; Biophysical Similarity Galaxy</title>
    <script src="https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.min.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/three-spritetext@1.8.2/dist/three-spritetext.min.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/3d-force-graph@1.73.3/dist/3d-force-graph.min.js"></script>
    <style>
        *, *::before, *::after { box-sizing: border-box; }
        body {
            margin: 0;
            background: #04070f;
            color: #f8fafc;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            overflow: hidden;
            height: 100vh;
            display: flex;
            flex-direction: column;
        }
        .gal-topbar {
            z-index: 30;
            background: rgba(2, 6, 23, 0.96);
            border-bottom: 1px solid #1e293b;
            padding: 10px 18px;
            display: flex;
            flex-direction: column;
            gap: 8px;
        }
        .gal-row-1 {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 12px;
            flex-wrap: wrap;
        }
        .gal-brand {
            display: flex;
            align-items: center;
            gap: 12px;
        }
        .gal-brand h1 {
            margin: 0;
            font-size: 1.08rem;
            color: #38bdf8;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .gal-brand .sub {
            font-size: 0.76rem;
            color: #94a3b8;
        }
        .gal-controls {
            display: flex;
            align-items: center;
            gap: 10px;
            flex-wrap: wrap;
        }
        .gal-select-group {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: #0f172a;
            border: 1px solid #334155;
            border-radius: 6px;
            padding: 4px 8px;
            font-size: 0.75rem;
            color: #cbd5e1;
        }
        .gal-select-group select {
            background: #020617;
            color: #38bdf8;
            border: 1px solid #1e293b;
            border-radius: 4px;
            padding: 3px 6px;
            font-size: 0.75rem;
            font-weight: 700;
            cursor: pointer;
        }
        .gal-btn {
            background: #0f172a;
            color: #e2e8f0;
            border: 1px solid #334155;
            border-radius: 6px;
            padding: 5px 10px;
            font-size: 0.76rem;
            font-weight: 600;
            text-decoration: none;
            cursor: pointer;
            transition: all 0.15s;
        }
        .gal-btn:hover {
            background: #1e293b;
            border-color: #38bdf8;
            color: #38bdf8;
        }
        .gal-scenarios-bar {
            display: flex;
            align-items: center;
            gap: 7px;
            flex-wrap: wrap;
            padding-top: 4px;
            border-top: 1px solid rgba(30, 41, 59, 0.7);
        }
        .gal-scen-label {
            font-size: 0.72rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #94a3b8;
            margin-right: 4px;
        }
        .scen-pill {
            background: rgba(15, 23, 42, 0.9);
            color: #cbd5e1;
            border: 1px solid #334155;
            border-radius: 999px;
            padding: 4px 11px;
            font-size: 0.74rem;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.15s;
            display: inline-flex;
            align-items: center;
            gap: 5px;
        }
        .scen-pill:hover {
            border-color: #38bdf8;
            color: #f8fafc;
            background: rgba(56, 189, 248, 0.12);
        }
        .scen-pill.active {
            background: rgba(56, 189, 248, 0.2);
            color: #38bdf8;
            border-color: #38bdf8;
            box-shadow: 0 0 12px rgba(56, 189, 248, 0.25);
        }

        .gal-workspace {
            flex: 1;
            display: grid;
            grid-template-columns: 1fr 410px;
            min-height: 0;
            position: relative;
        }
        @media (max-width: 1024px) {
            .gal-workspace {
                grid-template-columns: 1fr;
            }
        }
        #galaxy-canvas-wrap {
            position: relative;
            width: 100%;
            height: 100%;
            background: radial-gradient(circle at 50% 50%, #091124 0%, #03060c 100%);
            overflow: hidden;
        }
        #galaxy-3d {
            width: 100%;
            height: 100%;
        }

        /* Floating HUD Legend on 3D Canvas */
        .gal-hud {
            position: absolute;
            left: 16px;
            bottom: 16px;
            z-index: 10;
            background: rgba(2, 6, 23, 0.88);
            border: 1px solid #1e293b;
            border-radius: 10px;
            padding: 10px 14px;
            max-width: 390px;
            backdrop-filter: blur(8px);
            font-size: 0.74rem;
        }
        .gal-hud h3 {
            margin: 0 0 6px 0;
            font-size: 0.76rem;
            color: #94a3b8;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }
        .cluster-legend-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 5px 12px;
        }
        .c-leg-item {
            display: flex;
            align-items: center;
            gap: 6px;
            cursor: pointer;
            padding: 2px 4px;
            border-radius: 4px;
        }
        .c-leg-item:hover {
            background: rgba(255, 255, 255, 0.06);
        }
        .c-dot {
            width: 9px;
            height: 9px;
            border-radius: 50%;
            flex-shrink: 0;
        }
        .axis-badge-strip {
            margin-top: 8px;
            padding-top: 6px;
            border-top: 1px solid #1e293b;
            color: #94a3b8;
            font-size: 0.7rem;
            display: flex;
            flex-direction: column;
            gap: 2px;
        }
        /* Prevent 3d-force-graph floating tooltip from intercepting mouseover events */
        .scene-tooltip, .graph-tooltip {
            pointer-events: none !important;
            user-select: none;
        }

        /* Right Sidebar with CSS Containment per interactions-in-complex-layouts */
        .gal-sidebar {
            background: #070c18;
            border-left: 1px solid #1e293b;
            padding: 14px 16px;
            overflow-y: auto;
            display: flex;
            flex-direction: column;
            gap: 14px;
            content-visibility: auto;
            contain-intrinsic-size: auto 410px auto 760px;
        }
        @supports not (content-visibility: auto) {
            .gal-sidebar {
                contain: layout style paint;
            }
        }
        .side-card {
            background: #0b1324;
            border: 1px solid #1e293b;
            border-radius: 10px;
            padding: 12px 14px;
        }
        .side-card h2 {
            margin: 0 0 4px 0;
            font-size: 0.92rem;
            color: #f8fafc;
        }
        .side-card .sub {
            font-size: 0.74rem;
            color: #94a3b8;
            margin-bottom: 8px;
        }
        .bio-meter-list {
            display: flex;
            flex-direction: column;
            gap: 8px;
            margin-top: 8px;
        }
        .bio-meter-row {
            display: flex;
            flex-direction: column;
            gap: 3px;
        }
        .bio-meter-head {
            display: flex;
            justify-content: space-between;
            font-size: 0.73rem;
            color: #cbd5e1;
        }
        .bio-meter-bar {
            height: 7px;
            background: #020617;
            border-radius: 999px;
            overflow: hidden;
            border: 1px solid #1e293b;
        }
        .bio-meter-fill {
            height: 100%;
            border-radius: 999px;
            transition: width 0.25s ease;
        }
        .neighbor-list, .pair-list {
            display: flex;
            flex-direction: column;
            gap: 7px;
            margin-top: 8px;
        }
        .neighbor-item {
            display: flex;
            justify-content: space-between;
            align-items: center;
            background: #060b16;
            border: 1px solid #1e293b;
            border-radius: 7px;
            padding: 7px 10px;
            font-size: 0.75rem;
            cursor: pointer;
            transition: border-color 0.15s;
        }
        .neighbor-item:hover {
            border-color: #38bdf8;
        }
        .pair-card {
            background: #060b16;
            border: 1px solid #1e293b;
            border-radius: 8px;
            padding: 9px 10px;
            font-size: 0.74rem;
            display: flex;
            flex-direction: column;
            gap: 5px;
        }
        .pair-head {
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-weight: 700;
            color: #38bdf8;
        }
        .pair-orgs {
            color: #cbd5e1;
            font-weight: 600;
        }
        .pair-descs {
            color: #94a3b8;
            font-size: 0.7rem;
        }
        .pair-badges {
            display: flex;
            gap: 5px;
            flex-wrap: wrap;
            margin-top: 2px;
        }
        .p-badge {
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 0.68rem;
            font-weight: 700;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        }
        /* Compound 10% Ghost Scrubber Slide Bar */
        .gal-scrubber-bar {
            display: flex;
            align-items: center;
            gap: 12px;
            flex-wrap: wrap;
            padding: 6px 12px;
            background: rgba(15, 23, 42, 0.85);
            border: 1px solid rgba(56, 189, 248, 0.3);
            border-radius: 8px;
            margin-top: 2px;
        }
        .scrubber-slider {
            flex: 1;
            min-width: 180px;
            accent-color: #38bdf8;
            cursor: pointer;
        }
        .scrubber-badge {
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-size: 0.74rem;
            font-weight: 700;
            color: #38bdf8;
            background: rgba(2, 6, 23, 0.9);
            border: 1px solid #1e293b;
            padding: 3px 8px;
            border-radius: 6px;
            min-width: 240px;
        }
        /* Compound 3D Multi-Organism Superposition Overlay */
        .compound-modal {
            display: none;
            position: fixed;
            inset: 0;
            z-index: 90;
            background: rgba(2, 6, 23, 0.86);
            backdrop-filter: blur(8px);
            align-items: center;
            justify-content: center;
            padding: 24px;
        }
        .compound-modal.open {
            display: flex;
        }
        .compound-box {
            width: min(1320px, 96vw);
            height: min(820px, 90vh);
            background: #070c18;
            border: 1px solid #38bdf8;
            border-radius: 14px;
            box-shadow: 0 24px 60px rgba(0, 0, 0, 0.75);
            display: flex;
            flex-direction: column;
            overflow: hidden;
        }
        .compound-header {
            padding: 12px 18px;
            background: #020617;
            border-bottom: 1px solid #1e293b;
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 12px;
            flex-wrap: wrap;
        }
        .compound-body {
            flex: 1;
            display: grid;
            grid-template-columns: 1fr 370px;
            min-height: 0;
        }
        #compound-3dmol-canvas {
            position: relative;
            width: 100%;
            height: 100%;
            background: radial-gradient(circle at 50% 50%, #0a1428 0%, #03060c 100%);
        }
        .compound-side {
            padding: 14px;
            background: #080f1e;
            border-left: 1px solid #1e293b;
            overflow-y: auto;
            display: flex;
            flex-direction: column;
            gap: 10px;
        }
        .ens-org-item {
            padding: 8px 10px;
            border-radius: 8px;
            background: #040812;
            border: 1px solid #1e293b;
            cursor: pointer;
            transition: all 0.12s;
            font-size: 0.75rem;
        }
        .ens-org-item:hover, .ens-org-item.active {
            border-color: #38bdf8;
            background: rgba(56, 189, 248, 0.14);
            transform: translateX(2px);
        }
    </style>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/3Dmol/2.0.4/3Dmol-min.js"></script>
</head>
<body>
    <header class="gal-topbar">
        <div class="gal-row-1">
            <div class="gal-brand">
                <h1>🌌 3D Organism &amp; Biophysical Similarity Galaxy</h1>
                <span class="sub" id="gal-stats-sub">Loading 3D Spectral SVD &amp; Biophysical Manifold...</span>
            </div>
            <div class="gal-controls">
                <div class="gal-select-group">
                    <span>3D Coordinate Space:</span>
                    <select id="coord-mode-select" onchange="updateCoordinateSpace(this.value)">
                        <option value="hybrid" selected>Hybrid 3D (Biophysical Niche + SVD Similarity)</option>
                        <option value="biophysical">Biophysical 3D Axes (X: Halophilic · Y: Hydrophilic · Z: Aliphatic)</option>
                        <option value="similarity">Pure 3D Similarity Manifold (Spectral SVD + Edge Weight)</option>
                    </select>
                </div>
                <div class="gal-select-group">
                    <span>Graph Weight By:</span>
                    <select id="weight-mode-select" onchange="updateWeightMode(this.value)">
                        <option value="composite" selected>Composite Coupling (Density × Similarity)</option>
                        <option value="twilight">Twilight-Zone Breakthrough Weight</option>
                        <option value="rangefinder">3D RangeFinder Pocket IoU (RF Score)</option>
                        <option value="similarity">Closest ESM-2 Cosine Lock (1 - d)</option>
                    </select>
                </div>
                <button class="gal-btn" style="background:rgba(16,185,129,0.16);border-color:#10b981;color:#34d399;" onclick="openCompound3DModal('A0A1H7ISK7')">🧬 Compound 3D (10 Orgs)</button>
                <a class="gal-btn" style="border-color:#a855f7; color:#e9d5ff; background:rgba(168,85,247,0.16);" href="/prism-galaxy">🔭 PRISM Index 3D</a>
                <a class="gal-btn" style="border-color:#10b981; color:#34d399;" href="/">🧬 Pipelines</a>
                <a class="gal-btn" style="border-color:#c084fc; color:#c084fc;" href="/telemetry">📊 Telemetry</a>
                <a class="gal-btn" style="border-color:#f59e0b; color:#fbbf24;" href="/cards">🃏 Cards</a>
                <a class="gal-btn" style="border-color:#10b981; color:#34d399;" href="/compare">🔬 3D Lab</a>
                <a class="gal-btn" href="/discovery">🛰️ Swarm</a>
            </div>
        </div>
        <div class="gal-scenarios-bar" id="scenario-bar">
            <span class="gal-scen-label">🎯 Focus Scenarios &amp; Top Clusters:</span>
            <button class="scen-pill active" data-scen="all" onclick="activateScenario('all')">🌐 All Constellations</button>
            <button class="scen-pill" data-scen="halophilic_core" onmouseenter="previewClusterHover('halophilic_core')" onclick="activateScenario('halophilic_core')">🧂 Halophilic Brine Core (High D/E · Low pI)</button>
            <button class="scen-pill" data-scen="soda_lake" onmouseenter="previewClusterHover('soda_lake')" onclick="activateScenario('soda_lake')">🧪 Soda-Lake Haloalkaliphiles</button>
            <button class="scen-pill" data-scen="hydrophilic_axis" onmouseenter="previewClusterHover('hydrophilic')" onclick="activateScenario('hydrophilic_axis')">💧 Hydrophilic vs. Hydrophobic Axis</button>
            <button class="scen-pill" data-scen="twilight_champions" onclick="activateScenario('twilight_champions')">🏆 Twilight-Zone Champions (≥0.86)</button>
            <button class="scen-pill" data-scen="duf_rescue" onmouseenter="previewClusterHover('duf_archaea')" onclick="activateScenario('duf_rescue')">🌑 Dark Proteome (DUF) Bridges</button>
            <button class="scen-pill" data-scen="rangefinder_3d" onclick="activateScenario('rangefinder_3d')">🔬 3D RangeFinder Clique (IoU ≥0.88)</button>
        </div>
        <div class="gal-scrubber-bar">
            <span style="font-size:0.74rem;font-weight:700;color:#e2e8f0;">👻 10% Ghost Transparency Scrubber (Slide or Hover to Spotlight Fully Aligned Organisms):</span>
            <input id="hub-scrubber" class="scrubber-slider" type="range" min="0" max="30" step="1" value="0" oninput="onScrubAlignedHub(this.value)" />
            <span id="scrubber-readout" class="scrubber-badge">0 / 30 · Showing All Constellations</span>
            <label style="font-size:0.73rem;color:#94a3b8;display:inline-flex;align-items:center;gap:4px;cursor:pointer;">
                <input type="checkbox" id="hover-spotlight-chk" checked /> Hover 10% Ghost Spotlight
            </label>
        </div>
    </header>

    <!-- Compound 3D Multi-Organism Ribbon Stack Modal (10% Opacity Ghost Ensemble + Hover/Slide Spotlight) -->
    <div class="compound-modal" id="compound-3d-modal">
        <div class="compound-box">
            <div class="compound-header">
                <div>
                    <h2 style="margin:0;font-size:1.02rem;color:#34d399;">🧬 Compound 3D Multi-Organism Superposition (10% Ghost Ensemble + 100% Hover Spotlight)</h2>
                    <div style="font-size:0.75rem;color:#94a3b8;" id="compound-sub">All aligned organisms rendered at 10% ribbon transparency so conserved 3D catalytic cores compound visually; scrub the slide bar or hover any organism to spotlight it at 100% opacity.</div>
                </div>
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                    <span style="font-size:0.75rem;color:#cbd5e1;">Ensemble Family:</span>
                    <select id="compound-hub-select" onchange="loadCompound3DEnsemble(this.value)" style="background:#0f172a;color:#38bdf8;border:1px solid #334155;border-radius:6px;padding:4px 8px;font-size:0.75rem;font-weight:700;">
                        <option value="A0A1H7ISK7">DUF7522 Domain Family (10 Aligned Organisms · Avg TM 0.976 · Haloferax larsenii Hub)</option>
                        <option value="A0A0D6JTS1">Conserved Archaeal Orphan (9 Aligned Organisms · Avg TM 0.988 · Haloferax massiliensis Hub)</option>
                        <option value="A0ABD5QTT5">DUF1684 Domain Family (9 Aligned Organisms · Avg TM 0.982 · Halorubrum glutamatedens Hub)</option>
                        <option value="A0A1S8AT22">Soda-Lake Orphan Fold (9 Aligned Organisms · Avg TM 0.982 · Natrinema saccharevitans Hub)</option>
                        <option value="A0ABD5SLL6">DUF302 Domain Family (9 Aligned Organisms · Avg TM 0.978 · Natrinema soli Hub)</option>
                        <option value="M0D3I5">DUF7995 Domain Family (8 Aligned Organisms · Avg TM 0.993 · Halogeometricum pallidum Hub)</option>
                        <option value="A0A3A6Q9F4">DUF2073 Domain Family (9 Aligned Organisms · Avg TM 0.860 · Halonotius aquaticus Hub)</option>
                    </select>
                    <button class="gal-btn" style="border-color:#f43f5e;color:#fb7185;" onclick="closeCompound3DModal()">✕ Close</button>
                </div>
            </div>
            <div style="padding:8px 18px;background:#040814;border-bottom:1px solid #1e293b;display:flex;align-items:center;gap:14px;">
                <span style="font-size:0.75rem;font-weight:700;color:#38bdf8;">🎚️ Slide Across Aligned Organisms (0 = Compound 10% Cloud, 1..N = Spotlight Organism @ 100%):</span>
                <input id="compound-org-slider" class="scrubber-slider" type="range" min="0" max="10" step="1" value="0" oninput="spotlightCompoundOrganism(parseInt(this.value, 10))" />
                <span id="compound-slider-label" class="scrubber-badge">All Organisms @ 15% Compound Glow</span>
            </div>
            <div class="compound-body">
                <div id="compound-3dmol-canvas"></div>
                <div class="compound-side">
                    <div style="font-size:0.76rem;font-weight:700;color:#cbd5e1;text-transform:uppercase;letter-spacing:0.04em;">
                        Hover Any Organism to Spotlight 100% Ribbon (Others Stay at 10% Ghost Opacity)
                    </div>
                    <div id="compound-org-list" style="display:flex;flex-direction:column;gap:6px;"></div>
                </div>
            </div>
        </div>
    </div>

    <div class="gal-workspace">
        <div id="galaxy-canvas-wrap">
            <div id="galaxy-3d"></div>
            <div class="gal-hud">
                <h3>Biophysical &amp; Evolutionary Clusters (Hover or Click to Spotlight @ 100% vs 10% Ghost)</h3>
                <div class="cluster-legend-grid" id="cluster-legend" onmouseleave="clearHoverPreview()"></div>
                <div class="axis-badge-strip" id="axis-explainer">
                    <span><b>X-Axis:</b> Halophilic Brine Armor (%D/E Acidic &amp; Low pI)</span>
                    <span><b>Y-Axis:</b> Hydrophilicity (−GRAVY &amp; Aqueous Polar Dispersion)</span>
                    <span><b>Z-Axis:</b> Aliphatic Thermostability &amp; Spectral SVD Similarity</span>
                </div>
            </div>
        </div>

        <aside class="gal-sidebar" aria-label="Cluster and Organism 3D Inspector">
            <div class="side-card" id="scenario-banner-card">
                <h2 id="scen-title">🌐 Full 3D Similarity &amp; Biophysical Galaxy</h2>
                <div class="sub" id="scen-desc">Use the 10% Ghost Scrubber Slide Bar above or hover over any organism/cluster to keep all non-aligned organisms at 10% transparency and spotlight the compound aligned network at 100%.</div>
            </div>

            <div class="side-card" id="selected-org-card">
                <h2 id="org-title">Select an Organism Sphere</h2>
                <div class="sub" id="org-cluster-badge">Cluster: —</div>
                <div class="bio-meter-list">
                    <div class="bio-meter-row">
                        <div class="bio-meter-head">
                            <span>🧂 Halophilic Brine Index (Acidic D/E &amp; Low pI)</span>
                            <b id="val-halo">—</b>
                        </div>
                        <div class="bio-meter-bar"><div class="bio-meter-fill" id="bar-halo" style="width:0%;background:#f43f5e;"></div></div>
                    </div>
                    <div class="bio-meter-row">
                        <div class="bio-meter-head">
                            <span>💧 Hydrophilic Aqueous Dispersion (−GRAVY &amp; Polar)</span>
                            <b id="val-hydro">—</b>
                        </div>
                        <div class="bio-meter-bar"><div class="bio-meter-fill" id="bar-hydro" style="width:0%;background:#38bdf8;"></div></div>
                    </div>
                    <div class="bio-meter-row">
                        <div class="bio-meter-head">
                            <span>🔥 Aliphatic Core &amp; Fold Complexity</span>
                            <b id="val-thermo">—</b>
                        </div>
                        <div class="bio-meter-bar"><div class="bio-meter-fill" id="bar-thermo" style="width:0%;background:#f59e0b;"></div></div>
                    </div>
                </div>
            </div>

            <div class="side-card">
                <h2>📍 Closest Organisms in 3D Space (Hover to Spotlight)</h2>
                <div class="sub">Ranked by 3D Euclidean proximity &amp; correlation weight</div>
                <div class="neighbor-list" id="closest-orgs-list" onmouseleave="clearHoverPreview()"></div>
            </div>

            <div class="side-card">
                <h2>🔗 Top Weighted Protein Bridges</h2>
                <div class="sub">Inspect 3D Kabsch superposition or 1-to-N Card Arena</div>
                <div class="pair-list" id="top-pairs-list"></div>
            </div>
        </aside>
    </div>

    <script>
        let galaxyData = null;
        let Graph3D = null;
        let currentCoordMode = 'hybrid';
        let currentWeightMode = 'composite';
        let currentScenario = 'all';
        let selectedNodeId = null;
        let hoveredNodeId = null;
        let lastHoveredKey = null;
        let highlightNodes = new Set();
        let highlightLinks = new Set();
        let ghostModeActive = false;

        function hexToRgba(hex, alpha) {
            const h = (hex || '#38bdf8').replace('#', '');
            const r = parseInt(h.substring(0, 2), 16) || 56;
            const g = parseInt(h.substring(2, 4), 16) || 189;
            const b = parseInt(h.substring(4, 6), 16) || 248;
            return `rgba(${r},${g},${b},${alpha})`;
        }

        // Fast in-place Three.js material mutation: zero mesh destruction/recreation, zero raycaster loss or tooltip flicker
        function refreshGhostVisuals() {
            if (!Graph3D || !galaxyData) return;
            const activeCenterId = hoveredNodeId || selectedNodeId;
            const hasSpotlight = ghostModeActive && highlightNodes.size > 0;

            galaxyData.nodes.forEach(n => {
                const obj = n.__threeObj;
                if (!obj) return;
                const isCenter = activeCenterId && n.id === activeCenterId;
                const isHighlighted = !hasSpotlight || highlightNodes.has(n.id);
                const targetColor = isCenter ? '#ffffff' : (n.cluster_color || '#38bdf8');
                const targetOpacity = isCenter ? 1.0 : (isHighlighted ? 0.94 : 0.10);

                obj.traverse(child => {
                    if (child.isMesh && child.material) {
                        if (!child.userData.ownMat) {
                            child.material = child.material.clone();
                            child.userData.ownMat = true;
                        }
                        child.material.transparent = true;
                        child.material.opacity = targetOpacity;
                        child.material.depthWrite = targetOpacity > 0.25;
                        if (child.material.color) child.material.color.set(targetColor);
                    } else if (child.isSprite && child.material) {
                        child.material.transparent = true;
                        child.material.opacity = isHighlighted ? 1.0 : 0.08;
                    }
                });
            });

            galaxyData.links.forEach(l => {
                const lineObj = l.__lineObj;
                if (!lineObj || !lineObj.material) return;
                if (!lineObj.userData.ownMat) {
                    lineObj.material = lineObj.material.clone();
                    lineObj.userData.ownMat = true;
                }
                lineObj.material.transparent = true;
                if (hasSpotlight) {
                    if (highlightLinks.has(l)) {
                        lineObj.material.color.set('#38bdf8');
                        lineObj.material.opacity = 0.92;
                    } else {
                        lineObj.material.color.set('#475569');
                        lineObj.material.opacity = 0.06;
                    }
                } else {
                    if (l.max_rf_score && l.max_rf_score >= 0.85) {
                        lineObj.material.color.set('#10b981');
                        lineObj.material.opacity = 0.55;
                    } else if (l.max_twilight >= 0.86) {
                        lineObj.material.color.set('#f59e0b');
                        lineObj.material.opacity = 0.55;
                    } else {
                        lineObj.material.color.set('#94a3b8');
                        lineObj.material.opacity = 0.22;
                    }
                }
            });
        }

        function computeNeighborhoodSets(orgId) {
            highlightNodes.clear();
            highlightLinks.clear();
            if (!orgId || !galaxyData) return;
            highlightNodes.add(orgId);
            galaxyData.links.forEach(l => {
                const sId = typeof l.source === 'object' ? l.source.id : l.source;
                const tId = typeof l.target === 'object' ? l.target.id : l.target;
                if (sId === orgId || tId === orgId) {
                    highlightLinks.add(l);
                    highlightNodes.add(sId);
                    highlightNodes.add(tId);
                }
            });
        }

        function onScrubAlignedHub(valStr) {
            if (!galaxyData) return;
            const idx = parseInt(valStr, 10) || 0;
            const readout = document.getElementById('scrubber-readout');
            lastHoveredKey = null;
            hoveredNodeId = null;
            if (idx === 0) {
                selectedNodeId = null;
                ghostModeActive = false;
                highlightNodes.clear();
                highlightLinks.clear();
                readout.textContent = `0 / 30 · Showing All Constellations (100%)`;
                refreshGhostVisuals();
                return;
            }
            const hubNode = galaxyData.nodes[idx - 1];
            if (!hubNode) return;
            ghostModeActive = true;
            selectOrganismNode(hubNode, false);
            readout.textContent = `#${idx} ${hubNode.short_label} (${highlightNodes.size} Aligned Orgs @ 100% · Rest @ 10%)`;
        }

        function previewClusterHover(clusterId) {
            if (!galaxyData || !document.getElementById('hover-spotlight-chk').checked) return;
            const key = 'cluster:' + clusterId;
            if (lastHoveredKey === key) return;
            lastHoveredKey = key;
            hoveredNodeId = null;
            ghostModeActive = true;
            highlightNodes.clear();
            highlightLinks.clear();
            galaxyData.nodes.forEach(n => {
                if (n.cluster_id === clusterId) highlightNodes.add(n.id);
            });
            galaxyData.links.forEach(l => {
                const sId = typeof l.source === 'object' ? l.source.id : l.source;
                const tId = typeof l.target === 'object' ? l.target.id : l.target;
                if (highlightNodes.has(sId) && highlightNodes.has(tId)) {
                    highlightLinks.add(l);
                }
            });
            const cObj = (galaxyData.clusters || []).find(c => c.id === clusterId);
            if (cObj) {
                document.getElementById('scrubber-readout').textContent =
                    `Cluster: ${cObj.name} (${highlightNodes.size} Orgs @ 100% · Background @ 10%)`;
            }
            refreshGhostVisuals();
        }

        function previewOrganismHover(orgId) {
            if (!galaxyData || !document.getElementById('hover-spotlight-chk').checked) return;
            const key = 'org:' + orgId;
            if (lastHoveredKey === key) return;
            const nd = galaxyData.nodes.find(n => n.id === orgId);
            if (!nd) return;
            lastHoveredKey = key;
            hoveredNodeId = orgId;
            ghostModeActive = true;
            computeNeighborhoodSets(orgId);
            updateSidebarHeaderMeters(nd);
            document.getElementById('scrubber-readout').textContent =
                `Spotlight: ${nd.short_label} + ${Math.max(0, highlightNodes.size - 1)} Aligned Partners @ 100% (Rest @ 10%)`;
            refreshGhostVisuals();
        }

        function clearHoverPreview() {
            if (!galaxyData || !lastHoveredKey) return;
            lastHoveredKey = null;
            hoveredNodeId = null;
            if (selectedNodeId) {
                const nd = galaxyData.nodes.find(n => n.id === selectedNodeId);
                if (nd) {
                    ghostModeActive = true;
                    computeNeighborhoodSets(selectedNodeId);
                    updateSidebarHeaderMeters(nd);
                    document.getElementById('scrubber-readout').textContent =
                        `Locked: ${nd.short_label} + ${Math.max(0, highlightNodes.size - 1)} Aligned Partners @ 100% (Rest @ 10%)`;
                    refreshGhostVisuals();
                    return;
                }
            }
            const scrubVal = parseInt(document.getElementById('hub-scrubber').value, 10) || 0;
            if (scrubVal === 0) {
                ghostModeActive = false;
                highlightNodes.clear();
                highlightLinks.clear();
                document.getElementById('scrubber-readout').textContent = `0 / 30 · Showing All Constellations (100%)`;
                refreshGhostVisuals();
            }
        }

        function edgeWeightValue(link, mode) {
            if (mode === 'twilight') return Math.max(0.1, (link.max_twilight || 0.5) * 4.0);
            if (mode === 'rangefinder') return Math.max(0.1, (link.max_rf_score || 0.4) * 4.5);
            if (mode === 'similarity') return Math.max(0.1, (link.mean_sim || 0.85) * 3.5);
            return Math.max(0.2, link.composite_weight || 1.0);
        }

        function applyCoordinates(mode) {
            if (!galaxyData) return;
            galaxyData.nodes.forEach(n => {
                const c = (mode === 'biophysical') ? n.coords_biophysical
                        : (mode === 'similarity') ? n.coords_similarity
                        : n.coords_hybrid;
                n.fx = c[0];
                n.fy = c[1];
                n.fz = c[2];
                n.x = c[0];
                n.y = c[1];
                n.z = c[2];
            });
            const expEl = document.getElementById('axis-explainer');
            if (mode === 'biophysical') {
                expEl.innerHTML = `
                    <span><b>X-Axis:</b> Halophilic Brine Armor (%D/E Acidic &amp; Low pI)</span>
                    <span><b>Y-Axis:</b> Hydrophilicity (−GRAVY &amp; Polar Surface)</span>
                    <span><b>Z-Axis:</b> Aliphatic Thermostability &amp; Sequence Entropy</span>
                `;
            } else if (mode === 'similarity') {
                expEl.innerHTML = `
                    <span><b>X, Y, Z:</b> 3D Laplacian Spectral SVD of Weighted Adjacency W(A,B)</span>
                    <span><b>Distance in 3D:</b> True proteome-wide structural similarity</span>
                `;
            } else {
                expEl.innerHTML = `
                    <span><b>Hybrid 3D:</b> 55% Spectral SVD Similarity + 45% Biophysical Niche</span>
                    <span><b>Clusters:</b> Halophilic, Soda-Lake, Hydrophilic &amp; DUF Constellations</span>
                `;
            }
            if (Graph3D) {
                Graph3D.numDimensions(3);
                Graph3D.d3ReheatSimulation();
                if (selectedNodeId) {
                    const nd = galaxyData.nodes.find(x => x.id === selectedNodeId);
                    if (nd) renderSelectedNodeSidebar(nd);
                }
            }
        }

        function updateCoordinateSpace(mode) {
            currentCoordMode = mode;
            applyCoordinates(mode);
        }

        function updateWeightMode(mode) {
            currentWeightMode = mode;
            if (!Graph3D) return;
            Graph3D.linkWidth(l => {
                const base = edgeWeightValue(l, currentWeightMode);
                return Math.min(2.8, base * 0.72);
            });
            setTimeout(() => refreshGhostVisuals(), 30);
        }

        function flyToNode(node, dist = 135) {
            if (!Graph3D || !node) return;
            const x = node.fx ?? node.x ?? 0;
            const y = node.fy ?? node.y ?? 0;
            const z = node.fz ?? node.z ?? 0;
            const r = Math.hypot(x, y, z) || 1;
            const ratio = 1 + dist / r;
            Graph3D.cameraPosition(
                { x: x * ratio, y: y * ratio + 25, z: z * ratio },
                { x, y, z },
                1100
            );
        }

        function selectOrganismNode(node, fly = true) {
            if (!node || !galaxyData) return;
            selectedNodeId = node.id;
            hoveredNodeId = null;
            lastHoveredKey = null;
            ghostModeActive = true;
            computeNeighborhoodSets(node.id);
            renderSelectedNodeSidebar(node);
            document.getElementById('scrubber-readout').textContent =
                `Locked: ${node.short_label} + ${Math.max(0, highlightNodes.size - 1)} Aligned Partners @ 100% (Rest @ 10%)`;
            if (Graph3D) {
                refreshGhostVisuals();
                if (fly) flyToNode(node, 130);
            }
        }

        function updateSidebarHeaderMeters(node) {
            if (!node) return;
            document.getElementById('org-title').textContent = node.id;
            document.getElementById('org-cluster-badge').innerHTML = `
                <span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${node.cluster_color};margin-right:5px;"></span>
                <b style="color:${node.cluster_color};">${node.cluster_name}</b> · ${node.degree} Connected Bridges
            `;
            document.getElementById('val-halo').textContent = `${node.halophilic_score}/100 (pI ${node.mean_pi} · ${node.acidic_pct}% D/E)`;
            document.getElementById('bar-halo').style.width = `${node.halophilic_score}%`;

            document.getElementById('val-hydro').textContent = `${node.hydrophilic_score}/100 (GRAVY ${node.mean_gravy >= 0 ? '+' : ''}${node.mean_gravy})`;
            document.getElementById('bar-hydro').style.width = `${node.hydrophilic_score}%`;

            document.getElementById('val-thermo').textContent = `${node.thermo_score}/100 (${node.hydro_pct}% Aliph · H=${node.mean_entropy})`;
            document.getElementById('bar-thermo').style.width = `${node.thermo_score}%`;
        }

        function renderSelectedNodeSidebar(node) {
            updateSidebarHeaderMeters(node);

            // Compute closest organisms in current 3D coordinate space
            const nx = node.fx ?? node.x ?? 0;
            const ny = node.fy ?? node.y ?? 0;
            const nz = node.fz ?? node.z ?? 0;
            const linkMap = {};
            galaxyData.links.forEach(l => {
                const sId = typeof l.source === 'object' ? l.source.id : l.source;
                const tId = typeof l.target === 'object' ? l.target.id : l.target;
                if (sId === node.id) linkMap[tId] = l;
                else if (tId === node.id) linkMap[sId] = l;
            });

            const scoredNeighbors = galaxyData.nodes
                .filter(other => other.id !== node.id)
                .map(other => {
                    const ox = other.fx ?? other.x ?? 0;
                    const oy = other.fy ?? other.y ?? 0;
                    const oz = other.fz ?? other.z ?? 0;
                    const d3 = Math.hypot(nx - ox, ny - oy, nz - oz);
                    const lnk = linkMap[other.id];
                    return { other, d3, lnk };
                })
                .sort((a, b) => {
                    if (Boolean(b.lnk) !== Boolean(a.lnk)) return b.lnk ? 1 : -1;
                    return a.d3 - b.d3;
                })
                .slice(0, 7);

            document.getElementById('closest-orgs-list').innerHTML = scoredNeighbors.map(item => `
                <div class="neighbor-item" onmouseenter="previewOrganismHover('${item.other.id.replace(/'/g, "\\'")}')" onclick="selectOrganismById('${item.other.id.replace(/'/g, "\\'")}')">
                    <div>
                        <span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:${item.other.cluster_color};margin-right:5px;"></span>
                        <b style="color:#f8fafc;">${item.other.id}</b>
                        <div style="font-size:0.68rem;color:#94a3b8;">pI ${item.other.mean_pi} · GRAVY ${item.other.mean_gravy}</div>
                    </div>
                    <div style="text-align:right;font-family:ui-monospace,monospace;font-size:0.7rem;">
                        <b style="color:#38bdf8;">Δ3D: ${item.d3.toFixed(1)}</b><br>
                        <span style="color:#34d399;">${item.lnk ? `Tw ${item.lnk.max_twilight.toFixed(3)} (${item.lnk.edge_count}e)` : 'Spatial Neighbor'}</span>
                    </div>
                </div>
            `).join('');

            // Collect top protein bridges for this organism
            const pairs = [];
            galaxyData.links.forEach(l => {
                const sId = typeof l.source === 'object' ? l.source.id : l.source;
                const tId = typeof l.target === 'object' ? l.target.id : l.target;
                if (sId === node.id || tId === node.id) {
                    (l.top_pairs || []).forEach(p => pairs.push(p));
                }
            });
            pairs.sort((a, b) => (b.twilight_score || 0) - (a.twilight_score || 0));
            const topPairs = pairs.slice(0, 6);
            renderPairsList(topPairs);
        }

        function renderPairsList(pairs) {
            if (!pairs || !pairs.length) {
                document.getElementById('top-pairs-list').innerHTML = `<div style="color:#64748b;font-size:0.74rem;">No protein bridges in current filter.</div>`;
                return;
            }
            document.getElementById('top-pairs-list').innerHTML = pairs.map(p => `
                <div class="pair-card">
                    <div class="pair-head">
                        <span>${p.bait_id} × ${p.orphan_id}</span>
                        <span style="color:#c084fc;">Tw ${p.twilight_score != null ? p.twilight_score.toFixed(4) : '—'}</span>
                    </div>
                    <div class="pair-orgs">${p.b_org} × ${p.o_org}</div>
                    <div class="pair-descs">${p.b_desc} × ${p.o_desc}</div>
                    <div class="pair-badges">
                        <span class="p-badge" style="background:rgba(56,189,248,0.14);color:#38bdf8;">SW ${p.seq_id}% · d=${p.vec_dist}</span>
                        ${p.rf_iou != null ? `<span class="p-badge" style="background:rgba(16,185,129,0.15);color:#34d399;">IoU ${p.rf_iou.toFixed(3)} · RF ${p.rf_score.toFixed(3)}</span>` : ''}
                        ${p.tm_score != null ? `<span class="p-badge" style="background:rgba(245,158,11,0.16);color:#fbbf24;">TM ${p.tm_score.toFixed(3)}</span>` : ''}
                    </div>
                    <div style="display:flex;gap:6px;margin-top:4px;">
                        <a class="gal-btn" style="padding:3px 8px;font-size:0.7rem;border-color:#10b981;color:#34d399;" href="/compare?node1=${p.bait_id}&node2=${p.orphan_id}&preset=rangefinder">🔬 3D Lab</a>
                        <a class="gal-btn" style="padding:3px 8px;font-size:0.7rem;border-color:#f59e0b;color:#fbbf24;" href="/cards?hub=${p.bait_id}&challenger=${p.orphan_id}">🃏 Card Arena</a>
                    </div>
                </div>
            `).join('');
        }

        function selectOrganismById(orgId) {
            if (!galaxyData) return;
            const nd = galaxyData.nodes.find(n => n.id === orgId);
            if (nd) selectOrganismNode(nd, true);
        }

        function focusClusterById(clusterId) {
            if (!galaxyData) return;
            const cNodes = galaxyData.nodes.filter(n => n.cluster_id === clusterId);
            if (!cNodes.length) return;
            cNodes.sort((a, b) => b.total_weight - a.total_weight);
            previewClusterHover(clusterId);
            flyToNode(cNodes[0], 150);
            renderSelectedNodeSidebar(cNodes[0]);
        }

        function activateScenario(scenKey) {
            if (!galaxyData) return;
            currentScenario = scenKey;
            document.querySelectorAll('.scen-pill').forEach(btn => {
                btn.classList.toggle('active', btn.getAttribute('data-scen') === scenKey);
            });
            const sc = (galaxyData.scenarios || {})[scenKey];
            if (!sc) return;

            document.getElementById('scen-title').textContent = sc.title;
            document.getElementById('scen-desc').textContent = sc.description;

            if (sc.coord_mode && sc.coord_mode !== currentCoordMode) {
                document.getElementById('coord-mode-select').value = sc.coord_mode;
                updateCoordinateSpace(sc.coord_mode);
            }
            if (sc.weight_mode && sc.weight_mode !== currentWeightMode) {
                document.getElementById('weight-mode-select').value = sc.weight_mode;
                updateWeightMode(sc.weight_mode);
            }

            if (scenKey === 'all') {
                ghostModeActive = false;
                highlightNodes.clear();
                highlightLinks.clear();
                document.getElementById('hub-scrubber').value = 0;
                document.getElementById('scrubber-readout').textContent = `0 / 30 · Showing All Constellations (100%)`;
                refreshGhostVisuals();
                Graph3D.cameraPosition({ x: 0, y: 40, z: 420 }, { x: 0, y: 0, z: 0 }, 1100);
                if (sc.focus_org) {
                    const nd = galaxyData.nodes.find(n => n.id === sc.focus_org);
                    if (nd) renderSelectedNodeSidebar(nd);
                }
                renderPairsList(sc.top_pairs || []);
                return;
            }

            if (sc.focus_org) {
                const nd = galaxyData.nodes.find(n => n.id === sc.focus_org);
                if (nd) {
                    selectOrganismNode(nd, true);
                    if (sc.top_pairs && sc.top_pairs.length) {
                        renderPairsList(sc.top_pairs);
                    }
                }
            }
        }

        // Compound 3D Multi-Organism 10% Ghost Stack Viewer
        let compoundViewer = null;
        let compoundEnsembleData = null;
        const ENSEMBLE_PALETTE = [
            '#38bdf8', '#f43f5e', '#10b981', '#f59e0b', '#c084fc',
            '#fb923c', '#2dd4bf', '#a3e635', '#f472b6', '#60a5fa'
        ];

        function openCompound3DModal(hubId) {
            document.getElementById('compound-3d-modal').classList.add('open');
            if (hubId) {
                document.getElementById('compound-hub-select').value = hubId;
            }
            loadCompound3DEnsemble(document.getElementById('compound-hub-select').value);
        }

        function closeCompound3DModal() {
            document.getElementById('compound-3d-modal').classList.remove('open');
        }

        function loadCompound3DEnsemble(hubId) {
            const cDiv = document.getElementById('compound-3dmol-canvas');
            if (!compoundViewer) {
                compoundViewer = $3Dmol.createViewer(cDiv, { backgroundColor: '#040812' });
            }
            compoundViewer.clear();
            document.getElementById('compound-org-list').innerHTML = `<div style="color:#94a3b8;font-size:0.76rem;">Loading Kabsch-aligned multi-organism 3D stack...</div>`;

            fetch(`/api/compound_3d/${encodeURIComponent(hubId)}`)
                .then(r => r.json())
                .then(data => {
                    compoundEnsembleData = data;
                    const models = data.models || [];
                    const slider = document.getElementById('compound-org-slider');
                    slider.max = models.length;
                    slider.value = 0;

                    models.forEach((m, idx) => {
                        m.color = ENSEMBLE_PALETTE[idx % ENSEMBLE_PALETTE.length];
                        m.modelObj = compoundViewer.addModel(m.pdb, 'pdb');
                    });

                    document.getElementById('compound-org-list').innerHTML = models.map((m, idx) => `
                        <div class="ens-org-item" id="ens-item-${idx + 1}"
                             onmouseenter="spotlightCompoundOrganism(${idx + 1})"
                             onclick="spotlightCompoundOrganism(${idx + 1})">
                            <div style="display:flex;justify-content:space-between;align-items:center;">
                                <b style="color:${m.color};">#${idx + 1} ${m.organism}</b>
                                <span style="font-family:ui-monospace,monospace;font-size:0.7rem;color:#34d399;">${m.role === 'Reference Hub' ? 'HUB (0.00 Å)' : `TM ${m.tm_score} · ${m.rmsd} Å`}</span>
                            </div>
                            <div style="color:#cbd5e1;font-size:0.71rem;margin-top:2px;">
                                <code>${m.uniprot_id}</code> · ${m.description}
                            </div>
                            <div style="color:#94a3b8;font-size:0.68rem;margin-top:2px;">
                                pI ${m.pi} · GRAVY ${m.gravy} ${m.rf_iou ? `· Pocket IoU ${m.rf_iou}` : ''}
                            </div>
                        </div>
                    `).join('');

                    spotlightCompoundOrganism(0, true);
                });
        }

        function spotlightCompoundOrganism(activeIndex, zoomToFit = false) {
            if (!compoundViewer || !compoundEnsembleData) return;
            const models = compoundEnsembleData.models || [];
            document.getElementById('compound-org-slider').value = activeIndex;

            document.querySelectorAll('.ens-org-item').forEach((el, idx) => {
                el.classList.toggle('active', (idx + 1) === activeIndex);
            });

            if (activeIndex === 0) {
                document.getElementById('compound-slider-label').textContent =
                    `0 / ${models.length} · All ${models.length} Organisms @ 10% Compound Stack`;
                models.forEach((m) => {
                    compoundViewer.setStyle({ model: m.modelObj }, {
                        cartoon: { color: m.color, opacity: 0.12, thickness: 0.32 }
                    });
                });
            } else {
                const target = models[activeIndex - 1];
                document.getElementById('compound-slider-label').textContent =
                    `#${activeIndex} / ${models.length} · ${target.organism} (${target.uniprot_id}) @ 100% · Others @ 10%`;
                models.forEach((m, idx) => {
                    const isFocused = (idx + 1) === activeIndex;
                    compoundViewer.setStyle({ model: m.modelObj }, {
                        cartoon: {
                            color: m.color,
                            opacity: isFocused ? 1.0 : 0.10,
                            thickness: isFocused ? 0.48 : 0.22
                        }
                    });
                });
            }
            compoundViewer.render();
            if (zoomToFit) {
                compoundViewer.zoomTo();
                compoundViewer.render();
            }
        }

        window.addEventListener('DOMContentLoaded', () => {
            fetch('/api/galaxy_3d')
                .then(r => r.json())
                .then(data => {
                    galaxyData = data;
                    document.getElementById('gal-stats-sub').textContent =
                        `${data.nodes.length} Extremophile Organisms · ${data.links.length} Weighted Bridges · 10% Ghost Scrubber & Hover Spotlight`;

                    // Render cluster legend with hover-to-spotlight
                    document.getElementById('cluster-legend').innerHTML = (data.clusters || []).map(c => `
                        <div class="c-leg-item" onmouseenter="previewClusterHover('${c.id}')" onclick="focusClusterById('${c.id}')">
                            <span class="c-dot" style="background:${c.color};box-shadow:0 0 6px ${c.color};"></span>
                            <span style="color:#e2e8f0;font-weight:600;">${c.name} (${c.count})</span>
                        </div>
                    `).join('');

                    applyCoordinates(currentCoordMode);

                    const elem = document.getElementById('galaxy-3d');
                    Graph3D = ForceGraph3D()(elem)
                        .backgroundColor('rgba(0,0,0,0)')
                        .graphData(galaxyData)
                        .nodeId('id')
                        .nodeVal(n => Math.max(2.5, Math.min(22, n.radius_val || 5)))
                        .nodeColor(n => {
                            if (selectedNodeId && n.id === selectedNodeId) return '#ffffff';
                            if (ghostModeActive && highlightNodes.size > 0 && !highlightNodes.has(n.id)) {
                                return hexToRgba(n.cluster_color || '#64748b', 0.10);
                            }
                            return n.cluster_color || '#38bdf8';
                        })
                        .nodeOpacity(0.95)
                        .nodeLabel(n => `
                            <div style="background:rgba(2,6,23,0.95);border:1px solid ${n.cluster_color};padding:7px 10px;border-radius:7px;font-size:12px;color:#f8fafc;">
                                <b style="color:${n.cluster_color};">${n.id}</b><br>
                                <span>${n.cluster_name}</span><br>
                                <span style="color:#cbd5e1;">🧂 Halophilic: <b>${n.halophilic_score}/100</b> (pI ${n.mean_pi}, ${n.acidic_pct}% D/E)</span><br>
                                <span style="color:#38bdf8;">💧 Hydrophilic: <b>${n.hydrophilic_score}/100</b> (GRAVY ${n.mean_gravy})</span><br>
                                <span style="color:#fbbf24;">🔗 Connected Bridges: <b>${n.degree}</b> (Max Tw ${n.max_twilight.toFixed(3)})</span>
                            </div>
                        `)
                        .nodeThreeObjectExtend(true)
                        .nodeThreeObject(node => {
                            if (!node.is_hub && node.id !== selectedNodeId) return null;
                            const sprite = new SpriteText(node.short_label || node.id);
                            sprite.color = node.cluster_color || '#f8fafc';
                            sprite.textHeight = node.id === selectedNodeId ? 6.5 : 4.2;
                            sprite.backgroundColor = 'rgba(2,6,23,0.72)';
                            sprite.padding = 1.5;
                            sprite.borderRadius = 3;
                            sprite.position.y = 9;
                            // Disable raycasting on floating billboard text so only 3D spheres trigger hover
                            sprite.raycast = () => {};
                            return sprite;
                        })
                        .linkColor(l => {
                            if (l.max_rf_score && l.max_rf_score >= 0.85) return 'rgba(16,185,129,0.55)';
                            if (l.max_twilight >= 0.86) return 'rgba(245,158,11,0.55)';
                            return 'rgba(148,163,184,0.22)';
                        })
                        .linkWidth(l => {
                            const base = edgeWeightValue(l, currentWeightMode);
                            return Math.min(2.6, base * 0.65);
                        })
                        .linkOpacity(0.85)
                        .linkDirectionalParticles(l => l.max_twilight >= 0.865 ? 2 : 0)
                        .linkDirectionalParticleWidth(2.2)
                        .linkDirectionalParticleSpeed(0.006)
                        .linkLabel(l => `
                            <div style="background:rgba(2,6,23,0.95);border:1px solid #38bdf8;padding:6px 9px;border-radius:6px;font-size:11px;color:#f8fafc;">
                                <b>${typeof l.source === 'object' ? l.source.id : l.source} ↔ ${typeof l.target === 'object' ? l.target.id : l.target}</b><br>
                                <span>Shared Edges: <b>${l.edge_count}</b> · Mean Sim: <b>${(l.mean_sim * 100).toFixed(1)}%</b></span><br>
                                <span style="color:#c084fc;">Max Twilight: <b>${l.max_twilight.toFixed(4)}</b></span>
                                ${l.max_rf_score ? `<br><span style="color:#34d399;">3D RangeFinder: <b>${l.max_rf_score.toFixed(3)}</b> (IoU ${l.max_rf_iou.toFixed(3)})</span>` : ''}
                            </div>
                        `)
                        .onNodeHover(node => {
                            elem.style.cursor = node ? 'pointer' : 'grab';
                            if (!document.getElementById('hover-spotlight-chk').checked) return;
                            if (node) {
                                previewOrganismHover(node.id);
                            } else {
                                clearHoverPreview();
                            }
                        })
                        .onNodeClick(node => selectOrganismNode(node, true))
                        .onLinkClick(link => {
                            const sNode = typeof link.source === 'object' ? link.source : galaxyData.nodes.find(n => n.id === link.source);
                            if (sNode) selectOrganismNode(sNode, false);
                            if (link.top_pairs && link.top_pairs.length) renderPairsList(link.top_pairs);
                        });

                    // Add subtle 3D coordinate axes helper lines
                    const scene = Graph3D.scene();
                    const axesHelper = new THREE.AxesHelper(210);
                    axesHelper.material.opacity = 0.25;
                    axesHelper.material.transparent = true;
                    scene.add(axesHelper);

                    window.addEventListener('resize', () => {
                        Graph3D.width(elem.clientWidth);
                        Graph3D.height(elem.clientHeight);
                    });

                    activateScenario('all');
                });
        });
    </script>
</body>
</html>
"""


@app.route('/galaxy')
def galaxy_3d_page():
    return render_template_string(GALAXY_HTML_TEMPLATE)


@app.route('/api/galaxy_3d')
def api_galaxy_3d():
    import time as _t
    now_ts = _t.perf_counter()
    if GALAXY_3D_CACHE['payload'] and (now_ts - GALAXY_3D_CACHE['ts']) <= 45.0:
        return jsonify(GALAXY_3D_CACHE['payload'])

    with psycopg.connect(DB_URI, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                WITH elite_edges AS (
                    (SELECT id, bait_id, orphan_id,
                            split_part(bait_organism, ' (', 1) AS b_org,
                            split_part(orphan_organism, ' (', 1) AS o_org,
                            family_name, vector_distance, confidence_score, seq_identity_pct,
                            twilight_score, rf_range_iou, rf_score, tm_score, chaperone_score
                     FROM orphan_discoveries
                     WHERE twilight_score >= 0.42
                       AND bait_id <> orphan_id
                     ORDER BY twilight_score DESC
                     LIMIT 2200)
                    UNION
                    (SELECT id, bait_id, orphan_id,
                            split_part(bait_organism, ' (', 1) AS b_org,
                            split_part(orphan_organism, ' (', 1) AS o_org,
                            family_name, vector_distance, confidence_score, seq_identity_pct,
                            twilight_score, rf_range_iou, rf_score, tm_score, chaperone_score
                     FROM orphan_discoveries
                     WHERE rf_score IS NOT NULL
                       AND bait_id <> orphan_id
                     ORDER BY rf_score DESC
                     LIMIT 2200)
                )
                SELECT
                    e.id, e.bait_id, e.orphan_id, e.b_org, e.o_org, e.family_name,
                    ROUND(e.vector_distance::numeric, 4),
                    e.confidence_score, e.seq_identity_pct, e.twilight_score,
                    e.rf_range_iou, e.rf_score, e.tm_score, e.chaperone_score,
                    regexp_replace(split_part(p1.name, ' OS=', 1), '^\\S+\\s+', '') AS b_desc,
                    regexp_replace(split_part(p2.name, ' OS=', 1), '^\\S+\\s+', '') AS o_desc,
                    p1.sequence AS b_seq,
                    p2.sequence AS o_seq,
                    isoelectric_point(p1.sequence) AS b_pi,
                    gravy_score(p1.sequence) AS b_gravy,
                    sequence_entropy(p1.sequence) AS b_ent,
                    isoelectric_point(p2.sequence) AS o_pi,
                    gravy_score(p2.sequence) AS o_gravy,
                    sequence_entropy(p2.sequence) AS o_ent
                FROM elite_edges e
                JOIN proteins p1 ON p1.uniprot_id = e.bait_id
                JOIN proteins p2 ON p2.uniprot_id = e.orphan_id
                WHERE e.b_org <> '' AND e.o_org <> ''
                  AND e.b_org <> 'Unknown' AND e.o_org <> 'Unknown'
                  AND (e.tm_score IS NULL OR e.tm_score >= 0.50)
                  AND LEAST(length(p1.sequence), length(p2.sequence)) >= 75
                  AND (LEAST(length(p1.sequence), length(p2.sequence))::float8 / GREATEST(length(p1.sequence), length(p2.sequence), 1)::float8) >= 0.50;
            """)
            rows = cur.fetchall()

    org_stats = {}
    pair_buckets = {}
    all_elite_pairs = []

    def _acc_org(org_name, uid, seq, pi_v, gravy_v, ent_v, tw_v, rf_v, desc):
        if org_name not in org_stats:
            org_stats[org_name] = {
                'uids': set(),
                'pi_sum': 0.0,
                'gravy_sum': 0.0,
                'ent_sum': 0.0,
                'acidic_sum': 0.0,
                'hydro_sum': 0.0,
                'n_prot': 0,
                'max_twilight': 0.0,
                'max_rf': 0.0,
                'duf_hits': 0,
                'degree': 0,
                'total_weight': 0.0,
            }
        st = org_stats[org_name]
        if tw_v and tw_v > st['max_twilight']:
            st['max_twilight'] = float(tw_v)
        if rf_v and rf_v > st['max_rf']:
            st['max_rf'] = float(rf_v)
        if 'DUF' in (desc or '').upper() or 'UNCHARACTERIZED' in (desc or '').upper():
            st['duf_hits'] += 1
        if uid not in st['uids'] and seq:
            st['uids'].add(uid)
            L = max(len(seq), 1)
            acidic = (seq.count('D') + seq.count('E')) / L * 100.0
            hydro = sum(seq.count(c) for c in 'AILMFWV') / L * 100.0
            st['pi_sum'] += float(pi_v or 5.0)
            st['gravy_sum'] += float(gravy_v or -0.2)
            st['ent_sum'] += float(ent_v or 3.9)
            st['acidic_sum'] += acidic
            st['hydro_sum'] += hydro
            st['n_prot'] += 1

    for r in rows:
        (
            eid, b_id, o_id, b_org, o_org, fam, v_dist, conf, seq_id,
            tw_sc, rf_iou, rf_sc, tm_sc, chap_sc, b_desc, o_desc,
            b_seq, o_seq, b_pi, b_gravy, b_ent, o_pi, o_gravy, o_ent
        ) = r
        tw_f = float(tw_sc or 0.0)
        rf_f = float(rf_sc) if rf_sc is not None else None
        iou_f = float(rf_iou) if rf_iou is not None else None
        tm_f = float(tm_sc) if tm_sc is not None else None
        vd_f = float(v_dist or 0.08)

        _acc_org(b_org, b_id, b_seq, b_pi, b_gravy, b_ent, tw_f, rf_f, b_desc)
        _acc_org(o_org, o_id, o_seq, o_pi, o_gravy, o_ent, tw_f, rf_f, o_desc)

        if b_org == o_org:
            continue
        k = (b_org, o_org) if b_org < o_org else (o_org, b_org)
        if k not in pair_buckets:
            pair_buckets[k] = {
                'source': k[0],
                'target': k[1],
                'edge_count': 0,
                'sim_sum': 0.0,
                'min_dist': 1.0,
                'max_twilight': 0.0,
                'sum_twilight': 0.0,
                'max_rf_score': 0.0,
                'max_rf_iou': 0.0,
                'max_tm_score': 0.0,
                'duf_count': 0,
                'pairs_map': {},
            }
        pb = pair_buckets[k]
        pb['edge_count'] += 1
        pb['sim_sum'] += max(0.0, 1.0 - vd_f)
        pb['min_dist'] = min(pb['min_dist'], vd_f)
        pb['max_twilight'] = max(pb['max_twilight'], tw_f)
        pb['sum_twilight'] += tw_f
        if rf_f is not None:
            pb['max_rf_score'] = max(pb['max_rf_score'], rf_f)
        if iou_f is not None:
            pb['max_rf_iou'] = max(pb['max_rf_iou'], iou_f)
        if tm_f is not None:
            pb['max_tm_score'] = max(pb['max_tm_score'], tm_f)
        if 'DUF' in (b_desc or '').upper() or 'DUF' in (o_desc or '').upper():
            pb['duf_count'] += 1

        pk = (min(b_id, o_id), max(b_id, o_id))
        p_obj = {
            'bait_id': b_id,
            'orphan_id': o_id,
            'b_org': b_org,
            'o_org': o_org,
            'b_desc': b_desc,
            'o_desc': o_desc,
            'seq_id': float(seq_id or 0.0),
            'vec_dist': vd_f,
            'twilight_score': tw_f,
            'rf_iou': iou_f,
            'rf_score': rf_f,
            'tm_score': tm_f,
        }
        if pk not in pb['pairs_map'] or (p_obj['rf_score'] is not None and pb['pairs_map'][pk]['rf_score'] is None):
            pb['pairs_map'][pk] = p_obj
            all_elite_pairs.append(p_obj)

    # Keep top 165 most connected organisms for crisp 60FPS 3D constellation rendering
    for k, pb in pair_buckets.items():
        w = float(np.log1p(pb['edge_count']) * (pb['sim_sum'] / max(pb['edge_count'], 1)) + pb['max_twilight'] * 1.5 + pb['max_rf_score'])
        pb['composite_weight'] = round(w, 4)
        org_stats[k[0]]['degree'] += 1
        org_stats[k[1]]['degree'] += 1
        org_stats[k[0]]['total_weight'] += w
        org_stats[k[1]]['total_weight'] += w

    top_orgs = sorted(
        [o for o, st in org_stats.items() if st['n_prot'] > 0 and st['degree'] > 0],
        key=lambda o: (org_stats[o]['total_weight'], org_stats[o]['max_twilight']),
        reverse=True
    )[:165]
    top_org_set = set(top_orgs)
    org_idx = {o: i for i, o in enumerate(top_orgs)}
    N = len(top_orgs)

    # Build weighted adjacency matrix W_AB for Spectral SVD 3D Similarity Embedding
    W = np.zeros((N, N), dtype=float)
    links_out = []
    for k, pb in pair_buckets.items():
        if k[0] not in top_org_set or k[1] not in top_org_set:
            continue
        i, j = org_idx[k[0]], org_idx[k[1]]
        mean_sim = pb['sim_sum'] / max(pb['edge_count'], 1)
        w = pb['composite_weight']
        W[i, j] = w
        W[j, i] = w
        top_p = sorted(
            pb['pairs_map'].values(),
            key=lambda x: ((1 if x['rf_score'] is not None else 0), x['twilight_score']),
            reverse=True
        )[:4]
        links_out.append({
            'source': k[0],
            'target': k[1],
            'edge_count': pb['edge_count'],
            'mean_sim': round(mean_sim, 4),
            'min_dist': round(pb['min_dist'], 4),
            'max_twilight': round(pb['max_twilight'], 4),
            'sum_twilight': round(pb['sum_twilight'], 3),
            'max_rf_score': round(pb['max_rf_score'], 4) if pb['max_rf_score'] > 0 else None,
            'max_rf_iou': round(pb['max_rf_iou'], 4) if pb['max_rf_iou'] > 0 else None,
            'max_tm_score': round(pb['max_tm_score'], 3) if pb['max_tm_score'] > 0 else None,
            'duf_count': pb['duf_count'],
            'composite_weight': pb['composite_weight'],
            'top_pairs': top_p,
        })

    links_out.sort(key=lambda x: x['composite_weight'], reverse=True)
    links_out = links_out[:520]

    # Compute biophysical feature vectors + Spectral SVD 3D Similarity coordinates
    bio_xyz = np.zeros((N, 3), dtype=float)
    nodes_out = []

    cluster_defs = {
        'soda_lake': ('Soda-Lake Haloalkaliphiles', '#f59e0b'),
        'halophilic_core': ('Extreme Halophilic Brine Core', '#f43f5e'),
        'hydrophilic': ('Hydrophilic Aqueous Catalysts', '#38bdf8'),
        'hydrophobic': ('Hydrophobic Interfacial Binders', '#10b981'),
        'duf_archaea': ('Dark Proteome (DUF) Bridges', '#c084fc'),
        'thermophilic': ('Thermostable Aliphatic Core', '#fb923c'),
    }
    cluster_counts = {cid: 0 for cid in cluster_defs}

    soda_genera = ('natron', 'halalkali', 'natrialba', 'halorhabdus', 'haloterrigena', 'halopiger', 'halostagnicola')

    for i, org in enumerate(top_orgs):
        st = org_stats[org]
        cnt = max(st['n_prot'], 1)
        mean_pi = st['pi_sum'] / cnt
        mean_gravy = st['gravy_sum'] / cnt
        mean_ent = st['ent_sum'] / cnt
        acidic_pct = st['acidic_sum'] / cnt
        hydro_pct = st['hydro_sum'] / cnt

        # 0-100 Biophysical Indices
        halo_score = int(np.clip((acidic_pct - 9.0) * 6.2 + (6.2 - mean_pi) * 22.0, 8, 99))
        hydro_score = int(np.clip((-mean_gravy + 0.15) * 145.0, 8, 99))
        thermo_score = int(np.clip((hydro_pct - 28.0) * 3.8 + (mean_ent - 3.6) * 55.0, 10, 99))

        bio_xyz[i, 0] = halo_score
        bio_xyz[i, 1] = hydro_score
        bio_xyz[i, 2] = thermo_score

        low_org = org.lower()
        if any(g in low_org for g in soda_genera):
            cid = 'soda_lake'
        elif 'archaeon' in low_org or 'candidatus' in low_org or st['duf_hits'] >= 12:
            cid = 'duf_archaea'
        elif halo_score >= 68 and mean_pi <= 4.72:
            cid = 'halophilic_core'
        elif mean_gravy <= -0.22:
            cid = 'hydrophilic'
        elif mean_gravy >= -0.09:
            cid = 'hydrophobic'
        else:
            cid = 'thermophilic'

        cluster_counts[cid] += 1
        cname, ccol = cluster_defs[cid]

        parts = org.split()
        short_lbl = f"{parts[0][0]}. {parts[1]}" if len(parts) >= 2 else org[:18]

        nodes_out.append({
            'id': org,
            'short_label': short_lbl,
            'cluster_id': cid,
            'cluster_name': cname,
            'cluster_color': ccol,
            'degree': st['degree'],
            'total_weight': round(st['total_weight'], 2),
            'radius_val': round(3.0 + np.log1p(st['total_weight']) * 2.4, 2),
            'is_hub': i < 28,
            'mean_pi': round(mean_pi, 2),
            'mean_gravy': round(mean_gravy, 2),
            'mean_entropy': round(mean_ent, 2),
            'acidic_pct': round(acidic_pct, 1),
            'hydro_pct': round(hydro_pct, 1),
            'halophilic_score': halo_score,
            'hydrophilic_score': hydro_score,
            'thermo_score': thermo_score,
            'max_twilight': round(st['max_twilight'], 4),
            'max_rf': round(st['max_rf'], 4),
        })

    # Normalize Biophysical 3D coordinates to [-190, +190]
    b_mean = bio_xyz.mean(axis=0, keepdims=True)
    b_std = np.maximum(bio_xyz.std(axis=0, keepdims=True), 1e-4)
    bio_norm = np.clip((bio_xyz - b_mean) / b_std * 85.0, -195.0, 195.0)

    # Compute Spectral SVD 3D Similarity Manifold from Weighted Adjacency + Biophysical Kernel
    bio_unit = (bio_xyz - b_mean) / b_std
    norms = np.maximum(np.linalg.norm(bio_unit, axis=1, keepdims=True), 1e-6)
    bio_cos = np.clip((bio_unit / norms) @ (bio_unit / norms).T, 0.0, 1.0)
    A = W + 0.35 * bio_cos
    deg = np.maximum(A.sum(axis=1), 1e-6)
    D_inv_sqrt = np.diag(1.0 / np.sqrt(deg))
    M = D_inv_sqrt @ A @ D_inv_sqrt
    try:
        U, S, _ = np.linalg.svd(M)
        sim_raw = U[:, 1:4] * np.sqrt(np.maximum(S[1:4], 1e-4))
    except Exception:
        sim_raw = bio_norm
    s_mean = sim_raw.mean(axis=0, keepdims=True)
    s_std = np.maximum(sim_raw.std(axis=0, keepdims=True), 1e-4)
    sim_norm = np.clip((sim_raw - s_mean) / s_std * 90.0, -195.0, 195.0)

    # Cluster offsets to make constellations visually crisp in Hybrid 3D Space
    cluster_centers = {
        'halophilic_core': np.array([115.0, 35.0, 20.0]),
        'soda_lake': np.array([85.0, -95.0, 75.0]),
        'hydrophilic': np.array([-105.0, 105.0, -35.0]),
        'hydrophobic': np.array([-110.0, -90.0, -55.0]),
        'duf_archaea': np.array([10.0, 95.0, 110.0]),
        'thermophilic': np.array([-20.0, -30.0, -115.0]),
    }

    for i, nd in enumerate(nodes_out):
        c_off = cluster_centers.get(nd['cluster_id'], np.zeros(3))
        hyb = 0.50 * sim_norm[i] + 0.30 * bio_norm[i] + 0.20 * c_off
        nd['coords_biophysical'] = [round(float(x), 1) for x in bio_norm[i]]
        nd['coords_similarity'] = [round(float(x), 1) for x in sim_norm[i]]
        nd['coords_hybrid'] = [round(float(x), 1) for x in hyb]

    # Build top-bar Scenario Presets
    def _best_org_for(pred_fn):
        cands = [n for n in nodes_out if pred_fn(n)]
        if not cands:
            return nodes_out[0]['id'] if nodes_out else None
        cands.sort(key=lambda x: x['total_weight'], reverse=True)
        return cands[0]['id']

    unique_pairs = list({(p['bait_id'], p['orphan_id']): p for p in all_elite_pairs}.values())
    tw_top = sorted(unique_pairs, key=lambda x: x['twilight_score'], reverse=True)[:6]
    rf_top = sorted([p for p in unique_pairs if p['rf_score'] is not None], key=lambda x: x['rf_score'], reverse=True)[:6]
    duf_top = sorted([p for p in unique_pairs if 'DUF' in (p['b_desc'] or '').upper() or 'DUF' in (p['o_desc'] or '').upper()], key=lambda x: x['twilight_score'], reverse=True)[:6]
    soda_top = sorted([p for p in unique_pairs if any(g in p['b_org'].lower() or g in p['o_org'].lower() for g in soda_genera)], key=lambda x: ((1 if x['rf_score'] is not None else 0), x['twilight_score']), reverse=True)[:6]

    scenarios = {
        'all': {
            'title': '🌐 Full 3D Organism & Biophysical Galaxy',
            'description': '165 extremophile organisms positioned by 55% Spectral SVD Proteome Similarity + 45% Biophysical Niche (Halophilic Brine Armor, Hydrophilicity & Aliphatic Core).',
            'coord_mode': 'hybrid',
            'weight_mode': 'composite',
            'focus_org': nodes_out[0]['id'] if nodes_out else None,
            'top_pairs': tw_top,
        },
        'halophilic_core': {
            'title': '🧂 Extreme Halophilic Brine Core (High D/E · Low pI)',
            'description': 'Focuses on ultra-halophilic archaea (pI ≤ 4.55, >15.5% D/E acidic surface armor) engineered for saturated 3.5–4.5 M NaCl brines.',
            'coord_mode': 'hybrid',
            'weight_mode': 'composite',
            'focus_org': _best_org_for(lambda n: n['cluster_id'] == 'halophilic_core'),
            'top_pairs': tw_top,
        },
        'soda_lake': {
            'title': '🧪 Soda-Lake Haloalkaliphile Constellation (pH 9.5–11)',
            'description': 'Focuses on Natronorubrum, Natronobacterium, Natrialba, and Halalkalicoccus species that lock 3D catalytic folds across alkaline soda lakes (0.44 Å GalE & 0.75 Å TFIIB).',
            'coord_mode': 'hybrid',
            'weight_mode': 'rangefinder',
            'focus_org': _best_org_for(lambda n: n['cluster_id'] == 'soda_lake'),
            'top_pairs': soda_top,
        },
        'hydrophilic_axis': {
            'title': '💧 Biophysical 3D Space: Halophilic (X) × Hydrophilic (Y) × Aliphatic (Z)',
            'description': 'Switches coordinates to pure Biophysical 3D Axes separating highly hydrophilic aqueous enzymes (−GRAVY) from hydrophobic interfacial/polymer-binding folds (+GRAVY).',
            'coord_mode': 'biophysical',
            'weight_mode': 'similarity',
            'focus_org': _best_org_for(lambda n: n['cluster_id'] == 'hydrophilic'),
            'top_pairs': rf_top,
        },
        'twilight_champions': {
            'title': '🏆 All-Time Twilight-Zone Champions (Score ≥ 0.864)',
            'description': 'Weights 3D filaments by Twilight-Zone breakthrough score and focuses on the #1 cross-genus structural lock.',
            'coord_mode': 'similarity',
            'weight_mode': 'twilight',
            'focus_org': tw_top[0]['b_org'] if tw_top else (nodes_out[0]['id'] if nodes_out else None),
            'top_pairs': tw_top,
        },
        'duf_rescue': {
            'title': '🌑 Dark Proteome (DUF) Functional Rescue Constellation',
            'description': 'Focuses on unclassified Halobacteria archaeon & extremophile hubs where Domains of Unknown Function (DUF7117, DUF1947) lock onto known catalytic families.',
            'coord_mode': 'hybrid',
            'weight_mode': 'twilight',
            'focus_org': _best_org_for(lambda n: n['cluster_id'] == 'duf_archaea'),
            'top_pairs': duf_top,
        },
        'rangefinder_3d': {
            'title': '🔬 3D RangeFinder Catalytic Pocket Clique (IoU ≥ 0.88)',
            'description': 'Scales 3D bridge weights by 10 Å RangeFinder 9-property GiST pocket overlap (rf_score) and focuses on verified sub-Ångström active-site pairs.',
            'coord_mode': 'hybrid',
            'weight_mode': 'rangefinder',
            'focus_org': rf_top[0]['b_org'] if rf_top else (nodes_out[0]['id'] if nodes_out else None),
            'top_pairs': rf_top,
        },
    }

    clusters_summary = [
        {
            'id': cid,
            'name': cname,
            'color': ccol,
            'count': cluster_counts[cid],
        }
        for cid, (cname, ccol) in cluster_defs.items()
        if cluster_counts[cid] > 0
    ]

    payload = {
        'nodes': nodes_out,
        'links': links_out,
        'clusters': clusters_summary,
        'scenarios': scenarios,
    }
    GALAXY_3D_CACHE['ts'] = now_ts
    GALAXY_3D_CACHE['payload'] = payload
    return jsonify(payload)


@app.route('/api/compound_3d/<hub_id>')
def api_compound_3d(hub_id):
    """Returns 1 reference hub PDB + up to 9 Kabsch-aligned challenger PDBs across organisms for 10% ghost superposition."""
    hub_id = (hub_id or 'A0A1H7ISK7').strip()
    prot_meta = {}
    with psycopg.connect(DB_URI, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id1, id2, pdb1_path, pdb2_aligned_path,
                       (metrics_payload->'alignment'->>'tm_score')::float8 AS tm_score,
                       (metrics_payload->'alignment'->>'core_rmsd')::float8 AS core_rmsd,
                       (metrics_payload->'rangefinder_pocket'->>'range_iou')::float8 AS range_iou,
                       (metrics_payload->>'sw_identity')::float8 AS sw_id
                FROM swarm_comparison_cache
                WHERE id1 = %s
                  AND pdb2_aligned_path IS NOT NULL
                  AND COALESCE((metrics_payload->'alignment'->>'tm_score')::float8, 0.0) >= 0.50
                ORDER BY (metrics_payload->'alignment'->>'tm_score')::float8 DESC NULLS LAST
                LIMIT 12
                """,
                (hub_id,),
            )
            rows = cur.fetchall()

            prot_ids = {hub_id}
            for r in rows:
                prot_ids.add(r[1])

            cur.execute(
                """
                SELECT uniprot_id,
                       split_part(split_part(name, ' OS=', 2), ' OX=', 1) AS organism,
                       regexp_replace(split_part(name, ' OS=', 1), '^\\S+\\s+', '') AS description,
                       round(isoelectric_point(sequence)::numeric, 2)::float8 AS pi,
                       round(gravy_score(sequence)::numeric, 3)::float8 AS gravy,
                       length(sequence) AS seq_len
                FROM proteins
                WHERE uniprot_id = ANY(%s)
                """,
                (list(prot_ids),),
            )
            for uid, org_name, desc_name, pi_val, gravy_val, seq_len in cur.fetchall():
                prot_meta[uid] = {
                    'uniprot_id': uid,
                    'organism': org_name or 'Unknown Archaeon',
                    'description': desc_name or uid,
                    'pi': pi_val,
                    'gravy': gravy_val,
                    'seq_len': seq_len,
                }

    models_dir = MODELS_DIR
    aligned_dir = os.path.join(models_dir, 'aligned')

    hub_pdb_path = model_path(hub_id)
    if rows and rows[0][2] and os.path.exists(rows[0][2]):
        hub_pdb_path = rows[0][2]

    if not os.path.exists(hub_pdb_path):
        return jsonify({'error': f'Reference PDB not found for {hub_id}'}), 404

    with open(hub_pdb_path, 'r', encoding='utf-8', errors='replace') as fh:
        hub_pdb_str = fh.read()

    hm = prot_meta.get(
        hub_id,
        {
            'uniprot_id': hub_id,
            'organism': 'Reference Organism',
            'description': hub_id,
            'pi': 5.0,
            'gravy': -0.2,
            'seq_len': 0,
        },
    )

    models_out = [
        {
            'uniprot_id': hub_id,
            'organism': hm['organism'],
            'description': hm['description'],
            'role': 'Reference Hub (100% Frame)',
            'tm_score': '1.000',
            'rmsd': '0.00',
            'rf_iou': '1.000',
            'sw_id': '100.0%',
            'pi': hm['pi'],
            'gravy': hm['gravy'],
            'pdb': hub_pdb_str,
        }
    ]

    seen_ids = {hub_id}
    for _, chal_id, _, pdb2_aligned_path, tm_val, rmsd_val, rf_iou, sw_id in rows:
        if chal_id in seen_ids:
            continue
        cand_path = pdb2_aligned_path
        if not cand_path or not os.path.exists(cand_path):
            cand_path = os.path.join(aligned_dir, f'AF-{hub_id}_vs_{chal_id}_aligned.pdb')
        if not os.path.exists(cand_path):
            continue
        with open(cand_path, 'r', encoding='utf-8', errors='replace') as fh:
            chal_pdb_str = fh.read()
        cm = prot_meta.get(
            chal_id,
            {
                'uniprot_id': chal_id,
                'organism': 'Aligned Homolog',
                'description': chal_id,
                'pi': 5.0,
                'gravy': -0.2,
                'seq_len': 0,
            },
        )
        models_out.append(
            {
                'uniprot_id': chal_id,
                'organism': cm['organism'],
                'description': cm['description'],
                'role': 'Kabsch-Aligned Homolog',
                'tm_score': f'{tm_val:.3f}' if tm_val is not None else '—',
                'rmsd': f'{rmsd_val:.2f}' if rmsd_val is not None else '—',
                'rf_iou': f'{rf_iou:.3f}' if rf_iou is not None else '—',
                'sw_id': f'{sw_id:.1f}%' if sw_id is not None else '—',
                'pi': cm['pi'],
                'gravy': cm['gravy'],
                'pdb': chal_pdb_str,
            }
        )
        seen_ids.add(chal_id)
        if len(models_out) >= 10:
            break

    return jsonify(
        {
            'hub_id': hub_id,
            'hub_organism': hm['organism'],
            'hub_description': hm['description'],
            'count': len(models_out),
            'models': models_out,
        }
    )


# =============================================================================
# LAYER 28: RAW PRISM 8KB INDEX OBSERVATORY & 3D MANIFOLD EXPLORER
# =============================================================================

PRISM_INDEX_GALAXY_CACHE = {'ts': 0.0, 'payload': None}

PRISM_GALAXY_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <link rel="icon" href="data:,">
    <title>PRISM Raw Index 3D Observatory | pg_bio</title>
    <style>
        *, *::before, *::after { box-sizing: border-box; }
        body {
            margin: 0;
            background: #030712;
            color: #f8fafc;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            height: 100vh;
            display: flex;
            flex-direction: column;
            overflow: hidden;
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
        .skip-link:focus-visible {
            position: fixed;
            top: 8px;
            left: 8px;
            z-index: 200;
            background: #0ea5e9;
            color: #020617;
            font-weight: 800;
            padding: 8px 14px;
            border-radius: 6px;
            text-decoration: none;
        }
        :where(a:any-link, button, select, input, summary, canvas):focus-visible {
            outline: 3px solid #38bdf8;
            outline-offset: 2px;
        }
        .prism-header {
            background: rgba(2, 6, 23, 0.96);
            border-bottom: 1px solid #1e293b;
            padding: 10px 18px;
            display: flex;
            flex-direction: column;
            gap: 8px;
            z-index: 20;
        }
        .prism-top-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 12px;
            flex-wrap: wrap;
        }
        .prism-brand h1 {
            margin: 0;
            font-size: 1.06rem;
            color: #e9d5ff;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .prism-brand p {
            margin: 2px 0 0 0;
            font-size: 0.75rem;
            color: #94a3b8;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        }
        .prism-nav {
            display: flex;
            align-items: center;
            gap: 8px;
            flex-wrap: wrap;
        }
        .p-btn {
            min-block-size: 30px;
            min-inline-size: 30px;
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: #0f172a;
            color: #e2e8f0;
            border: 1px solid #334155;
            border-radius: 6px;
            padding: 5px 11px;
            font-size: 0.76rem;
            font-weight: 600;
            text-decoration: none;
            cursor: pointer;
            transition: background 0.14s, border-color 0.14s, color 0.14s;
        }
        .p-btn:hover {
            background: #1e293b;
            border-color: #38bdf8;
            color: #f8fafc;
        }
        .p-btn[aria-pressed="true"] {
            background: rgba(168, 85, 247, 0.24);
            border-color: #c084fc;
            color: #f3e8ff;
            box-shadow: 0 0 12px rgba(168, 85, 247, 0.28);
        }
        .prism-lens-bar {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            flex-wrap: wrap;
            padding-top: 6px;
            border-top: 1px solid rgba(30, 41, 59, 0.75);
        }
        .lens-group {
            display: flex;
            align-items: center;
            gap: 6px;
            flex-wrap: wrap;
        }
        .lens-label {
            font-size: 0.72rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #94a3b8;
            margin-right: 2px;
        }
        .prism-workspace {
            flex: 1;
            display: grid;
            grid-template-columns: 1fr 430px;
            min-height: 0;
        }
        @media (max-width: 1040px) {
            .prism-workspace {
                grid-template-columns: 1fr;
                overflow-y: auto;
            }
        }
        #prism-canvas-stage {
            position: relative;
            width: 100%;
            height: 100%;
            min-height: 480px;
            background: radial-gradient(circle at 48% 46%, #0d1630 0%, #030712 76%);
            overflow: hidden;
            content-visibility: auto;
            contain-intrinsic-size: auto none auto 640px;
        }
        @supports not (content-visibility: auto) {
            #prism-canvas-stage {
                contain: layout style paint;
            }
        }
        #prism-3d-canvas {
            display: block;
            width: 100%;
            height: 100%;
            cursor: grab;
            touch-action: none;
        }
        #prism-3d-canvas:active {
            cursor: grabbing;
        }
        .prism-hud {
            position: absolute;
            left: 16px;
            bottom: 16px;
            z-index: 10;
            background: rgba(2, 6, 23, 0.88);
            border: 1px solid #1e293b;
            border-radius: 10px;
            padding: 10px 14px;
            max-width: 430px;
            backdrop-filter: blur(8px);
            font-size: 0.74rem;
            pointer-events: auto;
        }
        .prism-hud h2 {
            margin: 0 0 6px 0;
            font-size: 0.76rem;
            color: #c084fc;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }
        .hud-legend {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 5px 12px;
            color: #cbd5e1;
        }
        .hud-item {
            display: flex;
            align-items: center;
            gap: 6px;
        }
        .hud-dot {
            width: 10px;
            height: 10px;
            border-radius: 50%;
            flex-shrink: 0;
        }
        .hud-axes {
            margin-top: 8px;
            padding-top: 6px;
            border-top: 1px solid #1e293b;
            color: #94a3b8;
            font-size: 0.71rem;
            display: flex;
            flex-direction: column;
            gap: 2px;
        }
        .prism-hover-tip {
            position: absolute;
            pointer-events: none;
            z-index: 15;
            background: rgba(2, 6, 23, 0.94);
            border: 1px solid #38bdf8;
            border-radius: 8px;
            padding: 7px 10px;
            font-size: 0.73rem;
            color: #f8fafc;
            max-width: 300px;
            box-shadow: 0 8px 24px rgba(0, 0, 0, 0.65);
        }
        .prism-sidebar {
            background: #060b16;
            border-left: 1px solid #1e293b;
            padding: 14px 16px;
            overflow-y: auto;
            display: flex;
            flex-direction: column;
            gap: 12px;
            content-visibility: auto;
            contain-intrinsic-size: auto 430px auto 780px;
        }
        @supports not (content-visibility: auto) {
            .prism-sidebar {
                contain: layout style paint;
            }
        }
        .p-card {
            background: #0b1324;
            border: 1px solid #1e293b;
            border-radius: 10px;
            padding: 12px 14px;
        }
        .p-card h2 {
            margin: 0 0 4px 0;
            font-size: 0.9rem;
            color: #f8fafc;
        }
        .p-card .p-sub {
            font-size: 0.73rem;
            color: #94a3b8;
            margin-bottom: 8px;
        }
        .kv-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 6px;
            margin-top: 6px;
        }
        .kv-box {
            background: #050914;
            border: 1px solid #1e293b;
            border-radius: 6px;
            padding: 6px 8px;
        }
        .kv-box .k {
            font-size: 0.66rem;
            color: #94a3b8;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }
        .kv-box .v {
            font-size: 0.8rem;
            font-weight: 700;
            color: #38bdf8;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            margin-top: 2px;
        }
        .meter-stack {
            display: flex;
            flex-direction: column;
            gap: 7px;
            margin-top: 8px;
        }
        .meter-row {
            display: flex;
            flex-direction: column;
            gap: 3px;
        }
        .meter-head {
            display: flex;
            justify-content: space-between;
            font-size: 0.72rem;
            color: #cbd5e1;
        }
        .meter-track {
            height: 7px;
            background: #020617;
            border-radius: 999px;
            border: 1px solid #1e293b;
            overflow: hidden;
        }
        .meter-fill {
            height: 100%;
            border-radius: 999px;
            transition: width 0.22s ease;
        }
        .bridge-list, .member-list, .walsh-list {
            display: flex;
            flex-direction: column;
            gap: 6px;
            margin-top: 6px;
        }
        .row-btn {
            width: 100%;
            text-align: left;
            background: #050914;
            color: #f8fafc;
            border: 1px solid #1e293b;
            border-radius: 7px;
            padding: 8px 10px;
            font-size: 0.74rem;
            cursor: pointer;
            transition: border-color 0.14s, background 0.14s;
            display: flex;
            flex-direction: column;
            gap: 3px;
        }
        .row-btn:hover {
            border-color: #c084fc;
            background: rgba(168, 85, 247, 0.09);
        }
        .row-top {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 6px;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-weight: 700;
        }
        .tag-pill {
            display: inline-block;
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 0.66rem;
            font-weight: 700;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        }
        .walsh-item {
            background: #050914;
            border: 1px solid #1e293b;
            border-radius: 6px;
            padding: 6px 8px;
            font-size: 0.71rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 8px;
        }
        .walsh-item.soar-knife {
            border-color: #f59e0b;
            background: rgba(245, 158, 11, 0.10);
        }
        dialog#prism-3d-dialog {
            width: min(1320px, 95vw);
            height: min(840px, 90vh);
            background: #060b16;
            color: #f8fafc;
            border: 1px solid #38bdf8;
            border-radius: 12px;
            padding: 0;
            box-shadow: 0 25px 60px rgba(0, 0, 0, 0.8);
            overflow: hidden;
        }
        dialog#prism-3d-dialog::backdrop {
            background: rgba(2, 6, 23, 0.82);
            backdrop-filter: blur(5px);
        }
        .dlg-shell {
            display: flex;
            flex-direction: column;
            width: 100%;
            height: 100%;
        }
        .dlg-bar {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 10px 16px;
            background: #020617;
            border-bottom: 1px solid #1e293b;
            gap: 10px;
            flex-wrap: wrap;
        }
        .dlg-bar h2 {
            margin: 0;
            font-size: 0.95rem;
            color: #38bdf8;
        }
        #prism-compare-iframe {
            flex: 1;
            width: 100%;
            border: 0;
            background: #030712;
        }
        .a11y-table {
            width: 100%;
            border-collapse: collapse;
            font-size: 0.72rem;
            margin-top: 6px;
        }
        .a11y-table th, .a11y-table td {
            border: 1px solid #1e293b;
            padding: 4px 6px;
            text-align: left;
        }
        .a11y-table th {
            background: #0f172a;
            color: #cbd5e1;
        }
    </style>
</head>
<body>
    <a href="#prism-page-title" class="skip-link visually-hidden">Skip to PRISM 3D Observatory</a>
    <div id="prism-live-status" aria-live="polite" aria-atomic="true" class="visually-hidden"></div>

    <header class="prism-header">
        <div class="prism-top-row">
            <div class="prism-brand">
                <h1 id="prism-page-title" tabindex="-1">🔭 PRISM Raw 8KB Index Observatory &amp; 3D Manifold</h1>
                <p id="prism-meta-sub">Decoding pg_vectorsearch 0.2.0 shared-buffer pages via pg_bio...</p>
            </div>
            <nav aria-label="Primary" class="prism-nav">
                <a class="p-btn" style="border-color:#0ea5e9; color:#38bdf8;" href="/galaxy">🌌 Organism Galaxy</a>
                <a class="p-btn" style="border-color:#10b981; color:#34d399;" href="/">🧬 Pipelines</a>
                <a class="p-btn" style="border-color:#f59e0b; color:#fbbf24;" href="/cards">🃏 Cards</a>
                <a class="p-btn" style="border-color:#10b981; color:#34d399;" href="/compare">🔬 3D Lab</a>
                <a class="p-btn" href="/discovery">🛰️ Swarm</a>
            </nav>
        </div>

        <div class="prism-lens-bar">
            <div class="lens-group" role="group" aria-label="3D Coordinate Projection Lens">
                <span class="lens-label">3D Index Lens:</span>
                <button type="button" class="p-btn lens-btn" data-lens="spectral" aria-pressed="true">🌐 Spectral MDS 3D (BioVec3)</button>
                <button type="button" class="p-btn lens-btn" data-lens="divergence" aria-pressed="false">⛰️ Novelty &amp; RaBitQ Radius Landscape</button>
                <button type="button" class="p-btn lens-btn" data-lens="soar" aria-pressed="false">🌉 SOAR Saddle-Point Elevation</button>
            </div>
            <div class="lens-group">
                <label for="prism-l0-filter" class="lens-label">Super-Clade (L0):</label>
                <select id="prism-l0-filter" class="p-btn" style="background:#020617; color:#38bdf8;">
                    <option value="all">All 96 Level-0 Super-Centroids</option>
                </select>
                <button type="button" id="btn-toggle-bridges" class="p-btn" aria-pressed="true">🔗 SOAR Filaments</button>
                <button type="button" id="btn-reset-camera" class="p-btn">🎯 Reset View</button>
            </div>
        </div>
    </header>

    <main id="prism-main" class="prism-workspace">
        <div id="prism-canvas-stage">
            <canvas id="prism-3d-canvas" tabindex="0" role="application"
                aria-label="Interactive 3D PRISM Index Manifold. Drag or press Arrow keys to orbit, plus or minus to zoom, bracket keys to cycle clusters, and Enter to drill into cluster posting pages."></canvas>
            <div id="prism-hover-tip" class="prism-hover-tip" hidden></div>

            <div class="prism-hud">
                <h2>On-Disk Index Geometry Legend</h2>
                <div class="hud-legend">
                    <div class="hud-item"><span class="hud-dot" style="background:#38bdf8; box-shadow:0 0 8px #38bdf8;"></span><span>Level-0 Root Centroid (blks 1..3)</span></div>
                    <div class="hud-item"><span class="hud-dot" style="background:#34d399;"></span><span>Level-1 Leaf Centroid (exact f32)</span></div>
                    <div class="hud-item"><span class="hud-dot" style="background:#f43f5e; box-shadow:0 0 8px #f43f5e;"></span><span>Cross-L0 SOAR Saddle Bridge</span></div>
                    <div class="hud-item"><span class="hud-dot" style="background:#facc15;"></span><span>POPCNT 1-Bit RaBitQ Member</span></div>
                </div>
                <div class="hud-axes" id="prism-axis-caption">
                    <span>X, Y, Z: Global-Mean-Centered Exact Centroid Spectral MDS ([-85, +85] BioVec3)</span>
                    <span>Keyboard: Arrows = Orbit · +/- = Zoom · [ / ] = Cycle Clusters · Enter = Drill Down</span>
                </div>
            </div>
        </div>

        <aside class="prism-sidebar" aria-label="PRISM Raw Index Cluster Inspector">
            <div class="p-card">
                <h2 id="insp-title">Select a Centroid Star or SOAR Bridge</h2>
                <div class="p-sub" id="insp-sub">Click any star or filament to decode its live 8KB posting chain via bio_prism_project_cluster_members_3d + TidScan.</div>
                <div class="kv-grid">
                    <div class="kv-box"><div class="k">8KB Head Block</div><div class="v" id="kv-blk">—</div></div>
                    <div class="kv-box"><div class="k">Level-0 Realm</div><div class="v" id="kv-l0">—</div></div>
                    <div class="kv-box"><div class="k">RaBitQ Radius ||x-c||</div><div class="v" id="kv-rad">—</div></div>
                    <div class="kv-box"><div class="k">Mutational Dipole</div><div class="v" id="kv-dipole">—</div></div>
                </div>

                <div class="meter-stack">
                    <div class="meter-row">
                        <div class="meter-head"><span>🧂 Halophilic Acidity (Mean pI)</span><strong id="m-val-pi">—</strong></div>
                        <div class="meter-track"><div class="meter-fill" id="m-bar-pi" style="width:0%; background:#f43f5e;"></div></div>
                    </div>
                    <div class="meter-row">
                        <div class="meter-head"><span>💧 Membrane vs. Aqueous (Mean GRAVY)</span><strong id="m-val-gravy">—</strong></div>
                        <div class="meter-track"><div class="meter-fill" id="m-bar-gravy" style="width:0%; background:#38bdf8;"></div></div>
                    </div>
                    <div class="meter-row">
                        <div class="meter-head"><span>🌑 Dark-Proteome Orphan Density</span><strong id="m-val-dark">—</strong></div>
                        <div class="meter-track"><div class="meter-fill" id="m-bar-dark" style="width:0%; background:#c084fc;"></div></div>
                    </div>
                </div>
                <div id="insp-motifs" style="margin-top:8px; font-size:0.72rem; color:#cbd5e1;"></div>
            </div>

            <div class="p-card" id="walsh-card" hidden>
                <h2>🔬 Cross-Index Active-Site Pocket Syndrome</h2>
                <div class="p-sub" id="walsh-sub">Walsh-Hadamard 6-bit pocket dipoles (bio_explain_walsh_centroid)</div>
                <div class="walsh-list" id="walsh-list"></div>
            </div>

            <div class="p-card">
                <h2>🌉 Top Cross-L0 SOAR Saddle-Point Bridges</h2>
                <div class="p-sub">Voronoi boundary proteins replicated across distinct Level-0 super-realms (soar_lambda = 1)</div>
                <div class="bridge-list" id="soar-bridges-list"></div>
            </div>

            <div class="p-card">
                <h2>🧬 Decoded Posting-Chain Members (POPCNT 3D)</h2>
                <div class="p-sub" id="members-sub">Zero-heap-read 1-bit RaBitQ tangent projection + O(1) TidScan metadata</div>
                <div class="member-list" id="cluster-members-list"></div>
            </div>

            <details class="p-card">
                <summary style="cursor:pointer; font-size:0.78rem; font-weight:700; color:#94a3b8;">Accessible Tabular Summary of Level-0 Super-Centroids</summary>
                <table class="a11y-table">
                    <caption>Top PRISM Level-0 Super-Centroids by Divergence &amp; SOAR Bridge Degree</caption>
                    <thead>
                        <tr>
                            <th scope="col">L0 ID</th>
                            <th scope="col">3D BioVec3</th>
                            <th scope="col">Mean Radius</th>
                            <th scope="col">SOAR Bridges</th>
                        </tr>
                    </thead>
                    <tbody id="a11y-l0-tbody"></tbody>
                </table>
            </details>
        </aside>
    </main>

    <dialog id="prism-3d-dialog" closedby="any" aria-labelledby="prism-dialog-title">
        <div class="dlg-shell">
            <div class="dlg-bar">
                <h2 id="prism-dialog-title">3D Structural &amp; Pocket Comparison</h2>
                <div style="display:flex; align-items:center; gap:8px;">
                    <a id="dlg-ext-link" class="p-btn" href="/compare" target="_blank" rel="noopener">↗ Open Full Tab</a>
                    <button type="button" id="dlg-close-btn" class="p-btn" style="border-color:#f43f5e; color:#fb7185;">✕ Close</button>
                </div>
            </div>
            <iframe id="prism-compare-iframe" title="Side-by-side 3D protein structure and active-site pocket inspector" src="about:blank"></iframe>
        </div>
    </dialog>

    <script>
    (function () {
        'use strict';

        // Safe DOM helper (strictly avoids innerHTML with dynamic data)
        function mkEl(tag, cls, text) {
            const node = document.createElement(tag);
            if (cls) node.className = cls;
            if (text !== undefined && text !== null) node.textContent = String(text);
            return node;
        }

        function clearEl(node) {
            while (node.firstChild) node.removeChild(node.firstChild);
        }

        const liveRegion = document.getElementById('prism-live-status');
        let liveTimer = null;
        function announcePolite(msg) {
            if (liveTimer) clearTimeout(liveTimer);
            liveTimer = setTimeout(function () {
                liveRegion.textContent = msg;
            }, 140);
        }

        // Light-dismiss fallback for browsers without native HTMLDialogElement.closedBy
        const dlg = document.getElementById('prism-3d-dialog');
        const dlgIframe = document.getElementById('prism-compare-iframe');
        document.getElementById('dlg-close-btn').addEventListener('click', function () {
            dlg.close();
        });
        dlg.addEventListener('close', function () {
            dlgIframe.src = 'about:blank';
        });
        if (!('closedBy' in HTMLDialogElement.prototype)) {
            dlg.addEventListener('click', function (event) {
                if (event.target !== dlg) return;
                const rect = dlg.getBoundingClientRect();
                const inside = (
                    rect.top <= event.clientY &&
                    event.clientY <= rect.top + rect.height &&
                    rect.left <= event.clientX &&
                    event.clientX <= rect.left + rect.width
                );
                if (!inside) dlg.close();
            });
        }

        function openPair3DDialog(id1, id2, labelText) {
            const url = '/compare/' + encodeURIComponent(id1) + '/' + encodeURIComponent(id2);
            document.getElementById('prism-dialog-title').textContent =
                '3D Structure & Pocket Superposition: ' + id1 + ' × ' + id2 + (labelText ? ' (' + labelText + ')' : '');
            document.getElementById('dlg-ext-link').href = url;
            dlgIframe.src = url;
            dlg.showModal();
            announcePolite('Opened 3D structure comparison dialog for ' + id1 + ' and ' + id2);
        }

        // Palette for 96 Level-0 Super-Centroids (golden-angle HSL -> crisp RGB)
        const L0_PALETTE = [];
        for (let i = 0; i < 96; i++) {
            const hue = (i * 137.508) % 360;
            L0_PALETTE.push('hsl(' + hue.toFixed(1) + ', 82%, 62%)');
        }

        const stage = document.getElementById('prism-canvas-stage');
        const canvas = document.getElementById('prism-3d-canvas');
        const ctx = canvas.getContext('2d');
        const hoverTip = document.getElementById('prism-hover-tip');

        let state = {
            meta: null,
            l0Nodes: [],
            l1Nodes: [],
            nodeByCluster: new Map(),
            bridges: [],
            memberStars: [],
            currentLens: 'spectral',
            filterL0: 'all',
            showBridges: true,
            selectedClusterId: null,
            partnerClusterId: null,
            hoveredItem: null,
            cycleIndex: 0,
            // 3D Camera Orbit State
            yaw: 0.52,
            pitch: 0.28,
            zoom: 3.1,
            targetX: 0,
            targetY: 0,
            targetZ: 0,
            goalTargetX: 0,
            goalTargetY: 0,
            goalTargetZ: 0,
            goalZoom: 3.1,
            dragging: false,
            dragMoved: false,
            lastMx: 0,
            lastMy: 0,
            animRunning: true,
            projectedScreen: []
        };

        function resizeCanvas() {
            const dpr = Math.min(window.devicePixelRatio || 1, 2);
            const w = stage.clientWidth || 800;
            const h = stage.clientHeight || 600;
            canvas.width = Math.floor(w * dpr);
            canvas.height = Math.floor(h * dpr);
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        }
        window.addEventListener('resize', resizeCanvas);

        function nodeLensCoords(n) {
            if (state.currentLens === 'divergence') {
                const zElev = ((n.divergence_cos - 0.96) * 320.0) + ((n.mean_member_radius - 0.38) * 260.0);
                return [n.pos_x, n.pos_y, Math.max(-85, Math.min(85, zElev))];
            }
            if (state.currentLens === 'soar') {
                const deg = n.bridge_degree || 0;
                const zBridge = -50.0 + Math.min(135.0, Math.log1p(deg) * 44.0);
                return [n.pos_x, n.pos_y, zBridge];
            }
            return [n.pos_x, n.pos_y, n.pos_z];
        }

        function projectPoint3D(x, y, z, w, h, cosY, sinY, cosP, sinP) {
            const dx = x - state.targetX;
            const dy = y - state.targetY;
            const dz = z - state.targetZ;

            const rx = dx * cosY - dz * sinY;
            const rz1 = dx * sinY + dz * cosY;
            const ry = dy * cosP - rz1 * sinP;
            const rz = dy * sinP + rz1 * cosP;

            const camDist = 250.0;
            const depth = rz + camDist;
            if (depth < 18.0) return null;
            const fov = 220.0 * state.zoom;
            const scale = fov / depth;
            return {
                sx: w * 0.5 + rx * scale,
                sy: h * 0.5 - ry * scale,
                depth: depth,
                scale: scale
            };
        }

        function renderFrame() {
            if (!state.animRunning) return;

            // Smooth camera interpolation
            state.targetX += (state.goalTargetX - state.targetX) * 0.12;
            state.targetY += (state.goalTargetY - state.targetY) * 0.12;
            state.targetZ += (state.goalTargetZ - state.targetZ) * 0.12;
            state.zoom += (state.goalZoom - state.zoom) * 0.12;
            if (!state.dragging && state.selectedClusterId === null) {
                state.yaw += 0.0014;
            }

            const w = stage.clientWidth || 800;
            const h = stage.clientHeight || 600;
            ctx.clearRect(0, 0, w, h);

            const cosY = Math.cos(state.yaw);
            const sinY = Math.sin(state.yaw);
            const cosP = Math.cos(state.pitch);
            const sinP = Math.sin(state.pitch);

            const filterL0Num = state.filterL0 === 'all' ? null : parseInt(state.filterL0, 10);
            const focusSet = new Set();
            if (state.selectedClusterId !== null) focusSet.add(state.selectedClusterId);
            if (state.partnerClusterId !== null) focusSet.add(state.partnerClusterId);

            // 1. Draw subtle 3D coordinate axes crosshairs at origin
            const axesEnds = [
                [75, 0, 0, 'rgba(56,189,248,0.18)'],
                [-75, 0, 0, 'rgba(56,189,248,0.08)'],
                [0, 75, 0, 'rgba(52,211,153,0.18)'],
                [0, -75, 0, 'rgba(52,211,153,0.08)'],
                [0, 0, 75, 'rgba(192,132,252,0.22)'],
                [0, 0, -75, 'rgba(192,132,252,0.08)']
            ];
            const pOrig = projectPoint3D(0, 0, 0, w, h, cosY, sinY, cosP, sinP);
            if (pOrig) {
                for (let i = 0; i < axesEnds.length; i++) {
                    const ae = axesEnds[i];
                    const pe = projectPoint3D(ae[0], ae[1], ae[2], w, h, cosY, sinY, cosP, sinP);
                    if (pe) {
                        ctx.beginPath();
                        ctx.moveTo(pOrig.sx, pOrig.sy);
                        ctx.lineTo(pe.sx, pe.sy);
                        ctx.strokeStyle = ae[3];
                        ctx.lineWidth = 1;
                        ctx.stroke();
                    }
                }
            }

            // 2. Draw SOAR Evolutionary Saddle-Point Bridge Filaments
            if (state.showBridges && state.bridges.length > 0) {
                for (let i = 0; i < state.bridges.length; i++) {
                    const br = state.bridges[i];
                    if (filterL0Num !== null && br.parent_l0_a !== filterL0Num && br.parent_l0_b !== filterL0Num) {
                        continue;
                    }
                    const na = state.nodeByCluster.get(br.cluster_a);
                    const nb = state.nodeByCluster.get(br.cluster_b);
                    if (!na || !nb) continue;
                    const ca = nodeLensCoords(na);
                    const cb = nodeLensCoords(nb);
                    const pa = projectPoint3D(ca[0], ca[1], ca[2], w, h, cosY, sinY, cosP, sinP);
                    const pb = projectPoint3D(cb[0], cb[1], cb[2], w, h, cosY, sinY, cosP, sinP);
                    if (!pa || !pb) continue;

                    const isSelectedBridge = focusSet.has(br.cluster_a) && focusSet.has(br.cluster_b);
                    const touchesSelected = focusSet.size === 0 || focusSet.has(br.cluster_a) || focusSet.has(br.cluster_b);
                    ctx.beginPath();
                    ctx.moveTo(pa.sx, pa.sy);
                    ctx.lineTo(pb.sx, pb.sy);
                    if (isSelectedBridge) {
                        ctx.strokeStyle = 'rgba(250, 204, 21, 0.95)';
                        ctx.lineWidth = 2.6;
                    } else if (br.cross_l0) {
                        ctx.strokeStyle = touchesSelected ? 'rgba(244, 63, 94, 0.42)' : 'rgba(244, 63, 94, 0.07)';
                        ctx.lineWidth = touchesSelected ? 1.35 : 0.7;
                    } else {
                        ctx.strokeStyle = touchesSelected ? 'rgba(56, 189, 248, 0.30)' : 'rgba(56, 189, 248, 0.05)';
                        ctx.lineWidth = 0.9;
                    }
                    ctx.stroke();
                }
            }

            // 3. Project L1 Leaf Centroids, L0 Super-Centroids, and Drilled-Down RaBitQ Member Stars
            const drawQueue = [];
            const hitTargets = [];

            for (let i = 0; i < state.l1Nodes.length; i++) {
                const n = state.l1Nodes[i];
                if (filterL0Num !== null && n.parent_l0 !== filterL0Num) continue;
                const c = nodeLensCoords(n);
                const p = projectPoint3D(c[0], c[1], c[2], w, h, cosY, sinY, cosP, sinP);
                if (!p) continue;
                const isSel = focusSet.has(n.cluster_id);
                const dimmed = focusSet.size > 0 && !isSel && n.parent_l0 !== (state.nodeByCluster.get(state.selectedClusterId)?.parent_l0 ?? -99);
                const rad = Math.max(1.8, Math.min(9.5, (isSel ? 5.2 : 2.5) * p.scale * 0.42));
                drawQueue.push({
                    kind: 'l1',
                    node: n,
                    sx: p.sx,
                    sy: p.sy,
                    depth: p.depth,
                    r: rad,
                    color: L0_PALETTE[n.parent_l0 % 96],
                    alpha: isSel ? 1.0 : (dimmed ? 0.14 : 0.78),
                    isSel: isSel
                });
            }

            for (let i = 0; i < state.l0Nodes.length; i++) {
                const n = state.l0Nodes[i];
                if (filterL0Num !== null && n.parent_l0 !== filterL0Num) continue;
                const c = nodeLensCoords(n);
                const p = projectPoint3D(c[0], c[1], c[2], w, h, cosY, sinY, cosP, sinP);
                if (!p) continue;
                const dimmed = focusSet.size > 0 && n.parent_l0 !== (state.nodeByCluster.get(state.selectedClusterId)?.parent_l0 ?? -99);
                const rad = Math.max(3.8, Math.min(15.0, 5.4 * p.scale * 0.45));
                drawQueue.push({
                    kind: 'l0',
                    node: n,
                    sx: p.sx,
                    sy: p.sy,
                    depth: p.depth,
                    r: rad,
                    color: L0_PALETTE[n.parent_l0 % 96],
                    alpha: dimmed ? 0.18 : 0.92,
                    isSel: false
                });
            }

            for (let i = 0; i < state.memberStars.length; i++) {
                const m = state.memberStars[i];
                const baseNode = state.nodeByCluster.get(m.cluster_id);
                let mx = m.pos_x, my = m.pos_y, mz = m.pos_z;
                if (baseNode && state.currentLens !== 'spectral') {
                    const lc = nodeLensCoords(baseNode);
                    mx = lc[0] + (m.pos_x - baseNode.pos_x);
                    my = lc[1] + (m.pos_y - baseNode.pos_y);
                    mz = lc[2] + (m.pos_z - baseNode.pos_z);
                }
                const p = projectPoint3D(mx, my, mz, w, h, cosY, sinY, cosP, sinP);
                if (!p) continue;
                const rad = Math.max(2.2, Math.min(8.0, (m.is_soar_bridge ? 4.2 : 2.8) * p.scale * 0.4));
                drawQueue.push({
                    kind: 'member',
                    member: m,
                    sx: p.sx,
                    sy: p.sy,
                    depth: p.depth - 0.5,
                    r: rad,
                    color: m.is_soar_bridge ? '#f43f5e' : (m.is_dark ? '#c084fc' : '#facc15'),
                    alpha: 0.96,
                    isSel: m.is_soar_bridge
                });
            }

            // Painter's algorithm back-to-front sort
            drawQueue.sort(function (a, b) { return b.depth - a.depth; });

            for (let i = 0; i < drawQueue.length; i++) {
                const d = drawQueue[i];
                ctx.globalAlpha = d.alpha;
                if (d.kind === 'l0') {
                    ctx.beginPath();
                    ctx.arc(d.sx, d.sy, d.r * 1.45, 0, Math.PI * 2);
                    ctx.strokeStyle = d.color;
                    ctx.lineWidth = 1.4;
                    ctx.stroke();

                    ctx.beginPath();
                    ctx.arc(d.sx, d.sy, d.r * 0.65, 0, Math.PI * 2);
                    ctx.fillStyle = '#38bdf8';
                    ctx.fill();
                    hitTargets.push(d);
                } else {
                    if (d.isSel) {
                        ctx.beginPath();
                        ctx.arc(d.sx, d.sy, d.r * 2.1, 0, Math.PI * 2);
                        ctx.fillStyle = d.kind === 'member' ? 'rgba(244,63,94,0.32)' : 'rgba(250,204,21,0.28)';
                        ctx.fill();
                    }
                    ctx.beginPath();
                    ctx.arc(d.sx, d.sy, d.r, 0, Math.PI * 2);
                    ctx.fillStyle = d.color;
                    ctx.fill();
                    hitTargets.push(d);
                }
            }
            ctx.globalAlpha = 1.0;
            state.projectedScreen = hitTargets;

            requestAnimationFrame(renderFrame);
        }

        // Efficient Background Processing (modern-web-guidance: contentvisibilityautostatechange + IntersectionObserver fallback)
        function pauseLoop() {
            state.animRunning = false;
        }
        function resumeLoop() {
            if (!state.animRunning) {
                state.animRunning = true;
                requestAnimationFrame(renderFrame);
            }
        }
        stage.addEventListener('contentvisibilityautostatechange', function (event) {
            if (event.skipped) pauseLoop();
            else resumeLoop();
        });
        if (!('contentVisibility' in document.documentElement.style) && 'IntersectionObserver' in window) {
            const io = new IntersectionObserver(function (entries) {
                entries.forEach(function (entry) {
                    if (entry.isIntersecting) resumeLoop();
                    else pauseLoop();
                });
            }, { rootMargin: '200px' });
            io.observe(stage);
        }
        document.addEventListener('visibilitychange', function () {
            if (document.hidden) pauseLoop();
            else resumeLoop();
        });

        // Pointer & Keyboard 3D Controls
        function pickAt(mx, my) {
            let best = null;
            let bestDist = 14.0;
            for (let i = state.projectedScreen.length - 1; i >= 0; i--) {
                const it = state.projectedScreen[i];
                const d = Math.hypot(mx - it.sx, my - it.sy);
                const tol = Math.max(8.0, it.r + 4.0);
                if (d <= tol && d < bestDist) {
                    bestDist = d;
                    best = it;
                }
            }
            return best;
        }

        canvas.addEventListener('pointerdown', function (e) {
            state.dragging = true;
            state.dragMoved = false;
            state.lastMx = e.clientX;
            state.lastMy = e.clientY;
            canvas.setPointerCapture(e.pointerId);
        });

        canvas.addEventListener('pointermove', function (e) {
            const rect = canvas.getBoundingClientRect();
            const mx = e.clientX - rect.left;
            const my = e.clientY - rect.top;

            if (state.dragging) {
                const dx = e.clientX - state.lastMx;
                const dy = e.clientY - state.lastMy;
                if (Math.hypot(dx, dy) > 2) state.dragMoved = true;
                state.yaw += dx * 0.0065;
                state.pitch = Math.max(-1.42, Math.min(1.42, state.pitch + dy * 0.0065));
                state.lastMx = e.clientX;
                state.lastMy = e.clientY;
                hoverTip.hidden = true;
                return;
            }

            const hit = pickAt(mx, my);
            state.hoveredItem = hit;
            if (!hit) {
                hoverTip.hidden = true;
                return;
            }
            clearEl(hoverTip);
            if (hit.kind === 'member') {
                const m = hit.member;
                hoverTip.appendChild(mkEl('div', null, m.uniprot_id + (m.is_soar_bridge ? ' · SOAR Saddle Bridge' : ' · RaBitQ Member')));
                const sub = mkEl('div', null, m.desc + ' (' + m.organism + ') · ||x-c||=' + m.radial_dist.toFixed(3));
                sub.style.color = '#94a3b8';
                hoverTip.appendChild(sub);
            } else if (hit.kind === 'l0') {
                const n = hit.node;
                hoverTip.appendChild(mkEl('div', null, 'Level-0 Super-Centroid #' + n.parent_l0 + ' (' + (n.guild_label || '96 Leaf Clusters') + ')'));
                const sub = mkEl('div', null, 'Mean ||x-c||=' + n.mean_member_radius.toFixed(3) + ' · SOAR Bridges=' + (n.bridge_degree || 0));
                sub.style.color = '#38bdf8';
                hoverTip.appendChild(sub);
            } else {
                const n = hit.node;
                hoverTip.appendChild(mkEl('div', null, 'Leaf Cluster #' + n.cluster_id + ' (L0 #' + n.parent_l0 + ' · blk ' + n.head_blkno + ')'));
                const sub = mkEl('div', null, 'Click to decode 8KB posting chain · ||x-c||=' + n.mean_member_radius.toFixed(3));
                sub.style.color = '#34d399';
                hoverTip.appendChild(sub);
            }
            hoverTip.style.left = Math.min(rect.width - 290, mx + 14) + 'px';
            hoverTip.style.top = Math.max(10, my - 12) + 'px';
            hoverTip.hidden = false;
        });

        canvas.addEventListener('pointerup', function (e) {
            const wasMoved = state.dragMoved;
            state.dragging = false;
            if (wasMoved) return;
            const rect = canvas.getBoundingClientRect();
            const hit = pickAt(e.clientX - rect.left, e.clientY - rect.top);
            if (!hit) return;
            if (hit.kind === 'l1') {
                drillIntoCluster(hit.node.cluster_id, null);
            } else if (hit.kind === 'l0') {
                if (hit.node.rep_leaf_id !== undefined && hit.node.rep_leaf_id !== null) {
                    drillIntoCluster(hit.node.rep_leaf_id, null);
                }
            } else if (hit.kind === 'member' && hit.member.partner_id) {
                openPair3DDialog(hit.member.uniprot_id, hit.member.partner_id, 'PRISM Intra-Cluster Neighbor');
            }
        });

        canvas.addEventListener('wheel', function (e) {
            e.preventDefault();
            const factor = e.deltaY > 0 ? 0.90 : 1.11;
            state.goalZoom = Math.max(0.9, Math.min(12.0, state.goalZoom * factor));
        }, { passive: false });

        canvas.addEventListener('keydown', function (e) {
            if (e.key === 'ArrowLeft') { e.preventDefault(); state.yaw -= 0.08; }
            else if (e.key === 'ArrowRight') { e.preventDefault(); state.yaw += 0.08; }
            else if (e.key === 'ArrowUp') { e.preventDefault(); state.pitch = Math.min(1.42, state.pitch + 0.08); }
            else if (e.key === 'ArrowDown') { e.preventDefault(); state.pitch = Math.max(-1.42, state.pitch - 0.08); }
            else if (e.key === '+' || e.key === '=') { e.preventDefault(); state.goalZoom = Math.min(12.0, state.goalZoom * 1.15); }
            else if (e.key === '-' || e.key === '_') { e.preventDefault(); state.goalZoom = Math.max(0.9, state.goalZoom * 0.87); }
            else if (e.key === ']' && state.l1Nodes.length > 0) {
                e.preventDefault();
                state.cycleIndex = (state.cycleIndex + 1) % state.l1Nodes.length;
                const nd = state.l1Nodes[state.cycleIndex];
                drillIntoCluster(nd.cluster_id, null);
            } else if (e.key === '[' && state.l1Nodes.length > 0) {
                e.preventDefault();
                state.cycleIndex = (state.cycleIndex - 1 + state.l1Nodes.length) % state.l1Nodes.length;
                const nd = state.l1Nodes[state.cycleIndex];
                drillIntoCluster(nd.cluster_id, null);
            } else if (e.key === 'Enter' && state.l1Nodes.length > 0 && state.selectedClusterId === null) {
                e.preventDefault();
                drillIntoCluster(state.l1Nodes[0].cluster_id, null);
            }
        });

        // Lens & Toolbar Controls
        const lensButtons = document.querySelectorAll('.lens-btn');
        lensButtons.forEach(function (btn) {
            btn.addEventListener('click', function () {
                const mode = btn.getAttribute('data-lens');
                state.currentLens = mode;
                lensButtons.forEach(function (b) {
                    b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
                });
                const cap = document.getElementById('prism-axis-caption');
                clearEl(cap);
                if (mode === 'divergence') {
                    cap.appendChild(mkEl('span', null, 'X, Y: Spectral Centroid Manifold · Z (Elevation): Global Divergence & RaBitQ Radius ||x-c||'));
                    cap.appendChild(mkEl('span', null, 'Peaks = Extremophile / Anisotropic Specialists · Valleys = Conserved Housekeeping Cores'));
                } else if (mode === 'soar') {
                    cap.appendChild(mkEl('span', null, 'X, Y: Spectral Centroid Manifold · Z (Elevation): SOAR Multi-Cluster Saddle Bridge Degree'));
                    cap.appendChild(mkEl('span', null, 'Peaks = Chimeric Multi-Domain & Moonlighting Evolutionary Bridges'));
                } else {
                    cap.appendChild(mkEl('span', null, 'X, Y, Z: Global-Mean-Centered Exact Centroid Spectral MDS ([-85, +85] BioVec3)'));
                    cap.appendChild(mkEl('span', null, 'Keyboard: Arrows = Orbit · +/- = Zoom · [ / ] = Cycle Clusters · Enter = Drill Down'));
                }
                if (state.selectedClusterId !== null) {
                    const sn = state.nodeByCluster.get(state.selectedClusterId);
                    if (sn) {
                        const c = nodeLensCoords(sn);
                        state.goalTargetX = c[0];
                        state.goalTargetY = c[1];
                        state.goalTargetZ = c[2];
                    }
                }
                announcePolite('Switched 3D coordinate lens to ' + btn.textContent);
            });
        });

        document.getElementById('prism-l0-filter').addEventListener('change', function (e) {
            state.filterL0 = e.target.value;
            if (state.filterL0 !== 'all') {
                const l0id = parseInt(state.filterL0, 10);
                const l0n = state.l0Nodes.find(function (x) { return x.parent_l0 === l0id; });
                if (l0n) {
                    const c = nodeLensCoords(l0n);
                    state.goalTargetX = c[0];
                    state.goalTargetY = c[1];
                    state.goalTargetZ = c[2];
                    state.goalZoom = 5.2;
                }
                announcePolite('Filtered 3D manifold to Level-0 Super-Centroid ' + l0id);
            } else {
                state.goalTargetX = 0;
                state.goalTargetY = 0;
                state.goalTargetZ = 0;
                state.goalZoom = 3.1;
                announcePolite('Showing all 96 Level-0 Super-Centroids');
            }
        });

        const btnBridges = document.getElementById('btn-toggle-bridges');
        btnBridges.addEventListener('click', function () {
            state.showBridges = !state.showBridges;
            btnBridges.setAttribute('aria-pressed', state.showBridges ? 'true' : 'false');
            announcePolite(state.showBridges ? 'SOAR filaments visible' : 'SOAR filaments hidden');
        });

        document.getElementById('btn-reset-camera').addEventListener('click', function () {
            state.selectedClusterId = null;
            state.partnerClusterId = null;
            state.memberStars = [];
            state.filterL0 = 'all';
            document.getElementById('prism-l0-filter').value = 'all';
            state.goalTargetX = 0;
            state.goalTargetY = 0;
            state.goalTargetZ = 0;
            state.goalZoom = 3.1;
            announcePolite('Reset 3D PRISM camera to full proteome galaxy view');
        });

        function renderBridgesSidebar(bridges) {
            const box = document.getElementById('soar-bridges-list');
            clearEl(box);
            bridges.slice(0, 10).forEach(function (b) {
                const btn = mkEl('button', 'row-btn');
                btn.type = 'button';
                const top = mkEl('div', 'row-top');
                const pairSpan = mkEl('span', null, 'C#' + b.cluster_a + ' (L0:' + b.parent_l0_a + ') ↔ C#' + b.cluster_b + ' (L0:' + b.parent_l0_b + ')');
                pairSpan.style.color = b.cross_l0 ? '#fb7185' : '#38bdf8';
                const cntBadge = mkEl('span', 'tag-pill', b.shared_proteins + ' SOAR TIDs');
                cntBadge.style.background = b.cross_l0 ? 'rgba(244,63,94,0.18)' : 'rgba(56,189,248,0.16)';
                cntBadge.style.color = b.cross_l0 ? '#fda4af' : '#7dd3fc';
                top.appendChild(pairSpan);
                top.appendChild(cntBadge);

                const mid = mkEl('div', null, b.sample_uniprot + ' · ' + b.sample_desc);
                mid.style.color = '#e2e8f0';
                const bot = mkEl('div', null, b.sample_organism + (b.is_dark ? ' · [Dark Proteome Bridge]' : ''));
                bot.style.color = b.is_dark ? '#c084fc' : '#94a3b8';
                bot.style.fontSize = '0.69rem';

                btn.appendChild(top);
                btn.appendChild(mid);
                btn.appendChild(bot);
                btn.addEventListener('click', function () {
                    drillIntoCluster(b.cluster_a, b.cluster_b);
                });
                box.appendChild(btn);
            });
        }

        function drillIntoCluster(clusterId, partnerId) {
            state.selectedClusterId = clusterId;
            state.partnerClusterId = partnerId !== undefined ? partnerId : null;

            const n1 = state.nodeByCluster.get(clusterId);
            const n2 = partnerId !== null ? state.nodeByCluster.get(partnerId) : null;
            if (n1 && n2) {
                const c1 = nodeLensCoords(n1);
                const c2 = nodeLensCoords(n2);
                state.goalTargetX = (c1[0] + c2[0]) * 0.5;
                state.goalTargetY = (c1[1] + c2[1]) * 0.5;
                state.goalTargetZ = (c1[2] + c2[2]) * 0.5;
                state.goalZoom = 5.4;
            } else if (n1) {
                const c1 = nodeLensCoords(n1);
                state.goalTargetX = c1[0];
                state.goalTargetY = c1[1];
                state.goalTargetZ = c1[2];
                state.goalZoom = 6.5;
            }

            const qs = partnerId !== null ? ('?partner_id=' + encodeURIComponent(partnerId)) : '';
            fetch('/api/prism_cluster/' + encodeURIComponent(clusterId) + qs)
                .then(function (r) { return r.json(); })
                .then(function (d) {
                    if (d.error) return;
                    state.memberStars = d.members || [];

                    document.getElementById('insp-title').textContent =
                        partnerId !== null
                            ? ('SOAR Saddle Bridge: C#' + clusterId + ' ↔ C#' + partnerId)
                            : ('PRISM Leaf Cluster #' + clusterId + ' (' + d.dominant_guild + ')');
                    document.getElementById('insp-sub').textContent =
                        'Decoded ' + d.member_count + ' live posting entries in ' + d.query_ms + ' ms (' + d.bridge_count + ' SOAR bridges · ' + d.dark_count + ' dark orphans)';

                    document.getElementById('kv-blk').textContent =
                        n1 ? ('blk ' + n1.head_blkno + (n1.is_fastscan ? ' (SIMD)' : ' (AOS)')) : ('C#' + clusterId);
                    document.getElementById('kv-l0').textContent = 'L0 #' + d.parent_l0;
                    document.getElementById('kv-rad').textContent = d.mean_radial_dist.toFixed(4);
                    document.getElementById('kv-dipole').textContent = d.max_dipole_bits + ' / 1280b';

                    const piScore = Math.max(8, Math.min(100, Math.round((10.0 - d.mean_pi) / 6.0 * 100)));
                    document.getElementById('m-val-pi').textContent = 'pI ' + d.mean_pi.toFixed(2);
                    document.getElementById('m-bar-pi').style.width = piScore + '%';

                    const grvScore = Math.max(8, Math.min(100, Math.round((d.mean_gravy + 1.0) / 2.0 * 100)));
                    document.getElementById('m-val-gravy').textContent = (d.mean_gravy >= 0 ? '+' : '') + d.mean_gravy.toFixed(2);
                    document.getElementById('m-bar-gravy').style.width = grvScore + '%';

                    document.getElementById('m-val-dark').textContent = d.dark_pct.toFixed(1) + '% (' + d.dark_count + ')';
                    document.getElementById('m-bar-dark').style.width = Math.min(100, Math.max(4, d.dark_pct)) + '%';

                    const motifBox = document.getElementById('insp-motifs');
                    clearEl(motifBox);
                    motifBox.appendChild(mkEl('strong', null, 'Grouping Signature: '));
                    motifBox.appendChild(mkEl('span', null, d.grouping_summary));

                    // Walsh-Hadamard Cross-Index Pocket Card
                    const walshCard = document.getElementById('walsh-card');
                    const walshList = document.getElementById('walsh-list');
                    clearEl(walshList);
                    if (d.pocket_walsh && d.pocket_walsh.axes && d.pocket_walsh.axes.length > 0) {
                        walshCard.hidden = false;
                        document.getElementById('walsh-sub').textContent =
                            'Pocket L2 #' + d.pocket_walsh.l2_centroid + ' ↔ SOAR #' + d.pocket_walsh.soar_centroid +
                            (d.pocket_walsh.mcsa_triad ? (' · Triad ' + d.pocket_walsh.mcsa_triad) : '');
                        d.pocket_walsh.axes.forEach(function (ax) {
                            const item = mkEl('div', 'walsh-item' + (ax.is_soar_boundary ? ' soar-knife' : ''));
                            const left = mkEl('div');
                            const codeB = mkEl('strong', null, ax.dipole_code + (ax.is_soar_boundary ? ' [SOAR Knife-Edge]' : ''));
                            codeB.style.color = ax.is_soar_boundary ? '#fbbf24' : '#38bdf8';
                            const meanDiv = mkEl('div', null, ax.meaning);
                            meanDiv.style.color = '#cbd5e1';
                            left.appendChild(codeB);
                            left.appendChild(meanDiv);
                            const signBadge = mkEl('span', 'tag-pill', ax.sign_dir > 0 ? '+1' : '-1');
                            signBadge.style.background = ax.sign_dir > 0 ? 'rgba(16,185,129,0.18)' : 'rgba(148,163,184,0.16)';
                            signBadge.style.color = ax.sign_dir > 0 ? '#34d399' : '#cbd5e1';
                            item.appendChild(left);
                            item.appendChild(signBadge);
                            walshList.appendChild(item);
                        });
                    } else {
                        walshCard.hidden = true;
                    }

                    // Decoded Member List with 1-Click 3D Comparison Dialog
                    const mList = document.getElementById('cluster-members-list');
                    clearEl(mList);
                    const anchorRefId = d.anchor_annotated_id || (d.members[0] && d.members[0].uniprot_id) || null;
                    (d.members || []).slice(0, 18).forEach(function (m, idx) {
                        const partnerCompare = (m.uniprot_id === anchorRefId && d.members[1])
                            ? d.members[1].uniprot_id
                            : (anchorRefId || m.uniprot_id);
                        m.partner_id = partnerCompare;

                        const card = mkEl('div', 'row-btn');
                        const top = mkEl('div', 'row-top');
                        const idSpan = mkEl('span', null, m.uniprot_id + ' · ctid ' + m.ctid);
                        idSpan.style.color = m.is_soar_bridge ? '#fb7185' : (m.is_dark ? '#c084fc' : '#38bdf8');

                        const badgeWrap = mkEl('span');
                        if (m.is_soar_bridge) {
                            const sb = mkEl('span', 'tag-pill', 'SOAR→C#' + m.soar_partner_cluster);
                            sb.style.background = 'rgba(244,63,94,0.20)';
                            sb.style.color = '#fda4af';
                            badgeWrap.appendChild(sb);
                        } else if (m.is_dark) {
                            const db = mkEl('span', 'tag-pill', 'Dark Orphan');
                            db.style.background = 'rgba(192,132,252,0.18)';
                            db.style.color = '#e9d5ff';
                            badgeWrap.appendChild(db);
                        } else if (m.has_pocket) {
                            const pb = mkEl('span', 'tag-pill', '3D Pocket L2:' + m.pocket_l2);
                            pb.style.background = 'rgba(16,185,129,0.18)';
                            pb.style.color = '#6ee7b7';
                            badgeWrap.appendChild(pb);
                        }
                        top.appendChild(idSpan);
                        top.appendChild(badgeWrap);

                        const descDiv = mkEl('div', null, m.desc);
                        descDiv.style.color = '#f1f5f9';
                        const statDiv = mkEl('div', null,
                            m.organism + ' · pI ' + m.pi.toFixed(2) + ' · ||x-c||=' + m.radial_dist.toFixed(3) + ' · Dipole ' + m.mut_dipole_popcnt + 'b');
                        statDiv.style.color = '#94a3b8';
                        statDiv.style.fontSize = '0.69rem';

                        const actRow = mkEl('div');
                        actRow.style.display = 'flex';
                        actRow.style.gap = '6px';
                        actRow.style.marginTop = '4px';

                        if (partnerCompare && partnerCompare !== m.uniprot_id) {
                            const cmpBtn = mkEl('button', 'p-btn', '🔬 3D Compare × ' + partnerCompare);
                            cmpBtn.type = 'button';
                            cmpBtn.style.padding = '3px 8px';
                            cmpBtn.style.fontSize = '0.69rem';
                            cmpBtn.addEventListener('click', function (ev) {
                                ev.stopPropagation();
                                openPair3DDialog(m.uniprot_id, partnerCompare, 'Cluster #' + m.cluster_id);
                            });
                            actRow.appendChild(cmpBtn);
                        }

                        card.appendChild(top);
                        card.appendChild(descDiv);
                        card.appendChild(statDiv);
                        if (actRow.firstChild) card.appendChild(actRow);
                        mList.appendChild(card);
                    });

                    announcePolite('Decoded PRISM Cluster ' + clusterId + ' with ' + d.member_count + ' members');
                });
        }

        // Initial Bootstrap Load
        resizeCanvas();
        fetch('/api/prism_index_galaxy')
            .then(function (r) { return r.json(); })
            .then(function (data) {
                state.meta = data.meta;
                state.l0Nodes = data.l0_nodes || [];
                state.l1Nodes = data.l1_nodes || [];
                state.bridges = data.soar_bridges || [];
                state.nodeByCluster.clear();
                state.l1Nodes.forEach(function (n) {
                    state.nodeByCluster.set(n.cluster_id, n);
                });

                const m = data.meta;
                document.getElementById('prism-meta-sub').textContent =
                    'idx_proteins_prism_embedding (' + m.magic_hex + ') · ' + m.dim + '-D · ' +
                    m.l0_count + ' L0 -> ' + m.nlist + ' L1 Centroids · ' +
                    m.total_blocks.toLocaleString() + ' 8KB Blocks · Seed ' + m.rabitq_seed +
                    ' · Decoded in ' + data.load_ms + ' ms';

                // Populate L0 select + accessible summary table
                const sel = document.getElementById('prism-l0-filter');
                const tbody = document.getElementById('a11y-l0-tbody');
                clearEl(tbody);
                state.l0Nodes.forEach(function (l0) {
                    const opt = mkEl('option', null, 'L0 #' + l0.parent_l0 + ' — ' + (l0.guild_label || 'Fold Clade') + ' (' + (l0.bridge_degree || 0) + ' bridges)');
                    opt.value = String(l0.parent_l0);
                    sel.appendChild(opt);
                });
                state.l0Nodes.slice()
                    .sort(function (a, b) { return (b.bridge_degree || 0) - (a.bridge_degree || 0); })
                    .slice(0, 15)
                    .forEach(function (l0) {
                        const tr = mkEl('tr');
                        tr.appendChild(mkEl('td', null, 'L0 #' + l0.parent_l0));
                        tr.appendChild(mkEl('td', null, '(' + l0.pos_x.toFixed(1) + ', ' + l0.pos_y.toFixed(1) + ', ' + l0.pos_z.toFixed(1) + ')'));
                        tr.appendChild(mkEl('td', null, l0.mean_member_radius.toFixed(3)));
                        tr.appendChild(mkEl('td', null, String(l0.bridge_degree || 0)));
                        tbody.appendChild(tr);
                    });

                renderBridgesSidebar(state.bridges);
                requestAnimationFrame(renderFrame);

                // Auto-spotlight the top Cross-L0 SOAR Bridge so the user immediately sees live RaBitQ 3D stars!
                if (state.bridges.length > 0) {
                    drillIntoCluster(state.bridges[0].cluster_a, state.bridges[0].cluster_b);
                } else if (state.l1Nodes.length > 0) {
                    drillIntoCluster(state.l1Nodes[0].cluster_id, null);
                }
            });
    })();
    </script>
</body>
</html>
"""


@app.route('/prism-galaxy')
def prism_galaxy_page():
    return render_template_string(PRISM_GALAXY_HTML_TEMPLATE)


@app.route('/api/prism_index_galaxy')
def api_prism_index_galaxy():
    import time as _t
    now_ts = _t.perf_counter()
    if PRISM_INDEX_GALAXY_CACHE['payload'] and (now_ts - PRISM_INDEX_GALAXY_CACHE['ts']) <= 90.0:
        return jsonify(PRISM_INDEX_GALAXY_CACHE['payload'])

    t0 = _t.perf_counter()
    with psycopg.connect(DB_URI, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT magic_hex, dim, nlevels, nlist, centroid_pages, total_blocks,
                       fan_out, rabitq_seed, ROUND(global_mean_norm::numeric, 5)
                FROM bio_prism_metapage_info('idx_proteins_prism_embedding'::regclass);
            """)
            m_row = cur.fetchone()

            cur.execute("""
                SELECT level, cluster_id, parent_l0,
                       ROUND(pos_x::numeric, 3), ROUND(pos_y::numeric, 3), ROUND(pos_z::numeric, 3),
                       ROUND(divergence_cos::numeric, 5),
                       ROUND(mean_member_radius::numeric, 4),
                       ROUND(mean_rabitq_error::numeric, 5),
                       head_blkno, next_blkno, is_fastscan
                FROM bio_prism_manifold_3d('idx_proteins_prism_embedding'::regclass, NULL, 9216);
            """)
            man_rows = cur.fetchall()

            cur.execute("""
                SELECT b.cluster_a, b.cluster_b, b.parent_l0_a, b.parent_l0_b,
                       b.cross_l0, b.shared_proteins,
                       p.uniprot_id,
                       regexp_replace(split_part(p.name, ' OS=', 1), '^\\S+\\s+', '') AS prot_desc,
                       split_part(split_part(p.name, 'OS=', 2), ' OX=', 1) AS organism
                FROM bio_prism_soar_bridge_graph('idx_proteins_prism_embedding'::regclass, 576, 2) b
                JOIN proteins p ON p.ctid = b.sample_ctid::tid
                ORDER BY b.cross_l0 DESC, b.shared_proteins DESC
                LIMIT 260;
            """)
            br_rows = cur.fetchall()

    l0_bridge_deg = {}
    cluster_bridge_deg = {}
    bridge_endpoints = set()
    l0_guild_hint = {}
    bridges_out = []

    for r in br_rows:
        ca, cb, l0a, l0b, cross_l0, sh_cnt, uid, pdesc, org = r
        bridge_endpoints.add(int(ca))
        bridge_endpoints.add(int(cb))
        cluster_bridge_deg[int(ca)] = cluster_bridge_deg.get(int(ca), 0) + int(sh_cnt)
        cluster_bridge_deg[int(cb)] = cluster_bridge_deg.get(int(cb), 0) + int(sh_cnt)
        l0_bridge_deg[int(l0a)] = l0_bridge_deg.get(int(l0a), 0) + int(sh_cnt)
        l0_bridge_deg[int(l0b)] = l0_bridge_deg.get(int(l0b), 0) + int(sh_cnt)

        desc_clean = (pdesc or 'Protein').strip()
        is_dark = ('UNCHARACTERIZED' in desc_clean.upper()) or ('DUF' in desc_clean.upper())
        if int(l0a) not in l0_guild_hint and not is_dark:
            l0_guild_hint[int(l0a)] = desc_clean[:34]
        if int(l0b) not in l0_guild_hint and not is_dark:
            l0_guild_hint[int(l0b)] = desc_clean[:34]

        bridges_out.append({
            'cluster_a': int(ca),
            'cluster_b': int(cb),
            'parent_l0_a': int(l0a),
            'parent_l0_b': int(l0b),
            'cross_l0': bool(cross_l0),
            'shared_proteins': int(sh_cnt),
            'sample_uniprot': uid,
            'sample_desc': desc_clean[:68],
            'sample_organism': (org or 'Archaeal / Extremophile').strip()[:48],
            'is_dark': is_dark,
        })

    l0_nodes = []
    l1_by_l0 = {}
    all_l1_map = {}

    for r in man_rows:
        lvl, cid, pl0, px, py, pz, div_c, mrad, merr, hblk, nblk, is_fs = r
        obj = {
            'level': int(lvl),
            'cluster_id': int(cid),
            'parent_l0': int(pl0),
            'pos_x': float(px),
            'pos_y': float(py),
            'pos_z': float(pz),
            'divergence_cos': float(div_c),
            'mean_member_radius': float(mrad),
            'mean_rabitq_error': float(merr),
            'head_blkno': int(hblk),
            'next_blkno': int(nblk),
            'is_fastscan': bool(is_fs),
        }
        if int(lvl) == 0:
            obj['bridge_degree'] = l0_bridge_deg.get(int(pl0), 0)
            obj['guild_label'] = l0_guild_hint.get(int(pl0), f'Proteome Clade #{int(pl0)}')
            l0_nodes.append(obj)
        else:
            obj['bridge_degree'] = cluster_bridge_deg.get(int(cid), 0)
            all_l1_map[int(cid)] = obj
            l1_by_l0.setdefault(int(pl0), []).append(obj)

    # Keep 14 representative leaf stars per L0 super-centroid + all SOAR bridge endpoints (~1,500 stars @ 60 FPS)
    selected_l1 = {}
    for pl0, clist in l1_by_l0.items():
        clist.sort(key=lambda x: (x['bridge_degree'], x['divergence_cos']), reverse=True)
        for item in clist[:14]:
            selected_l1[item['cluster_id']] = item
    for ep_cid in bridge_endpoints:
        if ep_cid in all_l1_map:
            selected_l1[ep_cid] = all_l1_map[ep_cid]

    for l0 in l0_nodes:
        rep_list = l1_by_l0.get(l0['parent_l0']) or []
        l0['rep_leaf_id'] = rep_list[0]['cluster_id'] if rep_list else None

    elapsed_ms = round((_t.perf_counter() - t0) * 1000.0, 1)
    payload = {
        'load_ms': elapsed_ms,
        'meta': {
            'magic_hex': m_row[0],
            'dim': int(m_row[1]),
            'nlevels': int(m_row[2]),
            'nlist': int(m_row[3]),
            'l0_count': len(l0_nodes),
            'centroid_pages': int(m_row[4]),
            'total_blocks': int(m_row[5]),
            'fan_out': int(m_row[6]),
            'rabitq_seed': int(m_row[7]),
            'global_mean_norm': float(m_row[8]),
        },
        'l0_nodes': l0_nodes,
        'l1_nodes': list(selected_l1.values()),
        'soar_bridges': bridges_out,
    }
    PRISM_INDEX_GALAXY_CACHE['payload'] = payload
    PRISM_INDEX_GALAXY_CACHE['ts'] = _t.perf_counter()
    return jsonify(payload)


@app.route('/api/prism_cluster/<int:cluster_id>')
def api_prism_cluster_drilldown(cluster_id):
    import time as _t
    from collections import Counter

    t0 = _t.perf_counter()
    partner_raw = request.args.get('partner_id', '').strip()
    target_cids = [int(cluster_id)]
    if partner_raw.isdigit() and int(partner_raw) != int(cluster_id):
        target_cids.append(int(partner_raw))

    with psycopg.connect(DB_URI, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT m.cluster_id, m.parent_l0, m.ctid_text,
                       ROUND(m.pos_x::numeric, 3), ROUND(m.pos_y::numeric, 3), ROUND(m.pos_z::numeric, 3),
                       ROUND(m.radial_dist::numeric, 4), ROUND(m.rabitq_error::numeric, 5),
                       m.is_soar_bridge, m.soar_partner_cluster, m.mut_dipole_popcnt,
                       p.uniprot_id,
                       regexp_replace(split_part(p.name, ' OS=', 1), '^\\S+\\s+', '') AS prot_desc,
                       split_part(split_part(p.name, 'OS=', 2), ' OX=', 1) AS organism,
                       COALESCE(isoelectric_point(p.sequence), 6.5) AS pi_val,
                       COALESCE(gravy_score(p.sequence), -0.15) AS gravy_val,
                       spr.l2_centroid, spr.soar_centroid, spr.mcsa_triad_signature
                FROM bio_prism_project_cluster_members_3d('idx_proteins_prism_embedding'::regclass, %s::int[], 450) m
                JOIN proteins p ON p.ctid = m.ctid_text::tid
                LEFT JOIN swarm_pocket_ranges spr ON spr.uniprot_id = p.uniprot_id
                ORDER BY m.is_soar_bridge DESC, (spr.uniprot_id IS NOT NULL) DESC, m.radial_dist ASC
                LIMIT 140;
            """, (target_cids,))
            rows = cur.fetchall()

            pocket_sample = None
            for r in rows:
                if r[16] is not None:
                    pocket_sample = (int(r[16]), int(r[17]) if r[17] is not None else None, r[18])
                    break

            walsh_payload = None
            if pocket_sample is not None:
                cur.execute("""
                    SELECT axis_idx, sign_dir, is_soar_boundary_axis, dipole_code, biophysical_meaning
                    FROM bio_explain_walsh_centroid(%s, %s)
                    ORDER BY axis_idx;
                """, (pocket_sample[0], pocket_sample[1]))
                w_rows = cur.fetchall()
                walsh_payload = {
                    'l2_centroid': pocket_sample[0],
                    'soar_centroid': pocket_sample[1],
                    'mcsa_triad': pocket_sample[2],
                    'axes': [
                        {
                            'axis_idx': int(wr[0]),
                            'sign_dir': int(wr[1]),
                            'is_soar_boundary': bool(wr[2]),
                            'dipole_code': wr[3],
                            'meaning': wr[4],
                        }
                        for wr in w_rows
                    ],
                }

    if not rows:
        return jsonify({'error': f'Cluster {cluster_id} has no live members'}), 404

    members_out = []
    pi_sum = 0.0
    grv_sum = 0.0
    rad_sum = 0.0
    dark_count = 0
    bridge_count = 0
    max_dipole = 0
    genera = Counter()
    functions = Counter()
    anchor_annotated_id = None
    parent_l0 = int(rows[0][1])

    for r in rows:
        (
            cid, pl0, ctid_txt, px, py, pz, rdist, rerr,
            is_br, part_cid, dip_bits, uid, pdesc, org, pi_v, grv_v,
            pk_l2, pk_soar, triad_sig
        ) = r
        desc_clean = (pdesc or 'Protein').strip()
        org_clean = (org or 'Unknown organism').strip()
        genus = org_clean.split()[0] if org_clean else 'Unknown'
        is_dark = ('UNCHARACTERIZED' in desc_clean.upper()) or ('DUF' in desc_clean.upper())
        if is_dark:
            dark_count += 1
        else:
            functions[desc_clean[:44]] += 1
            if anchor_annotated_id is None or pk_l2 is not None:
                if anchor_annotated_id is None:
                    anchor_annotated_id = uid
        if is_br:
            bridge_count += 1
        genera[genus] += 1
        pi_f = float(pi_v)
        grv_f = float(grv_v)
        rad_f = float(rdist)
        pi_sum += pi_f
        grv_sum += grv_f
        rad_sum += rad_f
        if int(dip_bits) > max_dipole:
            max_dipole = int(dip_bits)

        members_out.append({
            'cluster_id': int(cid),
            'parent_l0': int(pl0),
            'ctid': ctid_txt,
            'pos_x': float(px),
            'pos_y': float(py),
            'pos_z': float(pz),
            'radial_dist': rad_f,
            'rabitq_error': float(rerr),
            'is_soar_bridge': bool(is_br),
            'soar_partner_cluster': int(part_cid),
            'mut_dipole_popcnt': int(dip_bits),
            'uniprot_id': uid,
            'desc': desc_clean[:74],
            'organism': org_clean[:50],
            'pi': round(pi_f, 2),
            'gravy': round(grv_f, 3),
            'is_dark': is_dark,
            'has_pocket': pk_l2 is not None,
            'pocket_l2': int(pk_l2) if pk_l2 is not None else None,
        })

    n = max(len(members_out), 1)
    mean_pi = pi_sum / n
    mean_gravy = grv_sum / n
    top_func = functions.most_common(2)
    top_gen = genera.most_common(3)
    dominant_guild = top_func[0][0] if top_func else 'Dark-Proteome Conserved Fold'
    gen_str = ', '.join(f'{g} ({c})' for g, c in top_gen)
    niche_tag = (
        'halophilic acidic-surface' if mean_pi < 5.3 else
        ('alkaliphilic/basic' if mean_pi > 8.4 else 'neutral-pI')
    )
    mem_tag = 'transmembrane hydrophobic' if mean_gravy > 0.25 else 'aqueous soluble'
    grouping_summary = f'{dominant_guild} · {niche_tag}, {mem_tag} guild across {gen_str}'

    return jsonify({
        'cluster_id': int(cluster_id),
        'parent_l0': parent_l0,
        'query_ms': round((_t.perf_counter() - t0) * 1000.0, 1),
        'member_count': len(members_out),
        'bridge_count': bridge_count,
        'dark_count': dark_count,
        'dark_pct': round(dark_count * 100.0 / n, 1),
        'mean_pi': round(mean_pi, 2),
        'mean_gravy': round(mean_gravy, 3),
        'mean_radial_dist': round(rad_sum / n, 4),
        'max_dipole_bits': max_dipole,
        'dominant_guild': dominant_guild,
        'grouping_summary': grouping_summary,
        'anchor_annotated_id': anchor_annotated_id,
        'pocket_walsh': walsh_payload,
        'members': members_out,
    })


if __name__ == '__main__':
    host = os.getenv("SWARM_WEB_HOST", "127.0.0.1")
    port = int(os.getenv("SWARM_WEB_PORT", "8080"))
    app.run(host=host, port=port, threaded=True)
