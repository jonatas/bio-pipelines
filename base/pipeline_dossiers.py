import argparse
import json
import os
import urllib.request
from typing import Any, Dict, List, Optional

import psycopg

DEFAULT_DB_URI = os.environ.get(
    "PG_BIO_DB_URI",
    os.environ.get("PG_BIO_URL", "postgresql://jonatas@localhost:28818/bio_demo"),
)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(BASE_DIR)
NOTEBOOKS_DIR = os.path.join(REPO_ROOT, "notebooks")


# ==============================================================================
# Verified `ideia.me` Research Articles & Series Registry for Cross-Linking
# ==============================================================================
PIPELINE_BLOG_REGISTRY: List[Dict[str, Any]] = [
    # --- TeaFlon / PTFE & PFAS Defluorination Series ---
    {
        "slug": "teaflon-intro",
        "date": "2026-10-27",
        "title": "Introducing TeaFlon: The Pan-Organism Synthetic Biology Compiler to Cleave Forever Chemicals and Mineralize Synthetic Tooth Enamel",
        "url": "https://ideia.me/teaflon-intro",
        "pipelines": ["ptfe-to-bioceramic", "pfas-short-chain-c4-mineralization", "comp-c4-pfas-leachate-to-fluorapatite-bioceramic"],
        "relevance": "Canonical architecture walkthrough of the 4-module TeaFlon chimera (Hydrophobin M1 + Fluoroacetate Dehalogenase M2 + AMELX Fluorapatite Sink M3 + crcB Fluoride Riboswitch M4).",
    },
    {
        "slug": "teaflon-synthetic-biology-part-1",
        "date": "2026-09-09",
        "title": "TeaFlon Part 1: Designing a Synthetic Enzyme to Digest Teflon",
        "url": "https://ideia.me/teaflon-synthetic-biology-part-1",
        "pipelines": ["ptfe-to-bioceramic"],
        "relevance": "Origin of the aliphatic C–F bond (540 kJ/mol) cleavage hypothesis and solid-surface adsorption problem.",
    },
    {
        "slug": "teaflon-synthetic-biology-part-2",
        "date": "2026-09-09",
        "title": "TeaFlon Part 2: The Swarm Architecture and Biomineralization",
        "url": "https://ideia.me/teaflon-synthetic-biology-part-2",
        "pipelines": ["ptfe-to-bioceramic", "comp-c4-pfas-leachate-to-fluorapatite-bioceramic"],
        "relevance": "Why free fluoride [F⁻] product inhibition stalls defluorinases unless coupled to Ca₅(PO₄)₃F biomineralization.",
    },
    {
        "slug": "teaflon-synthetic-biology-part-3",
        "date": "2026-09-10",
        "title": "TeaFlon Part 3: Compiling the Code in a Physics Simulator",
        "url": "https://ideia.me/teaflon-synthetic-biology-part-3",
        "pipelines": ["ptfe-to-bioceramic"],
        "relevance": "3D rigid-body linker spacing (28.0 Å clearance) and folding validation of the M1–M2 fusion.",
    },
    {
        "slug": "teaflon-synthetic-biology-part-4",
        "date": "2026-09-11",
        "title": "TeaFlon Part 4: Flashing the BIOS with Plasmids and Promoters",
        "url": "https://ideia.me/teaflon-synthetic-biology-part-4",
        "pipelines": ["ptfe-to-bioceramic"],
        "relevance": "Expression cassette design, Golden Gate restriction safety, and crcB fluoride-sensing promoter wiring.",
    },
    {
        "slug": "teaflon-synthetic-biology-part-5",
        "date": "2026-09-11",
        "title": "TeaFlon Part 5: Turning Toxic Waste into Solid Rock",
        "url": "https://ideia.me/teaflon-synthetic-biology-part-5",
        "pipelines": ["ptfe-to-bioceramic", "comp-c4-pfas-leachate-to-fluorapatite-bioceramic"],
        "relevance": "Bioreactor mass balance converting toxic liberated fluoride into insoluble fluorapatite mineral.",
    },
    {
        "slug": "teaflon-synthetic-biology-part-6-quantum-validation",
        "date": "2026-09-23",
        "title": "TeaFlon Part 6: Upgrading to TriFusion and Quantum Validation",
        "url": "https://ideia.me/teaflon-synthetic-biology-part-6-quantum-validation",
        "pipelines": ["ptfe-to-bioceramic"],
        "relevance": "TriFusion M1+M2+M3 upgrade and transition-state validation of SN2 halide displacement.",
    },
    {
        "slug": "teaflon-synthetic-biology-part-7-pg-bio",
        "date": "2026-09-23",
        "title": "TeaFlon Part 7: The 419 Limit, Local Inference, and pg_bio",
        "url": "https://ideia.me/teaflon-synthetic-biology-part-7-pg-bio",
        "pipelines": ["ptfe-to-bioceramic"],
        "relevance": "Moving multi-domain ESMFold structure indexing and spatial Cα auditing inside PostgreSQL via pg_bio.",
    },
    {
        "slug": "teaflon-synthetic-biology-part-8-genomic-architecture",
        "date": "2026-09-24",
        "title": "TeaFlon Part 8: 3D Genomic Architecture and Plasmid Looping",
        "url": "https://ideia.me/teaflon-synthetic-biology-part-8-genomic-architecture",
        "pipelines": ["ptfe-to-bioceramic"],
        "relevance": "Plasmid topology and transcriptional insulation for multi-module synthetic operons.",
    },
    {
        "slug": "cetsa-tpp-microprotein-clamps-ideal-operating-temperature-t-opt-pg-bio",
        "date": "2026-11-22",
        "title": "CETSA/TPP Microprotein Clamps & Ideal Bioreactor Operating Temperature (T_opt) in pg_bio",
        "url": "https://ideia.me/cetsa-tpp-microprotein-clamps-ideal-operating-temperature-t-opt-pg-bio",
        "pipelines": ["ptfe-to-bioceramic", "pfas-short-chain-c4-mineralization", "comp-c4-pfas-leachate-to-fluorapatite-bioceramic"],
        "relevance": "Thermal Proteome Profiling (TPP) microprotein clamps (V5TNY2) stabilizing defluorinase folds across 37–45°C.",
    },
    {
        "slug": "flex3di-cryptic-pocket-breathing-popcnt-sketch-pg-bio",
        "date": "2026-11-28",
        "title": "Sequence-Encoded 3Di Conformational Entropy, Cryptic Pocket Breathing Gates & 128-Bit 64-Hot POPCNT Sketches",
        "url": "https://ideia.me/flex3di-cryptic-pocket-breathing-popcnt-sketch-pg-bio",
        "pipelines": ["ptfe-to-bioceramic", "desalination-brine-upcycling"],
        "relevance": "Audits halide-release cap-domain breathing so tightly packed hydrophobic scaffolds still expel cleaved F⁻.",
    },
    # --- General Platform & Multi-Pipeline Engine Articles ---
    {
        "slug": "bio-pipelines-intro",
        "date": "2026-11-24",
        "title": "Introducing bio-pipelines: The Closed-Loop Synthetic Biology Compiler, Open Puzzle Board & 4-Module RK4 Digital Twin",
        "url": "https://ideia.me/bio-pipelines-intro",
        "pipelines": ["smorf-hla-immunopeptidomics", "soda-lake-acetyl-chitin-upcycling", "plastics-upcycling", "ptfe-to-bioceramic"],
        "relevance": "System-level overview of M1→M4 Pareto compilation, 48h RK4 ODE simulation, and out-of-order puzzle locking.",
    },
    {
        "slug": "zero-etl-structural-bioinformatics-acid-3d-spatial-sparse-attention-postgresql-pg-bio",
        "date": "2026-11-30",
        "title": "Zero-ETL Structural Bioinformatics: ACID-Compliant 3D Spatial, Sparse Attention & Zero-TOAST Types Inside PostgreSQL",
        "url": "https://ideia.me/zero-etl-structural-bioinformatics-acid-3d-spatial-sparse-attention-postgresql-pg-bio",
        "pipelines": ["cyanide-mine-tailings", "kaist-colorectal-cancer-reversion", "ptfe-to-bioceramic"],
        "relevance": "Explains the in-database zero-ETL engine powering single-query 3D Kabsch, CSR attention, and BVS/CShM gates.",
    },
    # --- Cyanide & Metalloenzyme Articles ---
    {
        "slug": "metalmers-cshm-bvs-cgr-mahalanobis-ood-gate-pg-bio",
        "date": "2026-11-29",
        "title": "3D Metalloenzyme Coordination Polyhedra (CShM, BVS & Vacancy Cones) and 96-Byte CGR POPCNT + Mahalanobis OOD Gates",
        "url": "https://ideia.me/metalmers-cshm-bvs-cgr-mahalanobis-ood-gate-pg-bio",
        "pipelines": ["cyanide-mine-tailings", "comp-cyanide-tailings-to-bionylon-monomer", "uranium-ewaste-acid-bioleaching"],
        "relevance": "Validates tetrahedral Zn²⁺ coordination geometry (CShM = 0.42, BVS = 1.98, θ_vac = 97.3°) in M0AE48 × A0ABD6AX71.",
    },
    {
        "slug": "allosteric-orthosteric-widest-path-pgal-cache-pg-bio",
        "date": "2026-11-30",
        "title": "Orthosterically-Conditioned Allosteric Contact-Graph Widest-Path Conductance (PGAL) in pg_bio",
        "url": "https://ideia.me/allosteric-orthosteric-widest-path-pgal-cache-pg-bio",
        "pipelines": ["cyanide-mine-tailings", "comp-cyanide-tailings-to-bionylon-monomer"],
        "relevance": "Maps long-range allosteric signal transmission between the MBL Zn²⁺ active site and Rhodanese sulfurtransferase domain.",
    },
    {
        "slug": "20-million-dense-edges-16w-swarm-mbl-rhodanese-chameleon-duf7117-duf1947",
        "date": "2026-11-12",
        "title": "20.31 Million Dense Edges: 0.44 Å GalE (D3SWG7) & MBL-Rhodanese Chameleon (M0AE48)",
        "url": "https://ideia.me/20-million-dense-edges-16w-swarm-mbl-rhodanese-chameleon-duf7117-duf1947",
        "pipelines": ["cyanide-mine-tailings", "desalination-brine-upcycling"],
        "relevance": "Discovery of the bifunctional Natrialba chahannaoensis M0AE48 MBL-Rhodanese enzyme and 0.44 Å GalE epimerase.",
    },
    {
        "slug": "red-sea-deep-brine-duf5787-metallocluster-dark-proteome",
        "date": "2026-10-30",
        "title": "Red Sea Deep-Brine DUF5787 Cys5His2 Metallocluster Cage (A0A1I6H788 × A0A0W1R627)",
        "url": "https://ideia.me/red-sea-deep-brine-duf5787-metallocluster-dark-proteome",
        "pipelines": ["cyanide-mine-tailings", "uranium-ewaste-acid-bioleaching"],
        "relevance": "Halophilic Cys5His2 metallocluster scaffolds tolerant to heavy-metal and high-sulfide brines.",
    },
    # --- Habanero / Isoprenoid / Archaeosome Vaccine ---
    {
        "slug": "habanero-spicy-fuel-capsicum-ggpps-archaeal-ggr-bio-jet-fuel",
        "date": "2026-11-21",
        "title": "Habanero Spicy Bio-Jet Fuel: Tethering Capsicum GGPPS (P80042) to Archaeal 0.67 Å GGR (A0A1G7GUI6 × A0A7J9SG79)",
        "url": "https://ideia.me/habanero-spicy-fuel-capsicum-ggpps-archaeal-ggr-bio-jet-fuel",
        "pipelines": ["habanero-spicy-fuel", "comp-c20-ggpp-to-archaeosome-smorf-vaccine", "mediterranean-brine-archaeol-nanoliposome"],
        "relevance": "Demonstrates high-flux C20 GGPP synthesis by Capsicum P80042 paired with 0.67 Å archaeal GGR C=C saturation (A0A7J9SG79).",
    },
    # --- KAIST Cancer Reversion ---
    {
        "slug": "benein-boolean-attractor-kaist-colorectal-cancer-reversion-pg-bio",
        "date": "2026-11-28",
        "title": "From Cytotoxic Destruction to Attractor Control: KAIST's BENEIN Boolean Network Cancer Reversion (MYB + HDAC2 + FOXA2)",
        "url": "https://ideia.me/benein-boolean-attractor-kaist-colorectal-cancer-reversion-pg-bio",
        "pipelines": ["kaist-colorectal-cancer-reversion"],
        "relevance": "Full mathematical & structural walkthrough of simultaneous MYB + HDAC2 + FOXA2 knockdown unlocking 100% enterocyte differentiation.",
    },
    # --- PET Plastics & RangeFinder ---
    {
        "slug": "postgresql-query-planner-rangefinder-gist-bioinformatics-engine",
        "date": "2026-11-05",
        "title": "Inside the PostgreSQL Query Planner: 9-Property RangeFinder GiST R-Trees for 3D Active-Site Target Fishing",
        "url": "https://ideia.me/postgresql-query-planner-rangefinder-gist-bioinformatics-engine",
        "pipelines": ["plastics-upcycling", "biochar-water-remediation"],
        "relevance": "Explains 8/9-property RangeFinder GiST pocket containment used to match MHET/TPA and aromatic micropollutants.",
    },
    {
        "slug": "postgresql-rust-ffi-pgrx-memory-contexts-varlena-toast-pg-bio",
        "date": "2026-11-06",
        "title": "PostgreSQL Rust FFI, pgrx MemoryContexts, varlena & Zero-Copy TOAST Slicing in pg_bio",
        "url": "https://ideia.me/postgresql-rust-ffi-pgrx-memory-contexts-varlena-toast-pg-bio",
        "pipelines": ["plastics-upcycling"],
        "relevance": "Benchmarks thermostable esterase/cutinase screening using zero-copy varlena slices.",
    },
    # --- Lignocellulose / Bagasse / Corn Stover / Biochar ---
    {
        "slug": "amazonzyme-fungal-cocktails-terra-preta-pg-bio",
        "date": "2026-11-05",
        "title": "Bioprospecting the Amazonian Dark Proteome in SQL: 0.39 Å Enzyme Discovery for AmazonZyme's Fungal Cocktails & Terra Preta",
        "url": "https://ideia.me/amazonzyme-fungal-cocktails-terra-preta-pg-bio",
        "pipelines": ["sugarcane-bagasse", "corn-stover-bran", "biochar-water-remediation"],
        "relevance": "Validates GH10 xylanase, GH5 endoglucanase, and feruloyl esterase cocktails for 2G lignocellulosic biomass & Terra Preta biochar.",
    },
    {
        "slug": "twilight-zone-duf7861-halophile-chaperone-dark-proteome",
        "date": "2026-11-02",
        "title": "Twilight-Zone DUF7861 & RosettaChaperone H-Bond CSR Audit (A0A1S8AT22 × A0A1H3IA37)",
        "url": "https://ideia.me/twilight-zone-duf7861-halophile-chaperone-dark-proteome",
        "pipelines": ["sugarcane-bagasse"],
        "relevance": "Buried hydrogen-bond network (BUNS) chaperone audit for acidic thermotolerant glycoside hydrolases.",
    },
    {
        "slug": "modular-secretion-machinery-halophiles-dark-proteome",
        "date": "2026-10-13",
        "title": "Modular PrgI/TraC Secretion Machinery in Halophiles (A0A8J8PAH9 × A0A5D5AJJ1)",
        "url": "https://ideia.me/modular-secretion-machinery-halophiles-dark-proteome",
        "pipelines": ["corn-stover-bran"],
        "relevance": "Extracellular secretion tags for exporting chimeric feruloyl esterases onto insoluble plant cell walls.",
    },
    {
        "slug": "ipsae-minipae-cofolding-gate-disordered-slim-tethers-pg-bio",
        "date": "2026-11-27",
        "title": "Why AlphaFold's ipTM Rejects Disordered Microprotein Tethers—And How Contact-Restricted ipSAE & 5x5 MiniPAE Fix It",
        "url": "https://ideia.me/ipsae-minipae-cofolding-gate-disordered-slim-tethers-pg-bio",
        "pipelines": ["biochar-water-remediation", "kaist-colorectal-cancer-reversion"],
        "relevance": "Validates flexible GGGGS/SLiM inter-domain tethers without false-negative ipTM penalties from disordered regions.",
    },
    # --- Desalination Brine / Soda-Lake / Gut Halophiles ---
    {
        "slug": "dual-slim-disordered-microprotein-tethers-enzref-backpressure-pg-bio",
        "date": "2026-11-26",
        "title": "Dual-SLiM Disordered Microprotein Tethers & EnzRef Kinetic Backpressure in 48-Hour RK4 Metabolon Cascades",
        "url": "https://ideia.me/dual-slim-disordered-microprotein-tethers-enzref-backpressure-pg-bio",
        "pipelines": ["desalination-brine-upcycling", "comp-sodalake-chitin-to-galactofuranosyl-prebiotic"],
        "relevance": "Models substrate channeling and EnzRef product-inhibition relief in GalE/Glf nucleotide-sugar cascades.",
    },
    {
        "slug": "pocketvina-posebusters-enzref-pslim-tethers-pg-bio",
        "date": "2026-11-26",
        "title": "Multi-Pocket PoseBusters, SIMD EnzRef Role-Contrast & Disordered Microprotein pSLiM Tethers in pg_bio",
        "url": "https://ideia.me/pocketvina-posebusters-enzref-pslim-tethers-pg-bio",
        "pipelines": ["desalination-brine-upcycling", "soda-lake-acetyl-chitin-upcycling"],
        "relevance": "21-check PoseBusters stereochemical & steric clash validation on haloalkaliphilic nucleotide-sugar pockets.",
    },
    {
        "slug": "human-gut-halophile-duf7538-dark-proteome",
        "date": "2026-10-20",
        "title": "Human Gut Halophile (Haloferax massiliensis A0A0D6JTS1 × Halorussus gelatinilyticus A0A8U0IQD4 · 0.21 Å Core RMSD)",
        "url": "https://ideia.me/human-gut-halophile-duf7538-dark-proteome",
        "pipelines": ["human-gut-nitrite-ammonia-detox", "desalination-brine-upcycling"],
        "relevance": "Anchor discovery of gut-resident Haloferax massiliensis enzymes operating at physiological 37°C.",
    },
]


