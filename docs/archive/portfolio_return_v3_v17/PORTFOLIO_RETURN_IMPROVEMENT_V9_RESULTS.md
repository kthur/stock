# 장기 순수익률 개선 V9 실행·검증 결과 보고서 (`SHADOW_ONLY`)

- **실행 기준 문서**: [PORTFOLIO_RETURN_IMPROVEMENT_V9.md](./PORTFOLIO_RETURN_IMPROVEMENT_V9.md) (검토 대상 커밋 `a3532223` 후속 구현)
- **산출물 디렉터리**: `scratch/return_improvement_v9/followthrough_20261224_130453` (비파괴 신규 실행, 기존 V2~V8 산출물 미수정)
- **해시 검증**: `v3_summary.json` = `c3f08b8b772c493ae8ac3bf5971738ae8586d5ded3d63f5431338a2c9e0ec365`, `review_c8975d45/annual.csv` = `6b8d71f7719cc94e7ce6d04aa7d0268ca99b4fabc82ca113f3a431fb2f6b514e`
- **데이터 무결성**: `HISTORICAL_OFFLINE=1`, `strict_76=76`, `ma_synthetic_rows=0`, `stock_synthetic_rows=0`, `pnl_attribution_check_diff_krw=0.0`, 위기 5/5 (사후 스케일링·격리본 `benchmarks/30year/` 미사용)
- **최종 판정**: **`SHADOW_ONLY` 유지 (`live_promotion_blocked=true`) — V8의 `confirm_b1_same` 4조건 동시 양수 결론 공식 철회**

---

## 1. 핵심 결론 요약

1. **V8 `confirm_b1_same` 4/4 양수 결론 철회**: V8 `unified_ledger.py`의 `rd_b2_active` 집합에서 `"confirm_b1"`과 `"confirm_b1_same"`이 누락되어 분기 2가 `0/59`건 꺼져 있었습니다. 단일 선언적 테이블 **`RD_MODE_TABLE`**로 통합 교정한 결과, **20년 기본(`−14.88bp`)과 비용 1.5배(`−16.41bp`)가 음수**로 전환되었으며 R3 `both`를 연구 대조군으로 유지합니다.
2. **P0 계좌 NAV·가용 현금·환율·통화·시점(PIT) 결함 수정 완료**:
   - `account_cash_replay.csv` **6/6 PASS**: 배분 NAV와 주문 NAV 완전 일치, `cash_zero_held_kr`(`0원`) **0건**, `cash_low_held_kr`(`100만원`) **0건(현금 초과 0원)**, `cap_20m` **2주**, `cap_1b` **148주**, `cash_high_held_kr` **80주**.
   - `fx_lifecycle.csv` **23/23 경계 + 8/8 통화·시점 재생 PASS**: `fx_rate=1` 단독 우회(`20,000주` → **0건**), `CALLER_DIRECT`/빈 출처/미승인 통화(`XYZ`)/시간대 미지정 판단 시각(`DECISION_TZ_UNKNOWN`)/만료 추론 종가(`STALE_INFER_CLOSE`)/보유 USD 대체·만료 시 별도 KRW 매수 차단(**0건**). `7203.T` JPY 100주 예약·평가 **2,250,000원**(기존 3억 3,750만원 150배 오류 해소), 12월 1일 조회 **0원**, 체결 후 15시 30분 재조회 **2,250,000원** 불변, `record_execution` 통화·환율 생략 시 `order_plans` 상속 확인.
