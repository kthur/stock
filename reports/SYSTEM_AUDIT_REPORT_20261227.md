# 주식 트레이딩 시스템 종합 감사 및 문제점 보고서 (`HEAD: 0571cf61`)

- **감사 일자**: 2026-12-27
- **대상 저장소**: `c:\Users\kyung\project\stock` (`HEAD`: `0571cf615341d033b0a5b72d85e370ac6a15ff12`)
- **적용 원칙**: 기존 소스·설정·테스트·스크립트·문서 무수정 원칙(`R3`) 준수 하에 코드 실사, `benchmarks/*.json` 대조, 읽기 전용(`HISTORICAL_OFFLINE=1`, `--strict`, `uri=True?mode=ro`) 검증 결과 종합
- **현재 승격 상태**: **`SHADOW_ONLY` / `live_promotion = "BLOCKED"`** (`benchmarks/phase3_promotion_gates.json`)

---

## 요약 (Executive Summary)

2026-12-26 Phase 0–3 하드닝(`849946ea`, `c676fd2f`, `02d731de`, `0571cf61`)을 통해 단일 루트 `src/` 경계, `STRATEGY_CATALOG` 44개 전략 반감기 SSOT, `LEGACY46` 멀티에셋 30년 시뮬레이션의 9/9 인과성 룩어헤드 검증(`G1 PASS`), 동적 KRW CD91 적재, KIS 어댑터 배선 및 12대 OMS 안전 게이트 골격이 확보되었다.

그러나 `HEAD` (`0571cf61`) 기준 전수 정밀 감사 결과, **실전 운용(`LIVE`) 승격과 통계적 알파 검증을 가로막는 P0 결함 14건(도메인 전반)과 P1 결함 25건+이 여전히 잔존**하며, 로컬 워킹트리와 원격 승격 게이트 아티팩트 간의 환경 괴리 및 미수정 도메인 테스트 실패 2건(`test_crisis_with_non_negative_mdd_fails`, `test_stock_universe_portable_alpha_opt_in_and_base18_invariance`)이 확인되었다.

### 1. 5대 도메인 종합 스코어카드

| 도메인 | 감사 범위 | Phase 0–3 검증 완료 사항 | 잔존 핵심 리스크 (P0/P1) | 현재 등급 |
|---|---|---|---|---|
| **1. 백테스터·벤치마크** | `src/backtest/`, `benchmarks/` | 6개 벤치마크 `--strict` `26/26 PASS`, `LEGACY46` 9/9 룩어헤드 `PASS`, `weekend_bars=145` 제거, FRED CD91 연동 | `G2` 1.5× 비용 스트레스 `FAIL`, `DXY_USD` Bar-1 `+77,400%` 왜곡(`krw` NaN→1.0), `krw_cd91` 상대경로 폴백, `freq=24` 국소 MDD 최저치, 도메인 테스트 2건 실패 | **조건부 양호 (G2 미통과)** |
| **2. 전략·알파 모델** | `src/core/`, `src/ai/`, `src/pipeline/` | `STRATEGY_CATALOG` 44개 SSOT, 인스턴스 `REGIME_2D_WEIGHTS` 16개 격리, `fd.iloc[0:0]` fail-closed | 클래스 속성·1D·특수분기 통한 **16개 격리 전략 우회 활성화(P0)**, `index_rebalance` 12개월 상시 활성+`today()` 누수, 활성 7종 프록시 폴백, `src/ai/` 2.5MB+ 사문화/스텁 | **취약 (격리 우회·프록시 혼입)** |
| **3. 리스크·포트폴리오 배분** | `src/risk/`, `src/analysis/`, `multi_asset_engine.py` | EVT `theta` 분리, BL median/Omega 교정, LW 4차 적률, 롤링 Z-score, `damp_rel_drift_bypass=0.50` | **Leland 91.38% 우회(G2 주원인)**, **4Q 엔진 백테스트-라이브 이원화**, **FX 헤지 `1.20x` 한도 충돌**, Dual-Tilt 중첩, `src/risk/` 64.93% 호환 래퍼 비대화 | **취약 (Train-Serve Skew·비용 과다)** |
| **4. 데이터·ML 파이프라인** | `src/data_layer/`, `src/persistence/`, `prediction_model.py` | `NULL` 허용 PIT 스키마, `stock_fundamentals_history`, `45d/90d` SEC 기본 지연, `mh_scaler` 분리 | **로컬 DB 0행/캐시 부재 괴리**, `ensemble_risk_stage` 난수 수익률 폴백·PBO 축 혼동, 행 단위 `purge_gap`, `PurgedKFold` 전방 퍼지 누락, 생존자 편향(`97.8%`) | **미흡 (외부 차단 + 누수 버그)** |
| **5. 실행·OMS·실시간·CI/Ops** | `src/execution/`, `src/broker/`, `src/realtime/`, `.github/` | UUID `order_id`+Strict `INSERT`, Unpriced FX fail-closed, 7개 시뮬레이터 격리, KIS 어댑터 배선 | **LIVE 텔레메트리 fail-open**, **`force_liquidate` BUY 우회**, **2단계 `SELL→BUY` 미구현**, `LS`/`TradingAgent` 킬스위치 누락+`100.0/15.0` 폴백, 대사 미연결, Shadow `actions/cache` 만료 위험 | **미흡 (실전 안전 게이트 결함)** |

### 2. 공식 프로모션 게이트 (`G1`–`G6`) 현황

정본 기준: `benchmarks/phase3_promotion_gates.json` (`scripts/evaluate_phase3_promotion_gates.py` 생성, `live_promotion = "BLOCKED"`).

> **주의**: `M1` 백테스터 내부 보고서 등에서 진단 소항목(리밸런스 주기·비USD·금리 출처·위기 스트레스)을 임시 번호로 표기한 사례와 혼동하지 않도록, 본 보고서는 `benchmarks/phase3_promotion_gates.json`의 **공식 Gate ID (`G1`–`G6`)**만을 정본으로 사용한다.

| 공식 Gate ID | 현재 판정 | 정량 근거 및 차단 사유 |
|---|---|---|
| **`G1_BASELINE_REPRODUCIBILITY_AND_CAUSALITY`** | **`PASS`** | 9/9 절단 컷(`USD_1X`, `NOFX_1X`, `KRW_1_45X`) 룩어헤드 `max_rel_equity_diff=0.0` (`PASS`), 6개 벤치마크 `--strict` `26/26 PASS`. 단, 주식 슬리브 가격지수(`~-1.83%p/yr` 배당 갭) 주석 명시. |
| **`G2_AA_STATIC_SIGNIFICANCE_1_5X_COST`** | **`FAIL`** | `1.5×` 비용 스트레스 하 `AA_STATIC` 대비 순샤프 차의 95% 양측 부트스트랩 신뢰구간 하한(`ci_95_low > 0.0`, 즉 단측 `p > 0.975`)을 **Full·`since_2007` 동시 충족**해야 하나 전 구간 미달: `USD_1X` Full `p=0.9480` (`95% CI [-0.0550, +0.6845]`), `since_2007` `p=0.7715` (`[-0.3145, +0.6910]`); `KRW_1_45X_CD91` Full `p=0.9280`, `since_2007` `p=0.6585` (`evaluate_phase3_promotion_gates.py:75, 408`). |
| **`G3_DATA_PIT_COMPLETENESS`** | **`FAIL_BLOCKED_EXTERNAL`** | `DART_API_KEY` 미설정(`dart_api_key_present=false`, `is_placeholder=true`), 유료 상장폐지 OHLCV 미보유(`paid_delisted_ohlcv_vendor=false`), 기준 DB `stock_fundamentals` 15,369행 내 레거시 `0.0` 오염 대량 잔존(`bps=14,995`, `book_value=14,979` 등). |
| **`G4_OMS_LEDGER_AND_LIVE_BROKER`** | **`FAIL_BLOCKED_EXTERNAL`** | `kis_adapter_wired=true`이나 실계좌/VTS 자격증명(`kis_credentials_present=false`) 부재 및 실API 재시작 대사 미검증(`live_reconciliation_verified=false`, `g4_vts_drill_report.json`은 `SIMULATION_DRY_RUN`). |
| **`G5_FORWARD_60D_SHADOW`** | **`IN_PROGRESS`** | `observed_shadow_days = 0 / 60` (`pre_phase0_legacy_runs_excluded = 1`, `phase0_cutoff = 2026-12-26 14:00:00`). 로컬에는 `data/shadow/novel_allocation_shadow.db` 부재. |
| **`G6_CI_SECURITY_OPS`** | **`PARTIAL_LIVE_DRILL_PENDING`** | 활성 `tests/` 커버리지 `91.7%` (`849`개 레거시 아카이브), `deploy_pages_strict=true`, 오프라인 킬스위치 시뮬레이션 드릴 통과(`true`), 실 VTS 킬스위치 드릴 미완(`false`). 단 `ci.yml` 다수 `continue-on-error` 및 `-k` 19개 제외 잔존. |

---

## 기준선 수치 정합성 및 시점 간 델타 대사표

> **격리 레거시 경고**: 사후 연환산 스케일링(`return_multiplier != 1.0`, 예: `104.49%` 등)이 적용되었던 구형 `benchmarks/30year/` 결과물은 `benchmarks/archived_quarantined/30year/`로 물리 격리되었으며, `benchmarks/30year/status.json`은 `"status": "QUARANTINED"` 비석(Tombstone) 파일만 유지한다. 격리 수치는 성과 기준선으로 인용하지 않는다.

### 1. 시점별(Pre-Fix → `849946ea` → `HEAD: 0571cf61`) 멀티에셋 기준선 대사

