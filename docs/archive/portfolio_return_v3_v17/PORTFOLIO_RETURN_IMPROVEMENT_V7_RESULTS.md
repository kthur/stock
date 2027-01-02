# 장기 순수익률 개선 v7 실행·검증 결과 보고서

> **기준 계획**: [PORTFOLIO_RETURN_IMPROVEMENT_V7.md](./PORTFOLIO_RETURN_IMPROVEMENT_V7.md)  
> **실행 환경**: 오프라인 엄격 시점 캐시(`1996-01-01~2026-08-31`, 엄격 76종목, `synthetic_rows=0`, KRW 기준, 사후 배율 없음)  
> **상태**: **`SHADOW_ONLY`** (실전 승격·자동 주문 반영 보류, 격리된 `benchmarks/30year/` 미사용)  
> **산출물 디렉터리**:
> - Part 1 (§3.1~§3.3, §2.2, §2.3): [followthrough_20261224_022024](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_20261224_022024)
> - Part 2 (§4.3, §5.1, §6.1~§6.3): [followthrough_iso_20261224](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_iso_20261224)

---

## 1. 핵심 요약 및 판정

| 항목 | 수정·구현 내용 | 실측 결과 | 판정 |
|---|---|---|---|
| **§3.1 주문 자격·환율 분리** | `ensemble_risk_stage.py`의 `usdkrw_report_meta` 분리, `portfolio_oms_stage.py` 단일 자격 검사(`_parse_bool_flag`·보유 스냅샷 병합·추론 종가 교차 검증·폴백 환율 거부), `oms_engine.py` `require_valid_fx_rate` | 경계 사례 9/9 PASS, 실제 SQLite `ExecutionOMSEngine` 환율 차단 5/5(`SKIPPED_FX`), 정지일 주문 0건, 재시작 후 중복 `fill_id`·`order_id` 0건, `unexplained_diff_krw=0.0` | **코드 수정 완료** (외부 ETF 8개·현물환 5개 부재로 W6 실상품 재생은 미완료) |
| **§3.2~3.3 모집단·상폐 정산** | 117종 원시 상태·`008400` 상한값 정밀 집계, 강제 보유 상폐 정산(회수율 `0/20/50%`) 및 이중 이벤트 멱등성 대사 | `STRICT_PASS_76=76`, `PARTIAL_15=15`, `MISSING_26=26`, `NOT_AVAILABLE_OFFLINE=13`(ETF 8+현물환 5). `008400` 249행 `9,999,999`(보간 없음). 강제 보유 `0/20/50%` 현금 차이 `0.00원` | **정산 수식 검증 완료** (누락 26종 외부 원자료 필요) |
| **§2.2 위험 축소 분기 분리·`confirm_2`** | `unified_ledger.py` `rd_mode`(`both`·`drop_branch1`·`drop_branch2`·`none`·`confirm_2`) 및 분기 합집합 `risk_decisions` 기록 | `none` vs `R3_standard` 최대 일별 차이 `0.00e+00`. `R3 confirm_2`: 최근 5년 `18.3621%`(**+200.23bp**), 지연 **+69.58bp**, 복합 **+54.31bp**, 기본 20년 `11.7986%`(−26.11bp). 95% 신뢰구간 모두 0 포함 | **연구 유지** (추가 지연·복합 유망, 2026 YTD 열세 및 CI 0 포함) |
| **§2.3 2021년 5월 이전 분기점 추적** | `R3(RR)` vs `selection(SS)`의 `2021-04-30` 이전 경로 전체 추적 | 최초 수익률·개별주·멀티에셋 목표 차이 모두 **`2010-01-18`** (총 229개 날짜 차이). `2006~2021-04-30` 누적 `SS−RR = +3,669,675.47원`(대사 잔차 `−0.02원`) | **원인 구간 특정 완료** (장기 경로 누적 효과) |
| **§4.1 시장 폭 불안정 플래그** | `market_adaptation.py` 1종목 제외(leave-one-out) `unstable` 플래그 및 `reset_on_unknown` 추가 | 2006~2025 전 거래일 기준 KOSPI `2,144/5,127`(41.8%), KOSDAQ `1,392/5,211`(26.7%), RUSSELL2000 `822/5,219`(15.8%), NASDAQ `461/5,219`(8.8%), SP500 `346/5,219`(6.6%) | **가드 구현 완료** |
| **§4.3·§5.1 계수 고정(`neutral_shrink`) 및 11·8번 단독 검증** | `alpha_cache.py` `local_adjust_mode="neutral_shrink"` 추가, `v6_followthrough.py` 동료 전이 분리, `guarded_annual_scales` 적용 | `mq_factor` `ANN08_neutral_shrink` 기본 **+6.01bp**(`GUARDED_C2`: **+6.40bp**, 동료 전이 `0.0000%p`). `sector_rotation` `ANN08_neutral_shrink` 4조건 전부 양수(+4.34/+4.15/+0.24/+6.76bp, 비용 CI 양수 구간) | **연구 유지** (재정규화 전이 제거 효과 확인, 단 대부분 CI 0 포함) |
| **§6.1~6.3 규모 격자·신호 계보** | `capacity_grid.csv`(27셀 판정 분해), `signal_lineage.csv`(9열 확장, 미확인 시각 공란 유지) | `R3` 승수+변동성 동시 통과 `11/27`(1천만 6/9, 1억 5/9, 10억 0/9, 지연2 0/9). `signal_lineage.csv` 400행 중 `available_at`·`first_fill_at` 실측값 각 0행 | **실전 확대 보류** (원천 시각·대규모 한계 미해결) |

