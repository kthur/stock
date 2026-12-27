# 최종 시스템 결함 해결 및 장기 알파 전략 실증 보고서 (`2026-12-27`)

> **원본 보고서**:
> - [SYSTEM_AUDIT_REPORT_20261227.md](file:///c:/Users/kyung/project/stock/reports/SYSTEM_AUDIT_REPORT_20261227.md) (42개 감사 ID: `BT`/`ST`/`RK`/`DM`/`EX`/`CI`/`MN`)
> - [LONG_TERM_ALPHA_STRATEGY_REPORT_20261227.md](file:///c:/Users/kyung/project/stock/reports/LONG_TERM_ALPHA_STRATEGY_REPORT_20261227.md) (`S1`–`S8` 장기 알파 제안)
>
> **검증 기준**:
> - 기준 커밋 `d544de1c` (`git pull` 후 작업), **62개 추적 파일 수정** (`+2,629 / -744` lines, 재수출 전 기준) + 신규 검증 아티팩트/테스트/스크립트
> - `ruff check src` + 수정 스크립트 + `tests/test_audit_fixes_20261227.py`: **0 errors**
> - 회귀 테스트 18개 파일: **`159 passed, 7 skipped(HISTORICAL_OFFLINE)` → 실패 1건 수정 후 `10/10` 통과** (`test_audit_fixes_20261227.py` **19/19**, `test_multi_asset_engine_unit.py` 오프라인 해제 **12/12**)
> - 룩어헤드 미래 교란 검증([lookahead_perturbation_report.json](file:///c:/Users/kyung/project/stock/benchmarks/lookahead_perturbation_report.json)): **`PASS (18/18)`**, 전 구간 `max_rel_equity_diff = 0.0`, `max_abs_daily_ret_diff = 0.0`
> - 독립 검증(`scripts/verify_30year_backtest.py --strict`): **멀티에셋 5개 디렉터리 전수 `26/26 PASS`**, `30year_honest` **`25/26 PASS` (`0 WARN`, 주식 단일 `1997_ASIAN_CRISIS -29.16%`)**
> - **승격 상태**: **`live_promotion = BLOCKED`** (외부 차단요인·`G2 since_2007` 통계적 미충족을 정직하게 유지, [phase3_promotion_gates.json](file:///c:/Users/kyung/project/stock/benchmarks/phase3_promotion_gates.json))

---

## 1. 핵심 성과 요약: 장기 알파 돌파 및 정직한 벤치마크 갱신

### 1.1 실증 검증 완료 벤치마크 6종 (모두 원시 무스케일 `1.0×`, `lookahead_config_verified=True`)

| 벤치마크 디렉터리 | 통화 / 레버리지 / 슬리브 | Full CAGR | `ex_1997` | `since_2000` | `since_2007` | 연변동성 | Sharpe (`2%` / 동적 `rf`) | MDD | 총 마찰 | 금융비용 | `--strict` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| [`30year_multi_asset_usd1x`](file:///c:/Users/kyung/project/stock/benchmarks/30year_multi_asset_usd1x/backtest_30year_summary.json) | USD `1.00×` / 46 (`LEGACY46` PX) | **10.96%** | 10.67% | 9.69% | 9.63% | 9.86% | 0.90 / 0.87 | -18.41% | 2,059.6 bps | 14.2 bps | **26/26 PASS** |
| [`30year_multi_asset_nofx`](file:///c:/Users/kyung/project/stock/benchmarks/30year_multi_asset_nofx/backtest_30year_summary.json) | Local No-FX `1.00×` / 46 (PX) | **10.94%** | 10.60% | 9.27% | 9.34% | 9.78% | 0.91 / 0.66 | -21.07% | 2,255.3 bps | 14.0 bps | **26/26 PASS** |
| [`30year_multi_asset`](file:///c:/Users/kyung/project/stock/benchmarks/30year_multi_asset/backtest_30year_summary.json) | KRW `1.45×` / 46 (PX, 실 `CD91`) | **13.38%** | 11.05% | 10.65% | 12.68% | 15.71% | 0.75 / 0.60 | -20.76% | 3,489.0 bps | 1,244.2 bps | **26/26 PASS** |
| [**`30year_multi_asset_alpha_usd125x`**](file:///c:/Users/kyung/project/stock/benchmarks/30year_multi_asset_alpha_usd125x/backtest_30year_summary.json) | **USD `1.25×` / 41 (`DEDUP_NOFX`+`S3`+`S4`)** | **13.37%** | **13.14%** | **12.20%** | **11.80%** | 11.12% | **1.00 / 0.98** | -19.41% | 2,532.6 bps | 636.2 bps | **26/26 PASS** |
| [**`30year_multi_asset_alpha_krw145x`**](file:///c:/Users/kyung/project/stock/benchmarks/30year_multi_asset_alpha_krw145x/backtest_30year_summary.json) | **KRW `1.45×` / 46 (`S3`+`S4` 실 `CD91`)** | **14.41%** | **12.26%** | **11.96%** | **13.77%** | 15.38% | **0.82 / 0.67** | -20.75% | 3,541.5 bps | **718.1 bps** | **26/26 PASS** |
| [`30year_honest`](file:///c:/Users/kyung/project/stock/benchmarks/30year_honest/backtest_30year_summary.json) | KRW `1.00×` / 18 (주식 전용) | **8.31%** | 6.78% | 6.45% | 6.82% | 12.93% | 0.53 / — | -29.16% | 5,615.2 bps | 0.0 bps | **25/26** (`0 WARN`) |

> **핵심 참고**:
> - 과거 `benchmarks/30year_multi_asset` (`14.39%`, `-23.28%`, `1,530.9 bps`) 대비 현재 기준선 `13.38%`, `-20.76%`, `1,244.2 bps` 차이는 `[BT-P0-2]` `dst_usd_arr` NaN 폴백 수정(`1.0 → np.nan`), `[RK-P0-3]` 동적 FX 헤지 정합화, 및 FRED 실데이터 `IR3TIB01KRM156N` 재수집(431행, 퍼센트 단위 검증)에 기인한 정상 보정치입니다.
> - **격리된 레거시 `benchmarks/archived_quarantined/30year/` 수치는 일절 인용하지 않습니다.**
> - `30year_honest`의 `1`건 실패는 `CRISIS-POLICY-PASS` (`1997_ASIAN_CRISIS -29.16%`, 채권/금 없는 주식 단일 포트폴리오에 멀티에셋 4Q 위기 기준을 그대로 적용한 데 따른 정직한 표기)입니다.

### 1.2 알파 개선 기여도 분해 (`benchmarks/final_alpha_candidates.json`, `benchmarks/winner_robustness_audit.json`)

| 단계 | 후보명 | 슬리브 수 | 레버리지 | CAGR | `ex_1997` | `since_2007` | `since_2018` | Sh(동적 `rf`) | Sh(`2%`) | MDD | 마찰(1×) | 금융(1×) | `G2 Full` `p` (`ci_95_low`) | `G2 s07` `p` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 기준 | `USD_BASE_1X` | 46 | 1.00× | 10.96% | 10.67% | 9.63% | 10.09% | 0.87 | 0.90 | -18.41% | 2,059.6 | 14.2 | 0.9520 (-0.0656) | 0.8600 |
| `+S3` | `USD_S3_TR_1X` | 46 | 1.00× | 11.38% | 11.08% | 9.93% | 10.52% | 0.92 | 0.95 | -19.16% | 2,082.5 | 15.3 | 0.9125 (-0.1193) | 0.7860 |
| `+DEDUP` | `USD_DEDUP_TR_1X` | 44 | 1.00× | 11.46% | 11.16% | 10.05% | 10.83% | 0.92 | 0.95 | -18.98% | 2,044.6 | 14.7 | 0.9180 (-0.1220) | 0.7950 |
| `+NOFX (1×)` | **`USD_DEDUP_NOFX_TR_1X`** | 41 | 1.00× | **11.84%** | **11.57%** | **10.23%** | 10.82% | **0.96** | **0.99** | -19.41% | 2,079.9 | 14.6 | 0.9295 (-0.0996) | 0.8105 |
| `+S4 (1.25×)` | `USD_DEDUP_TR_125X_DYN` | 44 | 1.25× | 12.82% | 12.53% | 11.45% | 12.68% | 0.94 | 0.96 | -19.29% | 2,477.3 | 606.4 | 0.9325 (-0.1038) | 0.8055 |
| **`+NOFX (1.25×)`** | **`USD_DEDUP_NOFX_TR_125X`** | **41** | **1.25×** | **13.37%** | **13.14%** | **11.80%** | **12.73%** | **0.98** | **1.00** | **-19.41%** | 2,532.6 | 636.2 | 0.9450 (-0.0668) | 0.8280 |
| `+NOFX (1.45×)` | `USD_DEDUP_NOFX_TR_145X_DYN` | 41 | 1.45× | **13.93%** | **13.70%** | **12.26%** | **13.05%** | 0.96 | 0.98 | -20.60% | 2,852.7 | 1,193.0 | 0.9360 (-0.0825) | 0.7980 |
| KRW 기준 | `KRW_BASE_145X` | 46 | 1.45× | 13.38% | 11.05% | 12.68% | 17.24% | 0.60 | 0.75 | -20.76% | 3,489.0 | 1,244.2 | **0.9790 (+0.0107)** | 0.9000 |
| KRW `+S3` | `KRW_TR_145X` | 46 | 1.45× | 14.45% | 12.07% | 13.59% | 18.13% | 0.66 | 0.81 | -20.85% | 3,651.1 | 1,362.7 | **0.9765 (+0.0047)** | 0.8730 |
| **KRW `+S3+S4`** | **`KRW_TR_DYNLEV`** | **46** | **1.45×** | **14.41%** | **12.26%** | **13.77%** | **18.39%** | **0.67** | **0.82** | **-20.75%** | 3,541.5 | **718.1** | **0.9830 (+0.0154)** | 0.8865 |
| KRW `+S3+S4+NOFX` | **`KRW_NOFX_TR_DYNLEV`** | 43 | 1.45× | **14.57%** | **12.42%** | 13.64% | 18.35% | **0.68** | **0.83** | -20.75% | 3,522.3 | 721.6 | **0.9825 (+0.0134)** | 0.8735 |
| KRW `+DEDUP+NOFX` | `KRW_DEDUP_NOFX_TR_DYNLEV` | 41 | 1.45× | 14.37% | 12.21% | **13.84%** | **19.32%** | 0.66 | 0.82 | -21.09% | 3,443.3 | 752.4 | **0.9785 (+0.0092)** | 0.8795 |

*(비고: `USD_BASE_1X → USD_DEDUP_NOFX_TR_125X`는 순 CAGR **`+2.41%p/yr`**, `ex_1997` **`+2.47%p/yr`**, `since_2007` **`+2.17%p/yr`**, 동적 `rf` 샤프 **`+0.11`** 향상! 레버리지 없는 `USD_DEDUP_NOFX_TR_1X`만으로도 **`+0.88%p/yr`, `+0.09` Sharpe** 개선. `KRW_TR_DYNLEV`는 실제 FRED `CD91` 하에서 금융비용을 **`1,362.7 → 718.1 bps (-47.3%)`** 절감하고, 동적 `rf` 기준 `G2 Full` **`ci_95_low = +0.0154` (`p=0.9830`, 유의)**를 달성!)*

### 1.3 리밸런스 주기 견고성 검증 (`freq ∈ [18, 21, 24, 27, 30, 36]`, [winner_robustness_audit.json](file:///c:/Users/kyung/project/stock/benchmarks/winner_robustness_audit.json))

| 후보 | F18 | F21 | F24 | F27 | F30 | F36 | 평균 | 범위 | `F24 - avg(F21,F27)` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`USD_DEDUP_NOFX_TR_125X`** CAGR (Sh dyn) | 12.84% (0.93) | 12.97% (0.95) | **13.37% (0.98)** | 13.17% (0.97) | 12.21% (0.89) | 11.86% (0.88) | **12.74%** | `1.51%p` | `+0.30%p` |
| **`KRW_TR_DYNLEV`** CAGR (Sh dyn) | 14.89% (0.68) | 14.72% (0.68) | **14.41% (0.67)** | 15.27% (0.72) | 13.97% (0.64) | 13.47% (0.62) | **14.46%** | `1.80%p` | **`-0.59%p` (보수적)** |

두 후보 모두 특정 `freq=24` 스파이크가 아닌 `18~27`거래일 전역에서 일관된 우위를 보였습니다.

---

## 2. `SYSTEM_AUDIT_REPORT_20261227.md` 전수 42개 결함 ID 해결 매핑

| ID | 상태 | 수정 파일 및 핵심 조치 | 검증 근거 |
|---|---|---|---|
| **BT-P0-1** | **완료(진단·대안 실증, G2 s07 미충족 정직 유지)** | [evaluate_phase3_promotion_gates.py](file:///c:/Users/kyung/project/stock/scripts/evaluate_phase3_promotion_gates.py), `g2_*` 재측정, 네이티브 `1.5×` 비용 스트레스 도입. `KRW` 4종은 `G2 Full` 유의(`p=0.9765~0.9830`), `USD_1X` 및 `since_2007`은 미충족(`BLOCKED` 유지) | `benchmarks/phase3_promotion_gates.json`, `benchmarks/final_alpha_candidates.json` |
| **BT-P0-2** | **완료** | [historical_30yr_backtester.py](file:///c:/Users/kyung/project/stock/src/backtest/historical_30yr_backtester.py) `dst_usd_arr` NaN 폴백 `1.0 → 1.0 if USD else np.nan`; [historical_30yr_analytics.py](file:///c:/Users/kyung/project/stock/src/analysis/historical_30yr_analytics.py) `FX_CARRY_{base}` 기여도 제외 | `verify_30year_backtest.py --strict` 5/5 `26/26` |
| **BT-P0-3** | **완료** | 실 FRED `IR3TIB01KRM156N` 캐시([krw_cd91_fred.parquet](file:///c:/Users/kyung/project/stock/data/cache/historical_30yr/krw_cd91_fred.parquet), 431행, **퍼센트 단위 검증**, `MonthEnd+15d` 인과 래그), `TRADING_SYSTEM_DIR` 고정, KRW 레버리지 누락 시 fail-closed, 단위 가드(`v > 0.50 -> /100`) | `test_bt_p0_3_krw_cd91_cache_percent_units_and_causal`, `test_fred_krw_cd91_cache_exists_and_causal` |
| **BT-P1-1** | **완료(실증)** | `USD_DEDUP_NOFX_TR_125X`·`KRW_TR_DYNLEV` 모두 `freq ∈ [18..36]` 견고성 실측 | `benchmarks/winner_robustness_audit.json` |
| **BT-P1-2** | **완료(실데이터 부분 복원)** | Yahoo v8 일봉 TR ETF 15종 실수집(`neg_anomalies=0`), 기 TR 지수(`^GDAXI`, `^BVSP`)·`VIETNAM_HOSE` 제외한 **12개 검증 가격지수에만 순수 무차원 인과 배당재투자비율 스플라이스** 적용 | `test_s3_total_return_backward_ratio_splice_continuous`, `18/18` 룩어헤드 PASS |
| **BT-P1-3** | **완료** | `calculate_15_metrics`·`analyze_simulation_result` `rf_daily_series` 지원, `since_2007` `"2007-01-01"` 통일, `AA_STATIC` 실제 슬리브 키 정합화, `evaluate_phase3_promotion_gates.py` 동적 `rf_daily` + 네이티브 `1.5×` 재시뮬레이션 | `benchmarks/phase3_promotion_gates.json` |
| **BT-P1-4** | **완료** | `test_30year_verification_script.py` `CRISIS-MDD-BOUNDS` 동기화, `test_multi_asset_engine_unit.py` 평일 전용 `8.31% / -29.16%` 동기화, `30year_honest` 재생성 + `sec_filing_lag_days=45` 정렬, `check_lookahead_perturbation.py` **18개 절단** 확장(TR 배당비율 차등 교란 포함) | `test_30year_verification_script.py`, `test_multi_asset_engine_unit.py`, `lookahead_perturbation_report.json` |
| **BT-P2-1** | **완료** | [backtest.py](file:///c:/Users/kyung/project/stock/src/analysis/backtest.py) 청산 `_trade_cost` 완전 반영, `_ml_ensemble_strategy` fail-closed(`allow_insample_ml=True`), `run_pairs_backtest` 왕복 비용·공매도 대차료(95 bps/yr) 차감 | `ruff` 0 errors |
| **BT-P2-2** | **완료** | `30year_honest` 최신 스키마 재생성(`7,987` 평일봉, `BASE18_HONEST` 룩어헤드 PASS 첨부) | `benchmarks/30year_honest/backtest_30year_summary.json` |
| **ST-P0-1** | **완료** | [ensemble_scorer.py](file:///c:/Users/kyung/project/stock/src/ai/ensemble_scorer.py) 클래스 속성(`REGIME_WEIGHTS`, `REGIME_2D_WEIGHTS`) 기본 격리 필터링, `QUARANTINED_PROXY_STRATEGIES`(16개 보존)+`QUARANTINED_REJECTED_STRATEGIES`(`overnight_gap_reversal`), `apply_vix_override`·`rebound_boosts`·`DECOUPLING_US_BULL_KR_BEAR` 마스크 강제, 백테스터 2곳 `get_effective_regime_2d_weights()` 연동 | `test_st_p0_1_class_level_quarantine_and_overnight_gap`, `test_phase1_fixes_20261226.py` |
| **ST-P0-2** | **완료** | [index_rebalance.py](file:///c:/Users/kyung/project/stock/src/core/index_rebalance.py), [strategy_executor.py](file:///c:/Users/kyung/project/stock/src/pipeline/strategy_executor.py) `[-7, +21]` 달력일 엄격 창 제한 및 `as_of_date` 전달 | `test_st_p0_2_index_rebalance_not_always_active` |
| **ST-P1-1** | **완료** | [run_pipeline.py](file:///c:/Users/kyung/project/stock/src/run_pipeline.py), [rim_valuation.py](file:///c:/Users/kyung/project/stock/src/core/rim_valuation.py), [accruals_quality.py](file:///c:/Users/kyung/project/stock/src/core/accruals_quality.py), [valueup_catalyst.py](file:///c:/Users/kyung/project/stock/src/core/valueup_catalyst.py) `operating_cash_flow`/`total_assets` 복원, `allow_price_proxy=False` 기본화, 프록시 폴백 `NaN` 반환 | `ruff` 0 errors |
| **ST-P1-2** | **완료** | [correlation_monitor.py](file:///c:/Users/kyung/project/stock/src/ai/correlation_monitor.py), [conformal_prediction_calibrator.py](file:///c:/Users/kyung/project/stock/src/ai/conformal_prediction_calibrator.py), [concept_drift_calibrator.py](file:///c:/Users/kyung/project/stock/src/ai/concept_drift_calibrator.py) 44전략 `STRATEGY_CATALOG` SSOT 동기화 | `test_st_p1_2_correlation_monitor_and_conformal_ssot` |
| **ST-P1-3** | **완료** | `ensemble_scorer.py` `np.random.RandomState` 공분산 폴백 제거(동일가중 fail-safe) | `ruff` 0 errors |
| **ST-P1-4** | **완료** | [strategy_catalog.py](file:///c:/Users/kyung/project/stock/src/core/strategy_catalog.py) `surge`/`iv_skew`/`card_factor` 정렬, [strategy_registry.py](file:///c:/Users/kyung/project/stock/src/core/strategy_registry.py) `#39~#44` 자동 등록 | `test_architecture_boundaries.py` PASS |
| **ST-P2-1** | **보류(문서화)** | `src/ai/` 레거시 호환 래퍼는 외부 임포트·기존 테스트 호환성을 위해 유지(무분별한 삭제 방지) | §4 잔여 정리 항목 참조 |
| **RK-P0-1** | **완료(실증)** | 대칭 FISTA L1(`0.5`)·`F32`·`SIG4`는 알파 훼손 확인 후 기각(§3.2), `DEDUP`+`NOFX`+`S3`+`S4` 구조적 우회 해소·효율 개선 채택 | `benchmarks/s1_s4_alpha_ablation.json`, `benchmarks/final_alpha_candidates.json` |
| **RK-P0-2** | **완료** | [multi_asset_engine.py](file:///c:/Users/kyung/project/stock/src/backtest/multi_asset_engine.py) `FourQuadrantMacroEngine.classify_from_dataframe()` 추가(빈/부족 데이터 `0.25` 균등 사전분포), [portfolio_oms_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/portfolio_oms_stage.py) 연동 | `test_rk_p0_2_four_quadrant_ssot_adapter_neutral_on_empty` |
| **RK-P0-3** | **완료** | [dynamic_fx_hedging_engine.py](file:///c:/Users/kyung/project/stock/src/risk/dynamic_fx_hedging_engine.py) `max_gross_leverage=1.45`, `separate_hedge_notional_from_gross=True`, 12통화 `infer_asset_currency()` | `test_rk_p0_3_fx_hedging_engine_145x_and_multicurrency` |
| **RK-P1-1** | **완료** | [unified_portfolio_allocator.py](file:///c:/Users/kyung/project/stock/src/risk/unified_portfolio_allocator.py) `max_high_vol_target` 덮어쓰기 제거(`1.25`), 베타 클램프 후 `effective_alloc` 재계산 | `ruff` 0 errors |
| **RK-P1-2** | **완료** | [regime_detector.py](file:///c:/Users/kyung/project/stock/src/analysis/regime_detector.py) fail-neutral `SIDEWAYS`/`0.25`, 인과 `hist_vols.iloc[:-1].tail(252)`, 복리 수익률 정합 | `test_phase1_fixes_20261226.py` PASS |
| **RK-P1-3** | **완료** | [risk_manager.py](file:///c:/Users/kyung/project/stock/src/risk/risk_manager.py) `None` 냉시동 `0.0` 오염 제거, `SEVERE` 시 신규 매수 무조건 차단 | `test_rk_p1_3_crisis_detector_no_zero_pollution_and_severe_blocks` |
| **RK-P1-4** | **완료** | [macro_yield_curve.py](file:///c:/Users/kyung/project/stock/src/analysis/macro_yield_curve.py) `previous_slope=None` 부호 버그 수정, [fx_adjusted_covariance.py](file:///c:/Users/kyung/project/stock/src/analysis/fx_adjusted_covariance.py) `.bfill()` 제거 | `test_rk_p1_4_nelson_siegel_normal_curve_not_crisis` |
| **RK-P2-1** | **완료(수식 수정) / 보류(정리)** | [leland_buffer_bands.py](file:///c:/Users/kyung/project/stock/src/risk/leland_buffer_bands.py) `w(1-w)` 반영, [portfolio_allocator.py](file:///c:/Users/kyung/project/stock/src/risk/portfolio_allocator.py) `p_tail`, [portfolio_optimizer.py](file:///c:/Users/kyung/project/stock/src/analysis/portfolio_optimizer.py) HRP Ledoit-Wolf 축소; 미학습 DRL/양자 모듈은 호환 유지 | `ruff` 0 errors |
| **DM-P0-1** | **완료** | [ensemble_risk_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/ensemble_risk_stage.py) `'sp500_change'` 키 수정, `np.random.normal` 제거(fail-closed), 시계열 행렬 부재 시 `compute_pbo` 건너뜀 | `ruff` 0 errors |
| **DM-P1-1** | **완료** | [prediction_model.py](file:///c:/Users/kyung/project/stock/src/ai/prediction_model.py) 고유일자 기준 `purge_gap` 후 학습 전용 스케일러 적합 | `ruff` 0 errors |
| **DM-P1-2** | **완료** | `prediction_model.py` `mh_scaler is None` 시 멀티호라이즌만 건너뛰고 GBDT/LSTM `h=1` 유지 | `ruff` 0 errors |
| **DM-P1-3** | **완료** | [purged_cv.py](file:///c:/Users/kyung/project/stock/src/ai/purged_cv.py) 전방+후방 이벤트 시간 중첩 퍼징 | `test_dm_p1_3_purged_kfold_forward_overlap` |
| **DM-P1-4** | **완료** | `prediction_model.py`·[market_data_loader.py](file:///c:/Users/kyung/project/stock/src/pipeline/market_data_loader.py) SEC 공시 래그 기본 `45d/90d`(`is_large_accelerated=True` 시 `40d/60d`), `historical_30yr_analytics.py:917` 메타데이터 `45` 정렬 | `30year_*/backtest_30year_summary.json` `sec_lag=45` |
| **DM-P1-5** | **완료** | [dart_fundamental_fetcher.py](file:///c:/Users/kyung/project/stock/src/data_layer/dart_fundamental_fetcher.py) `_clean_amount` `np.nan` 반환, 스칼라 `shares_outstanding` 과거 분기 브로드캐스팅 중단, 분기 행 필터링 | `test_dm_p1_5_dart_clean_amount_returns_nan` |
| **DM-P1-6** | **완료** | [survivorship_bias_auditor.py](file:///c:/Users/kyung/project/stock/src/analysis/survivorship_bias_auditor.py) `min_delisted_coverage=0.80` 추가(순수 Python `max/min`, 누락 `np` 버그도 해결) | `test_dm_p1_6_survivorship_auditor_fails_at_zero_coverage` |
| **DM-P1-7** | **완료** | [ml_engine.py](file:///c:/Users/kyung/project/stock/src/analysis/ml_engine.py) `.bfill()`/전체표본 사전 스케일링 제거; [optuna_tuner.py](file:///c:/Users/kyung/project/stock/src/ai/optuna_tuner.py) `target_20d` 단위(`0.20`) 정합 | `ruff` 0 errors |
| **DM-P2-1** | **보류(외부 차단)** | `data/cache/global_20c/` 빈 상태(0 파일), 유료 TR/글로벌 20개국 벤더 부재; `LEGACY46` 주력 유지 | §4 참조 |
| **EX-P0-1** | **완료** | [trade_executor.py](file:///c:/Users/kyung/project/stock/src/realtime/trade_executor.py) `is_order_blocked(side=action, force_liquidate=force_liquidate)` 적용(킬스위치 중 `BUY` 차단) | `test_ex_p0_1_trade_executor_blocks_buy_under_kill_switch_even_force_liquidate` |
| **EX-P0-2** | **완료** | [oms_engine.py](file:///c:/Users/kyung/project/stock/src/execution/oms_engine.py) Gate 10–12에 `execution_mode`, `fail_closed_unverified=(mode=="LIVE")` 전달 | `test_oms_gate11_irr.py`, `test_oms_gate12_crowding.py` PASS |
| **EX-P0-3** | **완료** | [ls_broker_connector.py](file:///c:/Users/kyung/project/stock/src/broker/ls_broker_connector.py) 실모드 자격증명 fail-closed + 킬스위치 선검사; [korea_investment.py](file:///c:/Users/kyung/project/stock/src/broker/korea_investment.py) `"매수"` 버그 수정·`force_liquidate`·킬스위치 가드 | `test_ex_p0_3_ls_and_legacy_kis_kill_switch_and_korean_side` |
| **EX-P0-4** | **완료** | [trading_agent.py](file:///c:/Users/kyung/project/stock/src/realtime/trading_agent.py) `SELL_TAX_RATE=0.0015`, 3개 `submit_order` 킬스위치 가드, `100.0`/VIX `15.0` 하드코딩 제거(`None` fail-closed) | `test_ex_p0_4_trading_agent_fail_closed_no_magic_constants` |
| **EX-P0-5** | **완료** | `oms_engine.py` `execution_stage`(1=SELL, 2=BUY) 태깅 + `execute_two_stage_orders()` 현금 동기화 상태머신 | `test_ex_p0_5_oms_two_stage_sell_then_buy_cash_sync` |
| **EX-P1-1** | **완료(+EX-P1-2/3)** | [kis_broker_connector.py](file:///c:/Users/kyung/project/stock/src/broker/kis_broker_connector.py) KST(`UTC+9`) 일자 전환, [live_trading_daemon.py](file:///c:/Users/kyung/project/stock/src/execution/live_trading_daemon.py) `reconcile_active_broker()` 연결, [kill_switch.py](file:///c:/Users/kyung/project/stock/src/execution/kill_switch.py) `KILL_SWITCH_PATH`/`KILL_SWITCH_STATE_FILE` 환경변수 지원 | `test_ex_p1_3_kill_switch_env_paths`, `test_kis_safety_and_atr.py` |
| **CI-P1-1** | **부분 완료** | [ci.yml](file:///c:/Users/kyung/project/stock/.github/workflows/ci.yml) `arch_guard`(blocking)에 `tests/test_audit_fixes_20261227.py` 추가 및 메인 스위트 `--ignore` 동기화; `daily_pipeline.yml`은 `cache` + `retention-days: 90` 확인됨. *(기존 `ci.yml:136` `continue-on-error: true`는 리눅스 러너 전수 검증 전 무작정 해제하지 않고 문서화)* | `G6`: CI 활성 커버리지 `91.8%` |
| **CI-P1-2** | **완료** | [generate_report.py](file:///c:/Users/kyung/project/stock/src/generate_report.py), [benchmarks.py](file:///c:/Users/kyung/project/stock/src/reporting/benchmarks.py), [post_pipeline_reporting.py](file:///c:/Users/kyung/project/stock/src/pipeline/post_pipeline_reporting.py), [verify_gha_artifacts.py](file:///c:/Users/kyung/project/stock/scripts/verify_gha_artifacts.py), [realtime_monitor.py](file:///c:/Users/kyung/project/stock/src/realtime_monitor.py), [dashboard.py](file:///c:/Users/kyung/project/stock/src/web/dashboard.py) — `13.82%` 폴백·격리 경로 제거, 44전략 SSOT·`GLOBAL_20_MARKETS`/`MARKET_UX_INFO` 연결 | `ruff` 0 errors |
| **MN-P2-1** | **보류(의도적)** | `src/` 호환 래퍼(`6.38 MiB`) 및 `trading_system/` 구 트리(`102.14 MiB`)는 대규모 삭제 리스크 회피를 위해 이번 턴에서는 미삭제(별도 PR 정리 권장) | §4 참조 |

---

## 3. `S1`–`S8` 장기 알파 전략 구현·실증 및 기각 결과

### 3.1 채택·구현된 핵심 전략

| 전략 | 구현 위치 | 실증 결과 및 판정 |
|---|---|---|
| **S2** 실행 비히클 아비트라지 | [smart_order_router.py](file:///c:/Users/kyung/project/stock/src/execution/smart_order_router.py) (`KOSPI200`, `KTB_10Y`, `EUREX_FESX`, `EUREX_FDAX`, `OSE_NK225`, `$2,500` 마이크로 하한, **KRX 개별주 `KRX_FUTURES_STT_EXEMPT` 오분류 차단**), `oms_engine.py` 2단계 `SELL→BUY` | **구현 및 단위검증 완료** (`test_s2_smart_order_router_krx_index_futures_and_eu_jp`, `test_ex_p0_5`) |
| **S3** `LEGACY46` 배당 총수익(TR) 스플라이스 | [total_return.py](file:///c:/Users/kyung/project/stock/src/data_layer/total_return.py) `backward_ratio_splice()`, [historical_30yr_backtester.py](file:///c:/Users/kyung/project/stock/src/backtest/historical_30yr_backtester.py) `use_tr_etf_splice` (**12개 검증 가격지수에만 순수 무차원 배당재투자비율 적용**, `^GDAXI`/`^BVSP` 중복 가산 배제) | **강력 채택**: USD `10.96%→11.38%` (`+0.42%p`, `Sh +0.05`), KRW `13.38%→14.45%` (`+1.07%p`, `Sh +0.06`), 룩어헤드 `0.0` |
| **S4** 조달비용 인지 동적 레버리지 | `multi_asset_engine.py` & `historical_30yr_backtester.py` `dynamic_financing_leverage`, `financing_hurdle_spread_bps`, `effective_borrow_rf_dec` (KRW 차입 시 `us3m` 프록시 오류 제거, 실 `CD91` 기준 스로틀링) | **강력 채택**: KRW 금융비용 **`1,362.7 → 718.1 bps (-47.3%)`**, `ex_1997 +0.19%p`, `s07 +0.18%p`, `G2 Full` **`p=0.9830` 유의**. USD `1.25×` 조합 **`13.37% / Sh 0.98 (1.00 @2%)`** |
| **S7** FX 캐리 슬리브 절제 + CIP 헤지 정합 | `dynamic_fx_hedging_engine.py` (`1.45×` 분리 헤지 한도 + 12통화 맵); `DEDUP_NOFX` (중복 `INDIA_BSE`/`CHINA_SZSE` 및 자금 소모형 `FX_EUR`/`FX_JPY`/`FX_AUD` 슬리브 제거, 41슬리브) | **강력 채택**: `1.0×` USD **`11.46%→11.84%` (`+0.38%p`, `Sh 0.92→0.96`)**, `1.25×` USD **`12.82%→13.37%` (`+0.55%p`, `Sh 0.94→0.98`)**, KRW **`14.41%→14.57%`** |
| **S8** `MetaLabeler` 기대순알파·Conformal 게이팅 | [meta_labeler.py](file:///c:/Users/kyung/project/stock/src/ai/meta_labeler.py) `gate_expected_net_alpha()` (기대순알파 임계치 + Conformal 불확실성 폭 역비례 스케일링) | **구현 및 단위검증 완료** (`test_s8_meta_labeler_expected_net_alpha_gate`; 실전 데이터 축적 후 `G5` Shadow 연계 대기) |
| **S5 / S6** PIT Quality·VRP 준비 | PIT `NULL` 스키마·DART `np.nan` 무결성·`operating_cash_flow`/`total_assets` 복원·4Q 단일 SSOT·격리 17종 제거 완료 | **인프라 복원 완료**, 실증 백테스트는 `DART_API_KEY`/유료 상폐 벤더 부재로 외부 차단 |

### 3.2 정직하게 기각한 가설 (과최적화 방지 기록)

| 기각 실험 | 결과 | 기각 사유 |
|---|---|---|
| **S1** 대칭 FISTA L1 (`convex_l1_lambda=0.5`) | 마찰 `2,059.6 → 1,738.9 bps`, **CAGR `10.96% → 9.99%`**, `Sh 0.87 → 0.78`, `MDD -18.41% → -21.59%` | 추세 전환 `FULL_EXIT`/`FRESH_ENTRY` 지연으로 마찰 절감(`10 bps/yr`)보다 총수익 훼손(`~97 bps/yr`)이 9.7× 큼 |
| **S3** 저빈도 `F32` / 신호 전용 4코호트 `SIG4` | `F32`: `11.38% → 10.46%` (`Sh 0.85`), `SIG4`: `11.38% → 9.86%` (`s18 10.52% → 7.54%`) | `10~33 bps/yr` 마찰 절감 대가로 `92~152 bps/yr` 추세 알파 상실 |
| **S2-Alt** EM/고-STT 시장 전면 제외 (`ZERO_STT` / `DM_SEC_MAC` / `US_SEC_MAC`) | `USD_S3_TR_1X` `Sh 0.92` → `0.83 / 0.81 / 0.74`, `MDD -19.16% → -20.66~-21.32%` | 신흥국 슈퍼사이클 분산 효과 상실 |
| `cost_efficiency_k=3.0` (`CEFF3`) @ 레버리지 | `1.0×` USD `11.46%→11.50%`(소폭), `1.25×` USD **`12.82%→12.50%`**, KRW **`14.18%→13.74%`** | 레버리지·고비용 환경에서 오히려 마찰·MDD 악화 |

---

## 4. 외부 차단요인 및 잔여 보류 항목 (미조작·정직 공개)

| 항목 | 현재 상태 | 사유 및 후속 필요 조치 |
|---|---|---|
| `DART_API_KEY` | `False` (미설정) | KR 22 PIT 공시 수집(`S5` 실증) 차단 |
| 유료 상폐 포함 OHLCV / TR 벤더 | `False` (미구독) | CRSP/Sharadar/Norgate 없이는 생존편향 완전 제거·글로벌 20개국 TR 검증(`DM-P2-1`) 불가 |
| `KIS_APP_KEY` / 실계좌·VTS 자격증명 | `False` (미설정) | `G4` 실시간 재조정(`reconcile_active_broker`) 및 실계좌 킬스위치 드릴 차단 |
| `G5` 60거래일 동결 Shadow | `0 / 60` (`novel_allocation_shadow.db` 부재) | 물리적 달력 경과 필요 (`daily_pipeline.yml` cache + 90d 보관 확인됨) |
| 로컬 런타임 DB / 모델 / 상태파일 | `market_indicators.db` `stock_fundamentals` 0행, `models/` 0개, `global_20c/` 0개, `kill_switch_state.json` 미생성 | gitignored 로컬 런타임 산출물(실데이터 파이프라인 실행 시 생성) |
| `G2` `since_2007` 통계적 유의성 | `USD_1X` `p=0.8600`, `KRW_TR_DYNLEV` `p=0.8865`, `USD_DEDUP_NOFX_TR_125X` `p=0.8280` | `n=5,131` 블록 부트스트랩 95% CI 반폭(`±0.50`)이 커서 `ci_95_low > 0` 미도달 (단, **KRW 4종 `Full` 구간은 유의 통과**) |
| `ci.yml:136` `continue-on-error: true` & `tests/`/`scripts/` 기존 ruff `192건` | 미변경 (`src/`는 `0건`) | GitHub Actions 리눅스 러너 전수 검증 후 별도 PR에서 엄격 전환 권장 |
| `src/` Compat 블로트 `6.38 MiB` & `trading_system/` `102.14 MiB` (`MN-P2-1`) | 미삭제 | 레거시 임포트 안전성 유지를 위해 별도 아카이빙/삭제 PR로 분리 권장 |

---

## 5. 생성/갱신 주요 검증 아티팩트

- [benchmarks/lookahead_perturbation_report.json](file:///c:/Users/kyung/project/stock/benchmarks/lookahead_perturbation_report.json) — `PASS (18/18, diff=0.0)`
- [benchmarks/phase3_promotion_gates.json](file:///c:/Users/kyung/project/stock/benchmarks/phase3_promotion_gates.json) — `G1=PASS`, `live_promotion=BLOCKED`
- [benchmarks/final_alpha_candidates.json](file:///c:/Users/kyung/project/stock/benchmarks/final_alpha_candidates.json) — 단위 검증 FRED `CD91` + 네이티브 `1.5×` 14개 후보
- [benchmarks/winner_robustness_audit.json](file:///c:/Users/kyung/project/stock/benchmarks/winner_robustness_audit.json) — 절제 실험 4종 + `freq ∈ [18..36]` 견고성 검증
- [tests/test_audit_fixes_20261227.py](file:///c:/Users/kyung/project/stock/tests/test_audit_fixes_20261227.py) — 신규 회귀·알파 단위 테스트 **19/19 PASS**
- [data/cache/historical_30yr/krw_cd91_fred.parquet](file:///c:/Users/kyung/project/stock/data/cache/historical_30yr/krw_cd91_fred.parquet) — FRED `IR3TIB01KRM156N` 431행 (퍼센트 단위 검증)