| 구분 / 벤치마크 | `USD_1X` (`US_3M_TBILL`) | `NOFX_1X` (`KRW_SHORT_RATE`) | `KRW_1_45X_CD91` (`KRW_SHORT_RATE`) | 비고 및 변동 동인 |
|---|---|---|---|---|
| **구형 문서 (폐기/오염 수치)** | — | — | `13.46%` / `13.82%` (`src/generate_report.py:309`) | Phase 0 이전 구 스냅샷/하드코딩 폴백 |
| **진단 보고서 §12.3 (`2026-12-26`, Dead-Lever 수정 전)** | `9.70%` / Sh `0.85` / MDD `-15.80%` / Fric `2,055.6` | `9.86%` / Sh `0.87` / MDD `-17.27%` | `12.73%` / Sh `0.74` / MDD `-21.04%` / Fric `3,397.6` / Fin `1,428.1` | `docs/SYSTEM_DIAGNOSTIC_REPORT_20261226.md` §12.3 |
| **`849946ea` (`phase3_promotion_gates.json` 직전 스냅샷)** | `9.71%` (`ex97 9.48%`, `s07 7.41%`) / Vol `9.01%` / Sh `0.85` / MDD `-15.80%` / Fric `2,045.3` / Fin `17.7` | `9.84%` (`ex97 9.60%`, `s07 7.46%`) / Vol `8.96%` / Sh `0.87` / MDD `-17.27%` / Fric `2,205.2` / Fin `18.4` | `12.76%` (`ex97 10.58%`, `s07 10.54%`) / Vol `15.01%` / Sh `0.74` / MDD `-21.04%` / Fric `3,396.7` / Fin `1,416.9` | §15 Dead-Lever 수정 후, `c676fd2f` 엔진 튜닝 전 |
| **`HEAD: 0571cf61` (`LEGACY46` 현행 정본, 8,000일)** | **`10.82%`** (`ex97 10.51%`, `s00 9.68%`, `s07 8.82%`, `s18 10.19%`) / Vol `9.81%` / **Sh `0.89`** / MDD **`-18.13%`** / Fric `2,022.9` / Fin `14.7` / Turn `2.23x` | **`11.04%`** (`ex97 10.74%`, `s00 9.79%`, `s07 9.10%`, `s18 10.81%`) / Vol `9.67%` / **Sh `0.92`** / MDD **`-20.83%`** / Fric `2,145.2` / Fin `13.9` / Turn `2.24x` | **`14.39%`** (`ex97 12.08%`, `s00 11.30%`, `s07 11.88%`, `s18 16.96%`) / Vol `15.93%` / **Sh `0.80`** / MDD **`-23.28%`** / Fric `3,691.8` / Fin **`1,530.9`** / Turn `2.67x` | `c676fd2f` 반영 (`cash_corr_blend=1.00`, `gamma=1.2`, `vol_parity_exp=0.0`, `damp_rel_drift_bypass=0.50`, `include_credit_in_cash_corr_solver=False`, 동적 FX 헤지 가드) |

### 2. 확장(`GLOBAL_20C`) 및 주식 TAA(`30year_honest`) 기준선

| 벤치마크 (`HEAD: 0571cf61`) | 슬리브 / 기간 | Full CAGR | `ex_1997` | `since_2000` | `since_2007` | Vol | Sharpe | MDD | Friction (bps) | Financing (bps) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `30year_global_20c_usd1x` | 88 sleeves / 8,000일 | **8.61%** | 8.58% | 7.72% | 6.14% | 8.06% | **0.82** | -16.65% | 2,043.9 | 167.2 (`fx_haircut 151.2`) |
| `30year_global_20c_krw145x` | 88 sleeves / 8,000일 | **13.51%** | 11.61% | 11.06% | 10.57% | 13.47% | **0.86** | -21.57% | 3,995.4 | 2,632.2 (`funding 2,481.7`) |
| `30year_honest` (`2026-12-18` 생성) | Equity TAA 18 mkts / 8,132일 | **9.09%** | — | — | — | 12.68% | **0.59** | -22.50% | 5,810.9 | `N/A` (`slip_est 2,324.4`) |
| `test_stock_universe_portable_alpha_...` 실측 | `HEAD` 18 mkts 재실행 (pytest 실패) | **8.31%** | — | — | — | — | — | — | — | `9.09%` 대비 `-0.78%p` 드리프트 |

### 3. `G2` 1.5× 비용 스트레스 vs `AA_STATIC` 부트스트랩 결과 (`n_boot=2000, block_len=21`)

| 변형 (`HEAD`) | 표본 구간 | 전략 1.5× Sharpe | `AA_STATIC` 1.5× Sharpe | Sharpe Diff | 95% Bootstrap CI | `p`-value (`prob_diff_gt_0`) | `AA_STATIC` 1.5× 마찰 | 판정 |
|---|---|---:|---:|---:|---|---:|---:|---|
| `USD_1X` | Full (`1996–2026`, `n=8000`) | 0.8598 | 0.5521 | +0.3077 | `[-0.0550, +0.6845]` | **0.9480** | 181.23 bps | **`FAIL`** |
| `USD_1X` | `since_2007` (`>=2007-01-01`, `n=5131`) | 0.7563 | 0.5727 | +0.1836 | `[-0.3145, +0.6910]` | **0.7715** | — | **`FAIL`** |
| `KRW_1_45X_CD91` | Full (`1996–2026`, `n=8000`) | 0.7613 | 0.5783 | +0.1830 | `[-0.0575, +0.4345]` | **0.9280** | 181.57 bps | **`FAIL`** |
| `KRW_1_45X_CD91` | `since_2007` (`>=2007-01-01`, `n=5131`) | 0.6951 | 0.6296 | +0.0654 | `[-0.2444, +0.3771]` | **0.6585** | — | **`FAIL`** |

---

## 제1장. 백테스터 및 벤치마크 감사 (`src/backtest/`, `benchmarks/`)

### 1.1 Phase 0–3 수정 및 검증 완료 항목
1. **멀티에셋 엔진 및 휩쏘(Whipsaw) 보정** (`src/backtest/multi_asset_engine.py:443-446`, `src/backtest/historical_30yr_backtester.py:479-489`): `cash_corr_blend=1.00`, `cash_corr_gamma=1.2`, `include_credit_in_cash_corr_solver=False`, `vol_parity_exp=0.00`, `damp_rel_drift_bypass=0.50` 적용으로 `USD_1X` `9.71% → 10.82%` (Sharpe `0.85 → 0.89`) 및 `KRW_1_45X` `12.76% → 14.39%` (Sharpe `0.74 → 0.80`) 개선.
2. **동적 FX 헤지 가드** (`historical_30yr_backtester.py:438-449, 638-644`): `_is_dynamic_fx_hedge_active()`가 `base_currency == "KRW" and use_fx_conversion`일 때만 헤지를 켜도록 제한해 USD/NoFX 모드의 허수 스왑 비용 제거.
3. **레버리지 하드캡·`rebalance_log`·주말봉·금리 정합성**: 145개 주말 합성봉 제거(`8,000` 평일봉), FRED `IR3TIB01KRM156N` (`month_end + 15d` 지연) 연동, `BOND_IN_10Y` `2019-06-20` 스플라이스 및 `use_monthly_cov_for_step_bonds=True` (`horizon_matched`) 적용, 6개 벤치마크 디렉터리 `--strict` `26/26 PASS` 및 `LEGACY46` 9/9 룩어헤드 절단 `PASS` (`0.0` diff).

### 1.2 잔존 및 신규 발견 문제점

#### [BT-P0-1] `G2` 1.5× 비용 스트레스 실패 및 `g2_*_audit.json` 아티팩트 노후화
- **위치**: `benchmarks/phase3_promotion_gates.json:53-110`, `benchmarks/g2_cost_attribution_audit.json`, `benchmarks/g2_turnover_bypass_audit.json`, `src/backtest/historical_30yr_backtester.py`
- **원인**: `USD_1X` 1.5× 마찰(`3,034.4 bps`, 1.0× `2,022.9 bps`)이 `AA_STATIC`(`181.23 bps`)의 **16.7배**, `KRW_1_45X` 1.5× 마찰(`5,537.7 bps`)은 **30.5배**(여기에 `1,530.9 bps` 조달비용 가산)에 달하며, 기존 감사(`g2_turnover_bypass_audit.json`)상 전체 회전율의 **91.38%**가 Leland 노-트레이드 밴드를 우회한다. 또한 `g2_cost_attribution_audit.json`·`g2_turnover_bypass_audit.json`은 `c676fd2f` 이전 `849946ea` 스냅샷(`USD_1X=9.36%`) 상태로 재실행되지 않았고, `boost_exp1b_v2.json`의 비용인지 솔버+히스테리시스+STT 면제 선물 결합안(`FUT_STTEX_SOLV_STACK_R10`)조차 `full p=0.9490` (`ci_low=-0.0498`), `since_2007 p=0.7865` (`ci_low=-0.2884`)로 `G2`(`ci_95_low > 0.0`, 단측 `p > 0.975`, Full·`since_2007` 동시 통과)를 넘지 못했다.
- **영향**: `G2` 부트스트랩 전 구간 `FAIL`로 `live_promotion="BLOCKED"` 고착.
- **수정 방향**: `HEAD` 기준 `diagnose_g2_*` 재실행으로 `FULL_EXIT`/`FRESH_ENTRY` 잔여 회전율 정밀 측정 후, 볼록 비용 패널티 최적화 및 선물(`FUT_STTEX`) 비히클 결합.