3. **P1 다중 연도 전환(`switch_windows.csv`, 2006~2022) — `2006` 이상치 확인**: 동일 사전 상태에서 전환(`max_pre_switch_diff=0.0`) 시 36개월 **10/17승(중앙값 `+29.52bp`)**, 60개월 **8/15승(중앙값 `+7.77bp`)**으로 2006년(`+195.76bp` 36m / `+188.98bp` 60m)은 **단일 최우수 이상치**이고 최악은 2018년(`−196.86bp` 36m)입니다. 단일 연도 `switch_2006`으로 실전 승격하지 않습니다.
4. **P1 시장 폭 상태 머신 통합(`session_trace.csv`)**: `guarded_annual_scales`와 `single_strategy_local_adjustments`가 공통 `run_local_state_machine`을 호출하도록 일원화하여 **16/16 행 완전 일치** (장중 10시·15시 관측 단일 세션 처리 → `2025-02-06,2025-02-07`, 중복 판단일 거부, `strict=True/False` 일관 동작).

---

## 2. P0 계좌·환율·통화 수정 내역 및 검증

### 2.1 주요 코드 수정

| 파일 | 변경 사항 |
|---|---|
| [src/execution/fx_validation.py](../src/execution/fx_validation.py) | `ALLOWED_ISO_CURRENCIES` 허용 목록, `reject_caller_direct`, `strict_decision_tz`, `reference_rate`/`max_deviation_ratio=0.20`(`FX_SANITY_DEVIATION`) 추가 |
| [src/execution/oms_engine.py](../src/execution/oms_engine.py) | `_normalize_event_ts_utc`로 주문·체결·취소·조회 UTC 일원화; `order_plans`에 `account_id`, `currency`, `fx_rate`, `quote_unit`(정규화 `1.0`), `cancelled_at` 영속화; `generate_order_plan`에 `strict_order_fx` 강제; `record_execution` 통화·환율 생략 시 `order_plans` 상속; `get_account_holdings_snapshot` 엄격 PIT 필터(`created_at`, `executed_at`, `cancelled_at <= as_of`), `COALESCE(e.currency, o.currency)` 복원, 보유 USD 임시·대체 환율 시 `nav_reliable=False` / `valuation_status="PROVISIONAL"`, `settled_cash_krw`/`available_cash_krw`/`as_of_utc`/`revision` 반환 |
| [src/pipeline/portfolio_oms_stage.py](../src/pipeline/portfolio_oms_stage.py) | `strict_order_fx: bool = True` 기본값 적용; `_temp_oms`에 `initial_capital` 전달; 배분기와 주문에 동일한 `nav_krw` 전달 및 `available_cash_krw`(`0.0`과 `None` 구분) 전달; `STALE_INFER_CLOSE`(14일 초과) 검사; `HOLDING_ONLY`/`PENDING_ONLY`에도 `strict_order_fx` 일관 전달; `nav_reliable=False` 시 계좌 전체 신규 주문 중단 |

### 2.2 계좌 NAV·현금 정합성 (`account_cash_replay.csv`, 6/6 PASS)

| `case_id` | 자본 | `alloc_nav` | `plan_nav` | `avail_cash` | `expected` → `actual` | `plan_detail` |
|---|---:|---:|---:|---:|---:|---|
| `cap_20m` | 20,000,000 | 20,000,000 | 20,000,000 | 20,000,000 | 1 → 1 (2주) | `AAPL:2:TEST_B` |
| `cap_1b` | 1,000,000,000 | 1,000,000,000 | 1,000,000,000 | 1,000,000,000 | 1 → 1 (148주) | `AAPL:148:TEST_B` |
| `fresh_no_snapshot` | 100,000,000 | 100,000,000 | 100,000,000 | 미전달(신규 DB) | 1 → 1 (14주) | `AAPL:14:TEST_B` |
| `cash_zero_held_kr` | 100,000,000 | 100,000,000 | 100,000,000 | **0.0** | 0 → **0** | (차단) |
| `cash_low_held_kr` | 100,000,000 | 100,000,000 | 100,000,000 | **1,000,000.0** | 보류/≤20주 → **0** | (Gate 현금 부족 보류, 초과 0원) |
| `cash_high_held_kr` | 100,000,000 | 100,000,000 | 100,000,000 | 20,000,000.0 | 1 → 1 (80주) | `005930:80:TEST_B` |

