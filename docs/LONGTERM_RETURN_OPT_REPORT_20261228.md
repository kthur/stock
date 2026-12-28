# 장기수익률 향상(1~5번) 격리 실험 및 선별 적용 보고서 (`SHADOW_ONLY`)

> **작성일**: 2026-12-28 (KST)  
> **승격 상태**: `SHADOW_ONLY` / **`live_promotion=BLOCKED`**  
> **원칙**: 모든 항목을 격리 실험(`1.5×` 비용 스트레스·블록 부트스트랩 95% CI)으로 먼저 검증하고, **통계·실증적으로 유효하거나 안전한 인프라/가드레일만 `main`에 반영**했습니다. (미국 상폐 `15`종목 누락 및 국내 유료 상폐 OHLCV 부재 편향 상존.)

---

## 1. 최종 반영 vs 미적용(기각) 요약

| # | 항목 | 핵심 실측 결과 (`1.5×` 비용 스트레스) | 판정 | 반영 위치 |
|---|---|---|---|---|
| **1A** | 위성 `rebalance_freq` (`10→15~30d`) × `krx_hold_bonus` (`0.045→0.06/0.08`) | `F10_KRX045` **19.40% / SR 1.13** vs `F30` 16.22% (`p=0.017`), `KRX060` 18.90% (`p=0.038`), `KRX080` 18.56% (`p=0.017`) | **미적용** (기본 `10d/0.045` 유지) | — |
| **1B-1** | Core `rebalance_freq` (`24→32/42d`) | `USD F32` 10.61%→9.78% (`p=0.058`), `KRW_1_45X F32` MDD `-20.76%→-26.48%` | **미적용** (기본 `24d` 유지) | — |
| **1B-2** | Core `dynamic_financing_leverage` + `financing_hurdle_spread_bps=200` | `KRW_TR_DYNLEV`: 마찰 `-59.4 bps`, SR `0.82→0.83`, `p>base=0.898`, `G2(static rf)` **`ci_low -0.0081→+0.0006 (sig=True)`** / `KRW_1_45X DYNFIN_150`: 마찰 `-115.4 bps`, `p>base=0.880` | **옵트인·섀도우 후보** (기본 `100.0` 유지) | [longterm_return_opt_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/longterm_return_opt_ab.json) |
| **2A** | 위성 유휴현금(`28.94%`) 일일 스윕 (`TBILL_US`/`SAFE_HAVEN`/`AGG`/`CORE`) | 대조 `CASH_RF_ONLY` **19.88% / SR 1.16 / MDD -18.91%** vs 스윕 SR `1.02~1.06` (`SweepCost 589~1,765 bps`, `p>RF=0.036~0.099`) | **미적용 (기각)** | — |
| **2B** | Barbell + `DAILY_1_20X_TO_1_00X` 드리프트 트림 | `3B`: 26.5년 `3`회(`+2.2~2.6 bps`), `MaxW 16.01%→13.37%` / `19.15%→16.06%` | **순수 헬퍼 적용 (`SHADOW_ONLY`)** | [barbell_drift_trim.py](file:///c:/Users/kyung/project/stock/src/risk/barbell_drift_trim.py) |
| **3C1** | `ENGINE_BASE_ALPHA + CatBoostRanker(YetiRank)` 하이브리드 | `ENG65_CAT35`: **18.31% / SR 1.07** (`+1.67%p`, `p=0.945`), `ENG80_XGB10_CAT10`: **18.22% / SR 1.05** (`+1.58%p`, `p=0.943`), 회전율 `+0.34~0.55×` | **옵트인 헬퍼·플래그 적용** (기본값 미변경) | [barbell_drift_trim.py](file:///c:/Users/kyung/project/stock/src/risk/barbell_drift_trim.py), [prediction_model.py](file:///c:/Users/kyung/project/stock/src/ai/prediction_model.py) (`ranking_use_lgb_ranker`) |
| **3C2** | KRX `36`종목 `20d vs 40d` × `DART PIT` 피처 | `H40D_PRICE_ONLY` **29.33% / SR 0.86** vs `H20D` 15.07%, `PIT` 추가 시 `H40D` **17.34%로 악화** | **PIT 추가 기각** (`H40D`만 연구 보류) | — |
| **4A** | `insider_buying.py` OpenDART `elestock.json` 숫자 파싱 | `005930` 매수(`>0.80`), `000660` 매도(`<0.30`), 결측 `NaN` | **적용 (`weight=0.0` 유지)** | [insider_buying.py](file:///c:/Users/kyung/project/stock/src/core/insider_buying.py#L92-L165) |
| **4B** | `elestock.json` 일일 증분 적재 자동화 | 멱등 스모크 `6176→6176 (+0 new)` | **적용** | [collect_dart_insider_daily.py](file:///c:/Users/kyung/project/stock/scripts/collect_dart_insider_daily.py), [daily_pipeline.yml](file:///c:/Users/kyung/project/stock/.github/workflows/daily_pipeline.yml#L549-L572) |
| **4C** | KRX 유니버스 확장 (`36 → 120`, FDR 격리 캐시) | `KRX_BASE_36` `IC +0.0415 / ΔSR +0.19` vs `KRX_EXPANDED_120` `IC +0.0130 / ΔSR 0.00` | **미적용 (기각)** | [krx_breadth_expansion_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/krx_breadth_expansion_ab.json) |
| **5** | 검증된 함정 재발 방지 가드레일 | 고정 TP 비활성(`None`), `-8.5%/-25%`, 프록시 `weight=0.0`, `use_ranking_objective=False` | **적용 (회귀 테스트 잠금)** | [test_longterm_opt_guardrails_20261228.py](file:///c:/Users/kyung/project/stock/tests/test_longterm_opt_guardrails_20261228.py) |

---

## 2. 세부 실험 수치

### 2.1 Suite 1A — 위성 리밸런싱 주기 × KRX STT 허들 (`SAT_W10_K26_V35_ENG`, `2000-03 ~ 2026-08`)
| 설정 | `1.0×` CAGR | `1.5×` CAGR | `1.5×` SR | MDD | 회전율 | 누적 마찰(bps) | `p>base` |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`F10_KRX045` (현행)** | **19.88%** | **19.40%** | **1.13** | -18.91% | 12.59× | 2,181.8 | — |
| `F15_KRX045` | 18.81% | 18.42% | 1.08 | -18.61% | 10.34× | 1,799.1 | 0.200 |
| `F20_KRX045` | 17.78% | 17.44% | 1.03 | -18.78% | 8.96× | 1,583.1 | 0.056 |
| `F24_KRX045` | 17.32% | 17.01% | 1.01 | -23.29% | 7.91× | 1,437.0 | 0.086 |
| `F30_KRX045` | 16.49% | 16.22% | 0.97 | -19.91% | 7.01× | 1,255.7 | **0.017** |
| `F10_KRX060` | 19.37% | 18.90% | 1.11 | -19.13% | 12.53× | 2,172.2 | **0.038** |
| `F10_KRX080` | 19.04% | 18.56% | 1.09 | -19.90% | 12.52× | 2,180.9 | **0.017** |

### 2.2 Suite 2 — 유휴현금 스윕 (`max_abs_diff = 4.337e-19`, 이중계산 0)
| 스윕 대상 | CAGR | Vol | Sharpe | MDD | 스윕 비용(bps) | `p>RF` |
|---|---:|---:|---:|---:|---:|---:|
| **`CASH_RF_ONLY` (현행)** | 19.88% | **14.87%** | **1.16** | **-18.91%** | **0.0** | — |
| `SWEEP_TBILL_US` | 20.05% | 17.07% | 1.04 | -22.65% | 588.5 | **0.049** |
| `SWEEP_SAFE_HAVEN_50_50` | 20.71% | 17.24% | 1.06 | -22.79% | 1,176.9 | 0.099 |
| `SWEEP_AGG_BOND` | 21.04% | 18.40% | 1.02 | -34.19% | 1,176.9 | 0.071 |
| `SWEEP_CORE_KRW_TR_DYNLEV` | 20.08% | 17.11% | 1.04 | -22.30% | 1,765.4 | **0.036** |

### 2.3 Suite 3C1 — `ENGINE_BASE_ALPHA` + `CatBoostRanker(YetiRank)` 하이브리드 (`2006-01 ~ 2026-08`)
| 블렌드 | `1.0×` CAGR | `1.5×` CAGR | `1.5×` SR | MDD | 회전율 | 95% CI (`ΔSR`) | `p>ENG` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `ENGINE_RAW` | 17.14% | 16.64% | 0.96 | -19.46% | 13.52× | — | — |
| `ENG85_CAT15` | 18.39% | 17.89% | 1.02 | -21.70% | 14.00× | `[-0.0398, +0.1664]` | 0.890 |
| `ENG75_CAT25` | 18.35% | 17.84% | 1.03 | -21.54% | 13.96× | `[-0.0576, +0.1889]` | 0.868 |
| **`ENG65_CAT35`** | **18.82%** | **18.31%** | **1.07** | -19.93% | 14.07× | `[-0.0232, +0.2475]` | **0.945** |
| **`ENG80_XGB10_CAT10`** | **18.72%** | **18.22%** | **1.05** | -20.91% | 13.86× | `[-0.0220, +0.2103]` | **0.943** |

---

## 3. 참고 및 외부 블로커
- `yfinance`는 본 환경에서 `YFRateLimitError (429)`로 신규 다운로드 차단됨(`FinanceDataReader`는 정상).
- `paid_delisted_ohlcv_vendor=False`, `KIS` 실계좌/VTS 자격증명, 60영업일 포워드 섀도우 미충족 상태는 변동 없음(`live_promotion=BLOCKED`).
- `KRW_TR_DYNLEV DYNFIN_200`과 `ENG65_CAT35` / `ENG80_XGB10_CAT10`은 다음 섀도우 추적에서 1순위 병행 관찰 대상입니다.