# Companion deep-dive notebooks in `pg_bio/experiments/` mapped by pipeline
COMPANION_EXPERIMENTS_MAP: Dict[str, List[Dict[str, str]]] = {
    "ptfe-to-bioceramic": [
        {
            "title": "Layer 19: Multi-Pocket PoseBusters & Active-Site Sterics",
            "repo": "pg_bio",
            "path": "../pg_bio/experiments/16_pocketvina_multipocket_posebusters.ipynb",
            "description": "Audits halide/perfluoroalkyl binding pocket geometry and VdW clash ratios.",
        },
        {
            "title": "Layer 23: Flex3Di Cryptic Pocket Breathing & POPCNT Sketches",
            "repo": "pg_bio",
            "path": "../pg_bio/experiments/21_flex3di_cryptic_pockets_and_popcnt.ipynb",
            "description": "Checks cap-helix conformational entropy required for fluoride product release.",
        },
    ],
    "kaist-colorectal-cancer-reversion": [
        {
            "title": "Layer 22: KAIST BENEIN Colorectal Reversion Trio Exploration (MYB + HDAC2 + FOXA2)",
            "repo": "pg_bio",
            "path": "../pg_bio/experiments/19_kaist_colorectal_reversion_trio_exploration.ipynb",
            "description": "Bit-sliced 64-trajectory Boolean network attractor simulation + HDAC2 Zn²⁺ & MYB LxxLL structural audit.",
        },
        {
            "title": "Layer 21: ipSAE & 5×5 MiniPAE Disordered SLiM Cofolding Gate",
            "repo": "pg_bio",
            "path": "../pg_bio/experiments/18_ipsae_minipae_cofolding_gate.ipynb",
            "description": "Scores disordered MYB/FOXA2 transactivation SLiM tethers bound to EP300 KIX.",
        },
    ],
    "cyanide-mine-tailings": [
        {
            "title": "Layer 24: MetalMers CShM, Bond-Valence Sum (BVS) & CGR Mahalanobis Gate",
            "repo": "pg_bio",
            "path": "../pg_bio/experiments/22_metalmers_cshm_bvs_and_cgr_mahalanobis.ipynb",
            "description": "Proves catalytic tetrahedral Zn²⁺ coordination and open 97.3° substrate vacancy cone in M0AE48.",
        },
        {
            "title": "Layer 25: Allosteric-Orthosteric Widest-Path Conductance (PGAL)",
            "repo": "pg_bio",
            "path": "../pg_bio/experiments/23_allosteric_orthosteric_coupling_and_pgal_cache.ipynb",
            "description": "Quantifies inter-domain allosteric coupling across the MBL–Rhodanese fusion.",
        },
    ],
    "smorf-hla-immunopeptidomics": [
        {
            "title": "Target Ranking, Off-Target Counterscreen & HCD MS/MS Decoy Validation",
            "repo": "pg_bio",
            "path": "../pg_bio/experiments/24_biohack_target_ranking_counterscreen_msms.ipynb",
            "description": "Validates 9-mer smORF HLA-I epitopes with pseudo-reverse MS/MS decoy gates.",
        },
    ],
    "plastics-upcycling": [
        {
            "title": "RangeFinder 8-Property GiST Active-Site Pocket Screening",
            "repo": "pg_bio",
            "path": "../pg_bio/experiments/rangefinder_pocket_gist_screening.ipynb",
            "description": "Screens thermostable esterase/cutinase 10 Å pockets for MHET/TPA containment.",
        },
    ],
    "desalination-brine-upcycling": [
        {
            "title": "Layer 20: EnzRef Kinetic Backpressure & Disordered Dual-SLiM Tethers",
            "repo": "pg_bio",
            "path": "../pg_bio/experiments/17_enzref_kinetics_and_pslim_tethers.ipynb",
            "description": "Simulates 48h RK4 substrate channeling across haloalkaliphilic GalE/Glf cascades.",
        },
    ],
}