### 2.3 환율 출처·시각 및 통화·시점 재생 (`fx_lifecycle.csv`, 23/23 + 8/8 PASS)

- **주요 거부 검증(전부 `0건`)**: `no_meta`, `direct_no_ts`, `no_source`, `missing_receipt`, `fallback`, `fallback_bare_pick`, `fresh_bare_pick_1`(기존 20,000주 → 0건), `fallback_held_kr_buy`(`PROVISIONAL`, `005930` 차단), `stale_held_kr_buy`(`005930` 차단), `jpy_held_kr_buy`(`MISSING_FX(JPY)`, `005930` 차단), `old_close`(`STALE_INFER_CLOSE`), `inactive`(`SESSION_CLOSED`), `future_kst_naive`(`DECISION_TZ_UNKNOWN`), `future_kst_aware`(`FX_FUTURE_RECEIVED`), `unknown_ccy`(`UNSUPPORTED_CURRENCY(XYZ)`).
  - *기록상 주의*: `fx_lifecycle.csv` 11행(`stale_held_kr_buy`)의 파이프라인 실행 자체는 `usdkrw_reliable=False`를 전달해 `005930` 계획을 정상 차단(`actual_plans=0`)했으나, 후속 조회용 헬퍼(`_run_stage_case`)가 `is_fallback` 여부만 넘겨 CSV 열의 `valuation_status`가 `VERIFIED`로 표기되었습니다.
- **양성 대조군**: `fresh`(`AAPL:14:TEST_B`), `fresh_held_kr_buy`(`005930:80:TEST_B,AAPL:1:TEST_B`, `nav_reliable=True`).
- **통화·PIT 재조회 8행**:

| 종목 | 시점 | `snap_reserved` (KRW) | `held` / `ccy` / `mv` (KRW) |
|---|---|---:|---|
| `7203.T` | `past_while_open` (12-01) | **0.0** | `0` / `` / `0.0` |
| `7203.T` | `at_order` (12-24 15:30) | **2,250,000.0** | `0` / `` / `0.0` |
| `7203.T` | `at_order_after_fill` (15:31 체결 후 15:30 재조회) | **2,250,000.0** | `0` / `` / `0.0` |
| `7203.T` | `after_fill` (15:40, 통화·환율 생략 체결 상속) | **0.0** | `100` / **`JPY`** / **2,250,000.0** |
| `AAPL` | `past_while_open` (12-01) | **0.0** | `0` / `` / `0.0` |
| `AAPL` | `at_order` (12-24 15:30) | **3,780,000.0** | `0` / `` / `0.0` |
| `AAPL` | `at_order_after_fill` (15:31 체결 후 15:30 재조회) | **3,780,000.0** | `0` / `` / `0.0` |
| `AAPL` | `after_fill` (15:40) | **0.0** | `14` / **`USD`** / **3,780,000.0** |

---

## 3. `RD_MODE_TABLE` 교정 및 V8 결론 철회 (`mode_contract.csv`, `paired_events.csv`)

- **규칙 통합**: [unified_ledger.py](../scripts/research_return_improvement/unified_ledger.py)에 단일 `RD_MODE_TABLE`을 도입하여 `confirm_b1`과 `confirm_b1_same`의 `b2_action`을 `"immediate"`로 교정했습니다.
- **동일성 검사**: `rd_mode="none"` vs `no_delay_risk_only=False` 최대 일별 수익률 차이 **`0.0`** (`<= 1e-12`).
- **분기 2 발동 검증**: R3 `both` 기본 `59/59`, 교정 `confirm_b1_same` 기본 **`50/50`** (V8 `0/59` 결함 해소), 동시 `b1_deferred & b2_applied` 3~7건 확인.

