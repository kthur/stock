# 장기 순수익률 개선 v8 실행·검증 결과 보고서

> **기준 계획**: [PORTFOLIO_RETURN_IMPROVEMENT_V8.md](./PORTFOLIO_RETURN_IMPROVEMENT_V8.md)  
> **실행 환경**: 오프라인 엄격 시점 캐시(`1996-01-01~2026-08-31`, 엄격 76종목, `synthetic_rows=0`, KRW 기준, 사후 배율 없음)  
> **상태**: **`SHADOW_ONLY`** (실전 승격·자동 주문 반영 보류, 격리된 `benchmarks/30year/` 미사용)  
> **산출물 디렉터리**: [followthrough_20261224_063435](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v8/followthrough_20261224_063435) (`elapsed_sec=494.3s`)

---

## 1. 핵심 요약 및 판정

| 우선순위 | V8 항목 | 구현·수정 요약 | 실측 결과 | 판정 |
|---|---|---|---|---|
| **P0** | §3.1~3.2 주문 환율·계좌 통합 | [fx_validation.py](file:///c:/Users/kyung/project/stock/src/execution/fx_validation.py) 신설, [ensemble_risk_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/ensemble_risk_stage.py)·[portfolio_oms_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/portfolio_oms_stage.py)·[oms_engine.py](file:///c:/Users/kyung/project/stock/src/execution/oms_engine.py) 단일 검증 통합, 평가·주문 환율 분리, `nav_reliable` 도입, `account_id` 진입 시 고정, 보유량 정수 `quantity`/`shares` 직접 전달 | **11/11 PASS**(실제 SQLite 연결), 이중 계좌 격리(`TEST_B: q=13` vs `DEFAULT_ACCOUNT`), 재시작 중복 체결 대사 **`0.0원`·수량 차이 `0`** | **코드 결함 해소 완료** (외부 상품 8·환율 5 부재로 W6 실상품 재생은 미완료) |
| **P0** | §3.3 동적 원천 디스크 검사 | `v8_followthrough.py`에서 `data/cache`·`data` 실제 파일 스캔 | `strict_76=76`, `ext13_found=0`, `ext13_missing=13`, `008400` 상한값 `249행` 격리(해시 포함) | **정직 부재 확인** |
| **P1** | §4.1~4.2 복귀 노출 정의 정합 | [unified_ledger.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/unified_ledger.py)에 `virtual_eq_w`, `actual_stk_eq_w`, `is_irregular_crisis_bar` 기록 | `both`: 전체 60봉 `29/42`, 체결·감액 `13/26` / `confirm_2`: `29/43`, `7/21` (**V8 §4.1 수치 완전 재현**) | **정합화 완료** |
| **P1** | §5.1~5.3 `confirm_b1_same` 1차 가설 | 분기 1만 대기 + 원인 교집합 요구 + 분기 2 즉시 유지 + 비정기 위기 시 대기 초기화 | 4조건 모두 `both` 초과(**+6.50 / +5.31 / +34.87 / +12.67bp**), 2021~25 **`18.3334%`**, 2026 YTD **`10.14%`**. 단 **연 변동성 상승(`14.8824%`)·Sharpe 하락(`0.7092`)·지연 MDD 악화(`−17.97%`)·4개 CI 모두 0 포함** | **`SHADOW_ONLY` 유지** (변동성·MDD·CI 기준 미달) |
| **P1** | §6.1 시장 폭 상태 머신 | [market_adaptation.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/market_adaptation.py) 및 [v7_followthrough.py](file:///c:/Users/kyung/project/stock/scripts/research_return_improvement/v7_followthrough.py) 결측·동일·역행·미래·연도 교체 시 연속 횟수 초기화 | 경계 **8/8 PASS** (정상 2세션만 `True`, 나머지 7종 모두 `False`) | **결함 해소 완료** |
| **P2** | §8.1·§8.3 규모 격자·신호 계보 | `v7_followthrough.py` A00 누락/중복 시 `ValueError`, `pass_ytd_beats_a00` 분리, SHA-256 `signal_id` | `R3`: `pass_ytd_positive=27/27`, **`pass_ytd_beats_a00=0/27`**, `signal_lineage` `400행`(`available_at`·`first_fill_at` 실측 `0행`) | **실전 확대 보류** |

---

## 2. §3.1~3.2 실제 SQLite OMS 11건 경계 시험 및 이중 계좌 격리

산출물: [order_gate_replay.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v8/followthrough_20261224_063435/order_gate_replay.csv), [account_reconciliation.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v8/followthrough_20261224_063435/account_reconciliation.csv).

- **수정 중 추가 발견·해결 결함**: 기존 [portfolio_oms_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/portfolio_oms_stage.py)가 `holdings_snapshot`에서 보유량을 반올림 `weight`로만 추출해, 1억원 계좌의 `AAPL` 1주(`weight=0.0027`)가 정수 변환 과정에서 **0주로 절사**(`q=14` 생성)되던 결함을 발견하고 `{s: dict(info)}` 정수 수량 직접 전달로 수정하여 `TEST_B`에서 정확한 **`q=13`**을 확인했습니다.

| 사례 | 계좌 | 기대 / 실제 계획 | 판정·사유 |
|---|---|---:|---|
| `fresh` | `DEFAULT_ACCOUNT` | `1 / 1` | `AAPL:q=14:DEFAULT_ACCOUNT` (`OK`) |
| `stale` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=STALE_FX_RATE(USD->KRW)` |
| `future` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=FX_FUTURE_RECEIVED(USD->KRW)` |
| `no_timestamp` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=MISSING_FX_OBSERVED_AT(USD->KRW)` |
| `pair_mismatch` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=FX_PAIR_MISMATCH(EURKRW!=USDKRW)` |
| `late_received` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=FX_FUTURE_RECEIVED(USD->KRW)` |
| `fallback` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=FALLBACK_FX_RATE_REJECTED(USD->KRW)` |
| `fallback_held_usd` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=FALLBACK_FX_RATE_REJECTED(USD->KRW)` (평가 환율 역류 차단) |
| `jpy_missing` | `DEFAULT_ACCOUNT` | `0 / 0` | `7203.T=MISSING_FX(JPY)` → `nav_reliable=False` 계좌 주문 중단 |
| `account_not_default` | `TEST_B` | `1 / 1` | `AAPL:q=13:TEST_B` (`DEFAULT_ACCOUNT` 9주와 완전 격리) |
| `stale_per_pick` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=STALE_FX_RATE(USD->KRW)` (전·후단 판정 일치) |

- **이중 계좌·재시작 대사**: `TEST_B` 매수 7주 → 재시작 후 동일 `fill_id` 재전송 → `DEFAULT_ACCOUNT` 보유 `0건`, `TEST_B` 보유 `7주`, `reconciliation_passed=True`, `unexplained_diff_krw=0.0`, `qty_mismatches=0`.

---

## 3. §4.1~4.2 복귀 노출 정합화 및 §5.3 `confirm_b1_same` 결과

산출물: [paired_risk_paths.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v8/followthrough_20261224_063435/paired_risk_paths.csv), [risk_event_path.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v8/followthrough_20261224_063435/risk_event_path.csv).

### 3.1 `R3` 분기별 4조건 성과 (단위: %, 차이 bp, 95% CI %p vs `both`)

| `rd_mode` | 조건 | 2006~25 CAGR | 2021~25 CAGR | 2026 YTD | Sharpe | 변동성 | MDD | 최악36(vs A00) | 누적마찰(bp) | `both` 대비(bp) [95% CI] | 승수 /20 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `both` | base | 12.0597 | 16.3598 | 9.23 | 0.7188 | 14.5310 | −16.5625 | −1.7958 | 3,478.47 | 기준 | — |
| **`confirm_b1_same`** | base | **12.1247** | **18.3334** | **10.14** | 0.7092 | 14.8824 | **−16.3214** | **−0.5047** | 3,211.62 | **+6.50** [−0.9761, +1.0358] | 11 |
| **`confirm_b1_same`** | cost | **11.1343** | 17.0152 | **9.43** | 0.6503 | 14.8604 | **−16.8330** | **−0.9151** | 4,675.19 | **+5.31** [−0.9910, +0.9930] | 12 |
| **`confirm_b1_same`** | delay | **11.9030** | 18.1788 | 9.79 | **0.6911** | 15.0151 | −17.9738 | **−0.0001** | 3,186.39 | **+34.87** [−0.8198, +1.3837] | 14 |
| **`confirm_b1_same`** | combined | **10.8417** | 16.9597 | 8.67 | 0.6270 | 15.0318 | −18.2797 | **−0.0530** | 4,649.30 | **+12.67** [−1.0391, +1.1780] | 11 |
| `confirm_b1` | base | 12.0544 | 18.4453 | 10.15 | 0.7057 | 14.8640 | −16.6829 | −0.5290 | 3,212.44 | −0.53 [−1.0267, +0.9512] | 11 |
| `confirm_2`¹ | base | 11.7772 | 18.2718 | 7.75 | 0.6937 | 14.7360 | −16.7070 | −1.5597 | 3,191.55 | −28.25 [−1.3852, +0.7037] | 9 |
| `confirm_same` | base | 11.9138 | 18.1633 | 7.73 | 0.7011 | 14.7600 | −16.7595 | −0.4968 | 3,204.40 | −14.59 [−1.2455, +0.8500] | 9 |

¹ `confirm_2`의 v7(`11.7986%`) 대비 `−2.14bp` 차이는 V8 §5.1의 **비정기 위기 회전 시 대기 상태 초기화 수정**이 반영된 결과입니다. 모든 모드·조건에서 위기 `5/5`, 원장 차이 `0.0원`.

### 3.2 동일 버킷 기준 복귀율 재산출 (2021~2025)

| `rd_mode` | 전체 사건 (20봉 / 60봉) | 익일 체결·1%p 초과 감액 (20봉 / 60봉) |
|---|---|---|
| `both` | 42건 (`24/42`, `29/42`) | 26건 (`8/26`, `13/26`) |
| `confirm_2` | 43건 (`25/43`, `29/43`) | 21건 (`3/21`, `7/21`) |
| `confirm_b1_same` | 43건 (`25/43`, `30/43`) | 20건 (`2/20`, `7/20`) |

- **`confirm_b1_same` 회귀 지정일**: `2021-12-30`(`EQ_2PCT` 대기), `2022-01-17`(`GROSS_3PCT`, 원인 불일치로 **계속 대기** — 교차 원인 오확인 해소), `2022-02-18`(`EQ_2PCT,GROSS_3PCT` 대기), `2022-03-08`·`2022-04-27`(`is_crisis=True` → **즉시 강제 적용**).

---

## 4. 품질 게이트 및 미완료 항목

- **품질 게이트 통과 기록**
  - `pytest` (V3~V8 + P0 OMS + 아키텍처 경계 10개 파일): **83 passed**, 1 warning(Dash pytest hook)
  - `ruff check --select E9,F63,F7,F82,F401,F841`: **All checks passed**
  - `bandit -q -ll`: **0 issues**
- **남은 작업 (외부 데이터·추가 계산 필요)**
  1. 외부 ETF 8종(`EWT/EWS/CNYA/EWC/QQQ/EWJ/069500.KS/EWZ`)·현물환 5종(`TWD/SGD/CNY/CAD/BRL`)·상폐 26종 원자료 확보 및 W6 실상품 재생.
  2. `strategy_trials_v7.csv`의 미산출 스트레스 신뢰구간 **78개**(`v8_followthrough.py --fill-78-cis` 구현 완료, 미실행).
  3. 8번·11번의 원천 공시(`filing_id`, `released_at`) 복구 및 사전 채움 제거 검증.
  4. 설정 동결 후 미사용 신규 **60거래일** 실시간 모의 운용.
