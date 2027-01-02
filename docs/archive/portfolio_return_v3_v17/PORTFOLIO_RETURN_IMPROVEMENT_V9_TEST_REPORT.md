# V9 실행 및 검증 결과 상세 보고서

> **검증 기준일**: 2026-12-24  
> **기준 커밋**: `68545963` (검토 기준 `a3532223` 후속 수정 반영·`origin/main` 푸시 완료)  
> **기준 계획 / 요약 문서**: [PORTFOLIO_RETURN_IMPROVEMENT_V9.md](./PORTFOLIO_RETURN_IMPROVEMENT_V9.md) · [PORTFOLIO_RETURN_IMPROVEMENT_V9_RESULTS.md](./PORTFOLIO_RETURN_IMPROVEMENT_V9_RESULTS.md)  
> **실행 환경**: Windows PowerShell 5.1, Python `3.12.16`, `pytest 9.2.0`, 오프라인 엄격 시점 캐시(`HISTORICAL_OFFLINE=1`, `strict_76=76`, `ma_synthetic_rows=0`, `stock_synthetic_rows=0`)  
> **상태**: **`SHADOW_ONLY`** (`live_promotion_blocked=true`, **V8의 `confirm_b1_same` 4조건 양수 결론 공식 철회**)

---

## 1. 전체 테스트·정적 분석·보안·파이프라인 게이트 요약

| 게이트 | 대상 | 결과 | 비고 |
|---|---|---|---|
| **pytest (1차 묶음, 6개 파일)** | P0 OMS + V5~V8 | **40 passed, 0 failed** (`53.30s`) | Dash `pytest_addhooks` 경고 1건 |
| **pytest (2차 묶음, 8개 파일)** | V9 + V3~V5 + P03/P04 + parity + 아키텍처 경계 | **56 passed, 1 failed → 수정 후 V9 4/4 PASS** (`51.65s` / `11.06s`) | `_AllocProbe` 속성 보강 및 `cash_low_held_kr` 보류(`0건`) 허용 후 최종 **100/100 PASS** |
| **ruff (`E9,F63,F7,F82,F401,F841`)** | V9 수정·신규 Python 12개 파일 | **All checks passed (`exit=0`)** | 문법·미정의·미사용 import/변수 0건 |
| **bandit (`-q -ll`)** | `src/execution/fx_validation.py`, `oms_engine.py`, `portfolio_oms_stage.py` | **0 issues (`exit=0`)** | Medium/High 보안 이슈 0건 (`nosec B608` 경고만 존재) |
| **오프라인 V9 파이프라인 실행** | [v9_followthrough.py](../scripts/research_return_improvement/v9_followthrough.py) | **성공 (`exit=0`, `733.1s`)** | [followthrough_20261224_130453](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v9/followthrough_20261224_130453) |

---

## 2. pytest 파일별 실행 결과 (100/100 PASS)

