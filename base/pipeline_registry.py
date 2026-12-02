"""Database-backed pipeline, lens classification, widget, and dashboard registry."""

from __future__ import annotations

import json
import os
from typing import Any

# Regime classifications moved from scattered dicts into PostgreSQL (`bio_regime_classes`)
DEFAULT_REGIME_CLASSES: dict[str, dict[str, Any]] = {
    "interfacial_hydrophobic_polymer": {
        "class_id": "interfacial_hydrophobic_polymer",
        "badge": "🧱 Class I · Interfacial Hydrophobic Solid & Polymer Catalysis",
        "color": "#34d399",
        "purpose": (
            "Recalcitrant solid polymers & apolar pores (PTFE/PFAS, PET plastic, agro-waste biochar) "
            "where M1 must partition from bulk water onto a hydrophobic solid interface."
        ),
        "formula_latex": "Pareto = 0.32 · GRAVY_solid([−0.8, +0.9]) + 0.26 · H_Shannon + 0.24 · pH_match + 0.18 · MW_compact(18..58 kDa)",
        "anchor_axis_title": "M1 Surface Hydrophobicity (GRAVY)",
        "weights": {"anchor": 0.32, "entropy": 0.26, "ph": 0.24, "mw": 0.18},
    },
    "amphipathic_lignocellulose_terpene": {
        "class_id": "amphipathic_lignocellulose_terpene",
        "badge": "🌿 Class II · Amphipathic Lignocellulose CBM & Prenyl-Lipid Droplet Channeling",
        "color": "#f59e0b",
        "purpose": (
            "Glycosidic plant fibers, topical skin sebum films & plastoglobule terpene droplets "
            "(Sugarcane Bagasse, Corn Stover, Habanero GGPPS, Skin Volatile Odor Sink) where M1 "
            "requires amphipathic aromatic/lipid balance without self-aggregation."
        ),
        "formula_latex": "Pareto = 0.28 · Amphipathic_Band(GRAVY ≈ +0.05) + 0.28 · H_Shannon + 0.26 · pH_match + 0.18 · MW_dockerin(20..65 kDa)",
        "anchor_axis_title": "M1 Amphipathic CBM/Lipid Balance (GRAVY)",
        "weights": {"anchor": 0.28, "entropy": 0.28, "ph": 0.26, "mw": 0.18},
    },
    "haloalkaliphilic_brine_electrolyte": {
        "class_id": "haloalkaliphilic_brine_electrolyte",
        "badge": "🧂 Class III · Haloalkaliphilic Brine & High-Salt Acidic Hydration Shell",
        "color": "#38bdf8",
        "purpose": (
            "Hypersaline pH 9.5–9.8 soda lakes & gold-mine tailings (Cyanide MBL-Rhodanese, "
            "Desalination Brine GalE/Glf, Soda-Lake DUF5816 Chitin) where enzymes survive 3–4 M NaCl "
            "via acidic Asp/Glu hydration shells (pI 4.2–6.2, hydrophilic surface)."
        ),
        "formula_latex": "Pareto = 0.26 · Brine_Hydration(GRAVY ≤ +0.35) + 0.28 · Halophile_Acidic_Shell(pI 4.2..6.5) + 0.28 · H_Shannon + 0.18 · MW_chameleon",
        "anchor_axis_title": "M1 Halophilic Brine Hydration (GRAVY)",
        "weights": {"anchor": 0.26, "entropy": 0.28, "ph": 0.28, "mw": 0.18},
    },
    "intracellular_peptide_presentation": {
        "class_id": "intracellular_peptide_presentation",
        "badge": "🛡️ Class IV · Intracellular Peptide Transport & MHC-I Groove Anchoring",
        "color": "#a855f7",
        "purpose": (
            "ER-lumen TAP1/2 + ERAP1 8–10 aa molecular ruler & HLA-A*02:01 B/F pocket presentation "
            "(smORF Immunopeptidomics) requiring amphipathic P2/P9 anchor sidechains and strict physiological pH 7.2 neutrality."
        ),
        "formula_latex": "Pareto = 0.30 · Groove_Anchor(GRAVY ∈ [−0.20, +0.75]) + 0.28 · Physiological_pH(7.2) + 0.24 · H_Shannon + 0.18 · MW_ruler(18..55 kDa)",
        "anchor_axis_title": "M1 MHC-I P2/P9 Groove Hydropathy (GRAVY)",
        "weights": {"anchor": 0.30, "entropy": 0.24, "ph": 0.28, "mw": 0.18},
    },
    "nuclear_chromatin_boolean_attractor": {
        "class_id": "nuclear_chromatin_boolean_attractor",
        "badge": "🧬 Class V · Nuclear Chromatin Disordered SLiM Tethering & BENEIN Attractor Control",
        "color": "#f43f5e",
        "purpose": (
            "Nuclear transcription factor & histone deacetylase complexes (KAIST BENEIN MYB + HDAC2 + FOXA2 "
            "Colorectal Cancer Reversion) where M1 TFs are soluble/disordered to expose LxxLL SLiMs "
            "(ELELLLMS → EP300 KIX) and M2 is a Zn2+ epigenetic scissor at nuclear pH 7.4."
        ),
        "formula_latex": "Pareto = 0.30 · Nuclear_IDR_Solubility(GRAVY ∈ [−0.90, −0.35]) + 0.26 · SLiM_Entropy + 0.24 · Chromatin_pI_Complementarity + 0.20 · BENEIN_Attractor_Synergy",
        "anchor_axis_title": "M1 Nuclear IDR Solubility & SLiM Exposure (GRAVY)",
        "weights": {"anchor": 0.30, "entropy": 0.26, "ph": 0.24, "mw": 0.20},
    },
}


# Validated lens classifications (no `Phase N:` prefixes, no invalid `catalog` SQL docs entry)
LENS_CLASSIFICATIONS: dict[str, dict[str, Any]] = {
    "core_structural": {
        "classification_id": "core_structural",
        "label": "Core Overview & 3D Fold Optics",
        "short_label": "Core & Fold",
        "color": "#38bdf8",
        "order": 1,
    },
    "ligand_pocket": {
        "classification_id": "ligand_pocket",
        "label": "Pocket, Ligand & Docking Optics",
        "short_label": "Pocket & Ligand",
        "color": "#fbbf24",
        "order": 2,
    },
    "kinetics_dynamics": {
        "classification_id": "kinetics_dynamics",
        "label": "Kinetics, Co-Folding & Allostery Optics",
        "short_label": "Kinetics & Dynamics",
        "color": "#10b981",
        "order": 3,
    },
    "systems_therapeutic": {
        "classification_id": "systems_therapeutic",
        "label": "Systems, Proteomics, GRN & Binder Optics",
        "short_label": "Systems & Therapeutic",
        "color": "#c084fc",
        "order": 4,
    },
    "composite": {
        "classification_id": "composite",
        "label": "Full Spectrum",
        "short_label": "All Optics",
        "color": "#94a3b8",
        "order": 5,
    },
}


# All valid inspector lenses mapped to pg_bio computation layers & real pg_proc functions.
# Documentation-only categories (such as the /wiki SQL Reference catalog) are intentionally excluded.
DEFAULT_LENS_CATALOG: list[dict[str, Any]] = [
    {
        "lens_id": "overview",
        "label": "Smart Overview (Pipeline & Discovery Key Metrics)",
        "short_label": "Smart Overview",
        "classification": "core_structural",
        "pg_bio_layers": [1, 6, 15, 19, 20],
        "required_sql_funcs": ["kabsch_rmsd", "molecular_weight"],
        "applies_to_regimes": ["*"],
        "default_mode": "identity",
        "default_pills": [
            "core_rmsd",
            "tm_score",
            "pocketvina_multipocket",
            "posebusters_gate",
            "rangefinder_pocket",
            "enzref_flux",
            "flex3di_cryptic",
        ],
        "default_overlays": ["ov_identity", "ov_plddt", "ov_size", "ov_rangefinder"],
        "wiki_anchor": "vector",
        "sort_order": 10,
    },
    {
        "lens_id": "vector",
        "label": "Vector Space & PPI Interface Complementarity",
        "short_label": "Vector & PPI",
        "classification": "core_structural",
        "pg_bio_layers": [4, 8],
        "required_sql_funcs": ["interface_complementarity", "molecular_weight"],
        "applies_to_regimes": ["*"],
        "default_mode": "identity",
        "default_pills": ["esm_kmer_dist", "twilight_score", "core_rmsd", "tm_score", "ipsae_minipae"],
        "default_overlays": ["ov_identity", "ov_size", "ov_charge_shell"],
        "wiki_anchor": "vector",
        "sort_order": 20,
    },
    {
        "lens_id": "sequence",
        "label": "Sequence Alignment & Twilight-Zone Homology",
        "short_label": "Twilight Sequence",
        "classification": "core_structural",
        "pg_bio_layers": [5, 6],
        "required_sql_funcs": ["smith_waterman_score", "sequence_alignment_score", "sequence_entropy"],
        "applies_to_regimes": ["*"],
        "default_mode": "ss",
        "default_pills": ["twilight_score", "sw_score", "biochem_shifts", "synbio_cassette", "pslim_tether"],
        "default_overlays": ["ov_identity", "ov_size", "ov_biochem"],
        "wiki_anchor": "sequence",
        "sort_order": 30,
    },
    {
        "lens_id": "structure",
        "label": "3D Kabsch Backbone, TM-Score & Theozymes",
        "short_label": "3D Kabsch & Theozyme",
        "classification": "core_structural",
        "pg_bio_layers": [6, 8],
        "required_sql_funcs": ["kabsch_rmsd", "theozyme_rmsd"],
        "applies_to_regimes": ["*"],
        "default_mode": "core",
        "default_pills": ["core_rmsd", "tm_score", "theozyme_compact", "flex3di_cryptic", "metallo_cshm"],
        "default_overlays": ["ov_identity", "ov_plddt", "ov_size"],
        "wiki_anchor": "structure",
        "sort_order": 40,
    },
    {
        "lens_id": "chaperone",
        "label": "RosettaCommons Folding Stability & Chaperone Audit",
        "short_label": "Chaperone Audit",
        "classification": "core_structural",
        "pg_bio_layers": [13],
        "required_sql_funcs": ["evaluate_chaperone_block", "bio_rasa"],
        "applies_to_regimes": ["interfacial_hydrophobic_polymer", "amphipathic_lignocellulose_terpene"],
        "default_mode": "hbond",
        "default_pills": ["chaperone_score", "chaperone_rasa", "chaperone_hbonds", "core_rmsd", "biochem_shifts"],
        "default_overlays": ["ov_identity", "ov_plddt", "ov_chaperone"],
        "wiki_anchor": "chaperone",
        "sort_order": 50,
    },
    {
        "lens_id": "biochem",
        "label": "Extremophile Salt Shell, pI & Charge Contrast",
        "short_label": "Extremophile Biochem",
        "classification": "core_structural",
        "pg_bio_layers": [6, 11],
        "required_sql_funcs": ["isoelectric_point", "gravy_score", "sequence_entropy"],
        "applies_to_regimes": ["haloalkaliphilic_brine_electrolyte", "amphipathic_lignocellulose_terpene"],
        "default_mode": "acidic",
        "default_pills": ["biochem_shifts", "chaperone_score", "synbio_cassette", "tpp_microprotein_ko"],
        "default_overlays": ["ov_identity", "ov_biochem", "ov_charge_shell"],
        "wiki_anchor": "biochem",
        "sort_order": 60,
    },
    {
        "lens_id": "spatial",
        "label": "3D Pocket Geometry & Morton Z-Order Indexing",
        "short_label": "Spatial Z-Order",
        "classification": "core_structural",
        "pg_bio_layers": [2, 17],
        "required_sql_funcs": ["z_order_encode", "z_order_layered_sphere_ranges"],
        "applies_to_regimes": ["*"],
        "default_mode": "zorder",
        "default_pills": ["plddt_spatial", "rangefinder_pocket", "core_rmsd", "flex3di_cryptic", "pgal_allostery"],
        "default_overlays": ["ov_identity", "ov_rangefinder"],
        "wiki_anchor": "spatial",
        "sort_order": 70,
    },
    {
        "lens_id": "cheminfo",
        "label": "Small-Molecule Cheminformatics & PAINS Hygiene",
        "short_label": "Cheminfo & PAINS",
        "classification": "ligand_pocket",
        "pg_bio_layers": [7, 18],
        "required_sql_funcs": ["molecule_tanimoto", "molecule_wl_hash", "compute_ligand_properties_row"],
        "applies_to_regimes": ["interfacial_hydrophobic_polymer", "amphipathic_lignocellulose_terpene", "haloalkaliphilic_brine_electrolyte"],
        "default_mode": "pocketvina",
        "default_pills": ["substrate_cheminfo", "posebusters_gate", "cgr_ood", "rangefinder_pocket", "binder_msms"],
        "default_overlays": ["ov_identity", "ov_rangefinder", "ov_gate_verdict"],
        "wiki_anchor": "cheminfo",
        "sort_order": 80,
    },
    {
        "lens_id": "rangefinder",
        "label": "RangeFinder 9-Property GiST Target Fishing",
        "short_label": "RangeFinder GiST",
        "classification": "ligand_pocket",
        "pg_bio_layers": [15],
        "required_sql_funcs": ["compute_ligand_properties_row"],
        "applies_to_regimes": ["interfacial_hydrophobic_polymer", "amphipathic_lignocellulose_terpene", "haloalkaliphilic_brine_electrolyte"],
        "default_mode": "rangefinder",
        "default_pills": ["rangefinder_pocket", "substrate_cheminfo", "pocketvina_multipocket", "tm_score", "plddt_spatial"],
        "default_overlays": ["ov_identity", "ov_plddt", "ov_rangefinder"],
        "wiki_anchor": "rangefinder",
        "sort_order": 90,
    },
    {
        "lens_id": "pocketvina",
        "label": "PocketVina Multi-Pocket SAS & PoseBusters 21-Check",
        "short_label": "PocketVina & PoseBusters",
        "classification": "ligand_pocket",
        "pg_bio_layers": [19],
        "required_sql_funcs": ["bio_multipocket_posebusters_screen", "bio_posebusters_audit_row"],
        "applies_to_regimes": ["interfacial_hydrophobic_polymer", "amphipathic_lignocellulose_terpene", "haloalkaliphilic_brine_electrolyte"],
        "default_mode": "pocketvina",
        "default_pills": ["pocketvina_multipocket", "posebusters_gate", "substrate_cheminfo", "rangefinder_pocket", "flex3di_cryptic"],
        "default_overlays": ["ov_identity", "ov_plddt", "ov_rangefinder", "ov_gate_verdict"],
        "wiki_anchor": "pocketvina",
        "sort_order": 100,
    },
    {
        "lens_id": "enzref",
        "label": "EnzRef Role-Contrast Kinetics & Dual-SLiM Tethers",
        "short_label": "EnzRef & pSLiM",
        "classification": "kinetics_dynamics",
        "pg_bio_layers": [20],
        "required_sql_funcs": ["bio_enzref_kinetics_smiles", "bio_match_dual_slim_tether"],
        "applies_to_regimes": ["*"],
        "default_mode": "core",
        "default_pills": ["enzref_flux", "pslim_tether", "energetics_kinetics", "substrate_cheminfo", "cgr_ood"],
        "default_overlays": ["ov_identity", "ov_enzref", "ov_gate_verdict"],
        "wiki_anchor": "enzref",
        "sort_order": 110,
    },
    {
        "lens_id": "cofolding",
        "label": "Interface ipSAE & 5x5 MiniPAE Co-Folding Gate",
        "short_label": "ipSAE & MiniPAE",
        "classification": "kinetics_dynamics",
        "pg_bio_layers": [21],
        "required_sql_funcs": ["bio_ipsae_minipae_audit"],
        "applies_to_regimes": ["intracellular_peptide_presentation", "nuclear_chromatin_boolean_attractor", "amphipathic_lignocellulose_terpene"],
        "default_mode": "core",
        "default_pills": ["ipsae_minipae", "binder_msms", "esm_kmer_dist", "pslim_tether", "core_rmsd"],
        "default_overlays": ["ov_identity", "ov_plddt", "ov_gate_verdict"],
        "wiki_anchor": "cofolding",
        "sort_order": 120,
    },
    {
        "lens_id": "flex3di",
        "label": "3Di Conformational Entropy & Cryptic Breathing Pockets",
        "short_label": "3Di Cryptic Pockets",
        "classification": "kinetics_dynamics",
        "pg_bio_layers": [23],
        "required_sql_funcs": [
            "bio_3di_structural_tokens",
            "bio_encode_3di_flex_profile",
            "bio_detect_cryptic_flex_pockets",
            "bio_3di_sketch_similarity",
        ],
        "applies_to_regimes": ["*"],
        "default_mode": "plddt",
        "default_pills": ["flex3di_cryptic", "pgal_allostery", "pocketvina_multipocket", "chaperone_score", "tm_score"],
        "default_overlays": ["ov_identity", "ov_plddt", "ov_flex_allostery"],
        "wiki_anchor": "flex3di",
        "sort_order": 130,
    },
    {
        "lens_id": "metallo",
        "label": "Metalloenzyme CShM / BVS & Reaction CGR OOD Gate",
        "short_label": "Metallo & CGR OOD",
        "classification": "kinetics_dynamics",
        "pg_bio_layers": [24],
        "required_sql_funcs": ["bio_metalloenzyme_cshm_bvs_audit", "bio_cgr_mahalanobis_ood_gate"],
        "applies_to_regimes": ["haloalkaliphilic_brine_electrolyte", "nuclear_chromatin_boolean_attractor", "interfacial_hydrophobic_polymer", "amphipathic_lignocellulose_terpene"],
        "default_mode": "rangefinder",
        "default_pills": ["metallo_cshm", "cgr_ood", "theozyme_compact", "enzref_flux", "pocketvina_multipocket"],
        "default_overlays": ["ov_identity", "ov_enzref", "ov_gate_verdict"],
        "wiki_anchor": "metallo",
        "sort_order": 140,
    },
    {
        "lens_id": "energetics",
        "label": "Allosteric PGAL Conductance, Eyring ΔG‡ & RK4 Flux",
        "short_label": "Allostery & Kinetics",
        "classification": "kinetics_dynamics",
        "pg_bio_layers": [9, 25],
        "required_sql_funcs": ["bio_allosteric_orthosteric_coupling", "simulate_cascade_kinetics"],
        "applies_to_regimes": ["*"],
        "default_mode": "hbond",
        "default_pills": ["pgal_allostery", "energetics_kinetics", "enzref_flux", "flex3di_cryptic", "tpp_microprotein_ko"],
        "default_overlays": ["ov_identity", "ov_flex_allostery", "ov_enzref"],
        "wiki_anchor": "energetics",
        "sort_order": 150,
    },
    {
        "lens_id": "tpp",
        "label": "CETSA / TPP Microprotein Knockout & Optimal Temp",
        "short_label": "CETSA / TPP Shifts",
        "classification": "kinetics_dynamics",
        "pg_bio_layers": [14],
        "required_sql_funcs": ["tpp_predict_microprotein_ko_shift", "tpp_optimal_bioreactor_window"],
        "applies_to_regimes": ["*"],
        "default_mode": "tpp_seam",
        "default_pills": ["tpp_microprotein_ko", "energetics_kinetics", "pslim_tether", "pgal_allostery", "chaperone_score"],
        "default_overlays": ["ov_identity", "ov_plddt", "ov_biochem"],
        "wiki_anchor": "tpp",
        "sort_order": 160,
    },
    {
        "lens_id": "synbio",
        "label": "Wet-Lab SynBio Cassette, CAI & Host Biosafety",
        "short_label": "SynBio & CAI",
        "classification": "systems_therapeutic",
        "pg_bio_layers": [12],
        "required_sql_funcs": ["bio_codon_adaptation_index", "bio_gc_content", "prosite_match"],
        "applies_to_regimes": ["amphipathic_lignocellulose_terpene", "interfacial_hydrophobic_polymer", "haloalkaliphilic_brine_electrolyte"],
        "default_mode": "ss",
        "default_pills": ["synbio_cassette", "biochem_shifts", "energetics_kinetics", "chaperone_score", "twilight_score"],
        "default_overlays": ["ov_identity", "ov_size", "ov_biochem"],
        "wiki_anchor": "synbio",
        "sort_order": 170,
    },
    {
        "lens_id": "proteomics",
        "label": "LC-MS/MS Proteomics, Tryptic b/y & Dereplication",
        "short_label": "MS/MS Proteomics",
        "classification": "systems_therapeutic",
        "pg_bio_layers": [10, 27],
        "required_sql_funcs": ["generate_theoretical_fragments", "bio_predict_mol_ms2_spectrum", "bio_msms_modified_cosine"],
        "applies_to_regimes": ["intracellular_peptide_presentation", "haloalkaliphilic_brine_electrolyte", "amphipathic_lignocellulose_terpene"],
        "default_mode": "nterm_pep",
        "default_pills": ["binder_msms", "proteomics_ms", "substrate_cheminfo", "benein_pgpt", "sw_score"],
        "default_overlays": ["ov_identity", "ov_size", "ov_biochem"],
        "wiki_anchor": "proteomics",
        "sort_order": 180,
    },
    {
        "lens_id": "benein",
        "label": "BENEIN 64-Way Boolean Attractor & Causal KO/OE Contrast",
        "short_label": "BENEIN & Causal GRN",
        "classification": "systems_therapeutic",
        "pg_bio_layers": [22, 26],
        "required_sql_funcs": ["bio_benein_reversion_scan", "bio_perturbation_reversion_contrast"],
        "applies_to_regimes": ["nuclear_chromatin_boolean_attractor", "intracellular_peptide_presentation"],
        "default_mode": "core",
        "default_pills": ["benein_pgpt", "pslim_tether", "enzref_flux", "ipsae_minipae", "metallo_cshm"],
        "default_overlays": ["ov_identity", "ov_enzref", "ov_gate_verdict"],
        "wiki_anchor": "benein",
        "sort_order": 190,
    },
    {
        "lens_id": "binder",
        "label": "De Novo Binder Counterscreen, Masks & DepMap Hygiene",
        "short_label": "Binder Counterscreen",
        "classification": "systems_therapeutic",
        "pg_bio_layers": [27],
        "required_sql_funcs": ["bio_counterscreen_binder"],
        "applies_to_regimes": ["intracellular_peptide_presentation", "nuclear_chromatin_boolean_attractor"],
        "default_mode": "core",
        "default_pills": ["binder_msms", "ipsae_minipae", "benein_pgpt", "chaperone_score", "chaperone_rasa"],
        "default_overlays": ["ov_identity", "ov_plddt", "ov_gate_verdict"],
        "wiki_anchor": "binder",
        "sort_order": 200,
    },
    {
        "lens_id": "all_layers",
        "label": "All Validated Optics & Overlays (Full View)",
        "short_label": "All Optics",
        "classification": "composite",
        "pg_bio_layers": [1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27],
        "required_sql_funcs": ["kabsch_rmsd", "simulate_cascade_kinetics"],
        "applies_to_regimes": ["*"],
        "default_mode": "identity",
        "default_pills": [
            "core_rmsd", "tm_score", "twilight_score", "esm_kmer_dist", "sw_score",
            "theozyme_compact", "chaperone_score", "chaperone_rasa", "chaperone_hbonds",
            "biochem_shifts", "substrate_cheminfo", "rangefinder_pocket", "plddt_spatial",
            "pocketvina_multipocket", "posebusters_gate", "synbio_cassette", "proteomics_ms",
            "energetics_kinetics", "tpp_microprotein_ko", "enzref_flux", "pslim_tether",
            "ipsae_minipae", "flex3di_cryptic", "metallo_cshm", "cgr_ood",
            "pgal_allostery", "benein_pgpt", "binder_msms",
        ],
        "default_overlays": [
            "ov_identity", "ov_plddt", "ov_size", "ov_rangefinder",
            "ov_biochem", "ov_charge_shell", "ov_chaperone",
            "ov_enzref", "ov_flex_allostery", "ov_gate_verdict",
        ],
        "wiki_anchor": "vector",
        "sort_order": 999,
    },
]


