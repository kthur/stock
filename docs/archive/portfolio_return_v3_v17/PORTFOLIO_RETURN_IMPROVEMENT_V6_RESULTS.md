# 장기 순수익률 개선 계획 v6 후속 실행 결과 보고서

> **기준일**: 2026-12-24 | **기준 계획**: [PORTFOLIO_RETURN_IMPROVEMENT_V6.md](./PORTFOLIO_RETURN_IMPROVEMENT_V6.md) | **상태**: `SHADOW_ONLY` (`R3` 연구 대조군 동결, 실전 승격·자동 주문 보류)  
> **산출물**: `scratch/return_improvement_v6/followthrough_20261224_000735/` (`elapsed=4369.0s`, `synthetic_rows=0`, `schedule_sha256=c3f08b8b...`, `annual_rules_sha256=6b8d71f7...`)

---

## 1. 핵심 결론 요약

| 구분 | 판정 | 핵심 근거 |
|---|---|---|
| **P0 실시간 연동** | **완료** | [portfolio_oms_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/portfolio_oms_stage.py)에서 가격 결측·거래정지 플래그·제3통화 FX 결측 종목을 `_non_tradable_syms`로 수집해 강제 매도 및 트레일링 스톱 생성을 차단하고 `oms_engine.generate_order_plan(..., non_tradable_symbols=...)`로 전달 완료. |
| **P0 정지→재개 재생** | **통과** | `halt_resume_partial_proof.json`: 정지 2일간 `stale_valuation=True`, `blocked_fills=0`, `halt_day_orders_generated=0`, 재개 후 부분 체결(`1/3`) + 잔량 취소(`PARTIALLY_FILLED_CANCELLED`), `reconcile_diff_krw=0.0`, `qty_mismatches=0`. |
| **P1 2021년 5~9월 귀속** | **원인 규명** | `selection − R3 = −74.53bp`(잔차 `≤ 0.01원`). 단일 결정 45행 중 종목 교체가 발생한 행은 **1건**(`2021-05-10` `sector_rotation`: `EXPO`/`HALO`), 나머지 22건은 **`WEIGHT_ONLY_CHANGE`**. `2021-08-18`(최악일 `08-23`)에서 `mq_factor` 원복 `+8.37bp`, `sector_rotation` 원복 `−6.95bp`, `vcp_rule` 원복 `−1.63bp`. 단, 전체 `−74.53bp`의 상당분(`ma_ret_diff=−503,475원`)은 2021년 5월 이전 경로 누적 편차에서 기인. |
| **P1 활성 12+3 개별 검증** | **전원 보류(`R3` 동결)** | 112행(활성 12종 `LOO`/`ANN08` + 위험 3종 `LOO`/`ALL_3` × 4 스트레스) 전수 `crises=5/5`, `pnl_diff=0.0원`. **모든 95% 신뢰구간이 0을 포함**. `mq_factor` 제외 시 4개 조건 모두 크게 악화(`−16.16 / −8.13 / −26.59 / −29.22bp`). `ANN08_sector_rotation`·`ANN08_cross_asset_spillover`는 4개 조건 양수였으나 CI가 0을 포함하고 최악 36개월(A00 대비)이 소폭 악화돼 보류. |
| **LOYO 안정성** | **확인** | `R3 − A00`은 2006~2025년 중 어느 1년을 제외해도 최소 **`+1.1711%p`**(2006년 제외) ~ 최대 **`+1.6718%p`**(2023년 제외) 유지. |

> [!IMPORTANT]
> 기존 격리 벤치마크(`benchmarks/30year/`, `QUARANTINED`)와 사후 스케일링은 사용하지 않았습니다. 모든 수치는 비스케일 원화 단일원장(`synthetic_rows=0`, `strict_pit=True`, 76종목) 기준입니다.

---

## 2. P0 실시간 호출부 연동 및 정지→재개→부분체결→취소 증명