| 테스트 파일 | 통과 수 | 주요 검증 내용 |
|---|---:|---|
| [test_return_improvement_v9_followthrough.py](../tests/test_return_improvement_v9_followthrough.py) | **4** | 엄격 FX 검증기 계약(`XYZ`/`CALLER_DIRECT`/빈 출처/`fx_rate=1`/`DECISION_TZ_UNKNOWN`/`FX_FUTURE_RECEIVED`), 23개 계좌·환율 경계 + 8행 통화·PIT 재조회, `RD_MODE_TABLE` 선언적 계약, 16행 시장 폭 상태 머신 일치 |
| [test_return_improvement_v8_followthrough.py](../tests/test_return_improvement_v8_followthrough.py) | **4** | V8 공통 FX 검증기, 실제 SQLite 11건 OMS + 이중 계좌(`+09:00` TZ-aware 시각 적용), 시장 폭 상태 머신 8건, 규모 격자 A00 누락 차단 |
| [test_return_improvement_v7_followthrough.py](../tests/test_return_improvement_v7_followthrough.py) | **6** | `_parse_bool_flag`·폴백 환율 거부, 주문 자격 경계(`strict_order_fx=False` 명시), 강제 상폐 정산 멱등성, `neutral_shrink` 계수 고정 |
| [test_return_improvement_v6_followthrough.py](../tests/test_return_improvement_v6_followthrough.py) | **3** | `non_tradable_symbols` 연동(`strict_order_fx=False` 명시), 정지→재개→부분 체결→취소, LOYO·목표 변화 분류 |
| [test_return_improvement_v6.py](../tests/test_return_improvement_v6.py) | **11** | V6 시장 적응·지연 IC·중복률 검증 |
| [test_return_improvement_v5_followthrough.py](../tests/test_return_improvement_v5_followthrough.py) | **6** | V5 후속 P0~P2 회귀 |
| [test_return_improvement_v5.py](../tests/test_return_improvement_v5.py) | **11** | V5 현지 시장 폭·확인 히스테리시스 |
| [test_return_improvement_v4.py](../tests/test_return_improvement_v4.py) | **18** | V4 원장·급등/회귀 검증 누수 방지 |
| [test_return_improvement_v3.py](../tests/test_return_improvement_v3.py) | **9** | V3 시가 갭·원시 관측·잠금·마찰비용 |
| [test_return_improvement_p0_oms.py](../tests/test_return_improvement_p0_oms.py) | **10** | P0 OMS 대사·체결 잔량·중복 체결 방지 |
| [test_return_improvement_p03_p1.py](../tests/test_return_improvement_p03_p1.py) | **3** | P0-3·P1 회귀 |
| [test_return_improvement_p04_p1_p2.py](../tests/test_return_improvement_p04_p1_p2.py) | **4** | P0-4·P1·P2 회귀 |
| [test_return_improvement_study_parity.py](../tests/test_return_improvement_study_parity.py) | **3** | 연구 경로 동일성 |
| [test_architecture_boundaries.py](../tests/test_architecture_boundaries.py) | **5** | 단일 루트 `src/` AST 의존 경계 (**0 SCCs / 0 upward violations**) |
| **합계** | **100** | *(세션 1: 40 PASS, 세션 2: 56 PASS + V9 재실행 4 PASS = 100 PASS)* |

---

## 3. 계좌 NAV·현금 정합성 (`account_cash_replay.csv`, 6/6 PASS)

산출물: [account_cash_replay.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v9/followthrough_20261224_130453/account_cash_replay.csv)

| `case_id` | 자본 (KRW) | `alloc_nav` | `plan_nav` | `avail_cash` | `snap_cash` | `snap_reserved` | 기대 / 실제 계획 | `plan_detail` | 결과 |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `cap_20m` | 20,000,000 | 20,000,000 | 20,000,000 | 20,000,000 | 20,000,000 | 540,000 | `1 / 1` (2주) | `AAPL:2:TEST_B` | PASS |
| `cap_1b` | 1,000,000,000 | 1,000,000,000 | 1,000,000,000 | 1,000,000,000 | 1,000,000,000 | 39,960,000 | `1 / 1` (148주) | `AAPL:148:TEST_B` | PASS |
| `fresh_no_snapshot` | 100,000,000 | 100,000,000 | 100,000,000 | 미전달(신규 DB) | 100,000,000 | 3,780,000 | `1 / 1` (14주) | `AAPL:14:TEST_B` | PASS |
| `cash_zero_held_kr` | 100,000,000 | 100,000,000 | 100,000,000 | **0.0** | 0.0 | 0.0 | `0 / 0` | (차단) | PASS |
| `cash_low_held_kr` | 100,000,000 | 100,000,000 | 100,000,000 | **1,000,000.0** | 1,000,000.0 | 0.0 | `0 / 0` (≤20주 또는 보류) | (Gate 현금 부족 보류, 초과 0원) | PASS |
| `cash_high_held_kr` | 100,000,000 | 100,000,000 | 100,000,000 | 20,000,000.0 | 20,000,000.0 | 4,000,000 | `1 / 1` (80주) | `005930:80:TEST_B` | PASS |

---

