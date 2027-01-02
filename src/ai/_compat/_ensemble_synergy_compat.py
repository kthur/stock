"""
src/ai/_ensemble_synergy_compat.py — Quint-Pillar Tensor Synergy Mixin for EnsembleScoringEngine
"""
from __future__ import annotations

from typing import Optional, Union

import numpy as np
import pandas as pd


class _EnsembleSynergyMixin:
    """High-dimensional quint-pillar tensor synergy scoring methods."""

    @classmethod
    def compute_quint_pillar_tensor_synergy(
        cls,
        scores_df: pd.DataFrame,
        regime: Union[int, str] = 'SIDEWAYS_LOW_VOL',
        kappa: float = 8.0,
        regime_adaptive_cap: bool = True,
        max_cap: Optional[float] = None,
        version: int = 6,
        **kwargs
    ) -> pd.Series:
        """
        Phase 6 (F41.1), Phase 7 Zenith (F47.1) & Phase 8 Sovereign (F51.1):
        Quint-Pillar Economic Decomposition & High-Order Multi-Linear Tensor Synergy.
        Partitions all 37 strategies into 5 disjoint canonical pillars without omission or overlap:
        1. Val_Qual (6):      {rim_score, valueup_catalyst_score, accruals_quality_score, arm_score, factor_neutralized_score, reg_score}
        2. Mom_Trend (9):     {surge_score, vcp_ml_score, trend_efficiency_score, sector_score, range_expansion_score, mq_score, ll_score, vcp_rule_score, lstm_score}
        3. Micro_Flow (9):    {order_flow_score, inst_foreign_sector_score, darkpool_score, microstructure_score, overnight_gap_score, stat_arb_score, iv_skew_score, reversal_score, vol_target_score}
        4. Corp_Cat (6):      {event_score, sentiment_score, short_squeeze_score, gamma_squeeze_score, insider_buying_score, earnings_tone_drift_score}
        5. Network_Macro (7): {supply_chain_score, supply_chain_gnn_score, cross_asset_spillover_score, dual_correction_score, index_rebalance_score, card_score, latr_score}

        Computes 2nd-order (10 pairs), 3rd-order (10 triplets), 4th-order (5 quads), and 5th-order (1 quint) contractions.
        - For version >= 8:
            * Information Geometry Fisher-Rao Riemannian Geodesic arc distance d_R(p, p0) on S^4.
            * Riemannian Harmony Regularizer: H_Riemann = exp(-2.40 * d_R^2), boosting harmonious 5-pillar conviction by up to 1.30x.
            * Core triplet ('val', 'mom', 'flow') boosted by 1.50x, secondary ('flow', 'cat', 'net') boosted by 1.25x.
            * Bull Low Vol regime cap expands to 0.250 (1.250x multiplier).
            * Crisis cap strictly preserved <= 0.040.
            * Strict hierarchy 5 > 4 > 3 > 2 > 1 > Baseline strictly maintained.
        - For version == 7:
            * Economically-weighted triplets: ('val', 'mom', 'flow') boosted by 1.40x, ('flow', 'cat', 'net') boosted by 1.20x.
            * Pillar Harmony Regularizer: H_pillar = exp(-1.20 * CV_psi^2), boosting harmonious 5-pillar conviction by up to 1.25x.
            * Bull Low Vol regime cap expands to 0.220 (1.220x multiplier).
            * Crisis cap strictly preserved <= 0.040.
        - For version <= 6:
            * Exact Phase 6 baseline (cap 0.180 in Bull Low Vol, uniform w_tri triplets, unity harmony factor).
        """
        version = int(kwargs.get('version', version))
        if scores_df is None or scores_df.empty:
            return pd.Series(1.0, index=scores_df.index if scores_df is not None else [0])

        n_rows = len(scores_df)
        if n_rows < 5:
            return pd.Series(1.0, index=scores_df.index)

        clusters = {
            'val': [
                'rim_score', 'valueup_catalyst_score', 'accruals_quality_score', 'arm_score',
                'factor_neutralized_score', 'reg_score'
            ],
            'mom': [
                'surge_score', 'vcp_ml_score', 'trend_efficiency_score', 'sector_score',
                'range_expansion_score', 'mq_score', 'll_score', 'vcp_rule_score',
                'lstm_score'
            ],
            'flow': [
                'order_flow_score', 'inst_foreign_sector_score', 'darkpool_score',
                'microstructure_score', 'overnight_gap_score', 'stat_arb_score',
                'iv_skew_score', 'reversal_score', 'vol_target_score'
            ],
            'cat': [
                'event_score', 'sentiment_score', 'short_squeeze_score', 'gamma_squeeze_score',
                'insider_buying_score', 'earnings_tone_drift_score'
            ],
            'net': [
                'supply_chain_score', 'supply_chain_gnn_score', 'cross_asset_spillover_score',
                'dual_correction_score', 'index_rebalance_score', 'card_score', 'latr_score'
            ]
        }

        # Pillar Convictions
        denom = float(np.log(1.0 + np.exp(kappa * 0.50)) - np.log(2.0))
        denom = max(1e-4, denom)
        pillar_convictions = {}

        for pillar_name, cols in clusters.items():
            valid_cols = [c for c in cols if c in scores_df.columns]
            if not valid_cols:
                pillar_convictions[pillar_name] = pd.Series(0.0, index=scores_df.index)
                continue

            sub = scores_df[valid_cols].apply(pd.to_numeric, errors='coerce')
            sub_max = sub.max(axis=1).fillna(0.50)
            sub_mean = sub.mean(axis=1).fillna(0.50)
            agg_s = (0.70 * sub_max + 0.30 * sub_mean).clip(0.0, 1.0)

            excess_arg = kappa * (agg_s - 0.50)
            raw_softplus = np.log1p(np.exp(np.clip(excess_arg, -20.0, 20.0))) - np.log(2.0)
            psi = np.where(agg_s > 0.50, raw_softplus / denom, 0.0)
            pillar_convictions[pillar_name] = pd.Series(np.clip(psi, 0.0, 1.0), index=scores_df.index)

        reg_str = str(regime).upper()
        if 'BULL_LOW_VOL' in reg_str:
            omega_pairs = {
                ('val', 'mom'): 0.025, ('val', 'flow'): 0.020, ('val', 'cat'): 0.015, ('val', 'net'): 0.015,
                ('mom', 'flow'): 0.035, ('mom', 'cat'): 0.040, ('mom', 'net'): 0.030,
                ('flow', 'cat'): 0.025, ('flow', 'net'): 0.020,
                ('cat', 'net'): 0.025
            }
            w_tri = 0.025
            w_quad = 0.035
            w_quint = 0.060
            if version >= 13:
                reg_cap = 0.320
            elif version >= 12:
                reg_cap = 0.300
            elif version >= 9:
                reg_cap = 0.280
            elif version >= 8:
                reg_cap = 0.250
            elif version >= 7:
                reg_cap = 0.220
            else:
                reg_cap = 0.180
        elif 'BULL_HIGH_VOL' in reg_str:
            omega_pairs = {
                ('val', 'mom'): 0.020, ('val', 'flow'): 0.025, ('val', 'cat'): 0.015, ('val', 'net'): 0.015,
                ('mom', 'flow'): 0.040, ('mom', 'cat'): 0.025, ('mom', 'net'): 0.025,
                ('flow', 'cat'): 0.030, ('flow', 'net'): 0.020,
                ('cat', 'net'): 0.020
            }
            w_tri = 0.020
            w_quad = 0.025
            w_quint = 0.045
            reg_cap = 0.145
        elif 'SIDEWAYS_LOW_VOL' in reg_str:
            omega_pairs = {
                ('val', 'mom'): 0.020, ('val', 'flow'): 0.035, ('val', 'cat'): 0.025, ('val', 'net'): 0.020,
                ('mom', 'flow'): 0.015, ('mom', 'cat'): 0.015, ('mom', 'net'): 0.015,
                ('flow', 'cat'): 0.025, ('flow', 'net'): 0.020,
                ('cat', 'net'): 0.020
            }
            w_tri = 0.015
            w_quad = 0.015
            w_quint = 0.030
            reg_cap = 0.115
        elif 'SIDEWAYS_HIGH_VOL' in reg_str:
            omega_pairs = {
                ('val', 'mom'): 0.015, ('val', 'flow'): 0.040, ('val', 'cat'): 0.025, ('val', 'net'): 0.020,
                ('mom', 'flow'): 0.008, ('mom', 'cat'): 0.008, ('mom', 'net'): 0.008,
                ('flow', 'cat'): 0.025, ('flow', 'net'): 0.020,
                ('cat', 'net'): 0.015
            }
            w_tri = 0.008
            w_quad = 0.005
            w_quint = 0.015
            reg_cap = 0.070
        elif 'BEAR_HIGH_VOL' in reg_str:
            omega_pairs = {
                ('val', 'mom'): 0.010, ('val', 'flow'): 0.045, ('val', 'cat'): 0.030, ('val', 'net'): 0.020,
                ('mom', 'flow'): 0.005, ('mom', 'cat'): 0.005, ('mom', 'net'): 0.005,
                ('flow', 'cat'): 0.025, ('flow', 'net'): 0.020,
                ('cat', 'net'): 0.010
            }
            w_tri = 0.002
            w_quad = 0.000
            w_quint = 0.000
            reg_cap = 0.045
        elif 'BEAR_LOW_VOL' in reg_str or 'BEAR' in reg_str:
            omega_pairs = {
                ('val', 'mom'): 0.018, ('val', 'flow'): 0.035, ('val', 'cat'): 0.030, ('val', 'net'): 0.020,
                ('mom', 'flow'): 0.010, ('mom', 'cat'): 0.010, ('mom', 'net'): 0.010,
                ('flow', 'cat'): 0.025, ('flow', 'net'): 0.020,
                ('cat', 'net'): 0.015
            }
            w_tri = 0.010
            w_quad = 0.008
            w_quint = 0.020
            reg_cap = 0.085
        elif 'CRISIS' in reg_str:
            omega_pairs = {
                ('val', 'mom'): 0.010, ('val', 'flow'): 0.040, ('val', 'cat'): 0.020, ('val', 'net'): 0.015,
                ('mom', 'flow'): 0.005, ('mom', 'cat'): 0.005, ('mom', 'net'): 0.005,
                ('flow', 'cat'): 0.020, ('flow', 'net'): 0.015,
                ('cat', 'net'): 0.010
            }
            w_tri = 0.000
            w_quad = 0.000
            w_quint = 0.000
            reg_cap = 0.040
        elif 'BULL' in reg_str:
            omega_pairs = {
                ('val', 'mom'): 0.025, ('val', 'flow'): 0.020, ('val', 'cat'): 0.015, ('val', 'net'): 0.015,
                ('mom', 'flow'): 0.035, ('mom', 'cat'): 0.035, ('mom', 'net'): 0.025,
                ('flow', 'cat'): 0.025, ('flow', 'net'): 0.020,
                ('cat', 'net'): 0.025
            }
            w_tri = 0.022
            w_quad = 0.030
            w_quint = 0.050
            reg_cap = 0.160
        else:
            omega_pairs = {
                ('val', 'mom'): 0.022, ('val', 'flow'): 0.030, ('val', 'cat'): 0.025, ('val', 'net'): 0.020,
                ('mom', 'flow'): 0.015, ('mom', 'cat'): 0.015, ('mom', 'net'): 0.015,
                ('flow', 'cat'): 0.025, ('flow', 'net'): 0.020,
                ('cat', 'net'): 0.020
            }
            w_tri = 0.012
            w_quad = 0.012
            w_quint = 0.025
            reg_cap = 0.100

        # 1. 2nd-order Bilinear pairs (10 terms)
        p_val = pillar_convictions['val']
        p_mom = pillar_convictions['mom']
        p_flow = pillar_convictions['flow']
        p_cat = pillar_convictions['cat']
        p_net = pillar_convictions['net']

        synergy_sum = pd.Series(0.0, index=scores_df.index)
        for (p1, p2), w_omega in omega_pairs.items():
            synergy_sum += w_omega * (pillar_convictions[p1] * pillar_convictions[p2])

        # 2. 3rd-order Trilinear triplets (10 terms)
        named_triplets = [
            (('val', 'mom', 'flow'), (p_val, p_mom, p_flow)),
            (('val', 'mom', 'cat'), (p_val, p_mom, p_cat)),
            (('val', 'mom', 'net'), (p_val, p_mom, p_net)),
            (('val', 'flow', 'cat'), (p_val, p_flow, p_cat)),
            (('val', 'flow', 'net'), (p_val, p_flow, p_net)),
            (('val', 'cat', 'net'), (p_val, p_cat, p_net)),
            (('mom', 'flow', 'cat'), (p_mom, p_flow, p_cat)),
            (('mom', 'flow', 'net'), (p_mom, p_flow, p_net)),
            (('mom', 'cat', 'net'), (p_mom, p_cat, p_net)),
            (('flow', 'cat', 'net'), (p_flow, p_cat, p_net)),
        ]
        if version >= 13:
            tri_multipliers = {
                ('val', 'mom', 'flow'): 1.80,
                ('flow', 'cat', 'net'): 1.40,
            }
        elif version >= 12:
            tri_multipliers = {
                ('val', 'mom', 'flow'): 1.70,
                ('flow', 'cat', 'net'): 1.35,
            }
        elif version >= 9:
            tri_multipliers = {
                ('val', 'mom', 'flow'): 1.60,
                ('flow', 'cat', 'net'): 1.30,
            }
        elif version >= 8:
            tri_multipliers = {
                ('val', 'mom', 'flow'): 1.50,
                ('flow', 'cat', 'net'): 1.25,
            }
        else:
            tri_multipliers = {
                ('val', 'mom', 'flow'): 1.40,
                ('flow', 'cat', 'net'): 1.20,
            }
        tri_confluence = pd.Series(0.0, index=scores_df.index)
        if w_tri > 0:
            if version >= 7:
                for trip_key, (t1, t2, t3) in named_triplets:
                    mult_factor = tri_multipliers.get(trip_key, 1.00)
                    tri_confluence += (w_tri * mult_factor) * (t1 * t2 * t3)
            else:
                for _, (t1, t2, t3) in named_triplets:
                    tri_confluence += w_tri * (t1 * t2 * t3)

        # 3. 4th-order Quadruplets (5 terms)
        quads = [
            (p_val, p_mom, p_flow, p_cat),
            (p_val, p_mom, p_flow, p_net),
            (p_val, p_mom, p_cat, p_net),
            (p_val, p_flow, p_cat, p_net),
            (p_mom, p_flow, p_cat, p_net)
        ]
        quad_confluence = pd.Series(0.0, index=scores_df.index)
        if w_quad > 0:
            for q1, q2, q3, q4 in quads:
                quad_confluence += w_quad * (q1 * q2 * q3 * q4)

        # 4. 5th-order Quintuplet Hyper-Confluence (1 term)
        quint_confluence = pd.Series(0.0, index=scores_df.index)
        if w_quint > 0:
            quint_confluence = w_quint * (p_val * p_mom * p_flow * p_cat * p_net)

        raw_confluence = synergy_sum + tri_confluence + quad_confluence + quint_confluence

        # 5. Pillar Harmony Regularizer H_pillar (Phase 7 Zenith F47.1, Phase 8 Sovereign F51.1, Phase 9 Imperial F55.1, Phase 10 Transcendental F59/F60.1, Phase 11 Singularity F63/F64.1, Phase 12 Genesis F67, Phase 13 Omnipresent F71, Phase 14 Omnipotent F75, Phase 15 Supreme F79, Phase 16 Sheaf, Phase 17 HMS, Phase 18 DAG, Phase 19 Lurie Topos, Phase 20 Perfectoid Prismatic, Phase 21 Derived Motivic, Phase 22 Condensed Mathematics, Phase 23 Toposic Geometric Langlands, Phase 24 Derived Arithmetic Topology, Phase 25 Non-Abelian Hodge Theory, Phase 26 Perfectoid Shimura Variety & Mochizuki IUT, Phase 27 Anabelian Geometry & Grothendieck Section Conjecture, Phase 28 Motivic Galois & Deligne Tannakian, Phase 29 Motivic Beilinson-Flach Euler System, Phase 30 Motivic Kolyvagin Euler System & Iwasawa Main Conjecture)
        if version >= 39:
            # Phase 39 (R1, Feature F175): Motivic Clausen-Scholze Analytic Geometry & Liquid Vector Spaces Coupler
            # + F171 Scholze v-Stack + F167 Wiles & Taylor-Kisin + F163 Serre & Mazur + F159 Tate-Shafarevich
            # + F155 BSD & Gross-Zagier + F151 Tamagawa + F147 Syntomic + F143 Kato + F139 Kolyvagin + F135 Beilinson-Flach
            # + F131 Motivic Galois + F127 Anabelian + F123 Shimura & Mochizuki + F119 Non-Abelian Hodge
            # + F115 Derived Arithmetic + F111 Toposic Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT
            # + F71 Calabi-Yau + F67 Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_dag"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_dag"]).astype(np.float64)

            lurie_res = cls.compute_lurie_higher_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arith"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            shimura_res = cls.compute_perfectoid_shimura_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            tannaka_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannaka_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannaka_res["z_tannaka"]).astype(np.float64)

            beilinson_res = cls.compute_motivic_beilinson_flach_euler_coupling(p_vals.T)
            h_beilinson = np.atleast_1d(beilinson_res["h_beilinson"]).astype(np.float64)
            z_flach = np.atleast_1d(beilinson_res["z_flach"]).astype(np.float64)

            kolyvagin_res = cls.compute_motivic_kolyvagin_euler_system_coupling(p_vals.T)
            h_kolyvagin = np.atleast_1d(kolyvagin_res["h_kolyvagin"]).astype(np.float64)
            z_iwasawa = np.atleast_1d(kolyvagin_res["z_iwasawa"]).astype(np.float64)

            kato_res = cls.compute_motivic_kato_dual_exponential_coupling(p_vals.T)
            h_kato = np.atleast_1d(kato_res["h_kato"]).astype(np.float64)
            z_fontaine = np.atleast_1d(kato_res["z_fontaine"]).astype(np.float64)

            syntomic_res = cls.compute_motivic_syntomic_coupling(p_vals.T)
            h_syntomic = np.atleast_1d(syntomic_res["h_syntomic"]).astype(np.float64)
            z_coates_wiles = np.atleast_1d(syntomic_res["z_coates_wiles"]).astype(np.float64)

            tamagawa_res = cls.compute_motivic_tamagawa_bloch_kato_coupling(p_vals.T)
            h_tamagawa = np.atleast_1d(tamagawa_res["h_tamagawa"]).astype(np.float64)
            z_bloch_kato = np.atleast_1d(tamagawa_res["z_bloch_kato"]).astype(np.float64)

            bsd_res = cls.compute_motivic_bsd_gross_zagier_coupling(p_vals.T)
            h_bsd = np.atleast_1d(bsd_res["h_bsd"]).astype(np.float64)
            z_gross_zagier = np.atleast_1d(bsd_res["z_gross_zagier"]).astype(np.float64)

            sha_res = cls.compute_motivic_shafarevich_fontaine_mazur_coupling(p_vals.T)
            h_sha = np.atleast_1d(sha_res["h_sha"]).astype(np.float64)
            z_fontaine_mazur = np.atleast_1d(sha_res["z_fontaine_mazur"]).astype(np.float64)

            serre_res = cls.compute_motivic_serre_mazur_coupling(p_vals.T)
            h_serre = np.atleast_1d(serre_res["h_serre"]).astype(np.float64)
            z_mazur = np.atleast_1d(serre_res["z_mazur"]).astype(np.float64)

            wiles_res = cls.compute_motivic_wiles_taylor_kisin_coupling(p_vals.T)
            h_wiles = np.atleast_1d(wiles_res["h_wiles"]).astype(np.float64)
            z_kisin = np.atleast_1d(wiles_res["z_kisin"]).astype(np.float64)

            scholze_res = cls.compute_motivic_langlands_scholze_coupling(p_vals.T)
            h_scholze = np.atleast_1d(scholze_res["h_scholze"]).astype(np.float64)
            z_langlands = np.atleast_1d(scholze_res["z_langlands"]).astype(np.float64)

            # Phase 39 (R1, Feature F175): Motivic Clausen-Scholze Analytic Geometry & Liquid Vector Spaces Coupler
            clausen_res = cls.compute_motivic_clausen_scholze_coupling(p_vals.T)
            h_clausen = np.atleast_1d(clausen_res["h_clausen"]).astype(np.float64)
            z_liquid = np.atleast_1d(clausen_res["z_liquid"]).astype(np.float64)

            # Phase 40 (R1, Feature F179): Geometric Langlands & Non-Abelian Hodge-Deligne Analytic Cohomology Coupler
            if version >= 40:
                deligne_res = cls.compute_geometric_langlands_hodge_deligne_coupling(p_vals.T)
                h_deligne = np.atleast_1d(deligne_res["h_deligne"]).astype(np.float64)
                z_deligne = np.atleast_1d(deligne_res["z_deligne"]).astype(np.float64)
            else:
                h_deligne = np.zeros_like(h_clausen)
                z_deligne = np.zeros_like(z_liquid)

            # Phase 41 (R1, Feature F183): Drinfeld-Lafforgue & Fargues-Fontaine Curve Analytic Cohomology Coupler
            if version >= 41:
                fargues_res = cls.compute_drinfeld_lafforgue_fargues_fontaine_coupling(p_vals.T)
                h_fargues = np.atleast_1d(fargues_res["h_fargues"]).astype(np.float64)
                z_fontaine = np.atleast_1d(fargues_res["z_fontaine"]).astype(np.float64)
            else:
                h_fargues = np.zeros_like(h_clausen)
                z_fontaine = np.zeros_like(z_liquid)

            # Phase 42 (R1, Feature F187): Beilinson-Drinfeld Chiral & Quantum Affine Kac-Moody Vertex Algebra Coupler
            if version >= 42:
                chiral_res = cls.compute_beilinson_drinfeld_chiral_kac_moody_coupling(p_vals.T)
                h_chiral = np.atleast_1d(chiral_res["h_chiral"]).astype(np.float64)
                z_kac_moody = np.atleast_1d(chiral_res["z_kac_moody"]).astype(np.float64)
            else:
                h_chiral = np.zeros_like(h_clausen)
                z_kac_moody = np.zeros_like(z_liquid)

            # Phase 48 (R1, Feature F211): Quantum Geometric Langlands Chiral Affine Lie Superalgebra Borcherds-Moonshine-Monster Whittaker Coupler
            if version >= 48:
                monster_whit_res = cls.compute_quantum_geometric_langlands_borcherds_moonshine_monster_whittaker_coupling(p_vals.T, version=version)
                h_monster_whit = np.atleast_1d(monster_whit_res["h_monster_whit"]).astype(np.float64)
                z_monster_whit = np.atleast_1d(monster_whit_res["z_monster_whit"]).astype(np.float64)
            else:
                h_monster_whit = np.zeros_like(h_clausen)
                z_monster_whit = np.zeros_like(z_liquid)

            # Phase 47 (R1, Feature F207): Quantum Geometric Langlands Chiral Affine Lie Superalgebra Borcherds-Moonshine-Whittaker Coupler
            if version >= 47:
                moon_whit_res = cls.compute_quantum_geometric_langlands_borcherds_moonshine_whittaker_coupling(p_vals.T)
                h_moon_whit = np.atleast_1d(moon_whit_res["h_moon_whit"]).astype(np.float64)
                z_moon_whit = np.atleast_1d(moon_whit_res["z_moon_whit"]).astype(np.float64)
            else:
                h_moon_whit = np.zeros_like(h_clausen)
                z_moon_whit = np.zeros_like(z_liquid)

            # Phase 46 (R1, Feature F203): Quantum Geometric Langlands Chiral Affine Lie Superalgebra Borcherds-Kac-Moody Whittaker Coupler
            if version >= 46:
                borch_whit_res = cls.compute_quantum_geometric_langlands_borcherds_kac_moody_whittaker_coupling(p_vals.T)
                h_borch_whit = np.atleast_1d(borch_whit_res["h_borch_whit"]).astype(np.float64)
                z_borch_whit = np.atleast_1d(borch_whit_res["z_borch_whit"]).astype(np.float64)
            else:
                h_borch_whit = np.zeros_like(h_clausen)
                z_borch_whit = np.zeros_like(z_liquid)

            # Phase 45 (R1, Feature F199): Quantum Geometric Langlands Chiral Affine Lie Superalgebra Kac-Moody Whittaker Coupler
            if version >= 45:
                km_whit_res = cls.compute_quantum_geometric_langlands_kac_moody_whittaker_coupling(p_vals.T)
                h_km_whit = np.atleast_1d(km_whit_res["h_km_whit"]).astype(np.float64)
                z_km_whit = np.atleast_1d(km_whit_res["z_km_whit"]).astype(np.float64)
            else:
                h_km_whit = np.zeros_like(h_clausen)
                z_km_whit = np.zeros_like(z_liquid)

            # Phase 44 (R1, Feature F195): Quantum Geometric Langlands Categorical Oper Duality & Virasoro-Whittaker Sheaf Homology Coupler
            if version >= 44:
                vir_whit_res = cls.compute_quantum_geometric_langlands_virasoro_whittaker_coupling(p_vals.T)
                h_vir_whit = np.atleast_1d(vir_whit_res["h_vir_whit"]).astype(np.float64)
                z_vir_whit = np.atleast_1d(vir_whit_res["z_vir_whit"]).astype(np.float64)
            else:
                h_vir_whit = np.zeros_like(h_clausen)
                z_vir_whit = np.zeros_like(z_liquid)

            # Phase 43 (R1, Feature F191): Quantum Langlands Duality & Affine W-Algebra Chiral Oper Homology Coupler
            if version >= 43:
                w_algebra_res = cls.compute_quantum_langlands_affine_w_algebra_coupling(p_vals.T)
                h_w_algebra = np.atleast_1d(w_algebra_res["h_w_algebra"]).astype(np.float64)
                z_quant_langlands = np.atleast_1d(w_algebra_res["z_quant_langlands"]).astype(np.float64)
            else:
                h_w_algebra = np.zeros_like(h_clausen)
                z_quant_langlands = np.zeros_like(z_liquid)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka
                       + 1.45 * h_beilinson * z_flach
                       + 1.50 * h_kolyvagin * z_iwasawa
                       + 1.55 * h_kato * z_fontaine
                       + 1.60 * h_syntomic * z_coates_wiles
                       + 1.65 * h_tamagawa * z_bloch_kato
                       + 1.70 * h_bsd * z_gross_zagier
                       + 1.75 * h_sha * z_fontaine_mazur
                       + 1.80 * h_serre * z_mazur
                       + 1.85 * h_wiles * z_kisin
                       + 1.90 * h_scholze * z_langlands
                       + 1.95 * h_clausen * z_liquid
                       + (2.05 * h_deligne * z_deligne if version >= 40 else 0.0)
                       + (2.15 * h_fargues * z_fontaine if version >= 41 else 0.0)
                       + (2.25 * h_chiral * z_kac_moody if version >= 42 else 0.0)
                       + (2.35 * h_w_algebra * z_quant_langlands if version >= 43 else 0.0)
                       + (2.45 * h_vir_whit * z_vir_whit if version >= 44 else 0.0)
                       + (2.55 * h_km_whit * z_km_whit if version >= 45 else 0.0)
                       + (2.65 * h_borch_whit * z_borch_whit if version >= 46 else 0.0)
                       + (2.75 * h_moon_whit * z_moon_whit if version >= 47 else 0.0)
                           + ((6.35 if version >= 83 else (6.25 if version >= 82 else (6.15 if version >= 81 else (6.05 if version >= 80 else (5.95 if version >= 79 else (5.85 if version >= 78 else (5.75 if version >= 77 else (5.65 if version >= 76 else (5.55 if version >= 75 else (5.45 if version >= 74 else (5.35 if version >= 73 else (5.25 if version >= 72 else (5.15 if version >= 71 else (5.05 if version >= 70 else (4.95 if version >= 69 else (4.85 if version >= 68 else (4.75 if version >= 67 else (4.65 if version >= 66 else (4.55 if version >= 65 else (4.45 if version >= 64 else (4.35 if version >= 63 else (4.25 if version >= 62 else (4.15 if version >= 61 else (4.05 if version >= 60 else (3.95 if version >= 59 else (3.85 if version >= 58 else (3.75 if version >= 57 else (3.65 if version >= 56 else (3.55 if version >= 55 else (3.45 if version >= 54 else (3.35 if version >= 53 else (3.25 if version >= 52 else (3.15 if version >= 51 else (3.05 if version >= 50 else 2.95 if version >= 49 else 2.85)))))))))))))))))))))))))))))))))) * h_monster_whit * z_monster_whit if version >= 48 else 0.0)) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 38:
            # Phase 38 (R1, Feature F171): Motivic Fargues-Fontaine Curve & Scholze v-Stack Local Langlands Coupler
            # + F167 Motivic Wiles & Taylor-Kisin + F163 Motivic Serre & Mazur + F159 Motivic Tate-Shafarevich & Fontaine-Mazur
            # + F155 Motivic BSD & Gross-Zagier + F151 Motivic Tamagawa Bloch-Kato + F147 Motivic Beilinson-Flach Syntomic
            # + F143 Motivic Kato + F139 Motivic Kolyvagin + F135 Motivic Beilinson-Flach + F131 Motivic Galois & Deligne Tannakian
            # + F127 Anabelian Grothendieck + F123 Perfectoid Shimura & Mochizuki IUT + F119 Non-Abelian Hodge
            # + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math
            # + F103 Derived Motivic + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT
            # + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_dag"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_dag"]).astype(np.float64)

            lurie_res = cls.compute_lurie_higher_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arith"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            shimura_res = cls.compute_perfectoid_shimura_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            tannaka_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannaka_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannaka_res["z_tannaka"]).astype(np.float64)

            beilinson_res = cls.compute_motivic_beilinson_flach_euler_coupling(p_vals.T)
            h_beilinson = np.atleast_1d(beilinson_res["h_beilinson"]).astype(np.float64)
            z_flach = np.atleast_1d(beilinson_res["z_flach"]).astype(np.float64)

            kolyvagin_res = cls.compute_motivic_kolyvagin_euler_system_coupling(p_vals.T)
            h_kolyvagin = np.atleast_1d(kolyvagin_res["h_kolyvagin"]).astype(np.float64)
            z_iwasawa = np.atleast_1d(kolyvagin_res["z_iwasawa"]).astype(np.float64)

            kato_res = cls.compute_motivic_kato_dual_exponential_coupling(p_vals.T)
            h_kato = np.atleast_1d(kato_res["h_kato"]).astype(np.float64)
            z_fontaine = np.atleast_1d(kato_res["z_fontaine"]).astype(np.float64)

            syntomic_res = cls.compute_motivic_syntomic_coupling(p_vals.T)
            h_syntomic = np.atleast_1d(syntomic_res["h_syntomic"]).astype(np.float64)
            z_coates_wiles = np.atleast_1d(syntomic_res["z_coates_wiles"]).astype(np.float64)

            tamagawa_res = cls.compute_motivic_tamagawa_bloch_kato_coupling(p_vals.T)
            h_tamagawa = np.atleast_1d(tamagawa_res["h_tamagawa"]).astype(np.float64)
            z_bloch_kato = np.atleast_1d(tamagawa_res["z_bloch_kato"]).astype(np.float64)

            bsd_res = cls.compute_motivic_bsd_gross_zagier_coupling(p_vals.T)
            h_bsd = np.atleast_1d(bsd_res["h_bsd"]).astype(np.float64)
            z_gross_zagier = np.atleast_1d(bsd_res["z_gross_zagier"]).astype(np.float64)

            sha_res = cls.compute_motivic_shafarevich_fontaine_mazur_coupling(p_vals.T)
            h_sha = np.atleast_1d(sha_res["h_sha"]).astype(np.float64)
            z_fontaine_mazur = np.atleast_1d(sha_res["z_fontaine_mazur"]).astype(np.float64)

            serre_res = cls.compute_motivic_serre_mazur_coupling(p_vals.T)
            h_serre = np.atleast_1d(serre_res["h_serre"]).astype(np.float64)
            z_mazur = np.atleast_1d(serre_res["z_mazur"]).astype(np.float64)

            wiles_res = cls.compute_motivic_wiles_taylor_kisin_coupling(p_vals.T)
            h_wiles = np.atleast_1d(wiles_res["h_wiles"]).astype(np.float64)
            z_kisin = np.atleast_1d(wiles_res["z_kisin"]).astype(np.float64)

            # Phase 38 (R1, Feature F171): Motivic Fargues-Fontaine Curve & Scholze v-Stack Local Langlands Coupler
            scholze_res = cls.compute_motivic_langlands_scholze_coupling(p_vals.T)
            h_scholze = np.atleast_1d(scholze_res["h_scholze"]).astype(np.float64)
            z_langlands = np.atleast_1d(scholze_res["z_langlands"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka
                       + 1.45 * h_beilinson * z_flach
                       + 1.50 * h_kolyvagin * z_iwasawa
                       + 1.55 * h_kato * z_fontaine
                       + 1.60 * h_syntomic * z_coates_wiles
                       + 1.65 * h_tamagawa * z_bloch_kato
                       + 1.70 * h_bsd * z_gross_zagier
                       + 1.75 * h_sha * z_fontaine_mazur
                       + 1.80 * h_serre * z_mazur
                       + 1.85 * h_wiles * z_kisin
                       + 1.90 * h_scholze * z_langlands) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 37:
            # Phase 37 (R1, Feature F167): Motivic Wiles Modularity & Taylor-Kisin Patching Coupler
            # + F163 Motivic Serre & Mazur + F159 Motivic Tate-Shafarevich & Fontaine-Mazur + F155 Motivic BSD & Gross-Zagier
            # + F151 Motivic Tamagawa Bloch-Kato + F147 Motivic Beilinson-Flach Syntomic + F143 Motivic Kato
            # + F139 Motivic Kolyvagin + F135 Motivic Beilinson-Flach + F131 Motivic Galois & Deligne Tannakian
            # + F127 Anabelian Grothendieck + F123 Perfectoid Shimura & Mochizuki IUT + F119 Non-Abelian Hodge
            # + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math
            # + F103 Derived Motivic + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT
            # + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_dag"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_dag"]).astype(np.float64)

            lurie_res = cls.compute_lurie_higher_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arith"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            shimura_res = cls.compute_perfectoid_shimura_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            tannaka_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannaka_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannaka_res["z_tannaka"]).astype(np.float64)

            beilinson_res = cls.compute_motivic_beilinson_flach_euler_coupling(p_vals.T)
            h_beilinson = np.atleast_1d(beilinson_res["h_beilinson"]).astype(np.float64)
            z_flach = np.atleast_1d(beilinson_res["z_flach"]).astype(np.float64)

            kolyvagin_res = cls.compute_motivic_kolyvagin_euler_system_coupling(p_vals.T)
            h_kolyvagin = np.atleast_1d(kolyvagin_res["h_kolyvagin"]).astype(np.float64)
            z_iwasawa = np.atleast_1d(kolyvagin_res["z_iwasawa"]).astype(np.float64)

            kato_res = cls.compute_motivic_kato_dual_exponential_coupling(p_vals.T)
            h_kato = np.atleast_1d(kato_res["h_kato"]).astype(np.float64)
            z_fontaine = np.atleast_1d(kato_res["z_fontaine"]).astype(np.float64)

            syntomic_res = cls.compute_motivic_syntomic_coupling(p_vals.T)
            h_syntomic = np.atleast_1d(syntomic_res["h_syntomic"]).astype(np.float64)
            z_coates_wiles = np.atleast_1d(syntomic_res["z_coates_wiles"]).astype(np.float64)

            tamagawa_res = cls.compute_motivic_tamagawa_bloch_kato_coupling(p_vals.T)
            h_tamagawa = np.atleast_1d(tamagawa_res["h_tamagawa"]).astype(np.float64)
            z_bloch_kato = np.atleast_1d(tamagawa_res["z_bloch_kato"]).astype(np.float64)

            bsd_res = cls.compute_motivic_bsd_gross_zagier_coupling(p_vals.T)
            h_bsd = np.atleast_1d(bsd_res["h_bsd"]).astype(np.float64)
            z_gross_zagier = np.atleast_1d(bsd_res["z_gross_zagier"]).astype(np.float64)

            sha_res = cls.compute_motivic_shafarevich_fontaine_mazur_coupling(p_vals.T)
            h_sha = np.atleast_1d(sha_res["h_sha"]).astype(np.float64)
            z_fontaine_mazur = np.atleast_1d(sha_res["z_fontaine_mazur"]).astype(np.float64)

            serre_res = cls.compute_motivic_serre_mazur_coupling(p_vals.T)
            h_serre = np.atleast_1d(serre_res["h_serre"]).astype(np.float64)
            z_mazur = np.atleast_1d(serre_res["z_mazur"]).astype(np.float64)

            # Phase 37 (R1, Feature F167): Motivic Wiles Modularity & Taylor-Kisin Patching Coupler
            wiles_res = cls.compute_motivic_wiles_taylor_kisin_coupling(p_vals.T)
            h_wiles = np.atleast_1d(wiles_res["h_wiles"]).astype(np.float64)
            z_kisin = np.atleast_1d(wiles_res["z_kisin"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka
                       + 1.45 * h_beilinson * z_flach
                       + 1.50 * h_kolyvagin * z_iwasawa
                       + 1.55 * h_kato * z_fontaine
                       + 1.60 * h_syntomic * z_coates_wiles
                       + 1.65 * h_tamagawa * z_bloch_kato
                       + 1.70 * h_bsd * z_gross_zagier
                       + 1.75 * h_sha * z_fontaine_mazur
                       + 1.80 * h_serre * z_mazur
                       + 1.85 * h_wiles * z_kisin) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 36:
            # Phase 36 (R1, Feature F163): Motivic Serre Modular Form & Mazur Eisenstein Ideal Coupler
            # + F159 Motivic Tate-Shafarevich & Fontaine-Mazur + F155 Motivic BSD & Gross-Zagier + F151 Motivic Tamagawa Bloch-Kato
            # + F147 Motivic Beilinson-Flach Syntomic + F143 Motivic Kato + F139 Motivic Kolyvagin + F135 Motivic Beilinson-Flach
            # + F131 Motivic Galois & Deligne Tannakian + F127 Anabelian Grothendieck + F123 Perfectoid Shimura & Mochizuki IUT
            # + F119 Non-Abelian Hodge + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math
            # + F103 Derived Motivic + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT
            # + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_dag"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_dag"]).astype(np.float64)

            lurie_res = cls.compute_lurie_higher_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arith"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            shimura_res = cls.compute_perfectoid_shimura_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            tannaka_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannaka_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannaka_res["z_tannaka"]).astype(np.float64)

            beilinson_res = cls.compute_motivic_beilinson_flach_euler_coupling(p_vals.T)
            h_beilinson = np.atleast_1d(beilinson_res["h_beilinson"]).astype(np.float64)
            z_flach = np.atleast_1d(beilinson_res["z_flach"]).astype(np.float64)

            kolyvagin_res = cls.compute_motivic_kolyvagin_euler_system_coupling(p_vals.T)
            h_kolyvagin = np.atleast_1d(kolyvagin_res["h_kolyvagin"]).astype(np.float64)
            z_iwasawa = np.atleast_1d(kolyvagin_res["z_iwasawa"]).astype(np.float64)

            kato_res = cls.compute_motivic_kato_dual_exponential_coupling(p_vals.T)
            h_kato = np.atleast_1d(kato_res["h_kato"]).astype(np.float64)
            z_fontaine = np.atleast_1d(kato_res["z_fontaine"]).astype(np.float64)

            syntomic_res = cls.compute_motivic_syntomic_coupling(p_vals.T)
            h_syntomic = np.atleast_1d(syntomic_res["h_syntomic"]).astype(np.float64)
            z_coates_wiles = np.atleast_1d(syntomic_res["z_coates_wiles"]).astype(np.float64)

            tamagawa_res = cls.compute_motivic_tamagawa_bloch_kato_coupling(p_vals.T)
            h_tamagawa = np.atleast_1d(tamagawa_res["h_tamagawa"]).astype(np.float64)
            z_bloch_kato = np.atleast_1d(tamagawa_res["z_bloch_kato"]).astype(np.float64)

            # Phase 34 (R1, Feature F155): Motivic BSD & Gross-Zagier Heegner Point Coupler
            bsd_res = cls.compute_motivic_bsd_gross_zagier_coupling(p_vals.T)
            h_bsd = np.atleast_1d(bsd_res["h_bsd"]).astype(np.float64)
            z_gross_zagier = np.atleast_1d(bsd_res["z_gross_zagier"]).astype(np.float64)

            # Phase 35 (R1, Feature F159): Motivic Tate-Shafarevich & Fontaine-Mazur Coupler
            sha_res = cls.compute_motivic_shafarevich_fontaine_mazur_coupling(p_vals.T)
            h_sha = np.atleast_1d(sha_res["h_sha"]).astype(np.float64)
            z_fontaine_mazur = np.atleast_1d(sha_res["z_fontaine_mazur"]).astype(np.float64)

            # Phase 36 (R1, Feature F163): Motivic Serre & Mazur Eisenstein Coupler
            serre_res = cls.compute_motivic_serre_mazur_coupling(p_vals.T)
            h_serre = np.atleast_1d(serre_res["h_serre"]).astype(np.float64)
            z_mazur = np.atleast_1d(serre_res["z_mazur"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka
                       + 1.45 * h_beilinson * z_flach
                       + 1.50 * h_kolyvagin * z_iwasawa
                       + 1.55 * h_kato * z_fontaine
                       + 1.60 * h_syntomic * z_coates_wiles
                       + 1.65 * h_tamagawa * z_bloch_kato
                       + 1.70 * h_bsd * z_gross_zagier
                       + 1.75 * h_sha * z_fontaine_mazur
                       + 1.80 * h_serre * z_mazur) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 35:
            # Phase 35 (R1, Feature F159): Motivic Tate-Shafarevich Group & Fontaine-Mazur Geometric Representation Coupler
            # + F155 Motivic BSD & Gross-Zagier + F151 Motivic Tamagawa Bloch-Kato + F147 Motivic Beilinson-Flach Syntomic
            # + F143 Motivic Kato + F139 Motivic Kolyvagin + F135 Motivic Beilinson-Flach + F131 Motivic Galois & Deligne Tannakian
            # + F127 Anabelian Grothendieck + F123 Perfectoid Shimura & Mochizuki IUT + F119 Non-Abelian Hodge
            # + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_dag"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_dag"]).astype(np.float64)

            lurie_res = cls.compute_lurie_higher_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arith"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            shimura_res = cls.compute_perfectoid_shimura_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            tannaka_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannaka_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannaka_res["z_tannaka"]).astype(np.float64)

            beilinson_res = cls.compute_motivic_beilinson_flach_euler_coupling(p_vals.T)
            h_beilinson = np.atleast_1d(beilinson_res["h_beilinson"]).astype(np.float64)
            z_flach = np.atleast_1d(beilinson_res["z_flach"]).astype(np.float64)

            kolyvagin_res = cls.compute_motivic_kolyvagin_euler_system_coupling(p_vals.T)
            h_kolyvagin = np.atleast_1d(kolyvagin_res["h_kolyvagin"]).astype(np.float64)
            z_iwasawa = np.atleast_1d(kolyvagin_res["z_iwasawa"]).astype(np.float64)

            kato_res = cls.compute_motivic_kato_dual_exponential_coupling(p_vals.T)
            h_kato = np.atleast_1d(kato_res["h_kato"]).astype(np.float64)
            z_fontaine = np.atleast_1d(kato_res["z_fontaine"]).astype(np.float64)

            syntomic_res = cls.compute_motivic_syntomic_coupling(p_vals.T)
            h_syntomic = np.atleast_1d(syntomic_res["h_syntomic"]).astype(np.float64)
            z_coates_wiles = np.atleast_1d(syntomic_res["z_coates_wiles"]).astype(np.float64)

            tamagawa_res = cls.compute_motivic_tamagawa_bloch_kato_coupling(p_vals.T)
            h_tamagawa = np.atleast_1d(tamagawa_res["h_tamagawa"]).astype(np.float64)
            z_bloch_kato = np.atleast_1d(tamagawa_res["z_bloch_kato"]).astype(np.float64)

            # Phase 34 (R1, Feature F155): Motivic BSD & Gross-Zagier Heegner Point Coupler
            bsd_res = cls.compute_motivic_bsd_gross_zagier_coupling(p_vals.T)
            h_bsd = np.atleast_1d(bsd_res["h_bsd"]).astype(np.float64)
            z_gross_zagier = np.atleast_1d(bsd_res["z_gross_zagier"]).astype(np.float64)

            # Phase 35 (R1, Feature F159): Motivic Tate-Shafarevich & Fontaine-Mazur Coupler
            sha_res = cls.compute_motivic_shafarevich_fontaine_mazur_coupling(p_vals.T)
            h_sha = np.atleast_1d(sha_res["h_sha"]).astype(np.float64)
            z_fontaine_mazur = np.atleast_1d(sha_res["z_fontaine_mazur"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka
                       + 1.45 * h_beilinson * z_flach
                       + 1.50 * h_kolyvagin * z_iwasawa
                       + 1.55 * h_kato * z_fontaine
                       + 1.60 * h_syntomic * z_coates_wiles
                       + 1.65 * h_tamagawa * z_bloch_kato
                       + 1.70 * h_bsd * z_gross_zagier
                       + 1.75 * h_sha * z_fontaine_mazur) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 34:
            # Phase 34 (R1, Feature F155): Motivic Birch-Swinnerton-Dyer (BSD) Conjecture & Gross-Zagier Heegner Point Coupler
            # + F151 Motivic Tamagawa Bloch-Kato + F147 Motivic Beilinson-Flach Syntomic + F143 Motivic Kato + F139 Motivic Kolyvagin
            # + F135 Motivic Beilinson-Flach + F131 Motivic Galois & Deligne Tannakian + F127 Anabelian Grothendieck + F123 Perfectoid Shimura & Mochizuki IUT
            # + F119 Non-Abelian Hodge + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_dag"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_dag"]).astype(np.float64)

            lurie_res = cls.compute_lurie_higher_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arith"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            shimura_res = cls.compute_perfectoid_shimura_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            tannaka_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannaka_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannaka_res["z_tannaka"]).astype(np.float64)

            beilinson_res = cls.compute_motivic_beilinson_flach_euler_coupling(p_vals.T)
            h_beilinson = np.atleast_1d(beilinson_res["h_beilinson"]).astype(np.float64)
            z_flach = np.atleast_1d(beilinson_res["z_flach"]).astype(np.float64)

            kolyvagin_res = cls.compute_motivic_kolyvagin_euler_system_coupling(p_vals.T)
            h_kolyvagin = np.atleast_1d(kolyvagin_res["h_kolyvagin"]).astype(np.float64)
            z_iwasawa = np.atleast_1d(kolyvagin_res["z_iwasawa"]).astype(np.float64)

            kato_res = cls.compute_motivic_kato_dual_exponential_coupling(p_vals.T)
            h_kato = np.atleast_1d(kato_res["h_kato"]).astype(np.float64)
            z_fontaine = np.atleast_1d(kato_res["z_fontaine"]).astype(np.float64)

            syntomic_res = cls.compute_motivic_syntomic_coupling(p_vals.T)
            h_syntomic = np.atleast_1d(syntomic_res["h_syntomic"]).astype(np.float64)
            z_coates_wiles = np.atleast_1d(syntomic_res["z_coates_wiles"]).astype(np.float64)

            tamagawa_res = cls.compute_motivic_tamagawa_bloch_kato_coupling(p_vals.T)
            h_tamagawa = np.atleast_1d(tamagawa_res["h_tamagawa"]).astype(np.float64)
            z_bloch_kato = np.atleast_1d(tamagawa_res["z_bloch_kato"]).astype(np.float64)

            # Phase 34 (R1, Feature F155): Motivic BSD & Gross-Zagier Heegner Point Coupler
            bsd_res = cls.compute_motivic_bsd_gross_zagier_coupling(p_vals.T)
            h_bsd = np.atleast_1d(bsd_res["h_bsd"]).astype(np.float64)
            z_gross_zagier = np.atleast_1d(bsd_res["z_gross_zagier"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka
                       + 1.45 * h_beilinson * z_flach
                       + 1.50 * h_kolyvagin * z_iwasawa
                       + 1.55 * h_kato * z_fontaine
                       + 1.60 * h_syntomic * z_coates_wiles
                       + 1.65 * h_tamagawa * z_bloch_kato
                       + 1.70 * h_bsd * z_gross_zagier) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 33:
            # Phase 33 (R1, Feature F151): Motivic Tamagawa Number Conjecture & Bloch-Kato Exponential Coupler
            # + F147 Motivic Beilinson-Flach Syntomic + F143 Motivic Kato + F139 Motivic Kolyvagin + F135 Motivic Beilinson-Flach
            # + F131 Motivic Galois & Deligne Tannakian + F127 Anabelian Grothendieck + F123 Perfectoid Shimura & Mochizuki IUT
            # + F119 Non-Abelian Hodge + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_dag"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_dag"]).astype(np.float64)

            lurie_res = cls.compute_lurie_higher_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arith"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            shimura_res = cls.compute_perfectoid_shimura_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            tannaka_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannaka_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannaka_res["z_tannaka"]).astype(np.float64)

            beilinson_res = cls.compute_motivic_beilinson_flach_euler_coupling(p_vals.T)
            h_beilinson = np.atleast_1d(beilinson_res["h_beilinson"]).astype(np.float64)
            z_flach = np.atleast_1d(beilinson_res["z_flach"]).astype(np.float64)

            kolyvagin_res = cls.compute_motivic_kolyvagin_euler_system_coupling(p_vals.T)
            h_kolyvagin = np.atleast_1d(kolyvagin_res["h_kolyvagin"]).astype(np.float64)
            z_iwasawa = np.atleast_1d(kolyvagin_res["z_iwasawa"]).astype(np.float64)

            kato_res = cls.compute_motivic_kato_dual_exponential_coupling(p_vals.T)
            h_kato = np.atleast_1d(kato_res["h_kato"]).astype(np.float64)
            z_fontaine = np.atleast_1d(kato_res["z_fontaine"]).astype(np.float64)

            syntomic_res = cls.compute_motivic_syntomic_coupling(p_vals.T)
            h_syntomic = np.atleast_1d(syntomic_res["h_syntomic"]).astype(np.float64)
            z_coates_wiles = np.atleast_1d(syntomic_res["z_coates_wiles"]).astype(np.float64)

            # Phase 33 (R1, Feature F151): Motivic Tamagawa Number Conjecture & Bloch-Kato Exponential Coupler
            tamagawa_res = cls.compute_motivic_tamagawa_bloch_kato_coupling(p_vals.T)
            h_tamagawa = np.atleast_1d(tamagawa_res["h_tamagawa"]).astype(np.float64)
            z_bloch_kato = np.atleast_1d(tamagawa_res["z_bloch_kato"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka
                       + 1.45 * h_beilinson * z_flach
                       + 1.50 * h_kolyvagin * z_iwasawa
                       + 1.55 * h_kato * z_fontaine
                       + 1.60 * h_syntomic * z_coates_wiles
                       + 1.65 * h_tamagawa * z_bloch_kato) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 32:
            # Phase 32 (R1, Feature F147): Motivic Beilinson-Flach Euler System & Perrin-Riou Coates-Wiles Syntomic Coupler
            # + F143 Motivic Kato + F139 Motivic Kolyvagin + F135 Motivic Beilinson-Flach + F131 Motivic Galois & Deligne Tannakian + F127 Anabelian Grothendieck + F123 Perfectoid Shimura & Mochizuki IUT
            # + F119 Non-Abelian Hodge + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_dag"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_dag"]).astype(np.float64)

            lurie_res = cls.compute_lurie_higher_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arith"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            shimura_res = cls.compute_perfectoid_shimura_iut_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            tannakian_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannakian_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannakian_res["z_tannaka"]).astype(np.float64)

            beilinson_res = cls.compute_motivic_beilinson_flach_coupling(p_vals.T)
            h_beilinson = np.atleast_1d(beilinson_res["h_beilinson"]).astype(np.float64)
            z_flach = np.atleast_1d(beilinson_res["z_flach"]).astype(np.float64)

            kolyvagin_res = cls.compute_motivic_kolyvagin_euler_system_coupling(p_vals.T)
            h_kolyvagin = np.atleast_1d(kolyvagin_res["h_kolyvagin"]).astype(np.float64)
            z_iwasawa = np.atleast_1d(kolyvagin_res["z_iwasawa"]).astype(np.float64)

            kato_res = cls.compute_motivic_kato_dual_exponential_coupling(p_vals.T)
            h_kato = np.atleast_1d(kato_res["h_kato"]).astype(np.float64)
            z_fontaine = np.atleast_1d(kato_res["z_fontaine"]).astype(np.float64)

            # Phase 32 (R1, Feature F147): Motivic Beilinson-Flach Euler System & Perrin-Riou Coates-Wiles Syntomic Coupler
            syntomic_res = cls.compute_motivic_syntomic_coupling(p_vals.T)
            h_syntomic = np.atleast_1d(syntomic_res["h_syntomic"]).astype(np.float64)
            z_coates_wiles = np.atleast_1d(syntomic_res["z_coates_wiles"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka
                       + 1.45 * h_beilinson * z_flach
                       + 1.50 * h_kolyvagin * z_iwasawa
                       + 1.55 * h_kato * z_fontaine
                       + 1.60 * h_syntomic * z_coates_wiles) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 31:
            # Phase 31 (R1, Feature F143): Motivic Kato Euler System & Fontaine-Perrin-Riou Dual Exponential Disentanglement
            # + F139 Motivic Kolyvagin + F135 Motivic Beilinson-Flach + F131 Motivic Galois & Deligne Tannakian + F127 Anabelian Grothendieck + F123 Perfectoid Shimura & Mochizuki IUT
            # + F119 Non-Abelian Hodge + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_dag"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_dag"]).astype(np.float64)

            lurie_res = cls.compute_lurie_higher_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arith"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            shimura_res = cls.compute_perfectoid_shimura_iut_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            tannakian_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannakian_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannakian_res["z_tannaka"]).astype(np.float64)

            beilinson_res = cls.compute_motivic_beilinson_flach_coupling(p_vals.T)
            h_beilinson = np.atleast_1d(beilinson_res["h_beilinson"]).astype(np.float64)
            z_flach = np.atleast_1d(beilinson_res["z_flach"]).astype(np.float64)

            kolyvagin_res = cls.compute_motivic_kolyvagin_euler_system_coupling(p_vals.T)
            h_kolyvagin = np.atleast_1d(kolyvagin_res["h_kolyvagin"]).astype(np.float64)
            z_iwasawa = np.atleast_1d(kolyvagin_res["z_iwasawa"]).astype(np.float64)

            # Phase 31 (R1, Feature F143): Motivic Kato Euler System & Fontaine-Perrin-Riou Coupler
            kato_res = cls.compute_motivic_kato_dual_exponential_coupling(p_vals.T)
            h_kato = np.atleast_1d(kato_res["h_kato"]).astype(np.float64)
            z_fontaine = np.atleast_1d(kato_res["z_fontaine"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka
                       + 1.45 * h_beilinson * z_flach
                       + 1.50 * h_kolyvagin * z_iwasawa
                       + 1.55 * h_kato * z_fontaine) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 30:
            # Phase 30 (R1, Feature F139): Motivic Kolyvagin Euler System & Iwasawa Main Conjecture Disentanglement
            # + F135 Motivic Beilinson-Flach + F131 Motivic Galois & Deligne Tannakian + F127 Anabelian Grothendieck + F123 Perfectoid Shimura & Mochizuki IUT
            # + F119 Non-Abelian Hodge + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arithmetic"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            shimura_res = cls.compute_perfectoid_shimura_iut_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            tannakian_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannakian_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannakian_res["z_tannaka"]).astype(np.float64)

            beilinson_res = cls.compute_motivic_beilinson_flach_coupling(p_vals.T)
            h_beilinson = np.atleast_1d(beilinson_res["h_beilinson"]).astype(np.float64)
            z_flach = np.atleast_1d(beilinson_res["z_flach"]).astype(np.float64)

            # Phase 30 (R1, Feature F139): Motivic Kolyvagin Euler System & Iwasawa Coupler
            kolyvagin_res = cls.compute_motivic_kolyvagin_euler_system_coupling(p_vals.T)
            h_kolyvagin = np.atleast_1d(kolyvagin_res["h_kolyvagin"]).astype(np.float64)
            z_iwasawa = np.atleast_1d(kolyvagin_res["z_iwasawa"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka
                       + 1.45 * h_beilinson * z_flach
                       + 1.50 * h_kolyvagin * z_iwasawa) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 29:
            # Phase 29 (R1, Feature F135): Motivic Beilinson-Flach Euler System Disentanglement
            # + F131 Motivic Galois & Deligne Tannakian + F127 Anabelian Grothendieck + F123 Perfectoid Shimura & Mochizuki IUT
            # + F119 Non-Abelian Hodge + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            # Phase 19 Lurie Coupler
            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            # Phase 20 Perfectoid Space & Prismatic Cohomology Coupler
            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            # Phase 21 Derived Motivic Homotopy Type Theory Coupler
            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            # Phase 22 Condensed Mathematics & Clausen-Scholze Analytic Geometry Coupler
            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            # Phase 23 (R1, Feature F111): Toposic Geometric Langlands & Derived Satake Equivalence Coupler
            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            # Phase 24 (R1, Feature F115): Derived Arithmetic Topology Coupler
            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arithmetic"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            # Phase 25 (R1, Feature F119): Non-Abelian Hodge Coupler
            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            # Phase 26 (R1, Feature F123): Perfectoid Shimura Variety & Mochizuki IUT Coupler
            shimura_res = cls.compute_perfectoid_shimura_iut_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            # Phase 27 (R1, Feature F127): Anabelian Geometry & Grothendieck Section Conjecture Coupler
            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            # Phase 28 (R1, Feature F131): Motivic Galois Group & Deligne Tannakian Coupler
            tannakian_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannakian_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannakian_res["z_tannaka"]).astype(np.float64)

            # Phase 29 (R1, Feature F135): Motivic Beilinson-Flach Euler System Coupler
            beilinson_res = cls.compute_motivic_beilinson_flach_coupling(p_vals.T)
            h_beilinson = np.atleast_1d(beilinson_res["h_beilinson"]).astype(np.float64)
            z_flach = np.atleast_1d(beilinson_res["z_flach"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka
                       + 1.45 * h_beilinson * z_flach) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 28:
            # Phase 28 (R1, Feature F131): Voevodsky Motivic Galois Group & Deligne Tannakian Disentanglement
            # + F127 Anabelian Grothendieck + F123 Perfectoid Shimura & Mochizuki IUT + F119 Non-Abelian Hodge + F115 Derived Arithmetic Topology
            # + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            # Phase 19 Lurie Coupler
            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            # Phase 20 Perfectoid Space & Prismatic Cohomology Coupler
            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            # Phase 21 Derived Motivic Homotopy Type Theory Coupler
            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            # Phase 22 Condensed Mathematics & Clausen-Scholze Analytic Geometry Coupler
            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            # Phase 23 (R1, Feature F111): Toposic Geometric Langlands & Derived Satake Equivalence Coupler
            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            # Phase 24 (R1, Feature F115): Derived Arithmetic Topology Coupler
            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arithmetic"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            # Phase 25 (R1, Feature F119): Non-Abelian Hodge Coupler
            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            # Phase 26 (R1, Feature F123): Perfectoid Shimura Variety & Mochizuki IUT Coupler
            shimura_res = cls.compute_perfectoid_shimura_iut_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            # Phase 27 (R1, Feature F127): Anabelian Geometry & Grothendieck Section Conjecture Coupler
            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            # Phase 28 (R1, Feature F131): Motivic Galois Group & Deligne Tannakian Coupler
            tannakian_res = cls.compute_motivic_galois_tannakian_coupling(p_vals.T)
            h_tannaka = np.atleast_1d(tannakian_res["h_tannaka"]).astype(np.float64)
            z_tannaka = np.atleast_1d(tannakian_res["z_tannaka"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian
                       + 1.40 * h_tannaka * z_tannaka) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 27:
            # Phase 27 (R1, Feature F127): Anabelian Geometry & Grothendieck Section Conjecture Disentanglement
            # + F123 Perfectoid Shimura & Mochizuki IUT + F119 Non-Abelian Hodge + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            # Phase 19 Lurie Coupler
            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            # Phase 20 Perfectoid Space & Prismatic Cohomology Coupler
            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            # Phase 21 Derived Motivic Homotopy Type Theory Coupler
            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            # Phase 22 Condensed Mathematics & Clausen-Scholze Analytic Geometry Coupler
            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            # Phase 23 (R1, Feature F111): Toposic Geometric Langlands & Derived Satake Equivalence Coupler
            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            # Phase 24 (R1, Feature F115): Derived Arithmetic Topology Coupler
            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arithmetic"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            # Phase 25 (R1, Feature F119): Non-Abelian Hodge Coupler
            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            # Phase 26 (R1, Feature F123): Perfectoid Shimura Variety & Mochizuki IUT Coupler
            shimura_res = cls.compute_perfectoid_shimura_iut_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            # Phase 27 (R1, Feature F127): Anabelian Geometry & Grothendieck Section Conjecture Coupler
            anabelian_res = cls.compute_anabelian_grothendieck_coupling(p_vals.T)
            h_anabelian = np.atleast_1d(anabelian_res["h_anabelian"]).astype(np.float64)
            z_anabelian = np.atleast_1d(anabelian_res["z_anabelian"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki
                       + 1.35 * h_anabelian * z_anabelian) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 26:
            # Phase 26 (R1, Feature F123): Perfectoid Shimura Variety & Mochizuki IUT Reconstruction Disentanglement
            # + F119 Non-Abelian Hodge + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            # Phase 19 Lurie Coupler
            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            # Phase 20 Perfectoid Space & Prismatic Cohomology Coupler
            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            # Phase 21 Derived Motivic Homotopy Type Theory Coupler
            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            # Phase 22 Condensed Mathematics & Clausen-Scholze Analytic Geometry Coupler
            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            # Phase 23 (R1, Feature F111): Toposic Geometric Langlands & Derived Satake Equivalence Coupler
            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            # Phase 24 (R1, Feature F115): Derived Arithmetic Topology Coupler
            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arithmetic"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            # Phase 25 (R1, Feature F119): Non-Abelian Hodge Coupler
            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            # Phase 26 (R1, Feature F123): Perfectoid Shimura Variety & Mochizuki IUT Coupler
            shimura_res = cls.compute_perfectoid_shimura_iut_coupling(p_vals.T)
            h_shimura = np.atleast_1d(shimura_res["h_shimura"]).astype(np.float64)
            z_mochizuki = np.atleast_1d(shimura_res["z_mochizuki"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson
                       + 1.25 * h_shimura * z_mochizuki) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 25:
            # Phase 25 (R1, Feature F119): Non-Abelian Hodge Theory & Deligne-Simpson Spectral Moduli Disentanglement
            # + F115 Derived Arithmetic Topology + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            # Phase 19 Lurie Coupler
            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            # Phase 20 Perfectoid Space & Prismatic Cohomology Coupler
            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            # Phase 21 Derived Motivic Homotopy Type Theory Coupler
            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            # Phase 22 Condensed Mathematics & Clausen-Scholze Analytic Geometry Coupler
            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            # Phase 23 (R1, Feature F111): Toposic Geometric Langlands & Derived Satake Equivalence Coupler
            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            # Phase 24 (R1, Feature F115): Derived Arithmetic Topology Coupler
            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arithmetic"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            # Phase 25 (R1, Feature F119): Non-Abelian Hodge Coupler
            hodge_res = cls.compute_non_abelian_hodge_coupling(p_vals.T)
            h_hodge = np.atleast_1d(hodge_res["h_hodge"]).astype(np.float64)
            z_simpson = np.atleast_1d(hodge_res["z_simpson"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral
                       + 1.15 * h_hodge * z_simpson) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 24:
            # Phase 24 (R1, Feature F115): Derived Arithmetic Topology & Étale-Motivic Spectral Homotopy Disentanglement
            # + F111 Toposic Geometric Langlands + F107 Condensed Math + F103 Derived Motivic + F99 Perfectoid Prismatic
            # + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills
            # + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            # Phase 19 Lurie Coupler
            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            # Phase 20 Perfectoid Space & Prismatic Cohomology Coupler
            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            # Phase 21 Derived Motivic Homotopy Type Theory Coupler
            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            # Phase 22 Condensed Mathematics & Clausen-Scholze Analytic Geometry Coupler
            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            # Phase 23 (R1, Feature F111): Toposic Geometric Langlands & Derived Satake Equivalence Coupler
            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            # Phase 24 (R1, Feature F115): Derived Arithmetic Topology Coupler
            arith_res = cls.compute_derived_arithmetic_topology_coupling(p_vals.T)
            h_arith = np.atleast_1d(arith_res["h_arithmetic"]).astype(np.float64)
            z_spectral = np.atleast_1d(arith_res["z_spectral"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake
                       + 1.05 * h_arith * z_spectral) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 23:
            # Phase 23 (R1, Feature F111): Toposic Geometric Langlands & Derived Satake Equivalence Disentanglement
            # + F107 Condensed Math + F103 Derived Motivic + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            # Phase 19 Lurie Coupler
            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            # Phase 20 Perfectoid Space & Prismatic Cohomology Coupler
            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            # Phase 21 Derived Motivic Homotopy Type Theory Coupler
            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            # Phase 22 Condensed Mathematics & Clausen-Scholze Analytic Geometry Coupler
            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            # Phase 23 (R1, Feature F111): Toposic Geometric Langlands & Derived Satake Equivalence Coupler
            langlands_res = cls.compute_toposic_geometric_langlands_coupling(p_vals.T)
            h_langlands = np.atleast_1d(langlands_res["h_langlands"]).astype(np.float64)
            z_satake = np.atleast_1d(langlands_res["z_satake"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed
                       + 0.95 * h_langlands * z_satake) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 22:
            # Phase 22 (R1, Feature F107): Condensed Mathematics & Clausen-Scholze Analytic Geometry Disentanglement
            # + F103 Derived Motivic + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            # Phase 19 Lurie Coupler
            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            # Phase 20 Perfectoid Space & Prismatic Cohomology Coupler
            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            # Phase 21 Derived Motivic Homotopy Type Theory Coupler
            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            # Phase 22 (R1, Feature F107): Condensed Mathematics & Clausen-Scholze Analytic Geometry Coupler
            condensed_res = cls.compute_condensed_analytic_geometry_coupling(p_vals.T)
            h_condensed = np.atleast_1d(condensed_res["h_condensed"]).astype(np.float64)
            z_condensed = np.atleast_1d(condensed_res["z_condensed"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic
                       + 0.85 * h_condensed * z_condensed) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 21:
            # Phase 21 (R1, Feature F103): Derived Motivic Homotopy Type Theory Disentanglement
            # + F99 Perfectoid Prismatic + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            # Phase 19 Lurie Coupler
            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            # Phase 20 Perfectoid Space & Prismatic Cohomology Coupler
            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            # Phase 21 Derived Motivic Homotopy Type Theory Coupler
            motivic_res = cls.compute_derived_motivic_homotopy_type_theory_coupling(p_vals.T)
            h_motivic = np.atleast_1d(motivic_res["h_motivic"]).astype(np.float64)
            z_motivic = np.atleast_1d(motivic_res["z_motivic"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism
                       + 0.75 * h_motivic * z_motivic) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 20:
            # Phase 20 (R1, Feature F99): Perfectoid Space & Prismatic Cohomology Disentanglement
            # + F95 Lurie Topos + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            # Phase 19 Lurie Coupler
            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            # Phase 20 Perfectoid Space & Prismatic Cohomology Coupler
            prism_res = cls.compute_perfectoid_prismatic_coupling(p_vals.T)
            h_prism = np.atleast_1d(prism_res["h_prism"]).astype(np.float64)
            z_prism = np.atleast_1d(prism_res["z_prism"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie + 0.65 * h_prism * z_prism) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 19:
            # Phase 19 (R1, Feature F95): Lurie ∞-Topos & Higher Category Theory Disentanglement
            # + F91 DAG + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            # Phase 19 Lurie Coupler
            lurie_res = cls.compute_lurie_infinity_topos_coupling(p_vals.T)
            h_lurie = np.atleast_1d(lurie_res["h_lurie"]).astype(np.float64)
            z_lurie = np.atleast_1d(lurie_res["z_lurie"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag
                       + 0.55 * h_lurie * z_lurie) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 18:
            # Phase 18 (R1, Feature F91): Derived Algebraic Geometry & Motivic Cohomology Disentanglement
            # + F87 HMS + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            # Phase 18 Derived Coupler
            dag_res = cls.compute_derived_algebraic_geometry_coupling(p_vals.T)
            h_dag = np.atleast_1d(dag_res["h_derived"]).astype(np.float64)
            z_dag = np.atleast_1d(dag_res["z_derived"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms + 0.45 * h_dag * z_dag) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 17:
            # Phase 17 (R1, Feature F87): Homological Mirror Symmetry (HMS) & Fukaya Category Disentanglement
            # + F83 Sheaf + F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            dp = np.diff(p_vals, axis=0)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            # Phase 17 HMS Coupler
            hms_res = cls.compute_homological_mirror_symmetry_coupling(p_vals.T)
            h_hms = np.atleast_1d(hms_res["h_hms"]).astype(np.float64)
            z_hms = np.atleast_1d(hms_res["z_hms"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0)
                       + 0.10 * h_gauge + 0.12 * h_cy + 0.16 * h_holo * z_topo + 0.20 * h_ncqft * z_index
                       + 0.26 * h_sheaf * z_sheaf + 0.35 * h_hms * z_hms) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 16:
            # Phase 16 (R1): Quantum Topos Sheaf Cohomology Factor Disentanglement
            # & F79 NCQFT + F75 AdS/CFT + F71 Calabi-Yau + F67 Non-Abelian SO(5) Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)  # Probability Simplex S^4

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            # Sobolev gradient smoothness across 5 pillars (Malliavin path regularity)
            dp = np.diff(p_vals, axis=0)  # shape (4, N)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            # McKean-Vlasov Mean-Field game decoupling factor across 5 pillars
            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            # F67: Non-Abelian SO(5) Yang-Mills Curvature and Stochastic Action Functional
            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            # F71: Superstring Calabi-Yau 6-Fold Holonomy SU(3) & Ricci-Flat Metric Tensor
            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            # F75: Holographic AdS/CFT Bulk-to-Boundary Duality & Non-Hermitian PT-Symmetric Topological Operator
            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            # F79: Non-Commutative Quantum Field Theory (NCQFT) Moyal-Weyl Star Product & Atiyah-Singer Index Invariant
            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            # Phase 16 (R1): Quantum Topos Sheaf Cohomology Factor Disentanglement
            sheaf_res = cls.compute_quantum_topos_sheaf_coupling(p_vals.T)
            h_sheaf = np.atleast_1d(sheaf_res["h_sheaf"]).astype(np.float64)
            z_sheaf = np.atleast_1d(sheaf_res["z_sheaf"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0) + 0.10 * h_gauge + 0.14 * h_cy + 0.18 * h_holo * z_topo + 0.22 * h_ncqft * z_index + 0.30 * h_sheaf * z_sheaf) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 15:
            # Feature F79: Non-Commutative Quantum Field Theory (NCQFT) Moyal-Weyl Star Product
            # & Atiyah-Singer Index Invariant Coupling + F75 AdS/CFT + F71 Calabi-Yau + F67 Non-Abelian SO(5) Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)  # Probability Simplex S^4

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            # Sobolev gradient smoothness across 5 pillars (Malliavin path regularity)
            dp = np.diff(p_vals, axis=0)  # shape (4, N)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            # McKean-Vlasov Mean-Field game decoupling factor across 5 pillars
            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            # F67: Non-Abelian SO(5) Yang-Mills Curvature and Stochastic Action Functional
            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            # F71: Superstring Calabi-Yau 6-Fold Holonomy SU(3) & Ricci-Flat Metric Tensor
            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            # F75: Holographic AdS/CFT Bulk-to-Boundary Duality & Non-Hermitian PT-Symmetric Topological Operator
            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            # F79: Non-Commutative Quantum Field Theory (NCQFT) Moyal-Weyl Star Product & Atiyah-Singer Index Invariant
            ncqft_res = cls.compute_ncqft_moyal_weyl_coupling(p_vals.T)
            h_ncqft = np.atleast_1d(ncqft_res["h_ncqft"]).astype(np.float64)
            z_index = np.atleast_1d(ncqft_res["z_index"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.10 * h_riemann + 0.06 * e_symplectic + 0.05 * m_stability + 0.05 * (m_mfg - 1.0) + 0.10 * h_gauge + 0.14 * h_cy + 0.18 * h_holo * z_topo + 0.25 * h_ncqft * z_index) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 14:
            # Feature F75: Holographic AdS/CFT Bulk-to-Boundary Duality & Non-Hermitian PT-Symmetric Topological Operator
            # + F71: Superstring Calabi-Yau 6-Fold Holonomy SU(3) + F67 Non-Abelian SO(5) Yang-Mills + MFG + Malliavin + Symplectic + Riemann
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)  # Probability Simplex S^4

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            # Sobolev gradient smoothness across 5 pillars (Malliavin path regularity)
            dp = np.diff(p_vals, axis=0)  # shape (4, N)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            # McKean-Vlasov Mean-Field game decoupling factor across 5 pillars
            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            # F67: Non-Abelian SO(5) Yang-Mills Curvature and Stochastic Action Functional
            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            # F71: Superstring Calabi-Yau 6-Fold Holonomy SU(3) & Ricci-Flat Metric Tensor
            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            # F75: Holographic AdS/CFT Bulk-to-Boundary Duality & Non-Hermitian PT-Symmetric Topological Operator
            holo_res = cls.compute_holographic_adscft_coupling(p_vals.T)
            h_holo = np.atleast_1d(holo_res["h_holo"]).astype(np.float64)
            z_topo = np.atleast_1d(holo_res["z_topo"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.12 * h_riemann + 0.08 * e_symplectic + 0.06 * m_stability + 0.06 * (m_mfg - 1.0) + 0.12 * h_gauge + 0.16 * h_cy + 0.22 * h_holo * z_topo) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 13:
            # Feature F71: Superstring Calabi-Yau 6-Fold Holonomy SU(3) & Ricci-Flat Metric Tensor
            # + F67: Non-Abelian SO(5) Yang-Mills Curvature + McKean-Vlasov MFG + Malliavin Sobolev + Symplectic Hamiltonian + Riemannian Geodesics
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)  # Probability Simplex S^4

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            # Sobolev gradient smoothness across 5 pillars (Malliavin path regularity)
            dp = np.diff(p_vals, axis=0)  # shape (4, N)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            # McKean-Vlasov Mean-Field game decoupling factor across 5 pillars
            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            # F67: Non-Abelian SO(5) Yang-Mills Curvature and Stochastic Action Functional
            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            # F71: Superstring Calabi-Yau 6-Fold Holonomy SU(3) & Ricci-Flat Metric Tensor
            cy_res = cls.compute_calabi_yau_holonomy_coupling(p_vals.T)
            h_cy = np.atleast_1d(cy_res["h_cy"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.14 * h_riemann + 0.10 * e_symplectic + 0.08 * m_stability + 0.08 * (m_mfg - 1.0) + 0.14 * h_gauge + 0.18 * h_cy) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 12:
            # Feature F67: Non-Abelian SO(5) Yang-Mills Curvature Tensor & Stochastic Action Functional
            # + McKean-Vlasov Mean-Field Coupling + Malliavin Sobolev Stability + Symplectic Hamiltonian + Riemannian Geodesics
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)  # Probability Simplex S^4

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            # Sobolev gradient smoothness across 5 pillars (Malliavin path regularity)
            dp = np.diff(p_vals, axis=0)  # shape (4, N)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            # McKean-Vlasov Mean-Field game decoupling factor across 5 pillars
            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            # F67: Non-Abelian SO(5) Yang-Mills Curvature and Stochastic Action Functional
            gauge_res = cls.compute_non_abelian_gauge_curvature(p_vals.T)
            h_gauge = np.atleast_1d(gauge_res["h_gauge"]).astype(np.float64)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.16 * h_riemann + 0.12 * e_symplectic + 0.08 * m_stability + 0.10 * (m_mfg - 1.0) + 0.16 * h_gauge) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 11:
            # Feature F63/F64.1: McKean-Vlasov Mean-Field Coupling + Malliavin Sobolev Stability + Symplectic Hamiltonian + Riemannian Geodesics
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)  # Probability Simplex S^4

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.50 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            # Sobolev gradient smoothness across 5 pillars (Malliavin path regularity)
            dp = np.diff(p_vals, axis=0)  # shape (4, N)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            # McKean-Vlasov Mean-Field game decoupling factor across 5 pillars
            mfg_res = cls.compute_mckean_vlasov_mean_field_coupling(p_vals.T)
            m_mfg = float(np.mean(mfg_res["decoupling_alpha_boost"]))

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.18 * h_riemann + 0.14 * e_symplectic + 0.10 * m_stability + 0.12 * (m_mfg - 1.0)) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 10:
            # Feature F59/F60.1: Malliavin Calculus Sobolev Stability + Symplectic Hamiltonian + Riemannian Geodesics
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)  # Probability Simplex S^4

            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)
            h_riemann = np.exp(-2.40 * np.square(d_riemann))

            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            # Sobolev gradient smoothness across 5 pillars (Malliavin path regularity)
            dp = np.diff(p_vals, axis=0)  # shape (4, N)
            sobolev_norm = np.sum(np.square(dp), axis=0)
            m_stability = np.exp(-1.80 * sobolev_norm)

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.20 * h_riemann + 0.16 * e_symplectic + 0.12 * m_stability) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 9:
            # Feature F55.1: Symplectic Hamiltonian Energy Conservation & Riemannian Geodesics
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)  # Probability Simplex S^4

            # Bhattacharyya Affinity BC(p, p0) with uninformative prior p0 = 0.20
            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)  # Fisher-Rao geodesic arc distance on S^4
            h_riemann = np.exp(-2.40 * np.square(d_riemann))

            # Hamiltonian Phase-Space Kinetic and Potential Energy
            # q: valuation & network position, p: momentum & flow momentum
            q_disp = np.array([p_val.values, p_net.values])
            p_flow_mom = np.array([p_mom.values, p_flow.values, p_cat.values])
            v_potential = 0.5 * (1.5 * np.square(q_disp[0]) + 1.2 * np.square(q_disp[1]))
            t_kinetic = 0.5 * (1.2 * np.square(p_flow_mom[0]) + 1.0 * np.square(p_flow_mom[1]) + 0.8 * np.square(p_flow_mom[2]))
            hamiltonian = t_kinetic + v_potential
            e_symplectic = np.exp(-np.square(hamiltonian - 0.45) / (2.0 * (0.25 ** 2)))

            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + (0.22 * h_riemann + 0.18 * e_symplectic) * (p_mean > 0.35).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 8:
            # Feature F51.1: Information Geometry Riemannian Geodesic 5-Pillar Synergy
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])  # shape (5, N)
            p_sum = np.sum(p_vals, axis=0, keepdims=True)
            p_norm = (p_vals + 1e-6) / (p_sum + 5e-6)  # Probability Simplex S^4

            # Bhattacharyya Affinity BC(p, p0) with uninformative prior p0 = 0.20
            bc = np.sum(np.sqrt(0.20 * p_norm), axis=0)
            bc_clipped = np.clip(bc, 0.0, 1.0)
            d_riemann = np.arccos(bc_clipped)  # Fisher-Rao geodesic arc distance on S^4

            h_riemann = np.exp(-2.40 * np.square(d_riemann))
            p_mean = np.mean(p_vals, axis=0)
            harmony_factor = pd.Series(
                1.0 + 0.30 * h_riemann * (p_mean > 0.38).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        elif version >= 7:
            p_vals = np.array([p_val.values, p_mom.values, p_flow.values, p_cat.values, p_net.values])
            p_mean = np.mean(p_vals, axis=0)
            p_std = np.std(p_vals, axis=0)
            cv_p = p_std / (p_mean + 1e-4)
            cv_clipped = np.clip(cv_p, 0.0, 2.0)
            h_pillar = np.exp(-1.20 * np.square(cv_clipped))
            harmony_factor = pd.Series(
                1.0 + 0.25 * h_pillar * (p_mean > 0.40).astype(float),
                index=scores_df.index
            )
            total_confluence = raw_confluence * harmony_factor
        else:
            total_confluence = raw_confluence

        if max_cap is not None:
            eff_cap = float(max_cap)
        elif regime_adaptive_cap:
            eff_cap = float(reg_cap)
        else:
            eff_cap = 0.100

        synergy_multiplier = 1.0 + total_confluence.clip(0.0, eff_cap)
        return synergy_multiplier
