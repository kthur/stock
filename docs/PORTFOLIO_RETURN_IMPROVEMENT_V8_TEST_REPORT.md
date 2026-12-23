# V8 테스트 및 검증 결과 보고서

> **검증 기준일**: 2026-12-24  
> **기준 계획 / 결과 문서**: [PORTFOLIO_RETURN_IMPROVEMENT_V8.md](./PORTFOLIO_RETURN_IMPROVEMENT_V8.md) · [PORTFOLIO_RETURN_IMPROVEMENT_V8_RESULTS.md](./PORTFOLIO_RETURN_IMPROVEMENT_V8_RESULTS.md)  
> **실행 환경**: Windows PowerShell 5.1, Python `3.12.16`, `pytest 9.2.0`, 오프라인 엄격 시점 캐시(`HISTORICAL_OFFLINE=1`, `synthetic_rows=0`)  
> **상태**: **`SHADOW_ONLY`** (실전 승격·자동 주문 반영 보류)

---

## 1. 전체 테스트·정적 분석·보안 게이트 요약

| 게이트 | 대상 | 결과 | 비고 |
|---|---|---|---|
| **pytest (회귀·통합·경계 10개 파일)** | V3~V8 + P0 OMS + 아키텍처 경계 | **83 passed, 0 failed** (`60.61s`) | Dash `pytest_addhooks` 경고 1건 (기존 외부 플러그인) |
| **ruff (`E9,F63,F7,F82,F401,F841`)** | V8 수정·신규 Python 10개 파일 | **All checks passed (`exit=0`)** | 문법·미정의·미사용 import/변수 0건 |
| **bandit (`-q -ll`)** | `src/` 수정·신규 4개 파일 | **0 issues (`exit=0`)** | Medium/High 보안 취약점 0건 |
| **오프라인 V8 파이프라인 실행** | [v8_followthrough.py](../scripts/research_return_improvement/v8_followthrough.py) | **성공 (`exit=0`, `494.3s`)** | [followthrough_20261224_063435](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v8/followthrough_20261224_063435) |

---

## 2. pytest 파일별 실행 결과 (83/83 PASS)

| 테스트 파일 | 통과 수 | 주요 검증 내용 |
|---|---:|---|
| [test_return_improvement_v8_followthrough.py](../tests/test_return_improvement_v8_followthrough.py) | **4** | 공통 FX 검증기(JPY 100엔 단위·TZ 누락·역방향 통화쌍·미래 수신·대체값), 실제 SQLite 11건 OMS + 이중 계좌, 시장 폭 상태 머신 8건, 규모 격자 A00 누락 차단 |
| [test_return_improvement_v7_followthrough.py](../tests/test_return_improvement_v7_followthrough.py) | **6** | `_parse_bool_flag`·폴백 환율 거부(`FALLBACK_FX_RATE_REJECTED(USD->KRW)`), 9건 주문 자격 경계·SQLite OMS 통합, 강제 상폐 정산 `0/20/50%` 멱등성, `neutral_shrink` 계수 고정 |
| [test_return_improvement_v6_followthrough.py](../tests/test_return_improvement_v6_followthrough.py) | **3** | `non_tradable_symbols` 실시간 연동, 정지→재개→부분 체결→취소 증명, LOYO·목표 변화 분류 |
| [test_return_improvement_v6.py](../tests/test_return_improvement_v6.py) | **11** | V6 시장 적응·지연 IC·중복률 검증 |
| [test_return_improvement_v5_followthrough.py](../tests/test_return_improvement_v5_followthrough.py) | **6** | V5 후속 P0~P2 회귀 |
| [test_return_improvement_v5.py](../tests/test_return_improvement_v5.py) | **11** | V5 현지 시장 폭·확인 히스테리시스 |
| [test_return_improvement_v4.py](../tests/test_return_improvement_v4.py) | **18** | V4 원장·급등/회귀 검증 누수 방지 |
| [test_return_improvement_v3.py](../tests/test_return_improvement_v3.py) | **9** | V3 시가 갭·원시 관측·잠금·마찰비용 |
| [test_return_improvement_p0_oms.py](../tests/test_return_improvement_p0_oms.py) | **10** | P0 OMS 대사·체결 잔량·중복 체결 방지 |
| [test_architecture_boundaries.py](../tests/test_architecture_boundaries.py) | **5** | 단일 루트 `src/` AST 의존 경계 (**0 SCCs / 0 upward violations**) |
| **합계** | **83** | **전원 통과 (1 warning: Dash pytest hook)** |