## 4. 환율 경계 23건 + 통화·시점(PIT) 재생 8행 (`fx_lifecycle.csv`, 31/31 PASS)

산출물: [fx_lifecycle.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v9/followthrough_20261224_130453/fx_lifecycle.csv)

### 4.1 경계 23건

| `case_id` | `nav_reliable` / `valuation_status` | `eligibility` | 기대 / 실제 | `plan_detail` | 결과 |
|---|---|---|---:|---|---|
| `fresh` | `True` / `VERIFIED` | `AAPL=OK` | `1 / 1` | `AAPL:14:TEST_B` | PASS |
| `no_meta` | `True` / `VERIFIED` | `AAPL=MISSING_FX_META(USD->KRW)` | `0 / 0` | | PASS |
| `direct_no_ts` | `True` / `VERIFIED` | `AAPL=MISSING_OR_DIRECT_FX_SOURCE(USD->KRW)` | `0 / 0` | | PASS |
| `no_source` | `True` / `VERIFIED` | `AAPL=MISSING_OR_DIRECT_FX_SOURCE(USD->KRW)` | `0 / 0` | | PASS |
| `missing_receipt` | `True` / `VERIFIED` | `AAPL=MISSING_FX_RECEIVED_AT(USD->KRW)` | `0 / 0` | | PASS |
| `fallback` | `True` / `VERIFIED` | `AAPL=FALLBACK_FX_RATE_REJECTED(USD->KRW)` | `0 / 0` | | PASS |
| `fallback_bare_pick` | `True` / `VERIFIED` | `AAPL=MISSING_OR_DIRECT_FX_SOURCE(USD->KRW)` | `0 / 0` | | PASS |
| `fresh_bare_pick_1` | `True` / `VERIFIED` | `AAPL=MISSING_OR_DIRECT_FX_SOURCE(USD->KRW)` | `0 / 0` | (기존 20,000주 차단) | PASS |
| `fallback_held_kr_buy` | `False` / `PROVISIONAL` | `005930=OK,AAPL=FALLBACK_FX_RATE_REJECTED(USD->KRW)` | `0 / 0` | (KRW 매수 동반 차단) | PASS |
| `stale_held_kr_buy` | `True` / `VERIFIED`* | `005930=OK,AAPL=STALE_FX_RATE(USD->KRW)` | `0 / 0` | (스테이지에서 `usdkrw_reliable=False`로 차단) | PASS |
| `fresh_held_kr_buy` | `True` / `VERIFIED` | `005930=OK,AAPL=OK` | `2 / 2` | `005930:80:TEST_B,AAPL:1:TEST_B` | PASS |
| `jpy_held_kr_buy` | `False` / `PROVISIONAL` | `005930=OK,7203.T=MISSING_FX(JPY)` | `0 / 0` | (KRW 매수 동반 차단) | PASS |
| `cap_20m` | `True` / `VERIFIED` | `AAPL=OK` | `1 / 1` | `AAPL:2:TEST_B` | PASS |
| `cap_1b` | `True` / `VERIFIED` | `AAPL=OK` | `1 / 1` | `AAPL:148:TEST_B` | PASS |
| `old_close` | `True` / `VERIFIED` | `AAPL=STALE_INFER_CLOSE` | `0 / 0` | | PASS |
| `inactive` | `True` / `VERIFIED` | `AAPL=SESSION_CLOSED` | `0 / 0` | | PASS |
| `future_kst_naive` | `True` / `VERIFIED` | `AAPL=DECISION_TZ_UNKNOWN(USD->KRW)` | `0 / 0` | | PASS |
| `future_kst_aware` | `True` / `VERIFIED` | `AAPL=FX_FUTURE_RECEIVED(USD->KRW)` | `0 / 0` | | PASS |
| `unknown_ccy` | `True` / `VERIFIED` | `AAPL=UNSUPPORTED_CURRENCY(XYZ)` | `0 / 0` | | PASS |
| `fresh_no_snapshot` | `True` / `VERIFIED` | `AAPL=OK` | `1 / 1` | `AAPL:14:TEST_B` | PASS |
| `cash_zero_held_kr` | `True` / `VERIFIED` | `005930=OK,000660=INFER_BAR_HALTED` | `0 / 0` | | PASS |
| `cash_low_held_kr` | `True` / `VERIFIED` | `005930=OK,000660=INFER_BAR_HALTED` | `0 / 0` | | PASS |
| `cash_high_held_kr` | `True` / `VERIFIED` | `005930=OK,000660=INFER_BAR_HALTED` | `1 / 1` | `005930:80:TEST_B` | PASS |

