# 장기 순수익률 개선 V10 실행·검증 결과 보고서 (`SHADOW_ONLY`)

- **실행 기준 문서**: [PORTFOLIO_RETURN_IMPROVEMENT_V10.md](./PORTFOLIO_RETURN_IMPROVEMENT_V10.md) (검토 기준 커밋 `68545963` 후속 구현)
- **산출물 디렉터리**: [followthrough_20261224_155259](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v10/followthrough_20261224_155259) (비파괴 신규 실행, 기존 V2~V9 산출물 미수정)
- **해시 검증 (`manifest.json`)**: 입력 `v3_summary.json` = `c3f08b8b772c493ae8ac3bf5971738ae8586d5ded3d63f5431338a2c9e0ec365`, `review_c8975d45/annual.csv` = `6b8d71f7719cc94e7ce6d04aa7d0268ca99b4fabc82ca113f3a431fb2f6b514e`
- **데이터 무결성**: `HISTORICAL_OFFLINE=1`, `strict_76=76`, `ma_synthetic_rows=0`, `stock_synthetic_rows=0`, `pnl_diff_krw=0.0`, 위기 `5/5` (격리본 `benchmarks/30year/` 미사용)
- **최종 판정**: **`SHADOW_ONLY` 유지 (`live_promotion_blocked=true`) — P0-1~P0-3 핵심 결함 수정 완료, 신규 가설 `b1_defer_cap_eq_to_prev` 4조건 동시 양수·저변동성 관측(추가 검증 필요)**

---

## 1. 단계별 상태 표 (V10 §6.1 분리 기준)

| 단계 | 항목 | 상태 | 근거 |
|---|---|---|---|
| P0-1 | 미체결 잔량 상계·멱등 키·동시성 (`order_retry.csv`) | **`PASS`** | 11행 전원 `excess=0` (재시도·2분 뒤·부분체결·취소·계좌분리·목표감액·2스레드 경합·매도중복·멱등키) |
| P0-2 | UTC 스냅숏 동치성 (`asof_equivalence.csv`) | **`PASS`** | 16행 전원 일치 (`str_kst`, `str_utc`, `datetime_kst`, `timestamp_kst`, `29/30/31/32분`) |
| P0-2 | 거래소 현지 세션 ID 통합 (`session_trace_v10.csv`) | **`PASS`** | 16행 전원 일치 (`same_instant_utc`→`NONE`, `mixed`/`bad_date`에서 `TypeError`/`DateParseError` 해소) |
| P0-3 | 원장 기반 현금·수수료 분리 (`cash_bridge.csv`) | **`PASS`** | 10행 전원 일치 (`40k/50k/60k` 현금 `96,997,000` 불변, FX `1350→1400` 현금 `96,220,000` 불변, 왕복매매 `100,287,760`, `fx 0/-1/nan/inf`→`PROVISIONAL`) |
| P0-3 | FX 출처 허용 목록·사후 상태 (`fx_lineage.csv`) | **`PASS`** | 3행 전원 일치 (`UNREGISTERED_TEST` 차단, `stale_held_kr_buy` `PROVISIONAL` 정합 표기) |
| P0-3 | `market_data_loader.py` 실제 `usdkrw_received_at` 수집 연결 | **`BLOCKED`** | 외부 피드 수집단 미연결 (처리 시각 소급 채움 금지) |
| P1-1 | 완결 전환 창 18/16 (`switch_windows_v10.csv`) | **`PASS`** | 36m `2006..2023` **11/18승(중앙값 `+31.56bp`)**, 60m `2006..2021` **9/16승(중앙값 `+12.44bp`)**, 전환 전 차이 `0.0` |
| P1-1 | 단일 변경 가설 `b1_defer_cap_eq_to_prev` (`risk_event_pairs.csv`) | **`PASS` (탐색)** | 4조건 모두 양수(`+24.31 / +42.79 / +71.64 / +75.27bp`), 변동성 전원 하락. **CI·최악 36m·다중검정 미실시로 승격 보류** |
| P1-2 | 11/9/24번 공시 복원·4/8/34번 중복 및 `replacement_cost.csv` | **`NOT_RUN`** | 원천 공시 및 단독 비용 실험 별도 실행 필요 |
| P2 | `capacity_actual.csv` 162행 / `strategy_trials_complete.csv` 112칸 | **`NOT_RUN`** | 키 집합 엄격 검증·파일명 통일(`v7_followthrough.py`)만 코드 반영 완료 |
| P2 | W6 실상품 재생 및 신규 60거래일 전진 모의 운용 | **`NOT_RUN`** | 외부 원천(ETF 8종·현물환 5종·상폐 26종) 복구 후 수행 |

