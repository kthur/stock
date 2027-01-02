# 장기 순수익률 개선 V11 실행·검증 결과 보고서

> **상태**: `SHADOW_ONLY=True` · **`live_promotion=BLOCKED`** · **`b1_defer_cap_eq_to_prev_blanket=REJECTED_DO_NOT_PROMOTE`**
> **실행 산출물**: `scratch/return_improvement_v11/followthrough_20261224_204208/` (`elapsed_sec=879.1`, `V11_FT_EXIT=0`, 기존 `v2`~`v10`·`review_ba736c79` 보존)
> **선행 계획**: [PORTFOLIO_RETURN_IMPROVEMENT_V11.md](./PORTFOLIO_RETURN_IMPROVEMENT_V11.md) | [V10 결과](./PORTFOLIO_RETURN_IMPROVEMENT_V10_RESULTS.md)

---

## 1. 상태 요약 (`execution_status` / `data_status` / `acceptance_status` 분리)

V11 §7.1 권고에 따라 실행 성공, 데이터·미실행 범위, 승격 채택 판정을 분리해 기록한다.

| 구분 | 항목 | 상태 | 근거 |
|---|---|---|---|
| `execution_status` | `P0_1_order_reconcile_16` | **PASS** | `16/16` (`order_reconcile.csv`: 기존 14건 + `cancel_requested_lock` + `two_connections_race`) |
| `execution_status` | `P0_2_valuation_replay_12` | **PASS** | `12/12` (`asof_replay.csv`, `cash_bridge.csv`) |
| `execution_status` | `P0_3_fx_pair_and_allowlist_3` | **PASS** | `3/3` (`fx_lineage.csv`) |
| `execution_status` | `P0_3_session_boundary_20` | **PASS** | `20/20` (`session_trace.csv`) |
| `execution_status` | `P1_1_risk_mode_boundary_4` | **PASS** | `4/4` (`risk_mode_boundary.csv`, 분기 2 동시 + 반올림 역증가 방지) |
| `execution_status` | `P1_1_cap_rounding_4` | **PASS** | `4/4`, 총 상한 초과 **`0/267`** (`cap_rounding_v11.csv`, `cap_events_v11.csv`) |
| `execution_status` | `P1_1_cap_switch_18` | **PASS** | `18/18` (`2006..2023`, `max_pre_diff=0.0`, `cap_switch_compare_v11.csv`) |
| `data_status` | `market_data_loader_usdkrw_received_at` | **BLOCKED** | 원천 수신 시각 미보유(`now()` 백필 금지 유지) |
| `data_status` | `delisting_26_and_etf_8_and_fx_5` | **NOT_RUN** | 상폐 26·ETF 8·현물환 5 실상품 복원 미실행 |
| `data_status` | `filing_pit_21_constant_firms` | **NOT_RUN** | 장기 상수 재무 21/76 공시 원본 대조 미실행 |
| `data_status` | `capacity_actual_162_plus_54` | **NOT_RUN** | 규모 격자(기존 162 + 상한 54) 미실행 |
| `data_status` | `strategy_trials_complete_78_cis` | **NOT_RUN** | 과거 전략표 미산출 78칸 신뢰구간 미실행 |
| `data_status` | `w6_real_instruments_and_forward_60d` | **NOT_RUN** | 실상품 W6 대사 및 신규 60거래일 전진 모의 미실행 |
| `acceptance_status` | `live_promotion` | **BLOCKED** | 데이터·규모·W6·전진 60일·전환 비교 미충족 |
| `acceptance_status` | `b1_defer_cap_eq_to_prev_blanket` | **REJECTED_DO_NOT_PROMOTE** | 동일 전환연도 무상한 대비 36m `7/18`(중앙값 `−9.67bp`), 60m `4/16`(`−11.86bp`), 2025년 말까지 **`0/18`** |

> 과거 격리본 `benchmarks/30year/` (`QUARANTINED`, `verified=false`)는 인용·의사결정에서 제외했다.

---

## 2. 코드 수정 내역