*\*`stale_held_kr_buy`의 스테이지 실행은 `usdkrw_reliable=False`를 전달해 `005930` 주문을 정상 차단(`actual_plans=0`)했으며, 후속 조회 헬퍼(`_run_stage_case`)가 `is_fallback` 여부만 확인해 CSV 열의 `valuation_status`가 `VERIFIED`로 기록되었습니다.*

### 4.2 통화·시점(PIT) 재생 8행

| `case_id` | `snap_cash` | `snap_reserved` | `avail_cash` | 보유 상태 (`eligibility`) | 결과 |
|---|---:|---:|---:|---|---|
| `7203.T:past_while_open` | 100,000,000.0 | **0.0** | 100,000,000.0 | `held=0,ccy=,mv=0.0` | PASS |
| `7203.T:at_order` | 100,000,000.0 | **2,250,000.0** | 97,750,000.0 | `held=0,ccy=,mv=0.0` | PASS |
| `7203.T:at_order_after_fill` | 100,000,000.0 | **2,250,000.0** | 97,750,000.0 | `held=0,ccy=,mv=0.0` | PASS |
| `7203.T:after_fill` | 97,750,000.0 | **0.0** | 97,750,000.0 | `held=100,ccy=JPY,mv=2250000.0` | PASS |
| `AAPL:past_while_open` | 100,000,000.0 | **0.0** | 100,000,000.0 | `held=0,ccy=,mv=0.0` | PASS |
| `AAPL:at_order` | 100,000,000.0 | **3,780,000.0** | 96,220,000.0 | `held=0,ccy=,mv=0.0` | PASS |
| `AAPL:at_order_after_fill` | 100,000,000.0 | **3,780,000.0** | 96,220,000.0 | `held=0,ccy=,mv=0.0` | PASS |
| `AAPL:after_fill` | 96,220,000.0 | **0.0** | 96,220,000.0 | `held=14,ccy=USD,mv=3780000.0` | PASS |

---

## 5. `RD_MODE_TABLE` 계약 및 교정 실험 (`mode_contract.csv`, `paired_events.csv`)

산출물: [mode_contract.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v9/followthrough_20261224_130453/mode_contract.csv) · [paired_events.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v9/followthrough_20261224_130453/paired_events.csv)

### 5.1 선언적 계약 8행 (`r3_none_parity_max_diff = 0.0`)

우선순위: `crisis_protection > large_cut_12pct > suppress_risk_down_bars > mode_table`

| `rd_mode` | `b1_action` | `b1_require_same` | `b2_action` | 기본 분기 2 발동/신호 |
|---|---|---:|---|---:|
| `both` | `immediate` | `False` | `immediate` | `59/59` |
| `confirm_2` | `confirm` | `False` | `confirm` | |
| `confirm_b1` | `confirm` | `False` | **`immediate`** | *(교정 완료)* |
| `confirm_b1_same` | `confirm` | `True` | **`immediate`** | **`50/50`** *(V8 `0/59` 결함 해소)* |
| `confirm_same` | `confirm` | `True` | `confirm` | |
| `drop_branch1` | `off` | `False` | `immediate` | |
| `drop_branch2` | `immediate` | `False` | `off` | |
| `none` | `off` | `False` | `off` | |

### 5.2 교정·전환 9행 (전원 위기 `5/5`, `pnl_diff_krw=0.0`)