---

## 2. 코드 수정 요약

| 파일 | 수정 내용 |
|---|---|
| [oms_engine.py](../src/execution/oms_engine.py) | ① `_to_utc_naive_dt`/`_format_utc_sql_ts` 단일 UTC 변환 함수로 `datetime`·`Timestamp`·ISO 문자열·`set_opening_balance`·`cancel_order`·`record_execution`·`get_account_holdings_snapshot` 일원화; ② `generate_order_plan` 내 `BEGIN IMMEDIATE` + `_db_lock` 하에서 `idempotency_key` 재사용 및 실시간 미체결 잔량 상계(`projected = curr + open_buy - open_sell`, 목표 하향/전량 청산 시 미체결 매수 취소 우선, 반대 보상 주문 금지); ③ `get_account_holdings_snapshot` 원장 기반 결제 현금(`initial_capital - opening_basis + sell - buy - fee - tax`), 시가/평가환율 분리, `fx <= 0`/`NaN`/`inf` 거부(`nav_reliable=False` / `PROVISIONAL`) |
| [fx_validation.py](../src/execution/fx_validation.py) | `DEFAULT_ALLOWED_ORDER_FX_SOURCES` 및 `enforce_source_allowlist` 추가 |
| [portfolio_oms_stage.py](../src/pipeline/portfolio_oms_stage.py) | `enforce_source_allowlist=strict_order_fx` 일괄 적용, `idempotency_key` 전달, 스냅숏 호출 시 `prices` 맵 전달 |
| [market_adaptation.py](../scripts/research_return_improvement/market_adaptation.py) | `MARKET_TIMEZONES` 기반 거래소 현지 세션 키 변환(`KST 15:30+09:00` == `UTC 06:30Z` 동일 세션), `naive`/`aware` 혼재 및 파싱 불가 입력에서 `TypeError`/`DateParseError` 제거(`strict=False` 초기화 / `strict=True` `ValueError`) |
| [unified_ledger.py](../scripts/research_return_improvement/unified_ledger.py) | `b1_defer_cap_eq_to_prev: bool = False` 단일 변경 옵션, `defer_raw_target_up_gt1pp`/`defer_exec_target_up_gt1pp`/`b1_defer_capped` 기록 |
| [v7_followthrough.py](../scripts/research_return_improvement/v7_followthrough.py) / [v9_followthrough.py](../scripts/research_return_improvement/v9_followthrough.py) | CI 출력 파일명 `strategy_trials_complete.csv` 통일, `v9_followthrough.py` 후속 조회 신뢰도 검사 및 `capacity_actual.csv` 기대 키 집합 중복·누락 검증 강화 |
| [v10_followthrough.py](../scripts/research_return_improvement/v10_followthrough.py) / [test_return_improvement_v10_followthrough.py](../tests/test_return_improvement_v10_followthrough.py) | V10 P0/P1 통합 파이프라인 및 회귀 테스트 3종 추가 |

---

## 3. P0 검증 결과 전문

### 3.1 주문 재시도·동시성·잔량 상계 (`order_retry.csv`, 11/11 PASS)