#### [BT-P0-2] NaN FX `1.0` 폴백에 의한 `GLOBAL_20C` KRW `DXY_USD` Bar-1 `+77,400%` 폭등 왜곡
- **위치**: `src/backtest/historical_30yr_backtester.py:969` (`np.where(np.isfinite(dst_usd_arr) & (dst_usd_arr > 0.0), dst_usd_arr, 1.0)`), `benchmarks/30year_global_20c_krw145x/backtest_30year_summary.json`
- **원인**: `fx_rates_global_30yr.parquet`의 `1996-01-01` (Bar 0) KRW 환율이 NaN인데, 이를 `1.0`으로 대체해 1996-01-02(`~775 KRW/USD`) 진입 시 하루 만에 `+77,400%` 수익률 스파이크가 발생한다.
- **영향**: `DXY_USD` `market_breakdown`에 `ann_vol=13,739.97%`, `cagr=26.74%` 왜곡 수치가 기록되며(또한 `FX_CARRY_KRW` 자가통화 슬리브도 `sharpe=10.71, mdd=0.0%`로 잘못 리포트됨), Bar-0 환율 결측 자산의 수익률/공분산을 오염시킬 잠재 위험 존재.
- **수정 방향**: `dst_usd_arr`/`src_usd_arr` 비정상/결측 시 `1.0` 대입 금지(`NaN` 전파, 통화가 `"USD"`일 때만 `1.0`), 자가통화 `FX_CARRY_{base_currency}`는 `market_breakdown`에서 제외.

#### [BT-P0-3] `krw_cd91_fred.parquet` 상대경로 및 `US_3M_PROXY_NO_KRW_SHORT_RATE` 묵시적 폴백
- **위치**: `src/backtest/historical_30yr_backtester.py:892` (`Path("data/cache/historical_30yr/krw_cd91_fred.parquet")`), `:2803`
- **원인**: `TRADING_SYSTEM_DIR` 기준 절대경로가 아닌 CWD 상대경로 사용. 작업 디렉터리가 루트가 아니거나 로컬 클론에 gitignored 캐시가 없으면 경고만 남기고 미국 3개월 T-Bill 프록시로 대체.
- **영향**: 실행 위치/환경에 따라 KRW 1.45× 차입비용이 무소음으로 변질되며, 비오프라인 환경에서 `test_fred_krw_cd91_cache_exists_and_causal`가 실패(`AssertionError`).
- **수정 방향**: `TRADING_SYSTEM_DIR / "data/cache/..."`로 경로 고정 및 `KRW` 레버리지(`>1.0`) 실행 시 캐시 부재면 fail-closed(명시적 플래그 없이 실행 차단).

#### [BT-P1-1] `USD_1X` `freq=24` 국소 MDD 최저치(`-18.13%`) 및 리밸런스 주기 취약성
- **위치**: `benchmarks/phase1_robustness_audit.json:1-179`, `scripts/audit_phase1_robustness.py`
- **원인**: `rebalance_freq_days ∈ [18, 21, 24, 27, 30, 36]` 검증 결과 `USD_1X`는 `freq=24`에서 MDD `-18.13%`를 기록했으나, 인접 주기 `18` (`-19.95%`), `21` (`-21.03%`), `27` (`-21.03%`), `30` (`-24.12%`), `36` (`-18.88%`)는 모두 `-18.88% ~ -24.12%`로 최대 `~6%p` 더 깊은 낙폭을 보인다. (`KRW_1_45X`도 `-23.28%` vs `freq=30` `-26.45%`, `freq24_vs_21_27_avg_pp = -0.88`).
- **영향**: 단일 위상(phase) 날짜 행운이 헤드라인 MDD를 낙관적으로 표시할 위험.
- **수정 방향**: `historical_30yr_backtester.py`의 코호트 분할 인프라를 활용해 **4-코호트 분산(Staggered Tranche) 리밸런싱**을 표준 기준선으로 채택.

#### [BT-P1-2] 가격지수 배당 누락(`-1.83%p/yr`) 및 `GLOBAL_20C` 확장 희석
- **위치**: `benchmarks/allocation_ablation/allocation_ablation_summary.json`, `benchmarks/boost_exp2b_v2.json`, `benchmarks/global_20c_ablation_report.json`
- **원인**: `LEGACY46`는 초기 구간에서 배당 미포함 가격지수를 사용해 `SP500_PRICE_BH_1999` (`6.87%`) vs `SPY_TR_BH_1999` (`8.70%`) 간 `-1.83%p/yr` 격차가 존재하며, `boost_exp2b_v2.json`에서도 `NASDAQ_NDX` vs `QQQ` (`+0.94pp`), `CHINA_SSE` vs `510300.SS` (`+2.12pp`) 격차가 확인된다. 한편 `GLOBAL_20C` (88 슬리브)는 2011–2026·2015–2026 클린 TR ETF 비교(`boost_exp2b_v2.json`)에서도 `LEGACY46` 대비 전 구간 열위(`paired_1_5x_bootstrap` `-0.1818 ~ -0.1991` USD)다.
- **영향**: `LEGACY46` 장기 성과가 배당분만큼 과소 평가되는 반면, `GLOBAL_20C` 무차별 확장은 시그널 희석과 데이터 결함(`STEP_BONDS`, `FX_CARRY` 헤어컷 `151.2 bps`)을 유발.
- **수정 방향**: `GLOBAL_20C`는 연구용 유지, `LEGACY46`은 ETF 상장일 이후 TR ETF(`SPY`, `QQQ`, `EFA`, `EEM`, `TLT`, `IEF`) 역접합(Backward Splice) 적용.

#### [BT-P1-3] `G2` 평가기·`Historical30YrAnalytics`의 정적 `rf=0.02`, 사후 1.5× 근사, `AA_STATIC` 키 불일치 및 구간 경계 혼선
- **위치**: `scripts/evaluate_phase3_promotion_gates.py:36, 143-158, 387-409`, `src/analysis/historical_30yr_analytics.py:365, 431, 636, 747, 863-869`
- **원인**: (1) 동적 CD91(1996–98년 10~18%)/US3M 대신 전 기간 `risk_free_rate=0.02` 고정, (2) `_apply_extra_cost_stress()`가 네이티브 재시뮬레이션 없이 `0.5 * friction_bps` 사후 차감, (3) `_build_aa_static_returns()`가 `MULTI_ASSET`에 없는 키(`EUROSTOXX50`, `NIKKEI225`, `FTSE100`, `EEM` 등)를 조회해 일부 자산만 남고 `KRW_1_45X`와도 1.0×로 비교, (4) `since_2007` 시작일이 `summary.json` (`2007-06-01`, `5,022`일)과 `phase3_promotion_gates.json` (`2007-01-01`, `5,131`일) 간 상이.
- **영향**: 고금리 구간 샤프 왜곡 및 벤치마크 비교 공정성/일관성 저하.
- **수정 방향**: 일간 무위험수익률 시계열(`rf_daily`) 기반 초과수익 샤프 계산, 1.5× 비용 네이티브 실행, `AA_STATIC` 슬리브 키(`EUROPE_STOXX`, `JAPAN_NIKKEI`, `EM_EEM`) 교정 및 `since_2007` 기준일 통일.

#### [BT-P1-4] 룩어헤드 검증 범위 누락 및 도메인 테스트 2건 실패(`8.31%` 드리프트, `CRISIS-MDD-BOUNDS`)
- **위치**: `scripts/check_lookahead_perturbation.py:92-101`, `tests/test_multi_asset_engine_unit.py:476`, `tests/test_30year_verification_script.py:321`
- **원인**: (1) `check_lookahead_perturbation.py`가 `LEGACY46`만 검사하고 `GLOBAL_20C`, `30year_honest`, `HistoricalStockUniverseBacktester` (`NOT_RUN`)를 검증하지 않음. (2) Phase 0–3 파라미터 변경(`weekend_bars_dropped`, `vol_parity_exp=0.0` 등) 후 `benchmarks/30year_honest` (`2026-12-18`, `9.09%`)를 재생성하지 않아 `test_stock_universe_portable_alpha_opt_in_and_base18_invariance`가 **`8.31%`** (`|8.31 - 9.09| = 0.78%p >= 0.05`)로 실패. (3) `verify_30year_backtest.py`가 `CRISIS-MDD-NEGATIVE`를 `CRISIS-MDD-BOUNDS` (`0.0%` 허용)로 완화했으나 `test_crisis_with_non_negative_mdd_fails`가 구 계약을 검사해 실패(CI에서는 `--ignore-glob='tests/test_30year_*.py'`로 가려짐).
- **영향**: CI 제외에 가려진 회귀 실패 은폐 및 주식 유니버스 백테스터 인과성 미인증.
- **수정 방향**: `30year_honest` 기준선 재생성(`4Q_V1` 스키마 포함 — [BT-P2-2]) 및 단위 테스트 기대치·`verify_30year_backtest.py` 계약 동기화, 룩어헤드 검증 대상 확장.

#### [BT-P2-1/2] 레거시 `BacktestEngine` 결함 및 `30year_honest` 위기 스키마 구형 잔존
- **위치**: `src/analysis/backtest.py:559-561, 619-621, 1423-1435, 1454-1560`, `benchmarks/30year_honest/backtest_30year_crisis_breakdown.csv:6`
- **원인**: `BacktestEngine._ml_ensemble_strategy`의 전구간 인샘플 학습 및 첫 종목 모델 재사용, `run_pairs_backtest`의 거래비용/슬리피지/대차료 `0` 처리, `trade.pnl`의 슬리피지 미차감. `30year_honest`는 `4Q_V1` 이전 포맷으로 `2022_INFLATION_RATE_HIKE` `-11.2%` 구간에서 `recovery_days=1` 기록.
- **영향**: 레거시 백테스트 엔진 호출 시 과대 성과 산출 및 위기 분석 스키마 불일치.
- **수정 방향**: `BacktestEngine` 엄격 모드 차단/비용 차감 보완, `30year_honest` 재실행으로 `4Q_V1` 스키마 정합화.

---