| 파일 | 변경 내용 |
|---|---|
| [oms_engine.py](../src/execution/oms_engine.py) | `_fmt_iso_utc`(마이크로초 보존), `_canonical_instrument_key`(`005930`==`005930.KS` → `KRX:005930`), `opening_positions.basis_fx_rate` 추가/마이그레이션, `account_ledger_meta.revision` 영속 증가(`set_opening_balance`/`generate_order_plan`/`request_cancel_order`/`cancel_order`/`record_execution`), `idempotency_requests` SHA-256 페이로드 해시 충돌 시 `IDEMPOTENCY_CONFLICT` 발생, `generate_order_plan` `BEGIN IMMEDIATE` 트랜잭션 내 DB 원장 기준 보유·현금·미체결(`PENDING`/`PARTIALLY_FILLED`/`CANCEL_REQUESTED`) 권위 조회 및 상충 `BUY`(미체결 `SELL` 존재 시) 차단, `request_cancel_order` 추가(취소 확정 전 예약 유지), `get_account_holdings_snapshot`에서 무효 평가가(`0`/`-1`/`NaN`/`inf`)·결측 FX 시 `market_value_krw`/`nav_krw`/`ledger_nav_krw`=`None` 및 `PROVISIONAL` 반환(기말 확정 현금 `settled_cash_krw` 보존) |
| [portfolio_oms_stage.py](../src/pipeline/portfolio_oms_stage.py) | `infer_data_dict`를 `index <= decision_at`으로 엄격 절단(미래 바 유입 차단), `<=0`/`NaN`/`inf` 가격을 무음 제외 대신 스냅샷에 전달해 `PROVISIONAL` 처리, `IDEMPOTENCY_CONFLICT` `ValueError`를 광범위 `except Exception`에서 삼키지 않고 상위로 재전파 |
| [fx_validation.py](../src/execution/fx_validation.py) | `FX_SOURCE_PAIR_MAP` 추가: 티커형 출처(`USDKRW=X`, `JPYKRW=X` 등)와 기대 통화쌍 불일치 시 `FX_SOURCE_PAIR_MISMATCH` 차단 |
| [market_adaptation.py](../scripts/research_return_improvement/market_adaptation.py) | 주말 세션(`weekday() >= 5`) 및 `local_received_at`/`received_at > decision_at` 차단(`strict=True` → `ValueError`, `strict=False` → `(False, 0)` 초기화·건너뜀) |
| [unified_ledger.py](../scripts/research_return_improvement/unified_ledger.py) | `apply_b1_defer_cap_eq_weights` 순수 함수 분리 및 `b1_defer_cap_rounding="largest_remainder_1bp"` 추가(`floor(max(0, curr_eq_s)*10_000)` 1bp 합계 보존 + 개별 종목 사전 상한 이하 제한으로 분기 2 감액 역증가 방지) |
| [week6_replay.py](../scripts/research_return_improvement/week6_replay.py) | 11일차 장애 주입의 부분체결 생성 시 `cur_w_pt + 0.03` 및 `action == "BUY"` 확인(DB 권위 보유량 반영 후 기존 보유 > 3% 종목에서 `SELL` 생성 시 `side="BUY"` 불일치 오류 수정) |
| [v11_followthrough.py](../scripts/research_return_improvement/v11_followthrough.py) | V11 검증 파이프라인 신규 생성(`execution_status`/`data_status`/`acceptance_status` 분리, 16+12+3+20+4 P0/경계 검사, `largest_remainder_1bp` 4 스트레스, 18개 전환 연도 비교) |
| [test_return_improvement_v11_followthrough.py](../tests/test_return_improvement_v11_followthrough.py) | V11 회귀·통합 테스트 3건 신규 추가 |
| [v5](../tests/test_return_improvement_v5_followthrough.py)·[v6](../tests/test_return_improvement_v6.py)·[v8](../tests/test_return_improvement_v8_followthrough.py) 테스트 | 주말 금지 강화로 드러난 기존 합성 픽스처 날짜(`2020-01-05`/`2019-12-28`/`2023-01-08` → `BDay`/`2023-01-09`) 및 `jpy_100` 잘못된 출처(`USDKRW=X` → `JPYKRW=X`) 정정 |

---

## 3. P0 검증 결과