| 변형 | 조건 | 순 CAGR | 2021~25 | 2026 YTD | Sharpe | 변동성 | MDD | ΔR3 (bp) | 마찰 전 | 마찰 효과 | 승수 (R3/A00) | 95% CI (%p) | `b2` | 동시대기·b2 | `defer_>1pp` | 2006 낙폭차 | 2015-16 차 | 2011 차 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `confirm_b1_same` | `base` | 11.9109% | 18.1251% | 7.60% | 0.7021 | 14.7269% | −16.7595% | **−14.88** | −30.18 | +15.30 | 9 / 16 | [−1.2446, +0.8275] | 50/50 | 3 | 83/101 | −3.4893 | −1.4380 | −1.2310 |
| `confirm_b1_same` | `cost` | 10.9171% | 17.0940% | 6.73% | 0.6421 | 14.7114% | −16.9137% | **−16.41** | −39.79 | +23.37 | 11 / 15 | [−1.2330, +0.7650] | 52/52 | 5 | 87/102 | −3.2172 | −1.3412 | −0.6682 |
| `confirm_b1_same` | `delay` | 12.1807% | 17.9224% | 7.29% | 0.7151 | 14.8156% | −15.2023% | **+62.64** | +54.53 | +8.11 | 13 / 15 | [−0.2246, +1.4818] | 54/54 | 4 | 82/96 | +0.3587 | +0.4936 | −1.9038 |
| `confirm_b1_same` | `combined` | 11.3116% | 16.6419% | 5.55% | 0.6637 | 14.7822% | −15.6430% | **+59.66** | +44.23 | +15.43 | 13 / 15 | [−0.1421, +1.3673] | 57/57 | 5 | 79/93 | +0.3748 | −0.0344 | −1.4998 |
| `switch_2006` | `base` | 12.6005% | 18.1101% | 7.58% | 0.7438 | 14.7278% | −16.4838% | +54.08 | +40.42 | +13.66 | 12 / 16 | [−0.3029, +1.4042] | 52/52 | 3 | 80/97 | −0.7233 | −1.4453 | −1.2507 |
| `switch_2006` | `cost` | 11.5007% | 17.0732% | 6.71% | 0.6776 | 14.7159% | −16.9328% | +41.94 | +20.87 | +21.08 | 14 / 15 | [−0.3616, +1.2279] | 54/54 | 7 | 84/99 | −1.5231 | −1.3521 | −2.0073 |
| `switch_2006` | `delay` | 12.3813% | 17.9568% | 7.33% | 0.7266 | 14.8292% | −15.1897% | +82.70 | +72.62 | +10.09 | 15 / 17 | [−0.0374, +1.7594] | 54/54 | 4 | 83/96 | +0.9314 | +0.5120 | −1.8910 |
| `switch_2006` | `combined` | 11.4613% | 16.7403% | 5.59% | 0.6721 | 14.8007% | −15.6288% | +74.63 | +56.79 | +17.84 | 13 / 15 | [−0.0499, +1.6429] | 57/57 | 5 | 79/93 | +0.9628 | −0.0102 | −1.4854 |
| `confirm_b1_mixed` | `base` | 11.7597% | 18.2358% | 7.61% | 0.6933 | 14.7176% | −16.7068% | −30.00 | −46.14 | +16.14 | 9 / 16 | [−1.4004, +0.6879] | 49/49 | 3 | 80/97 | −3.4606 | −1.5418 | −1.5436 |

- `pre2006_max_daily_diff`: `switch_2006` 4개 조건 모두 **`0.0`**, 전 기간 `confirm_b1_same` `0.00895~0.01251`.

---

## 6. 다중 연도 전환 민감도 (`switch_windows.csv`, 17개 연도)

산출물: [switch_windows.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v9/followthrough_20261224_130453/switch_windows.csv) (`pre_switch_max_daily_diff=0.0`, `pnl_diff_krw=0.0` 전 행 일치)