| `test` | `it` | 계좌 | `held` | `pending_buy` | `pending_sell` | `projected` | `target` | `reserved_krw` | `excess` |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| `retry` | 1 / 2 | `TEST_B` | 0 / 0 | 80 / 80 | 0 / 0 | **80 / 80** | 80 | 4,000,000 | **0** |
| `next_minute` | 1 / 2 | `TEST_B` | 0 / 0 | 80 / 80 | 0 / 0 | **80 / 80** | 80 | 4,000,000 | **0** |
| `partial` | 2 | `TEST_B` | 60 | 20 | 0 | **80** | 80 | 1,000,000 | **0** |
| `cancel` | 2 | `TEST_B` | 0 | 80 | 0 | **80** | 80 | 4,000,000 | **0** |
| `account` | 2 | `TEST_C` | 0 | 80 | 0 | **80** | 80 | 4,000,000 | **0** |
| `target_cut_80_to_50` | 2 | `TEST_B` | 0 | 80 | 0 | **80** | 80 | 4,000,000 | **0** |
| `concurrent_two_threads` | 2 | `TEST_B` | 0 | 80 | 0 | **80** | 80 | 4,000,000 | **0** |
| `sell_duplicate` | 2 | `TEST_B` | 100 | 0 | 100 | **0** | 0 | 0 | **0** |
| `idempotency_key` | 2 | `TEST_B` | 0 | 80 | 0 | **80** | 80 | 4,000,000 | **0** |

*참고*: `partial`(수수료 3,000원으로 NAV 99,997,000원)에서 4% 목표는 `79주`로 계산되었고, `target 79 < projected 80 (open_buy=20)` 조건이 작동해 중복 매수 및 보상 매도 없이 기존 잔량을 보존했습니다.

### 3.2 시점 동치성(`asof_equivalence.csv`, 16/16) · 현금 원장(`cash_bridge.csv`, 10/10) · 환율 출처(`fx_lineage.csv`, 3/3)

- **UTC 동치성**: `15:29 / 15:30 / 15:31 / 15:32 KST` 모두 `str_kst`, `str_utc`, `datetime_kst`, `timestamp_kst` 4개 표현이 수량(`0 / 0 / 60 / 60`), 예약(`0 / 4M / 1M / 0`), 결제 현금(`100M / 100M / 96,997,000 / 96,997,000`), NAV(`100M / 100M / 99,997,000 / 99,997,000`), `as_of_utc` 완전 일치.
- **현금 원장 불변성**:

| `case` | `settled_cash_krw` | `nav_krw` | 기대 NAV | `nav_reliable` / 상태 |
|---|---:|---:|---:|---|
| `kr_mark_40000` | **96,997,000.0** | 99,397,000.0 | 99,397,000.0 | `True / VERIFIED` |
| `kr_mark_50000` | **96,997,000.0** | 99,997,000.0 | 99,997,000.0 | `True / VERIFIED` |
| `kr_mark_60000` | **96,997,000.0** | 100,597,000.0 | 100,597,000.0 | `True / VERIFIED` |
| `fx_1350` | **96,220,000.0** | 100,000,000.0 | 100,000,000.0 | `True / VERIFIED` |
| `fx_1400` | **96,220,000.0** | 100,140,000.0 | 100,140,000.0 | `True / VERIFIED` |
| `fx_0` / `fx_-1` / `fx_nan` / `fx_inf` | **96,220,000.0** | *(평가 제외)* | 공란 | **`False / PROVISIONAL`** |
| `round_trip_sell` | **100,287,760.0** | 100,287,760.0 | 100,287,760.0 | `True / VERIFIED` |

- **환율 허용 목록 및 사후 상태**: `fresh_registered`(`USDKRW=X`, 1건, `VERIFIED`), `unregistered_source`(`UNREGISTERED_TEST`, 0건, `DISALLOWED_FX_SOURCE`), `stale_held_kr_buy`(0건, **`PROVISIONAL`**).

### 3.3 시장 세션 통합 (`session_trace_v10.csv`, 16/16 PASS)

`annual` 및 `single` 양쪽 모두 동일: `control` / `same_instant_utc`(`15:30+09:00` + `06:30Z`) → `NONE`, `mixed` / `bad_date` → `strict=False`: `NONE`, `strict=True`: `ERR:ValueError`.

---

## 4. P1-1 연구 검증 결과

### 4.1 완결 전환 창 (`switch_windows_v10.csv`, `max_pre_switch_diff=0.0`)

- **36개월 (`2006..2023`, 18개)**: **11/18 양수**, 중앙값 **`+31.56bp`** (최우수 `2023: +228.82bp`, 최악 `2018: −196.85bp`).
- **60개월 (`2006..2021`, 16개)**: **9/16 양수**, 중앙값 **`+12.44bp`** (최우수 `2006: +188.98bp`, `2021: +176.27bp`, 최악 `2018: −86.61bp`).
- V10 §4.2의 반올림 전 기준치(`11/18 · +31.56bp`, `9/16 · +12.43bp`)와 0.01bp 이내 일치.