### 3.1 주문 무결성 16건 (`order_reconcile.csv`)

| probe | 목표 | 보유 | 미체결 매수 | 미체결 매도 | 예상 합계 | `signed_gap` | 예약(원) | 확정 현금(원) | rev | 결과 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| `repeat80` | 80 | 0 | 80 | 0 | 80 | 0 | 4,000,000 | 100,000,000 | 1 | PASS |
| `cut50` | 50 | 0 | 80 | 0 | 80 | +30 | 4,000,000 | 100,000,000 | 1 | PASS (보상 매도 없음·취소 대기) |
| `cut50_then_fill` | 50 | 80 | 0 | 0 | 80 | +30 | 0 | 96,000,000 | 2 | PASS (초과 `+30` 정직 기록) |
| `partial60_fee` | 79 | 60 | 20 | 0 | 80 | +1 | 1,000,000 | 96,997,000 | 2 | PASS (수수료 3,000원 반영·보상 매도 없음) |
| `partial60_cut50` | 50 | 60 | 20 | 0 | 80 | +30 | 1,000,000 | 97,000,000 | 2 | PASS |
| `cancel_requested_lock` | 80 | 0 | 80 | 0 | 80 | 0 | 4,000,000 | 100,000,000 | 2 | PASS (취소 확정 전 예약 유지) |
| `cancel_then50` | 50 | 0 | 50 | 0 | 50 | 0 | 2,500,000 | 100,000,000 | 4 | PASS |
| `stale_position_0` | 80 | 0 | 80 | 0 | 80 | 0 | 4,000,000 | 100,000,000 | 1 | PASS |
| `stale_position_60` | 80 | 60 | 20 | 0 | 80 | 0 | 1,000,000 | 97,000,000 | 2 | PASS (구 140 → 80) |
| `stale_position_80` | 80 | 80 | 0 | 0 | 80 | 0 | 0 | 96,000,000 | 2 | PASS (구 160 → 80) |
| `stale_cash` | 80 | 0 | 80 | 0 | 80 | 0 | 4,000,000 | 5,000,000 | 1 | PASS (500만원 한도, `035420` 0주 차단) |
| `key_80` | 80 | 0 | 80 | 0 | 80 | 0 | 4,000,000 | 100,000,000 | 1 | PASS |
| `key_50` | 80 | 0 | 80 | 0 | 80 | 0 | 4,000,000 | 100,000,000 | 1 | PASS (`IDEMPOTENCY_CONFLICT` 재전파) |
| `sell100_then80` | 0 | 100 | 0 | 100 | 0 | 0 | 0 | 95,000,000 | 2 | PASS (상충 매수 차단) |
| `alias` | 80 | 0 | 80 | 0 | 80 | 0 | 4,000,000 | 100,000,000 | 1 | PASS (`005930`+`005930.KS` 합산 80) |
| `two_connections_race` | 80 | 0 | 80 | 0 | 80 | 0 | 4,000,000 | 100,000,000 | 1 | PASS (독립 2연결 경합 오류 0) |

### 3.2 평가·시점·FX 출처·세션 경계 (`asof_replay.csv`, `fx_lineage.csv`, `session_trace.csv`)