- **실시간 연동**: [portfolio_oms_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/portfolio_oms_stage.py#L275-L420)
  - `_is_halted_or_missing_fx()` 및 `_is_valid_pos_num()`으로 `top_picks_dicts`·`curr_holdings`·`infer_data_dict`를 사전 점검.
  - 차단 보유 종목은 위험/현금 회계에는 유지하되 강제 `"SELL"` 행 추가를 생략하고, `generate_order_plan(..., non_tradable_symbols=_non_tradable_syms)` 및 트레일링 스톱 평가 대상에서 제외.
  - 회귀 테스트 [test_return_improvement_v6_followthrough.py](file:///c:/Users/kyung/project/stock/tests/test_return_improvement_v6_followthrough.py)에서 `HALTED_HOLD`(가격 `NaN`), `THIRD_FX_HOLD`(`JPY` FX 결측), `BAD_PX`(목표 가격 `NaN`) 차단 및 `NORM_EXIT` 정상 매도 유지를 검증.
- **정지→재개→부분체결→취소 실측** (`halt_resume_proof/halt_resume_partial_proof.json`):
  - `replay_halt_stale_days=2`, `replay_total_fills=2`, `replay_blocked_fills=0`, `replay_max_diff_krw=0.0`
  - `halt_day_orders_generated=0`, `resume_sell_order_qty=3`, `resume_partial_filled_qty=1`, `resume_cancel_status=PARTIALLY_FILLED_CANCELLED`, `remaining_shares_after_cancel=2`, `reserved_buy_qty_remaining={}`
  - `reconcile_passed=true`, `reconcile_diff_krw=0.0`, `reconcile_qty_mismatches=0`, `all_ok=true`.

---

## 3. P1 2021년 5~9월 단일 전략 원복 인과 귀속

`review_c8975d45/annual.csv` 기반 `selection` 경로의 `2021-05-01..2021-09-30` 로그수익률 차이는 `R3` 대비 **`−74.53bp`**(원금 1억원 환산 `ALL_TO_R3 = +814,734.17원`: `ma_ret +503,474.73`, `stk_ret +323,497.96`, `borrow −10,125.22`, `friction −2,113.31`, 잔차 `0.01원`)로 정확히 재현됐습니다.

### 3.1 전체 창(`2021-05..09`) 단일 전략 원복 상위 변화 (`loss_attr_2021_05_09_summary.csv`)

| 원복 전략 | `selection` 대비 logdiff (bp) | 원화 차이 (원) | 주식 기여 (원) | 멀티에셋 기여 (원) | 잔차 (원) |
|---|---:|---:|---:|---:|---:|
| `ALL_TO_R3` | +74.5332 | +814,734.17 | +323,497.96 | +503,474.73 | +0.01 |
| `mq_factor` | **+8.5981** | **+93,677.75** | +96,090.73 | −1,878.19 | 0.00 |
| `sector_rotation` | **−5.9755** | **−65,056.98** | −69,474.35 | +3,451.27 | 0.00 |
| `card_factor` | −0.6761 | −7,363.22 | −8,072.42 | +834.89 | −0.01 |
| `vcp_rule` | −0.2510 | −2,733.45 | −3,594.10 | +897.70 | −0.01 |
| `dual_correction` | +0.0962 | +1,047.99 | +791.01 | +299.74 | −0.01 |
| `stat_arb` | +0.0584 | +635.74 | +594.02 | +49.51 | 0.00 |

### 3.2 핵심 3개 결정일 단일 전략 원복 (`loss_attr_2021_05_09_events.csv`)

| 결정일 (체결→종료) | 최악일 | 전략 | 유형 | 최악일 Δbp | 구간 Δbp | 최대 비중차 (%p) | 총 차이 (원) |
|---|---|---|---|---:|---:|---:|---:|
| `2021-05-10` (`05-11`→`05-26`) | `2021-05-13` | `sector_rotation` | **`RANK_SELECTION_CHANGE`** (`+EXPO/-HALO`) | +0.5592 | +0.2246 | 0.176 | +2,235.90 |
| `2021-07-15` (`07-16`→`08-02`) | `2021-07-20` | `sector_rotation` | `WEIGHT_ONLY_CHANGE` | +0.0073 | +0.3732 | 0.019 | +3,771.81 |
| `2021-07-15` (`07-16`→`08-02`) | `2021-07-20` | `vcp_rule` | `WEIGHT_ONLY_CHANGE` | +0.0295 | +0.1741 | 0.025 | +1,759.35 |
| `2021-08-18` (`08-19`→`09-03`) | `2021-08-23` | `mq_factor` | `WEIGHT_ONLY_CHANGE` | **+5.6800** | **+8.3734** | 0.450 | +85,262.50 |
| `2021-08-18` (`08-19`→`09-03`) | `2021-08-23` | `sector_rotation` | `WEIGHT_ONLY_CHANGE` | **−4.6322** | **−6.9524** | 0.374 | −70,739.09 |
| `2021-08-18` (`08-19`→`09-03`) | `2021-08-23` | `vcp_rule` | `WEIGHT_ONLY_CHANGE` | −1.1288 | −1.6310 | 0.089 | −16,599.48 |
| `2021-08-18` (`08-19`→`09-03`) | `2021-08-23` | `card_factor` | `WEIGHT_ONLY_CHANGE` | −0.4701 | −0.6658 | 0.037 | −6,776.71 |

> 45개 단일 결정 행 중 `RANK_SELECTION_CHANGE`는 `2021-05-10` `sector_rotation` 1건뿐이었고, 22건은 순위 변동 없는 **`WEIGHT_ONLY_CHANGE`**였습니다. 모든 행에서 `pre_pos` 이전 수익률이 비트 일치했고 `recon_residual_krw <= 0.01원`입니다.

---

## 4. P1 활성 12종 + 위험 조정 3종 단독 검증 (`individual_12plus3_v6.csv`)

기준 `R3`: 기본 `12.0597%`, 최악 36개월(A00 대비) `−1.7958%p`, 최근 5년 `16.3598%`.

### 4.1 활성 12종 종목 선택 전략 — 제거(`LOO`) vs 연간 0.8 감액(`ANN08`)

| 전략 | 실험 | 기본 Δbp | 비용 Δbp | 지연 Δbp | 동시 Δbp | 95% CI vs R3 (%p) | R3 승수 | 최악36 vs A00 | 재정규화 최대차 (%p) | 판정 |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|---|
| `vcp_rule` (4) | `DROP` | −2.24 | +2.61 | +1.95 | −9.04 | [−0.1958, +0.1639] | 10 | −2.1841 | — | 유지 |
| `vcp_rule` (4) | `ANN08` | −0.16 | +1.49 | −0.07 | +4.80 | [−0.0565, +0.0459] | 9 | −1.7539 | 5.2633 | 보류 |
| `stat_arb` (7) | `DROP` | −0.46 | −0.17 | −7.84 | +0.29 | [−0.0372, +0.0283] | 10 | −1.7780 | — | 유지 |
| `stat_arb` (7) | `ANN08` | +0.45 | −0.77 | −2.00 | +0.11 | [−0.0092, +0.0242] | 7 | −1.7879 | 1.4737 | 보류 |
| `sector_rotation` (8) | `DROP` | +0.98 | +5.14 | +0.94 | −17.64 | [−0.1922, +0.2254] | 9 | −2.0666 | — | 유지 |
| `sector_rotation` (8) | `ANN08` | **+2.25** | **+1.04** | **+0.70** | **+4.92** | [−0.0141, +0.0683] | 9 | −1.8075 | 5.4249 | **보류(탐색 1순위)** |
| `rim_valuation` (9) | `DROP` | +3.22 | +1.67 | −2.37 | +4.65 | [−0.0053, +0.0790] | 12 | −1.7998 | — | 유지 |
| `rim_valuation` (9) | `ANN08` | +0.01 | +0.01 | +0.01 | +0.02 | [−0.0001, +0.0004] | 5 | −1.7958 | 2.9744 | 보류(미미) |
| **`mq_factor` (11)** | **`DROP`** | **−16.16** | **−8.13** | **−26.59** | **−29.22** | [−0.5704, +0.1857] | 9 | −1.1520 | — | **핵심 알파(필수 유지)** |
| `mq_factor` (11) | `ANN08` | −0.25 | −0.32 | −0.17 | −0.77 | [−0.0202, +0.0133] | 9 | −1.8151 | 5.5064 | 기각 |
| `short_term_reversal` (14) | `DROP` | −2.65 | −2.83 | −1.88 | +1.52 | [−0.1138, +0.0251] | 11 | −2.0541 | — | 유지 |
| `short_term_reversal` (14) | `ANN08` | +0.01 | −0.02 | −0.00 | +0.00 | [−0.0001, +0.0003] | 6 | −1.7958 | 0.4630 | 보류(미미) |
| `card_factor` (16) | `DROP` | +1.32 | +2.12 | −8.60 | −2.06 | [−0.1053, +0.1403] | 16 | −1.9940 | — | 유지 |
| `card_factor` (16) | `ANN08` | +0.16 | −0.49 | +1.25 | +2.40 | [−0.0007, +0.0044] | 6 | −1.7920 | 3.1270 | 보류 |
| `accruals_quality` (24) | `DROP` | +1.09 | +1.00 | +0.03 | −1.75 | [−0.0072, +0.0391] | 3 | −1.8166 | — | 유지 |
| `accruals_quality` (24) | `ANN08` | −0.02 | −0.03 | −0.02 | −0.01 | [−0.0006, +0.0000] | 1 | −1.7959 | 2.2254 | 보류 |
| `cross_asset_spillover` (32) | `DROP` | −5.89 | +14.52 | −4.94 | +4.55 | [−0.3479, +0.1442] | 12 | −1.7883 | — | 유지 |
| `cross_asset_spillover` (32) | `ANN08` | **+0.64** | **+0.67** | **+1.25** | **+1.27** | [−0.0050, +0.0188] | 7 | −1.7966 | 5.0590 | 보류(탐색 후보) |
| `range_expansion_breakout` (34) | `DROP` | −0.67 | −0.57 | −3.04 | −1.36 | [−0.0246, +0.0102] | 14 | −1.7997 | — | 유지 |
| `range_expansion_breakout` (34) | `ANN08` | +0.19 | +0.23 | +0.05 | +0.06 | [−0.0006, +0.0056] | 5 | −1.7962 | 0.3312 | 보류(미미) |
| `dual_correction` (35) | `DROP` | −1.86 | −2.26 | −0.41 | +3.84 | [−0.1056, +0.0360] | 13 | −2.0280 | — | 유지 |
| `dual_correction` (35) | `ANN08` | −3.72 | −3.44 | +0.10 | +0.09 | [−0.1213, +0.0039] | 7 | −2.0588 | 0.7068 | 기각 |
| `overnight_gap_reversal` (37) | `DROP` | −6.57 | +8.75 | −7.52 | −3.63 | [−0.2540, +0.0491] | 11 | −1.7881 | — | 유지 |
| `overnight_gap_reversal` (37) | `ANN08` | 0.00 | −0.01 | −0.01 | −0.03 | [−0.0001, +0.0002] | 11 | −1.7954 | 0.4630 | 보류(미미) |

- 참고: `mq_factor` 제거 시 20년 전체는 크게 악화되지만 **2021~2025년 단독으로는 `16.8619%` vs R3 `16.3598%`**, 변동성 `14.3687%` vs `14.5310%`, 최악 36개월(A00 대비) `−1.1520%p` vs `−1.7958%p`였습니다. 최근 5년 `R3 − A00` 열세 분석의 핵심 단서입니다.

### 4.2 활성 위험 조정 3종 (`17·21·22`) 분리 검증

| 실험 | 기본 Δbp | 비용 Δbp | 지연 Δbp | 동시 Δbp | 95% CI vs R3 (%p) | 기본 MDD | 최악36 vs A00 | 판정 |
|---|---:|---:|---:|---:|---|---:|---:|---|
| `RISK_DROP_latr_factor` (17) | −12.49 | +7.54 | −6.35 | −2.62 | [−0.3719, +0.0446] | −16.5621% | −2.0537%p | 유지 |
| `RISK_DROP_factor_neutralized` (21) | +0.37 | +0.18 | −2.84 | −0.78 | [−0.0111, +0.0192] | −16.5352% | −1.7962%p | 유지 |
| `RISK_DROP_vol_target` (22) | −10.37 | +9.22 | −6.38 | −4.33 | [−0.3674, +0.0477] | −16.5625% | −1.7640%p | 유지 |
| `RISK_DROP_ALL_3` | −13.05 | +6.15 | −9.56 | −5.24 | [−0.3743, +0.0400] | −16.5352% | −2.0862%p | 유지 |

---

## 5. Leave-One-Year-Out 안정성 (`loyo_r3_vs_a00.csv`)

- 2006~2025년 중 어느 단일 연도를 제거해도 `R3 − A00` 연복리 격차는 최소 **`+1.1711%p`**(2006년 제외: `11.4084%` vs `10.2373%`) ~ 최대 **`+1.6718%p`**(2023년 제외: `12.4827%` vs `10.8109%`)로 전 구간 양수입니다.

---

## 6. 검증 결과

- `pytest`: **73/73 통과** (신규 V6 후속 3 + V6 11 + V5 후속 6 + V5 11 + V4 18 + V3 9 + P0 OMS 10 + `test_architecture_boundaries.py` 5/5).
- `ruff check` (`E9,F63,F7,F82,F401,F841`): 통과 (`RUFF_OK`).
- `bandit -q -ll` (`src/pipeline/portfolio_oms_stage.py`, `src/execution/oms_engine.py`): 통과 (`BANDIT_OK`).
- **남은 외부 선결 과제**: ① 로컬 미확보 상폐 26종 원자료 확보, ② ETF 프록시 8종 및 현물환 5종(`TWD`/`SGD`/`CNY`/`CAD`/`BRL`) 데이터 연결, ③ 25개 대체 점수 전략의 원본 공시/수급/실체결 시각(`available_at`, `first_fill_at`) 확보, ④ 동결 후 미사용 신규 60거래일 모의 계좌 검증.
