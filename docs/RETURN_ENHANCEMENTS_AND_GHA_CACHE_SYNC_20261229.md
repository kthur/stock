# GitHub Cache 정합성 보완 & 장기 수익률 개선 실측 보고서 (`SHADOW_ONLY`)

> **작성일**: 2026-12-29 (KST)  
> **거버넌스**: `SHADOW_ONLY` / **`live_promotion=BLOCKED`** / `ENABLE_PROXY_STRATEGIES=false` / `use_ranking_objective=False`  
> **생존편향 주의**: 개별주 위성 벤치마크는 로컬 캐시 **89종목** 기준이며 미국 상장폐지 **15종목** 누락(`paid_delisted_ohlcv_vendor=false`) 상태입니다. 동결 벤치마크(`benchmarks/30year*`) 및 프로덕션 기본값은 변경하지 않았습니다.

---

## 1. GitHub Cache 정합성 보완 & 환경 독립 테스트 수정

- **[.github/workflows/daily_pipeline.yml](file:///c:/Users/kyung/project/stock/.github/workflows/daily_pipeline.yml)** (`YAML_OK`):
  - `krx-investor-flow` (`data/cache/krx_flow/krx_investor_flows.parquet`, `benchmarks/krx_flow_collect_report.json`) `upload-artifact` 추가 (90일 보존).
  - `deploy-pages` 잡에 `data/cache/historical_30yr/sp500_panel.parquet` 선택적 `actions/cache/restore` 추가 (날짜 클램핑 정합성).
- **[scripts/sync_gha_cache.py](file:///c:/Users/kyung/project/stock/scripts/sync_gha_cache.py)**:
  - `--status`(로컬 vs GHA 필수/선택 파일 감사), `--dry-run`, `--run-id` 지원 (`gh` CLI 미설치 시 fail-closed).
- **[scripts/export_nextgen_engine_scores.py](file:///c:/Users/kyung/project/stock/scripts/export_nextgen_engine_scores.py)**:
  - 반환 JSON에 `cache_30y_sp500_present` 명시.
- **CI/로컬 결정적 테스트 수정**:
  - [test_eight_return_additions_20261228.py](file:///c:/Users/kyung/project/stock/tests/test_eight_return_additions_20261228.py), [test_longterm_return_additions_20261228.py](file:///c:/Users/kyung/project/stock/tests/test_longterm_return_additions_20261228.py)가 빈 캐시/`pykrx` 미설치 환경만 가정하던 부분을 수정(`monkeypatch` + `is_relative_to(ROOT)`).
  - 검증: `pytest` **25/25 PASSED** (`test_return_enhancements_20261229`, `test_eight_return_additions_20261228`, `test_longterm_return_additions_20261228`, `test_architecture_boundaries`).

---

## 2. 신규 `SHADOW_ONLY` 장기 수익률 모듈 (Opt-In, 엄격 `T-1` 인과성)

| 영역 | 파일 | 추가 함수 |
|---|---|---|
| Core 마찰 제어 | [cost_aware_optimizer.py](file:///c:/Users/kyung/project/stock/src/risk/cost_aware_optimizer.py) | `compute_vol_scaled_trend_no_trade_band` |
| 자본효율 스택 | [futures_stack_router.py](file:///c:/Users/kyung/project/stock/src/execution/futures_stack_router.py) | `simulate_capital_efficient_stack_returns` |
| 꼬리위험·크레딧 | [credit_liquidity_regime.py](file:///c:/Users/kyung/project/stock/src/risk/credit_liquidity_regime.py) | `compute_unified_tail_risk_scaler`, `compute_credit_carry_rotation_weights` |
| 세후 복리 자동화 | [asset_location_tax_optimizer.py](file:///c:/Users/kyung/project/stock/src/risk/asset_location_tax_optimizer.py) | `plan_annual_tax_gain_harvest`, `select_income_shield_etf_substitution` |
| 원자재 프록시 | [carry_and_factor_sleeve.py](file:///c:/Users/kyung/project/stock/src/risk/carry_and_factor_sleeve.py) | `compute_roll_optimized_commodity_proxy_weights` |
| PIT Quality·지역 분리 | [independent_alpha_sleeves.py](file:///c:/Users/kyung/project/stock/src/risk/independent_alpha_sleeves.py) | `compute_pit_quality_profitability_scores`, `build_regional_independent_rankings` |

---

## 3. 실캐시 A/B 검증 결과 (`1.5×` 비용 스트레스, `2,000`-rep 블록 부트스트랩)

### A. [followup_us_krx_resid_slsqp_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/followup_us_krx_resid_slsqp_ab.json) (`703.8s`)
- **위성 (`2006–2026`, `5,354` bars, `SLSQP 507/507` 100% 수렴)**:
  - `ENGINE_RAW`: `16.64% / SR 0.96 / MDD -19.46% / Fric 1,822.6 bps`
  - `ENG65_BASECAT35_EMA05`: `19.35% / SR 1.12 / MDD -21.60% / Fric 1,615.9 bps`
  - `EMA05_SLSQP_TAX22_HARD10`: `22.58% / SR 1.18 / MDD -21.56% / Fric 638.4 bps` (`p>EMA05=0.826`)
  - **`SPLIT_EMA05_SLSQP_TAX22_HARD10`**: **`22.73% / SR 1.20 / MDD -18.85% / Fric 816.0 bps`** (`p>EMA05=0.857`, `p>HARD10=0.669`) — **유력 옵트인 채택 후보**
  - `SPLIT_EMA05_SLSQP_TAX22_P5`: `22.84% / SR 1.22 / MDD -18.45%` (`p5_active_days=0`이므로 P5 알파 기여로 해석하지 않음; `filing_sentiment_cache.db` 로컬 미존재).
- **조건부 `LS TSMOM` (`8,000` bars, `vix3m_available=true`)**:
  - `TSMOM_LONG_FLAT`: `8.60% / Vol 8.30% / SR 0.79 / MDD -15.00%`
  - `TSMOM_LONG_SHORT`: `8.05% / Vol 9.66% / SR 0.64 / MDD -21.70%` (`p>LF=0.066` — 상시 숏 기각)
  - **`COND_LS_VIX105` (발동 `2.85%`일)**: **`8.94% / SR 0.81 / MDD -13.90%`** (`GFC 2008: +22.11%`, `2020 Q1: +0.35%`, `short_repo 19.6 bps`, `p>LF=0.605`)
  - `TRI_50_15_35`: `CORE 13.24%/0.77` → `TRI_LF 15.85%/1.09` (`p>CORE=1.000`) → **`TRI_COND_LS_VIX105 15.93%/1.10/-13.95%`** (`p>CORE=1.000 sig=True`, `p>TRI_LF=0.701`)

### B. [followup_cohort_xgb_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/followup_cohort_xgb_ab.json) (`439.1s`)
- `CAT_EMA05_HARD10_C1`: `22.58% / SR 1.18 / MDD -21.78% / Fric 638.4 bps`
- `CAT_EMA05_HARD10_C2`: `20.30% / SR 1.10 / MDD -20.36% / Fric 599.2 bps` (`p=0.020` — **유의 열위, 기각**)
- `CAT_EMA05_HARD10_C4`: `18.34% / SR 1.04 / MDD -21.02% / Fric 563.1 bps` (`p=0.017` — **유의 열위, 기각**)
- `xgb_col_present_in_oos: false` (캐시에 `z_xgb20` 미포함).

### C. [longterm_return_enhancements_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/longterm_return_enhancements_ab.json) (`417.3s`)
- **A1 적응형 No-Trade Band**: `USD_1X`/`KRW_1_45X` 모두 지연 후 일괄 매매로 회전율·마찰 악화 (`USD_1X 3,063.8 → 3,919.5~4,383.2 bps`, `p=0.117~0.225`) → **기각** (`SLSQP_1.0X` 유지).
- **A2 자본효율 Return Stacking (`KRW_1_45X`, `1.5×`, 마진 버퍼 위반 `0`일)**:
  - `cash_etf_margin`: `11.01% / SR 0.58 / MDD -22.83% / Drag 1,607.1 bps`
  - **`futures_repo` (`25bp+15bp roll`)**: **`12.28% (+1.27%p) / SR 0.66 / MDD -21.51%`**
  - **`embedded_return_stack` (`20bp TER`)**: **`12.49% (+1.48%p) / SR 0.67 / MDD -21.36% / Drag 956.3 bps`**
- **A3 통합 테일 리스크 스케일러 (`vol_managed` 활성)**: 샤프 동일(`0.82/0.69`), `MDD` 방어 옵션(`-18.62%→-14.94%`, `-21.12%→-17.96%`).
- **A4 세후 자동화 예시 검증**: 연 250만원 양도차익 수확 순알파 `+540,667원`, 2,000만원 임계치 TR 치환 시 연 `+1,848,000원` 절세 추정.
- **A5 원자재 프록시**: `DBC` 단독 캐시 확인(`60.88%` 활성); `USCI/PDBC/COMB` 미수집(합성 금지).

---

## 4. 통합 챔피언 프론티어 & 섹터/크레딧/동적 리스크버짓 A/B ([unified_champion_return_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/unified_champion_return_ab.json), `254.1s`)

- **검증 구간**: `2006-01-03 ~ 2026-08-31` (`5,197` 공통 거래일, `1.5×` 비용 스트레스, `2,000`-rep 블록 부트스트랩)
- **Book 6 연동**: [nextgen_shadow_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/nextgen_shadow_stage.py) 6번째 섀도우 북에 `blend_us_krx_split_satellite_scores`, 8개 섹터 모멘텀 로테이션 어드바이저리(`compute_sector_momentum_rotation_weights`), `capital_efficiency_mode=futures_repo`, `annual_tax_gain_harvest_krw=2,500,000` 반영 및 [nextgen_shadow_latest.json](file:///c:/Users/kyung/project/stock/benchmarks/nextgen_shadow_latest.json) 갱신 완료 (`books=6`, `pytest 26/26 PASSED`).

| 포트폴리오 (`1.5×` 비용 스트레스) | CAGR | Vol | Sharpe | MDD | Calmar | `08 / 20Q1 / 22 / 23` | `p>CORE` (`sig`) | `p>OLD_TRI` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `CORE_BASE_100` | 14.33% | 15.06% | 0.80 | -17.83% | 0.80 | +17.9 / +8.1 / +3.3 / +12.5 | — | — |
| `CORE_SLSQP_100` | 13.94% | 15.36% | 0.76 | -18.03% | 0.77 | +14.3 / +8.8 / +4.1 / +15.5 | 0.176 (No) | 0.002 |
| `TRI_OLD_50_15_35_LF_EMA05` | 15.36% | 12.13% | 1.03 | -13.22% | 1.16 | +8.5 / +1.4 / -0.1 / +16.9 | **0.994 (Yes)** | — |
| **`TRI_CHAMP_50_15_35_SLSQP_CLS_SPLIT_CD91`** | **16.52%** | 12.67% | **1.07** | -14.90% | 1.11 | +10.7 / +1.7 / -1.6 / +24.6 | **0.996 (Yes)** | 0.819 |
| **`TRI_RET_40_15_45_SLSQP_CLS_SPLIT_CD91`** | **17.55%** | 12.75% | **1.14** | -14.45% | **1.21** | +9.3 / +0.4 / -3.4 / +28.2 | **0.997 (Yes)** | **0.970** |
| **`BB_RET_50_50_SLSQP_SPLIT_CD91`** | **19.29%** | 14.18% | **1.14** | -15.37% | **1.26** | +7.5 / +2.5 / -5.1 / +33.2 | **0.997 (Yes)** | **0.967** |
| `QUAD_40_15_20_25_SLSQP_CLS_SEC_SPLIT` | 15.30% | 11.74% | 1.06 | -14.37% | 1.06 | +8.8 / -3.1 / -0.6 / +21.0 | **0.993 (Yes)** | 0.700 |
| `PENTA_35_15_15_10_25_ALL_SLEEVES` | 14.73% | **10.92%** | **1.08** | -14.50% | 1.02 | +13.5 / -3.2 / -1.6 / +19.6 | **0.995 (Yes)** | 0.824 |
| `TRI_DYN_3WAY_RISKBUDGET` | 14.78% | 11.58% | 1.03 | -14.96% | 0.99 | +8.4 / +1.3 / -1.4 / +23.0 | **0.988 (Yes)** | 0.512 |
| `SECTOR_ROT_TOP3_100` (ETF 생존편향 없음) | 12.79% | 16.10% | 0.67 | -29.71% | 0.43 | -1.7 / -21.9 / -0.5 / +14.8 | 0.242 (No) | 0.011 |
| `CREDIT_CARRY_ROT_100` | 7.20% | 13.73% | 0.39 | -26.88% | 0.27 | +58.0 / -7.1 / -7.6 / +1.8 | 0.033 (No) | 0.002 |

- **20년 세후 복리 실측 (`TRI_OLD_GENERAL_NAIVE` → `TRI_CHAMP_WRAPPER_LOWCHURN`)**:
  - **1억원**: `9.61억 (11.98%)` → **`15.33억 (14.62%, +2.64%p/yr, +5.72억)`**
  - **3억원**: `28.15억 (11.85%)` → **`40.85억 (13.95%, +2.10%p/yr, +12.70억)`**
  - **10억원**: `92.98억 (11.79%)` → **`127.15억 (13.56%, +1.77%p/yr, +34.17억)`**
- **`vix_term_ratio` 소문자 버그 수정 후 통합 테일 스케일러**: `['vix_term', 'vol_managed']` 양쪽 정상 활성. `TRI_CHAMP` 기준 `MDD -14.90% → -11.64%`, `2022 -1.58% → +1.78%`, `SR 1.07 → 1.07` (단, `95.2%`일 축소로 원시 CAGR 감소 → 저변동 옵션 한정).
- **정직한 기각 사항**: `SECTOR_ROT_TOP3` 단독(`p>OLD_TRI=0.011`), `CREDIT_CARRY_ROT` 단독(`p>OLD_TRI=0.002`), `TRI_DYN_3WAY_RISKBUDGET`(TSMOM 과다 배분으로 `16.52%→14.78%`). 또한 `2006–2026` 구간에서는 `CORE_BASE_100`(`14.33%/0.80`)이 `CORE_SLSQP_100`(`13.94%/0.76`)을 소폭 상회했습니다(30년 전체는 `SLSQP_1.0X` 우위).