- **외화 기초 원가 고정 (`open_usd_1350` / `open_usd_1400`)**: `basis_fx_rate=1350.0` 영속화로 환율 `1350 → 1400` 재평가 시에도 `settled_cash_krw=96,220,000.0` 불변, `nav_krw=100,140,000.0` (`VERIFIED`).
- **무효 평가가 (`mark_0`/`mark_-1`/`mark_nan`/`mark_inf`)**: 4건 모두 `settled_cash_krw=95,000,000.0` 유지, `nav_krw=None`, `valuation_status=PROVISIONAL`. (`mark_50000`은 `100,000,000.0`, `VERIFIED`.)
- **마이크로초 왕복 (`micros_449999`/`micros_450000`/`micros_roundtrip`)**: `as_of_utc`에 `.449999Z`·`.450000Z` 보존, 반환값 재입력 시 `settled_cash_krw=97,000,000.0` 일치(기존 60주 누락 해소).
- **미래 바 차단 (`no_future`/`future`)**: 12/25 `80,000`원 바 추가 후에도 12/24 판단의 `total_capital`·`nav_krw`가 모두 `100,000,000.0` 유지.
- **FX 통화쌍·출처 (`fx_lineage.csv`, 3/3 PASS)**: `USDKRW=X`→`OK`, `JPYKRW=X`+`USDKRW`→`FX_SOURCE_PAIR_MISMATCH(JPYKRW=X!=USDKRW)`, `UNREGISTERED_TEST`→`DISALLOWED_FX_SOURCE(USD->KRW)`.
- **세션 경계 (`session_trace.csv`, 20/20 PASS)**: `single`·`annual` × `strict` `False`/`True`에서 `two_valid`→`2025-02-11`, `same_utc`→`NONE`, `weekend`(`2025-02-08`)·`late_receipt`(`09:15 > 09:00`)·`after_decision`(`15:30 > 09:00`)→비엄격 `NONE` / 엄격 `ERR:ValueError`.
- **분기 2 + 상한 동시 경계 (`risk_mode_boundary.csv`, 4/4 PASS)**: `b2_cut_plus_cap_0.60`(`0.2769+0.3231=0.6000`), `tie_3way_0.60015`(`0.6001`, 레거시 `0.6003` 초과 제거), `b2_micro_no_bump`(`0.3000+0.3000=0.6000`), `below_cap_noop`(`0.5000`, `capped=False`).

---

## 4. P1 검증: 합계 보존 반올림 및 18개 전환 연도 비교

### 4.1 `largest_remainder_1bp` 4개 스트레스 (`cap_rounding_v11.csv`, `cap_events_v11.csv`)

| 조건 | `n_cap` | 초과(`>0bp`) | `max_up_bp` | `min_up_bp` | 순 CAGR | ΔR3 | 변동성 | MDD | 2026 YTD | 위기 | 손익차 | `b2_and_cap` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---:|---:|---:|
| `base` | 68 | **0** | −0.029263 | −0.970125 | 12.302536% | +24.283029bp | 14.590203% | −15.917330% | 7.64% | 5/5 | 0.0 | 0 |
| `cost` | 66 | **0** | −0.020692 | −0.996690 | 11.509278% | +42.804859bp | 14.579016% | −16.390453% | 5.02% | 5/5 | 0.0 | 0 |
| `delay` | 68 | **0** | −0.043068 | −0.984621 | 12.271261% | +71.698973bp | 14.715439% | −15.223843% | 7.06% | 5/5 | 0.0 | 0 |
| `combined` | 65 | **0** | −0.015918 | −0.979482 | 11.467494% | +75.249494bp | 14.708173% | −15.643229% | 6.17% | 5/5 | 0.0 | 0 |

V10 레거시 반올림의 목표 상한 초과(`165/267` 소폭 초과, `35/267` 1bp 초과)를 **`0/267`**로 완전히 제거했고, V11 검토 CSV([cap_rounding_v11.csv](./reports/cap_rounding_v11.csv)) 수치와 소수 6자리까지 일치했다. 역사적 267건 중 `b2_and_cap` 동시 발생은 0건이어서 해당 조합은 §3.2의 경계 입력 4건으로 검증했다.

### 4.2 18개 전환 연도(`2006..2023`) 비교 (`cap_switch_compare_v11.csv`)

- **전환 전 동일성**: `max_pre_diff = 0.0` (18개년 전부).
- **vs R3 (`both`)**: 36m 양수 **`10/18`**.
- **vs 동일 연도 무상한(`confirm_b1_same`)**:
  - 36개월: 양수 **`7/18`**, 중앙값 **`−9.67bp`** (`2022`: `−71.26bp`, `2023`: `−67.43bp`)
  - 60개월: 양수 **`4/16`**, 중앙값 **`−11.86bp`** (`2021`: `−48.80bp`, `2020`: `−47.34bp`)
  - 2025년 말 누적 연환산: 양수 **`0/18`** (`−67.43bp ~ −13.24bp`)