# Canonical 12 compiled scenarios + YAML-migrated full metadata, reactor/kinetics presets,
# pre-configured lenses, widgets, and dashboard card layouts stored in PostgreSQL.
COMPILED_PIPELINE_SEED: list[dict[str, Any]] = [
    {
        "pipeline_id": "ptfe-to-bioceramic",
        "title": "PTFE / PFAS -> Fluorapatite Bioceramic (37°C, pH 7.4)",
        "short_title": "PTFE / PFAS -> Fluorapatite",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "interfacial_hydrophobic_polymer",
        "feedstock_name": "PTFE / PFAS Fluoropolymers",
        "feedstock_type": "fluoropolymer",
        "target_bond": "Aliphatic C–F Bond (540 kJ/mol)",
        "bond_dissociation_kj_mol": 540.0,
        "substrate_smiles": "FC(F)(F)C(F)(F)C(F)(F)C(F)(F)C(F)(F)C(F)(F)F",
        "reference_analog_smiles": "FC(F)(F)C(F)(F)C(F)(F)C(F)(F)C(=O)O",
        "reaction_smiles": "FC(F)(F)C(F)(F)C(F)(F)C(=O)O>O>FC(F)(F)C(F)(F)C(=O)O",
        "reactor_temp_c": 37.0,
        "reactor_ph": 7.4,
        "salinity_nacl_m": 0.15,
        "ionic_cofactor": "50.0 mM Ca2+",
        "sub_label": "Surface C-F Sites (µM)",
        "int_label": "Free Fluoride [F⁻] (µM)",
        "prod_label": "Fluorapatite Ca₅(PO₄)₃F (µM eq)",
        "kcat1": 24.0, "km1": 380.0, "kcat2": 42.0, "km2": 30.0, "ki": 22.0, "boost": 8.5,
        "f1": 0.50, "f2": 0.30, "f3": 0.20,
        "linker_name": "GGGGS ×3 Flexible Linker (28.0 Å Separation)",
        "sink_name": "AMELX C-Terminal Mineral Tag (WPSTDKTKREEVD)",
        "beacon_name": "crcB Fluoride Riboswitch → Ruby-Red PDS (W9DPJ6)",
        "hosts": ["e_coli", "p_putida", "s_acidocaldarius", "h_sapiens"],
        "linkers": ["GGGGSGGGGSGGGGS", "EAAAK", "GGGGSEAAAKGGGGS"],
        "feedstock_meta": {"type": "fluoropolymer", "calcium_mm": 50.0},
        "modules": {
            "module_1_anchor": {"role": "Interfacial Anchor", "subtype": "Hydrophobin", "reference_uniprot": "P79073", "min_gravy": 0.15},
            "module_2_scissor": {"role": "Primary Bond Scissor", "subtype": "Dehalogenase", "reference_uniprot": "Q1JU72", "extremophile_uniprot": "A1RTA7", "theozyme_template": "q1ju72_dehalogenase_hexad"},
            "module_3_sink": {"role": "Equilibrium Sink", "subtype": "AMELX_Mineral_Tag", "peptide_tag": "WPSTDKTKREEVD", "sink_product": "Ca5(PO4)3F (Fluorapatite)"},
            "module_4_beacon": {"role": "Optical Beacon", "subtype": "Carotenoid_Reporter", "sensor": "crcB Fluoride Riboswitch", "reporter_uniprot": "W9DPJ6", "readout": "Ruby-Red Lycopene/Carotenoid Pellet (470/502 nm)"},
        },
        "default_lens": "pocketvina",
        "recommended_lenses": ["pocketvina", "flex3di", "rangefinder", "enzref", "tpp", "chaperone"],
        "default_3d_mode": "covalent_substrate",
        "preconfigured_widgets": ["pocketvina_multipocket", "posebusters_gate", "flex3di_cryptic", "rangefinder_pocket", "tpp_microprotein_ko", "energetics_kinetics", "enzref_flux"],
        "preconfigured_overlays": ["ov_identity", "ov_plddt", "ov_rangefinder", "ov_gate_verdict"],
        "dashboard_config": {
            "badge": "Fluoropolymer C–F → Fluorapatite",
            "widget_panels": ["tpp_staple", "cryptic_3di", "posebusters_docking", "super_pipeline_handoff"],
            "featured_discovery": "V5TNY2 × A0A2T3ZKC8 · ΔTm +11.49°C (58.5°C TPP Window)",
        },
        "default_weight": 75,
        "display_order": 10,
    },
    {
        "pipeline_id": "plastics-upcycling",
        "title": "PET & Ester-Urethane -> PCA / Bio-Monomer Sink (68°C, pH 8.0)",
        "short_title": "PET Polyester -> PCA / Vanillin",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "interfacial_hydrophobic_polymer",
        "feedstock_name": "PET & Ester-Urethane Plastics",
        "feedstock_type": "synthetic_polyester",
        "target_bond": "Aromatic Ester / Urethane C(=O)–O (360 kJ/mol)",
        "bond_dissociation_kj_mol": 360.0,
        "substrate_smiles": "OC(=O)c1ccc(C(=O)OCCO)cc1",
        "reference_analog_smiles": "OC(=O)c1ccc(C(=O)O)cc1",
        "reaction_smiles": "OC(=O)c1ccc(C(=O)OCCO)cc1>O>OC(=O)c1ccc(C(=O)O)cc1.OCCO",
        "reactor_temp_c": 68.0,
        "reactor_ph": 8.0,
        "salinity_nacl_m": 0.15,
        "ionic_cofactor": "25.0 mM Ca2+",
        "sub_label": "PET Ester Bonds (µM)",
        "int_label": "MHET / Acidic Monomer (µM)",
        "prod_label": "Upcycled Sink Product (µM)",
        "kcat1": 25.5, "km1": 420.0, "kcat2": 38.0, "km2": 35.0, "ki": 18.0, "boost": 7.2,
        "f1": 0.65, "f2": 0.20, "f3": 0.15,
        "linker_name": "Rigid Helical EAAAK ×3 Linker (28.0 Å Separation)",
        "sink_name": "Protocatechuate 3,4-Dioxygenase + Ca-TPA Sink",
        "beacon_name": "PcaU Terephthalate Sensor → Violacein Beacon",
        "hosts": ["b_subtilis", "p_putida", "c_necator", "p_pastoris"],
        "linkers": ["GGGGSGGGGSGGGGS", "EAAAK", "PTPTPTPTPTPT"],
        "feedstock_meta": {"type": "synthetic_polyester", "calcium_mm": 25.0, "tg_c": 68.0},
        "modules": {
            "module_1_anchor": {"role": "Interfacial Anchor", "subtype": "CBM_Hydrophobin", "reference_uniprot": "P79073", "min_gravy": -0.20},
            "module_2_scissor": {"role": "Primary Bond Scissor", "subtype": "PETase_Cutinase_Esterase", "reference_uniprot": "G9BY57", "secondary_scissor": "MHETase"},
            "module_3_sink": {"role": "Equilibrium Sink", "subtype": "Terephthalate_Dioxygenase_Sink", "sink_product": "Protocatechuate / Bio-Vanillin / Ca-Terephthalate"},
            "module_4_beacon": {"role": "Optical Beacon", "subtype": "Carotenoid_Reporter", "sensor": "PcaU Terephthalate-Inducible Promoter", "readout": "Violacein / Carotenoid Colorimetric Broth"},
        },
        "default_lens": "chaperone",
        "recommended_lenses": ["chaperone", "pocketvina", "flex3di", "tpp", "energetics", "rangefinder"],
        "default_3d_mode": "hydrophobicity",
        "preconfigured_widgets": ["chaperone_score", "pocketvina_multipocket", "posebusters_gate", "flex3di_cryptic", "tpp_microprotein_ko", "energetics_kinetics"],
        "preconfigured_overlays": ["ov_identity", "ov_plddt", "ov_chaperone", "ov_rangefinder"],
        "dashboard_config": {
            "badge": "Tg 68°C Thermostable Polymer Chimera",
            "widget_panels": ["tpp_staple", "posebusters_docking", "cryptic_3di", "super_pipeline_handoff"],
            "featured_discovery": "A0A897MT85 C-Clamp · ΔTm +11.15°C · Solved DUF7382 M0GR98",
        },
        "default_weight": 65,
        "display_order": 20,
    },
    {
        "pipeline_id": "sugarcane-bagasse",
        "title": "Sugarcane Bagasse (42% Cellulose, 25% Xylan, 20% Lignin) -> 2,5-FDCA (55°C, pH 5.0)",
        "short_title": "Sugarcane Bagasse -> 2,5-FDCA",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "amphipathic_lignocellulose_terpene",
        "feedstock_name": "Steam-Exploded Sugarcane Bagasse (42% Cellulose, 25% Xylan, 20% Lignin)",
        "feedstock_type": "lignocellulose",
        "target_bond": "β-1,4-Glycosidic + Lignin β-O-4 Ether (310 kJ/mol)",
        "bond_dissociation_kj_mol": 310.0,
        "substrate_smiles": "OCC1OC(OC2C(O)C(O)C(OC2CO)O)C(O)C(O)C1O",
        "reference_analog_smiles": "OCC1OC(O)C(O)C(O)C1O",
        "reaction_smiles": "OCC1OC(OC2C(O)C(O)C(OC2CO)O)C(O)C(O)C1O>O>OCC1OC(O)C(O)C(O)C1O.OCC1OC(O)C(O)C(O)C1O",
        "reactor_temp_c": 55.0,
        "reactor_ph": 5.0,
        "salinity_nacl_m": 0.1,
        "ionic_cofactor": "5.0 mM Cu2+ / Mn2+",
        "sub_label": "Cellulose/Xylan Chains (µM)",
        "int_label": "Cellobiose Intermediate (µM)",
        "prod_label": "G1P + 2,5-FDCA Sink (µM)",
        "kcat1": 23.0, "km1": 450.0, "kcat2": 40.0, "km2": 32.0, "ki": 15.0, "boost": 8.0,
        "f1": 0.42, "f2": 0.25, "f3": 0.20,
        "linker_name": "Cellulosomal Cohesin–Dockerin Bridge (28.0 Å)",
        "sink_name": "Cellobiose Phosphorylase + HMF Oxidase → 2,5-FDCA",
        "beacon_name": "XylR / FerC Xylose-Ferulate Sensor → Lycopene",
        "hosts": ["b_subtilis", "p_pastoris", "s_cerevisiae"],
        "linkers": ["PTPTPTPTPTPT", "GGGGSGGGGSGGGGS"],
        "feedstock_meta": {
            "type": "lignocellulose",
            "composition": {"cellulose_pct": 42.0, "hemicellulose_xylan_pct": 25.0, "lignin_pct": 20.0, "ash_and_extractives_pct": 13.0},
        },
        "modules": {
            "module_1_anchor": {"role": "Interfacial Anchor", "subtype": "CBM_Cellulose_Anchor", "description": "Fungal CBM1 / Bacterial CBM3 Dockerin prying crystalline cellulose I_beta"},
            "module_2_scissor": {
                "role": "Primary Bond Scissor (3-Enzyme Swarm Consortium)",
                "consortium_members": [
                    {"name": "Lignin_Shield_Breaker", "subtype": "DyP_Peroxidase_Laccase", "target_fraction": "lignin (20%)"},
                    {"name": "Hemicellulose_Unzipper", "subtype": "GH10_GH11_Xylanase", "target_fraction": "xylan (25%)"},
                    {"name": "Crystalline_Cellulose_Cleaver", "subtype": "AA9_LPMO_Cellulase", "target_fraction": "cellulose (42%)"},
                ],
            },
            "module_3_sink": {"role": "Equilibrium Sink", "subtype": "Cellobiose_FDCA_Sink", "sink_product": "Glucose-1-P + 2,5-FDCA (Eliminates Cellobiose Ki ~ 1 mM Inhibition)"},
            "module_4_beacon": {"role": "Optical Beacon", "subtype": "Carotenoid_Reporter", "sensor": "XylR / FerC Xylose-Ferulate Biosensor", "readout": "Lycopene / beta-Carotene Saccharification Completion Readout"},
        },
        "default_lens": "enzref",
        "recommended_lenses": ["enzref", "pocketvina", "rangefinder", "energetics", "synbio", "metallo"],
        "default_3d_mode": "covalent_substrate",
        "preconfigured_widgets": ["enzref_flux", "energetics_kinetics", "pocketvina_multipocket", "rangefinder_pocket", "pgal_allostery", "synbio_cassette"],
        "preconfigured_overlays": ["ov_identity", "ov_enzref", "ov_rangefinder"],
        "dashboard_config": {
            "badge": "3-Enzyme Cellulosome Consortium (55°C, pH 5.0)",
            "widget_panels": ["consortium_stoich", "enzref_backpressure", "rangefinder_matrix", "super_pipeline_handoff"],
            "featured_discovery": "AA9 LPMO × CBM1/CBM3 Cohesin–Dockerin · 2,5-FDCA Equilibrium Sink",
        },
        "default_weight": 35,
        "display_order": 30,
    },
    {
        "pipeline_id": "corn-stover-bran",
        "title": "Corn Stover Diferulate Bridges -> Bio-Vanillin (50°C, pH 5.5)",
        "short_title": "Corn Stover -> Bio-Vanillin",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "amphipathic_lignocellulose_terpene",
        "feedstock_name": "Corn Stover & Pericarp Bran (Arabinoxylan-Ferulate Crosslinks)",
        "feedstock_type": "arabinoxylan_ferulate",
        "target_bond": "Diferulate–Arabinoxylan Ester Bridge (335 kJ/mol)",
        "bond_dissociation_kj_mol": 335.0,
        "substrate_smiles": "COc1cc(/C=C/C(=O)OCC2OC(O)C(O)C2O)ccc1O",
        "reference_analog_smiles": "COc1cc(/C=C/C(=O)O)ccc1O",
        "reaction_smiles": "COc1cc(/C=C/C(=O)OCC2OC(O)C(O)C2O)ccc1O>O>COc1cc(/C=C/C(=O)O)ccc1O",
        "reactor_temp_c": 50.0,
        "reactor_ph": 5.5,
        "salinity_nacl_m": 0.1,
        "ionic_cofactor": "2.0 mM Mg2+",
        "sub_label": "Diferulate Ester Bridges (µM)",
        "int_label": "Free Ferulic Acid (µM)",
        "prod_label": "Bio-Vanillin Sink (µM)",
        "kcat1": 24.5, "km1": 390.0, "kcat2": 41.0, "km2": 30.0, "ki": 20.0, "boost": 7.8,
        "f1": 0.36, "f2": 0.28, "f3": 0.18,
        "linker_name": "GGGGSEAAAKGGGGS Chimeric Bridge (28.0 Å)",
        "sink_name": "Ferulic Acid Decarboxylase (FDC1) + VpVAN → Vanillin",
        "beacon_name": "FerC Ferulate-Inducible Chromoprotein Beacon",
        "hosts": ["p_putida", "b_subtilis", "s_cerevisiae"],
        "linkers": ["GGGGSGGGGS", "EAAAK"],
        "feedstock_meta": {
            "type": "arabinoxylan_ferulate",
            "composition": {"cellulose_pct": 36.0, "arabinoxylan_pct": 28.0, "lignin_ferulate_pct": 18.0},
        },
        "modules": {
            "module_1_anchor": {"role": "Interfacial Anchor", "subtype": "CBM_Arabinoxylan_Anchor", "description": "CBM13 / CBM42 Arabinoxylan-Binding Module"},
            "module_2_scissor": {
                "role": "Primary Bond Scissor",
                "consortium_members": [
                    {"name": "Feruloyl_Bridge_Scissor", "subtype": "CE1_Feruloyl_Esterase"},
                    {"name": "Sidechain_De_brancher", "subtype": "GH51_Arabinofuranosidase"},
                ],
            },
            "module_3_sink": {"role": "Equilibrium Sink", "subtype": "Ferulate_Vanillin_Sink", "sink_product": "4-Vinylguaiacol -> Bio-Vanillin (via FDC1 + VpVAN)"},
            "module_4_beacon": {"role": "Optical Beacon", "subtype": "Carotenoid_Reporter", "sensor": "FerC Ferulate-Responsive Transcriptional Repressor", "readout": "Ferulate-Proportional Lycopene / Chromoprotein Readout"},
        },
        "default_lens": "rangefinder",
        "recommended_lenses": ["rangefinder", "pocketvina", "enzref", "cheminfo", "structure", "synbio"],
        "default_3d_mode": "rangefinder",
        "preconfigured_widgets": ["rangefinder_pocket", "pocketvina_multipocket", "posebusters_gate", "enzref_flux", "energetics_kinetics", "substrate_cheminfo"],
        "preconfigured_overlays": ["ov_identity", "ov_rangefinder", "ov_enzref"],
        "dashboard_config": {
            "badge": "Diferulate Ester Crosslink → Bio-Vanillin",
            "widget_panels": ["consortium_stoich", "rangefinder_matrix", "posebusters_docking", "enzref_backpressure"],
            "featured_discovery": "CE1 Feruloyl Esterase × CBM13/42 + FDC1/VpVAN Sink",
        },
        "default_weight": 35,
        "display_order": 40,
    },
    {
        "pipeline_id": "habanero-spicy-fuel",
        "title": "Habanero Capsicum GGPPS (P80042) -> Drop-In Bio-Aviation Jet Fuel (32°C, pH 6.8)",
        "short_title": "Habanero GGPPS -> Bio-Jet Fuel",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "amphipathic_lignocellulose_terpene",
        "feedstock_name": "Capsicum GGPPS (P80042) Prenyl Diphosphates (DMAPP / IPP / FPP / GGPP)",
        "feedstock_type": "isoprenoid_pyrophosphate",
        "target_bond": "Allylic Prenyl Pyrophosphate C–OPP (295 kJ/mol)",
        "bond_dissociation_kj_mol": 295.0,
        "substrate_smiles": "CC(C)=CCCC(C)=CCCC(C)=CCCC(C)=CCOP(=O)(O)OP(=O)(O)O",
        "reference_analog_smiles": "CC(C)=CCCC(C)=CCCC(C)=CC=C",
        "reaction_smiles": "CC(C)=CCCC(C)=CCCC(C)=CCCC(C)=CCOP(=O)(O)OP(=O)(O)O>[Mg+2]>CC(C)CCCC(C)CCCC(C)CCCC(C)CCO",
        "reactor_temp_c": 32.0,
        "reactor_ph": 6.8,
        "salinity_nacl_m": 0.1,
        "ionic_cofactor": "10.0 mM Mg2+",
        "sub_label": "Prenyl Precursors IPP/DMAPP (µM)",
        "int_label": "Transient GGPP / FPP Pool (µM)",
        "prod_label": "Drop-In C15/C20 Bio-Jet Terpene (µM)",
        "kcat1": 26.0, "km1": 360.0, "kcat2": 44.0, "km2": 28.0, "ki": 16.0, "boost": 8.8,
        "f1": 0.48, "f2": 0.32, "f3": 0.20,
        "linker_name": "Plastoglobule GGGGS ×3 Tether (28.0 Å Separation)",
        "sink_name": "Terpene Cyclase + Dodecane Overlay → Bio-Jet Terpene",
        "beacon_name": "ERG9/idi Sensor → Capsicum PSY (P37272) + PDS (P80093)",
        "hosts": ["s_cerevisiae", "y_lipolytica", "p_putida", "e_coli"],
        "linkers": ["GGGGSGGGGSGGGGS", "EAAAK", "GGGGSEAAAKGGGGS"],
        "feedstock_meta": {"type": "isoprenoid_pyrophosphate", "magnesium_mm": 10.0},
        "modules": {
            "module_1_anchor": {"role": "Interfacial Anchor", "subtype": "Lipid_Droplet_Oleosin_Anchor", "reference_uniprot": "P80042", "min_gravy": 0.10},
            "module_2_scissor": {"role": "Primary Bond Scissor", "subtype": "GGPPS_Prenyl_Synthase", "reference_uniprot": "P80042", "extremophile_uniprot": "A0AAQ4CWP8", "theozyme_template": "p80042_ggpps_ddxxd_mg_cluster"},
            "module_3_sink": {"role": "Equilibrium Sink", "subtype": "Terpene_Cyclase_Biofuel_Sink", "reference_uniprot": "A0ABU2D2L0", "sink_product": "Drop-In C15/C20 Bio-Jet Terpene (Phase-Separated)"},
            "module_4_beacon": {"role": "Optical Beacon", "subtype": "Carotenoid_Reporter", "sensor": "FPP/GGPP-Inducible ERG9/idi Promoter", "reporter_uniprot": "P37272", "desaturase_uniprot": "P80093", "readout": "Capsicum Chromoplastic Lycopene/Capsanthin Readout (472/503 nm)"},
        },
        "default_lens": "metallo",
        "recommended_lenses": ["metallo", "enzref", "pocketvina", "cheminfo", "energetics", "rangefinder"],
        "default_3d_mode": "theozyme",
        "preconfigured_widgets": ["metallo_cshm", "cgr_ood", "enzref_flux", "pocketvina_multipocket", "theozyme_compact", "energetics_kinetics"],
        "preconfigured_overlays": ["ov_identity", "ov_enzref", "ov_gate_verdict", "ov_rangefinder"],
        "dashboard_config": {
            "badge": "DDxxD [Mg2+] Prenyl Metabolon → Jet-A1 Terpene",
            "widget_panels": ["metallo_coordination", "enzref_backpressure", "cgr_ood_gate", "pslim_couplers"],
            "featured_discovery": "P80042 × A0A7J9SG79 (0.67 Å GGR Sink) · 9.63× C/C* Scaffold",
        },
        "default_weight": 100,
        "display_order": 50,
    },
    {
        "pipeline_id": "biochar-water-remediation",
        "title": "Self-Regenerating Agro-Waste Biochar -> Micropollutant Mineralization (30°C, pH 6.5)",
        "short_title": "Biochar -> Water Remediation",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "interfacial_hydrophobic_polymer",
        "feedstock_name": "Agro-Waste Biochar (Bagasse / Ouricuri / Mg-Al LDH) + Emerging Micropollutants (Diclofenac, Dyes, Atrazine)",
        "feedstock_type": "emerging-water-contaminants-on-biochar",
        "target_bond": "Diaryl Amine / Thiazine Chromophore / Aryl C–Cl (385 kJ/mol)",
        "bond_dissociation_kj_mol": 385.0,
        "substrate_smiles": "OC(=O)Cc1ccccc1Nc2c(Cl)cccc2Cl",
        "reference_analog_smiles": "CC(=O)Nc1ccc(O)cc1",
        "reaction_smiles": "OC(=O)Cc1ccccc1Nc2c(Cl)cccc2Cl>O=O>OC(=O)C=CC=CC(=O)O",
        "reactor_temp_c": 30.0,
        "reactor_ph": 6.5,
        "salinity_nacl_m": 0.05,
        "ionic_cofactor": "5.0 mM Cu2+ + Mg/Al-LDH",
        "sub_label": "Adsorbed Diclofenac / Micropollutant (µM)",
        "int_label": "Chlorinated / Quinone Intermediate (µM)",
        "prod_label": "Mineralized Ring-Cleaved + LDH-Cl⁻ Sink (µM)",
        "kcat1": 25.0, "km1": 370.0, "kcat2": 43.0, "km2": 30.0, "ki": 19.0, "boost": 8.4,
        "f1": 0.45, "f2": 0.35, "f3": 0.20,
        "linker_name": "GGGGS ×3 Biochar-Pore Tether (28.0 Å Separation)",
        "sink_name": "Catechol 1,2-Dioxygenase + Mg/Al-LDH Chloride Sink (Regenerates q_e)",
        "beacon_name": "DmpR / MphR Phenolic & Macrolide Sensor → Lycopene Breakthrough Alert",
        "hosts": ["p_pastoris", "b_subtilis", "s_cerevisiae"],
        "linkers": ["GGGGSGGGGSGGGGS", "PTPTPTPTPTPT"],
        "feedstock_meta": {
            "type": "emerging-water-contaminants-on-biochar",
            "matrix_adsorbents": {"sugarcane_bagasse_biochar_pct": 45.0, "ouricuri_syagrus_coronata_biochar_pct": 35.0, "mg_al_ldh_composite_pct": 20.0},
            "contaminant_fractions": {"nsaids_and_phenolics_diclofenac_paracetamol_pct": 45.0, "synthetic_dyes_methylene_blue_rhodamine_pct": 35.0, "chlorinated_triazines_and_quinolones_atrazine_ciprofloxacin_pct": 20.0},
        },
        "modules": {
            "module_1_anchor": {"role": "Interfacial Biochar Pore Anchor", "subtype": "Biochar_Graphitic_CBM_Anchor", "description": "Amphiphilic Class II Hydrophobin / Aromatic CBM anchoring enzymes onto graphitic sp2 biochar pores without leaching"},
            "module_2_scissor": {
                "role": "Primary Micropollutant Scissor (3-Enzyme Bio-Regeneration Swarm)",
                "consortium_members": [
                    {"name": "Phenolic_NSAID_Oxidizer", "subtype": "MultiCopper_Laccase", "target_fraction": "Diclofenac, Paracetamol & 17beta-Estradiol (45%)"},
                    {"name": "Chromophore_Dye_Decolorizer", "subtype": "DyP_Peroxidase_Ligninase", "target_fraction": "Methylene Blue & Rhodamine B Dyes (35%)"},
                    {"name": "Halogenated_Herbicide_Antibiotic_Cleaver", "subtype": "Chlorohydrolase_Dehalogenase", "target_fraction": "Atrazine & Ciprofloxacin (20%)"},
                ],
            },
            "module_3_sink": {"role": "Equilibrium Sink & Pore Regenerator", "subtype": "Catechol_Dioxygenase_LDH_Sink", "sink_product": "Catechol 1,2-Dioxygenase Ring Cleavage + Mg/Al-LDH Chloride Intercalation (Restores Free Biochar Sites q_e)"},
            "module_4_beacon": {"role": "Optical Column-Breakthrough Beacon", "subtype": "Carotenoid_Reporter", "sensor": "DmpR / MphR Phenolic & Macrolide Transcriptional Biosensor", "readout": "Lycopene / Phytoene Desaturase Column Breakthrough Optical Alert"},
        },
        "default_lens": "rangefinder",
        "recommended_lenses": ["rangefinder", "pocketvina", "metallo", "cheminfo", "enzref", "msms_derep"],
        "default_3d_mode": "rangefinder",
        "preconfigured_widgets": ["rangefinder_pocket", "pocketvina_multipocket", "posebusters_gate", "metallo_cshm", "cgr_ood", "substrate_cheminfo", "enzref_flux"],
        "preconfigured_overlays": ["ov_identity", "ov_rangefinder", "ov_gate_verdict"],
        "dashboard_config": {
            "badge": "Biochar Pore Bio-Regeneration (45% NSAID / 35% Dye / 20% Cl-Aryl)",
            "widget_panels": ["rangefinder_matrix", "posebusters_docking", "metallo_coordination", "super_pipeline_handoff"],
            "featured_discovery": "M0M3V2 DUF2071 Electron Shuttle (0.80 Å, 98.4% IoU) + F7PN29 FAA Sink",
        },
        "default_weight": 100,
        "display_order": 60,
    },
    {
        "pipeline_id": "cyanide-mine-tailings",
        "title": "Alkaline Gold-Mine Cyanide & Sulfide Tailings -> MBL-Rhodanese Detoxification (38°C, pH 9.8)",
        "short_title": "Mine Cyanide -> MBL-Rhodanese",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "haloalkaliphilic_brine_electrolyte",
        "feedstock_name": "Alkaline Gold-Mine Heap Leachate (Cyanide CN- + Persulfide GSSH / Sulfide HS-, pH 9.8, 3.0 M NaCl)",
        "feedstock_type": "alkaline-cyanide-sulfide-leachate",
        "target_bond": "Nitrile C≡N + Persulfide Hydrodisulfide R–S–SH (415 kJ/mol)",
        "bond_dissociation_kj_mol": 415.0,
        "substrate_smiles": "N#CCc1ccccc1",
        "reference_analog_smiles": "N#CS",
        "reaction_smiles": "N#CSCCc1ccc(O)c(O)c1>[Zn+2].O>NC(=O)SCCc1ccc(O)c(O)c1",
        "reactor_temp_c": 38.0,
        "reactor_ph": 9.8,
        "salinity_nacl_m": 3.0,
        "ionic_cofactor": "3.0 M NaCl + Dinuclear Zn2+",
        "sub_label": "Free Cyanide [CN⁻] & Persulfide [GSSH] (µM)",
        "int_label": "Reactive Sulfane / Thiosulfate Pool (µM)",
        "prod_label": "Non-Toxic Thiocyanate [SCN⁻] + Sulfate Sink (µM)",
        "kcat1": 26.5, "km1": 340.0, "kcat2": 55.0, "km2": 26.0, "ki": 22.0, "boost": 9.2,
        "f1": 0.44, "f2": 0.36, "f3": 0.20,
        "linker_name": "GGGGS ×3 Haloalkaliphilic Tether (28.0 Å Separation)",
        "sink_name": "0.67 Å MBL–Rhodanese Chameleon (A0ABD6AX71 × M0AE48) → SCN⁻ + SO₄²⁻",
        "beacon_name": "ArsR/BigR Sensor (A0A2S2KQG4) → Halophilic CrtI (A0A0W1R8L8)",
        "hosts": ["n_magadii", "h_volcanii", "p_putida"],
        "linkers": ["GGGGSGGGGSGGGGS", "EAAAK"],
        "feedstock_meta": {"type": "alkaline-cyanide-sulfide-leachate", "salinity_nacl_m": 3.0},
        "modules": {
            "module_1_anchor": {"role": "Interfacial Tailings / Mineral-Slurry Anchor", "subtype": "Halophilic_Biofilm_Hydrophobin_Anchor", "reference_uniprot": "M0GR98", "min_gravy": 0.05},
            "module_2_scissor": {"role": "Bifunctional MBL-Rhodanese Persulfide Dioxygenase-Sulfurtransferase", "subtype": "MBL_Rhodanese_Chameleon_Swarm", "reference_uniprot": "A0ABD6AX71", "extremophile_uniprot": "M0AE48", "theozyme_template": "mbl_zn2_rhodanese_cys_persulfide"},
            "module_3_sink": {"role": "Equilibrium Sink", "subtype": "Thiocyanate_Sulfate_Mineral_Sink", "reference_uniprot": "M0AE48", "sink_product": "Non-Toxic Thiocyanate SCN- + Sulfate SO4(2-) (Gypsum Precipitation)"},
            "module_4_beacon": {"role": "Optical Breakthrough Beacon", "subtype": "ArsR_Persulfide_Carotenoid_Beacon", "sensor": "ArsR/BigR Metalloregulator & Sulfane Sensor (A0A2S2KQG4 -> S2EBX9)", "reporter_uniprot": "A0A0W1R8L8", "readout": "Halophilic Phytoene Dehydrogenase CrtI Bacterioruberin Readout (505 nm)"},
        },
        "default_lens": "metallo",
        "recommended_lenses": ["metallo", "biochem", "pocketvina", "energetics", "rangefinder", "structure"],
        "default_3d_mode": "electrostatic",
        "preconfigured_widgets": ["metallo_cshm", "cgr_ood", "biochem_shifts", "pocketvina_multipocket", "pgal_allostery", "core_rmsd"],
        "preconfigured_overlays": ["ov_identity", "ov_biochem", "ov_charge_shell", "ov_gate_verdict"],
        "dashboard_config": {
            "badge": "Dinuclear Zn2+ MBL–Rhodanese Chameleon (pH 9.8, 3.0 M NaCl)",
            "widget_panels": ["metallo_coordination", "cgr_ood_gate", "halophile_shell", "super_pipeline_handoff"],
            "featured_discovery": "A0ABD6AX71 × M0AE48 (0.67 Å MBL–Rhodanese) + A0A0W1R9J0 NH3 Sink",
        },
        "default_weight": 85,
        "display_order": 70,
    },
    {
        "pipeline_id": "desalination-brine-upcycling",
        "title": "Desalination Brine & Cheese-Whey Permeate -> Soda-Lake GalE/Glf Rare Sugars (45°C, pH 9.5)",
        "short_title": "Brine & Whey -> GalE/Glf Sugars",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "haloalkaliphilic_brine_electrolyte",
        "feedstock_name": "Hypersaline Desalination Reject Brine + Cheese-Whey Permeate (3.5 M NaCl, pH 9.5, Lactose / UDP-Glucose)",
        "feedstock_type": "hypersaline-whey-lactose-brine",
        "target_bond": "Pyranose C4–OH & Pyranose–Furanose Ring Contraction (305 kJ/mol)",
        "bond_dissociation_kj_mol": 305.0,
        "substrate_smiles": "OCC1OC(O)C(O)C(O)C1O",
        "reference_analog_smiles": "OCC1OC(O)C(O)C1O",
        "reaction_smiles": "OCC1OC(Oc2ccccc2)C(O)C(O)C1O>O>OCC1OC(O)C(O)C(O)C1O",
        "reactor_temp_c": 45.0,
        "reactor_ph": 9.5,
        "salinity_nacl_m": 3.5,
        "ionic_cofactor": "3.5 M NaCl + NAD+ / FAD",
        "sub_label": "Salted Whey Lactose / UDP-Glucose (µM)",
        "int_label": "Transient UDP-Galactopyranose Pool (µM)",
        "prod_label": "Rare UDP-Galactofuranose & Prebiotic GOS Sink (µM)",
        "kcat1": 27.0, "km1": 330.0, "kcat2": 57.5, "km2": 24.0, "ki": 20.0, "boost": 9.5,
        "f1": 0.50, "f2": 0.30, "f3": 0.20,
        "linker_name": "GGGGSEAAAKGGGGS Soda-Lake Bridge (28.0 Å Separation)",
        "sink_name": "0.44 Å GalE (D3SWG7) + 0.78 Å Glf Mutase (A0A1I1DB55) → UDP-Galf",
        "beacon_name": "GalR/LacI Sensor → Halophilic CrtI Bacterioruberin Beacon",
        "hosts": ["h_volcanii", "n_magadii", "b_subtilis"],
        "linkers": ["GGGGSEAAAKGGGGS", "GGGGSGGGGSGGGGS"],
        "feedstock_meta": {"type": "hypersaline-whey-lactose-brine", "salinity_nacl_m": 3.5},
        "modules": {
            "module_1_anchor": {"role": "Halophilic S-Layer / Immobilized Resin Anchor", "subtype": "Halophilic_CBM_SLayer_Anchor", "reference_uniprot": "M0GR98", "min_gravy": 0.05},
            "module_2_scissor": {"role": "Soda-Lake NAD+-Dependent GalE 4-Epimerase", "subtype": "SodaLake_GalE_Epimerase", "reference_uniprot": "D3SWG7", "extremophile_uniprot": "A0ABD5UZ94", "theozyme_template": "rossmann_yx3k_nad_epimerase"},
            "module_3_sink": {"role": "FAD-Dependent Pyranose-Furanose Mutase Sink", "subtype": "FAD_Glf_Galactofuranose_Sink", "reference_uniprot": "A0A1I1DB55", "sink_product": "High-Value UDP-Galactofuranose & Prebiotic Galacto-Oligosaccharides (GOS)"},
            "module_4_beacon": {"role": "Optical Conversion Beacon", "subtype": "Halophilic_Carotenoid_Reporter", "sensor": "GalR / LacI Halophilic Galactose-Inducible Promoter", "reporter_uniprot": "A0A0W1R8L8", "readout": "Halophilic Phytoene Dehydrogenase CrtI Ruby Bacterioruberin Readout"},
        },
        "default_lens": "biochem",
        "recommended_lenses": ["biochem", "structure", "enzref", "pocketvina", "rangefinder", "energetics"],
        "default_3d_mode": "electrostatic",
        "preconfigured_widgets": ["biochem_shifts", "core_rmsd", "tm_score", "enzref_flux", "pocketvina_multipocket", "energetics_kinetics"],
        "preconfigured_overlays": ["ov_identity", "ov_biochem", "ov_charge_shell", "ov_plddt"],
        "dashboard_config": {
            "badge": "3.5 M NaCl Soda-Lake GalE/Glf Epimerization (pH 9.5)",
            "widget_panels": ["halophile_shell", "enzref_backpressure", "rangefinder_matrix", "super_pipeline_handoff"],
            "featured_discovery": "D3SWG7 × A0ABD5UZ94 (0.44 Å, TM 0.996) + A0A1I1DB55 Glf Mutase",
        },
        "default_weight": 100,
        "display_order": 80,
    },
    {
        "pipeline_id": "smorf-hla-immunopeptidomics",
        "title": "Dark-Proteome smORF -> HLA-I Surface Antigen Presentation & Dual-Reporter CRISPR Screen (37°C, pH 7.2) [AUTO-COMPILED 4/4]",
        "short_title": "Dark smORF -> HLA-I Immunopeptidome",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "intracellular_peptide_presentation",
        "feedstock_name": "Translated Dark-Proteome smORF Pool & ERAP1/HLA-A*02:01 Peptide Substrates",
        "feedstock_type": "dark-proteome-smorf-hla",
        "target_bond": "C-Terminal Hydrophobic P9 Anchor Peptide Bond (PSMB8 / ERAP1 Molecular Ruler)",
        "bond_dissociation_kj_mol": 320.0,
        "substrate_smiles": "CC(C)CC(NC(=O)C(Cc1ccc(O)cc1)NC(=O)C)C(=O)N1CCCC1C(=O)NC(C)C(=O)O",
        "reference_analog_smiles": "CC(C)C(NC(=O)C(Cc1cnc[nH]1)NC(=O)C(C(C)C)N)C(=O)O",
        "reaction_smiles": "CC(C)CC(NC(=O)C(Cc1ccc(O)cc1)NC(=O)C)C(=O)N1CCCC1C(=O)NC(C)C(=O)O>O>CC(C)C(NC(=O)C(Cc1cnc[nH]1)NC(=O)C(C(C)C)N)C(=O)O",
        "reactor_temp_c": 37.0,
        "reactor_ph": 7.2,
        "salinity_nacl_m": 0.15,
        "ionic_cofactor": "Zn2+ ERAP1 Aminopeptidase",
        "sub_label": "Translated Dark-Proteome smORF Pool (µM)",
        "int_label": "Cytosolic / ER Extended Precursor Peptide (µM)",
        "prod_label": "Surface pMHC-I (HLA-A*02:01) Presented Complex (µM eq)",
        "kcat1": 28.5, "km1": 310.0, "kcat2": 54.0, "km2": 25.0, "ki": 17.5, "boost": 9.1,
        "f1": 0.46, "f2": 0.34, "f3": 0.20,
        "linker_name": "TAP1/2 ER-Lumen Peptide Loading Complex (PLC · 28.0 Å Separation)",
        "sink_name": "TAP1/2 + ERAP1 8–10 aa Molecular Ruler Sink (A0A897MT85 → HLA-A*02:01 B/F Pockets)",
        "beacon_name": "Dual-Reporter CRISPR Δ_presentation + MS/MS HCD pseudo_reverse Decoy Gate (W0JQR7)",
        "hosts": ["h_sapiens", "e_coli", "s_cerevisiae"],
        "linkers": ["GGGGSGGGGSGGGGS", "TAP1_PLC_BRIDGE"],
        "feedstock_meta": {"type": "dark-proteome-smorf-hla", "er_ruler_aa": "8-10"},
        "modules": {
            "module_1_anchor": {"role": "MHC-I Groove B/F Pocket Anchor", "subtype": "HLA_B_F_Groove_Anchor", "min_gravy": -0.20},
            "module_2_scissor": {"role": "ERAP1 / PSMB8 Molecular Ruler Trim Scissor", "subtype": "ERAP1_PSMB8_Ruler"},
            "module_3_sink": {"role": "pMHC-I Surface Presentation Sink", "subtype": "TAP_ERAP1_HLA_Sink", "sink_product": "Surface pMHC-I (HLA-A*02:01) Complex"},
            "module_4_beacon": {"role": "Dual-Reporter CRISPR & MS/MS Decoy Beacon", "subtype": "CRISPR_HCD_MSMS_Beacon", "reporter_uniprot": "W0JQR7"},
        },
        "default_lens": "binder",
        "recommended_lenses": ["binder", "proteomics", "cofolding", "tpp", "benein", "enzref"],
        "default_3d_mode": "chimera28",
        "preconfigured_widgets": ["binder_msms", "ipsae_minipae", "proteomics_ms", "benein_pgpt", "tpp_microprotein_ko"],
        "preconfigured_overlays": ["ov_identity", "ov_plddt", "ov_gate_verdict", "ov_size"],
        "dashboard_config": {
            "badge": "Dark smORF → HLA-A*02:01 + MS/MS HCD + Binder Triage",
            "widget_panels": ["binder_counterscreen_panel", "msms_derep_panel", "tpp_staple", "efo_hygiene_audit"],
            "featured_discovery": "A0A897MT85 ERAP1 Ruler + W0JQR7 HCD Decoy Gate + Layer 27 8.5 Å Cβ Counterscreen",
        },
        "default_weight": 85,
        "display_order": 90,
    },
    {
        "pipeline_id": "soda-lake-acetyl-chitin-upcycling",
        "title": "Soda-Lake Crustacean Chitin -> N-Acetylated Glucosamine Biopolymer via DUF5816 GNAT (45°C, pH 9.8) [AUTO-COMPILED 4/4]",
        "short_title": "Soda-Lake Chitin -> DUF5816 GNAT",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "haloalkaliphilic_brine_electrolyte",
        "feedstock_name": "Alkaline Crustacean Chitin & Soda-Lake Brine Waste -> Functionalized GlcNAc Biopolymer",
        "feedstock_type": "alkaline-chitin-glcnac-brine",
        "target_bond": "β-1,4-N-Acetylglucosamine Glycosidic & Amide Bond (325 kJ/mol)",
        "bond_dissociation_kj_mol": 325.0,
        "substrate_smiles": "CC(=O)NC1C(O)OC(CO)C(O)C1O",
        "reference_analog_smiles": "NC1C(O)OC(CO)C(O)C1O",
        "reaction_smiles": "CC(=O)NC1C(O)OC(CO)C(O)C1O>O>NC1C(O)OC(CO)C(O)C1O.CC(=O)O",
        "reactor_temp_c": 45.0,
        "reactor_ph": 9.8,
        "salinity_nacl_m": 3.2,
        "ionic_cofactor": "3.2 M NaCl + Acetyl-CoA",
        "sub_label": "Alkaline Crustacean Chitin / Chitobiose (µM)",
        "int_label": "Deacetylated Glucosamine Monomer [GlcN] (µM)",
        "prod_label": "N-Acetylated Chito-Oligomer & UDP-GlcNAc Sink (µM)",
        "kcat1": 27.5, "km1": 335.0, "kcat2": 52.0, "km2": 26.0, "ki": 19.0, "boost": 9.3,
        "f1": 0.48, "f2": 0.32, "f3": 0.20,
        "linker_name": "GGGGSEAAAKGGGGS Haloalkaliphilic Soda-Lake Bridge (28.0 Å)",
        "sink_name": "Solved DUF5816 GNAT Acetyltransferase Sink (A0AAE3FRF8 × M0AEU6 · 95.5% Pocket IoU)",
        "beacon_name": "NagC GlcNAc Sensor → Halophilic Bacterioruberin CrtI Beacon (A0A0W1R8L8)",
        "hosts": ["n_magadii", "h_volcanii", "p_putida"],
        "linkers": ["GGGGSEAAAKGGGGS", "GGGGSGGGGSGGGGS"],
        "feedstock_meta": {"type": "alkaline-chitin-glcnac-brine", "salinity_nacl_m": 3.2},
        "modules": {
            "module_1_anchor": {"role": "Halophilic Chitin-Binding S-Layer Anchor", "subtype": "Halophilic_CBM_SLayer_Anchor", "reference_uniprot": "M0GR98"},
            "module_2_scissor": {"role": "Alkaliphilic Chitinase / Deacetylase Scissor", "subtype": "Alkaliphilic_Chitinase_GH18"},
            "module_3_sink": {"role": "DUF5816 GNAT Acetyltransferase Equilibrium Sink", "subtype": "DUF5816_GNAT_Sink", "reference_uniprot": "A0AAE3FRF8", "partner_uniprot": "M0AEU6"},
            "module_4_beacon": {"role": "NagC GlcNAc Halophilic Bacterioruberin Beacon", "subtype": "NagC_CrtI_Beacon", "reporter_uniprot": "A0A0W1R8L8"},
        },
        "default_lens": "rangefinder",
        "recommended_lenses": ["rangefinder", "biochem", "pocketvina", "enzref", "flex3di", "proteomics"],
        "default_3d_mode": "rangefinder",
        "preconfigured_widgets": ["rangefinder_pocket", "biochem_shifts", "pocketvina_multipocket", "enzref_flux", "flex3di_cryptic", "binder_msms"],
        "preconfigured_overlays": ["ov_identity", "ov_rangefinder", "ov_biochem", "ov_charge_shell"],
        "dashboard_config": {
            "badge": "Solved Dark DUF5816 GNAT · 95.5% Pocket IoU (45°C, pH 9.8)",
            "widget_panels": ["rangefinder_matrix", "halophile_shell", "enzref_backpressure", "pslim_couplers"],
            "featured_discovery": "A0AAE3FRF8 × M0AEU6 Solved DUF5816 GNAT · 95.5% RangeFinder Pocket IoU",
        },
        "default_weight": 85,
        "display_order": 100,
    },
    {
        "pipeline_id": "kaist-colorectal-cancer-reversion",
        "title": "KAIST BENEIN Colorectal Cancer Reversion (MYB P10242 + HDAC2 Q92769 + FOXA2 Q9Y261 → EP300 / Enterocyte Attractor, 37°C, pH 7.4) [LAYER 22 AUTO-COMPILED 4/4]",
        "short_title": "KAIST BENEIN Cancer Reversion",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "nuclear_chromatin_boolean_attractor",
        "feedstock_name": "Colorectal Carcinoma WNT/MYC Chromatin Pool (H3K9ac/H3K27ac Silenced) -> Normal Enterocyte Attractor",
        "feedstock_type": "nuclear-grn-attractor-reversion",
        "target_bond": "HDAC2 Zn2+ ε-N-Acetyl-L-Lysine Deacetylation & MYB-EP300 KIX LxxLL Tether (340 kJ/mol)",
        "bond_dissociation_kj_mol": 340.0,
        "substrate_smiles": "CC(=O)NCCCCC(N)C(=O)O",
        "reference_analog_smiles": "O=C(CCCCCCC(=O)Nc1ccccc1)NO",
        "reaction_smiles": "CC(=O)NCCCCC(N)C(=O)O>O>NCCCCC(N)C(=O)O.CC(=O)O",
        "reactor_temp_c": 37.0,
        "reactor_ph": 7.4,
        "salinity_nacl_m": 0.15,
        "ionic_cofactor": "Nuclear Zn2+ (HDAC2)",
        "sub_label": "Malignant WNT/MYC Chromatin Pool (H3K9ac/H3K27ac Silenced, µM eq)",
        "int_label": "De-Repressed CDX2 / HNF4A Enhancer Pool (µM eq)",
        "prod_label": "Differentiated Normal Enterocyte Attractor (VIL1+ / KLF4+, µM eq)",
        "kcat1": 27.5, "km1": 330.0, "kcat2": 56.5, "km2": 23.5, "ki": 18.0, "boost": 9.8,
        "f1": 0.45, "f2": 0.35, "f3": 0.20,
        "linker_name": "MYB_TAD[261..304] Disordered Dual-SLiM Bridge (28 aa, GRAVY -1.16)",
        "sink_name": "MYB LxxLL (297..304 ELELLLMS) Blockade → EP300 (Q09472) Redirection to CDX2/HNF4A",
        "beacon_name": "Layer 22 Bit-Sliced 64-Way BENEIN Attractor Gate (Mask 7 → Mask 968 · 100.0% Reversion, Synergy +0.9413)",
        "hosts": ["h_sapiens"],
        "linkers": ["MYB_TAD_261_304_IDR"],
        "feedstock_meta": {"type": "nuclear-grn-attractor-reversion", "grn_network": "KAIST_Colorectal_Enterocyte_GRN_10Gene"},
        "modules": {
            "module_1_anchor": {"role": "Nuclear Transcription Factor / IDR Anchor", "subtype": "Nuclear_IDR_LxxLL_TF", "reference_uniprot": "Q9Y261", "secondary_uniprot": "P10242"},
            "module_2_scissor": {"role": "Zn2+ Histone Deacetylase Scissor", "subtype": "HDAC2_Zn2_Deacetylase", "reference_uniprot": "Q92769"},
            "module_3_sink": {"role": "EP300 KIX Co-Activator Redirection Sink", "subtype": "EP300_KIX_Enterocyte_Sink", "reference_uniprot": "Q09472", "slim_motif": "ELELLLMS"},
            "module_4_beacon": {"role": "64-Way Boolean Attractor & Causal Perturbation Gate", "subtype": "BENEIN_Attractor_PGPT_Gate", "knockdown_combo": "MYB + HDAC2 + FOXA2"},
        },
        "default_lens": "benein",
        "recommended_lenses": ["benein", "enzref", "cofolding", "metallo", "binder", "tpp"],
        "default_3d_mode": "chimera28",
        "preconfigured_widgets": ["benein_pgpt", "pslim_tether", "enzref_flux", "ipsae_minipae", "metallo_cshm"],
        "preconfigured_overlays": ["ov_identity", "ov_enzref", "ov_gate_verdict", "ov_plddt"],
        "dashboard_config": {
            "badge": "Layer 22+26 BENEIN 100% Enterocyte Reversion · Synergy +0.9413",
            "widget_panels": ["benein_attractor_scan", "pslim_couplers", "causal_pgpt_audit", "metallo_coordination"],
            "featured_discovery": "MYB P10242 + HDAC2 Q92769 + FOXA2 Q9Y261 → EP300 Q09472 (Mask 7 → Mask 968)",
        },
        "default_weight": 85,
        "display_order": 110,
    },
    {
        "pipeline_id": "skin-volatile-odor-sink",
        "title": "Topical Skin-Commensal Volatile-Odor Sink: Sweat L-Lactate & Branched VFAs -> Non-Attractant Sebum Ester & Linalool Film (33°C, pH 5.4)",
        "short_title": "Topical Skin-Commensal Odor Sink",
        "pipeline_kind": "compiled_4_of_4",
        "regime_class": "amphipathic_lignocellulose_terpene",
        "feedstock_name": "Topical Skin Sweat L-Lactic Acid (55%), Isovaleric Acid (30%) & 3-Methyl-2-Hexenoic Acid (15%) on Stratum Corneum (33°C, pH 5.4)",
        "feedstock_type": "topical-eccrine-apocrine-carboxylic-kairomones",
        "target_bond": "α-Hydroxy & Branched Carboxylic Acid C(=O)–OH → Sebum Terpene/Wax Ester C(=O)–OR (315 kJ/mol)",
        "bond_dissociation_kj_mol": 315.0,
        "substrate_smiles": "CC(O)C(=O)O",
        "reference_analog_smiles": "CC(O)C(=O)OCC=C(C)CCC=C(C)C",
        "reaction_smiles": "CC(O)C(=O)O.CC(C)=CCCC(C)=CCO>O>CC(O)C(=O)OCC=C(C)CCC=C(C)C",
        "reactor_temp_c": 33.0,
        "reactor_ph": 5.4,
        "salinity_nacl_m": 0.045,
        "ionic_cofactor": "45.0 mM Sweat NaCl + FMN",
        "sub_label": "Sweat L-Lactate & Volatile Carboxylic Kairomones (µM)",
        "int_label": "Transient Pyruvate / Lactoyl- & Isovaleryl-CoA Pool (µM)",
        "prod_label": "Non-Attractant Geranyl Ester & (R)-Linalool Sebum Sink (µM)",
        "kcat1": 28.0, "km1": 320.0, "kcat2": 55.0, "km2": 24.5, "ki": 18.5, "boost": 9.4,
        "f1": 0.55, "f2": 0.30, "f3": 0.15,
        "linker_name": "GGGGSEAAAKGGGGS Non-Penetrating Corneocyte Tether (28.0 Å Separation)",
        "sink_name": "WS/DGAT Wax-Ester Synthase (Q8GGG1) + Atf1 (P40353) + (R)-Linalool Synthase (D5SL78)",
        "beacon_name": "LldR Sweat-Lactate Sensor (P0ACL7) → Commensal CrtM/CrtN Golden C30 Carotenoid (Q4L976) + ΔthyA Δalr",
        "hosts": ["s_epidermidis_atcc12228", "c_acnes_kpa171202", "l_plantarum_wcfs1", "b_subtilis_spores"],
        "linkers": ["GGGGSEAAAKGGGGS", "GGGGSGGGGSGGGGS", "EAAAK"],
        "feedstock_meta": {
            "type": "topical-eccrine-apocrine-carboxylic-kairomones",
            "delivery_mode": "non_penetrating_topical_stratum_corneum_film",
            "sweat_nacl_mm": 45.0,
            "volatile_precursor_fractions": {
                "eccrine_l_lactic_acid_ir8a_kairomone_pct": 55.0,
                "branched_isovaleric_and_propionic_acid_pct": 30.0,
                "apocrine_3_methyl_2_hexenoic_acid_pct": 15.0,
            },
        },
        "modules": {
            "module_1_anchor": {
                "role": "Non-Penetrating Stratum Corneum Corneocyte & Sebum-Lipocalin Anchor",
                "subtype": "Stratum_Corneum_Lipocalin_Elafin_Anchor",
                "reference_uniprot": "P19957",
                "lipocalin_carrier_uniprot": "P05090",
                "commensal_wall_uniprot": "Q8CP02",
                "min_gravy": -0.25,
                "description": "Human epidermal Elafin cementoin motif (P19957) & endogenous sweat odorant-carrier Apolipoprotein D calyx (P05090) / S. epidermidis LysM-LytH surface anchor (Q8CP02); tethers cascade to outer corneocytes and sheds naturally via desquamation",
            },
            "module_2_scissor": {
                "role": "Topical 3-Enzyme Sweat Kairomone & Malodor Scissor Consortium",
                "subtype": "Skin_Lactate_AcylCoA_Scissor_Swarm",
                "reference_uniprot": "Q8CMZ0",
                "extremophile_uniprot": "Q44467",
                "theozyme_template": "fmn_lox_his_tyr_lactate_oxidase",
                "consortium_members": [
                    {"name": "Eccrine_LLactate_Scissor", "subtype": "FMN_Lactate_Oxidase_Dehydrogenase", "reference_uniprot": "Q44467", "commensal_orthologs": ["Q8CMZ0", "Q6A9C3", "P59390", "P33232"], "target_fraction": "L-Lactic Acid IR8a Kairomone (55%)"},
                    {"name": "Branched_VFA_CoA_Activator", "subtype": "Short_Branched_AcylCoA_Synthetase", "reference_uniprot": "O31826", "target_fraction": "Isovaleric & Propionic Acids (30%)"},
                    {"name": "Apocrine_Hexenoate_Scissor", "subtype": "Sebaceous_Acyltransferase_CoATransferase", "reference_uniprot": "Q5HS07", "target_fraction": "(E)-3-Methyl-2-Hexenoic Acid (15%)"},
                ],
            },
            "module_3_sink": {
                "role": "Non-Attractant Terpene & Sebum Wax-Ester Equilibrium Sink",
                "subtype": "WaxEster_Linalool_Terpene_Sink",
                "reference_uniprot": "Q8GGG1",
                "secondary_ester_uniprot": "P40353",
                "terpene_cyclase_uniprot": "D5SL78",
                "cineole_cyclase_uniprot": "B5GMG2",
                "sink_product": "Geranyl L-Lactate / Sebum Wax Esters (LogP +3.24) & (R)-Linalool (Defeats Pyruvate/Acyl-CoA Ki)",
            },
            "module_4_beacon": {
                "role": "Sweat L-Lactate Biosensor, Carotenoid Patch-Exhaustion Readout & Biocontainment",
                "subtype": "Lactate_Inducible_Staphyloxanthin_Beacon",
                "sensor": "LldR L-Lactate Transcriptional Regulator (P0ACL7) + ΔthyA Δalr Topical Auxotrophy",
                "regulator_uniprot": "P0ACL7",
                "reporter_uniprot": "Q4L976",
                "desaturase_uniprot": "Q2FDU6",
                "readout": "Commensal CrtM/CrtN Golden C30 Antioxidant Carotenoid Film Readout (450/478 nm)",
            },
        },
        "default_lens": "cheminfo",
        "recommended_lenses": ["cheminfo", "enzref", "pocketvina", "synbio", "rangefinder", "proteomics"],
        "default_3d_mode": "covalent_substrate",
        "preconfigured_widgets": ["substrate_cheminfo", "enzref_flux", "pocketvina_multipocket", "posebusters_gate", "synbio_cassette", "energetics_kinetics", "binder_msms"],
        "preconfigured_overlays": ["ov_identity", "ov_rangefinder", "ov_enzref", "ov_gate_verdict"],
        "dashboard_config": {
            "badge": "Non-Penetrating Topical Film · LogP +3.24 Sebum Sink (33°C, pH 5.4)",
            "widget_panels": ["skin_kairomone_sink", "synbio_biosafety", "enzref_backpressure", "consortium_stoich"],
            "featured_discovery": "P19957 Elafin × Q8CMZ0 Lactate Scissor + Q8GGG1 Wax-Ester Sink + ΔthyA Δalr",
        },
        "default_weight": 85,
        "display_order": 120,
    },
]