---

## 2. §3.1 주문 자격 경계 수정 및 SQLite OMS 통합 검증

수정 파일: [ensemble_risk_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/ensemble_risk_stage.py), [portfolio_oms_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/portfolio_oms_stage.py), [oms_engine.py](file:///c:/Users/kyung/project/stock/src/execution/oms_engine.py), [run_pipeline.py](file:///c:/Users/kyung/project/stock/src/run_pipeline.py).

- **수정 내용**
  1. `ensemble_risk_stage.py`: 보고용 기본값(1,380원)을 유지하되 `usdkrw_report_meta`(`currency_pair, rate, observed_at, received_at, source, is_fallback`)를 별도 반환.
  2. `portfolio_oms_stage.py`: `usdkrw_report` 누락/0/비유한 또는 `is_fallback=True`일 때 `1350.0` 자동 대체를 제거하고 `MISSING_USDKRW` / `FALLBACK_USDKRW_REJECTED`로 차단. `_parse_bool_flag`로 `"False"` 문자열 오차단과 `"maybe"` 모호값을 분리. 보유 전용 종목도 `holdings_snapshot` 메타데이터(`currency`, `is_halted`)를 병합해 강제 매도·트레일링에서 제외. `infer_data_dict` 마지막 종가가 `NaN`이면 추천가 `200.0`이 있어도 `INFER_BAR_INVALID_CLOSE`로 차단.
  3. `oms_engine.py`: `require_valid_fx_rate=True` 경로에서 `None`/`0`/`inf`/폴백/만료 환율 시 `SKIPPED_FX` 감사 로그 기록 후 주문 차단.
- **실측 증거** ([order_eligibility.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_20261224_022024/order_eligibility.csv), [oms_sqlite_integration.json](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_20261224_022024/oms_sqlite_integration.json))
  - 경계 사례 9건(`NORMAL_CONTROL`, `USD_FX_NONE`, `USD_FX_ZERO`, `USD_FALLBACK_META`, `HOLDING_ONLY_JPY_NO_FX`, `HOLDING_ONLY_SNAP_HALTED`, `PICK_PRICE_200_INFER_NAN`, `INFER_HALT_STRING_FALSE`, `AMBIGUOUS_HALT_STRING_MAYBE`) **9/9 PASS**.
  - 실제 SQLite `ExecutionOMSEngine` 통합: `fx_none/zero/inf/fallback/stale` 모두 생성 주문 `0건`(`fx_audit_rows=5`), 정지일 주문 `0건`, 매수 7주 → 부분 매도 3주 → 재시작 후 동일 `fill_id` 재전송 → 잔량 취소(`PARTIALLY_FILLED_CANCELLED`) → 보유 4주, `dup_order_ids=0`, `dup_fill_ids=0`, `reconciliation_passed=True`, `unexplained_diff_krw=0.0`, `qty_mismatches=0`.

---

## 3. §3.2~3.3 모집단·외부 데이터 한계 및 상폐 정산 대사

- **DB 조회 결과** ([v7_followthrough_summary.json](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_iso_20261224/v7_followthrough_summary.json)): `stock_prices.db`(`stock_prices` 0행), `market_indicators.db`(`stock_universe` 0행), `scratch/recovery-sp500-indicators.db`(`stock_prices` 테이블 없음, 15개 테이블).
- **모집단 분류** ([universe_restore.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_20261224_022024/universe_restore.csv)): 엄격 `76`, 부분 `15`, 파일 누락 `26`, 외부 부재 `13`(ETF 8종 `EWT/EWS/CNYA/EWC/QQQ/EWJ/069500.KS/EWZ` + 현물환 5종 `TWD/SGD/CNY/CAD/BRL`). 어떠한 가격·환율도 합성하지 않음.
- **`KOSPI_008400.parquet`**: 총 3,000행 중 `close >= 9,999,999` **249행**(`1997-06-24~1999-02-18`), 최저 종가 `165.0`. 임의 보간 없음.
- **강제 보유 상폐 정산 대사** ([settlement_reconciliation.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_20261224_022024/settlement_reconciliation.csv)): 원금 1억원 중 2%(200만원) 보유 후 동일 이벤트 2회 적용(멱등성 확인):
  - 회수율 `0%`: 기말 현금 `98,000,000.00원` (차이 `0.00원`, 손익 `−2,000,000원`)
  - 회수율 `20%`: 기말 현금 `98,400,000.00원` (차이 `0.00원`, 손익 `−1,600,000원`)
  - 회수율 `50%`: 기말 현금 `99,000,000.00원` (차이 `0.00원`, 손익 `−1,000,000원`)
  - (참고: V5 91종 자연 실행에서는 상폐 직전 보유 이벤트가 0건이었으므로 실측 상폐 손실 효과는 여전히 미확정.)

---

## 4. §2.2 위험 축소 분기 분리 및 `confirm_2` 행렬 (40회 실행)

수정 파일: [unified_ledger.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/unified_ledger.py).  
산출물: [risk_branch_matrix.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_20261224_022024/risk_branch_matrix.csv), [risk_decisions.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_20261224_022024/risk_decisions.csv), [reentry_followup.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_20261224_022024/reentry_followup.csv).  
동등성 검증: `R3 rd_mode="none"` vs `R3_standard(no_delay_risk_only=False)` 최대 일별 차이 **`0.00e+00`**. 모든 모드에서 위기 `5/5`, 원장 차이 `0.0원`.

### 4.1 `R3` 분기별 4조건 성과 (단위: %, 차이 bp, 95% CI %p vs `both`)

| `rd_mode` | 조건 | 2006~25 CAGR | 2021~25 CAGR | 2026 YTD | Sharpe | MDD | 변동성 | 최악36(vs A00) | 누적마찰(bp) | `both` 대비(bp) [95% CI] |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `both` | base | 12.0597 | 16.3598 | 9.23 | 0.7188 | −16.5625 | 14.5310 | −1.7958 | 3,478.47 | 기준 |
| `drop_branch1` | base | 11.6703 | 17.7460 | 5.69 | 0.6868 | −16.8561 | 14.7463 | −0.8790 | 3,131.22 | −38.94 [−1.5098, +0.5894] |
| `drop_branch2` | base | 11.5784 | 16.8736 | 10.59 | 0.6822 | −16.8106 | 14.7185 | −1.6339 | 3,477.98 | −48.13 [−1.4243, +0.1832] |
| `none` | base | 11.8506 | 17.6656 | 9.73 | 0.6941 | −16.5174 | 14.8445 | −0.8910 | 3,122.01 | −20.91 [−1.2379, +0.7071] |
| **`confirm_2`** | base | 11.7986 | **18.3621** | 7.74 | 0.6949 | −16.7070 | 14.7374 | −1.5597 | 3,190.89 | −26.11 [−1.3763, +0.7370] |
| `drop_branch1` | delay | 12.0938 | 17.2002 | 6.44 | 0.7094 | −14.8375 | 14.8272 | −0.2442 | 3,139.91 | +53.95 [−0.1084, +1.2704] |
| `drop_branch2` | delay | 11.3473 | 16.7289 | 12.64 | 0.6595 | −15.7642 | 14.9668 | −1.1879 | 3,485.22 | −20.70 [−1.1881, +0.5391] |
| **`confirm_2`** | delay | **12.2501** | **18.2565** | 7.39 | **0.7172** | −15.1402 | 14.8700 | **−0.2377** | 3,258.53 | **+69.58** [−0.2035, +1.6140] |
| `drop_branch1` | combined | 11.1422 | 16.2686 | 5.77 | 0.6505 | −15.1484 | 14.8668 | −0.1500 | 4,574.29 | +42.72 [−0.3753, +1.2437] |
| `drop_branch2` | combined | 10.4691 | 15.5968 | 11.56 | 0.6059 | −17.1273 | 14.9912 | −1.4453 | 5,054.79 | −24.59 [−1.3401, +0.5146] |
| **`confirm_2`** | combined | **11.2581** | **17.0168** | 5.69 | **0.6582** | −15.5837 | 14.8466 | **−0.1418** | 4,720.86 | **+54.31** [−0.3229, +1.4363] |

- **`A10`에서도 동일 패턴 재현**: `confirm_2` 최근 5년 `17.7488%`(vs `both` `16.1512%`, **+159.76bp**), delay `+9.69bp`, combined `+6.90bp`, base `−15.49bp`.
- **핵심 해석**: 지연·복합 조건에서 손실을 키운 주범은 **`branch1`(`_cohort_blend` 2%/3% 조기 축소)** 이며, `branch2`만 제거하면 4조건 전부(`−48.13 / −27.01 / −20.70 / −24.59bp`) 악화된다. `confirm_2`는 최근 5년과 지연/복합 스트레스에서 크게 개선되지만, 기본 20년 소폭 하락(`−26.11bp`)과 2026 YTD(`7.74%` vs `9.23%`), 모든 95% CI의 0 포함 때문에 승격하지 않고 `SHADOW_ONLY`로 유지한다.

### 4.2 복귀율(검열 반영) 및 회귀 지정일 검증 (2021~2025, 분기 합집합)

| 모델·모드 | 합집합 사건 수 | 20봉 내 복귀 | 60봉 내 복귀 | 미복귀(검열) | 창 내 신규 위기 | 전체 복귀 중앙값 |
|---|---:|---:|---:|---:|---:|---:|
| `A10 both` | 43 | 25 (58.1%) | 30 (69.8%) | 13 | 6 | 1.0봉¹ |
| `A10 confirm_2` | 43 | 26 (60.5%) | 30 (69.8%) | 13 | 6 | 1.0봉¹ |
| `R3 both` | 42 | 5 (11.9%) | 13 (31.0%) | 28 | 6 | **미도달** |
| `R3 confirm_2` | 43 | 6 (14.0%) | 10 (23.3%) | 33 | 6 | **미도달** |

¹ `A10`의 합집합 사건에는 `raw_eq` 대비 소폭(`2%p`) 하락해 실제 `held_eq_w` 변화가 작았던 코호트 단독 트리거가 포함되어 실행 분기 단독 16건 기준(기존 V7 문서)보다 중앙값이 짧게 나타남. `R3`는 65봉 내 복귀 사건이 과반 미만이어서 V7 규정에 따라 **`미도달`**로 표기.

- **회귀 지정일 확인(`R3`)**: 비위기·일반 12% 미발동일인 `2021-12-30`·`2022-02-18`에서는 `both`가 즉시 `b1·b2`를 적용한 반면 `confirm_2`가 `b1`을 보류(`rd_b1_deferred=True`). 위기일인 `2022-03-08`·`2022-04-27`에서는 두 모드 모두 즉시 강제 적용. `2024-07-17`은 분기 미발동으로 동일하게 기록됨.

---

## 5. §2.3 2021년 5월 이전 최초 분기점 (`R3` vs `selection`)

산출물: [pre_may2021_first_diff.json](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_20261224_022024/pre_may2021_first_diff.json), [pre_may2021_state_diff.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_20261224_022024/pre_may2021_state_diff.csv).

- 최초 일별 수익 차이, 최초 개별주 목표 차이, 최초 멀티에셋 목표 차이 모두 **`2010-01-18`** (2021-04-30까지 총 **229개** 목표 차이일).
- `2006-01-03~2021-04-30` 누적 `SS − RR` 원화 손익 분해: 멀티에셋 `+1,983,848.24원`, 개별주 `+2,228,531.79원`, 환헤지 `+11,733.47원`, 현금이자 `+24,205.88원`, 차입 `−33,085.16원`, 마찰비용 `−545,558.73원`, **합계 `+3,669,675.47원`**(대사 잔차 `−0.02원`).

---

## 6. §4.3·§5.1 계수 고정(`neutral_shrink`) 및 11·8번 단독 비교

수정 파일: [alpha_cache.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/alpha_cache.py), [v4_audit_and_experiments.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/v4_audit_and_experiments.py), [v6_followthrough.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/v6_followthrough.py), [market_adaptation.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/market_adaptation.py).  
산출물: [strategy_effects.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_iso_20261224/strategy_effects.csv). (11번과 8번을 **절대 묶지 않고** 각각 단독 실행.)

| 전략 | 변형 | 방식 | base ΔR3(bp) [95% CI] | cost ΔR3(bp) | delay ΔR3(bp) | combined ΔR3(bp) | 본인 최대 감소 | 동료 최대 증가 (예시) | 승수 /20 |
|---|---|---|---:|---:|---:|---:|---:|---|---:|
| 11 `mq_factor` | `ANN08` | `renorm` | −0.25 [−0.0202, +0.0133] | −0.32 | −0.17 | −0.77 | 5.5064%p | 2.4547%p (`2020-02-18:018260:sector_rotation`) | 9 |
| 11 `mq_factor` | **`ANN08`** | **`neutral_shrink`** | **+6.01** [−0.0303, +0.1915] | **+2.88** | −0.32 | **+2.26** | **0.0000%p** | **0.0000%p** | 10 |
| 11 `mq_factor` | `GUARDED_C2` | `renorm` | +0.01 [−0.0146, +0.0132] | 0.00 | −0.14 | −0.69 | 5.5064%p | 2.4547%p (`2020-01-31:018260:sector_rotation`) | 10 |
| 11 `mq_factor` | **`GUARDED_C2`** | **`neutral_shrink`** | **+6.40** [−0.0250, +0.1942] | **+3.28** | −0.21 | **+2.37** | **0.0000%p** | **0.0000%p** | **12** |
| 8 `sector_rotation` | `ANN08` | `renorm` | +2.25 [−0.0141, +0.0683] | +1.04 | +0.70 | +4.92 | 5.4249%p | 4.0001%p (`2019-03-01:278280:vcp_rule`) | 9 |
| 8 `sector_rotation` | **`ANN08`** | **`neutral_shrink`** | **+4.34** [−0.0017, +0.0943] | **+4.15**¹ | **+0.24** | **+6.76** | **0.0000%p** | **0.0000%p** | 9 |
| 8 `sector_rotation` | `GUARDED_C2` | `renorm` | +1.95 [−0.0170, +0.0653] | +0.77 | +0.41 | +4.67 | 5.4249%p | 4.0001%p (`2019-03-19:247540:vcp_rule`) | 7 |
| 8 `sector_rotation` | **`GUARDED_C2`** | **`neutral_shrink`** | **+4.04** [−0.0044, +0.0918] | **+3.86** | −0.06 | **+6.48** | **0.0000%p** | **0.0000%p** | 9 |

¹ `sector_rotation ANN08_neutral_shrink`의 cost 95% 신뢰구간은 `[+0.0011, +0.0868]%p`로 양수이나, 나머지 3조건(base/delay/combined)과 `mq_factor` 4조건은 모두 0을 포함한다. 모든 변형에서 위기 `5/5`, 원장 차이 `0.0원`.

- **핵심 해석**: 재정규화(`renorm`)가 유발하던 동료 전략 계수 전이(`2.45%p`~`4.00%p`)를 `neutral_shrink`(`0.5 + factor × (s − 0.5)`)로 제거하자 **11번과 8번 모두 기본·비용·복합 스트레스 성과가 일관되게 상승**하고 최악 36개월(vs A00)도 완화됐다(`mq_factor GUARDED_C2`: `−1.7718%p`, `sector_rotation ANN08`: `−1.7820%p` vs R3 `−1.7958%p`).

### 6.1 첫 구현 단위 진단 정직 보고 (`#11 mq_factor`, `#8 sector_rotation`)

- **`#11 mq_factor`** ([mq_unit_diagnostics.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_iso_20261224/mq_unit_diagnostics.csv), 73,865행): 원시 252봉 충족 `73,234행(99.15%)`. **중요 발견**: 단순 열 존재 검사로는 `fallback_used=0.0%`로 보였으나, **원본 파켓(`SP500_AAPL.parquet`, `KOSPI_005930.parquet`, `SP500_MSFT.parquet`)에는 `roe`·`operating_margin`·`filing_id`·`released_at` 열이 전혀 없으며**, 로더가 `panel.price_tensor` 생성 시 기본값(`roe=0.12`, `operating_margin=0.10`, `pe_ratio=15.0`, `pb_ratio=1.8`)을 사전 채움한다. 엄격 76종 중 **21종(27.6%)은 전기간 단일 상수(예: `247540`)**이며, `AAPL`(roe 고유값 8개)·`MSFT`(7개)도 초반 구간은 동일 기본값으로 시작하고 `filing_id`·`released_at`이 없다. 따라서 실제 공시 검증 완료로 표기하지 않는다.
- **`#8 sector_rotation`** ([sector_unit_diagnostics.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v7/followthrough_iso_20261224/sector_unit_diagnostics.csv), 73,988행): 유효 동료 `0개` 행 `633건`, 최대 단일 동료 기여 비중 평균 `33.09%`(p95 `67.45%`), **`4 vcp_rule`과의 상위 사분위 종목 중복률 평균 `42.75%`**.

---

## 7. 남은 작업 및 검증 현황

- **미완료 항목(외부 데이터·추가 계산 필요)**
  1. 8개 미매핑 ETF(`EWT/EWS/CNYA/EWC/QQQ/EWJ/069500.KS/EWZ`) 및 5개 현물환(`TWD/SGD/CNY/CAD/BRL`) 오프라인 시세 확보 후 W6 실상품 재생.
  2. 누락 26종 상폐 파켓 및 `008400` 원본 대조·재무 공시(`filing_id`, `released_at`) 원본 복구.
  3. [strategy_trials_v7.csv](./reports/strategy_trials_v7.csv)의 미산출 스트레스 신뢰구간 **78개**(`v7_followthrough.py --fill-78-cis` 플래그 구현 완료, 시간 제약으로 이번 패스에서는 미실행).
  4. 설정 동결 후 미사용 신규 **60거래일** 실시간 모의 운용(기준·후보 병행).
- **품질 게이트 통과 기록**
  - `pytest`(V3~V7 + P0 OMS + 아키텍처 경계 9개 파일): **79 passed**, 1 warning(Dash pytest hook).
  - `ruff check --select E9,F63,F7,F82,F401,F841`(수정·신규 10개 파일) 및 `src/run_pipeline.py`(`E9,F63,F7,F82`): **All checks passed**.
  - `bandit -q -ll`(`src/` 수정 4개 파일): **0 issues**.