## 제2장. 전략 및 알파 모델 감사 (`src/core/`, `src/ai/`, `src/pipeline/`)

### 2.1 Phase 0–3 수정 및 검증 완료 항목
- `src/core/strategy_catalog.py:37-84, 115-138`: 44개 전략(`#1~#8` 비핵심 ML/통계 + `#9~#44` 팩터/촉매)과 `STRATEGY_ALPHA_HALF_LIVES` SSOT 통합.
- `src/ai/ensemble_scorer.py:3197-3236`: 인스턴스 `self.REGIME_2D_WEIGHTS`에서 16개 무근거 프록시 전략 가중치를 `0.0`으로 격리(`ENABLE_PROXY_STRATEGIES=false`).
- `src/pipeline/strategy_executor.py`: DART 공시 부재 시 `fd.iloc[0:0]` fail-closed 적용, `consensus_relief` 제거, 격리 전략 일부 내부 버그 수정.

### 2.2 잔존 및 신규 발견 문제점

#### [ST-P0-1] 클래스 속성 직접 참조·1D 가중치·특수 분기에 의한 16개 격리 전략 우회 활성화
- **위치**: `src/ai/ensemble_scorer.py:2387-2600+, 3678-3680, 3852-3929, 4855-4869`, `src/backtest/historical_stock_universe_backtester.py:2351, 2461-2492`, `src/backtest/historical_30yr_backtester.py:1331-1336`
- **원인**: `__init__` (`3197-3236`)이 **인스턴스 속성 `self.REGIME_2D_WEIGHTS`만** `0.0`으로 덮어쓰므로, (1) 양대 히스토리컬 백테스터가 클래스 속성 `EnsembleScoringEngine.REGIME_2D_WEIGHTS`를 직접 참조할 때 `earnings_tone_drift`, `fcf_velocity`, `insider_buying` 등 격리 가중치가 살아있음. (2) 1D `REGIME_WEIGHTS` (`0,1,2`)는 격리 대상에서 누락(`3852-3890`). (3) 딕셔너리 키가 남아 있어 `DECOUPLING_US_BULL_KR_BEAR` (`+0.015` to `gamma_squeeze`), `get_base_weights` 구제 랠리 부스터(`+0.03` to `short_squeeze`), `apply_vix_override` (`max(0.005, ...)`)가 `0.0` 격리를 해제함.
- **영향**: `ENABLE_PROXY_STRATEGIES=false` 환경에서도 백테스트 및 변동성/디커플링 국면 앙상블에 격리 프록시 전략 가중치가 실유입되어 Phase 1 알파 위생을 무력화.
- **수정 방향**: 클래스 정의 시점에 1D·2D 가중치 맵 모두에서 격리 전략을 제거/`0.0` 처리하고, 모든 가중치 오버라이드 후단에 `if not enable_proxy: w[q] = 0.0` 최종 마스킹 강제, 백테스터는 인스턴스/필터 접근자만 호출.

#### [ST-P0-2] `index_rebalance` 12개월 상시 활성화 및 `as_of_date` 미전달 시간 누수
- **위치**: `src/core/index_rebalance.py:55, 62-72, 130-169`, `src/pipeline/strategy_executor.py:594`
- **원인**: `is_rebal_season` (`[2,3,5,6,8,9,11,12]`)과 `is_pre_window` (`[1,2,4,5,7,8,10,11]`)의 합집합이 **1~12월 전체**로 `in_window` 가드가 100% 통과. 또한 `strategy_executor.py:594`가 `as_of_date`를 전달하지 않아 백테스트 중에도 `datetime.date.today()`를 참조.
- **영향**: 연중 내내 지수 리밸런싱 이벤트 점수가 시총/거래대금 팩터로 변질되며 과거 리플레이에 실행일 기준 미래 달력 누수 위험.
- **수정 방향**: 실제 정기변경 `T-15 ~ T+5` 거래일 달력으로 엄격 제한하고 `as_of_date` 필수 인자화(미전달 시 백테스트 예외).

#### [ST-P1-1] 활성 28개 전략 중 7종 내부 프록시·데이터 누락 퇴화 (`run_pipeline.py` OCF 누락 포함)
- **위치**: `src/core/rim_valuation.py:497-573,804,909` & `src/run_pipeline.py:1547`, `src/core/accruals_quality.py:132-186,222-230` & `src/run_pipeline.py:1522`, `src/core/valueup_catalyst.py:179-219`, `src/core/order_flow.py:90-141` & `src/pipeline/strategy_executor.py:490`, `src/core/arm_factor.py:115-117` & `strategy_executor.py:257-279`, `src/core/card_factor.py:79-90,178-193`, `src/core/event_driven.py:138-143,248-298` & `strategy_executor.py:162-205`
- **원인**: `run_pipeline.py:1522`가 `operating_cash_flow`·`total_assets` 컬럼을 병합하지 않아 `accruals_quality`가 `op_inc/book_value` 또는 CMF 프록시로 작동; `rim_valuation` (`allow_price_proxy=True` 기본값으로 `SMA*1.05` 혼합), `valueup_catalyst` (`SMA200` 기반 `pbr_factor_proxy`), `order_flow` (`flow_data_dict=None` 전달로 MFI/OBV 대체), `arm_factor` (리비전 부재 시 `eps_growth+mom20`), `card_factor` (매크로 변화 부재 시 5일 가격 역전), `event_driven` (`mom14` 주입 및 거래량/5일 수익률 폴백).
- **영향**: 서로 다른 펀더멘털/수급 알파 명칭 하에 동일한 가격 모멘텀·역전 신호에 중복 배팅하고 펀더멘털 보유 종목과 프록시 종목이 동일 백분위표에 혼탁됨.
- **수정 방향**: `allow_price_proxy=False` 기본 전환, 원천 입력 결측 시 `NaN` 반환(커버리지 제외), `run_pipeline.py:1522` `merge_cols`에 `operating_cash_flow`·`total_assets` 복구.

#### [ST-P1-2] `StrategyCorrelationMonitor` `#32~#44` 사각지대 및 `ensemble_weight_registry` 드리프트
- **위치**: `src/ai/correlation_monitor.py:14-36`, `src/ai/ensemble_weight_registry.py:42-300`
- **원인**: `correlation_monitor.py`가 정적 `ALL_31_STRATEGIES`만 추적해 활성 전략 `#32~#37` (`cross_asset_spillover`, `supply_chain_gnn`, `range_expansion_breakout`, `dual_correction`, `index_rebalance`, `overnight_gap_reversal`)을 VIF/상관 억제에서 누락. `ensemble_weight_registry.py`도 구식 37개 키(`half_life_days=20.0` 고정) 유지.
- **영향**: 신규 활성 전략 간 다중공선성 미통제 및 가중치 레지스트리 불일치.
- **수정 방향**: `STRATEGY_CATALOG` SSOT에서 비격리 활성 전략 목록을 동적 로드하도록 단일화.

#### [ST-P1-3] CDF 비선형 압축 후 ZCA 직교화, 버전 분기 잔존, 랜덤 공분산 폴백
- **위치**: `src/ai/ensemble_scorer.py:3051, 5645-6156, 7172-7190`, `src/ai/factor_orthogonalizer.py:2704-2710`
- **원인**: `[0.005, 0.995]` Student-t CDF 압축 이후 ZCA 직교화 + tanh 분산 스케일링 + `|z|+0.35z^2` + `sqrt(h_eff/20)` 다층 중첩, `self.version=111` vs `version=196` 불일치로 구형 부스터 잔존, `prices_dict` 부족 시 `np.random.RandomState` 합성 랜덤 수익률로 공분산 생성(`7172-7190`).
- **영향**: `expected_return_bps` 정밀도 훼손 및 가격 결측 시 재현 불가 난수 공분산 생성.
- **수정 방향**: 원시 Z-score 공간에서 1회 직교화 후 단조 기대수익 매핑, 레거시 `version < 196` 분기 제거, 난수 공분산 대신 대각 축소/fail-closed.

#### [ST-P1-4] 기각 전략(`overnight_gap_reversal`) 활성 잔존 및 네트워크 팩터 중복 + 카탈로그 내부 모순
- **위치**: `src/core/strategy_catalog.py:40, 51, 55, 76, 152, 179`, `src/core/strategy_registry.py:124-175`, `src/core/{supply_chain,supply_chain_gnn,lead_lag_3tier,cross_border_lead_lag}.py`
- **원인**: `V14`에서 `-19.30% ~ -35.84%`로 기각된 `overnight_gap_reversal` 활성 유지, 공급망/선행지연 4개 모듈 중복, 카탈로그 메타데이터 모순(`surge` medium vs `1.0d`, `card_factor` slow/`20.0d` vs 실제 5일 역전, `iv_skew` slow/`5.0d` vs 탄력성 `1.30`), `auto_discover()`의 `#39~#44` 명시 누락.
- **영향**: 고회전 손실 전략 잔류 및 앙상블 중복 편향.
- **수정 방향**: `overnight_gap_reversal` 격리(`weight=0.0`), 네트워크/선행지연 팩터 통합, 카탈로그 티어·반감기 일치화.

#### [ST-P2-1/2] `src/ai/` 사문화·스텁 모듈, 2.5MB+ 호환 래퍼 및 `post_market_scoring` 이원화
- **위치**: `src/ai/mamba_ssm_engine.py:81-105` (전부 `0` 반환), `foundation_model.py:50-73`, `gnn_lead_lag.py`, `llm_earnings_agent.py`, 미배선 7개 엔진(`hawkes_*`, `path_signature_*`, `mfdfa_*`, `microprice_*`, `lob_transformer_*`, `temporal_gat_*`), `historical_couplers.py` + `_ensemble_*` (2.5MB+), `src/pipeline/post_market_scoring.py:25-115,208-232` (`generate_simulated_prices`), `src/analysis/{market_scanner,screener,strategy_correlation_monitor,live_alpha_tracker}.py`
- **영향**: 허위 SOTA 오인, 유지보수 부하, 운영 리포트(`post_market_scoring`)와 메인 앙상블 점수 불일치.
- **수정 방향**: 미배선/스텁 모듈 `experimental` 격리 및 `post_market_scoring`의 합성 가격 제거·`EnsembleScoringEngine` 통합.