### 4.2 단일 변경 가설: 분기 1 보류 중 위험 증가 제한 (`risk_event_pairs.csv`)

`confirm_b1_same` 대조군 vs `confirm_b1_same_defer_cap` (`b1_defer_cap_eq_to_prev=True`, 감액·분기 2·위기 보호는 즉시 유지):

| 조건 | 대조군 CAGR / ΔR3 | 보류 상한 CAGR / ΔR3 | 변동성 변화 | MDD 변화 | 2026 YTD | `capped` / `defer_exec_>1pp` | `2006_may_jun` (`cal` / `pct`) |
|---|---|---|---:|---:|---:|---:|---:|
| `base` | 11.9109% / −14.88bp | **12.3028% / +24.31bp** | 14.7269 → **14.5904%** | −16.7595 → **−15.9172%** | 7.60 → 7.64% | 68 / 48→0 | −3.4893/−3.6716 → **−0.4444/−0.7867%p** |
| `cost` | 10.9171% / −16.41bp | **11.5091% / +42.79bp** | 14.7114 → **14.5794%** | −16.9137 → **−16.3899%** | 6.73 → **5.03%** | 66 / 51→0 | −3.2172/−3.3581 → **−1.0265/−1.3941%p** |
| `delay` | 12.1807% / +62.64bp | **12.2707% / +71.64bp** | 14.8156 → **14.7158%** | −15.2023 → −15.2239% | 7.29 → 7.06% | 68 / 49→0 | +0.3587/+0.0377 → +0.3473/+0.0595%p |
| `combined` | 11.3116% / +59.66bp | **11.4677% / +75.27bp** | 14.7822 → **14.7086%** | −15.6430 → −15.6437% | 5.55 → 6.17% | 65 / 46→0 | +0.3748/+0.0542 → +0.3534/+0.0697%p |

*주의*: `cost` 조건의 2026년 누적 수익률이 `6.73% → 5.03%`로 낮아졌으며, 2011년 낙폭(`2011_mar_aug`)은 소폭 악화되었습니다. 또한 신뢰구간·최악 36개월·전환 연도 민감도·다중검정 보정이 아직 실행되지 않았으므로 **`SHADOW_ONLY` 유지**가 타당합니다.

---

## 5. 테스트·정적 분석 실행 기록 (고유 `nodeid` 분리 보고)

| 실행 | 범위 | 결과 |
|---|---|---|
| 단일 15파일 `pytest` 1차 실행 | P0 OMS ~ V10 + 아키텍처 경계 5건 (**100 고유 `nodeid`**) | **97 passed, 3 failed** (`82.03s`, 기존 97건 전원 통과; 실패 3건은 V10 테스트 스크립트 입력의 `"action": "SELL"` 누락 및 `mkdir` 누락) |
| V10 테스트 수정 후 재실행 | `test_return_improvement_v10_followthrough.py` (고유 3건) | **3 passed** (`10.10s`) — 고유 `nodeid` 기준 최종 **100/100 PASS** (1차 실패 후 1회 재시도) |
| `ruff check` (`E9,F63,F7,F82,F401,F841`) | V10 수정·신규 9개 파일 | **All checks passed (`exit=0`)** |
| `bandit -q -ll` | `src/` 3개 파일 | **0 issues (`exit=0`)** |
| `v10_followthrough.py` | 전체 오프라인 실행 | **`exit=0` (`602.6s`)** |
| `manifest.json` SHA-256 | 9개 산출물 | `order_retry.csv`=`4635b132...`, `asof_equivalence.csv`=`0fcd9628...`, `cash_bridge.csv`=`cd48f353...`, `fx_lineage.csv`=`84cfdf9b...`, `session_trace_v10.csv`=`99e8b6bd...`, `risk_event_pairs.csv`=`2eb3194a...`, `switch_windows_v10.csv`=`aa52ea76...`, `mode_contract_v10.csv`=`3f5df752...`, `v10_followthrough_summary.json`=`18072401...` |