| 변형 | 조건 | 순 CAGR (2006~25) | 최근 5년 | 2026 YTD | Sharpe | 변동성 | MDD | ΔR3 (bp) | 마찰 전 (bp) | 마찰 효과 (bp) | 승수 (R3/A00) | 95% CI (%p) | `b2` 발동 | `defer_up_>1pp` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `confirm_b1_same` | `base` | 11.9109% | 18.1251% | 7.60% | 0.7021 | 14.7269% | −16.7595% | **−14.88** | −30.18 | +15.30 | 9 / 16 | [−1.2446, +0.8275] | 50/50 | 83/101 |
| `confirm_b1_same` | `cost` | 10.9171% | 17.0940% | 6.73% | 0.6421 | 14.7114% | −16.9137% | **−16.41** | −39.79 | +23.37 | 11 / 15 | [−1.2330, +0.7650] | 52/52 | 87/102 |
| `confirm_b1_same` | `delay` | 12.1807% | 17.9224% | 7.29% | 0.7151 | 14.8156% | −15.2023% | **+62.64** | +54.53 | +8.11 | 13 / 15 | [−0.2246, +1.4818] | 54/54 | 82/96 |
| `confirm_b1_same` | `combined` | 11.3116% | 16.6419% | 5.55% | 0.6637 | 14.7822% | −15.6430% | **+59.66** | +44.23 | +15.43 | 13 / 15 | [−0.1421, +1.3673] | 57/57 | 79/93 |
| `switch_2006` | `base` | 12.6005% | 18.1101% | 7.58% | 0.7438 | 14.7278% | −16.4838% | +54.08 | +40.42 | +13.66 | 12 / 16 | [−0.3029, +1.4042] | 52/52 | 80/97 |
| `switch_2006` | `cost` | 11.5007% | 17.0732% | 6.71% | 0.6776 | 14.7159% | −16.9328% | +41.94 | +20.87 | +21.08 | 14 / 15 | [−0.3616, +1.2279] | 54/54 | 84/99 |
| `switch_2006` | `delay` | 12.3813% | 17.9568% | 7.33% | 0.7266 | 14.8292% | −15.1897% | +82.70 | +72.62 | +10.09 | 15 / 17 | [−0.0374, +1.7594] | 54/54 | 83/96 |
| `switch_2006` | `combined` | 11.4613% | 16.7403% | 5.59% | 0.6721 | 14.8007% | −15.6288% | +74.63 | +56.79 | +17.84 | 13 / 15 | [−0.0499, +1.6429] | 57/57 | 79/93 |
| `confirm_b1_mixed` | `base` | 11.7597% | 18.2358% | 7.61% | 0.6933 | 14.7176% | −16.7068% | −30.00 | −46.14 | +16.14 | 9 / 16 | [−1.4004, +0.6879] | 49/49 | 80/97 |

*참고*: 9개 교정·전환 행 모두 [PORTFOLIO_RETURN_IMPROVEMENT_V9.md](./PORTFOLIO_RETURN_IMPROVEMENT_V9.md) §3.2·§4.3의 교정 수치와 소수점 마지막 자리까지 정확히 일치했습니다. `defer_new_target_up_gt1pp`는 `tgt_eq_s > curr_eq_s + 0.01`(가상 MA 보유 환산 비중 기준)으로 집계되어 `83/101`건(`base`)이며, V9 문서 §4.1(48/101)과 기준 시점 정의가 다르므로 별도 지표로 해석해야 합니다. 3대 회귀 낙폭 구간(`2006-05-11..06-14`, `2015-08-17..2016-04-29`, `2011-03-03..2011-08-08`)에서 `confirm_b1_same/base`는 각각 `−3.4893%p`, `−1.4380%p`, `−1.2310%p` 열위였습니다. 모든 9개 행의 95% CI가 0을 포함합니다.

---

## 4. 다중 연도 전환 민감도 (`switch_windows.csv`, 2006~2022)