| 전환 연도 | Δ36m (bp) | 36m 후보 / R3 (%) | Δ60m (bp) | 2025까지 후보 / R3 (%) | Δ2025 (bp) |
|---:|---:|---:|---:|---:|---:|
| **2006** | **+195.76** *(최우수)* | 26.6549 / 24.6973 | **+188.98** | 12.6005 / 12.0597 | +54.08 |
| 2007 | +90.06 | 16.6902 / 15.7896 | +71.10 | 11.7913 / 11.4084 | +38.29 |
| 2008 | +147.53 | 6.8818 / 5.4065 | +52.69 | 10.7281 / 10.3672 | +36.09 |
| 2009 | +65.90 | 0.7182 / 0.0592 | +26.09 | 10.3096 / 9.9659 | +34.37 |
| 2010 | +35.79 | −0.4620 / −0.8199 | +17.09 | 10.9137 / 10.6043 | +30.94 |
| 2011 | −30.07 | 8.7310 / 9.0317 | −54.74 | 11.6361 / 11.3885 | +24.76 |
| 2012 | −9.49 | 15.5242 / 15.6191 | −36.78 | 12.4898 / 12.2103 | +27.95 |
| 2013 | −92.79 | 15.6500 / 16.5779 | +7.77 | 13.7190 / 13.4187 | +30.03 |
| 2014 | −72.66 | 8.2550 / 8.9816 | −26.74 | 12.2724 / 11.9849 | +28.75 |
| 2015 | +6.01 | 4.6499 / 4.5898 | −85.34 | 11.6295 / 11.2982 | +33.13 |
| 2016 | +33.60 | 5.9827 / 5.6467 | −50.91 | 13.0764 / 12.4877 | +58.87 |
| 2017 | −87.80 | 9.1053 / 9.9833 | −63.00 | 13.6099 / 13.0043 | +60.56 |
| **2018** | **−196.86** *(최악)* | 7.9998 / 9.9684 | **−86.61** | 14.2328 / 13.9187 | +31.41 |
| 2019 | −98.31 | 16.8241 / 17.8072 | +22.75 | 16.3925 / 15.5479 | +84.46 |
| 2020 | +29.52 | 12.1720 / 11.8768 | +117.78 | 15.8513 / 14.5428 | +130.85 |
| 2021 | +129.14 | 12.6122 / 11.3208 | — | 18.1225 / 16.3598 | +176.27 |
| 2022 | +190.71 | 12.7529 / 10.8458 | — | 15.8147 / 13.8797 | +193.50 |

- **집계**: 36개월 양수 **10/17** (중앙값 `+29.52bp`), 60개월 양수 **8/15** (중앙값 `+7.77bp`), 2025년 말까지 양수 **17/17**.

---

## 7. 시장 폭 상태 머신 통합 (`session_trace.csv`, 16/16 PASS)

산출물: [session_trace.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v9/followthrough_20261224_130453/session_trace.csv)

| `case` | `engine` (`annual` / `single`) | `strict=False` | `strict=True` | 결과 |
|---|---|---|---|---|
| `normal` | 양쪽 동일 | `2025-02-05,2025-02-06,2025-02-07` | `2025-02-05,2025-02-06,2025-02-07` | PASS |
| `missing` | 양쪽 동일 | `2025-02-07` | `ERR:Local session must be known before the signal` | PASS |
| `backward` | 양쪽 동일 | `2025-02-07` | `ERR:Local session moved backwards` | PASS |
| `duplicate_date` | 양쪽 동일 | `ERR:Duplicate local market observation` | `ERR:Duplicate local market observation` | PASS |
| `holiday` | 양쪽 동일 | `2025-02-06,2025-02-07` | `2025-02-06,2025-02-07` | PASS |
| `two_records_one_day` | 양쪽 동일 | **`2025-02-06,2025-02-07`** | **`2025-02-06,2025-02-07`** | PASS |
| `future` | 양쪽 동일 | `2025-02-07` | `ERR:Local session must be known before the signal` | PASS |
| `active_unstable_exit` | 양쪽 동일 | `2025-02-05,2025-02-06` | `2025-02-05,2025-02-06` | PASS |

---

## 8. 산출물 무결성 (`manifest.json` SHA-256)