COMPILED_SEED_BY_ID: dict[str, dict[str, Any]] = {
    row["pipeline_id"]: row for row in COMPILED_PIPELINE_SEED
}


def get_db_uri() -> str:
    return os.getenv("PG_BIO_URL", "postgresql://jonatas@localhost:28818/bio_demo")


def ensure_pipeline_registry_tables(conn) -> None:
    """Idempotently creates DB-backed pipeline, regime, lens & dashboard tables and seeds missing rows."""
    with conn.cursor() as cur:
        # 1. Widen bio_substrates columns if still bounded by legacy varchar(50/60) so all 12+ scenarios fit cleanly.
        cur.execute(
            """
            DO $$
            BEGIN
                IF to_regclass('public.bio_substrates') IS NOT NULL THEN
                    ALTER TABLE bio_substrates ALTER COLUMN pipeline_id TYPE TEXT;
                    ALTER TABLE bio_substrates ALTER COLUMN target_bond TYPE TEXT;
                END IF;
            END $$;
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bio_regime_classes (
                class_id TEXT PRIMARY KEY,
                badge TEXT NOT NULL,
                color TEXT NOT NULL,
                purpose TEXT NOT NULL,
                formula_latex TEXT NOT NULL,
                anchor_axis_title TEXT NOT NULL,
                weights_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bio_pipelines (
                pipeline_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                short_title TEXT NOT NULL DEFAULT '',
                pipeline_kind TEXT NOT NULL DEFAULT 'compiled_4_of_4',
                regime_class TEXT NOT NULL DEFAULT 'interfacial_hydrophobic_polymer',
                feedstock_name TEXT NOT NULL DEFAULT '',
                feedstock_type TEXT NOT NULL DEFAULT '',
                target_bond TEXT NOT NULL DEFAULT '',
                bond_dissociation_kj_mol DOUBLE PRECISION NOT NULL DEFAULT 340.0,
                substrate_smiles TEXT NOT NULL,
                reference_analog_smiles TEXT NOT NULL DEFAULT '',
                reaction_smiles TEXT NOT NULL DEFAULT '',
                reactor_temp_c DOUBLE PRECISION NOT NULL DEFAULT 37.0,
                reactor_ph DOUBLE PRECISION NOT NULL DEFAULT 7.4,
                salinity_nacl_m DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                ionic_cofactor TEXT NOT NULL DEFAULT '',
                sub_label TEXT NOT NULL DEFAULT 'Substrate (µM)',
                int_label TEXT NOT NULL DEFAULT 'Intermediate (µM)',
                prod_label TEXT NOT NULL DEFAULT 'Product Sink (µM)',
                kcat1 DOUBLE PRECISION NOT NULL DEFAULT 25.0,
                km1 DOUBLE PRECISION NOT NULL DEFAULT 380.0,
                kcat2 DOUBLE PRECISION NOT NULL DEFAULT 42.0,
                km2 DOUBLE PRECISION NOT NULL DEFAULT 30.0,
                ki DOUBLE PRECISION NOT NULL DEFAULT 20.0,
                boost DOUBLE PRECISION NOT NULL DEFAULT 8.5,
                f1 DOUBLE PRECISION NOT NULL DEFAULT 0.50,
                f2 DOUBLE PRECISION NOT NULL DEFAULT 0.30,
                f3 DOUBLE PRECISION NOT NULL DEFAULT 0.20,
                linker_name TEXT NOT NULL DEFAULT 'GGGGS ×3 Linker (28.0 Å Separation)',
                sink_name TEXT NOT NULL DEFAULT '',
                beacon_name TEXT NOT NULL DEFAULT '',
                hosts_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                linkers_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                feedstock_meta_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                modules_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                default_lens TEXT NOT NULL DEFAULT 'overview',
                recommended_lenses_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                default_3d_mode TEXT NOT NULL DEFAULT 'identity',
                preconfigured_widgets_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                preconfigured_overlays_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                dashboard_config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                display_order INTEGER NOT NULL DEFAULT 100,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bio_lens_catalog (
                lens_id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                short_label TEXT NOT NULL,
                classification TEXT NOT NULL,
                classification_label TEXT NOT NULL,
                classification_color TEXT NOT NULL DEFAULT '#38bdf8',
                pg_bio_layers INTEGER[] NOT NULL DEFAULT ARRAY[]::integer[],
                required_sql_funcs TEXT[] NOT NULL DEFAULT ARRAY[]::text[],
                applies_to_regimes TEXT[] NOT NULL DEFAULT ARRAY['*']::text[],
                default_mode TEXT NOT NULL DEFAULT 'identity',
                default_pills_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                default_overlays_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                wiki_anchor TEXT NOT NULL DEFAULT 'vector',
                is_inspector_valid BOOLEAN NOT NULL DEFAULT TRUE,
                sort_order INTEGER NOT NULL DEFAULT 100,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bio_discovery_widget_profiles (
                profile_key TEXT PRIMARY KEY,
                match_type TEXT NOT NULL DEFAULT 'pipeline',
                default_lens TEXT NOT NULL DEFAULT 'overview',
                default_mode TEXT NOT NULL DEFAULT 'identity',
                widgets_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                overlays_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                dashboard_panels_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                notes TEXT NOT NULL DEFAULT '',
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )

        # Upsert regime classes
        for cid, rc in DEFAULT_REGIME_CLASSES.items():
            cur.execute(
                """
                INSERT INTO bio_regime_classes (
                    class_id, badge, color, purpose, formula_latex, anchor_axis_title, weights_json, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, NOW())
                ON CONFLICT (class_id) DO NOTHING;
                """,
                (
                    cid, rc["badge"], rc["color"], rc["purpose"],
                    rc["formula_latex"], rc["anchor_axis_title"], json.dumps(rc["weights"]),
                ),
            )

        # Sync canonical lens catalog definitions (ensures invalid/legacy lenses like `catalog` are excluded)
        for lens in DEFAULT_LENS_CATALOG:
            cls = LENS_CLASSIFICATIONS[lens["classification"]]
            cur.execute(
                """
                INSERT INTO bio_lens_catalog (
                    lens_id, label, short_label, classification, classification_label,
                    classification_color, pg_bio_layers, required_sql_funcs, applies_to_regimes,
                    default_mode, default_pills_json, default_overlays_json,
                    wiki_anchor, is_inspector_valid, sort_order, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, TRUE, %s, NOW())
                ON CONFLICT (lens_id) DO UPDATE
                SET label = EXCLUDED.label,
                    short_label = EXCLUDED.short_label,
                    classification = EXCLUDED.classification,
                    classification_label = EXCLUDED.classification_label,
                    classification_color = EXCLUDED.classification_color,
                    pg_bio_layers = EXCLUDED.pg_bio_layers,
                    required_sql_funcs = EXCLUDED.required_sql_funcs,
                    applies_to_regimes = EXCLUDED.applies_to_regimes,
                    default_mode = EXCLUDED.default_mode,
                    default_pills_json = EXCLUDED.default_pills_json,
                    default_overlays_json = EXCLUDED.default_overlays_json,
                    wiki_anchor = EXCLUDED.wiki_anchor,
                    is_inspector_valid = TRUE,
                    sort_order = EXCLUDED.sort_order,
                    updated_at = NOW();
                """,
                (
                    lens["lens_id"], lens["label"], lens["short_label"],
                    lens["classification"], cls["label"], cls["color"],
                    lens["pg_bio_layers"], lens["required_sql_funcs"], lens["applies_to_regimes"],
                    lens["default_mode"], json.dumps(lens["default_pills"]),
                    json.dumps(lens["default_overlays"]), lens["wiki_anchor"], lens["sort_order"],
                ),
            )
        cur.execute("DELETE FROM bio_lens_catalog WHERE lens_id = 'catalog';")

        # Seed all 12 compiled pipelines into `bio_pipelines` & sync missing `bio_substrates` rows.
        # Uses ON CONFLICT DO NOTHING on user-configurable columns so saved UI/DB tweaks survive restarts.
        for row in COMPILED_PIPELINE_SEED:
            cur.execute(
                """
                INSERT INTO bio_pipelines (
                    pipeline_id, title, short_title, pipeline_kind, regime_class,
                    feedstock_name, feedstock_type, target_bond, bond_dissociation_kj_mol,
                    substrate_smiles, reference_analog_smiles, reaction_smiles,
                    reactor_temp_c, reactor_ph, salinity_nacl_m, ionic_cofactor,
                    sub_label, int_label, prod_label,
                    kcat1, km1, kcat2, km2, ki, boost, f1, f2, f3,
                    linker_name, sink_name, beacon_name,
                    hosts_json, linkers_json, feedstock_meta_json, modules_json,
                    default_lens, recommended_lenses_json, default_3d_mode,
                    preconfigured_widgets_json, preconfigured_overlays_json, dashboard_config_json,
                    is_active, display_order
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s,
                    %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb,
                    %s, %s::jsonb, %s,
                    %s::jsonb, %s::jsonb, %s::jsonb,
                    TRUE, %s
                )
                ON CONFLICT (pipeline_id) DO NOTHING;
                """,
                (
                    row["pipeline_id"], row["title"], row["short_title"], row["pipeline_kind"], row["regime_class"],
                    row["feedstock_name"], row["feedstock_type"], row["target_bond"], row["bond_dissociation_kj_mol"],
                    row["substrate_smiles"], row["reference_analog_smiles"], row["reaction_smiles"],
                    row["reactor_temp_c"], row["reactor_ph"], row["salinity_nacl_m"], row["ionic_cofactor"],
                    row["sub_label"], row["int_label"], row["prod_label"],
                    row["kcat1"], row["km1"], row["kcat2"], row["km2"], row["ki"], row["boost"],
                    row["f1"], row["f2"], row["f3"],
                    row["linker_name"], row["sink_name"], row["beacon_name"],
                    json.dumps(row["hosts"]), json.dumps(row["linkers"]),
                    json.dumps(row["feedstock_meta"]), json.dumps(row["modules"]),
                    row["default_lens"], json.dumps(row["recommended_lenses"]), row["default_3d_mode"],
                    json.dumps(row["preconfigured_widgets"]), json.dumps(row["preconfigured_overlays"]),
                    json.dumps(row["dashboard_config"]), row["display_order"],
                ),
            )
            # Ensure bio_substrates has every compiled scenario for RangeFinder reverse target fishing
            cur.execute("SELECT to_regclass('public.bio_substrates') IS NOT NULL;")
            if cur.fetchone()[0]:
                cur.execute(
                    """
                    INSERT INTO bio_substrates (
                        pipeline_id, feedstock_name, target_bond, bond_dissociation_kj_mol,
                        representative_smiles, reactor_temp_c, reactor_ph,
                        equilibrium_sink_product, optical_beacon_readout
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (pipeline_id) DO NOTHING;
                    """,
                    (
                        row["pipeline_id"], row["feedstock_name"], row["target_bond"],
                        row["bond_dissociation_kj_mol"],
                        row["reference_analog_smiles"] or row["substrate_smiles"],
                        row["reactor_temp_c"], row["reactor_ph"],
                        row["sink_name"], row["beacon_name"],
                    ),
                )

        # Ensure discovery-class widget profiles exist for automatic smart lens matching
        disc_profiles = [
            ("tpp_knockout", "discovery_type", "tpp", "tpp_knockout",
             ["tpp_microprotein_ko", "energetics_kinetics", "pslim_tether", "pgal_allostery", "chaperone_score"],
             ["ov_identity", "ov_plddt", "ov_biochem"],
             ["tpp_staple", "pslim_couplers"],
             "Thermal Proteome Profiling & Microprotein Knockout Thermal Clamp"),
            ("metallo_cofactor", "discovery_type", "metallo", "theozyme",
             ["metallo_cshm", "cgr_ood", "theozyme_compact", "enzref_flux", "pocketvina_multipocket"],
             ["ov_identity", "ov_enzref", "ov_gate_verdict"],
             ["metallo_coordination", "cgr_ood_gate"],
             "Metalloenzyme Coordination Polyhedra (CShM/BVS) & Reaction CGR OOD"),
            ("cryptic_allosteric", "discovery_type", "flex3di", "plddt",
             ["flex3di_cryptic", "pgal_allostery", "pocketvina_multipocket", "posebusters_gate", "chaperone_score"],
             ["ov_identity", "ov_plddt", "ov_flex_allostery"],
             ["cryptic_3di", "posebusters_docking"],
             "3Di Conformational Breathing & PGAL Distal-Orthosteric Conductance"),
            ("binder_counterscreen", "discovery_type", "binder", "chimera28",
             ["binder_msms", "ipsae_minipae", "benein_pgpt", "chaperone_score"],
             ["ov_identity", "ov_plddt", "ov_gate_verdict"],
             ["binder_counterscreen_panel", "msms_derep_panel"],
             "Multi-State Binder Counterscreen, TM/Scar Masks & Causal Perturbation"),
        ]
        for pk, mt, dl, dm, wj, oj, dp, nt in disc_profiles:
            cur.execute(
                """
                INSERT INTO bio_discovery_widget_profiles (
                    profile_key, match_type, default_lens, default_mode,
                    widgets_json, overlays_json, dashboard_panels_json, notes
                ) VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s)
                ON CONFLICT (profile_key) DO NOTHING;
                """,
                (pk, mt, dl, dm, json.dumps(wj), json.dumps(oj), json.dumps(dp), nt),
            )


def _guess_regime_for_puzzle(puzzle_id: str, regime_envelope: str = "") -> str:
    txt = f"{puzzle_id} {regime_envelope}".lower()
    if any(k in txt for k in ("kaist", "benein", "cancer", "chromatin", "myb", "hdac")):
        return "nuclear_chromatin_boolean_attractor"
    if any(k in txt for k in ("smorf", "hla", "mhc", "immuno", "peptide", "binder")):
        return "intracellular_peptide_presentation"
    if any(k in txt for k in ("brine", "soda-lake", "saltern", "halo", "acid", "uranium", "cyanide", "tailings")):
        return "haloalkaliphilic_brine_electrolyte"
    if any(k in txt for k in ("skin", "bagasse", "stover", "terpene", "habanero", "lipid", "nitrite")):
        return "amphipathic_lignocellulose_terpene"
    return "interfacial_hydrophobic_polymer"


def _row_to_pipeline_dict(r: tuple[Any, ...]) -> dict[str, Any]:
    (
        pid, title, short_title, pkind, regime_class,
        feedstock_name, feedstock_type, target_bond, bde,
        sub_sm, ref_sm, rxn_sm, temp_c, ph, salinity, cofactor,
        sub_lbl, int_lbl, prod_lbl, k1, km1, k2, km2, ki, boost, f1, f2, f3,
        linker_name, sink_name, beacon_name, hosts_j, linkers_j, meta_j, mods_j,
        def_lens, rec_lenses_j, def_mode, widgets_j, overlays_j, dash_j,
        is_active, display_order, weight, is_paused, is_hidden, graduated_count,
    ) = r
    eff_active = bool(is_active) and not bool(is_paused)
    return {
        "pipeline_id": pid,
        "title": title,
        "short_title": short_title or title,
        "pipeline_kind": pkind,
        "regime_class": regime_class,
        "feedstock_name": feedstock_name,
        "feedstock_type": feedstock_type,
        "target_bond": target_bond,
        "bond_dissociation_kj_mol": float(bde or 340.0),
        "smiles": sub_sm,
        "ref_smiles": ref_sm or sub_sm,
        "rxn_smiles": rxn_sm,
        "temp_c": float(temp_c),
        "ph": float(ph),
        "salinity_nacl_m": float(salinity or 0.0),
        "ionic_cofactor": cofactor or "",
        "sub_label": sub_lbl,
        "int_label": int_lbl,
        "prod_label": prod_lbl,
        "kcat1": float(k1),
        "km1": float(km1),
        "kcat2": float(k2),
        "km2": float(km2),
        "ki": float(ki),
        "boost": float(boost),
        "f1": float(f1),
        "f2": float(f2),
        "f3": float(f3),
        "linker_name": linker_name,
        "sink_name": sink_name,
        "beacon_name": beacon_name,
        "hosts": list(hosts_j or []),
        "linkers": list(linkers_j or []),
        "feedstock_meta": dict(meta_j or {}),
        "modules": dict(mods_j or {}),
        "default_lens": def_lens or "overview",
        "recommended_lenses": list(rec_lenses_j or []),
        "default_3d_mode": def_mode or "identity",
        "preconfigured_widgets": list(widgets_j or []),
        "preconfigured_overlays": list(overlays_j or []),
        "dashboard_config": dict(dash_j or {}),
        "is_active": eff_active,
        "is_paused": bool(is_paused),
        "is_hidden": bool(is_hidden),
        "weight": int(weight if weight is not None else 50),
        "graduated_count": int(graduated_count or 0),
        "display_order": int(display_order or 100),
    }


def get_all_pipelines(
    conn,
    *,
    include_hidden: bool = True,
    include_puzzles: bool = True,
    kind_filter: str | None = None,
) -> list[dict[str, Any]]:
    """Loads pipelines & scenario dashboards from PostgreSQL (bio_pipelines + policy state + puzzles)."""
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.swarm_pipeline_policies') IS NOT NULL;")
        has_pol = bool(cur.fetchone()[0])
        if has_pol:
            cur.execute(
                """
                SELECT
                    bp.pipeline_id, bp.title, bp.short_title, bp.pipeline_kind, bp.regime_class,
                    bp.feedstock_name, bp.feedstock_type, bp.target_bond, bp.bond_dissociation_kj_mol,
                    bp.substrate_smiles, bp.reference_analog_smiles, bp.reaction_smiles,
                    bp.reactor_temp_c, bp.reactor_ph, bp.salinity_nacl_m, bp.ionic_cofactor,
                    bp.sub_label, bp.int_label, bp.prod_label,
                    bp.kcat1, bp.km1, bp.kcat2, bp.km2, bp.ki, bp.boost, bp.f1, bp.f2, bp.f3,
                    bp.linker_name, bp.sink_name, bp.beacon_name,
                    bp.hosts_json, bp.linkers_json, bp.feedstock_meta_json, bp.modules_json,
                    bp.default_lens, bp.recommended_lenses_json, bp.default_3d_mode,
                    bp.preconfigured_widgets_json, bp.preconfigured_overlays_json, bp.dashboard_config_json,
                    bp.is_active, bp.display_order,
                    COALESCE(spp.weight, 50) AS weight,
                    COALESCE(spp.is_paused, NOT bp.is_active) AS is_paused,
                    COALESCE(spp.is_hidden, FALSE) AS is_hidden,
                    COALESCE(spp.graduated_count, 0) AS graduated_count
                FROM bio_pipelines bp
                LEFT JOIN swarm_pipeline_policies spp ON spp.pipeline_id = bp.pipeline_id
                ORDER BY bp.display_order ASC, bp.pipeline_id ASC;
                """
            )
        else:
            cur.execute(
                """
                SELECT
                    bp.pipeline_id, bp.title, bp.short_title, bp.pipeline_kind, bp.regime_class,
                    bp.feedstock_name, bp.feedstock_type, bp.target_bond, bp.bond_dissociation_kj_mol,
                    bp.substrate_smiles, bp.reference_analog_smiles, bp.reaction_smiles,
                    bp.reactor_temp_c, bp.reactor_ph, bp.salinity_nacl_m, bp.ionic_cofactor,
                    bp.sub_label, bp.int_label, bp.prod_label,
                    bp.kcat1, bp.km1, bp.kcat2, bp.km2, bp.ki, bp.boost, bp.f1, bp.f2, bp.f3,
                    bp.linker_name, bp.sink_name, bp.beacon_name,
                    bp.hosts_json, bp.linkers_json, bp.feedstock_meta_json, bp.modules_json,
                    bp.default_lens, bp.recommended_lenses_json, bp.default_3d_mode,
                    bp.preconfigured_widgets_json, bp.preconfigured_overlays_json, bp.dashboard_config_json,
                    bp.is_active, bp.display_order,
                    50 AS weight,
                    (NOT bp.is_active) AS is_paused,
                    FALSE AS is_hidden,
                    0 AS graduated_count
                FROM bio_pipelines bp
                ORDER BY bp.display_order ASC, bp.pipeline_id ASC;
                """
            )
        rows = [_row_to_pipeline_dict(r) for r in cur.fetchall()]
        seen_ids = {p["pipeline_id"] for p in rows}

        if include_puzzles:
            cur.execute("SELECT to_regclass('public.bio_pipeline_puzzles') IS NOT NULL;")
            if cur.fetchone()[0]:
                if has_pol:
                    cur.execute(
                        """
                        SELECT pz.puzzle_id, pz.title, pz.regime_envelope, pz.temp_c, pz.ph,
                               pz.substrate_smiles, pz.intermediate_smiles,
                               pz.sub_label, pz.int_label, pz.prod_label, pz.target_bond,
                               pz.linker_name, pz.sink_name, pz.beacon_name,
                               pz.kcat1, pz.km1, pz.kcat2, pz.km2, pz.ki, pz.boost,
                               pz.slots_filled, pz.slots_total, pz.status,
                               COALESCE(spp.weight, 60) AS weight,
                               COALESCE(spp.is_paused, FALSE) AS is_paused,
                               COALESCE(spp.is_hidden, FALSE) AS is_hidden,
                               COALESCE(spp.graduated_count, 0) AS graduated_count
                        FROM bio_pipeline_puzzles pz
                        LEFT JOIN swarm_pipeline_policies spp ON spp.pipeline_id = pz.puzzle_id
                        ORDER BY pz.slots_filled DESC, pz.puzzle_id ASC;
                        """
                    )
                else:
                    cur.execute(
                        """
                        SELECT pz.puzzle_id, pz.title, pz.regime_envelope, pz.temp_c, pz.ph,
                               pz.substrate_smiles, pz.intermediate_smiles,
                               pz.sub_label, pz.int_label, pz.prod_label, pz.target_bond,
                               pz.linker_name, pz.sink_name, pz.beacon_name,
                               pz.kcat1, pz.km1, pz.kcat2, pz.km2, pz.ki, pz.boost,
                               pz.slots_filled, pz.slots_total, pz.status,
                               60 AS weight, FALSE AS is_paused, FALSE AS is_hidden, 0 AS graduated_count
                        FROM bio_pipeline_puzzles pz
                        ORDER BY pz.slots_filled DESC, pz.puzzle_id ASC;
                        """
                    )
                for pr in cur.fetchall():
                    pid = pr[0]
                    if pid in seen_ids:
                        continue
                    regime_cls = _guess_regime_for_puzzle(pid, pr[2])
                    pkind = "compiled_4_of_4" if int(pr[20] or 0) >= int(pr[21] or 4) else "open_puzzle"
                    def_lens = "metallo" if "metal" in f"{pid} {pr[10]}".lower() or "uranium" in pid else (
                        "biochem" if regime_cls == "haloalkaliphilic_brine_electrolyte" else "rangefinder"
                    )
                    rows.append({
                        "pipeline_id": pid,
                        "title": pr[1],
                        "short_title": pr[1].split("->")[0].strip()[:48],
                        "pipeline_kind": pkind,
                        "regime_class": regime_cls,
                        "feedstock_name": pr[1],
                        "feedstock_type": pkind,
                        "target_bond": pr[10],
                        "bond_dissociation_kj_mol": 340.0,
                        "smiles": pr[5],
                        "ref_smiles": pr[6] or pr[5],
                        "rxn_smiles": f"{pr[5]}>O>{pr[6] or pr[5]}",
                        "temp_c": float(pr[3]),
                        "ph": float(pr[4]),
                        "salinity_nacl_m": 2.5 if regime_cls == "haloalkaliphilic_brine_electrolyte" else 0.15,
                        "ionic_cofactor": "",
                        "sub_label": pr[7],
                        "int_label": pr[8],
                        "prod_label": pr[9],
                        "kcat1": float(pr[14]),
                        "km1": float(pr[15]),
                        "kcat2": float(pr[16]),
                        "km2": float(pr[17]),
                        "ki": float(pr[18]),
                        "boost": float(pr[19]),
                        "f1": 0.50,
                        "f2": 0.30,
                        "f3": 0.20,
                        "linker_name": pr[11],
                        "sink_name": pr[12],
                        "beacon_name": pr[13],
                        "hosts": ["h_volcanii"] if regime_cls == "haloalkaliphilic_brine_electrolyte" else ["e_coli"],
                        "linkers": [pr[11]],
                        "feedstock_meta": {"puzzle_status": pr[22], "slots_filled": int(pr[20] or 0), "slots_total": int(pr[21] or 4)},
                        "modules": {},
                        "default_lens": def_lens,
                        "recommended_lenses": [def_lens, "rangefinder", "pocketvina", "enzref", "tpp"],
                        "default_3d_mode": "identity",
                        "preconfigured_widgets": ["rangefinder_pocket", "pocketvina_multipocket", "enzref_flux", "energetics_kinetics", "tpp_microprotein_ko"],
                        "preconfigured_overlays": ["ov_identity", "ov_plddt", "ov_rangefinder"],
                        "dashboard_config": {
                            "badge": f"Scenario ({pr[20]}/{pr[21]} Slots · {pr[22]})",
                            "widget_panels": ["puzzle_slots_progress", "rangefinder_matrix", "enzref_backpressure"],
                        },
                        "is_active": not bool(pr[24]),
                        "is_paused": bool(pr[24]),
                        "is_hidden": bool(pr[25]),
                        "weight": int(pr[23] or 60),
                        "graduated_count": int(pr[26] or 0),
                        "display_order": 500,
                    })

    if not include_hidden:
        rows = [p for p in rows if not p.get("is_hidden")]
    if kind_filter:
        rows = [p for p in rows if p.get("pipeline_kind") == kind_filter]
    return rows


def get_pipeline_preset_map(conn=None, *, include_puzzles: bool = True) -> dict[str, dict[str, Any]]:
    """Returns `{pipeline_id: preset_dict}` from DB, falling back safely to in-memory seed if offline."""
    if conn is not None:
        rows = get_all_pipelines(conn, include_hidden=True, include_puzzles=include_puzzles)
        if rows:
            return {r["pipeline_id"]: r for r in rows}
    return {r["pipeline_id"]: dict(r) for r in COMPILED_PIPELINE_SEED}


def get_compiled_pipeline_defaults_list(conn=None) -> list[tuple[str, str, int]]:
    """DB-backed replacement for hardcoded `COMPILED_PIPELINE_DEFAULTS` returning seed default weights (> 0)."""
    if conn is not None:
        rows = get_all_pipelines(conn, include_hidden=True, include_puzzles=False)
        compiled = [r for r in rows if r["pipeline_kind"] in ("compiled_4_of_4", "custom")]
        if compiled:
            out: list[tuple[str, str, int]] = []
            for r in compiled:
                pid = r["pipeline_id"]
                seed_w = int((COMPILED_SEED_BY_ID.get(pid) or {}).get("default_weight") or 60)
                live_w = int(r.get("weight") or 0)
                out.append((pid, r["short_title"] or r["title"], seed_w if seed_w > 0 else max(live_w, 60)))
            return out
    return [(r["pipeline_id"], r["short_title"], int(r["default_weight"])) for r in COMPILED_PIPELINE_SEED]


def get_regime_classes_map(conn=None) -> dict[str, dict[str, Any]]:
    """Loads Pareto & Anchor regime classes from `bio_regime_classes` in PostgreSQL."""
    if conn is not None:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT class_id, badge, color, purpose, formula_latex, anchor_axis_title, weights_json FROM bio_regime_classes;"
                )
                out: dict[str, dict[str, Any]] = {}
                for cid, badge, color, purpose, formula, axis_t, w_json in cur.fetchall():
                    out[cid] = {
                        "class_id": cid,
                        "badge": badge,
                        "color": color,
                        "purpose": purpose,
                        "formula_latex": formula,
                        "anchor_axis_title": axis_t,
                        "weights": dict(w_json or {}),
                    }
                if out:
                    return out
        except Exception:
            pass
    return {k: dict(v) for k, v in DEFAULT_REGIME_CLASSES.items()}


def update_pipeline_settings(conn, pipeline_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    """Persists kinetic, reactor, SMILES, lens, widget & dashboard settings into PostgreSQL."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM bio_pipelines WHERE pipeline_id = %s;", (pipeline_id,))
        exists = cur.fetchone() is not None
        if not exists:
            # Promote open puzzle or seed into bio_pipelines so settings/widgets persist cleanly
            cur.execute("SELECT to_regclass('public.bio_pipeline_puzzles') IS NOT NULL;")
            has_pz = cur.fetchone()[0]
            pz_data = None
            if has_pz:
                cur.execute(
                    """
                    SELECT title, regime_envelope, temp_c, ph, substrate_smiles, intermediate_smiles,
                           sub_label, int_label, prod_label, target_bond, linker_name, sink_name,
                           beacon_name, kcat1, km1, kcat2, km2, ki, boost
                    FROM bio_pipeline_puzzles WHERE puzzle_id = %s;
                    """,
                    (pipeline_id,),
                )
                pz_data = cur.fetchone()
            if not pz_data:
                return None
            rc = _guess_regime_for_puzzle(pipeline_id, pz_data[1])
            cur.execute(
                """
                INSERT INTO bio_pipelines (
                    pipeline_id, title, short_title, pipeline_kind, regime_class,
                    feedstock_name, target_bond, substrate_smiles, reference_analog_smiles,
                    reaction_smiles, reactor_temp_c, reactor_ph, sub_label, int_label, prod_label,
                    kcat1, km1, kcat2, km2, ki, boost, linker_name, sink_name, beacon_name
                ) VALUES (%s, %s, %s, 'open_puzzle', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (pipeline_id) DO NOTHING;
                """,
                (
                    pipeline_id, pz_data[0], pz_data[0][:48], rc, pz_data[0], pz_data[9],
                    pz_data[4], pz_data[5], f"{pz_data[4]}>O>{pz_data[5] or pz_data[4]}",
                    pz_data[2], pz_data[3], pz_data[6], pz_data[7], pz_data[8],
                    pz_data[13], pz_data[14], pz_data[15], pz_data[16], pz_data[17], pz_data[18],
                    pz_data[10], pz_data[11], pz_data[12],
                ),
            )

        scalar_cols = {
            "title": ("title", str),
            "short_title": ("short_title", str),
            "regime_class": ("regime_class", str),
            "feedstock_name": ("feedstock_name", str),
            "target_bond": ("target_bond", str),
            "temp_c": ("reactor_temp_c", float),
            "reactor_temp_c": ("reactor_temp_c", float),
            "ph": ("reactor_ph", float),
            "reactor_ph": ("reactor_ph", float),
            "salinity_nacl_m": ("salinity_nacl_m", float),
            "ionic_cofactor": ("ionic_cofactor", str),
            "smiles": ("substrate_smiles", str),
            "substrate_smiles": ("substrate_smiles", str),
            "ref_smiles": ("reference_analog_smiles", str),
            "reference_analog_smiles": ("reference_analog_smiles", str),
            "rxn_smiles": ("reaction_smiles", str),
            "reaction_smiles": ("reaction_smiles", str),
            "sub_label": ("sub_label", str),
            "int_label": ("int_label", str),
            "prod_label": ("prod_label", str),
            "kcat1": ("kcat1", float),
            "km1": ("km1", float),
            "kcat2": ("kcat2", float),
            "km2": ("km2", float),
            "ki": ("ki", float),
            "boost": ("boost", float),
            "f1": ("f1", float),
            "f2": ("f2", float),
            "f3": ("f3", float),
            "linker_name": ("linker_name", str),
            "sink_name": ("sink_name", str),
            "beacon_name": ("beacon_name", str),
            "default_lens": ("default_lens", str),
            "default_3d_mode": ("default_3d_mode", str),
            "is_active": ("is_active", bool),
            "display_order": ("display_order", int),
        }
        json_cols = {
            "hosts": "hosts_json",
            "linkers": "linkers_json",
            "feedstock_meta": "feedstock_meta_json",
            "modules": "modules_json",
            "recommended_lenses": "recommended_lenses_json",
            "preconfigured_widgets": "preconfigured_widgets_json",
            "preconfigured_overlays": "preconfigured_overlays_json",
            "dashboard_config": "dashboard_config_json",
        }

        sets: list[str] = ["updated_at = NOW()"]
        vals: list[Any] = []
        for k, (col, caster) in scalar_cols.items():
            if k in patch and patch[k] is not None:
                if k == "default_lens":
                    v = str(patch[k]).strip()
                    if v == "catalog" or not v:
                        continue
                vals.append(caster(patch[k]))
                sets.append(f"{col} = %s")
        for k, col in json_cols.items():
            if k in patch and patch[k] is not None:
                vals.append(json.dumps(patch[k]))
                sets.append(f"{col} = %s::jsonb")

        vals.append(pipeline_id)
        cur.execute(f"UPDATE bio_pipelines SET {', '.join(sets)} WHERE pipeline_id = %s;", tuple(vals))

        # Keep bio_substrates & swarm_pipeline_policies aligned
        cur.execute(
            """
            SELECT title, short_title, feedstock_name, target_bond, bond_dissociation_kj_mol,
                   COALESCE(NULLIF(reference_analog_smiles, ''), substrate_smiles),
                   reactor_temp_c, reactor_ph, sink_name, beacon_name, is_active
            FROM bio_pipelines WHERE pipeline_id = %s;
            """,
            (pipeline_id,),
        )
        bp = cur.fetchone()
        if bp:
            cur.execute(
                """
                INSERT INTO bio_substrates (
                    pipeline_id, feedstock_name, target_bond, bond_dissociation_kj_mol,
                    representative_smiles, reactor_temp_c, reactor_ph,
                    equilibrium_sink_product, optical_beacon_readout
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (pipeline_id) DO UPDATE
                SET feedstock_name = EXCLUDED.feedstock_name,
                    target_bond = EXCLUDED.target_bond,
                    representative_smiles = EXCLUDED.representative_smiles,
                    reactor_temp_c = EXCLUDED.reactor_temp_c,
                    reactor_ph = EXCLUDED.reactor_ph,
                    equilibrium_sink_product = EXCLUDED.equilibrium_sink_product,
                    optical_beacon_readout = EXCLUDED.optical_beacon_readout;
                """,
                (pipeline_id, bp[2] or bp[0], bp[3], bp[4], bp[5], bp[6], bp[7], bp[8], bp[9]),
            )
            pol_sets = ["title = %s", "is_paused = %s", "updated_at = NOW()"]
            pol_vals: list[Any] = [bp[1] or bp[0], not bool(bp[10])]
            if "is_hidden" in patch and patch["is_hidden"] is not None:
                pol_sets.append("is_hidden = %s")
                pol_vals.append(bool(patch["is_hidden"]))
            if "weight" in patch and patch["weight"] is not None:
                pol_sets.append("weight = %s")
                pol_vals.append(max(0, min(100, int(patch["weight"]))))
            pol_vals.append(pipeline_id)
            cur.execute(
                f"UPDATE swarm_pipeline_policies SET {', '.join(pol_sets)} WHERE pipeline_id = %s;",
                tuple(pol_vals),
            )

    all_p = get_pipeline_preset_map(conn)
    return all_p.get(pipeline_id)