# ==============================================================================
# Curated Deep-Science Dossiers for Existing Compiled, Puzzle & Composite Pipelines
# ==============================================================================
CURATED_PIPELINE_DOSSIERS: Dict[str, Dict[str, Any]] = {
    "ptfe-to-bioceramic": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "TeaFlon · PTFE / PFAS Defluorination → Fluorapatite Bioceramic",
        "short_description": "Adsorbs onto hydrophobic fluoropolymer/PFAS surfaces, cleaves recalcitrant C–F bonds, and permanently locks toxic free fluoride [F⁻] into insoluble synthetic tooth-enamel mineral (Ca₅(PO₄)₃F) so defluorination never stalls.",
        "why_it_matters": "Aliphatic C–F bonds (~540 kJ/mol) make PTFE microplastics and PFAS 'forever chemicals' nearly immune to natural biodegradation. Worse, even engineered fluoroacetate dehalogenases stall above ~20–30 µM free fluoride [F⁻] due to severe halide product inhibition and cellular fluoride toxicity. Precipitating [F⁻] continuously into fluorapatite (K_sp ≈ 10⁻⁶⁰) removes both the thermodynamic brake and secondary groundwater contamination.",
        "biochemical_mechanism": "Module 1 (high-GRAVY hydrophobin anchor) partitions the chimera onto the apolar solid/water interface (8–12× Langmuir–Hinshelwood local substrate boost). Module 2 (S_N2 Asp-His-Trp haloacid/fluoroacetate dehalogenase) displaces F⁻ via an covalent ester intermediate. Module 3 (AMELX C-terminal mineral-nucleating peptide + Ca²⁺/PO₄³⁻ buffer at pH 7.4, 37°C) drives Le Chatelier crystallization into Ca₅(PO₄)₃F, while Module 4 (crcB fluoride riboswitch → ruby-red PDS carotenoid reporter) provides an optical readout of active defluorination.",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Interfacial Hydrophobin / Surface Coat", "gate": "GRAVY ≥ +0.25 (Elite ≥ +0.60)", "explanation": "Overcomes electrostatic/hydration repulsion at apolar fluoropolymer surfaces to concentrate the catalytic domain 8–12× at the solid boundary."},
            {"slot": "M2 Scissor", "role": "Fluoroacetate / Haloalkane Dehalogenase", "gate": "Asp-His-Trp Triad · pI ≈ 6.0–8.2 · Flex3Di Halide Exit", "explanation": "Executes nucleophilic S_N2 attack on polarized C–F carbons using a halide-stabilizing Trp-Trp/Asn oxyanion cradle."},
            {"slot": "M3 Sink", "role": "AMELX Biomineralization Tag (WPSTDKTKREEVD)", "gate": "k_cat,2 ≥ 30 /h · Ca²⁺/PO₄³⁻ Supersaturation", "explanation": "Nucleates insoluble fluorapatite (Ca₅(PO₄)₃F), keeping free [F⁻] well below K_i (22 µM) across the full 48-hour cycle."},
            {"slot": "M4 Beacon", "role": "crcB Fluoride Riboswitch → PDS Reporter (W9DPJ6)", "gate": "Golden Gate Safe · CAI ≥ 0.75", "explanation": "F⁻-triggered transcriptional switch driving visible carotenoid accumulation for high-throughput strain screening."},
        ],
        "scientist_bench_notes": "Recommended wet-lab validation: Express His₆-SUMO-tagged M1–(GGGGS)₃–M2–AMELX in E. coli BL21(DE3) ΔcrcB (or Pseudomonas putida KT2440 for solvent tolerance) in Cl⁻-free M9 minimal medium supplemented with 2 mM CaCl₂ / KH₂PO₄ buffer. Benchmark first on soluble α-fluoroacetate and C4 PFBA before solid PTFE powder; quantify fluoride release via LaF₃ Ion-Selective Electrode (ISE) alongside ¹⁹F-NMR and XRD confirmation of fluorapatite peaks (2θ = 31.8°).",
    },
    "plastics-upcycling": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "Thermostable PET & Ester-Urethane → Protocatechuate / Bio-Monomer Upcycling",
        "short_description": "Operates near the glass-transition temperature of PET (68°C, pH 8.0) to depolymerize crystalline polyester chains and immediately drain acidic MHET/TPA intermediates into value-added protocatechuate (PCA) so local acid accumulation never denatures the cutinase.",
        "why_it_matters": "Above 65°C, amorphous regions of post-consumer PET soften enough for enzymatic attack, but soluble mono-(2-hydroxyethyl) terephthalate (MHET) accumulates rapidly and competitively inhibits LCC/FAST-PETase (K_i ≈ 18 µM) while acidifying the boundary layer.",
        "biochemical_mechanism": "M1 carbohydrate/polymer-binding module tethers thermostable α/β-hydrolase cutinase (M2, Ser-His-Asp triad + disulfide clamp) onto softened PET at 68°C, pH 8.0 across a rigid helical (EAAAK)₃ 28 Å spacer. M3 couples MHETase hydrolysis with protocatechuate 3,4-dioxygenase / Ca-TPA precipitation, pulling equilibrium to >90% 48h conversion.",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Thermostable Hydrophobic CBM / PHA-Phasin", "gate": "GRAVY ≥ +0.20 · T_m ≥ 72°C", "explanation": "Adsorbs onto hydrophobic PET film at 68°C without thermal unfolding or nonspecific aggregation."},
            {"slot": "M2 Scissor", "role": "Thermostable Cutinase / PETase", "gate": "Ser-His-Asp Triad · Disulfide Clamp · pI 7.0–9.0", "explanation": "Cleaves aromatic ester bonds (360 kJ/mol) in softened PET chains into soluble MHET and terephthalate."},
            {"slot": "M3 Sink", "role": "MHETase + Protocatechuate 3,4-Dioxygenase Sink", "gate": "k_cat,2 ≥ 35 /h · PAINS-Free", "explanation": "Clears competitive MHET inhibitor and converts terephthalate into ring-cleaved bioplastic precursors."},
            {"slot": "M4 Beacon", "role": "PcaU Terephthalate/PCA Biosensor → Violacein", "gate": "Dynamic Range ≥ 15×", "explanation": "Reports monomer flux optically for directed evolution of thermostable variants."},
        ],
        "scientist_bench_notes": "Assay on amorphous Goodfellow PET film coupons (6 mm, ~20% crystallinity) in 100 mM Tris-HCl or potassium phosphate pH 8.0 at 65–68°C with agitation. Quantify TPA, MHET, and BHET at 240 nm by reverse-phase C18 HPLC; verify thermal melting T_m ≥ 72°C via DSF/SYPRO Orange before 48h reactor runs.",
    },
    "sugarcane-bagasse": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "Sugarcane Bagasse Lignocellulose → 2,5-FDCA Bioplastic Monomer",
        "short_description": "Deconstructs recalcitrant sugarcane bagasse (42% cellulose, 25% xylan, 20% lignin) at 55°C, pH 5.0 using a cohesin–dockerin cellulosomal chimera coupled to a cellobiose phosphorylase + HMF oxidase sink producing 2,5-furandicarboxylic acid (2,5-FDCA, green PEF replacement for PET).",
        "why_it_matters": "β-glucosidase-free cellulase cocktails stall early because disaccharide cellobiose strongly inhibits exo-/endoglucanases (K_i ≈ 15 µM). Phosphorolytic cleavage preserves glycosidic bond energy as glucose-1-phosphate (saving 1 ATP/mol) while routing C6 dehydration intermediates to 2,5-FDCA.",
        "biochemical_mechanism": "Fungal/Amazonian CBM1/CBM3 anchor (M1) binds crystalline cellulose fibrils at pH 5.0, positioning GH5/GH10 glycoside hydrolase + LPMO scissor (M2) across a 28 Å cohesin–dockerin bridge. Cellobiose phosphorylase + FAD-dependent HMF oxidase (M3) continuously clears cellobiose and oxidizes furanic intermediates into 2,5-FDCA.",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Crystalline Cellulose CBM / Cohesin", "gate": "Planar Trp-Tyr-Trp Strip · pH 5.0 Stable", "explanation": "Tracks along crystalline Iβ cellulose microfibrils without irreversible non-productive lignin binding."},
            {"slot": "M2 Scissor", "role": "Thermotolerant GH5 Endoglucanase / GH10 Xylanase", "gate": "Retaining Glu-Glu Dyad · pI 4.5–6.2", "explanation": "Hydrolyzes β-1,4-glycosidic linkages at 55°C (inspired by UFAM/AmazonZyme Terra Preta benchmarks)."},
            {"slot": "M3 Sink", "role": "Cellobiose Phosphorylase + HMF Oxidase → 2,5-FDCA", "gate": "k_cat,2 ≥ 35 /h · Low K_i Relief", "explanation": "Eliminates cellobiose feedback inhibition and oxidizes HMF through FFCA to polymer-grade 2,5-FDCA."},
            {"slot": "M4 Beacon", "role": "XylR / FerC Pentose-Phenolic Sensor → Lycopene", "gate": "Acidic Cytoplasm Compatible", "explanation": "Signals active hemicellulose-lignin delignification and sugar release."},
        ],
        "scientist_bench_notes": "Express glycosylated fungal GH domains in Komagataella phaffii (Pichia pastoris) or Aspergillus niger; bacterial dockerin/phosphorylase modules express cleanly in E. coli. Pre-treat bagasse mildly (dilute alkaline or steam explosion) and monitor glucose, cellobiose, G1P, HMF, and 2,5-FDCA via Aminex HPX-87H RI/UV HPLC.",
    },
    "corn-stover-bran": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "Corn Stover & Cereal Bran Diferulate Bridges → Natural Bio-Vanillin",
        "short_description": "Clips esterified ferulic and diferulic acid cross-links that lock arabinoxylan to lignin in corn stover/bran (50°C, pH 5.5) and channels toxic free ferulate directly into high-value bio-vanillin via CoA-independent decarboxylation/oxygenase conversion.",
        "why_it_matters": "Cereal bran and corn stover contain 1–3 wt% esterified ferulic acid, a major steric barrier to biomass digestibility—and the ideal natural precursor for bio-vanillin ($400–800/kg vs. $15/kg petrochemical vanillin). Uncoupled ferulic acid accumulates above 15–20 µM and inhibits both esterases and microbial hosts.",
        "biochemical_mechanism": "Arabinoxylan-binding CBM13/CBM42 (M1) anchors a Type-A/D feruloyl esterase (M2) onto cell-wall diferulate ester bridges (335 kJ/mol) at 50°C, pH 5.5. Released trans-ferulic acid is immediately decarboxylated by FDC1 (prenylated FMN cofactor) to 4-vinylguaiacol and oxidized via CSO2/VpVAN into vanillin (extractable into oleyl alcohol/food-grade resin).",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Xylan-Binding CBM / Amphipathic Tether", "gate": "GRAVY −0.20..+0.40 · pH 5.5", "explanation": "Targets hydrated hemicellulose-lignin junctions in agricultural bran without irreversible klason-lignin fouling."},
            {"slot": "M2 Scissor", "role": "Feruloyl Esterase (CE1)", "gate": "Ser-His-Asp + Methoxy-Aryl Pocket", "explanation": "Hydrolyzes 5-O-feruloyl-L-arabinofuranosyl ester cross-links releasing free trans-ferulic acid."},
            {"slot": "M3 Sink", "role": "FDC1 + Oxygenase / In-Situ Resin Sink → Vanillin", "gate": "k_cat,2 ≥ 35 /h · prFMN Cofactor", "explanation": "Drains phenolic ferulate into phase-partitioned bio-vanillin, preventing microbial toxicity and product inhibition."},
            {"slot": "M4 Beacon", "role": "FerC MarR-Family Phenolic Repressor → Chromoprotein", "gate": "EC₅₀ ≈ 10 µM Ferulate", "explanation": "Derepresses visible reporter proportional to cell-wall ester cleavage."},
        ],
        "scientist_bench_notes": "Co-express UbiX (pad1) alongside FDC1 to ensure full prenylated-FMN (prFMN) holoenzyme maturation! Prevent host over-reduction of vanillin to vanillyl alcohol by using Δadh6 ΔyqhD chassis (e.g. engineered E. coli K-12 RARE strain) and a food-grade Amberlite XAD-2 resin trap.",
    },
    "habanero-spicy-fuel": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "Capsicum GGPPS (P80042) + Archaeal GGR → Saturated C15/C20 Bio-Jet Terpene",
        "short_description": "Pairs ripening habanero chromoplast Geranylgeranyl Pyrophosphate Synthase (P80042) with a 0.67 Å extremophile Digeranylgeranyl Reductase (A0A7J9SG79) at 32°C, pH 6.8 to convert IPP/DMAPP into saturated, drop-in C15/C20 aviation terpene hydrocarbons.",
        "why_it_matters": "Note: no spicy capsaicin is involved! Ripening Capsicum chinense chromoplasts express ultra-high-flux GGPPS (P80042) to feed carotenoid biosynthesis. However, raw plant alkenes contain 4–8 C=C double bonds that gum up jet engines and oxidize; coupling archaeal GGR hydrogenates those double bonds in vivo while pulling pyrophosphate intermediates below K_i (16 µM).",
        "biochemical_mechanism": "Plastoglobule/lipid-droplet amphipathic anchor (M1) co-localizes Capsicum GGPPS (P80042, Asp-rich DDxxD Mg²⁺ prenyltransferase, M2) with terpene synthase + Halobellus ruber GGR reductase (A0A7J9SG79, 0.67 Å match to A0A1G7GUI6, M3) under a biocompatible dodecane two-phase overlay that continuously extracts C15 farnesane / C20 phytane.",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Lipid-Droplet / Plastoglobule Oleosin Tether", "gate": "GRAVY ≥ +0.30 · 28 Å Spacer", "explanation": "Clusters prenyltransferase and reductase at the hydrophobic droplet interface for direct prenyl substrate channeling."},
            {"slot": "M2 Scissor", "role": "Capsicum GGPPS Prenyl Synthase (P80042)", "gate": "Dual DDxxD Mg²⁺ Triad · pI 6.0–7.4", "explanation": "Condenses IPP + DMAPP through GPP/FPP into C20 GGPP by cleaving allylic C–OPP pyrophosphate bonds (295 kJ/mol)."},
            {"slot": "M3 Sink", "role": "Terpene Cyclase + 0.67 Å Archaeal GGR + Dodecane Trap", "gate": "TM = 0.979 · Pocket IoU = 95.6%", "explanation": "Drains inhibitory FPP/GGPP pyrophosphate pool and saturates C=C bonds into jet-grade branched alkanes."},
            {"slot": "M4 Beacon", "role": "FPP-Responsive ERG9 Sensor → Phytoene/Lycopene", "gate": "Flux-Proportional Colorimetric Balance", "explanation": "Flags isoprenoid precursor accumulation if sink reductase cofactor (NADPH/FAD) becomes limiting."},
        ],
        "scientist_bench_notes": "Run two-phase shake-flask or fed-batch fermentation at 30–32°C with a 10% (v/v) n-dodecane overlay to sequester hydrophobic C15/C20 hydrocarbons in situ and prevent membrane stress. Quantify farnesene/phytadiene vs. hydrogenated farnesane/phytane ratios directly from the organic phase via GC-MS (EI, DB-5MS column).",
    },
    "biochar-water-remediation": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "Self-Regenerating Agro-Waste Biochar → Pharmaceutical Micropollutant Mineralization",
        "short_description": "Immobilizes a biochar-tethered oxidoreductase/dehalogenase + catechol 1,2-dioxygenase chimera onto porous agricultural biochar (30°C, pH 6.5) to cleave adsorbed diclofenac, dyes, and chlorinated phenols—regenerating biochar adsorption capacity (q_e) continuously without thermal reactivation.",
        "why_it_matters": "Granular activated carbon and agro-waste biochar rapidly saturate with hospital/municipal micropollutants (diclofenac, triclosan, sulfonamides) and require energy-intensive >800°C kiln regeneration. Enzymatic oxidation alone releases reactive quinone/chlorocatechol intermediates that polymerize and foul active sites unless immediately ring-cleaved.",
        "biochemical_mechanism": "π–π / hydrophobic pore-binding peptide M1 anchors M2 (laccase / haloaromatic oxygenase) onto mesoporous biochar surfaces, concentrating trace nM–µM pollutants locally. M3 (non-heme Fe³⁺ intradiol catechol 1,2-dioxygenase + Mg/Al-layered double hydroxide Cl⁻ sink) cleaves aromatic rings into biodegradable cis,cis-muconate derivatives.",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Graphitic Biochar Pore-Binding Peptide", "gate": "Aromatic Trp/Phe + GRAVY ≥ +0.20", "explanation": "Binds graphitic biochar sheets via π–π stacking while leaving mesoporous diffusion channels open."},
            {"slot": "M2 Scissor", "role": "Multicopper Oxidase / Aryl Dehalogenase", "gate": "pH 6.0–7.2 · ipSAE Tether Gate", "explanation": "Oxidizes diaryl amine and chlorinated phenolic micropollutants adsorbed at the carbon interface."},
            {"slot": "M3 Sink", "role": "Catechol 1,2-Dioxygenase + Mg/Al-LDH Halide Trap", "gate": "k_cat,2 ≥ 35 /h · Zero Quinone Fouling", "explanation": "Opens ortho-hydroxylated rings before free radicals cross-link and foul the enzyme or carbon pores."},
            {"slot": "M4 Beacon", "role": "DmpR / MphR Phenolic Breakthrough Biosensor", "gate": "Sub-µM Effluent Sensitivity", "explanation": "Triggers optical alert at the column outlet prior to micropollutant breakthrough."},
        ],
        "scientist_bench_notes": "Pyrolyze sugarcane bagasse or rice-husk biochar at 550–600°C (specific surface area >300 m²/g) and immobilize purified chimera at pH 6.5 without glutaraldehyde cross-linking over-modification. Measure multi-cycle adsorption/regeneration efficiency across 10 consecutive diclofenac spikes (50 µM) by LC-UV/MS and TOC.",
    },
    "cyanide-mine-tailings": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "Alkaline Gold-Mine Cyanide & Sulfide Tailings → MBL-Rhodanese Detoxification",
        "short_description": "Deploys a haloalkaliphilic metallo-β-lactamase + rhodanese sulfurtransferase 'chameleon' pair (A0ABD6AX71 × M0AE48) at 38°C, pH 9.8 to convert lethal gold-mine cyanide [CN⁻] and reactive persulfides into non-toxic thiocyanate [SCN⁻] and sulfate.",
        "why_it_matters": "Gold cyanidation tailings ponds must be kept strongly alkaline (pH ≥ 9.5) so cyanide stays as non-volatile CN⁻ rather than deadly HCN gas (pK_a = 9.21). Conventional mesophilic nitrilases and rhodaneses denature at pH 9.8 + high ionic strength, while chemical SO₂/H₂O₂ oxidation costs millions and leaves heavy-metal complexes.",
        "biochemical_mechanism": "Soda-lake halophilic surface anchor (M1) stabilizes the Natrialba chahannaoensis bifunctional MBL-hydrolase + rhodanese fold (M0AE48, tetrahedral Zn²⁺ CShM = 0.42, BVS = 1.98, 97.3° open vacancy cone). Persulfide sulfane sulfur transfers onto CN⁻ via catalytic Cys persulfide intermediate to yield 200× less toxic SCN⁻ + sulfate.",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Haloalkaliphilic Acidic-Surface Floc Tether", "gate": "pH 9.8 Stable · High Asp/Glu Hydration", "explanation": "Maintains protein hydration shell in 1–3 M Na⁺/SO₄²⁻ alkaline tailings without salting-out."},
            {"slot": "M2 Scissor", "role": "Zn²⁺ MBL-Hydrolase / Nitrile Scissor (A0ABD6AX71)", "gate": "CShM_Td ≤ 1.5 · BVS ≈ 1.98 · θ_vac ≥ 85°", "explanation": "Coordinates Zn²⁺ with an open catalytic vacancy cone for rapid nitrile/cyanide nucleophilic attack at pH 9.8."},
            {"slot": "M3 Sink", "role": "M0AE48 Rhodanese Sulfurtransferase Sink", "gate": "PGAL Allosteric Conductance · k_cat,2 ≥ 45 /h", "explanation": "Captures CN⁻ with thiosulfate/persulfide sulfur into stable SCN⁻, preventing Zn²⁺ active-site poisoning."},
            {"slot": "M4 Beacon", "role": "ArsR/BigR Sulfane Sensor → Halophilic CrtI", "gate": "pH 9.5–10.0 Selective", "explanation": "Monitors residual reactive sulfur/cyanide species optically inside alkaline bioreactors."},
        ],
        "scientist_bench_notes": "Safety first: ALWAYS buffer all cyanide stocks and enzyme assays strictly at pH ≥ 10.0 (50 mM CAPS or carbonate-bicarbonate buffer + 50 µM ZnSO₄) inside a certified fume hood so HCN(g) never volatilizes! Quantify SCN⁻ formation colorimetrically via ferric nitrate [Fe(SCN)]²⁺ at 460 nm (Sörbo rhodanese assay).",
    },
    "desalination-brine-upcycling": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "Desalination Brine & Salted Cheese Whey → Soda-Lake GalE/Glf Rare Sugars",
        "short_description": "Turns zero-freshwater desalination reject brine + salted dairy whey permeate (45°C, pH 9.5) into high-value UDP-galactofuranose (UDP-Galf) and prebiotic galacto-oligosaccharides using a 0.44 Å UDP-glucose 4-epimerase (D3SWG7) paired with a 0.78 Å galactofuranose mutase (A0A1I1DB55).",
        "why_it_matters": "Salted cheese whey (~100M tons/yr) and RO desalination brines are costly disposal liabilities because high NaCl kills standard industrial yeasts/LAB. Meanwhile, furanose-ring rare sugars (UDP-Galf, ~5–7% unfavorable equilibrium vs. pyranose) command >$1,000/g as diagnostic probes and antiviral/immunomodulatory glycan building blocks.",
        "biochemical_mechanism": "Halophilic dual-SLiM tether (L0JP89, M1) channels salted lactose-derived UDP-glucose into Natrialba 0.44 Å NAD⁺-dependent GalE epimerase (D3SWG7, M2) and FAD-dependent UDP-galactopyranose mutase Glf (A0A1I1DB55, M3) coupled to glycosyltransferase transfer, pulling the unfavorable pyranose→furanose ring contraction forward.",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Halophilic Dual-SLiM Metabolon Coupler (L0JP89)", "gate": "3 M NaCl Soluble · EnzRef Channeling", "explanation": "Physically couples GalE and Glf in hypersaline brine so transient UDP-Galp transfers before hydrolyzing."},
            {"slot": "M2 Scissor", "role": "0.44 Å Soda-Lake GalE Epimerase (D3SWG7)", "gate": "Tightly Bound NAD⁺ · pH 9.5 Active", "explanation": "Inverts pyranose C4–OH stereochemistry via 4-ketopyranose intermediate in high-salt alkaline whey."},
            {"slot": "M3 Sink", "role": "0.78 Å Glf Ring-Contraction Mutase + Glycosyl Sink", "gate": "FADH₂ Nucleophilic Covalent Catalysis", "explanation": "Contracts 6-membered UDP-Galp into 5-membered UDP-Galf and locks it into stable furanosyl oligosaccharides."},
            {"slot": "M4 Beacon", "role": "GalR/LacI Sugar Sensor → Bacterioruberin", "gate": "Halophile Chassis Compatible", "explanation": "Reports lactose depletion and nucleotide-sugar conversion in non-sterile high-salt media."},
        ],
        "scientist_bench_notes": "Express in Haloferax volcanii H1424 or E. coli Rosetta(DE3) purified in 1.5–2.5 M KCl / 50 mM CHES pH 9.2 + 0.2 mM sodium dithionite (or NADPH/ferredoxin reductase) to keep Glf FAD in its catalytically active reduced FADH⁻ state. Resolve UDP-Glcp, UDP-Galp, and UDP-Galf on CarboPac PA1 HPAEC-UV (262 nm).",
    },
    "smorf-hla-immunopeptidomics": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "Dark-Proteome smORF → HLA-I Neoantigen Presentation & CRISPR Screen [4/4]",
        "short_description": "Models and optimizes the 4-stage intracellular antigen-presentation cascade (37°C, pH 7.2) that processes non-canonical dark-proteome microproteins (smORFs ≤ 150 aa) into high-affinity 8–10-mer tumor peptides displayed on surface MHC-I (HLA-A*02:01) without ERAP1 over-trimming destruction.",
        "why_it_matters": "Up to 30–50% of tumor-specific MHC-I neoantigens originate from unannotated small open reading frames (lncRNA/uORF 'dark proteome' smORFs) missed by standard exome callers. However, high-value 9-mer epitopes are frequently destroyed inside the ER lumen when ERAP1 aminopeptidase over-trims them below 8 residues before HLA-I loading.",
        "biochemical_mechanism": "Cytosolic non-secreted smORF precursors (M1, DC5 signal-peptide triaged) undergo C-terminal hydrophobic P9 cleavage by immunoproteasome β5i/PSMB8 (M2), ER translocation via TAP1/TAP2, and molecular-ruler trimming by allosterically modulated ERAP1 + tapasin loading onto HLA-A*02:01 B/F pockets (M3), validated by dual-reporter CRISPR Δ_pres and HCD MS/MS pseudo-reverse decoy gates (M4).",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Cytosolic Ribosome-Translated smORF Pool", "gate": "≤ 150 aa · Non-Secreted SignalP Triage", "explanation": "Selects translated dark-proteome microproteins containing strong P2 (Leu/Met) and P9 (Val/Leu) HLA-A*02:01 anchors."},
            {"slot": "M2 Scissor", "role": "Immunoproteasome PSMB8 Chymotryptic Scissor", "gate": "N-Terminal Thr1 Nucleophile · P9 Cleavage", "explanation": "Generates the exact C-terminal hydrophobic P9 anchor required for TAP import and MHC-I F-pocket docking."},
            {"slot": "M3 Sink", "role": "TAP1/2 + ERAP1 8–10 aa Molecular Ruler + HLA-A*02:01", "gate": "Prevents <8-mer Over-Trimming (K_i Relief)", "explanation": "Locks 9-mer peptides into high-stability pMHC-I complexes before ERAP1 degrades them."},
            {"slot": "M4 Beacon", "role": "Dual-Reporter CRISPR Screen + HCD MS/MS Decoy Gate", "gate": "FDR < 1% on pseudo_reverse Decoys", "explanation": "Separates true surface pMHC-I enrichment (log₂ R_surf/R_trans) from translational artifacts."},
        ],
        "scientist_bench_notes": "Validate candidate smORF epitopes by Ribo-seq + anti-HLA-I (W6/32) immunoprecipitation followed by Orbitrap HCD LC-MS/MS searched against a custom database containing canonical Swiss-Prot + Ribo-seq smORFs + length-matched pseudo_reverse decoys; confirm surface stability by T2 cell β2m stabilization flow cytometry.",
    },
    "soda-lake-acetyl-chitin-upcycling": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "Soda-Lake Crustacean Chitin → Functionalized Glucosamine via DUF5816 GNAT [4/4]",
        "short_description": "Upcycles insoluble shrimp/crab-shell chitin in alkaline brine (45°C, pH 9.8) by coupling haloalkaliphilic chitinase/deacetylase scission with a rescued dark-proteome DUF5816 GNAT acetyltransferase sink (A0AAE3FRF8 × M0AEU6, 95.5% Pocket IoU) to produce defined chito-oligomers.",
        "why_it_matters": "Industrial chitin deacetylation currently uses boiling 40–50% NaOH (generating caustic wastewater and random polymer scission). Enzymatic chitinases stall on chitobiose/glucosamine feedback inhibition unless soluble amino-sugars are continuously regio-selectively functionalized.",
        "biochemical_mechanism": "Alkaline chitin-binding CBM5/12 domain (M1) tethers GH18 chitinase/CE4 deacetylase (M2) onto crystalline α-chitin at 45°C, pH 9.8. Freed glucosamine [GlcN] is channeled directly into the solved DUF5816 GNAT sink (M3, 95.5% 8-property pocket match) to synthesize defined N-functionalized chito-oligomers.",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Alkaline Crystalline-Chitin CBM5/12", "gate": "Trp-Mediated α-Chitin Binding at pH 9.8", "explanation": "Disrupts inter-sheet hydrogen bonding on crustacean shell surfaces in high-carbonate brine."},
            {"slot": "M2 Scissor", "role": "Haloalkaliphilic GH18 Chitinase + CE4 Deacetylase", "gate": "DxDxE Motif · Zn²⁺ His-His-Asp Triad", "explanation": "Cleaves β-1,4-GlcNAc chains and exposes nucleophilic C2–NH₂ amine groups."},
            {"slot": "M3 Sink", "role": "Rescued DUF5816 GNAT Acetyltransferase (M0AEU6)", "gate": "Pocket IoU = 95.5% · TM ≥ 0.85", "explanation": "Drains inhibitory glucosamine monomers into defined bioactive chito-oligomers."},
            {"slot": "M4 Beacon", "role": "NagC Amino-Sugar Biosensor → CrtI Reporter", "gate": "Soda-Lake Chassis Compatible", "explanation": "Tracks soluble GlcN/GlcNAc release in turbid shell-slurry reactors."},
        ],
        "scientist_bench_notes": "Prepare colloidal α-chitin or ball-milled shrimp shell powder (≤100 µm) in 50 mM Na₂CO₃/NaHCO₃ pH 9.6 + 1.5 M NaCl at 45°C; monitor reducing ends by DNS/MBTH and degree of acetylation (DA%) by ¹H-NMR or HILIC-ELSD.",
    },
    "kaist-colorectal-cancer-reversion": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "KAIST BENEIN Colorectal Cancer Reversion (MYB + HDAC2 + FOXA2 → Enterocyte Attractor) [4/4]",
        "short_description": "Implements KAIST's BENEIN Boolean-network cancer reversion discovery inside PostgreSQL: simultaneously inhibiting nuclear HDAC2 Zn²⁺ deacetylase (Q92769) and disrupting disordered MYB (P10242) + FOXA2 (Q9Y261) LxxLL SLiM tethers on EP300 (Q09472) flips malignant colorectal cells back into normal VIL1⁺/KLF4⁺ enterocytes without cytotoxic killing.",
        "why_it_matters": "Single-target inhibitors of MYB, HDAC2, or FOXA2 leave ~98% of colorectal cancer cells trapped in proliferative WNT/MYC attractors via compensatory feedback loops. Bit-sliced simulation across all 2⁶ = 64 initial states confirms that the triple intervention (mask = 7) achieves 100.0% attractor reversion (Bliss/Loewe synergy +0.9413).",
        "biochemical_mechanism": "Rather than hydrophobic solid binding, Class V nuclear chromatin design targets soluble disordered transactivation domains (GRAVY ∈ [−0.95, −0.35]) exposing short linear motifs: MYB LxxLL (297..304 ELELLLMS) and FOXA2 TAD (441..448 DTSYYQGV) tethered to EP300 KIX (M1/M3), paired with selective Zn²⁺ catalytic-tunnel inhibition of HDAC2 (M2), releasing EP300 HAT activity onto differentiation masters CDX2 → HNF4A → KLF4 → VIL1 (M4).",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Disordered Nuclear TF SLiM Tethers (MYB & FOXA2)", "gate": "IDR GRAVY ∈ [−1.2, −0.35] · ipSAE Gate", "explanation": "Maps the exact disordered α-helical LxxLL motifs competing for the EP300 KIX coactivator groove."},
            {"slot": "M2 Scissor", "role": "HDAC2 Zn²⁺ Epigenetic Deacetylase Pocket (Q92769)", "gate": "Zn²⁺ BVS/CShM + P2Rank 218.5 · 21/21 PoseBusters", "explanation": "Blocks H3K9ac/H3K27ac deacetylation at silenced enterocyte differentiation enhancers."},
            {"slot": "M3 Sink", "role": "EP300 Coactivator Redirection Sink (Q09472)", "gate": "Redirects HAT Flux from MYC → CDX2/HNF4A", "explanation": "Prevents proliferative rebound by locking freed EP300 acetyltransferase onto normal enterocyte enhancers."},
            {"slot": "M4 Beacon", "role": "Bit-Sliced 64-State BENEIN Attractor Gate", "gate": "100.0% Enterocyte Convergence · Synergy +0.9413", "explanation": "Verifies deterministic basin collapse into VIL1⁺/KLF4⁺/MYC⁻ differentiated enterocytes."},
        ],
        "scientist_bench_notes": "Validate in patient-derived colorectal cancer organoids (APC-mutant / HCT116 / HT-29): compare single/double vs. triple perturbation (shRNA/CRISPRi or selective HDAC2 benzamide + KIX peptidomimetic) at 72–120 h by scRNA-seq trajectory projection onto normal human colon enterocyte signatures (VIL1, KLF4, FABP1 vs. MYC, LGR5).",
    },
    "skin-volatile-odor-sink": {
        "pipeline_kind": "compiled_4x4",
        "display_title": "Topical Skin-Commensal Volatile-Odor Sink → Non-Attractant Sebum Ester Film",
        "short_description": "Operates at human skin-surface conditions (33°C, pH 5.4) to intercept sweat L-lactate and branched volatile fatty acids (isovaleric/propionic mosquito kairomones) and esterify them into odorless, non-volatile sebum wax esters and pleasant (R)-linalool.",
        "why_it_matters": "Aedes aegypti and Anopheles gambiae mosquitoes locate human hosts primarily via skin-microbiome plumes of L-lactic acid + C4–C6 branched carboxylic acids synergistic with CO₂. Rerouting those volatile acids on the stratum corneum removes host-seeking plumes for days without harsh synthetic DEET solvents or microbiome wipeout.",
        "biochemical_mechanism": "Non-penetrating corneocyte-binding anchor (M1, >45 kDa steric exclusion from viable epidermis) localizes lactate/acyl-activating enzymes (M2) on acidic sebum films (33°C, pH 5.4), feeding WS/DGAT wax-ester synthase (Q8GGG1) + Atf1 + (R)-linalool synthase (D5SL78, M3) under biocontained ΔthyA Δalr auxotrophy (M4).",
        "modules_guide": [
            {"slot": "M1 Anchor", "role": "Stratum Corneum Keratin/Sebum Tether", "gate": "pH 5.4 Stable · Zero Skin Penetration", "explanation": "Retains enzyme complex strictly on outer shed corneocytes and lipid film."},
            {"slot": "M2 Scissor", "role": "Sweat L-Lactate & Branched VFA Acyl-CoA Scissor", "gate": "33°C Optimal · Low K_m (<350 µM)", "explanation": "Captures micromolar sweat lactate and isovalerate before volatilization."},
            {"slot": "M3 Sink", "role": "WS/DGAT Wax-Ester + (R)-Linalool Synthase Sink", "gate": "Vapor Pressure Drop >1,000×", "explanation": "Locks volatile acids into high-MW sebum esters while emitting trace spatial-deterrent terpene alcohol."},
            {"slot": "M4 Beacon", "role": "LldR Lactate Sensor + ΔthyA Δalr Kill-Switch", "gate": "Strict Thymidine/D-Ala Auxotrophy", "explanation": "Activates catalysis only during sweating and prevents environmental survival off-skin."},
        ],
        "scientist_bench_notes": "Test cell-free or auxotrophic Staphylococcus epidermidis ΔthyA Δalr formulations on artificial sweat/sebum membranes (pH 5.4, 33°C) using headspace SPME-GC-MS to quantify >90% depletion of airborne L-lactic, isovaleric, and 3-methyl-2-hexenoic acids.",
    },
    # --- 7-Phase Composite Super-Pipelines ---
    "comp-c20-ggpp-to-archaeosome-smorf-vaccine": {
        "pipeline_kind": "composite_7x7",
        "display_title": "7/7 Composite · Recombinant C20 GGPP → Thermostable Archaeosome → smORF-HLA Cancer Vaccine",
        "short_description": "Couples high-flux recombinant P80042 C20 GGPP lipid-tail synthesis (clean bioreactor, zero chili capsaicin or fuel) with Haloferax CDP-Archaeol Synthase (A0ACM8RP87) + Halobellus 0.67 Å GGR Reductase (A0A7J9SG79) to self-assemble cold-chain-free, pH 2–11 ether-lipid Archaeosomes encapsulating 9-mer smORF tumor peptides for MHC-I CD8⁺ T-cell cross-presentation.",
        "why_it_matters": "Naked 9-mer neoantigen peptides degrade within minutes in vivo, while conventional ester-linked mRNA/peptide lipid nanoparticles hydrolyze, oxidize, and require −20°C to −80°C cold chains plus reactogenic adjuvants. Saturated archaeal ether-lipid vesicles (Archaeosomes) survive heat and stomach acid (pH 2) and act as intrinsic dendritic-cell MHC-I self-adjuvants.",
        "biochemical_mechanism": "Stage A uses recombinant P80042 GGPPS at 32°C solely to supply abundant 20-carbon GGPP isoprenoid tails (removing the archaeol precursor bottleneck). Bridge modules A0ACM8RP87 (M5 CDP-Archaeol Synthase) + A0A7J9SG79 (M6 0.67 Å GGR Reductase) ether-link two C20 tails onto sn-glycerol-1-phosphate and hydrogenate all C=C bonds, while A0ACN4YL36 (M7 Phage Integrase) stabilizes chromosomal expression. Stage B encapsulates validated 9-mer smORF HLA-A*02:01 peptides (YLLPAIVHI) inside the self-assembled Archaeosome lumen.",
        "modules_guide": [
            {"slot": "Stage A (M1–M4)", "role": "Clean Bioreactor C20 GGPP Precursor Supply (P80042)", "gate": "High-Flux C20 Prenyl Supply · PAINS-Free", "explanation": "Supplies 2 mol of C20 GGPP isoprenoid chains per mol of archaeol lipid without precursor starvation."},
            {"slot": "M5 Exporter", "role": "H. mediterranei CDP-Archaeol Synthase (A0ACM8RP87)", "gate": "82.1% Gated Synergy · Ether-Lipid Headgroup Activation", "explanation": "Activates di-O-alkyl-sn-glycerol-1-P for polar headgroup attachment and pH 2–11 bilayer vesicle assembly."},
            {"slot": "M6 Cofactor Bus", "role": "H. ruber 0.67 Å GGR Reductase (A0A7J9SG79)", "gate": "TM = 0.979 · Pocket IoU = 95.6%", "explanation": "Saturates all 8 polyisoprenoid C=C double bonds into oxidation-proof branched phytanyl chains."},
            {"slot": "M7 Chassis Armor", "role": "H. mediterranei Phage Integrase (A0ACN4YL36)", "gate": "Antibiotic-Free Chromosomal Integration", "explanation": "Locks the multi-gene lipid operon into the host chromosome for GMP-compatible plasmid-free fermentation."},
            {"slot": "Stage B (M1–M4)", "role": "9-mer smORF Epitope Encapsulation → HLA-A*02:01", "gate": "7,893 GiST Pocket Matches · HCD MS/MS Verified", "explanation": "Delivers protease-shielded tumor peptides into dendritic cells for potent CD8⁺ CTL priming."},
        ],
        "scientist_bench_notes": "Extract total polar archaeolipids from engineered Haloferax mediterranei (non-pathogenic GRAS-like halophile that lyses cleanly in pure water without endotoxic LPS!), hydrate thin lipid films around synthetic GMP 9-mer smORF peptides in PBS pH 7.2, extrude through 100 nm polycarbonate membranes, confirm ζ-potential/PDI < 0.15 by DLS, and assay HLA-A*02:01 dendritic-cell cross-presentation via IFN-γ ELISpot.",
    },
    "comp-c4-pfas-leachate-to-fluorapatite-bioceramic": {
        "pipeline_kind": "composite_7x7",
        "display_title": "7/7 Composite · Short-Chain C4 PFAS Leachate → Fluoride Riboswitch → Fluorapatite Bioceramic",
        "short_description": "Couples hypersaline short-chain C4 PFBA/PFBS leachate defluorination (45°C) across an MFS fluoride/organic-acid transporter (A0A6B9FC67) and PhoX alkaline phosphatase PO₄³⁻ bus (A0ABU2FXN4) into permanent Ca₅(PO₄)₃F fluorapatite mineralization (37°C).",
        "why_it_matters": "Short-chain C4 PFAS (PFBA, PFBS) escape activated-carbon filters in landfill leachates, and cleaving their C–F bonds without a mineral sink dumps toxic dissolved fluoride into treated water.",
        "biochemical_mechanism": "Stage A cleaves C4 perfluoroalkyl acids at 45°C, pH 7.5 (stabilized by TPP clamp V5TNY2); M5 MFS exporter (A0A6B9FC67, 85.8% IoU) channels liberated F⁻ into Stage B where M6 Ca²⁺-dependent PhoX phosphatase (A0ABU2FXN4) supplies stoichiometric PO₄³⁻ for AMELX-nucleated Ca₅(PO₄)₃F precipitation.",
        "modules_guide": [
            {"slot": "Stage A", "role": "Short-Chain C4 PFBA/PFBS Defluorination", "gate": "45°C Leachate Envelope · V5TNY2 Clamp", "explanation": "Attacks soluble C4 perfluorocarboxylate/sulfonate chains resistant to carbon sorption."},
            {"slot": "M5 Exporter", "role": "Haloplanus MFS Transporter (A0A6B9FC67)", "gate": "85.8% Pocket IoU · PAINS-Free", "explanation": "Prevents cytoplasmic fluoride toxicity by exporting cleaved F⁻ into the mineralization zone."},
            {"slot": "M6 Cofactor Bus", "role": "Halogeometricum PhoX Phosphatase (A0ABU2FXN4)", "gate": "Ca²⁺-Activated PO₄³⁻ Release (80.5% Synergy)", "explanation": "Hydrolyzes organophosphates to supply local PO₄³⁻ for fluorapatite crystallization."},
            {"slot": "M7 Chassis Armor", "role": "Halorubrum ArdC Antirestriction Shield (A0A521EQL2)", "gate": "82.7% Synergy · Plasmid Protection", "explanation": "Protects horizontal defluorination operons against host restriction endonucleases in leachate consortia."},
            {"slot": "Stage B", "role": "TeaFlon Fluorapatite Bioceramic Precipitation", "gate": "3,481 GiST Pockets · Ca₅(PO₄)₃F Solid Lock", "explanation": "Mineralizes 100% of cleaved fluoride into non-leaching bioceramic crystals."},
        ],
        "scientist_bench_notes": "Operate as a two-compartment membrane-coupled reactor (Stage A 45°C hypersaline leachate digestor → anion-exchange/MFS permeate → Stage B 37°C Ca²⁺/organophosphate mineralizer); verify <1.5 mg/L residual F⁻ (WHO drinking-water limit) by ISE and IC.",
    },
    "comp-cyanide-tailings-to-bionylon-monomer": {
        "pipeline_kind": "composite_7x7",
        "display_title": "7/7 Composite · Alkaline Gold-Mine Cyanide Detox → Chiral L-Lysine / Bio-Nylon-6 Monomer",
        "short_description": "Turns lethal alkaline gold-mine cyanide [CN⁻] (pH 9.8) into fixed ammonia/α-keto-amine nitrogen that feeds directly into ferredoxin-coupled saccharopine / L-lysine Bio-Nylon-6 monomer synthesis in a single pH 9.6–9.8 soda-lake vessel.",
        "why_it_matters": "Instead of spending chemicals to oxidize cyanide into waste nitrate/N₂O greenhouse gas, upcycling CN⁻ nitrogen directly into chiral polyamide monomers creates a revenue-positive mine remediation process.",
        "biochemical_mechanism": "Stage A hydrolyzes/transsulfurates CN⁻ at 38°C, pH 9.8; M6 [2Fe-2S] ferredoxin (A0A1N7D179, 0.54 Å, 95.1% IoU) drives reductive amination via saccharopine reductase in Stage B (44°C, pH 9.6), while M5 AI-2E transporter (A0A4U5J8Q2) exports α-aminoadipate/lysine monomer without cell lysis.",
        "modules_guide": [
            {"slot": "Stage A", "role": "Haloalkaliphilic Cyanide Hydrolysis / Detox", "gate": "pH 9.8 Safe Envelope (Zero HCN Gas)", "explanation": "Converts toxic CN⁻ into assimilable NH₄⁺ / α-aminonitrile intermediates."},
            {"slot": "M5 Exporter", "role": "Natronomonas AI-2E Efflux Exporter (A0A4U5J8Q2)", "gate": "82.7% Synergy · Continuous Secretion", "explanation": "Exports bio-nylon amino-acid monomer into the alkaline supernatant."},
            {"slot": "M6 Cofactor Bus", "role": "0.54 Å [2Fe-2S] Ferredoxin Bus (A0A1N7D179)", "gate": "TM ≥ 0.93 · Pocket IoU = 95.1%", "explanation": "Supplies low-potential electrons for reductive saccharopine pathway flux."},
            {"slot": "M7 Chassis Armor", "role": "Halovivax TraB Consortium Lock (L0I886)", "gate": "99.2% Pocket IoU · CAI ≥ 0.75", "explanation": "Stabilizes syntrophic plasmid retention across the two-strain soda-lake co-culture."},
            {"slot": "Stage B", "role": "Saccharopine → L-Lysine / Bio-Nylon-6 Precursor", "gate": "2,141 GiST Pockets · ΔpH = 0.2", "explanation": "Fixes detoxified mine nitrogen into polymer-grade chiral polyamide monomer."},
        ],
        "scientist_bench_notes": "Maintain reactor pH strictly ≥ 9.6 in 2.0 M Na₂CO₃/NaCl medium; track CN⁻ disappearance alongside extracellular L-lysine / α-aminoadipate accumulation by OPA pre-column derivatization HPLC.",
    },
    "comp-sodalake-chitin-to-galactofuranosyl-prebiotic": {
        "pipeline_kind": "composite_7x7",
        "display_title": "7/7 Composite · Soda-Lake Shrimp Chitin + Salted Whey → Antiviral Galactofuranosyl Glycan",
        "short_description": "Co-valorizes crustacean shell chitin and salted dairy whey at identical soda-lake conditions (45°C, ΔT = 0°C, pH 9.5–9.8) to couple glucosamine with rare UDP-galactofuranose into self-assembled prebiotic/antiviral glycan micro-granules.",
        "why_it_matters": "Combines two major high-salt coastal/agro-industrial wastes with zero heating/cooling step (ΔT = 0°C) or freshwater dilution.",
        "biochemical_mechanism": "Stage A liberates soluble glucosamine from chitin at 45°C, pH 9.8; Stage B generates UDP-Galf from whey lactose via 0.44 Å GalE + 0.78 Å Glf at 45°C, pH 9.5; M6 YchF NTPase (A0A3R7DZ70) recharges UDP-sugar donors while M5 Phasin coat (L0AF11) self-assembles harvestable glycan micro-granules.",
        "modules_guide": [
            {"slot": "Stage A", "role": "Alkaline Shrimp-Shell Chitin → Glucosamine", "gate": "45°C, pH 9.8 · DUF5816 GNAT", "explanation": "Provides the amino-sugar acceptor backbone from crustacean waste."},
            {"slot": "M5 Exporter", "role": "Natronobacterium Phasin Granule Coat (L0AF11)", "gate": "82.9% Synergy · Gravity-Harvestable", "explanation": "Packages synthesized glycans into phase-separated micro-granules for low-cost filtration."},
            {"slot": "M6 Cofactor Bus", "role": "Halopiger YchF ATPase/UTPase Bus (A0A3R7DZ70)", "gate": "91.0% Pocket IoU · Nucleotide Recharge", "explanation": "Sustains UTP/UDP-sugar regeneration across coupled 96-hour runs."},
            {"slot": "M7 Chassis Armor", "role": "102.7 kDa SAM DNA Methyltransferase (L9VS02)", "gate": "0.86 Å RMSD · 92.3% IoU", "explanation": "Epigenetically shields heterologous glycan operons in Natronorubrum/Natrialba hosts."},
            {"slot": "Stage B", "role": "Salted Whey → UDP-Galactofuranose Coupling", "gate": "ΔT = 0°C · 130 GiST Pockets", "explanation": "Transfers rare furanosyl units onto glucosamine acceptors."},
        ],
        "scientist_bench_notes": "Co-feed deproteinized shrimp-shell chitin (20 g/L) and salted whey permeate (30 g/L lactose) in 2.5 M Na⁺ carbonate-buffered medium at 45°C; harvest phasin-coated granules by low-speed centrifugation (4,000 ×g) and characterize Galf-β-(1→6)-GlcN linkages by 2D HSQC NMR.",
    },
    # --- Curated Open Puzzles (3/4 & 2/4) ---
    "mediterranean-brine-archaeol-nanoliposome": {
        "pipeline_kind": "open_puzzle",
        "display_title": "Open Puzzle (2/4) · Hypersaline Archaeol Ether-Lipid Nanoliposome Synthase",
        "short_description": "Standalone solar-saltern Haloferax mediterranei pathway (38°C, pH 7.4, 3.2 M NaCl) with M1 (A0ACM8RP87 CDP-archaeol synthase) and M4 (A0ACN4YL36 phage integrase) already locked out-of-order, actively scouting Haloferax clade neighbors for missing M2 (GGGP synthase) and M3 (archaeol saturation reductase).",
        "why_it_matters": "Completing all 4 native Haloferax mediterranei slots enables single-strain hypersaline fermentation of pure archaeol ether lipids in non-sterile solar saltern brine—whose solved M1 and M4 enzymes are already reused today in the 7/7 Archaeosome vaccine cascade.",
        "biochemical_mechanism": "Converts endogenous C20 GGPP + sn-glycerol-1-phosphate via missing M2 GGGP/DGGGP prenyltransferases and M3 GGR saturation sink into CDP-activated archaeol bilayers (A0ACM8RP87, M1) integrated chromosomally via A0ACN4YL36 (M4).",
        "modules_guide": [
            {"slot": "🟢 M1 Locked", "role": "CDP-Archaeol Synthase (A0ACM8RP87)", "gate": "82.1% Gated Synergy · PASS", "explanation": "Solved dark-proteome Haloferax mediterranei headgroup-activating enzyme."},
            {"slot": "⏳ M2 Open", "role": "Awaiting GGGP / DGGGP Prenyltransferase", "gate": "Target: H. mediterranei TIM-Barrel / UbiA Prenyltransferase", "explanation": "Swarm frontier is actively screening Haloferax candidates for sn-G1P ether bond formation."},
            {"slot": "⏳ M3 Open", "role": "Awaiting Native H. mediterranei DGGGP Reductase", "gate": "Target: ≥88% Pocket IoU to Archaeal GGR", "explanation": "Needed to complete same-organism C=C ether-lipid saturation without cross-genus borrowing."},
            {"slot": "🟢 M4 Locked", "role": "Phage Integrase + YhbY RNA Beacon (A0ACN4YL36)", "gate": "Chromosomal Landing Pad · PASS", "explanation": "Locks native cassette expression in hypersaline brine."},
        ],
        "scientist_bench_notes": "Use the 🎯 Bait button on `/telemetry#puzzles-section` to prioritize Haloferax mediterranei TIM-barrel prenyltransferase neighbors in the Pending swarm queue; once M2 and M3 pass 3D Kabsch + RangeFinder gates, this puzzle auto-compiles onto the main 🧬 Pipelines screen.",
    },
    "pfas-short-chain-c4-mineralization": {
        "pipeline_kind": "open_puzzle",
        "display_title": "Open Puzzle (3/4 Near-Lock) · Short-Chain C4 PFBA/PFBS Leachate Defluorination",
        "short_description": "Near-complete (3/4 locked) hypersaline leachate pathway (45°C, pH 7.5) targeting ultra-mobile C4 perfluorobutanoate/perfluorobutanesulfonate groundwater plumes; only M3 (TPP-decarboxylase sink) awaits final 3D Kabsch PDB verification to graduate to 4/4.",
        "why_it_matters": "Short-chain C4 PFAS replaced banned C8 PFOA/PFOS in industrial coatings, but C4 compounds break through granular activated carbon 5–10× faster and accumulate in crops and drinking water.",
        "biochemical_mechanism": "M1 halophilic transporter/anchor concentrates C4 perfluoroanions at 45°C; M2 α/β-hydrolase/radical defluorinase attacks α-CF₂ bonds; open M3 thiamine-pyrophosphate (TPP) decarboxylase sink clears perfluoropropanoate intermediates while M4 crcB fluoride riboswitch (W9DPJ6) reports F⁻ release.",
        "modules_guide": [
            {"slot": "🟢 M1 Locked", "role": "Hypersaline Perfluoroanion Importer / Anchor", "gate": "Locked · 45°C Leachate Compatible", "explanation": "Captures water-soluble C4 PFBA/PFBS anions out of high-ionic-strength landfill leachate."},
            {"slot": "🟢 M2 Locked", "role": "C4 α-CF₂ Defluorinase Scissor", "gate": "Locked · V5TNY2 TPP Thermal Clamp", "explanation": "Cleaves recalcitrant C–F bonds on short-chain perfluorinated backbones."},
            {"slot": "⏳ M3 Open", "role": "Awaiting Thiamine-PP Decarboxylase Sink", "gate": "Candidate Halobellus limi (96.2% IoU) in Kabsch Queue", "explanation": "Final missing piece required to decarboxylate C3/C4 intermediates without stalling M2."},
            {"slot": "🟢 M4 Locked", "role": "crcB Fluoride Riboswitch + W9DPJ6 PDS Beacon", "gate": "Golden Gate Safe · CAI ≥ 0.75", "explanation": "Optical fluoride-release verification."},
        ],
        "scientist_bench_notes": "Monitor PFBA/PFBS parent disappearance and stoichiometric F⁻ balance (mol F⁻ released per mol C4 degraded) by LC-QTOF-MS + suppressed ion chromatography to rule out container wall sorption artifacts.",
    },
    "uranium-ewaste-acid-bioleaching": {
        "pipeline_kind": "open_puzzle",
        "display_title": "Open Puzzle (3/4 Near-Lock) · pH 1.8 Thermoacidophile E-Waste & Uranium Bioleaching",
        "short_description": "Extreme thermoacidophilic consortium (72°C, pH 1.8) with M2, M3, and M4 already locked out-of-order (missing only M1 acid-stable mineral biofilm anchor) to leach and selectively biomineralize rare earths, copper, and uranium from e-waste and low-grade ores.",
        "why_it_matters": "Printed circuit boards and mine tailings contain 10–50× higher rare-earth/precious-metal grades than virgin ore, but acid smelting emits toxic dioxins and SO₂. Thermoacidophilic bioleaching at 72°C, pH 1.8 dissolves metal sulfides cleanly in closed loops.",
        "biochemical_mechanism": "Locked M2 (A0A4D8RYL5 ferric/sulfur oxidoreductase) regenerates Fe³⁺ lixiviant at 72°C, pH 1.8; locked M3 (A4YDL8 polyphosphate/uranyl phosphatase sink) selectively precipitates dissolved UO₂²⁺/REE-phosphate; locked M4 (S2EBX9 heavy-metal riboswitch/sensor) regulates efflux; swarm is hunting M1 Sulfolobales S-layer/pilin mineral anchor.",
        "modules_guide": [
            {"slot": "⏳ M1 Open", "role": "Awaiting pH 1.8 Thermoacidophile Mineral Anchor", "gate": "Target: Sulfolobales / Acidianus S-Layer Adhesin (T_opt ≥ 70°C)", "explanation": "Must adhere to chalcopyrite/PCB surfaces in 0.016 M H₂SO₄ at 72°C without acid hydrolysis."},
            {"slot": "🟢 M2 Locked", "role": "Thermoacidophile Oxidoreductase Scissor (A0A4D8RYL5)", "gate": "Locked · 72°C, pH 1.8", "explanation": "Drives oxidative mineral dissolution via Fe²⁺ → Fe³⁺ / RISC oxidation."},
            {"slot": "🟢 M3 Locked", "role": "Acid Phosphatase Metal-Phosphate Sink (A4YDL8)", "gate": "Locked · Selective Metal Recovery", "explanation": "Precipitates target uranyl/rare-earth phosphates out of acidic pregnant leach solution."},
            {"slot": "🟢 M4 Locked", "role": "Heavy-Metal Transcriptional Sensor (S2EBX9)", "gate": "Locked · Acid Cytoplasm Adapted", "explanation": "Triggers metal-tolerance response when dissolved Cu²⁺/UO₂²⁺ peaks."},
        ],
        "scientist_bench_notes": "Culture Sulfolobus acidocaldarius / Metallosphaera sedula hosts in Brock basal salts at pH 1.8–2.0, 70°C; measure metal recovery efficiency across Cu, Au, Nd, Dy, and U by ICP-OES/ICP-MS.",
    },
    "human-gut-nitrite-ammonia-detox": {
        "pipeline_kind": "open_puzzle",
        "display_title": "Open Puzzle (3/4 Near-Lock) · Human-Gut Halophile Nitrite & Ammonia Detox Metabolon",
        "short_description": "Engineered gut-commensal Haloferax massiliensis metabolon (37°C, pH 6.8) built around the 0.21 Å A0A0D6JTS1 hub to clear carcinogenic luminal nitrite [NO₂⁻] and hyperammonemic NH₃ into benign L-glutamine/L-citrulline before nitrosamine formation.",
        "why_it_matters": "Processed-meat nitrite reacts with secondary amines in the GI tract to form mutagenic N-nitrosamines linked to colorectal carcinogenesis, while excess colonic ammonia drives hepatic encephalopathy in cirrhosis patients.",
        "biochemical_mechanism": "Locked M1 mucin/luminal anchor + M2 nitrite/nitrogen reductase convert reactive nitrogen intermediates at 37°C, pH 6.8; open M3 ATP-coupled glutamine/carbamoyl-phosphate sink locks NH₄⁺ into harmless amino acids while M4 NarX/NtrC sensor throttles expression to dietary load.",
        "modules_guide": [
            {"slot": "🟢 M1 Locked", "role": "Gut-Resident Haloferax Mucin/Surface Hub (A0A0D6JTS1)", "gate": "0.21 Å Core RMSD · 37°C Gut Adapted", "explanation": "Provides bile-salt-tolerant luminal scaffolding discovered in Haloferax massiliensis."},
            {"slot": "🟢 M2 Locked", "role": "Reactive Nitrite / Hydroxylamine Reductase", "gate": "Locked · Anaerobic Gut Active", "explanation": "Detoxifies luminal NO₂⁻ before N-nitroso reaction with dietary amines."},
            {"slot": "⏳ M3 Open", "role": "Awaiting Gut-Halophile Ammonia Assimilation Sink", "gate": "Target: Low-K_m Glutamine/Arginine Synthase", "explanation": "Swarm is scouting Haloferax/Halorussus clade to lock detoxified NH₄⁺ into amino acids."},
            {"slot": "🟢 M4 Locked", "role": "Anaerobic Nitrite/Ammonia Biosensor", "gate": "Locked · Gut pH 6.8", "explanation": "Activates pathway only during high-nitrite/ammonia meals."},
        ],
        "scientist_bench_notes": "Test in anaerobic SHIME / colonic simulator media (37°C, pH 6.8, 0.3% oxgall bile salts) spiked with 2 mM NaNO₂ + 10 mM NH₄Cl; quantify nitrite clearance (Griess reagent) and absence of NDMA nitrosamines by GC-MS/MS.",
    },
    "aswan-saltern-atp-potassium-osmostat": {
        "pipeline_kind": "open_puzzle",
        "display_title": "Open Puzzle (2/4 Seed) · Aswan Saltern Redox-ATPase & TrkA Potassium Osmostat",
        "short_description": "Bioenergetic chassis booster from Halopiger aswanensis (42°C, pH 8.5, 3.5 M NaCl) coupling redox-regulated YchF NTPase (A0A3R7DZ70) with TrkA K⁺ osmostat pumping to sustain ATP-hungry cell-free and whole-cell hypersaline biomanufacturing.",
        "why_it_matters": "Haloarchaea adopt a 'salt-in' strategy accumulating up to 4 M intracellular KCl instead of synthesizing costly organic osmolytes, saving massive ATP—if K⁺ uptake and nucleotide pools stay balanced.",
        "biochemical_mechanism": "Couples redox-gated nucleotide triphosphatase A0A3R7DZ70 with TrkA NAD⁺/NADH-sensing potassium transport; awaiting M1 membrane rhodopsin proton-pump anchor and M3 polyphosphate kinase ATP buffer.",
        "modules_guide": [
            {"slot": "⏳ M1 Open", "role": "Awaiting Bacteriorhodopsin Light-Driven H⁺ Pump", "gate": "Target: Halopiger Retinal Opsins", "explanation": "Provides light-driven proton-motive force to regenerate ATP in open solar ponds."},
            {"slot": "🟢 M2 Locked", "role": "Halopiger YchF Redox-Regulated NTPase (A0A3R7DZ70)", "gate": "91.0% Pocket IoU · Locked", "explanation": "Regulates ATP/GTP hydrolysis according to cellular redox poise."},
            {"slot": "⏳ M3 Open", "role": "Awaiting Polyphosphate Kinase 2 (PPK2) ATP Sink/Buffer", "gate": "Target: Reversible PolyP ↔ ATP Regeneration", "explanation": "Buffers ATP supply using cheap inorganic polyphosphate."},
            {"slot": "🟢 M4 Locked", "role": "TrkA RCK-Domain K⁺ Osmostat Gate", "gate": "NAD⁺/ATP Allosteric Lock", "explanation": "Maintains 3.5 M intracellular K⁺ ionic homeostasis."},
        ],
        "scientist_bench_notes": "Useful as an auxiliary ATP/osmotic chassis module for any hypersaline bioprocess; assay ATP/ADP ratios via luciferin-luciferase bioluminescence in 3.0 M KCl buffer.",
    },
    "soda-lake-archaeosine-trna-hyperthermoshield": {
        "pipeline_kind": "open_puzzle",
        "display_title": "Open Puzzle (2/4 Seed) · 7-Deazaguanine Archaeosine tRNA D-Loop Hyper-Thermoshield",
        "short_description": "Translational fidelity armor (65°C, pH 9.0) installing positively charged 7-deazaguanine archaeosine (G⁺) at position 15 of archaeal tRNA D-loops so ribosomes keep translating chimeric enzymes accurately under simultaneous heat and alkaline stress.",
        "why_it_matters": "At ≥65°C and pH 9.0, unmodified tRNAs lose tertiary L-fold Mg²⁺ coordination between the D- and T-loops, causing ribosomal frameshifting and premature translation arrest during high-yield enzyme expression.",
        "biochemical_mechanism": "Queuosine/archaeosine tRNA-guanine transglycosylase (ArcTGT) exchanges G15 for preQ₀, followed by ArcS amidinotransferase conversion to positively charged archaeosine G⁺15 that electrostatically replaces labile Mg²⁺.",
        "modules_guide": [
            {"slot": "🟢 M1 Locked", "role": "tRNA D-Loop Recognition & ArcTGT Scaffold", "gate": "Locked · Position G15 Specific", "explanation": "Binds the elbow region of archaeal tRNAs at high temperature."},
            {"slot": "⏳ M2 Open", "role": "Awaiting PreQ₀ Synthase / QueC-QueD-QueE Cassette", "gate": "Target: GTP → 7-Cyano-7-Deazaguanine", "explanation": "Supplies the 7-deazapurine base precursor from GTP."},
            {"slot": "🟢 M3 Locked", "role": "ArcS / Ferredoxin Amidinotransferase Sink", "gate": "Locked · Installs G⁺15 Positive Charge", "explanation": "Converts cyano precursor into thermostabilizing archaeosine G⁺."},
            {"slot": "⏳ M4 Open", "role": "Awaiting Ribosomal Translational Fidelity Reporter", "gate": "Target: Split-Fluorescent Readthrough Sensor", "explanation": "Quantifies suppression of thermal frameshifting at 65°C."},
        ],
        "scientist_bench_notes": "Quantify G⁺15 tRNA modification stoichiometry by nuclease P1 / alkaline phosphatase digestion followed by triple-quadrupole LC-MS/MS (m/z 325 → 193 transition).",
    },
    "soda-lake-thiooxidans-saccharopine-bioplastic": {
        "pipeline_kind": "open_puzzle",
        "display_title": "Open Puzzle (2/4 Seed) · Soda-Lake Ferredoxin-Coupled Saccharopine / Bio-Nylon Precursor",
        "short_description": "Alkaline soda-lake pathway (44°C, pH 9.6) converting α-aminoadipate and fixed nitrogen via saccharopine reductase into chiral L-lysine / polyamide-6,6 & nylon-6 bioplastic monomers—already serving as Stage B of the 7/7 Cyanide-to-BioNylon composite.",
        "why_it_matters": "Petrochemical nylon monomer production (adipic acid / caprolactam) accounts for ~5–8% of global anthropogenic nitrous oxide (N₂O, 273× CO₂ warming potential). Alkaline bioconversion eliminates N₂O emissions entirely.",
        "biochemical_mechanism": "Uses [2Fe-2S] ferredoxin-assisted reductive condensation of α-aminoadipate semialdehyde + glutamate into saccharopine (A0A1I6RVL3), cleaved by saccharopine dehydrogenase into L-lysine for decarboxylation/cyclization to bio-caprolactam.",
        "modules_guide": [
            {"slot": "⏳ M1 Open", "role": "Awaiting Alkaline α-Ketoacid / Amine Uptake Anchor", "gate": "Target: pH 9.6 Dicarboxylate Importer", "explanation": "Imports charged dicarboxylate substrates across high-pH membranes."},
            {"slot": "🟢 M2 Locked", "role": "Saccharopine Reductase / Dehydrogenase (A0A1I6RVL3)", "gate": "Locked · NAD(P)H/Ferredoxin Coupled", "explanation": "Catalyzes chiral C–N bond formation toward L-lysine."},
            {"slot": "🟢 M3 Locked", "role": "AI-2E Monomer Efflux Sink (A0A4U5J8Q2)", "gate": "Locked · Continuous Extracellular Export", "explanation": "Prevents intracellular lysine feedback inhibition by exporting monomer."},
            {"slot": "⏳ M4 Open", "role": "Awaiting LysG / Riboswitch L-Lysine Biosensor", "gate": "Target: mM-Range Extracellular Readout", "explanation": "Enables high-throughput droplet sorting of high-titer producers."},
        ],
        "scientist_bench_notes": "Couple purified L-lysine output with lysine decarboxylase (CadA) to produce 1,5-diaminopentane (cadaverine) for drop-in bio-polyamide PA5,6 polymerization.",
    },
    # --- LLM-Backfilled Auto-Spawned Extremophile Clade Seeds (8/8 Enriched) ---
    "auto-halobaculum-organic-machine": {
        "pipeline_kind": "open_puzzle",
        "backfill_status": "llm_enriched",
        "display_title": "Auto-Spawned Seed (2/4) · Halobaculum Stationary-Phase Stress-Gated Biotransformation",
        "short_description": "Pairs Halobaculum integral membrane anchor/transporter A0A6B0SN02 with YeaH/YhbH stationary-phase ribosome/stress regulator A0A6B0T6Y3 to decouple biomass growth from high-density hypersaline bioconversion.",
        "why_it_matters": "High-salt bioprocesses waste carbon on cell division unless stationary-phase regulators redirect metabolic energy exclusively into enzyme catalysis once target optical density is reached.",
        "biochemical_mechanism": "A0A6B0SN02 anchors substrate import across the archaeal ether-lipid membrane while A0A6B0T6Y3 stabilizes stationary-phase translational machinery; swarm is hunting Halobaculum M2 catalytic hydrolase/oxidoreductase and M3 product sink.",
        "modules_guide": [
            {"slot": "🟢 Locked Hub", "role": "A0A6B0SN02 (Integral Membrane Transporter)", "gate": "Halobaculum Clade Lock", "explanation": "Mediates solute transport across 3.5 M NaCl archaeal membranes."},
            {"slot": "🟢 Locked Hub", "role": "A0A6B0T6Y3 (YeaH/YhbH Stationary-Phase Regulator)", "gate": "High-Density Growth-Decoupled Gate", "explanation": "Protects translational capacity during prolonged non-dividing catalysis."},
            {"slot": "⏳ Open M2/M3", "role": "Awaiting Halobaculum Scissor & Metabolic Sink", "gate": "8/8 RangeFinder GiST + TM ≥ 0.75", "explanation": "Swarm is screening Halobaculum dark-proteome neighbors to complete the 4-phase loop."},
        ],
        "scientist_bench_notes": "Assay in two-stage growth-then-production hypersaline cultures (3.4 M NaCl, 40°C) using phosphate/nitrogen limitation to trigger YeaH/YhbH-mediated stationary-phase catalysis.",
    },
    "auto-haloplanus-organic-machine": {
        "pipeline_kind": "open_puzzle",
        "backfill_status": "llm_enriched",
        "display_title": "Auto-Spawned Seed (2/4) · Haloplanus MFS Acid/Halide Efflux & Genotoxic-Shield Chassis",
        "short_description": "Combines Haloplanus rallus Major Facilitator Superfamily transporter A0A6B9FC67 (85.8% Pocket IoU, also reused as M5 in the C4-PFAS composite) with Replication Protein A (RPA) ssDNA repair shield A0A1H3WVL0 for harsh chemical leachate bioprocessing.",
        "why_it_matters": "Industrial landfill leachates combine high salt, halogenated organic acids, and DNA-damaging UV/oxidative radicals; pairing active MFS efflux with enhanced ssDNA repair keeps whole-cell biocatalysts viable.",
        "biochemical_mechanism": "A0A6B9FC67 pumps toxic halo-organic acids/halides across the membrane using the proton/sodium gradient while A0A1H3WVL0 coats single-stranded DNA replication forks against oxidative strand breaks.",
        "modules_guide": [
            {"slot": "🟢 Locked Hub", "role": "A0A6B9FC67 (MFS Solute/Halide Transporter)", "gate": "85.8% Pocket IoU · Keystone Hub", "explanation": "Prevents intracellular product/halide toxicity via active membrane efflux."},
            {"slot": "🟢 Locked Hub", "role": "A0A1H3WVL0 (Archaeal RPA ssDNA-Binding Protein)", "gate": "UV/Oxidative Genotoxic Shield", "explanation": "Stabilizes replication and repair intermediates under harsh leachate stress."},
            {"slot": "⏳ Open Slots", "role": "Awaiting Haloplanus Primary Scissor & Sink", "gate": "8/8 RangeFinder GiST", "explanation": "Active frontier scouting within Haloplanus rallus / Haloplanus natans."},
        ],
        "scientist_bench_notes": "Benchmark host survival and efflux flux in 2.8 M NaCl minimal medium spiked with 5–20 mM fluorinated/chlorinated short-chain carboxylates.",
    },
    "auto-halorubrum-organic-machine": {
        "pipeline_kind": "open_puzzle",
        "backfill_status": "llm_enriched",
        "display_title": "Auto-Spawned Seed (2/4) · Halorubrum Lipoprotein Vesicle Tether & ArdC Plasmid Armor",
        "short_description": "Couples Halorubrum membrane-anchored lipoprotein A0A2G1WIW7 with rescued DUF955 → ArdC antirestriction ssDNA-binding protein A0A521EQL2 (82.7% Synergy) to enable conjugative delivery of surface-displayed enzymes across wild halophile consortia.",
        "why_it_matters": "Non-sterile open brine ponds rely on multi-species consortia where restriction endonucleases normally destroy incoming engineered plasmids during conjugation.",
        "biochemical_mechanism": "A0A521EQL2 transiently coats incoming conjugative ssDNA to block host Type I/II restriction cleavage, allowing stable expression of A0A2G1WIW7-tethered extracellular lipoprotein biocatalysts.",
        "modules_guide": [
            {"slot": "🟢 Locked Hub", "role": "A0A2G1WIW7 (Sec/Tat Lipoprotein Surface Anchor)", "gate": "Archaeosortase/Lipobox Verified", "explanation": "Displays fused catalytic domains on the outer face of the Halorubrum S-layer/membrane."},
            {"slot": "🟢 Locked Hub", "role": "A0A521EQL2 (Rescued DUF955 → ArdC Antirestriction)", "gate": "82.7% Gated Synergy · Keystone Hub", "explanation": "Protects conjugative DNA transfer across non-model Halorubrum strains."},
            {"slot": "⏳ Open M2/M3", "role": "Awaiting Surface-Displayed Hydrolase & Sink", "gate": "Halorubrum Clade Lock", "explanation": "Scouting extracellular polymer/ester hydrolases in Halorubrum."},
        ],
        "scientist_bench_notes": "Verify outer-membrane/vesicle localization of A0A2G1WIW7 fusions by proteinase K shaving and differential ultracentrifugation of Halorubrum extracellular vesicles.",
    },
    "auto-halostagnicola-organic-machine": {
        "pipeline_kind": "open_puzzle",
        "backfill_status": "llm_enriched",
        "display_title": "Auto-Spawned Seed (2/4) · Halostagnicola TFIIB-Driven Chiral Amine / Saccharopine Factory",
        "short_description": "Pairs Halostagnicola NADP⁺-dependent saccharopine dehydrogenase A0A1I6RVL3 with rescued DUF7117 → 0.75 Å archaeal TFIIB zinc-ribbon transcription factor W0JQR7 (94.1% IoU) for high-level chiral amino-acid/polyamide precursor synthesis.",
        "why_it_matters": "Strong, orthogonal transcriptional initiation via dedicated archaeal TFIIB paralogs (W0JQR7) overcomes weak heterologous expression of NADP(H)-dependent reductive aminases in hypersaline hosts.",
        "biochemical_mechanism": "W0JQR7 recruits archaeal RNA polymerase selectively to TATA/BRE promoters driving A0A1I6RVL3 reductive C–N condensation of α-ketoglutarate/α-aminoadipate intermediates.",
        "modules_guide": [
            {"slot": "🟢 Locked Hub", "role": "A0A1I6RVL3 (Saccharopine Dehydrogenase NADP⁺)", "gate": "Keystone Chiral Amine Enzyme", "explanation": "Catalyzes reversible stereoselective C–N bond formation for L-lysine/bio-nylon precursors."},
            {"slot": "🟢 Locked Hub", "role": "W0JQR7 (0.75 Å Rescued DUF7117 → TFIIB Factor)", "gate": "TM = 0.974 · Pocket IoU = 94.1%", "explanation": "Orthogonal zinc-ribbon basal transcription factor boosting pathway transcription."},
            {"slot": "⏳ Open M1/M3", "role": "Awaiting Substrate Importer & NADPH Regeneration Sink", "gate": "Halostagnicola Clade Lock", "explanation": "Scouting glucose-6-phosphate/formate dehydrogenase NADPH partners."},
        ],
        "scientist_bench_notes": "Track reductive amination velocity spectrophotometrically via NADPH oxidation at 340 nm in 2.5 M KCl, pH 8.8.",
    },
    "auto-haloterrigena-organic-machine": {
        "pipeline_kind": "open_puzzle",
        "backfill_status": "llm_enriched",
        "display_title": "Auto-Spawned Seed (2/4) · Haloterrigena Photo-Redox Assembly & CBS Energy-Gated Channel",
        "short_description": "Links Haloterrigena photo-cofactor assembly protein A0A8T8E2F7 with CBS-domain AMP/ATP-sensing membrane exporter M0CJ98 to couple solar brine phototrophy with energy-gated metabolite release.",
        "why_it_matters": "Open sunlit saltern ponds offer abundant free photon energy; gating product export via tandem Bateman (CBS) domains prevents premature ATP/metabolite leakage in the dark.",
        "biochemical_mechanism": "A0A8T8E2F7 assists chromophore/tetrapyrrole cofactor insertion while M0CJ98's cytosolic CBS dyad opens membrane export channels only when cellular [ATP]/[AMP] exceeds threshold.",
        "modules_guide": [
            {"slot": "🟢 Locked Hub", "role": "A0A8T8E2F7 (Photo-Cofactor Assembly Scaffold)", "gate": "Locked · Haloterrigena Clade", "explanation": "Chaperones light-harvesting / redox prosthetic group maturation."},
            {"slot": "🟢 Locked Hub", "role": "M0CJ98 (CBS-Domain Energy-Sensing Exporter)", "gate": "Allosteric Adenyl-Nucleotide Gate", "explanation": "Couples transmembrane efflux directly to high cellular energy charge."},
            {"slot": "⏳ Open M2/M3", "role": "Awaiting Photo-Coupled Oxidoreductase & Sink", "gate": "8/8 RangeFinder GiST", "explanation": "Scouting carotenoid/terpenoid and redox enzymes in Haloterrigena."},
        ],
        "scientist_bench_notes": "Compare product efflux under 520–580 nm green-orange illumination vs. dark controls in Haloterrigena turkmenica cultures.",
    },
    "auto-natrialba-organic-machine": {
        "pipeline_kind": "open_puzzle",
        "backfill_status": "llm_enriched",
        "display_title": "Auto-Spawned Seed (2/4) · Natrialba ChsH2 Sterol/Acyl-CoA β-Oxidation & CBS Valve",
        "short_description": "Pairs Natrialba ChsH2 C-terminal OB-fold MaoC-like acyl-CoA hydratase M0A8H8 with CBS-domain energy-gated transporter M0AWC6 (pH 9.5–10.0) to valorize recalcitrant branched sterol side chains and industrial lipid soaps into propionyl-/acetyl-CoA.",
        "why_it_matters": "Alkaline soapstock and phytosterol wastes from vegetable-oil refining are insoluble at neutral pH yet disperse readily in pH 9.8 soda-lake brines where Natrialba β-oxidation complexes thrive.",
        "biochemical_mechanism": "M0A8H8 recruits steroyl/branched enoyl-CoA substrates via its OB-fold regulatory domain for stereospecific hydration, paired with M0AWC6 nucleotide-sensing export.",
        "modules_guide": [
            {"slot": "🟢 Locked Hub", "role": "M0A8H8 (ChsH2 OB-Fold Enoyl-CoA Hydratase)", "gate": "Bulky Branched-Chain Acyl-CoA Pocket", "explanation": "Hydrates sterol/branched α,β-unsaturated acyl-CoA thioesters in alkaline cytoplasm."},
            {"slot": "🟢 Locked Hub", "role": "M0AWC6 (CBS-Domain Energy-Gated Membrane Valve)", "gate": "Soda-Lake pH 9.8 Compatible", "explanation": "Regulates ion/metabolite homeostasis during high-flux β-oxidation."},
            {"slot": "⏳ Open M1/M3", "role": "Awaiting Acyl-CoA Synthetase Anchor & Aldolase Sink", "gate": "Natrialba Clade Lock", "explanation": "Scouting ChsH1 heterotetramer partners and retro-aldolase sinks (Ltp2 homologs)."},
        ],
        "scientist_bench_notes": "Co-express ChsH2 (M0A8H8) with its cognate ChsH1 catalytic subunit to form the active α₂β₂ hydratase complex; assay on trans-2-enoyl-CoA or 3-oxo-cholest-4-en-26-oyl-CoA at 263 nm.",
    },
    "auto-natrinema-organic-machine": {
        "pipeline_kind": "open_puzzle",
        "backfill_status": "llm_enriched",
        "display_title": "Auto-Spawned Seed (2/4) · Natrinema Thermotolerant tRNA-Shielded Membrane Bioreactor",
        "short_description": "Combines Natrinema membrane transporter A0A1I0FTI9 with archaeosine tRNA-ribosyltransferase A0A7D6CMP5 to sustain high-temperature, high-salinity continuous membrane biotransformations without translational collapse.",
        "why_it_matters": "Continuous immobilized halophile bioreactors operating above 50°C suffer gradual ribosome attrition unless tRNA D-loops are reinforced with 7-deazaguanine archaeosine.",
        "biochemical_mechanism": "A0A7D6CMP5 installs preQ₀ at tRNA position G15 to lock tertiary tRNA folding under heat+salt stress, maintaining steady synthesis of A0A1I0FTI9 membrane transport complexes.",
        "modules_guide": [
            {"slot": "🟢 Locked Hub", "role": "A0A1I0FTI9 (Natrinema Integral Membrane Permease)", "gate": "Locked · 3.5 M NaCl Stable", "explanation": "Handles substrate uptake across branched phytanyl ether membranes."},
            {"slot": "🟢 Locked Hub", "role": "A0A7D6CMP5 (Archaeosine tRNA-Ribosyltransferase)", "gate": "Thermal Translational Armor", "explanation": "Prevents tRNA unfolding during multi-day 50–55°C bioreactor runs."},
            {"slot": "⏳ Open M2/M3", "role": "Awaiting Natrinema Thermostable Hydrolase & Sink", "gate": "Natrinema Clade Lock", "explanation": "Scouting Natrinema pellirubrum protease/esterase neighbors."},
        ],
        "scientist_bench_notes": "Ideal chassis seed for high-temperature hypersaline peptide or ester bioconversions; monitor long-term specific productivity over 14-day chemostat runs at 50°C.",
    },
    "auto-natronomonas-organic-machine": {
        "pipeline_kind": "open_puzzle",
        "backfill_status": "llm_enriched",
        "display_title": "Auto-Spawned Seed (2/4) · Natronomonas AI-2E Efflux & 20S Proteasome Quality-Control Chassis",
        "short_description": "Couples Natronomonas salsuginis AI-2E amino-acid/monomer exporter A0A4U5J8Q2 (Keystone M5 hub) with 20S archaeal proteasome subunit A0A9R1D6B9 to clear misfolded proteins while continuously secreting alkaline bioplastic monomers.",
        "why_it_matters": "At pH 9.8–10.5, oxidative deamidation damages overexpressed heterologous enzymes; active 20S proteasomal clearance recycles damaged polypeptides into fresh amino acids while AI-2E exports target monomer.",
        "biochemical_mechanism": "A0A9R1D6B9 degrades oxidatively misfolded chains in an Ntn-hydrolase threonine chamber, preventing inclusion bodies, while A0A4U5J8Q2 exports small polar carboxylates/amines across the soda-lake membrane.",
        "modules_guide": [
            {"slot": "🟢 Locked Hub", "role": "A0A4U5J8Q2 (AI-2E Family Efflux Exporter)", "gate": "82.7% Synergy · Keystone Hub", "explanation": "Secretes dicarboxylate/amino-acid monomers without cell lysis at pH 9.8."},
            {"slot": "🟢 Locked Hub", "role": "A0A9R1D6B9 (Archaeal 20S Proteasome Core Subunit)", "gate": "Alkaline Proteostasis Sink", "explanation": "Clears misfolded protein aggregates during prolonged alkaline fermentation."},
            {"slot": "⏳ Open M2/M4", "role": "Awaiting Natronomonas Primary Synthase & Sensor", "gate": "Natronomonas Clade Lock", "explanation": "Scouting Natronomonas pharaonis / salsuginis carbon-nitrogen lyases."},
        ],
        "scientist_bench_notes": "Cultivate in soda-lake carbonate medium (pH 9.8, 3.0 M total Na⁺); measure extracellular monomer titer alongside soluble-vs-insoluble recombinant protein fractions by SDS-PAGE.",
    },
}


