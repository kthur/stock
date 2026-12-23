# 장기 순수익률 개선 계획 v5 후속 실행 결과 보고서

> **후속 정정** · [v6 검증 내역](./PORTFOLIO_RETURN_IMPROVEMENT_V6.md#audit)에서 W6의 차단 종목 체결, R1의 손익 분류, 현지 거래일 중복과 신호 가중치를 정정했다. 아래 수치는 당시 실행 기록으로 보존한다.

> **기준일**: 2026-12-23 | **기준 계획**: [PORTFOLIO_RETURN_IMPROVEMENT_V5.md](./PORTFOLIO_RETURN_IMPROVEMENT_V5.md) | **상태**: `SHADOW_ONLY` (실전 승격·자동 주문 보류)  
> **주요 산출물**:
> - 전체 P0~P2 스위트: `scratch/return_improvement_v5/followthrough_20261223_184025/` (`elapsed=4331.9s`, `synthetic_rows=0`, `schedule_sha256=c3f08b8b...`)
> - W6 경로 버그 수정 재실행: `scratch/return_improvement_v5/w6_fixed_20261223/` (`elapsed=206.6s`, `_build_w6_lookups` `pipe` → `ma` 수정본)

---

## 1. 핵심 결론 요약

| 구분 | 판정 | 핵심 근거 |
|---|---|---|
| **P0 자료** | **부분 복원 확인 / 미확보 26종 잔존** | 제외 41종 중 **15종 실측 parquet 존재**(상폐 `008400` C&중공업 포함, 합성 0건). 91종 확장 시 C `11.9771% → 12.1920%` (`+0.2149%p`), R3 `12.0597% → 12.2347%` (`+0.1750%p`). `008400`은 상폐 전 청산(6일 보유, `delist=0`)돼 회수율 `0.0/0.2/0.5` 민감도 동일. **26종 상폐 원자료는 로컬 부재**. |
| **P0 집행** | **대사 통과 / 매핑·로트 병목 잔존** | W6 4계정(`A00`, `A11`, `C`, `R3`) 전량 `max_unexplained_diff=0.0원`, `qty_mismatches=0`, 장애 주입 5종 전량 탐지, `all_allocation_bridge.csv`·`gate_events.csv` **`order_id` 연결 완료**. 단, 6월 17일 C 목표 88.250% 중 미매핑 8건 `56.717%`, 1주 미만 2건 `0.952%`로 전 계정 L1 경보 중단 유지. |
| **P1 위험 (R1)** | **2021~2025년 조기 축소 역효과 인과 입증** | A10 위험 축소 이벤트 **83건** 중 실감액 **63건**(위기 23건 별도, 비감액 20건 0.0)을 동일 상태 복제(`suppress_risk_down_bars`)로 인과 대조. **2021~2025년 16건**(비위기 14건 + 위기 2건)에서 60일 평균 `-0.3277%p`, 반등 놓침 합계 `-5.3307%p`, 추가 마찰 `+3.48bp`. |
| **P1 종목 선택** | **6종 × 확인 봉수 1/2 전원 보류** | 6개 개별 현지 적응 규칙(`vcp_rule`, `range_expansion_breakout`, `mq_factor`, `stat_arb`, `short_term_reversal`, `dual_correction`) 모두 `confirm_bars=1/2`에서 **1일 지연 스트레스 열세 또는 무변화(`+0.0001%p`)**로 채택 보류. |
| **P2 재검증** | **R3 우위 일관 / 승수·지연 기준 미달 셀 존재** | `offset {0,4,8} × lag {0,1,2} × capital {1천만,1억,10억}` **27개 조합(81회)** 전수에서 **`R3 > C` 27/27**, **`R3 − A00 >= +0.50%p` 27/27**(최소 `+0.7379%p`, 중앙 `+1.1700%p`, 최대 `+1.5280%p`), **위기 5/5 27/27**. 단, 연간 승수 `>= 12/20`은 **11/27셀**만 충족. |

> [!IMPORTANT]
> 기존 격리 벤치마크(`benchmarks/30year/`, `QUARANTINED`)와 사후 수익률 스케일링은 일절 사용하지 않았습니다. 모든 수치는 비스케일 원화 단일원장(`synthetic_rows=0`) 기준입니다.

---

## 2. P0 자료 — 제외 41종 감사 및 91종 실측 확장

### 2.1 제외 41종 현황 (`missing_41_audit.csv`)

- **`PARTIAL_POST_LISTING` (15종, 실측 parquet 존재·상장일 이후 캐시 시작)**: KOSPI 13종 생존(`000270`, `000660`, `000810`, `003550`, `005380`, `005490`, `005930`, `006400`, `009150`, `010130`, `012330`, `015760`, `035720`), KOSPI **상폐 1종**(`008400`, C&중공업, `1997-06-24..2009-05-12`, `BANKRUPTCY`, `2009-05-13`), KOSDAQ 1종 생존(`028300`).
  - 데이터 품질 특이사항: `008400` parquet은 반복 감자·병합 조정으로 `close` 최대 `9,999,999` / 최소 `165`를 기록(`EXTREME_ADJ_CLOSE_MAX=9999999_MIN=165`).
- **`UNAVAILABLE` (26종, 전부 상폐·로컬 parquet 및 `stock_prices.db` 0행)**: SP500 6(`ENE`, `LEH`, `WM`, `BSC`, `WB`, `CC`), NASDAQ 5(`WCOM`, `IPET`, `WBVN`, `ETYS`, `CMRC`), RUSSELL2000 4(`NEW`, `TMA`, `BBI`, `GTAT`), KOSPI 6(`001490`, `001550`, `001720`, `002210`, `005230`, `005300`), KOSDAQ 5(`018310`, `032500`, `035610`, `038530`, `042940`).

### 2.2 엄격 76종 vs 실측 91종(합성 보정 0건) 및 `008400` 회수율 민감도 (`delisting_sensitivity.csv`)

별도 `factor_cache_91`을 분리 적용하고 상장/캐시 이전 소급 채움 없이 실행했습니다.

| 유니버스 | `008400` 회수율 | 모델 | 평가 CAGR | A00 대비 | Sharpe | MDD | 변동성 | 승수/20 | 2021~25 | 2026 YTD | `008400` 보유일 | 상폐 정산 |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| STRICT_76 | — | A00 | 10.5626% | 기준 | 0.6228 | −16.9664% | 14.6338% | — | 17.4646% | +12.48% | 0 | 0 |
| STRICT_76 | — | C | 11.9771% | +1.4145%p | 0.7144 | −16.5925% | 14.5119% | 12 | 16.0332% | +7.57% | 0 | 0 |
| STRICT_76 | — | R3 | 12.0597% | +1.4971%p | 0.7188 | −16.5625% | 14.5310% | 12 | 16.3598% | +9.23% | 0 | 0 |
| REAL_PARQUET_91 | 0.0 | A00 | 10.5626% | 기준 | 0.6228 | −16.9664% | 14.6338% | — | 17.4646% | +12.48% | 0 | 0 |
| REAL_PARQUET_91 | 0.0 / 0.2 / 0.5 | C | 12.1920% | +1.6293%p | 0.7246 | −15.8921% | 14.5892% | 12 | 16.2587% | +8.36% | 6 | 0 |
| REAL_PARQUET_91 | 0.0 / 0.2 / 0.5 | R3 | 12.2347% | +1.6721%p | 0.7260 | −15.9283% | 14.6180% | 13 | 16.5511% | +8.73% | 6 | 0 |

### 2.3 미확보 상폐 26종 분석적 헤어컷 시나리오 (`missing_delisted_haircut_sensitivity.csv`, 실측 아님)

2006~2025년 평가 구간에 상폐일이 걸치는 미확보 종목은 **11종**(`2007: NEW`, `2008: BSC, CC, LEH, WB, WM`, `2009: 038530, TMA`, `2010: BBI`, `2013: 001720`, `2014: GTAT`)입니다. 각 종목에 전액 손실(`-100%`)이 1회 발생했다고 가정한 단순 상한 민감도는 다음과 같습니다.

| 가정 종목당 비중 | 20년 누적 드래그 | 연환산 CAGR 드래그 | 비고 |
|---:|---:|---:|---|
| 0.5% | −5.3645% | −0.2753%p | 시나리오 가정 전용 (원자료 미복구) |
| 1.0% | −10.4662% | −0.5512%p | 시나리오 가정 전용 |
| 2.0% | −19.9269% | −1.1050%p | 시나리오 가정 전용 |
| 5.0% | −43.1200% | −2.7817%p | 시나리오 가정 전용 |

---

## 3. P0 집행 — W6 60일 재생(`order_id` 연결) 및 병목 해결표

> [!NOTE]
> 초기 실행(`followthrough_20261223_184025`)에서 `_build_w6_lookups` 호출 시 `ma` 대신 `pipe`를 전달해 ETF 3종(`SECTOR_SEMIS`/`SECTOR_TECH`/`COMMODITY_DBC`)이 `MISSING_ADV`로 차단된 버그를 발견·수정([v5_followthrough.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/v5_followthrough.py#L971-L973))하고 `w6_fixed_20261223`으로 재검증했습니다.

### 3.1 60일 운영·진단 재생 (`w6_fixed_20261223/w6_summary.json`)

| 계정 | 운영 체결 / 진단 체결 | 운영 평균 현금 | 최초 중단일 | 중단 시 5일 L1 | 최대 5일 L1 | 초과일 | 미설명 차이 | 수량 불일치 |
|---|---:|---:|---|---:|---:|---:|---:|---:|
| `A00` | 2 / 15 | 93.28% | 2026-06-17 | 0.1688 | 0.8494 | 54 | 0.0원 | 0 |
| `A11` | 15 / 104 | 75.68% | 2026-06-18 | 0.2390 | 0.6325 | 53 | 0.0원 | 0 |
| `C` | 15 / 104 | 75.68% | 2026-06-18 | 0.2389 | 0.6324 | 53 | 0.0원 | 0 |
| `R3` | 17 / 111 | 75.29% | 2026-06-18 | 0.2365 | 0.6285 | 53 | 0.0원 | 0 |

- `C_DIAG` 종목-일자 `FILLED` 93건 전량 `order_id`·`fill_id` 연결 완료(분할 주문으로 `execution_logs` 총 104행).
- 미국 독립기념일 관측 휴장일 `2026-07-03`에는 미국 ETF 5종(`COMMODITY_DBC`, `CREDIT_EM`, `CREDIT_HY`, `SECTOR_SEMIS`, `SECTOR_TECH`)이 `MISSING_ADV`로 정상 차단됐습니다.
- 장애 주입 5종(`missed_fill`, `fee_drop_2krw`, `price_diff_1000krw`, `duplicate_fill`, `partial_fill_cancel`) 전량 탐지(`all_faults_caught: true`).

### 3.2 2026-06-17 미체결 10건 해결 계획 (`execution_gap_remediation_plan.csv`)

| 단계 | 종목 | 통화 | FX 상태 | C 목표비중 | R3 목표비중 | 문서화 대체 티커 | 현재 상태 |
|---|---|---|---|---:|---:|---|---|
| `INSTRUMENT_MAP` | `TAIWAN_TWSE` | TWD | `MISSING_SPOT_FX` | 14.430% | 14.240% | `EWT` | 로컬 ETF/FX 부재 |
| `INSTRUMENT_MAP` | `SINGAPORE_SGX` | SGD | `MISSING_SPOT_FX` | 13.020% | 12.850% | `EWS` | 로컬 ETF/FX 부재 |
| `INSTRUMENT_MAP` | `CHINA_SZSE` | CNY | `MISSING_SPOT_FX` | 9.650% | 9.520% | `CNYA` | 로컬 ETF/FX 부재 |
| `INSTRUMENT_MAP` | `CANADA_TSX` | CAD | `MISSING_SPOT_FX` | 5.270% | 5.200% | `EWC` | 로컬 ETF/FX 부재 |
| `INSTRUMENT_MAP` | `NASDAQ` | USD | `MACRO_EXT_USDKRW` | 4.402% | 4.295% | `QQQ` | 로컬 ETF 부재 |
| `INSTRUMENT_MAP` | `JAPAN_TSE` | JPY | `MACRO_EXT_USDKRW_DIV_USDJPY` | 3.950% | 3.950% | `EWJ` | 로컬 ETF 부재 |
| `INSTRUMENT_MAP` | `KOSPI` | KRW | `IDENTITY_KRW` | 3.225% | 3.325% | `069500.KS` | 로컬 ETF 부재 |
| `INSTRUMENT_MAP` | `BRAZIL_B3` | BRL | `MISSING_SPOT_FX` | 2.770% | 2.730% | `EWZ` | 로컬 ETF/FX 부재 |
| `LOT_FLOOR_DELTA` | `AVGO` | USD | `MACRO_EXT_USDKRW` | 0.508% | 0.434% | `AVGO` | `raw_qty=0.8602` (<1주) |
| `LOT_FLOOR_DELTA` | `032830` | KRW | `IDENTITY_KRW` | 0.444% | 0.592% | `032830` | `raw_qty=0.9933` (<1주) |

---

## 4. P1 위험 — R1 단일 이벤트 인과 복제 대조 (`r1_counterfactual_summary.csv`)

A10의 `no_delay_risk_only` 조기 축소를 해당 바 1개에서만 끈 복제본(`suppress_risk_down_bars={bar_idx}`)을 `bar_idx + 65`까지 실행해 동일 보유 조건에서 인과 손익을 분리했습니다. (위기 안전 게이트는 억제하지 않음.)

| 그룹 | 건수 | 5일 평균 (%p) | 20일 평균 (%p) | 60일 평균 (%p) | 60일 손실 회피 합 (%p) | 60일 반등 놓침 합 (%p) | 60일 승률 | 60일 추가 마찰 (bp) | 재매수 중앙 (일) | 복원 중앙 (일) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `ALL_EVENTS` | 83 | −0.0173 | −0.0158 | −0.0437 | +0.8197 | −4.4439 | 28.9% | +1.35 | 13.0 | 25.0 |
| `ACTUAL_REDUCTIONS` | 63 | −0.0229 | −0.0209 | −0.0575 | +0.8197 | −4.4439 | 38.1% | +1.77 | 13.0 | 25.0 |
| `NON_REDUCTIONS` | 20 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | — | 0.00 | — | — |
| `CRISIS_FLAGGED` | 23 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | — | 0.00 | 13.0 | — |
| `NON_CRISIS_REDUCTIONS` | 60 | −0.0240 | −0.0219 | −0.0604 | +0.8197 | −4.4439 | 40.0% | +1.86 | 13.0 | 25.0 |
| **`RECENT_2021_2025_ALL`** | **16** | **−0.1363** | **−0.2058** | **−0.3277** | **+0.0875** | **−5.3307** | **31.2%** | **+3.48** | **13.0** | **19.0** |

- 2021~2025년 16건 중 2건은 위기(`2022-03-08`, `2022-04-27`, 인과 차이 `0.0000%p`)였고 나머지 **비위기 14건**이 `-5.3307%p` 반등 놓침을 유발했습니다.
- 최대 60일 역효과 이벤트: `2022-02-18` (`SIDEWAYS_HIGH_VOL`, `−2.4203%p`), `2007-08-21` (`−1.2322%p`), `2014-10-21` (`−1.2141%p`), `2021-12-30` (`−1.0104%p`, 추가 마찰 `+30.47bp`), `2025-09-19` (`−0.9218%p`).

---

## 5. P1 종목 선택 — 개별 전략 적응(6종 × 확인 봉수 1/2), 중복도 및 신호 계약

### 5.1 R3 대비 개별 전략 현지 감액(0.8) 결과 (`single_strategy_local_v5.csv`)

기준 `R3`: 기본 `12.0597%`, 비용1.5x `11.0812%`, 지연1일 `11.5543%`, 동시 `10.7150%`, 최악 36개월(A00 대비) `−1.7958%p`.

| 전략 키 | 확인봉 | 감액일 / 전환수 | 기본 ΔR3 (%p) | 비용 ΔR3 (%p) | 지연 ΔR3 (%p) | 동시 ΔR3 (%p) | 95% CI vs R3 (%p, 10k) | 최악36 vs A00 | 판정 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `vcp_rule` | 1 | 8,938 / 1,146 | +0.0026 | +0.0053 | **−0.0479** | +0.0235 | [−0.0047, +0.0109] | −1.7896 | 보류 |
| `vcp_rule` | 2 | 8,905 / 580 | +0.0024 | +0.0055 | **−0.0473** | +0.0246 | [−0.0048, +0.0105] | −1.7957 | 보류 |
| `range_expansion_breakout` | 1 | 8,938 / 1,146 | +0.0001 | +0.0051 | +0.0001 | −0.0002 | [−0.0001, +0.0005] | −1.7954 | 보류(미미) |
| `range_expansion_breakout` | 2 | 8,905 / 580 | +0.0001 | +0.0050 | +0.0000 | −0.0002 | [−0.0001, +0.0004] | −1.7956 | 보류(미미) |
| `mq_factor` | 1 | 4,677 / 1,782 | +0.0080 | +0.0022 | **−0.0159** | −0.0015 | [−0.0107, +0.0288] | −1.8300 | 보류 |
| `mq_factor` | 2 | 4,582 / 916 | +0.0134 | +0.0080 | **−0.0504** | +0.0134 | [−0.0021, +0.0332] | −1.8018 | 보류 |
| `stat_arb` | 1 | 21,318 / 1,815 | +0.0053 | +0.0093 | **−0.0176** | +0.0026 | [−0.0033, +0.0169] | −1.7564 | 보류 |
| `stat_arb` | 2 | 21,408 / 949 | +0.0051 | +0.0093 | **−0.0188** | +0.0016 | [−0.0036, +0.0167] | −1.7566 | 보류 |
| `short_term_reversal` | 1 | 4,261 / 714 | +0.0013 | +0.0064 | **−0.0204** | −0.0002 | [−0.0002, +0.0043] | −1.7960 | 보류 |
| `short_term_reversal` | 2 | 4,249 / 414 | +0.0013 | +0.0063 | **−0.0204** | −0.0002 | [−0.0002, +0.0043] | −1.7960 | 보류 |
| `dual_correction` | 1 | 4,261 / 714 | +0.0014 | +0.0063 | **−0.0204** | −0.0001 | [−0.0002, +0.0044] | −1.7960 | 보류 |
| `dual_correction` | 2 | 4,249 / 414 | +0.0014 | +0.0063 | **−0.0204** | −0.0001 | [−0.0002, +0.0044] | −1.7960 | 보류 |

- `confirm_bars=2`는 모든 전략에서 상태 전환 수를 약 **42~49% 축소**(`1,146→580`, `1,782→916`, `1,815→949`, `714→414`)했으나, **6종 모두 95% 신뢰구간이 0을 포함**하며 지연 스트레스 우위가 사라져 현행 R3에서 추가 적용하지 않습니다.

### 5.2 동일 종목 중복 그룹 분석 (`group_overlap_v5.csv`)

- **`G1_BREAKOUT`**: `vcp_rule` ↔ `vcp_ml` 상위 5종목 중복률 **80.59~94.93%**(Spearman `0.9406~0.9665`). `range_expansion_breakout`과는 `22.66~65.02%`(`0.0302~0.0973`).
- **`G2_MEAN_REV`**: `stat_arb` ↔ `short_term_reversal` `44.04~78.28%`(`0.4643~0.5907`), `short_term_reversal` ↔ `dual_correction` `38.28~77.29%`(`0.4641~0.5798`).
- **`G3_EARNINGS_EVENT`**: `arm_factor` ↔ `earnings_tone_drift` **75.17~100.00%**(`0.8291~0.9936`), `arm_factor` ↔ `sue_sur_decay` **68.20~100.00%**(`0.6540~0.9532`) — 4종 전부 가격·거래량 대체열이므로 원천 공시/컨센서스 복원 전 별도 가중 금지.
- **`G4_FLOW`**: `order_flow` ↔ `inst_foreign_sector` `53.94~80.10%`(`0.5734~0.6279`).

### 5.3 16열 신호 계약 샘플 (`signal_contract_sample.csv`)

- 정확히 V5 §7.2 #1의 **16열**(`strategy_key, model_version, source_kind, market, symbol, available_at, decision_at, first_fill_at, label_end_at, global_regime, local_asof, local_trend, raw_score, weight_before, weight_after, reason`) **400행** 생성.
- 원천 공시/실체결 타임스탬프가 로컬 캐시에 없으므로 `available_at`과 `first_fill_at`은 **공란으로 보존**하고 `reason`에 `UNVERIFIED_AVAILABLE_AT_AND_FIRST_FILL`을 명시했습니다.

---

## 6. P2 재검증 — 27셀(`offset × lag × capital`) 전수 격자 (`grid_27cell_v5.csv`)

81회 매칭 실행 결과, **모든 셀에서 `pnl_attribution_check_diff_krw == 0.0`**, **`R3 > C` 27/27**, **`R3 − A00 >= +0.50%p` 27/27**, **위기 5/5 27/27**이었습니다. 단, 연간 승수 `>= 12/20`은 **11/27셀**(C는 9/27셀)만 통과했습니다.

| 축 | 구간 | `R3 − A00` 최소 | `R3 − A00` 중앙 | `R3 − A00` 최대 | 연간 승수 범위 | 평가 마찰비용 평균 (bp) |
|---|---|---:|---:|---:|---|---:|
| 추가 지연 `extra_lag` | `0` | +1.0853%p | +1.4971%p | +1.5280%p | 10~12 / 20 | — |
| 추가 지연 `extra_lag` | `1` | +1.1207%p | +1.1963%p | +1.2498%p | 10~12 / 20 | — |
| 추가 지연 `extra_lag` | `2` | +0.7379%p | +0.9370%p | +1.0081%p | 9~10 / 20 | — |
| 자본 규모 `capital_krw` | 1천만원 | +1.0017%p | +1.1963%p | +1.5280%p | 10~12 / 20 | 2,441.70 |
| 자본 규모 `capital_krw` | 1억원 | +0.9307%p | +1.1700%p | +1.5015%p | 10~12 / 20 | 3,439.31 |
| 자본 규모 `capital_krw` | 10억원 | +0.7379%p | +1.0888%p | +1.2498%p | 9~11 / 20 | 6,242.05 |

---

## 7. 변경 파일 및 검증 결과

- 코드: [market_adaptation.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/market_adaptation.py), [week6_replay.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/week6_replay.py), [unified_ledger.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/unified_ledger.py), [v5_followthrough.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/v5_followthrough.py)
- 테스트: [test_return_improvement_v5_followthrough.py](file:///c:/Users/kyung/project/stock/tests/test_return_improvement_v5_followthrough.py) (신규 6건)
- 검증 결과:
  - `pytest` **98/98 통과** (신규 V5 후속 6 + V3~V5/OMS/백테스터/아키텍처 77 + 예측모델·앙상블 15)
  - `ruff check` (`E9,F63,F7,F82,F401,F841`) **통과**
  - `bandit -q -ll` (`src/ai/prediction_model.py`, `src/execution/oms_safety_gates.py`, `src/execution/oms_engine.py`, `src/backtest/corporate_actions.py`) **통과**
  - `test_architecture_boundaries.py` **5/5 통과** (0 SCC / 0 upward violations)