전환 전 최대 일별 수익률 차이는 17개 연도 모두 **`0.0`**입니다.

| 지표 | 결과 | 해석 |
|---|---|---|
| 36개월 양수 전환 연도 | **10/17** (중앙값 `+29.52bp`) | 최우수 **`2006: +195.76bp`**, 최악 **`2018: −196.86bp`** |
| 60개월 양수 전환 연도 | **8/15** (중앙값 `+7.77bp`) | `2011~2012`, `2014~2018` 전환은 60개월 기준 모두 음수(`−26.74` ~ `−86.61bp`) |
| 전환 연도~2025년 말 양수 | **17/17** | 2021~2025년 구간 성과(`2021: +176.27bp`, `2022: +193.50bp`)가 전 구간에 공통 포함되어 과대 반영됨 |

`2006`년 전환(`+54.08bp` 기본 / `+195.76bp` 36m)은 **가장 유리했던 단일 시작점**이므로, 이를 근거로 승격하지 않는다는 V9 §4.3 원칙을 그대로 유지합니다.

---

## 5. 시장 폭 상태 머신 통합 (`session_trace.csv`, 16/16 PASS)

[market_adaptation.py](../scripts/research_return_improvement/market_adaptation.py)에 공통 `run_local_state_machine`을 신설하고 [v7_followthrough.py](../scripts/research_return_improvement/v7_followthrough.py)의 `guarded_annual_scales`가 위임하도록 통일했습니다.
- `normal`: 두 함수 모두 `2025-02-05,2025-02-06,2025-02-07`
- `holiday` & **`two_records_one_day`**(동일 현지 세션 `10:00`/`15:00`): 두 함수 모두 **`2025-02-06,2025-02-07`** (장중 중복 관측이 2회 연속 확인으로 오인되지 않음)
- `duplicate_date`: 두 함수 모두 `ERR:Duplicate local market observation`
- `missing` / `backward` / `future`: `strict=False`에서 두 함수 모두 초기화 후 `2025-02-07` 재확인, `strict=True`에서 모두 동일 `ValueError`
- `active_unstable_exit`: 두 함수 모두 `2025-02-05,2025-02-06`

---

## 6. 검증 명령 및 미검증 범위

### 6.1 수행 완료
- `pytest` **100/100 PASS** (V5·V6·V7·V8·P0 OMS 40건 + V3·V4·V5·P03·P04·parity·아키텍처 경계 5/5 56건 + V9 4건)
- `ruff check --select E9,F63,F7,F82,F401,F841`: `All checks passed!`
- `bandit -q -ll src/execution/fx_validation.py src/execution/oms_engine.py src/pipeline/portfolio_oms_stage.py`: 종료 코드 0 (이슈 0건)
- `scripts/research_return_improvement/v9_followthrough.py` 전체 실행: `733.1s`, 종료 코드 0

### 6.2 미검증·후속 과제 (정직한 경계)
- `market_data_loader.py` 기본 오프라인/실시간 피드는 여전히 `usdkrw_received_at`을 생성하지 않으므로, 외부 수집단에서 실제 수신 시각을 보존하기 전에는 `strict_order_fx=True` 실전 경로에서 기본 시세도 차단될 수 있습니다(처리 시각으로 소급 채움 금지).
- 선택 실행 플래그 `--run-capacity-162` (`capacity_actual.csv`, 162행) 및 `--fill-78-cis` (`strategy_trials_complete.csv`, 112/112)는 이번 실행에서 수행하지 않았습니다.
- W6 실상품 매핑·신규 60거래일 전진 모의 운용(`forward_shadow.csv`), `mq_factor` 재무 기본값(`0.12`/`0.10`, 21/76 상수) 제거 및 공시 원본(`filing_id`/`released_at`) 복구, 외부 ETF 8종·현물환 5종·상폐 26종 복구, 전체 저장소 `pytest` 스위트 실행은 미완료 상태입니다.