def ensure_dossiers_schema(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bio_pipeline_dossiers (
                pipeline_id TEXT PRIMARY KEY,
                pipeline_kind TEXT NOT NULL,
                display_title TEXT NOT NULL,
                short_description TEXT NOT NULL,
                why_it_matters TEXT NOT NULL,
                biochemical_mechanism TEXT NOT NULL,
                modules_guide_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                scientist_bench_notes TEXT NOT NULL,
                reproducible_sql TEXT NOT NULL,
                linked_blogs_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                linked_notebooks_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                backfill_status TEXT NOT NULL DEFAULT 'curated',
                llm_model TEXT,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
    conn.commit()


def _match_blogs_for_pipeline(pipeline_id: str, hub_uids: List[str], extra_blog_posts: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, str]]:
    seen_slugs = set()
    matched: List[Dict[str, str]] = []

    # Normalize common alias (`pet-plastics-upcycling` <-> `plastics-upcycling`)
    aliases = {pipeline_id}
    if pipeline_id == "plastics-upcycling":
        aliases.add("pet-plastics-upcycling")
    elif pipeline_id == "pet-plastics-upcycling":
        aliases.add("plastics-upcycling")

    for entry in PIPELINE_BLOG_REGISTRY:
        if aliases.intersection(entry.get("pipelines") or []):
            seen_slugs.add(entry["slug"])
            matched.append(
                {
                    "slug": entry["slug"],
                    "date": entry["date"],
                    "title": entry["title"],
                    "url": entry["url"],
                    "relevance": entry["relevance"],
                }
            )

    hub_set = {u for u in (hub_uids or []) if u}
    for bp in (extra_blog_posts or []):
        slug = bp.get("slug") or ""
        if not slug or slug in seen_slugs:
            continue
        bp_pipe = bp.get("pipeline") or ""
        bp_pair = set(bp.get("pair") or [])
        if bp_pipe in aliases or (hub_set and hub_set.intersection(bp_pair)):
            seen_slugs.add(slug)
            matched.append(
                {
                    "slug": slug,
                    "date": bp.get("date", ""),
                    "title": bp.get("title", slug),
                    "url": bp.get("url", f"https://ideia.me/{slug}"),
                    "relevance": f"Featured discovery pair ({' × '.join(bp.get('pair') or [])}) connected to {pipeline_id}.",
                }
            )

    # Always ensure even brand-new auto-spawned halophile puzzles link to the platform overview
    if not matched:
        matched.append(
            {
                "slug": "bio-pipelines-intro",
                "date": "2026-11-24",
                "title": "Introducing bio-pipelines: The Closed-Loop Synthetic Biology Compiler & Open Puzzle Board",
                "url": "https://ideia.me/bio-pipelines-intro",
                "relevance": "Explains how autonomous swarm discoveries graduate from 2/4 seeds to 4/4 compiled RK4 pipelines.",
            }
        )
    return matched


def _build_notebooks_list(pipeline_id: str) -> List[Dict[str, str]]:
    nbs: List[Dict[str, str]] = [
        {
            "title": f"Living Scientist Notebook: {pipeline_id}.ipynb",
            "repo": "bio-pipelines",
            "url": f"/api/pipeline_notebook/{pipeline_id}.ipynb",
            "path": f"notebooks/{pipeline_id}.ipynb",
            "description": "Runnable Jupyter notebook with PostgreSQL 18 + pg_bio SQL queries, Pareto candidate screening, 48h RK4 ODE kinetics, and bench protocol notes.",
        }
    ]
    for extra in COMPANION_EXPERIMENTS_MAP.get(pipeline_id, []):
        nbs.append(extra)
    return nbs


def _default_reproducible_sql(pipeline_id: str, kind: str, kcat1: float = 25.0, km1: float = 360.0, kcat2: float = 44.0, km2: float = 26.0, ki: float = 19.0, boost: float = 9.0) -> str:
    if kind == "composite_7x7":
        return (
            f"-- Inspect 7-Phase Composite Super-Pipeline & Coupled 96h RK4 Trajectory\n"
            f"SELECT composite_id, upstream_pipeline, downstream_pipeline,\n"
            f"       handoff_molecule_label, handoff_matching_pockets, coupled_96h_yield_pct\n"
            f"FROM bio_composite_super_pipelines\n"
            f"WHERE composite_id = '{pipeline_id}';\n\n"
            f"SELECT time_hr, substrate_u_m, intermediate_u_m, sink_product_u_m, fractional_conversion\n"
            f"FROM simulate_cascade_kinetics({kcat1}, {km1}, {kcat2}, {km2}, {ki}, {boost}, 1000.0, 96.0, 96)\n"
            f"WHERE time_hr IN (0, 12, 24, 48, 72, 96);"
        )
    if kind == "open_puzzle":
        return (
            f"-- Inspect Locked Hubs, Open Slots & SQL Validation Gates for '{pipeline_id}'\n"
            f"SELECT p.puzzle_id, p.slots_filled, p.regime_envelope, s.phase_num, s.module_role,\n"
            f"       s.is_locked, s.assigned_uniprot, s.target_organism, s.sql_gate\n"
            f"FROM bio_pipeline_puzzles p\n"
            f"JOIN bio_puzzle_slots s USING (puzzle_id)\n"
            f"WHERE p.puzzle_id = '{pipeline_id}'\n"
            f"ORDER BY s.phase_num;"
        )
    return (
        f"-- 1. Screen Top M1 Anchor × M2 Scissor Candidates in pg_bio for '{pipeline_id}'\n"
        f"SELECT module_role, uniprot_id, organism_name, mw_kda, isoelectric_pi, gravy_hydropathy\n"
        f"FROM bio_domain_atlas\n"
        f"WHERE pipeline_family = '{pipeline_id}'\n"
        f"ORDER BY module_role, gravy_hydropathy DESC\n"
        f"LIMIT 12;\n\n"
        f"-- 2. Solve 48-Hour Coupled 4-Module RK4 Bioreactor Trajectory\n"
        f"SELECT time_hr, ROUND(substrate_u_m::numeric, 1) AS sub_um,\n"
        f"       ROUND(intermediate_u_m::numeric, 2) AS int_um,\n"
        f"       ROUND(sink_product_u_m::numeric, 1) AS prod_um,\n"
        f"       ROUND((fractional_conversion * 100)::numeric, 1) AS yield_pct\n"
        f"FROM simulate_cascade_kinetics({kcat1}, {km1}, {kcat2}, {km2}, {ki}, {boost}, 1000.0, 48.0, 48)\n"
        f"WHERE time_hr::int % 8 = 0;"
    )


def _try_llm_enrich_dossier(context_payload: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """
    Optional live LLM enrichment when GEMINI_API_KEY is available in the environment.
    Strictly grounded on PostgreSQL metadata (UniProt IDs, SMILES, T/pH, SQL gates) so
    identifiers are never hallucinated. Returns None gracefully when offline/unconfigured.
    """
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.environ.get("PG_BIO_DOSSIER_MODEL", "gemini-2.5-flash")
    prompt = (
        "You are a senior synthetic biology and structural bioinformatics scientist documenting "
        "a newly discovered bioprocess pipeline in `bio-pipelines` + `pg_bio`. Using ONLY the exact "
        "proteins, organisms, SMILES, temperature/pH regime, and open/locked slots in the JSON below, "
        "return a JSON object with keys: short_description (1-2 clear sentences), why_it_matters "
        "(2-3 sentences explaining why this bioprocess combination is scientifically/industrially useful), "
        "biochemical_mechanism (2-3 sentences on substrate->intermediate->sink chemistry), and "
        "scientist_bench_notes (2-3 practical wet-lab/assay sentences).\n\n"
        f"PIPELINE_CONTEXT_JSON:\n{json.dumps(context_payload, ensure_ascii=False)}"
    )
    body = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=18) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
            txt = raw["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(txt)
            if all(k in parsed for k in ("short_description", "why_it_matters", "biochemical_mechanism", "scientist_bench_notes")):
                parsed["llm_model"] = model
                return parsed
    except Exception:
        return None
    return None


def _synthesize_auto_puzzle_dossier(pz_row: Dict[str, Any], slots: List[Dict[str, Any]], try_llm: bool = False) -> Dict[str, Any]:
    pid = pz_row["puzzle_id"]
    locked = [s for s in slots if s.get("is_locked")]
    open_slots = [s for s in slots if not s.get("is_locked")]
    locked_desc = ", ".join(
        f"M{s['phase_num']} {s['assigned_uniprot']} ({s.get('target_organism') or ''})" for s in locked
    ) or "seed modules"
    open_desc = ", ".join(
        f"M{s['phase_num']} ({s['module_role'].split('_', 1)[-1]})" for s in open_slots
    ) or "none"
    genus = pid.replace("auto-", "").replace("-organic-machine", "").capitalize()

    base = {
        "pipeline_kind": "open_puzzle",
        "display_title": pz_row.get("title") or pid,
        "short_description": (
            f"Auto-spawned extremophile {genus} bioprocess seed ({pz_row.get('slots_filled', 2)}/4 phases locked at "
            f"{pz_row.get('temp_c', 42)}°C, pH {pz_row.get('ph', 8.5)}): combines solved {locked_desc} while the "
            f"discovery swarm hunts compatible clade partners for {open_desc}."
        ),
        "why_it_matters": (
            f"Halophilic and haloalkaliphilic {genus} proteomes encode salt- and solvent-tolerant enzymes that remain "
            f"active in non-sterile high-ionic-strength brines where mesophilic E. coli enzymes precipitate. "
            f"Assembling a same-clade 4-module metabolon eliminates cross-host pH/salinity mismatches."
        ),
        "biochemical_mechanism": (
            f"Operates inside `{pz_row.get('regime_envelope', 'Hypersaline Brine')}` transforming `{pz_row.get('sub_label', 'Substrate')}` "
            f"through `{pz_row.get('int_label', 'Intermediate')}` into `{pz_row.get('prod_label', 'Sink Product')}` "
            f"(target bond: {pz_row.get('target_bond', 'catalytic scission')}). Organism rule: {pz_row.get('target_organism_rule', '')}"
        ),
        "modules_guide": [
            {
                "slot": f"{'🟢' if s['is_locked'] else '⏳'} M{s['phase_num']} {s['module_role'].split('_', 1)[-1]}",
                "role": f"{s['assigned_uniprot']} ({s['target_organism']})" if s["is_locked"] and s.get("assigned_uniprot") else (s.get("condition_summary") or "Open Slot"),
                "gate": s.get("sql_gate") or "8/8 RangeFinder GiST + TM ≥ 0.75",
                "explanation": s.get("metric_summary") or s.get("condition_summary") or "Awaiting convergent 3D fold & active-site pocket lock.",
            }
            for s in slots
        ],
        "scientist_bench_notes": (
            f"Express locked {genus} modules ({', '.join(s['assigned_uniprot'] for s in locked if s.get('assigned_uniprot'))}) "
            f"in Haloferax volcanii H1424 (1.5–2.5 M KCl/NaCl buffer at {pz_row.get('temp_c', 42)}°C, pH {pz_row.get('ph', 8.5)}) "
            f"to preserve acidic-surface halophilic folding; use 🎯 Bait on `/telemetry#puzzles-section` to accelerate missing {open_desc} resolution."
        ),
        "backfill_status": "auto_synthesized_pending_llm",
        "llm_model": None,
    }

    if try_llm:
        enriched = _try_llm_enrich_dossier({"puzzle": pz_row, "slots": slots})
        if enriched:
            base["short_description"] = enriched["short_description"]
            base["why_it_matters"] = enriched["why_it_matters"]
            base["biochemical_mechanism"] = enriched["biochemical_mechanism"]
            base["scientist_bench_notes"] = enriched["scientist_bench_notes"]
            base["backfill_status"] = "llm_enriched"
            base["llm_model"] = enriched.get("llm_model")
    return base


def build_jupyter_notebook_dict(dossier: Dict[str, Any]) -> Dict[str, Any]:
    """
    Constructs a valid nbformat v4.5 Jupyter Notebook (`.ipynb`) for scientists
    combining Markdown theory, clickable `ideia.me` research links, module gates,
    wet-lab notes, and runnable `psycopg` + `pg_bio` SQL & plotting cells.
    """
    pid = dossier["pipeline_id"]
    title = dossier["display_title"]
    blogs = dossier.get("linked_blogs") or []
    modules = dossier.get("modules_guide") or []

    blog_md = "\n".join(
        f"- **[{b['title']}]({b['url']})** ({b.get('date', '')}) — _{b.get('relevance', '')}_"
        for b in blogs
    ) or "- See `https://ideia.me` for companion discovery articles."

    mod_md = "\n".join(
        f"| **{m.get('slot', '')}** | {m.get('role', '')} | `{m.get('gate', '')}` | {m.get('explanation', '')} |"
        for m in modules
    )

    cells = [
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": [
                f"# 🧬 {title}\n",
                f"**Pipeline ID:** `{pid}` · **Kind:** `{dossier.get('pipeline_kind', '')}` · **Dossier Status:** `{dossier.get('backfill_status', 'curated')}`\n\n",
                f"> **Executive Summary:** {dossier.get('short_description', '')}\n\n",
                "## 1. Why This Pipeline Matters\n",
                f"{dossier.get('why_it_matters', '')}\n\n",
                "## 2. Biochemical Cascade & Reactor Mechanism\n",
                f"{dossier.get('biochemical_mechanism', '')}\n\n",
                "## 3. Module Architecture & Validation Gates\n",
                "| Slot | Functional Role | Biophysical / SQL Gate | Scientific Rationale |\n",
                "| :--- | :--- | :--- | :--- |\n",
                f"{mod_md}\n\n",
                "## 4. Wet-Lab & Analytical Bench Protocol Notes\n",
                f"{dossier.get('scientist_bench_notes', '')}\n\n",
                "## 5. Companion `ideia.me` Research Articles\n",
                f"{blog_md}\n",
            ],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "import os\n",
                "import psycopg\n",
                "import pandas as pd\n\n",
                "DB_URI = os.environ.get('PG_BIO_DB_URI', 'postgresql://jonatas@localhost:28818/bio_demo')\n",
                f"PIPELINE_ID = {pid!r}\n",
                "print('Connected target:', DB_URI, '| Pipeline:', PIPELINE_ID)\n",
            ],
        },
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": [
                "## 6. Reproducible In-Database `pg_bio` SQL Audit\n",
                "Execute the pipeline's canonical SQL queries directly against PostgreSQL 18 + `pg_bio`:\n",
            ],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "SQL_QUERY = \"\"\"\n",
                f"{dossier.get('reproducible_sql', '').strip()}\n",
                "\"\"\"\n\n",
                "with psycopg.connect(DB_URI) as conn:\n",
                "    for idx, stmt in enumerate([s.strip() for s in SQL_QUERY.split(';') if s.strip()], 1):\n",
                "        df = pd.read_sql_query(stmt, conn)\n",
                "        print(f'--- Result Set {idx} ({len(df)} rows) ---')\n",
                "        display(df)\n",
            ],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "# Inspect live dossier & linked literature stored inside PostgreSQL (`bio_pipeline_dossiers`)\n",
                "with psycopg.connect(DB_URI) as conn:\n",
                "    dossier_df = pd.read_sql_query(\n",
                "        'SELECT pipeline_id, pipeline_kind, backfill_status, updated_at, '\n",
                "        'jsonb_array_length(linked_blogs_json) AS linked_blogs '\n",
                "        'FROM bio_pipeline_dossiers WHERE pipeline_id = %s',\n",
                "        conn,\n",
                "        params=(PIPELINE_ID,),\n",
                "    )\n",
                "    display(dossier_df)\n",
            ],
        },
    ]

    return {
        "cells": cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.12"},
            "pg_bio_pipeline_id": pid,
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


def sync_and_backfill_pipeline_dossiers(
    conn: psycopg.Connection,
    presets: Optional[Dict[str, Dict[str, Any]]] = None,
    extra_blog_posts: Optional[List[Dict[str, Any]]] = None,
    try_llm: bool = False,
    write_notebooks_on_disk: bool = False,
) -> int:
    """
    Idempotently synchronizes `bio_pipeline_dossiers` across:
      1. Compiled 4/4 `PIPELINE_PRESETS`
      2. Open & Auto-Compiled `bio_pipeline_puzzles` (including auto-spawned `auto-*` puzzles)
      3. 7-Phase `bio_composite_super_pipelines`
    Preserves any previously `llm_enriched` rows while refreshing blog/notebook cross-links!
    """
    ensure_dossiers_schema(conn)

    # Load existing `llm_enriched` rows so we never overwrite an LLM-enriched description with a raw template
    existing_llm: Dict[str, Dict[str, Any]] = {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT pipeline_id, short_description, why_it_matters, biochemical_mechanism,
                   scientist_bench_notes, backfill_status, llm_model
            FROM bio_pipeline_dossiers
            WHERE backfill_status = 'llm_enriched';
            """
        )
        for r in cur.fetchall():
            existing_llm[r[0]] = {
                "short_description": r[1],
                "why_it_matters": r[2],
                "biochemical_mechanism": r[3],
                "scientist_bench_notes": r[4],
                "backfill_status": r[5],
                "llm_model": r[6],
            }

    # Gather live puzzles + slots
    puzzles_by_id: Dict[str, Dict[str, Any]] = {}
    slots_by_pz: Dict[str, List[Dict[str, Any]]] = {}
    composites_by_id: Dict[str, Dict[str, Any]] = {}

    with conn.cursor() as cur:
        try:
            cur.execute(
                """
                SELECT puzzle_id, title, regime_envelope, target_organism_rule, temp_c, ph,
                       sub_label, int_label, prod_label, target_bond, slots_filled, status
                FROM bio_pipeline_puzzles;
                """
            )
            for r in cur.fetchall():
                puzzles_by_id[r[0]] = {
                    "puzzle_id": r[0],
                    "title": r[1],
                    "regime_envelope": r[2],
                    "target_organism_rule": r[3],
                    "temp_c": float(r[4] or 37.0),
                    "ph": float(r[5] or 7.4),
                    "sub_label": r[6],
                    "int_label": r[7],
                    "prod_label": r[8],
                    "target_bond": r[9],
                    "slots_filled": int(r[10] or 0),
                    "status": r[11],
                }
            cur.execute(
                """
                SELECT puzzle_id, phase_num, module_role, is_locked, assigned_uniprot,
                       target_organism, condition_summary, sql_gate, metric_summary
                FROM bio_puzzle_slots
                ORDER BY puzzle_id, phase_num;
                """
            )
            for s in cur.fetchall():
                slots_by_pz.setdefault(s[0], []).append(
                    {
                        "phase_num": int(s[1] or 1),
                        "module_role": s[2] or "",
                        "is_locked": bool(s[3]),
                        "assigned_uniprot": s[4],
                        "target_organism": s[5],
                        "condition_summary": s[6],
                        "sql_gate": s[7],
                        "metric_summary": s[8],
                    }
                )
        except Exception:
            conn.rollback()
            ensure_dossiers_schema(conn)

        try:
            cur.execute(
                """
                SELECT composite_id, title, upstream_pipeline, downstream_pipeline,
                       handoff_molecule_label, handoff_mode, regime_delta_summary,
                       m5_exporter_uid, m5_exporter_org, m5_exporter_role,
                       m6_cofactor_uid, m6_cofactor_org, m6_cofactor_role,
                       m7_chassis_uid, m7_chassis_org, m7_chassis_role
                FROM bio_composite_super_pipelines;
                """
            )
            for c in cur.fetchall():
                composites_by_id[c[0]] = {
                    "composite_id": c[0],
                    "title": c[1],
                    "upstream_pipeline": c[2],
                    "downstream_pipeline": c[3],
                    "handoff_molecule_label": c[4],
                    "handoff_mode": c[5],
                    "regime_delta_summary": c[6],
                    "m5_uid": c[7], "m5_org": c[8], "m5_role": c[9],
                    "m6_uid": c[10], "m6_org": c[11], "m6_role": c[12],
                    "m7_uid": c[13], "m7_org": c[14], "m7_role": c[15],
                }
        except Exception:
            conn.rollback()
            ensure_dossiers_schema(conn)

        db_pipelines_by_id: Dict[str, Dict[str, Any]] = {}
        try:
            cur.execute(
                """
                SELECT pipeline_id, title, reactor_temp_c, reactor_ph, sub_label, int_label, prod_label,
                       target_bond, linker_name, sink_name, beacon_name, kcat1, km1, kcat2, km2, ki, boost
                FROM bio_pipelines;
                """
            )
            for bp in cur.fetchall():
                db_pipelines_by_id[bp[0]] = {
                    "title": bp[1],
                    "temp_c": float(bp[2] or 37.0),
                    "ph": float(bp[3] or 7.4),
                    "sub_label": bp[4],
                    "int_label": bp[5],
                    "prod_label": bp[6],
                    "target_bond": bp[7],
                    "linker_name": bp[8],
                    "sink_name": bp[9],
                    "beacon_name": bp[10],
                    "kcat1": float(bp[11] or 25.0),
                    "km1": float(bp[12] or 360.0),
                    "kcat2": float(bp[13] or 44.0),
                    "km2": float(bp[14] or 26.0),
                    "ki": float(bp[15] or 19.0),
                    "boost": float(bp[16] or 9.0),
                }
        except Exception:
            conn.rollback()
            ensure_dossiers_schema(conn)

    merged_presets = dict(db_pipelines_by_id)
    if presets:
        merged_presets.update(presets)

    all_ids = set(CURATED_PIPELINE_DOSSIERS.keys()) | set(merged_presets.keys()) | set(puzzles_by_id.keys()) | set(composites_by_id.keys())
    upserted = 0

    if write_notebooks_on_disk:
        os.makedirs(NOTEBOOKS_DIR, exist_ok=True)

    with conn.cursor() as cur:
        for pid in sorted(all_ids):
            preset = merged_presets.get(pid) or {}
            pz = puzzles_by_id.get(pid)
            comp = composites_by_id.get(pid)
            slots = slots_by_pz.get(pid, [])

            hub_uids: List[str] = [s["assigned_uniprot"] for s in slots if s.get("assigned_uniprot")]
            if comp:
                hub_uids.extend([comp["m5_uid"], comp["m6_uid"], comp["m7_uid"]])

            if pid in CURATED_PIPELINE_DOSSIERS:
                c_doc = CURATED_PIPELINE_DOSSIERS[pid]
                kind = c_doc["pipeline_kind"]
                doc = {
                    "pipeline_id": pid,
                    "pipeline_kind": kind,
                    "display_title": c_doc["display_title"],
                    "short_description": c_doc["short_description"],
                    "why_it_matters": c_doc["why_it_matters"],
                    "biochemical_mechanism": c_doc["biochemical_mechanism"],
                    "modules_guide": c_doc["modules_guide"],
                    "scientist_bench_notes": c_doc["scientist_bench_notes"],
                    "backfill_status": c_doc.get("backfill_status", "curated"),
                    "llm_model": c_doc.get("llm_model"),
                }
            elif pid in existing_llm and pz:
                auto_doc = _synthesize_auto_puzzle_dossier(pz, slots, try_llm=False)
                auto_doc.update(existing_llm[pid])
                auto_doc["pipeline_id"] = pid
                doc = auto_doc
                kind = doc["pipeline_kind"]
            elif pz:
                doc = _synthesize_auto_puzzle_dossier(pz, slots, try_llm=try_llm)
                doc["pipeline_id"] = pid
                kind = doc["pipeline_kind"]
            elif comp:
                kind = "composite_7x7"
                doc = {
                    "pipeline_id": pid,
                    "pipeline_kind": kind,
                    "display_title": comp["title"],
                    "short_description": f"Couples {comp['upstream_pipeline']} into {comp['downstream_pipeline']} via {comp['handoff_molecule_label']} ({comp['handoff_mode']}).",
                    "why_it_matters": comp["regime_delta_summary"],
                    "biochemical_mechanism": f"Transfers {comp['handoff_molecule_label']} across M5 ({comp['m5_uid']}), M6 ({comp['m6_uid']}), and M7 ({comp['m7_uid']}).",
                    "modules_guide": [
                        {"slot": "M5 Exporter", "role": f"{comp['m5_uid']} ({comp['m5_org']})", "gate": "PAINS-Free", "explanation": comp["m5_role"]},
                        {"slot": "M6 Cofactor Bus", "role": f"{comp['m6_uid']} ({comp['m6_org']})", "gate": "RangeFinder GiST", "explanation": comp["m6_role"]},
                        {"slot": "M7 Chassis Armor", "role": f"{comp['m7_uid']} ({comp['m7_org']})", "gate": "Consortium Stability", "explanation": comp["m7_role"]},
                    ],
                    "scientist_bench_notes": "Validate Stage A -> Stage B intermediate mass balance and cofactor recycling across 96-hour coupled runs.",
                    "backfill_status": "auto_synthesized_pending_llm",
                    "llm_model": None,
                }
            else:
                kind = "compiled_4x4"
                doc = {
                    "pipeline_id": pid,
                    "pipeline_kind": kind,
                    "display_title": preset.get("title", pid),
                    "short_description": f"4-module chimeric bioprocess converting {preset.get('sub_label', 'substrate')} into {preset.get('prod_label', 'sink product')} at {preset.get('temp_c', 37)}°C, pH {preset.get('ph', 7.4)}.",
                    "why_it_matters": f"Prevents competitive inhibition by {preset.get('int_label', 'intermediate')} using {preset.get('sink_name', 'Module 3 sink')}.",
                    "biochemical_mechanism": f"Cleaves {preset.get('target_bond', 'target bond')} across {preset.get('linker_name', '28 Å linker')} with {preset.get('beacon_name', 'M4 sensor')}.",
                    "modules_guide": [],
                    "scientist_bench_notes": "Verify kinetic parameters and 3D Kabsch domain clearance in pg_bio before wet-lab expression.",
                    "backfill_status": "auto_synthesized_pending_llm",
                    "llm_model": None,
                }

            sql_str = _default_reproducible_sql(
                pid,
                kind,
                float(preset.get("kcat1", 25.0)),
                float(preset.get("km1", 360.0)),
                float(preset.get("kcat2", 44.0)),
                float(preset.get("km2", 26.0)),
                float(preset.get("ki", 19.0)),
                float(preset.get("boost", 9.0)),
            )
            blogs = _match_blogs_for_pipeline(pid, hub_uids, extra_blog_posts=extra_blog_posts)
            notebooks = _build_notebooks_list(pid)

            doc["reproducible_sql"] = sql_str
            doc["linked_blogs"] = blogs
            doc["linked_notebooks"] = notebooks

            cur.execute(
                """
                INSERT INTO bio_pipeline_dossiers (
                    pipeline_id, pipeline_kind, display_title, short_description,
                    why_it_matters, biochemical_mechanism, modules_guide_json,
                    scientist_bench_notes, reproducible_sql, linked_blogs_json,
                    linked_notebooks_json, backfill_status, llm_model, updated_at
                ) VALUES (
                    %s, %s, %s, %s,
                    %s, %s, %s::jsonb,
                    %s, %s, %s::jsonb,
                    %s::jsonb, %s, %s, NOW()
                )
                ON CONFLICT (pipeline_id) DO UPDATE
                SET pipeline_kind = EXCLUDED.pipeline_kind,
                    display_title = EXCLUDED.display_title,
                    short_description = EXCLUDED.short_description,
                    why_it_matters = EXCLUDED.why_it_matters,
                    biochemical_mechanism = EXCLUDED.biochemical_mechanism,
                    modules_guide_json = EXCLUDED.modules_guide_json,
                    scientist_bench_notes = EXCLUDED.scientist_bench_notes,
                    reproducible_sql = EXCLUDED.reproducible_sql,
                    linked_blogs_json = EXCLUDED.linked_blogs_json,
                    linked_notebooks_json = EXCLUDED.linked_notebooks_json,
                    backfill_status = EXCLUDED.backfill_status,
                    llm_model = COALESCE(EXCLUDED.llm_model, bio_pipeline_dossiers.llm_model),
                    updated_at = NOW();
                """,
                (
                    pid,
                    doc["pipeline_kind"],
                    doc["display_title"],
                    doc["short_description"],
                    doc["why_it_matters"],
                    doc["biochemical_mechanism"],
                    json.dumps(doc["modules_guide"], ensure_ascii=False),
                    doc["scientist_bench_notes"],
                    sql_str,
                    json.dumps(blogs, ensure_ascii=False),
                    json.dumps(notebooks, ensure_ascii=False),
                    doc["backfill_status"],
                    doc["llm_model"],
                ),
            )
            upserted += 1

            if write_notebooks_on_disk and (pid in merged_presets or kind == "composite_7x7"):
                nb_path = os.path.join(NOTEBOOKS_DIR, f"{pid}.ipynb")
                nb_dict = build_jupyter_notebook_dict(doc)
                with open(nb_path, "w", encoding="utf-8") as fh:
                    json.dump(nb_dict, fh, indent=2, ensure_ascii=False)
                    fh.write("\n")

    conn.commit()
    return upserted


def fetch_all_dossiers_map(conn: psycopg.Connection) -> Dict[str, Dict[str, Any]]:
    ensure_dossiers_schema(conn)
    out: Dict[str, Dict[str, Any]] = {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT pipeline_id, pipeline_kind, display_title, short_description,
                   why_it_matters, biochemical_mechanism, modules_guide_json,
                   scientist_bench_notes, reproducible_sql, linked_blogs_json,
                   linked_notebooks_json, backfill_status, llm_model, updated_at
            FROM bio_pipeline_dossiers
            ORDER BY pipeline_id;
            """
        )
        for r in cur.fetchall():
            out[r[0]] = {
                "pipeline_id": r[0],
                "pipeline_kind": r[1],
                "display_title": r[2],
                "short_description": r[3],
                "why_it_matters": r[4],
                "biochemical_mechanism": r[5],
                "modules_guide": r[6] if isinstance(r[6], list) else json.loads(r[6] or "[]"),
                "scientist_bench_notes": r[7],
                "reproducible_sql": r[8],
                "linked_blogs": r[9] if isinstance(r[9], list) else json.loads(r[9] or "[]"),
                "linked_notebooks": r[10] if isinstance(r[10], list) else json.loads(r[10] or "[]"),
                "backfill_status": r[11],
                "llm_model": r[12],
                "updated_at": r[13].isoformat() if r[13] else None,
            }
    return out


def fetch_single_dossier(conn: psycopg.Connection, pipeline_id: str) -> Optional[Dict[str, Any]]:
    # Handle legacy aliases transparently
    alias_map = {
        "comp-habanero-terpene-to-archaeosome-smorf-vaccine": "comp-c20-ggpp-to-archaeosome-smorf-vaccine",
        "pet-plastics-upcycling": "plastics-upcycling",
    }
    lookup_id = alias_map.get(pipeline_id, pipeline_id)
    dmap = fetch_all_dossiers_map(conn)
    return dmap.get(lookup_id) or dmap.get(pipeline_id)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sync & backfill scientist pipeline dossiers and living .ipynb notebooks.")
    parser.add_argument("--llm", action="store_true", help="Call configured LLM (GEMINI_API_KEY) for uncurated auto-* pipelines.")
    parser.add_argument("--write-notebooks", action="store_true", help="Write runnable .ipynb scientist notebooks into notebooks/.")
    parser.add_argument("--list-pending", action="store_true", help="List pipelines with backfill_status = 'auto_synthesized_pending_llm'.")
    args = parser.parse_args()

    from swarm_web import PIPELINE_PRESETS
    from discovery_routes import IDEIAME_BLOG_POSTS

    with psycopg.connect(DEFAULT_DB_URI) as _conn:
        n = sync_and_backfill_pipeline_dossiers(
            _conn,
            presets=PIPELINE_PRESETS,
            extra_blog_posts=IDEIAME_BLOG_POSTS,
            try_llm=args.llm,
            write_notebooks_on_disk=args.write_notebooks,
        )
        print(f"✅ Synced {n} scientist pipeline dossiers in PostgreSQL (`bio_pipeline_dossiers`).")
        if args.list_pending:
            with _conn.cursor() as _cur:
                _cur.execute(
                    "SELECT pipeline_id, display_title FROM bio_pipeline_dossiers WHERE backfill_status = 'auto_synthesized_pending_llm' ORDER BY pipeline_id;"
                )
                rows = _cur.fetchall()
                print(f"📋 Pending LLM enrichment ({len(rows)}):")
                for pid, dt in rows:
                    print(f"  - {pid}: {dt}")