---

## 제3장. 리스크 관리 및 포트폴리오 배분 감사 (`src/risk/`, `src/analysis/`)

### 3.1 Phase 2–3 수정 및 검증 완료 항목
- `src/risk/portfolio_allocator.py:184-201, 820-836`: Hosking-Wallis (1987) GPD 적률법 보완 및 한계 일간 `estimate_evt_cvar`에서 `(1-confidence) / theta_val` 오류 제거.
- `src/analysis/portfolio_optimizer.py:219-248, 368-380`: Black-Litterman 중앙값(`np.median`) 이상치 스케일링 교정·`/ eff_horizon` 제거, `returns_matrix` 기반 Ledoit-Wolf (2004) 4차 적률 축소.
- `src/risk/risk_manager.py:481-509, 1267-1306`: 20표본 이상 롤링 Z-score 전환 및 포지션 사이징 이중 위기 축소 제거.
- `src/analysis/regime_detector.py:197-198, 371-387, 446-449`: `predict_regime`/`predict_2d_regime` fail-neutral(`1=SIDEWAYS`), 인과적 252일 중앙값, 복리 수익률 적용.

### 3.2 잔존 및 신규 발견 문제점

#### [RK-P0-1] Leland 노-트레이드 버퍼 91.38% 우회 구조 (`G2` 실패의 핵심 배분 결함)
- **위치**: `src/risk/unified_portfolio_allocator.py:6283-6295` (`apply_leland_no_trade_buffers`), `src/backtest/historical_30yr_backtester.py:2459-2566`, `benchmarks/g2_turnover_bypass_audit.json:51-58`
- **원인**: `REL_DRIFT_50_BYPASS` (31.01%), `FULL_EXIT` (28.08%), `FRESH_ENTRY` (23.98%), `ABS_DRIFT_10_BYPASS` (8.26%)가 버퍼를 우회하여 실제 `BAND_BREACH` 작동이 **8.62%**에 불과함. `damp_rel_drift_bypass=0.50`은 `REL_DRIFT_50`만 절반 감쇠해 `USD_1X` 1.5× 마찰을 `-6.4%` (`3,044.3 → 2,849.6 bps`)만 줄임.
- **영향**: `AA_STATIC` (`181.23 bps`) 대비 15.7×~30.5× 마찰 발생으로 `G2 FAIL` 고착.
- **수정 방향**: 목적함수 내 L1 거래비용 패널티($\lambda_c \|c \odot (w - w_0)\|_1$)를 내재화한 볼록 QP 및 신규 진입·청산 순기대수익(Net Expected Alpha) 허들 도입.

#### [RK-P0-2] 4Q 매크로 국면 엔진 백테스트 vs 라이브 이원화 (Train-Serve Skew)
- **위치**: `src/backtest/multi_asset_engine.py:141-424` (`FourQuadrantMacroEngine.classify`) vs `src/analysis/regime_detector.py:704-822` (`MarketRegimeDetector.classify_4q_macro_regime`) & `src/pipeline/portfolio_oms_stage.py:508`
- **원인**: 백테스트는 글로벌 주식 폭·Copper/Gold·TIPS/Nominal·VIX 기간구조·Zweig Thrust·`temp=2.15`를 사용하나, 라이브 파이프라인(`portfolio_oms_stage.py:508`)은 60일 단순 합산(`sum()` 비복리 오류) `sp500_change`·`wti_change`·금리차·`dxy_20`만 쓰고 빈 입력 시 `Q1_GOLDILOCKS (0.40)`으로 fail-open하는 별도 구현을 호출.
- **영향**: 동일 매크로 데이터에서 백테스트와 60일 Shadow(`G5`)/실거래 사분면 확률 및 방어 비중이 구조적으로 괴리됨.
- **수정 방향**: `FourQuadrantMacroEngine.classify`를 단일 SSOT 커널로 추출해 백테스트와 `portfolio_oms_stage.py` 공용화(빈 입력 fail-neutral).

#### [RK-P0-3] `DynamicFXHedgingEngine` 레버리지 한도 충돌(`1.20x`) 및 다통화 미지원
- **위치**: `src/risk/dynamic_fx_hedging_engine.py:125, 340-357, 465-476` vs `src/backtest/multi_asset_engine.py:584-642`
- **원인**: `DynamicFXHedgingEngine`의 `max_gross_leverage = 1.20`이 표준(`1.45`)보다 낮아 `w_gross_equity >= 1.20`이면 `max_allowed_hedge_w = 0.0`으로 헤지가 전면 차단되며, `is_us_asset()`이 `USD`/`KRW`만 구분해 `EUR`/`JPY`/`GBP` 등을 오분류하고 백테스트와 별도 수식을 사용.
- **영향**: 1.45× 레버리지 실전 운용 시 FX 헤지 주문이 `0`으로 절단되고 비달러 통화 헤지 불가.
- **수정 방향**: 백테스트·라이브 공유 CIP/금리차 기반 다통화 FX 오버레이 SSOT 통합 및 헤지 노셔널의 현물 레버리지 차감 분리.

#### [RK-P1-1] `UnifiedPortfolioAllocator` 상한 덮어쓰기(`1.25→1.15`) 및 베타 클램프 `effective_alloc` 불일치
- **위치**: `src/risk/unified_portfolio_allocator.py:6072-6086, 6164-6171, 7103-7142`
- **원인**: `version >= 165`에서 `max_high_vol_target = 1.25` 설정 직후 `:6086`에서 무조건 `1.15`로 덮어쓰며, `port_beta > 1.0` 축소 후 `effective_alloc`을 재계산하지 않아 후속 `apply_leland_no_trade_buffers`에 과대 상한을 전달하고, `allocate()` 내부에서 `0.22`와 `0.12` 변동성 타깃을 혼용.
- **영향**: 레버리지 목표 및 베타 제한 후 총 노출 한도 불일치.
- **수정 방향**: `:6086` 분기 수정, 베타 클램프 후 `effective_alloc = float(np.sum(scaled_weights))` 재계산, 단일 `target_vol` 주입.

#### [RK-P1-2] `MarketRegimeDetector` 잔여 4개 메서드 fail-open·비인과·비복리 합산
- **위치**: `src/analysis/regime_detector.py:238, 266, 300, 510-511, 541, 656, 666, 711, 738, 749`
- **원인**: Phase 2 미수정 메서드들(`predict_regime_transition_probabilities` `p_bull=0.70`, `predict_2d_regime_probabilities` `BULL=0.65` & 전구간 `hist_vols.median()`, `predict_dual_market_regime` 단순 `.sum()` & 비인과 중앙값, `classify_4q_macro_regime` `Q1_GOLDILOCKS` & 단순 `.sum()`) 잔존.
- **영향**: 예외/결측 시 강세장 오판 및 미세한 미래 변동성 누수.
- **수정 방향**: 전 메서드 `SIDEWAYS` 중립 폴백, `hist_vols.iloc[:-1].tail(252)`, 복리 수익률 일괄 적용.

#### [RK-P1-3] `CrisisDetector.evaluate` `None` 입력 시 `0.0` 오염 및 `SEVERE` 차단 우회
- **위치**: `src/risk/risk_manager.py:281, 1246-1253`
- **원인**: `:281` 결측 시 `hist`가 비어 있으면 `0.0` 누적(20회 후 정상값 입력 시 `z > 10^7` 위기 오폭). `:1246-1251` `SEVERE` 매수 차단 조건에 불필요한 `and (win_rate > 0.0 or ...)` 절이 붙어 CDS 단독 `SEVERE` 시 매수 차단 우회 가능.
- **영향**: 매크로 부분 결측 환경 오탐 및 최악 위기 단계 매수 차단 실패.
- **수정 방향**: 결측 시 `append` 생략, `SEVERE` 시 인자 무관 무조건 `return 0` (fail-closed).

#### [RK-P1-4/5/6/7] 수익률곡선 부호 반전 오탐, FX 공분산 `.bfill()` 누수, 리스크 상한 파편화, Dual-Tilt 중첩
- **위치**: `src/analysis/macro_yield_curve.py:111-132`, `src/analysis/fx_adjusted_covariance.py:102, 127-139`, `src/risk/portfolio_optimizer.py:27, 202-250`, `src/analysis/quad_factor_optimizer.py:32-46`, `historical_30yr_backtester.py:1931-1937, 2236-2246`, `multi_asset_engine.py:748-753, 881-885`
- **원인**: (1) `NelsonSiegelYieldCurveEngine`: `previous_slope=None`일 때 정상 우상향 곡선을 `CRISIS_BEAR_STEEPENING` (`0.35x` 축소)으로 오탐. (2) `FXAdjustedCovarianceEngine`: `.ffill().bfill()`의 미래 환율 역방향 채움 및 비주요 통화 `usdkrw` 일괄 매핑. (3) 모듈별 상이한 한도(`target_vol` `0.12/0.135/0.15`, `max_single_weight` `0.10~0.50`, `max_sector` `0.25~0.35`, `MDD` `-0.15/-0.20`) 및 `optimize_quad_factor_portfolio`의 `turnover_penalty` 인자 묵살. (4) `exp_tilt` + US 캡 확장(`0.72→0.84`) + `conviction**1.20` + `sr_tilt**1.35` 이중 중첩.
- **수정 방향**: 수익률곡선 `spread_10_2` 부호 일치화, `.bfill()` 제거 및 통화 코드 기반 매핑, `RiskBudgetSSOT` 도입, 틸트 단일화.