def set_pipeline_run_state(
    conn,
    pipeline_id: str,
    *,
    is_active: bool | None = None,
    is_hidden: bool | None = None,
    weight: int | None = None,
) -> dict[str, Any] | None:
    """Starts/stops/pauses/hides a pipeline directly in PostgreSQL (`bio_pipelines` + `swarm_pipeline_policies`)."""
    patch: dict[str, Any] = {}
    if is_active is not None:
        patch["is_active"] = bool(is_active)
    if is_hidden is not None:
        patch["is_hidden"] = bool(is_hidden)
    if weight is not None:
        patch["weight"] = int(weight)
    return update_pipeline_settings(conn, pipeline_id, patch)


def create_or_clone_pipeline(conn, payload: dict[str, Any]) -> dict[str, Any]:
    """Creates a new database-backed custom scenario pipeline cleanly without any YAML files."""
    pid = str(payload.get("pipeline_id") or "").strip().lower().replace(" ", "-")
    if not pid or any(c for c in pid if not (c.isalnum() or c in "-_")):
        raise ValueError("Invalid pipeline_id; use lowercase letters, digits, hyphens, or underscores.")
    clone_from = str(payload.get("clone_from") or "ptfe-to-bioceramic").strip()
    presets = get_pipeline_preset_map(conn)
    base = dict(presets.get(clone_from) or COMPILED_PIPELINE_SEED[0])

    title = str(payload.get("title") or base["title"]).strip()
    short_title = str(payload.get("short_title") or title[:48]).strip()
    regime_class = str(payload.get("regime_class") or base.get("regime_class") or "interfacial_hydrophobic_polymer")
    def_lens = str(payload.get("default_lens") or base.get("default_lens") or "overview")
    if def_lens == "catalog":
        def_lens = "overview"

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO bio_pipelines (
                pipeline_id, title, short_title, pipeline_kind, regime_class,
                feedstock_name, feedstock_type, target_bond, bond_dissociation_kj_mol,
                substrate_smiles, reference_analog_smiles, reaction_smiles,
                reactor_temp_c, reactor_ph, salinity_nacl_m, ionic_cofactor,
                sub_label, int_label, prod_label,
                kcat1, km1, kcat2, km2, ki, boost, f1, f2, f3,
                linker_name, sink_name, beacon_name,
                hosts_json, linkers_json, feedstock_meta_json, modules_json,
                default_lens, recommended_lenses_json, default_3d_mode,
                preconfigured_widgets_json, preconfigured_overlays_json, dashboard_config_json,
                is_active, display_order
            ) VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s,
                %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb,
                %s, %s::jsonb, %s,
                %s::jsonb, %s::jsonb, %s::jsonb,
                %s, %s
            )
            ON CONFLICT (pipeline_id) DO UPDATE
            SET title = EXCLUDED.title,
                short_title = EXCLUDED.short_title,
                regime_class = EXCLUDED.regime_class,
                reactor_temp_c = EXCLUDED.reactor_temp_c,
                reactor_ph = EXCLUDED.reactor_ph,
                substrate_smiles = EXCLUDED.substrate_smiles,
                reaction_smiles = EXCLUDED.reaction_smiles,
                default_lens = EXCLUDED.default_lens,
                preconfigured_widgets_json = EXCLUDED.preconfigured_widgets_json,
                dashboard_config_json = EXCLUDED.dashboard_config_json,
                updated_at = NOW();
            """,
            (
                pid, title, short_title, str(payload.get("pipeline_kind") or "custom"), regime_class,
                str(payload.get("feedstock_name") or title), str(payload.get("feedstock_type") or "custom"),
                str(payload.get("target_bond") or base["target_bond"]), float(payload.get("bond_dissociation_kj_mol") or 340.0),
                str(payload.get("smiles") or base["smiles"]), str(payload.get("ref_smiles") or base["ref_smiles"]),
                str(payload.get("rxn_smiles") or base["rxn_smiles"]),
                float(payload.get("temp_c") if payload.get("temp_c") is not None else base["temp_c"]),
                float(payload.get("ph") if payload.get("ph") is not None else base["ph"]),
                float(payload.get("salinity_nacl_m") or base.get("salinity_nacl_m") or 0.15),
                str(payload.get("ionic_cofactor") or base.get("ionic_cofactor") or ""),
                str(payload.get("sub_label") or base["sub_label"]),
                str(payload.get("int_label") or base["int_label"]),
                str(payload.get("prod_label") or base["prod_label"]),
                float(payload.get("kcat1") or base["kcat1"]), float(payload.get("km1") or base["km1"]),
                float(payload.get("kcat2") or base["kcat2"]), float(payload.get("km2") or base["km2"]),
                float(payload.get("ki") or base["ki"]), float(payload.get("boost") or base["boost"]),
                float(payload.get("f1") or base["f1"]), float(payload.get("f2") or base["f2"]),
                float(payload.get("f3") or base["f3"]),
                str(payload.get("linker_name") or base["linker_name"]),
                str(payload.get("sink_name") or base["sink_name"]),
                str(payload.get("beacon_name") or base["beacon_name"]),
                json.dumps(payload.get("hosts") or base.get("hosts") or ["e_coli"]),
                json.dumps(payload.get("linkers") or base.get("linkers") or ["GGGGSGGGGSGGGGS"]),
                json.dumps(payload.get("feedstock_meta") or {}),
                json.dumps(payload.get("modules") or {}),
                def_lens,
                json.dumps(payload.get("recommended_lenses") or [def_lens, "overview", "enzref", "pocketvina"]),
                str(payload.get("default_3d_mode") or base.get("default_3d_mode") or "identity"),
                json.dumps(payload.get("preconfigured_widgets") or base.get("preconfigured_widgets") or []),
                json.dumps(payload.get("preconfigured_overlays") or base.get("preconfigured_overlays") or []),
                json.dumps(payload.get("dashboard_config") or base.get("dashboard_config") or {"badge": short_title, "widget_panels": ["enzref_backpressure", "rangefinder_matrix"]}),
                bool(payload.get("is_active", True)),
                int(payload.get("display_order") or 200),
            ),
        )
        cur.execute(
            """
            INSERT INTO swarm_pipeline_policies (pipeline_id, title, pipeline_kind, weight, is_paused, is_hidden, updated_at)
            VALUES (%s, %s, %s, %s, %s, FALSE, NOW())
            ON CONFLICT (pipeline_id) DO UPDATE
            SET title = EXCLUDED.title, is_paused = EXCLUDED.is_paused, updated_at = NOW();
            """,
            (pid, short_title, str(payload.get("pipeline_kind") or "custom"), int(payload.get("weight") or 50), not bool(payload.get("is_active", True))),
        )
    return get_pipeline_preset_map(conn)[pid]


def validate_and_list_lenses(conn=None) -> list[dict[str, Any]]:
    """
    Validates lenses against live PostgreSQL `pg_proc` functions & classification rules.
    Guarantees invalid / doc-only entries like `catalog` never appear in inspector lens comboboxes.
    """
    live_funcs: set[str] | None = None
    lens_rows: list[dict[str, Any]] = []

    if conn is not None:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT p.proname
                    FROM pg_proc p
                    JOIN pg_namespace n ON n.oid = p.pronamespace
                    WHERE n.nspname = 'public';
                    """
                )
                live_funcs = {r[0] for r in cur.fetchall()}

                cur.execute("SELECT to_regclass('public.bio_lens_catalog') IS NOT NULL;")
                if cur.fetchone()[0]:
                    cur.execute(
                        """
                        SELECT lens_id, label, short_label, classification, classification_label,
                               classification_color, pg_bio_layers, required_sql_funcs, applies_to_regimes,
                               default_mode, default_pills_json, default_overlays_json, wiki_anchor,
                               is_inspector_valid, sort_order
                        FROM bio_lens_catalog
                        WHERE is_inspector_valid = TRUE AND lens_id <> 'catalog'
                        ORDER BY sort_order ASC, lens_id ASC;
                        """
                    )
                    for r in cur.fetchall():
                        lens_rows.append({
                            "lens_id": r[0],
                            "label": r[1],
                            "short_label": r[2],
                            "classification": r[3],
                            "classification_label": r[4],
                            "classification_color": r[5],
                            "pg_bio_layers": list(r[6] or []),
                            "required_sql_funcs": list(r[7] or []),
                            "applies_to_regimes": list(r[8] or ["*"]),
                            "default_mode": r[9],
                            "default_pills": list(r[10] or []),
                            "default_overlays": list(r[11] or []),
                            "wiki_anchor": r[12],
                            "sort_order": int(r[14] or 100),
                        })
        except Exception:
            lens_rows = []

    if not lens_rows:
        for lens in DEFAULT_LENS_CATALOG:
            cls = LENS_CLASSIFICATIONS[lens["classification"]]
            lens_rows.append({
                **lens,
                "classification_label": cls["label"],
                "classification_color": cls["color"],
            })

    validated: list[dict[str, Any]] = []
    for lens in lens_rows:
        if lens["lens_id"] == "catalog":
            continue
        req = lens.get("required_sql_funcs") or []
        if live_funcs is not None:
            missing = [fn for fn in req if fn not in live_funcs]
            is_valid = len(missing) == 0
        else:
            missing = []
            is_valid = True
        if is_valid:
            validated.append({
                **lens,
                "validated": True,
                "missing_sql_funcs": missing,
            })
    return validated