---

## 3. V8 §3.1 실제 SQLite OMS 11건 경계 테스트 상세

산출물: [order_gate_replay.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v8/followthrough_20261224_063435/order_gate_replay.csv) · [account_reconciliation.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v8/followthrough_20261224_063435/account_reconciliation.csv)

| `case_id` | 계좌 | 기대 / 실제 계획 | 자격 판정 및 차단 사유 | 결과 |
|---|---|---:|---|---|
| `fresh` | `DEFAULT_ACCOUNT` | `1 / 1` | `AAPL=OK` → `AAPL:q=14:DEFAULT_ACCOUNT` | PASS |
| `stale` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=STALE_FX_RATE(USD->KRW)` | PASS |
| `future` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=FX_FUTURE_RECEIVED(USD->KRW)` | PASS |
| `no_timestamp` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=MISSING_FX_OBSERVED_AT(USD->KRW)` | PASS |
| `pair_mismatch` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=FX_PAIR_MISMATCH(EURKRW!=USDKRW)` | PASS |
| `late_received` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=FX_FUTURE_RECEIVED(USD->KRW)` | PASS |
| `fallback` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=FALLBACK_FX_RATE_REJECTED(USD->KRW)` | PASS |
| `fallback_held_usd` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=FALLBACK_FX_RATE_REJECTED(USD->KRW)` | PASS |
| `jpy_missing` | `DEFAULT_ACCOUNT` | `0 / 0` | `7203.T=MISSING_FX(JPY)` → `nav_reliable=False` 계좌 주문 중단 | PASS |
| `account_not_default` | `TEST_B` | `1 / 1` | `AAPL=OK` → `AAPL:q=13:TEST_B` (`DEFAULT_ACCOUNT` 9주와 격리) | PASS |
| `stale_per_pick` | `DEFAULT_ACCOUNT` | `0 / 0` | `AAPL=STALE_FX_RATE(USD->KRW)` | PASS |

- **테스트 중 실제 발견·수정 결함**: 1차 실행에서 `account_not_default`가 `q=13` 대신 `q=14`로 실패 → [portfolio_oms_stage.py](../src/pipeline/portfolio_oms_stage.py)가 보유량을 반올림 `weight`로만 전달해 1억원 계좌의 `AAPL` 1주(`weight=0.0027`)가 정수 변환 시 `0주`로 절사되던 실제 결함을 발견·수정(`{s: dict(info)}`로 정수 `quantity`/`shares` 직접 전달).
- **이중 계좌·재시작 중복 체결 대사**: `TEST_B` 매수 `7주` → 새 `ExecutionOMSEngine` 인스턴스 재시작 → 동일 `fill_id` 재전송 → `DEFAULT_ACCOUNT` 보유 `0건`, `TEST_B` 보유 `7주`, `reconciliation_passed=True`, `unexplained_diff_krw=0.0`, `qty_mismatches=0`, `nav_reliable=True`.

---

## 4. V8 §6.1 시장 폭 상태 머신 8건 경계 테스트

산출물: [market_state_trace.csv](file:///c:/Users/kyung/project/stock/scratch/return_improvement_v8/followthrough_20261224_063435/market_state_trace.csv)

| 시나리오 | 기대 감액 여부 | 실제 | 결과 |
|---|---|---|---|
| `normal_2_sessions` | `True` | `True` | PASS |
| `middle_unknown` | `False` | `False` | PASS |
| `middle_missing_asof` | `False` | `False` | PASS |
| `middle_same_as_date` | `False` | `False` | PASS |
| `middle_backwards_asof` | `False` | `False` | PASS |
| `middle_future_asof` | `False` | `False` | PASS |
| `holiday_repeat_holds_not_advances` | `False` | `False` | PASS |
| `year_roll_resets_streak` | `False` | `False` | PASS |

---

## 5. V8 원장·`confirm_b1_same`·데이터 한계 검증 요약

- **동일 버킷 노출 복귀율 재현 (`2021~2025`)**: `both` 60봉 `29/42`(익일 체결·1%p 초과 감액 `13/26`), `confirm_2` `29/43`(`7/21`), `confirm_b1_same` `30/43`(`7/20`) — [PORTFOLIO_RETURN_IMPROVEMENT_V8.md](./PORTFOLIO_RETURN_IMPROVEMENT_V8.md) §4.1 수치와 일치.
- **`confirm_b1_same` (1차 가설) 4조건**: 기본 **+6.50bp**(`12.1247%`), 비용 **+5.31bp**, 지연 **+34.87bp**, 복합 **+12.67bp**, 2021~25 **`18.3334%`**, 2026 YTD **`10.14%`**. 단 연 변동성 상승(`14.5310% → 14.8824%`), Sharpe 하락(`0.7188 → 0.7092`), 지연/복합 MDD 악화(`−17.97%`/`−18.28%`), 4개 95% CI 모두 0 포함으로 **`SHADOW_ONLY` 유지**.
- **회귀 지정일 (`confirm_b1_same`)**: `2021-12-30`(`EQ_2PCT` 대기), `2022-01-17`(`GROSS_3PCT`, 원인 불일치로 계속 대기), `2022-02-18`(`EQ_2PCT,GROSS_3PCT` 대기), `2022-03-08`·`2022-04-27`(`is_crisis=True` → 즉시 강제 적용).
- **동적 디스크 원천 스캔**: `strict_76=76`, `ext13_found=0`, `ext13_missing=13`, `008400` 상한값 `249행` 격리.
- **규모 격자·신호 계보**: `R3` `pass_ytd_positive=27/27`, **`pass_ytd_beats_a00=0/27`**, `strategy_lineage.csv` `400행`(`available_at`·`first_fill_at` 실측 `0행`).

---

## 6. 미검증 범위 (후속 과제)

- 저장소 전체 테스트 스위트(`1,149+`개) 미실행 (이번 범위는 V3~V8·OMS·아키텍처 경계 10개 파일).
- [strategy_trials_v7.csv](./reports/strategy_trials_v7.csv) 미산출 스트레스 신뢰구간 **78개**(`--fill-78-cis` 구현 완료, 미실행).
- 외부 ETF 8종·현물환 5종·상폐 26종 원자료 미확보로 W6 실상품 재생 및 자연 보유 상폐 손실 미검증.
- #8·#11 공시 원천(`filing_id`, `released_at`) 미복구 및 동결 후 미사용 신규 60거래일 모의 운용 미수행.

---

## 7. 재현 명령 (Windows PowerShell 5.1)

```powershell
$env:HISTORICAL_OFFLINE = "1"
$env:PYTHONUTF8 = "1"
& .\.venv\python.exe -B -m pytest -p no:cacheprovider -q --tb=short `
  tests/test_return_improvement_v8_followthrough.py `
  tests/test_return_improvement_v7_followthrough.py `
  tests/test_return_improvement_v6_followthrough.py `
  tests/test_return_improvement_v6.py `
  tests/test_return_improvement_v5_followthrough.py `
  tests/test_return_improvement_v5.py `
  tests/test_return_improvement_v4.py `
  tests/test_return_improvement_v3.py `
  tests/test_return_improvement_p0_oms.py `
  tests/test_architecture_boundaries.py

& .\.venv\python.exe -m ruff check --select E9,F63,F7,F82,F401,F841 `
  src/execution/fx_validation.py src/execution/oms_engine.py `
  src/pipeline/ensemble_risk_stage.py src/pipeline/portfolio_oms_stage.py `
  scripts/research_return_improvement/unified_ledger.py `
  scripts/research_return_improvement/market_adaptation.py `
  scripts/research_return_improvement/v7_followthrough.py `
  scripts/research_return_improvement/v8_followthrough.py `
  tests/test_return_improvement_v8_followthrough.py `
  tests/test_return_improvement_v7_followthrough.py

& .\.venv\python.exe -m bandit -q -ll `
  src/execution/fx_validation.py src/execution/oms_engine.py `
  src/pipeline/ensemble_risk_stage.py src/pipeline/portfolio_oms_stage.py
```