#### [RK-P2-1/2/3/4] 미학습 DRL/H-PPO/양자 할당기, `src/risk/` `3.09 MB` Compat 블로트, `leland_buffer_bands` 미사용·수식 누락
- **위치**: `src/risk/{drl_allocator,hierarchical_ppo_allocator}.py` ≡ `src/ai/{drl_allocator,hierarchical_ppo_allocator}.py`, `src/analysis/quantum_optimizer.py`, `src/risk/` 외계 할당기 6종(`236.7 KB`), `_upa_phase_compat.py`·`_pa_phase_compat.py`·`_upa_phase_wrappers.py`·`_pa_phase_wrappers.py` (`3,088,809 B` = `src/risk/`의 `64.93%`), `leland_buffer_bands.py:171` (`w(1-w)` 누락) & `asymmetric_leeland_bands.py`, `portfolio_allocator.py:197-199` (`p_tail=0.01` 고정), `portfolio_optimizer.py:504` (`shrink_factor=0.15` 고정).
- **수정 방향**: 미학습/미사용 할당기 격리(`RESEARCH_STUB=True`), Compat 파일 지연 로딩/폐기, `p_tail=max(1e-4, 1.0-alpha)` 및 HRP 4차 적률 자동화.

---

## 제4장. 데이터 계층 및 ML 파이프라인 감사 (`src/data_layer/`, `src/persistence/`, `src/ai/`)

### 4.1 Phase 1–2 수정 및 검증 완료 항목
- `src/data_layer/indicator_storage.py`: `0.0` 강제 치환을 배제한 `NULL` 허용 컬럼 및 append-only 정정 공시 이력 테이블(`stock_fundamentals_history`) 구축.
- `src/data_layer/earnings_data.py`: 보수적 SEC 지연(`45d/90d`, 대형 가속공시 `40d/60d`), 분기 OCF 스케일링, 스냅샷 역전파 차단.
- `src/ai/prediction_model.py` & `multi_horizon_sequence_forecaster.py`: `use_ranking_objective=False`, 거래대금 시총 프록시 제거, `calibrators.pkl` 비활성, `DateAwareTimeSeriesSplit` 및 `mh_scaler_{mkt}.joblib` 분리.

### 4.2 로컬 워크스페이스 vs `phase3_promotion_gates.json` 아티팩트 괴리 대사

`.gitignore`로 DB·캐시·모델·Shadow DB가 추적 제외되어 있어, 현재 체크아웃(`c:\Users\kyung\project\stock`)과 게이트 JSON 원천(`d:\Finance\code\stock`) 간 아래와 같은 재현성 괴리가 실측되었다(`uri=True?mode=ro` 읽기 전용 조회).

| 아티팩트 경로 | `c:\Users\kyung\project\stock` 로컬 실측 | `benchmarks/phase3_promotion_gates.json` 기록 | 재현성 영향 |
|---|---|---|---|
| `market_indicators.db` | 존재 (`159,744 B`), **16개 테이블 전부 `0 rows`** | `stock_fundamentals_rows = 15,369` (단, 레거시 `0.0` 오염 잔존: `bps=14,995`, `book_value=14,979`, `total_debt=14,980`, `cash_equivalents=14,978`, `dividend_per_share=7,876`, `eps=2,315`, `net_income=2,225`) | 로컬 펀더멘털/ML/게이트 재현 불가 |
| `stock_prices.db` | 존재 (`16,384 B`), `stock_prices` **`0 rows`** | 실데이터 학습·추론 가정 | 로컬 시세 기반 ML 학습/예측 불가 |
| `models/` | 존재 (**`0 files`**) | 학습 모델·`mh_scaler` 기반 추론 | `SKIP_TRAINING` 추론 검증 불가 |
| `data/cache/historical_30yr/krw_cd91_fred.parquet` | **부재 (ABSENT)** | `krw_cd91_fred_cached = true` | `HISTORICAL_OFFLINE=1` 시 SKIP, 비오프라인 시 **FAIL** |
| `data/shadow/novel_allocation_shadow.db` | **부재 (ABSENT)** | `shadow_db_exists=true`, `observed_shadow_days=0`, `pre_phase0_legacy_runs_excluded=1` | `G5` 60일 Shadow 로컬 검증 불가 |
| `data/cache/global_20c/` & `kill_switch_state.json` | **부재 (ABSENT)** | `global_20c_*` / `kill_switch_path_valid=true` | 로컬 재빌드 시 외부 네트워크 필요 |

### 4.3 잔존 및 신규 발견 문제점

#### [DM-P0-1] `ensemble_risk_stage.py` 합성 정규분포 수익률 폴백 및 CPCV PBO 축 혼동
- **위치**: `src/pipeline/ensemble_risk_stage.py:780-828` (`synthetic_returns`, `cpcv_tester.compute_pbo`)
- **원인**: `indicator_train`에서 실제 컬럼명 `'sp500_change'` 대신 `'sp500_return'`/`'sp500_close'`를 조회해 미스매치 시 `np.random.normal` 기반 가짜 수익률로 스트레스 테스트를 실행하며, `compute_pbo()`에 시간축 전략 수익률 행렬이 아닌 횡단면 예측 점수 행렬(`raw_scores_df` / `ensemble_df[score_cols]`)을 전달한다.
- **영향**: Milestone 3 리스크 스트레스 및 과적합 확률(PBO) 검정이 난수와 잘못된 행렬 축 위에서 허위 통과.
- **수정 방향**: `'sp500_change'` 컬럼 정합화, 데이터 부재 시 난수 폴백 대신 `FAIL_CLOSED` 스킵, `compute_pbo` 입력을 실현 전략 수익률 행렬로 교체.

#### [DM-P1-1] `MultiHorizonSequenceForecaster` 행(Row) 단위 `purge_gap` 누수 버그
- **위치**: `src/ai/prediction_model.py:2643-2652`, `src/ai/multi_horizon_sequence_forecaster.py:404-418`
- **원인**: `n_mh_tr = max(5, len(df_train) - n_mh_val - max_mh_h)`로 구현되어 `max_mh_h`(예: `60~120`)를 고유 거래일이 아닌 **다종목 패널 행 수**에서 차감.
- **영향**: 500개 종목 패널 기준 `120`행은 약 **0.24일**에 불과해, 학습-검증 경계에서 최대 호라이즌(60~120일) 타깃 수익률 중첩 누수가 사실상 방치됨.
- **수정 방향**: `unique_dates` 기준으로 `max_mh_h` 거래일(및 엠바고)을 차감하는 날짜 마스크 분할로 교체.

#### [DM-P1-2] `_predict_regression` `mh_scaler` 부재 시 GBDT/LSTM `h=1` 통째 스킵 버그
- **위치**: `src/ai/prediction_model.py:3533-3541`
- **원인**: 시장 루프(`for mkt in set(market_list):`) 내부에서 `if mh_scaler is None: continue`를 실행.
- **영향**: `mh_scaler_{mkt}.joblib` 부재/로드 실패 시 Multi-Horizon 추론만 건너뛰지 않고 해당 시장의 정상 GBDT/LSTM `h=1` 회귀 예측까지 전량 누락.
- **수정 방향**: Multi-Horizon 블록 내부 분기만 우회하고 `h=1` 예측 경로는 정상 실행.

#### [DM-P1-3] `PurgedKFold` 전방(`idx < test_start`) 라벨 중첩 퍼지 누락
- **위치**: `src/ai/purged_cv.py:57-60`
- **원인**: `if event_times.index[idx] > test_event_end or idx < test_start` 조건에서 `idx < test_start`인 학습 샘플의 라벨 종료 시점(`event_times.iloc[idx]`)이 `test_start` 이후로 넘어가는지 검사하지 않음.
- **영향**: 다일(20일/60일) 선행 타깃 교차검증 시 테스트 직전 학습 말단에서 미래 라벨 누수 발생.
- **수정 방향**: `event_times.iloc[idx] < test_start_time` 조건으로 엄격 퍼지 적용.

#### [DM-P1-4] 다운스트림 SEC 공시 지연(`40d/60d` vs `45d/90d`) 불일치
- **위치**: `src/pipeline/market_data_loader.py:304-308`, `src/ai/prediction_model.py:1445-1447` vs `src/data_layer/earnings_data.py`
- **원인**: `earnings_data.py`는 비대형주 보호를 위해 `45d/90d` 기본(`is_large_accelerated=True`만 `40d/60d`)을 쓰나, 다운스트림 로더와 `merge_fundamentals`는 비-KRX 전 종목에 `40d/60d` 일괄 적용.
- **영향**: 미국 중소형주(비대형 가속공시 대상)에서 공시 전 5~30일 Look-ahead 위험.
- **수정 방향**: `earnings_data.py`의 지연 산출 함수를 SSOT로 전 경로 공용화.

#### [DM-P1-5] `dart_fundamental_fetcher.py` 레거시 `0.0` 반환·주식수 역전파·TTM 누락 결함
- **위치**: `src/data_layer/dart_fundamental_fetcher.py:27-38, 127-138, 176-181, 208, 253-276`
- **원인**: `_clean_amount` 파싱 실패 시 `0.0` 반환(`NULL` 원칙 위배), `shares_outstanding` 단일값을 과거 전체 행에 브로드캐스트, `_compute_ttm_metrics`의 `(period_type == 'quarterly').all()` 조건으로 혼합 데이터프레임 TTM 산출 스킵.
- **영향**: `DART_API_KEY` 연동 재수집 시에도 `0.0` 오염(`G3` 기존 `14,978+`건과 동일) 및 과거 시가총액 왜곡 재발 위험.
- **수정 방향**: `None`/`np.nan` 반환, 시점별 주식수 조인 또는 `NULL`, 분기 행 필터 후 TTM 합산.