def recommend_lenses_for_context(
    conn,
    *,
    pipeline_id: str | None = None,
    pair_metrics: dict[str, Any] | None = None,
    id1: str | None = None,
    id2: str | None = None,
) -> dict[str, Any]:
    """
    Computes pipeline-aware + discovery-aware lens classifications, rankings, and pre-configured widgets.
    Guarantees returned lenses are SQL-validated and backed by applicable scenario or pair telemetry.
    """
    lenses = validate_and_list_lenses(conn)
    presets = get_pipeline_preset_map(conn) if conn is not None else {r["pipeline_id"]: r for r in COMPILED_PIPELINE_SEED}
    pipe = presets.get(pipeline_id) if pipeline_id else None

    if not pipe and id1 and id2 and conn is not None:
        # Infer scenario from atlas/TPP/hypothesis records if caller didn't pass explicit pipeline_id
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT pipeline_family
                    FROM bio_domain_atlas
                    WHERE uniprot_id IN (%s, %s) AND pipeline_family <> 'all-pipelines'
                    LIMIT 1;
                    """,
                    (id1, id2),
                )
                hit = cur.fetchone()
                if hit and hit[0] in presets:
                    pipe = presets[hit[0]]
                    pipeline_id = hit[0]
        except Exception:
            pass

    pm = pair_metrics or {}
    adv = pm.get("advanced_layers") or {}
    sql_ext = pm.get("sql_extensions") or {}
    pv = pm.get("pocketvina") or {}
    rf = pm.get("rangefinder") or {}
    align = pm.get("alignment") or {}
    m1 = pm.get("meta1") or {}
    m2 = pm.get("meta2") or {}

    has_tpp = bool(sql_ext.get("tpp_knockout")) or min(int(m1.get("len") or 999), int(m2.get("len") or 999)) <= 125
    has_pv = bool(pv and pv.get("pockets_2"))
    has_rf = bool(rf and (rf.get("substrate_props_matched") or 0) > 0)
    has_enzref = bool((adv.get("enzref") or {}).get("forward_flux_score") is not None)
    has_pslim = bool((adv.get("pslim") or {}).get("dual_tether_score") is not None)
    has_ipsae = bool((adv.get("cofolding") or {}).get("ipsae_max") is not None)
    has_flex3di = bool((adv.get("flex3di") or {}).get("cryptic_pockets"))
    has_metallo = bool((adv.get("metallo") or {}).get("coord_number", 0) > 0 or (adv.get("cgr_ood") or {}).get("query_mahalanobis_d2") is not None)
    has_pgal = bool((adv.get("pgal") or {}).get("pathways"))
    has_benein = bool(adv.get("benein") or adv.get("pgpt"))
    has_binder = bool((adv.get("binder") or {}).get("triage_verdict") or (adv.get("efo_hygiene") or {}).get("entries"))
    has_msms = bool((adv.get("msms") or {}).get("predicted_peak_count") is not None or sql_ext.get("ms_fragments"))

    regime_id = (pipe or {}).get("regime_class")
    pipe_recs = set((pipe or {}).get("recommended_lenses") or [])
    pipe_def_lens = (pipe or {}).get("default_lens")

    has_pair = bool(pm)
    data_presence = {
        "overview": True,
        "vector": (not has_pair) or bool(align.get("vec_dist") or pm.get("meta1")),
        "sequence": (not has_pair) or bool(align.get("sw_score") or m1.get("seq")),
        "structure": (not has_pair) or bool(align.get("core_rmsd") or pm.get("pdb1")),
        "chaperone": (not has_pair) or bool(pm.get("chaperone")),
        "biochem": (not has_pair) or bool(m1.get("pi") is not None and m2.get("pi") is not None),
        "spatial": (not has_pair) or bool(has_rf or has_flex3di),
        "cheminfo": (not has_pair) or bool(pm.get("substrate_cheminfo")),
        "rangefinder": (not has_pair) or has_rf or bool(rf),
        "pocketvina": (not has_pair) or has_pv,
        "enzref": (not has_pair) or has_enzref or has_pslim,
        "cofolding": (not has_pair) or has_ipsae,
        "flex3di": (not has_pair) or has_flex3di,
        "metallo": (not has_pair) or has_metallo,
        "energetics": (not has_pair) or has_pgal or bool(sql_ext.get("cascade_ok")),
        "tpp": (not has_pair) or has_tpp,
        "synbio": (not has_pair) or bool(sql_ext.get("synbio_cai_1") or m1.get("seq")),
        "proteomics": (not has_pair) or has_msms,
        "benein": (not has_pair) or has_benein or regime_id in ("nuclear_chromatin_boolean_attractor", "intracellular_peptide_presentation"),
        "binder": (not has_pair) or has_binder or regime_id in ("intracellular_peptide_presentation", "nuclear_chromatin_boolean_attractor"),
        "all_layers": True,
    }

    scored: list[dict[str, Any]] = []
    for lens in lenses:
        lid = lens["lens_id"]
        applies = lens.get("applies_to_regimes") or ["*"]
        regime_fit = ("*" in applies) or (not regime_id) or (regime_id in applies)
        backed = bool(data_presence.get(lid, True))

        score = 40
        reasons: list[str] = []
        if pipe_def_lens == lid:
            score += 55
            reasons.append(f"Primary scenario lens for {pipeline_id}")
        elif lid in pipe_recs:
            score += 35
            reasons.append(f"Scenario-matched optic for {pipeline_id}")

        if regime_id and regime_id in applies and "*" not in applies:
            score += 20
            reasons.append(f"Regime class fit")

        # Pair telemetry boosts
        if lid == "tpp" and sql_ext.get("tpp_knockout"):
            score += 45
            reasons.append("Pair has live TPP knockout thermal-shift cascade")
        if lid == "enzref" and (adv.get("pslim") or {}).get("junction_sanity_pass"):
            score += 30
            reasons.append("Dual-SLiM pSLiM tether detected")
        if lid == "metallo" and (adv.get("metallo") or {}).get("passes_metallo_gate"):
            score += 35
            reasons.append("Metalloenzyme CShM/BVS gate active")
        if lid == "benein" and (adv.get("benein") or {}).get("normal_basin_pct"):
            score += 40
            reasons.append("BENEIN 64-way attractor basin computed")
        if lid == "flex3di" and (adv.get("flex3di") or {}).get("has_cryptic"):
            score += 25
            reasons.append("Cryptic breathing pocket detected via 3Di FlexProfile")
        if lid == "binder" and (adv.get("binder") or {}).get("hotspot_cb_contacts", 0) > 0:
            score += 30
            reasons.append("8.5 Å Cβ hotspot contact gate active")
        if lid == "pocketvina" and (pv.get("best_vina_kcal_mol") or 0) <= -6.0:
            score += 22
            reasons.append("PoseBusters-audited multi-pocket docking available")

        if lid == "overview":
            score = max(score, 85)
        elif lid == "all_layers":
            score = 10

        status = "recommended" if score >= 75 and backed else (
            "applicable" if backed and regime_fit else ("applicable_general" if backed else "unavailable_for_pair")
        )
        scored.append({
            "lens_id": lid,
            "label": lens["label"],
            "short_label": lens["short_label"],
            "classification": lens["classification"],
            "classification_label": lens["classification_label"],
            "classification_color": lens["classification_color"],
            "pg_bio_layers": lens["pg_bio_layers"],
            "default_mode": lens["default_mode"],
            "default_pills": lens["default_pills"],
            "default_overlays": lens["default_overlays"],
            "wiki_anchor": lens["wiki_anchor"],
            "status": status,
            "data_backed": backed,
            "score": score,
            "reason": "; ".join(reasons) if reasons else (
                "Validated pg_bio computation lens" if backed else "No pair data for this specialized optic"
            ),
        })

    # Determine smartest default lens + preconfigured widgets for this scenario/pair context
    if pipe_def_lens and data_presence.get(pipe_def_lens, True):
        best_lens = pipe_def_lens
    else:
        non_meta = [s for s in scored if s["lens_id"] not in ("overview", "all_layers") and s["data_backed"]]
        non_meta.sort(key=lambda x: x["score"], reverse=True)
        best_lens = non_meta[0]["lens_id"] if (non_meta and non_meta[0]["score"] >= 80) else "overview"

    # Merge scenario preconfigured widgets + discovery signals + lens pills without duplicates
    pre_widgets: list[str] = []
    if pipe and pipe.get("preconfigured_widgets"):
        pre_widgets.extend(pipe["preconfigured_widgets"])
    lens_by_id = {x["lens_id"]: x for x in scored}
    for p in (lens_by_id.get(best_lens) or {}).get("default_pills", []):
        if p not in pre_widgets:
            pre_widgets.append(p)
    if has_tpp and "tpp_microprotein_ko" not in pre_widgets:
        pre_widgets.append("tpp_microprotein_ko")
    if has_metallo and "metallo_cshm" not in pre_widgets:
        pre_widgets.append("metallo_cshm")
    if has_pslim and "pslim_tether" not in pre_widgets:
        pre_widgets.append("pslim_tether")

    pre_overlays = list((pipe or {}).get("preconfigured_overlays") or (lens_by_id.get(best_lens) or {}).get("default_overlays") or ["ov_identity", "ov_plddt", "ov_size", "ov_rangefinder"])

    return {
        "pipeline_id": pipeline_id,
        "pipeline_title": (pipe or {}).get("short_title") or (pipe or {}).get("title"),
        "regime_class": regime_id,
        "default_lens": best_lens,
        "default_mode": (pipe or {}).get("default_3d_mode") or (lens_by_id.get(best_lens) or {}).get("default_mode") or "identity",
        "preconfigured_widgets": pre_widgets[:12],
        "preconfigured_overlays": pre_overlays[:8],
        "dashboard_config": (pipe or {}).get("dashboard_config") or {},
        "classifications": list(LENS_CLASSIFICATIONS.values()),
        "lenses": scored,
    }


def get_scenario_dashboard_payload(conn, pipeline_id: str) -> dict[str, Any]:
    """Builds pre-configured scenario dashboard widgets directly from PostgreSQL tables & pg_bio views."""
    presets = get_pipeline_preset_map(conn)
    pipe = presets.get(pipeline_id) or presets.get("ptfe-to-bioceramic") or dict(COMPILED_PIPELINE_SEED[0])
    pid = pipe["pipeline_id"]
    dash_cfg = dict(pipe.get("dashboard_config") or {})
    panels = list(dash_cfg.get("widget_panels") or ["enzref_backpressure", "rangefinder_matrix"])
    widgets: list[dict[str, Any]] = []

    with conn.cursor() as cur:
        # 1. Core Pipeline Scenario Overview & Host / Linker Matrix Widget (always useful)
        cur.execute(
            """
            SELECT COUNT(*),
                   COUNT(*) FILTER (WHERE module_role = 'M1_Anchor'),
                   COUNT(*) FILTER (WHERE module_role = 'M2_Scissor'),
                   COUNT(*) FILTER (WHERE module_role = 'M3_Sink'),
                   COUNT(*) FILTER (WHERE module_role = 'M4_Beacon')
            FROM bio_domain_atlas WHERE pipeline_family = %s;
            """,
            (pid,),
        )
        tot_d, m1_c, m2_c, m3_c, m4_c = cur.fetchone()
        widgets.append({
            "widget_id": "scenario_architecture",
            "title": "Scenario Architecture & Live Cohort",
            "lens": pipe.get("default_lens", "overview"),
            "badge": dash_cfg.get("badge") or pipe["short_title"],
            "kind": "kpi_grid",
            "items": [
                {"label": "Reactor Window", "value": f"{pipe['temp_c']:.1f}°C · pH {pipe['ph']:.1f} · {pipe.get('ionic_cofactor') or 'Std'}"},
                {"label": "Target Bond BDE", "value": pipe["target_bond"]},
                {"label": "Atlas Cohort", "value": f"{int(tot_d)} domains (M1:{m1_c} M2:{m2_c} M3:{m3_c} M4:{m4_c})"},
                {"label": "Chassi Hosts", "value": ", ".join(pipe.get("hosts") or []) or "All chassis"},
                {"label": "Default Optic", "value": pipe.get("default_lens", "overview")},
                {"label": "Featured Hit", "value": dash_cfg.get("featured_discovery") or pipe["sink_name"]},
            ],
        })

        # 2. Layer 22 BENEIN 64-Way Attractor + Layer 26 Causal Audit Widget (KAIST / Nuclear / Immuno)
        if "benein_attractor_scan" in panels or pid == "kaist-colorectal-cancer-reversion":
            try:
                cur.execute(
                    """
                    SELECT combo_rank, knockdown_genes, normal_basin_pct, cancer_escape_pct,
                           reversion_score, synergy_over_subsets, steps_to_converge,
                           reversion_verdict, hdac2_enzref_flux, myb_kix_slim_motif
                    FROM bio_benein_reversion_runs
                    ORDER BY combo_rank ASC
                    LIMIT 5;
                    """
                )
                rows = cur.fetchall()
                if rows:
                    widgets.append({
                        "widget_id": "benein_attractor_scan",
                        "title": "Layer 22 BENEIN 64-Way Boolean Attractor Scan",
                        "lens": "benein",
                        "badge": "100.0% Normal Enterocyte Basin",
                        "kind": "table",
                        "columns": ["Rank", "Knockdown Combo", "Normal Basin", "Synergy", "HDAC2 EnzRef", "Verdict"],
                        "rows": [
                            [
                                f"#{r[0]}",
                                f"{r[1]} ({r[9]})",
                                f"{float(r[2]):.2f}%",
                                f"{float(r[5]):+.4f}",
                                f"{float(r[8]):.3f}",
                                r[7],
                            ]
                            for r in rows
                        ],
                    })
            except Exception:
                pass

        # 3. Layer 20 pSLiM Dual-Tether & Linker Sanity Widget
        if "pslim_couplers" in panels or pid in ("kaist-colorectal-cancer-reversion", "habanero-spicy-fuel", "soda-lake-acetyl-chitin-upcycling"):
            try:
                cur.execute(
                    """
                    SELECT microprotein_id, coupled_module_pair, subseq_a, subseq_b,
                           linker_len, ROUND(dual_tether_score::numeric, 3), recommended_operon_mode,
                           ROUND(c_over_cstar::numeric, 2)
                    FROM swarm_pslim_metabolon_couplers
                    ORDER BY dual_tether_score DESC
                    LIMIT 4;
                    """
                )
                rows = cur.fetchall()
                if rows:
                    widgets.append({
                        "widget_id": "pslim_couplers",
                        "title": "Layer 20 Disordered pSLiM Dual-Tether Couplers",
                        "lens": "enzref",
                        "badge": "Dual-SLiM Metabolon Bridge",
                        "kind": "table",
                        "columns": ["Microprotein", "Module Pair", "SLiM A → B", "Linker", "Tether Score", "C/C* (Operon)"],
                        "rows": [
                            [r[0], r[1], f"{r[2]} → {r[3]}", f"{r[4]} aa", str(r[5]), f"{r[7]}× ({r[6]})"]
                            for r in rows
                        ],
                    })
            except Exception:
                pass

        # 4. CETSA / TPP Microprotein Knockout & Thermal Window Widget (index-backed < 5ms)
        if "tpp_staple" in panels:
            try:
                cur.execute(
                    """
                    SELECT uniprot_id
                    FROM bio_domain_atlas
                    WHERE pipeline_family = %s
                    LIMIT 25;
                    """,
                    (pid,),
                )
                fam_uids = [r[0] for r in cur.fetchall()]
                t_rows = []
                if fam_uids:
                    cur.execute(
                        """
                        SELECT microprotein_id, partner_complex_id, ROUND(delta_tm_c::numeric, 2),
                               ROUND(t_opt_wt_c::numeric, 1), ROUND(t_opt_ko_c::numeric, 1),
                               ROUND(catalytic_flux_gain_x::numeric, 2), staple_mechanism
                        FROM swarm_tpp_knockout_cascades
                        WHERE (partner_complex_id = ANY(%s) OR microprotein_id = ANY(%s))
                          AND t_opt_wt_c IS NOT NULL
                        LIMIT 4;
                        """,
                        (fam_uids, fam_uids),
                    )
                    t_rows = cur.fetchall()
                if not t_rows:
                    cur.execute(
                        """
                        SELECT microprotein_id, partner_complex_id, ROUND(delta_tm_c::numeric, 2),
                               ROUND(t_opt_wt_c::numeric, 1), ROUND(t_opt_ko_c::numeric, 1),
                               ROUND(catalytic_flux_gain_x::numeric, 2), staple_mechanism
                        FROM swarm_tpp_knockout_cascades
                        WHERE t_opt_wt_c IS NOT NULL
                        ORDER BY cascade_impact_score DESC
                        LIMIT 4;
                        """
                    )
                    t_rows = cur.fetchall()
                if t_rows:
                    widgets.append({
                        "widget_id": "tpp_staple",
                        "title": "CETSA / TPP Microprotein Thermal Clamps",
                        "lens": "tpp",
                        "badge": "Thermal Shift & Flux Gain",
                        "kind": "table",
                        "columns": ["Microprotein × Partner", "ΔTm", "T_opt (WT→KO)", "Flux Gain", "Mechanism"],
                        "rows": [
                            [f"{r[0]} × {r[1]}", f"{float(r[2]):+.2f}°C", f"{r[3]}→{r[4]}°C", f"{r[5]}×", (r[6] or "")[:44]]
                            for r in t_rows
                        ],
                    })
            except Exception:
                pass

        # 4b. Layer 24 Reaction CGR & Mahalanobis Chi2 OOD Gate + EnzRef Flux Widget
        if "cgr_ood_gate" in panels or "enzref_backpressure" in panels:
            try:
                rxn_s = pipe.get("rxn_smiles") or ""
                if ">" in rxn_s:
                    cur.execute(
                        """
                        WITH roles AS (SELECT * FROM bio_split_reaction_roles(%s)),
                             cgr AS (
                                 SELECT bio_pack_cgr_ood_container(r.reactants_smiles, r.products_smiles) AS blob
                                 FROM roles r
                             ),
                             hdr AS (SELECT * FROM cgr, bio_peek_cgr_ood_header(cgr.blob))
                        SELECT n_reactant_heavy, n_product_heavy, n_bonds_broken, n_bonds_formed,
                               cgr_active_bits, mahalanobis_d2, chi2_p_survival, passes_chi2_95_gate, ood_verdict
                        FROM hdr;
                        """,
                        (rxn_s,),
                    )
                    cg = cur.fetchone()
                    if cg:
                        widgets.append({
                            "widget_id": "cgr_ood_gate",
                            "title": "Layer 24 Condensed Graph of Reaction (CGR) & Chi² OOD Gate",
                            "lens": "metallo" if "cgr_ood_gate" in panels else "enzref",
                            "badge": f"{cg[8]} (D²={float(cg[5]):.2f})",
                            "kind": "kpi_grid",
                            "items": [
                                {"label": "Heavy Atoms (R → P)", "value": f"{cg[0]} → {cg[1]} heavy atoms"},
                                {"label": "CGR Bonds (Broken / Formed)", "value": f"{cg[2]} broken · {cg[3]} formed ({cg[4]} bits)"},
                                {"label": "Mahalanobis D² (p_χ²)", "value": f"{float(cg[5]):.2f} (p={float(cg[6]):.3f})"},
                                {"label": "Reaction Gate", "value": f"{'PASS Chi² 95%' if cg[7] else 'OUT-OF-DISTRIBUTION'} · {cg[8]}"},
                            ],
                        })
            except Exception:
                pass

        # 5. Fast Indexed RangeFinder 9-Prop GiST Substrate Match Density Widget
        if "rangefinder_matrix" in panels or "skin_kairomone_sink" in panels:
            try:
                cur.execute(
                    """
                    WITH sub AS (
                        SELECT * FROM compute_ligand_properties_row(%s)
                    ),
                    hits AS (
                        SELECT COUNT(*) AS full_8_matches
                        FROM swarm_pocket_ranges sp, sub s
                        WHERE sp.mw_range @> s.mw::numeric
                          AND sp.logp_range @> s.logp::numeric
                          AND sp.hbd_range @> s.hbd::numeric
                          AND sp.hba_range @> s.hba::numeric
                          AND sp.tpsa_range @> s.tpsa::numeric
                          AND sp.rot_range @> s.rotatable_bonds::numeric
                          AND sp.arom_range @> s.aromatic_rings::numeric
                          AND sp.fsp3_range @> s.fsp3::numeric
                    )
                    SELECT
                        ROUND(s.mw::numeric, 1), ROUND(s.logp::numeric, 2), ROUND(s.tpsa::numeric, 1),
                        (SELECT full_8_matches FROM hits),
                        COALESCE((SELECT reltuples::bigint FROM pg_class WHERE relname = 'swarm_pocket_ranges'), 0)
                    FROM sub s;
                    """,
                    (pipe.get("ref_smiles") or pipe["smiles"],),
                )
                rf_r = cur.fetchone()
                if rf_r:
                    widgets.append({
                        "widget_id": "rangefinder_matrix",
                        "title": "Live 9-Property RangeFinder GiST Substrate Match",
                        "lens": "rangefinder",
                        "badge": f"8/8 Prop Hits: {rf_r[3]:,} / {max(0, int(rf_r[4])):,} pockets",
                        "kind": "kpi_grid",
                        "items": [
                            {"label": "Analog MW", "value": f"{rf_r[0]} Da"},
                            {"label": "Analog cLogP", "value": f"{float(rf_r[1]):+.2f}"},
                            {"label": "Analog TPSA", "value": f"{rf_r[2]} Å²"},
                            {"label": "GiST 8/8 Cognate Pockets", "value": f"{int(rf_r[3]):,}"},
                        ],
                    })
            except Exception:
                pass

        # 5b. Topical Skin Volatile-Odor Sink: Substrate vs Esters & Biosafety Auxotrophy Widget
        if "skin_kairomone_sink" in panels or pid == "skin-volatile-odor-sink":
            try:
                cur.execute(
                    """
                    SELECT
                        ROUND(s_in.mw::numeric, 1), ROUND(s_in.logp::numeric, 2), ROUND(s_in.tpsa::numeric, 1),
                        ROUND(s_out.mw::numeric, 1), ROUND(s_out.logp::numeric, 2), ROUND(s_out.tpsa::numeric, 1)
                    FROM compute_ligand_properties_row(%s) s_in,
                         compute_ligand_properties_row(%s) s_out;
                    """,
                    (pipe["smiles"], pipe["ref_smiles"]),
                )
                sk = cur.fetchone()
                fracs = (pipe.get("feedstock_meta") or {}).get("volatile_precursor_fractions") or {}
                if sk:
                    widgets.append({
                        "widget_id": "skin_kairomone_sink",
                        "title": "Topical Stratum Corneum Kairomone → Sebum Ester Sink & ΔthyA Δalr",
                        "lens": "cheminfo",
                        "badge": f"ΔcLogP +{float(sk[4]) - float(sk[1]):.2f} Retention",
                        "kind": "kpi_grid",
                        "items": [
                            {"label": "Sweat L-Lactate", "value": f"cLogP {float(sk[1]):+.2f} · MW {sk[0]} Da"},
                            {"label": "Geranyl Wax Ester", "value": f"cLogP {float(sk[4]):+.2f} · MW {sk[3]} Da"},
                            {"label": "Target Fractions", "value": "55% Lactate / 30% VFA / 15% 3M2H" if fracs else pipe["target_bond"]},
                            {"label": "Biocontainment", "value": "Elafin P19957 + ΔthyA Δalr Auxotrophy"},
                        ],
                    })
            except Exception:
                pass

        # 5c. Consortium Stoichiometry & Enzyme Modules Widget
        if "consortium_stoich" in panels:
            try:
                cur.execute(
                    "SELECT * FROM optimize_consortium_stoichiometry(%s, %s, %s, 14.0, 18.0, 10.5, 48.0);",
                    (pipe["f1"], pipe["f2"], pipe["f3"]),
                )
                st_r = cur.fetchone()
                members = ((pipe.get("modules") or {}).get("module_2_scissor") or {}).get("consortium_members") or []
                if st_r:
                    widgets.append({
                        "widget_id": "consortium_stoich",
                        "title": "3-Enzyme Consortium Stoichiometry Optimization",
                        "lens": "energetics",
                        "badge": f"{float(st_r[3])*100.0:.1f}% Conv · Balance {float(st_r[4]):.3f}",
                        "kind": "kpi_grid",
                        "items": [
                            {"label": "Feedstock Weights", "value": f"{pipe['f1']:.2f} : {pipe['f2']:.2f} : {pipe['f3']:.2f}"},
                            {"label": "Optimal Dosage (w1:w2:w3)", "value": f"{float(st_r[0]):.2f} : {float(st_r[1]):.2f} : {float(st_r[2]):.2f}"},
                            {"label": "48h Consortium Yield", "value": f"{float(st_r[3])*100.0:.2f}%"},
                            {"label": "Scissor Consortium", "value": ", ".join(m.get("name", "") for m in members) or pipe["sink_name"][:48]},
                        ],
                    })
            except Exception:
                pass

        # 5d. Haloalkaliphilic Acidic Hydration Shell Widget
        if "halophile_shell" in panels or pipe.get("regime_class") == "haloalkaliphilic_brine_electrolyte":
            try:
                cur.execute(
                    """
                    SELECT COUNT(*),
                           ROUND(AVG(isoelectric_pi)::numeric, 2),
                           ROUND(AVG(gravy_hydropathy)::numeric, 3),
                           ROUND(AVG(shannon_entropy)::numeric, 2)
                    FROM bio_domain_atlas
                    WHERE pipeline_family = %s AND module_role = 'M2_Scissor';
                    """,
                    (pid,),
                )
                hs = cur.fetchone()
                if hs and int(hs[0] or 0) > 0:
                    widgets.append({
                        "widget_id": "halophile_shell",
                        "title": "Haloalkaliphilic Asp/Glu Hydration Shell Profile",
                        "lens": "biochem",
                        "badge": f"pH {pipe['ph']:.1f} · {pipe.get('salinity_nacl_m', 3.0):.1f} M NaCl",
                        "kind": "kpi_grid",
                        "items": [
                            {"label": "M2 Scissor Cohort", "value": f"{hs[0]} extremophile candidates"},
                            {"label": "Mean Acidic pI", "value": f"{hs[1]} (salt-tolerant shell)"},
                            {"label": "Mean GRAVY", "value": f"{float(hs[2]):+.3f}"},
                            {"label": "Mean Shannon H", "value": f"{hs[3]} bits"},
                        ],
                    })
            except Exception:
                pass

        # 5e. Layer 27 Binder Counterscreen / MS-MS Dereplication Readiness
        if "msms_derep_panel" in panels or "binder_counterscreen_panel" in panels:
            try:
                cur.execute(
                    "SELECT precursor_mz, predicted_peak_count FROM bio_predict_mol_ms2_spectrum(parse_smiles(%s), '[M+H]+');",
                    (pipe["smiles"],),
                )
                ms_r = cur.fetchone()
                cur.execute("SELECT COUNT(*), SUM(CASE WHEN is_pan_essential THEN 1 ELSE 0 END) FROM bio_gene_hygiene_masks;")
                hyg_r = cur.fetchone()
                if ms_r:
                    widgets.append({
                        "widget_id": "msms_derep_panel",
                        "title": "Layer 27 MS/MS Dereplication & Binder Hygiene Readiness",
                        "lens": "proteomics" if pid != "smorf-hla-immunopeptidomics" else "binder",
                        "badge": f"[M+H]+ m/z {float(ms_r[0]):.2f} ({ms_r[1]} peaks)",
                        "kind": "kpi_grid",
                        "items": [
                            {"label": "Predicted [M+H]+ m/z", "value": f"{float(ms_r[0]):.4f} Da"},
                            {"label": "In-Silico HCD Peaks", "value": f"{ms_r[1]} diagnostic ions"},
                            {"label": "DepMap Hygiene Masks", "value": f"{hyg_r[0]} targets ({hyg_r[1]} pan-essential gated)"},
                            {"label": "Hotspot Cβ Gate", "value": "8.5 Å Cβ + TM/Scar Mask Algebra"},
                        ],
                    })
            except Exception:
                pass

        # 6. M-CSA Catalytic Triads / Metalloenzyme Widget (only for metalloenzyme / M-CSA scenarios)
        if "metallo_coordination" in panels:
            try:
                cur.execute(
                    """
                    SELECT mcsa_id, enzyme_name, ec_number, metal_cofactor, catalytic_triad_signature
                    FROM swarm_mcsa_catalytic_templates
                    WHERE metal_cofactor IS NOT NULL AND metal_cofactor <> ''
                    ORDER BY (metal_cofactor ILIKE %s) DESC, mcsa_id ASC
                    LIMIT 4;
                    """,
                    (f"%{(pipe.get('ionic_cofactor') or 'Zn')[:2]}%",),
                )
                mc_rows = cur.fetchall()
                if mc_rows:
                    widgets.append({
                        "widget_id": "metallo_coordination",
                        "title": "M-CSA Catalytic Triads & Layer 24 Metal Shell Templates",
                        "lens": "metallo",
                        "badge": pipe.get("ionic_cofactor") or "Metallo Cofactor",
                        "kind": "table",
                        "columns": ["M-CSA", "Enzyme Family", "EC", "Cofactor", "Catalytic Residues"],
                        "rows": [
                            [f"M-CSA:{r[0]}", r[1][:34], r[2] or "—", r[3] or "—", r[4]]
                            for r in mc_rows
                        ],
                    })
            except Exception:
                pass

        # 6b. Top Ranked Chimera Matrix & Cryptic 3Di / PoseBusters Widget
        if "cryptic_3di" in panels or "posebusters_docking" in panels or "puzzle_slots_progress" in panels:
            try:
                cur.execute(
                    """
                    SELECT anchor_uniprot, scissor_uniprot, linker_sequence,
                           ROUND(composite_pareto_score::numeric, 3),
                           ROUND((predicted_48h_conversion * 100.0)::numeric, 1)
                    FROM bio_chimeric_runs
                    WHERE pipeline_id = %s
                    ORDER BY candidate_rank ASC
                    LIMIT 3;
                    """,
                    (pid,),
                )
                run_rows = cur.fetchall()
                if run_rows:
                    widgets.append({
                        "widget_id": "chimeric_top_runs",
                        "title": "Compiled 4-Module Chimeras (Ready for Layer 19/23 3D Inspection)",
                        "lens": "flex3di" if "cryptic_3di" in panels else "pocketvina",
                        "badge": f"Top Pareto {run_rows[0][3]} · {run_rows[0][4]}% 48h",
                        "kind": "table",
                        "columns": ["Rank", "Anchor × Scissor", "Linker", "Pareto", "48h RK4 Yield", "Action"],
                        "rows": [
                            [
                                f"#{idx + 1}",
                                f"{rr[0]} × {rr[1]}",
                                rr[2],
                                str(rr[3]),
                                f"{rr[4]}%",
                                f"inspect:{rr[0]}|{rr[1]}",
                            ]
                            for idx, rr in enumerate(run_rows)
                        ],
                    })
            except Exception:
                pass

        # 6c. Composite Super-Pipeline Handoffs
        try:
            cur.execute(
                """
                SELECT composite_id, title, handoff_molecule_label,
                       stage1_48h_yield_pct, coupled_96h_yield_pct, coupled_yield_delta_pct
                FROM bio_composite_super_pipelines
                WHERE upstream_pipeline = %s OR downstream_pipeline = %s
                ORDER BY coupled_96h_yield_pct DESC
                LIMIT 3;
                """,
                (pid, pid),
            )
            cp_rows = cur.fetchall()
            if cp_rows:
                widgets.append({
                    "widget_id": "super_pipeline_handoff",
                    "title": "Coupled M5–M7 Super-Pipeline Handoffs",
                    "lens": "energetics",
                    "badge": f"{len(cp_rows)} Active Bridge(s)",
                    "kind": "table",
                    "columns": ["Super-Pipeline", "Handoff Metabolite", "1-Stage 48h", "Coupled 96h (Δ)"],
                    "rows": [
                        [r[1][:42], r[2], f"{float(r[3]):.1f}%", f"{float(r[4]):.1f}% ({float(r[5]):+.1f}%)"]
                        for r in cp_rows
                    ],
                })
        except Exception:
            pass

        # 8. DepMap Hygiene / EFO Indications / Binder Readiness (for Therapeutic / smORF / KAIST)
        if pid in ("kaist-colorectal-cancer-reversion", "smorf-hla-immunopeptidomics") or "efo_hygiene_audit" in panels:
            try:
                cur.execute(
                    """
                    SELECT efo_id, disease_name, gene_symbol, drug_name, max_clinical_phase, trial_outcome
                    FROM bio_efo_indication_targets
                    ORDER BY max_clinical_phase DESC, gene_symbol ASC
                    LIMIT 4;
                    """
                )
                ef_rows = cur.fetchall()
                if ef_rows:
                    widgets.append({
                        "widget_id": "efo_hygiene_audit",
                        "title": "Therapeutic Indication & EFO Clinical Benchmarks",
                        "lens": "binder",
                        "badge": "Layer 26–27 Target Hygiene",
                        "kind": "table",
                        "columns": ["Target", "Drug", "Phase", "Indication", "Outcome"],
                        "rows": [[r[2], r[3], f"Ph {r[4]}", r[1][:30], r[5]] for r in ef_rows],
                    })
            except Exception:
                pass

    return {
        "pipeline_id": pid,
        "title": pipe["title"],
        "default_lens": pipe.get("default_lens", "overview"),
        "default_3d_mode": pipe.get("default_3d_mode", "identity"),
        "preconfigured_widgets": pipe.get("preconfigured_widgets") or [],
        "preconfigured_overlays": pipe.get("preconfigured_overlays") or [],
        "recommended_lenses": pipe.get("recommended_lenses") or [],
        "widgets": widgets,
    }