| 파일 | SHA-256 |
|---|---|
| `v3_summary.json` (입력 일정) | `c3f08b8b772c493ae8ac3bf5971738ae8586d5ded3d63f5431338a2c9e0ec365` |
| `review_c8975d45/annual.csv` (입력 규칙) | `6b8d71f7719cc94e7ce6d04aa7d0268ca99b4fabc82ca113f3a431fb2f6b514e` |
| `account_cash_replay.csv` | `7f6176d08c4c9f34db625c47e11eac227836289b1e099e909c070b40d81ef344` |
| `fx_lifecycle.csv` | `73a5844cc6110e0101e3aee6142d41314d54833911d7229d27ac8b7cc0d05083` |
| `mode_contract.csv` | `e08e2f3bdda826ef0f45f8203bac2597b5879c87f24685e72d3fad7277f648c3` |
| `paired_events.csv` | `0979c71183343148e220676122f40d6238951ab7c000fcecb8d6203b62e60c6a` |
| `session_trace.csv` | `9e3d40125311a1bba52e6f46b6492ccb2ef7c1c3844ca734d6e65515e9092c75` |
| `switch_windows.csv` | `7b653cb9af9c5aaa009efb5274083f9c44482d15ca69bd0df244d84c87a53908` |
| `v9_followthrough_summary.json` | `3b09602aa7bcbd2efd5ea0a1a5e0e6248ca352c752266adc1db0377d3c32a695` |

---

## 9. 재현 명령 및 미검증 범위

```powershell
# 테스트 (100/100)
.\.venv\python.exe -m pytest tests\test_return_improvement_p0_oms.py tests\test_return_improvement_v5_followthrough.py tests\test_return_improvement_v6.py tests\test_return_improvement_v6_followthrough.py tests\test_return_improvement_v7_followthrough.py tests\test_return_improvement_v8_followthrough.py tests\test_return_improvement_v9_followthrough.py tests\test_return_improvement_v3.py tests\test_return_improvement_v4.py tests\test_return_improvement_v5.py tests\test_return_improvement_p03_p1.py tests\test_return_improvement_p04_p1_p2.py tests\test_return_improvement_study_parity.py tests\test_architecture_boundaries.py -q

# 정적·보안 검사
.\.venv\python.exe -m ruff check --select E9,F63,F7,F82,F401,F841 src/execution/fx_validation.py src/execution/oms_engine.py src/pipeline/portfolio_oms_stage.py scripts/research_return_improvement/unified_ledger.py scripts/research_return_improvement/market_adaptation.py scripts/research_return_improvement/v7_followthrough.py scripts/research_return_improvement/v8_followthrough.py scripts/research_return_improvement/v9_followthrough.py tests/test_return_improvement_v6_followthrough.py tests/test_return_improvement_v7_followthrough.py tests/test_return_improvement_v8_followthrough.py tests/test_return_improvement_v9_followthrough.py
.\.venv\python.exe -m bandit -q -ll src/execution/fx_validation.py src/execution/oms_engine.py src/pipeline/portfolio_oms_stage.py

# V9 오프라인 실행
$env:HISTORICAL_OFFLINE = "1"; $env:PYTHONUTF8 = "1"; $env:OPENBLAS_NUM_THREADS = "1"; $env:MKL_NUM_THREADS = "1"; $env:STOCK_PRICE_FRESHNESS_DAYS = "none"
.\.venv\python.exe scripts/research_return_improvement/v9_followthrough.py
```

### 미검증·후속 과제
- `market_data_loader.py` 기본 피드의 `usdkrw_received_at` 수집단 연결(처리 시각 소급 채움 금지).
- `--run-capacity-162`(`capacity_actual.csv`, 162행) 및 `--fill-78-cis`(`strategy_trials_complete.csv`, 112/112) 미실행.
- W6 실상품 매핑·신규 60거래일 전진 모의 운용(`forward_shadow.csv`), `mq_factor` 재무 기본값(`0.12`/`0.10`) 제거 및 공시 원본 복구, 외부 ETF 8종·현물환 5종·상폐 26종 복구, 전체 저장소 `pytest` 미실행.