#### [DM-P1-6] 생존자 편향(`97.8%`) 및 `SurvivorshipBiasAuditor` 동어반복 통과 결함
- **위치**: `src/analysis/survivorship_bias_auditor.py:50, 76-78`, `data/cache/stock_universe_30yr/`
- **원인**: 로컬 `stock_universe_30yr` 91개 개별주 중 **89개(`97.8%`)가 `2026-08-31` 생존 종목**(2025년 이전 종료는 단 2개: `KOSDAQ_091990`, `KOSPI_008400`)이며 유료 상폐 데이터(`paid_delisted_ohlcv_vendor=false`)가 없음에도, `SurvivorshipBiasAuditor`는 `drag_bps = uncovered_ratio * 120.0 <= 150.0`으로 **커버리지 0%에서도 항상 `passed=True`**를 반환.
- **영향**: 개별주 30년 백테스트 생존자 편향을 검증 게이트가 탐지하지 못함.
- **수정 방향**: `uncovered_ratio` 상한(`min_delisted_coverage`) 별도 강제 및 유료 상폐 데이터 확보 전까지 개별주 장기 백테스트 승격 배제.

#### [DM-P1-7/8] `MLEngine` `.bfill()` 및 전구간 스케일러 누수, `OptunaStrategyTuner` 일관성 결여
- **위치**: `src/analysis/ml_engine.py:146, 419-420`, `src/ai/optuna_tuner.py:130-231, 430, 443`
- **원인**: `ml_engine.py` 종가 결측 `.ffill().bfill()` 및 `DateAwareTimeSeriesSplit` 이전 전체 `X` `fit_transform`; `optuna_tuner.py` 비정규화 원시 `X`, 모델별 목적함수 불일치, `tune_surge`의 `target_20d` vs `0.20` 비교.
- **수정 방향**: `.bfill()` 제거 및 폴드 내부 스케일링 적용, 튜너 목적함수(OOS Purged IC/Sharpe) 통일.

#### [DM-P2-1/2] `GLOBAL_20C` 가격지수·계단형 채권·피드 실패, 미연결 검증기/생성형·RL 9개 모듈(`280.5 KB`)
- **위치**: `src/data_layer/global_20c_builder.py:794`, `benchmarks/global_20c_data_coverage.json`, `benchmarks/global_20c_validation.json`, `src/persistence/unified_db.py`, `src/data_layer/total_return.py`, `src/ai/{meta_labeler,conformal_*,diffusion_*,neural_sde_*,deep_hawkes_*,marl_*,pino_*,rl_*}.py`
- **요약**: DAX/NZX50 외 10/12 신규 주식 `PRICE_RETURN`, 9/22 채권 월간 계단형(`BOND_MX_10Y` `152d` 공백), FRED/YF 17개 피드 실패(`BR/CO` 10Y, `BRL/HKD/INR/SGD/TWD` 3M, `JGB_FUT/FGBL_BUND_FUT` 등 6개 채권 ETF), `UnifiedDBEngine`/`TotalReturnEngine`/`MetaLabeler`/`ConformalPredictionCalibrator` 미배선 및 9개 생성형·RL 모듈(`280,461 B` + `rl_engine.py` `5,674 B`) 미사용 방치.

---

## 제5장. 실행, OMS, 실시간 및 브로커 감사 (`src/execution/`, `src/broker/`, `src/realtime/`)

### 5.1 Phase 0–3 수정 및 검증 완료 항목
- `src/execution/oms_engine.py:1769, 2625-2628`: UUID `order_id` 및 Strict `INSERT` (기존 계획 덮어쓰기 방지).
- `src/execution/oms_engine.py:1387-1441, 1998-2022` & `fx_validation.py`: Unpriced FX Fail-Closed (`ValueError` / `SKIPPED_FX`).
- `src/execution/oms_engine.py:996-1012` & `kill_switch.py:60-72`: `KILL_SWITCH` 활성 + `force_liquidate=True` 시 `SELL`만 예외 허용.
- `src/broker/__init__.py`: `SIMULATOR_ONLY_BROKER_MODULES` 7종 명시 격리 및 `KISBrokerConnector`를 `MultiBrokerManager.enable_live_kis_adapter()`에 fail-closed 배선.

### 5.2 잔존 및 신규 발견 문제점

#### [EX-P0-1] `TradeExecutor.execute_trade` `force_liquidate=True` 시 `BUY` 주문 킬스위치 우회
- **위치**: `src/realtime/trade_executor.py:104-109`
- **원인**: `if not force_liquidate:` 조건만으로 킬스위치 검사를 통째로 생략하고 주문 방향(`BUY` vs `SELL`)을 검증하지 않음.
- **영향**: `KILL_SWITCH` 발동 상태에서 잘못된 청산 플래그 전달 시 신규 `BUY` 실주문이 브로커로 전송될 치명적 보안 결함.
- **수정 방향**: `kill_switch.is_order_blocked(side=action, force_liquidate=force_liquidate)` 직접 호출로 `SELL`/`LIQUIDATE`만 예외 허용.

#### [EX-P0-2] `oms_engine.py` LIVE 모드 미전달에 따른 12대 안전 게이트 텔레메트리 Fail-Open
- **위치**: `src/execution/oms_engine.py:2986-3001` vs `src/execution/oms_safety_gates.py:1079-1110, 1167-1172`
- **원인**: `oms_safety_gates.py`는 `ctx`에 `"execution_mode": "LIVE"` 또는 `"fail_closed_unverified": True`가 있어야 Gate 10~12 텔레메트리 누락 시 차단(`_fail_closed_unverified`)하나, `oms_engine.py`가 `_ctx`에 두 키 모두 전달하지 않아 누락 입력이 `0.0`/`settlement_days=2`/`collateral_ratio=1.0`으로 대체 통과됨.
- **영향**: LIVE 모드에서 충격비용·VPIN·호가 텔레메트리 결측 시 12대 게이트가 Fail-Open으로 무력화.
- **수정 방향**: `_ctx`에 `execution_mode` 및 `fail_closed_unverified=(execution_mode == "LIVE")` 필수 전달.

#### [EX-P0-3] `LSBrokerConnector`·`TradingAgent`·레거시 `KoreaInvestmentConnector`의 킬스위치·Fail-Closed 누락
- **위치**: `src/broker/ls_broker_connector.py:88-92, 265-425`, `src/realtime/trading_agent.py:168-450`, `src/broker/korea_investment.py:257-359`, `src/broker/multi_broker_manager.py:134-146`
- **원인**: 세 경로 모두 `place_order` 진입점에 `kill_switch.is_order_blocked()` 가드가 없으며, `LSBrokerConnector`는 플레이스홀더 키/빈 계좌번호 차단 미비, 레거시 `KoreaInvestmentConnector`는 `"매수"` 입력을 SELL로 오처리(`:308`)하고 `MultiBrokerManager._init_brokers()`에 여전히 기본 등록되어 있음.
- **영향**: `KILL_SWITCH` 우회 실주문 및 매수/매도 방향 오인 주문 위험.
- **수정 방향**: 모든 주문 커넥터·에이전트 공통 킬스위치 가드 강제 및 레거시 `KoreaInvestmentConnector` `_init_brokers()` 제외.

#### [EX-P0-4] `TradingAgent` 시세·VIX API 실패 시 하드코딩 상수(`100.0`, `15.0`) 폴백
- **위치**: `src/realtime/trading_agent.py:713, 729` (`_get_current_price`, `_get_vix_index`)
- **원인**: 시세 조회 실패 시 `100.0`, VIX 조회 실패 시 `15.0` 반환.
- **영향**: 고가주(예: 50만 원) 주문 수량이 5,000배 폭증하거나 폭락장(VIX 45)을 평온장(VIX 15)으로 오판해 과대 진입.
- **수정 방향**: 상수 폴백 즉시 삭제 후 `None`/예외 전파로 사이클 중단(fail-closed).

#### [EX-P0-5] 2단계 `SELL→BUY` 자금 동기화 미구현 (`OPERATIONS_RUNBOOK.md:106`과 코드 괴리)
- **위치**: `src/execution/oms_engine.py:2866-3050`, `src/pipeline/portfolio_oms_stage.py`, `src/execution/live_trading_daemon.py`
- **원인**: 문서(`AGENTS.md`, `OPERATIONS_RUNBOOK.md:106`)와 달리 실제 코드에 Stage 1(`SELL`) 선제출·체결 확인 후 Stage 2(`BUY`) 수량 확정/실행 상태 머신이 없음(`oms_engine`은 단순 `running_avail_cash` 순차 차감).
- **영향**: 매수 선행 시 가용현금 부족으로 정상 매수 탈락 또는 미수 거부.
- **수정 방향**: `stage=1(SELL)` 체결/예수금 정산 반영 후 `stage=2(BUY)` 생성·제출하는 2패스 상태 머신 구현.