**판정**: 합계 보존 반올림은 **구현 표준(연구 도구)**으로 유지하되, 일괄 `b1_defer_cap_eq_to_prev` 규칙 자체는 동일 전환 연도 무상한 대비 전 구간 열위이므로 **채택 기각(`REJECTED_DO_NOT_PROMOTE`)**을 확정한다.

---

## 5. 품질 게이트 및 재시도 이력

16개 통합 테스트 파일(`tests/test_return_improvement*.py` + `tests/test_architecture_boundaries.py`, **고유 `nodeid` 103개**):

- **1차 통합 실행**: `94/103 PASS`, `9 FAIL` (`v11` `stale_cash`·`key_50`·`risk_mode_boundary` 2건, `v3`/`v5_followthrough` `week6_replay` `SELL/BUY` 불일치 2건, `v5_followthrough`/`v6` 주말 합성 날짜 4건, `v8` `jpy_100` 잘못된 출처 1건). `ruff` 미사용 import 2건, `bandit` `EXIT=0`.
- **2차 통합 실행**: `102/103 PASS`, `1 FAIL` (`v5_followthrough` 107행 `Timedelta(days=10)`이 토요일 `2019-12-28`에 착지). `ruff` `EXIT=0`, `bandit` `EXIT=0`.
- **최종 재시도(`v5_followthrough.py` 단독)**: **`6/6 PASS`**, `ruff` `EXIT=0`.
- **결론**: 고유 103개 `nodeid` 기준 **103/103 통과**, `ruff`(대상 파일) `EXIT=0`, `bandit -q -ll` (`fx_validation.py`, `oms_engine.py`, `portfolio_oms_stage.py`) `EXIT=0`.

---

## 6. 주요 산출물 SHA-256 (`manifest.json`)

| 파일 | SHA-256 |
|---|---|
| `order_reconcile.csv` | `38e71bc352a309a02cac5ad30fa23f89604fcd76e00636796f129f6a82270bfd` |
| `asof_replay.csv` | `83c95f0a459cebb0e8dde9bdc127f822c4ec20ff7acfd392b9085096ec51d7ae` |
| `cash_bridge.csv` | `29b07530692f1f1e55cc2c705004e643e6a456c79f5f029814d2d0e72f43d7fd` |
| `fx_lineage.csv` | `8caf05b1fb9d82993cbf9c436a32262cef2348922b9c1e8560edd5cfaef1cf7e` |
| `session_trace.csv` | `6e959faa29535765921200ca8b9b989125b05fe64ebd9fa3effa85cf2884289a` |
| `risk_mode_boundary.csv` | `7a0993868157b05c453e96bef4eab2410bd01f9f43339100d2f9b02b86575bf5` |
| `cap_rounding_v11.csv` | `2c78f02864a1a3651301435574ea873aae4fdbc9cdf38cae21863af735698d8d` |
| `cap_events_v11.csv` | `f11689cf2c60e88aa7a25f7b412ef8568e563441efedeb46033c2147de436fae` |
| `cap_switch_compare_v11.csv` | `2847fbabaae40dfe8b1ba5371436acf89540f2c00fa14609c2dbe3e44b70bb12` |
| `v11_followthrough_summary.json` | `e8c42bfaff9345a080be6beb4eb34648c68daacbf73f3da7286c931c26e830ac` |

---

## 7. 남은 미완료 항목 (다음 단계)

1. **데이터 계보(`BLOCKED`)**: `market_data_loader.py`의 `usdkrw_received_at` 원천 수집 시각 연동.
2. **실상품·상폐·재무(`NOT_RUN`)**: 상폐 26·ETF 8·현물환 5 복원, `008400` 격리 확인, 장기 상수 재무 21/76 공시 원본 대조.
3. **규모·CI·전략 실험(`NOT_RUN`)**: `capacity_actual.csv` 162(+54)행, `strategy_trials_complete.csv` 미산출 78칸 CI, `replacement_cost.csv` 기반 4·8·34·11·9·24·14·35·37 단독 검증.
4. **운영 승격(`BLOCKED`)**: 실상품 매핑 후 W6 네 계좌 대사 및 동결 설정 신규 60거래일 전진 모의 운용 완료 후 별도 심사.