#### [EX-P1-1/2/3/4] KIS 실전 WS 미구현·UTC 날짜 오류, 대사 엔진 미연결, 킬스위치 드릴 계약 불일치, 라우터 파편화
- **위치**: `src/broker/kis_broker_connector.py:810, 1178-1186, 1538-1600`, `src/broker/multi_broker_manager.py:194-235`, `src/execution/kill_switch.py:27-37` vs `scripts/run_kis_vts_reconciliation_drill.py:101-116`, `src/execution/smart_order_router.py:69-1603`, `src/execution/{smart_router,sor_router,adaptive_router}.py`
- **원인·영향**: (1) `connect_websocket`·`subscribe_*`가 `simulation_mode=True` 전용이며 `get_order_status()`가 UTC 날짜를 써서 KST 00:00~09:00 오조회 발생. (2) `reconcile_active_broker()`가 프로덕션 전역에서 미호출되어 `G4` `live_reconciliation_verified=false` 고착. (3) 드릴 스크립트의 `KILL_SWITCH_PATH`·`KILL_SWITCH_STATE_FILE`을 `kill_switch.py`가 인식하지 못함(`STATE_FILE`, `WORKSPACE_KILL_SWITCH_FILE` 사용). (4) `smart_order_router.py`에 `is_phase28~183` 부동소수점 정밀도 사다리(`round(..., 76)`) 및 중복 라우터 3종 공존.
- **수정 방향**: KIS 실전 WS 핸들러·KST 날짜 통일, `live_trading_daemon`/`portfolio_oms_stage`에 `reconcile_active_broker()` 연결, `KILL_SWITCH_PATH` 환경변수 공식 지원, 라우터 단일화.

---

## 제6장. CI/CD, 리포팅, 웹 대시보드 및 코드베이스 유지보수성

1. **[CI-P1-1] `.github/workflows/ci.yml:42, 76, 136` & `daily_pipeline.yml:521-547` 검증 공백·Shadow 유실 위험**:
   - **원인**: `mypy`, `pip-audit`, `pytest` 모두 `continue-on-error: true`이며 `pytest`는 12개 `--ignore` 및 `-k`로 19개 테스트(`test_oms_gate7_*`, `test_bear_regime_ensemble`, `test_m2_asset_level_alpha_hurdle_rule`, `test_r4_dash_callbacks` 등)를 제외. `daily_pipeline.yml`은 `G5` Shadow DB(`novel_allocation_shadow.db`)를 7일 미사용 시 자동 만료되는 `actions/cache`와 `continue-on-error: true`에 의존.
   - **수정 방향**: 핵심 테스트 `-k` 제외 복원, `mypy` 단계적 차단화, Shadow DB 영속 브랜치/아티팩트 스토어 이관.
2. **[CI-P1-2] 리포팅·웹·모니터·GHA 검증기의 SSOT 불일치 및 폐기 경로 참조**:
   - `src/reporting/benchmarks.py:745-746, 820`: 존재하지 않는 `src/reports/paper_trading_session_report.json` 및 격리된 `benchmarks/30year/stock_universe_summary.json` 참조.
   - `src/generate_report.py:309`: 로드 실패 시 폐기 수치 `13.82` 폴백.
   - `src/report_multipage.py:6`·`src/pipeline/post_pipeline_reporting.py:82` (`STRATEGY_CATALOG[:37]` 절단)·`scripts/verify_gha_artifacts.py:29-40` (`5`마켓·`37`전략 고정): SSOT(`44`전략·`Top-20` 시장)와 불일치.
   - `src/web/dashboard.py:83-106, 636, 688`: 5대 시장 드롭다운·부재 `data/optimized_params.json`·레거시 `TradingSystem` 전역 의존.
   - `src/realtime_monitor.py:71, 218-232`: 언더스코어 포함 Top-20 시장(`JAPAN_TSE`) 및 `All Ensemble Picks` 미파싱, Kiwoom 전용.
   - `src/realtime/trading_agent.py:22`: 구 KRX 증권거래세율 `0.0023` 하드코딩.
3. **[MN-P2-1] `src/` Compat/Wrapper/Phase-flow `6.38 MiB` (`35.08%`) 블로트 및 `trading_system/` 구 트리(`102.14 MiB`) 잔존**:
   - `src/` `.py` 총 `460` 파일 / `19,067,982 B` (`18.18 MiB`) 중 `*compat*`/`*wrapper*`/`*_phase_*`/`historical_couplers*` **11개 파일이 `6,688,457 B` (`6.38 MiB`, `35.08%`)** 점유 (`src/risk/` 4파일 `3,088,809 B` = `64.93%`, `src/core/` 3파일 `1,708,454 B` = `42.05%`, `src/ai/` 4파일 `1,891,194 B` = `40.78%`).
   - 구 듀얼트리 `trading_system/` 120파일(`107,104,220 B` / `102.14 MiB`, 소스 101파일) 잔존 및 `post_pipeline_reporting.py:234`가 `trading_system/validate_macro.py` 참조.
   - `ruff`: CI 대상인 `src/` 기준 선택 규칙은 `0` 오류이나 `pyproject.toml` 전체 규칙 기준 **678건**(`F401` 316, `W293` 139, `F841` 120, `W291` 57, `E741` 35, `E731` 11), `src tests scripts` 확장 시 CI 선택 규칙 **192건**·전체 규칙 **8,254건** 잔존. 루트 임시 PDF/txt/구형 계획서 클러터 산재.

---

## 검증 부록 (Verification Appendix)

모든 검증은 기존 저장소 파일 수정 없이(`git diff --stat` 빈 출력, `PYTHONDONTWRITEBYTECODE=1`, 외부 `--basetemp`, `-p no:cacheprovider`) 수행되었다.

### A.1 `scripts/verify_30year_backtest.py --strict` 실행 결과 (6/6 디렉터리 `26/26 PASS`)

| 대상 디렉터리 | Strict 판정 | Bars | CAGR | Sharpe | MDD | Friction (bps) | Financing (bps) | Lookahead |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `benchmarks\30year_multi_asset` | `26/26 PASS` | 8,000 | 14.39% | 0.80 | -23.28% | 3,691.8 | 1,530.9 | `PASS` (`verified=True`) |
| `benchmarks\30year_multi_asset_usd1x` | `26/26 PASS` | 8,000 | 10.82% | 0.89 | -18.13% | 2,022.9 | 14.7 | `PASS` (`verified=True`) |
| `benchmarks\30year_multi_asset_nofx` | `26/26 PASS` | 8,000 | 11.04% | 0.92 | -20.83% | 2,145.2 | 13.9 | `PASS` (`verified=True`) |
| `benchmarks\30year_honest` | `26/26 PASS` | 8,132 | 9.09% | 0.59 | -22.50% | 5,810.9 | `N/A` | `None` (`2026-12-18`) |
| `benchmarks\30year_global_20c_usd1x` | `26/26 PASS` | 8,000 | 8.61% | 0.82 | -16.65% | 2,043.9 | 167.2 | `PASS` (`verified=None`) |
| `benchmarks\30year_global_20c_krw145x` | `26/26 PASS` | 8,000 | 13.51% | 0.86 | -21.57% | 3,995.4 | 2,632.2 | `PASS` (`verified=None`) |

### A.2 Pytest 및 Ruff 정적 검증 요약

1. **코어 회귀 스위트 (5개 파일, `HISTORICAL_OFFLINE=1`)**: **`41 passed, 1 skipped, 0 failed`** (`57.70s`)
   - 대상: `test_phase0_fixes_20261226.py`, `test_phase1_fixes_20261226.py`, `test_phase2_phase3_20261226.py`, `test_architecture_boundaries.py`, `test_multi_asset_ssot_and_quilt.py`.
   - Skipped: `tests/test_phase2_phase3_20261226.py::test_fred_krw_cd91_cache_exists_and_causal` (로컬 gitignored `krw_cd91_fred.parquet` 부재 + `HISTORICAL_OFFLINE=1`).
   - 동일 테스트를 **`HISTORICAL_OFFLINE` 없이 단독 실행 시 `1 failed`** (`AssertionError: assert False` at `tests/test_phase2_phase3_20261226.py:157`).
2. **OMS·KIS·킬스위치·인터페이스 회귀 스위트 (6개 파일, `HISTORICAL_OFFLINE=1`)**: **`39 passed, 0 skipped, 0 failed`** (`15.05s`)
   - 대상: `test_oms_gate11_irr.py`, `test_oms_gate12_crowding.py`, `test_oms_modularization_m2.py`, `test_kis_safety_and_atr.py`, `test_trade_executor_kill_switch.py`, `test_full_architecture_interfaces.py`.
3. **도메인 실패 재현 스위트 (`test_30year_verification_script.py`, `test_multi_asset_engine_unit.py`, `HISTORICAL_OFFLINE=1`)**: **`35 passed, 2 failed, 0 skipped`** (`177.04s`)
   - **실패 1**: `tests/test_30year_verification_script.py:321` (`test_crisis_with_non_negative_mdd_fails`) — `CRISIS-MDD-BOUNDS` (`[-100%, 0%]`) 완화로 `0.0%`가 통과되어 실패.
   - **실패 2**: `tests/test_multi_asset_engine_unit.py:476` (`test_stock_universe_portable_alpha_opt_in_and_base18_invariance`) — `9.09%` 기대치 대비 `HEAD` 실측 **`8.31%`** (`|8.31 - 9.09| = 0.78%p`).
   - *(전체 21개 도메인 단위·통합 스위트 누적: `260 passed, 2 failed, 0 skipped`, `309.16s`)*
4. **데이터·ML 및 리스크 집중 스위트 (`HISTORICAL_OFFLINE=1`)**: 데이터·ML 7개 파일 `52 passed, 1 skipped` (`104.74s`), 리스크·최적화 6개 파일 `108 passed, 1 skipped` (`48.54s`).
5. **Ruff 정적 린트 (`--no-cache`)**:
   - **`src` 전용 (`ci.yml:53` CI 대상)**: 선택 규칙 (`E9,F6,F7,F82,F811,E702,E711,E712,E401,W605`) **`0 errors` (`All checks passed!`)**, `pyproject.toml` 전체 규칙 **`678 errors`** (`F401: 316, W293: 139, F841: 120, W291: 57, E741: 35, E731: 11`).
   - **`src tests scripts` 확장 범위**: CI 선택 규칙 **`192 errors`**, `pyproject.toml` 전체 규칙 **`8,254 errors`** (`tests/` 및 `scripts/`에 잔존).
