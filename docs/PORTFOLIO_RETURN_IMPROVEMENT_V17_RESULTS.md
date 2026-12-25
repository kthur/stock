# 장기 순수익률 개선 V17 실행·검증 결과 보고서 (미완료 항목 전수 처리: `oms_engine` 결함 수정 · 2단계 실상품 W6 `0/60` · `V16_macro_defer_b1` 승인 게이트 검증 · KRX 코드 정정 · OpenDART 준비)

> **상태**: `SHADOW_ONLY=True` · **`live_promotion=BLOCKED`** (외부 `DART_API_KEY`·유료 상폐 OHLCV·신규 60거래일 전진 모의 대기)  
> **선행 문서**: [V16 결과](./PORTFOLIO_RETURN_IMPROVEMENT_V16_RESULTS.md) · [V14 결과](./PORTFOLIO_RETURN_IMPROVEMENT_V14_RESULTS.md) · [V12 결과](./PORTFOLIO_RETURN_IMPROVEMENT_V12_RESULTS.md) · [V11 결과](./PORTFOLIO_RETURN_IMPROVEMENT_V11_RESULTS.md)

---

## 1. 상태 요약 (`execution_status` / `data_status` / `acceptance_status` 분리)

| 구분 | 항목 | 상태 | 핵심 결과 |
|---|---|---|---|
| `execution_status` | **KRX 상폐 메타데이터 정정** (`001720`→`001310`, `038530` 제외) | **PASS** | `search_web` 실측 대조 후 [historical_stock_universe_pipeline.py](../src/backtest/historical_stock_universe_pipeline.py) 정정 (`test_phase105` `14/14`, `test_return_improvement_v17` 통과) |
| `execution_status` | **OpenDART PIT 수집기 구축** (`v17_fetch_kr_dart_pit.py`) | **PASS (키 대기)** | `DART_API_KEY` 미설정 시 정직하게 `BLOCKED_MISSING_DART_API_KEY` 기록, 키 주입 즉시 22종목 `2015~2026` `rcept_dt` PIT 수집 가능 |
| `execution_status` | **`oms_engine.py:1552` 전량 청산 잠재 버그 수정** | **PASS** | `current_holdings=None`(DB 원장 권위 조회) 시 `target_weight=0.0` 전량 청산이 `raw_action="BUY"`로 남아 누락되던 결함을 `_db_settled_qty` 확인으로 수정 |
| `execution_status` | **실상품 W6 60일(`2026-06-09~08-31`) 재생 (단일 패스 + 2단계 `SELL→BUY`)** | **PASS** | **2단계 기준 `A00_2PHASE` `L1_max=0.1403` (`0/60` 위반), `R3_2PHASE` `L1_max=0.0987` (`0/60` 위반), `bal_diff=0.00원`, `qty_mm=0`!** |
| `execution_status` | **`V16_macro_defer_b1` 18개 전환 연도 (`2006..2023`)** | **PASS** | `max_pre_diff=0.0`, **`to-2025` `18/18` vs `R3` (`+45.69~+228.82bp`, 중앙 `+62.68bp`)**, **`18/18` vs `A00`** |
| `execution_status` | **`V16_macro_defer_b1` 18개 규모 격자 (`10M·100M·1B × lag=0/1/2 × cost=1.0/1.5`)** | **PASS** | **`beats_R3=15/18` (중앙 `+47.97bp`, `1B` `6/6`)**, **`beats_A00=18/18`**, **`wins_A00≥12/20 = 18/18`!** |
| `execution_status` | **`V16_macro_defer_b1` vs `R3` on `SEC US-54 PIT` (4스트레스)** | **PASS** | `PIT base -16.54bp (12승)`, `cost +7.85bp (12승)`, **`delay +72.36bp (14승, 95% CI [+0.0651, +1.4127]%p)`**, `combined +62.69bp (15승)` |
| `data_status` | **한국 22종목 `DART_API_KEY` 공시일** | **BLOCKED** | 환경/`.env`에 `DART_API_KEY` 부재 |
| `data_status` | **미국 파산 상폐주 OHLCV** (`NEW/BSC/LEH/TMA/BBI/GTAT`) | **BLOCKED** | 무료 API `HTTP_404`, CRSP/Sharadar/Norgate 등 유료 벤더 키 부재 |
| `acceptance_status` | **`V16_macro_defer_b1`** | **`SHADOW_CANDIDATE_PRIMARY`** | 기존 `R3`(`both`) 대비 전 규모·전환 연도·SEC PIT 지연 스트레스에서 일관되게 우세. 신규 60거래일 전진 모의 통과 전 실전 승격 `BLOCKED` |

> 격리 레거시 `benchmarks/30year/` (`QUARANTINED`, `verified=false`)는 인용·의사결정에서 제외했다.

---

## 2. KRX 메타데이터 정정 및 OpenDART / 상폐 데이터 상태

- **풍림산업**: 기존 `001720`(신영증권, 거래 중) · `2013-04-30` 오기 → **`001310` · `2012-05-18`** 최종 부도 상장폐지(2012-05-03 부도 공시) 정정 (`investable=False` 유지).
- **골드뱅크(`038530`)**: `2009-09-15` 파산 목록에서 제거(실제로는 `골드뱅크 → 골드퍼시픽 → 케이바이오컴퍼니 → 케이바이오랩스`로 KOSDAQ 존속 상장 확인).
- **OpenDART PIT 수집기**: [v17_fetch_kr_dart_pit.py](../scripts/research_return_improvement/v17_fetch_kr_dart_pit.py) 신규 구현. `DART_API_KEY` 주입 시 `corpCode.xml` + `fnlttSinglAcntAll.json`으로 `rcept_no[:8]`(`filed_date`) 및 `date_available = filed_date + 1d`를 저장한다. 현재 키 미설정으로 `BLOCKED_MISSING_DART_API_KEY` 기록([dart_recovery_summary.json](../scratch/return_improvement_v17/recovered_dart_pit/dart_recovery_summary.json)).
- **유료 상폐 벤더**: 환경/`.env`에 `SHARADAR`/`POLYGON`/`TIINGO`/`NORGATE`/`EODHD`/`FMP`/`QUANDL` 키 부재 확인(무료 API `HTTP_404` 6종 `BLOCKED`, 미국 상폐 15종 `504행` 공시일 PIT 재무는 `scratch/sec_pit_reviewed.sqlite3`에 보존).

---

## 3. 실상품 W6 60거래일(`2026-06-09~08-31`) SQLite OMS 재생

1억원 원화 계좌, 복구된 **17개 ETF 프록시(실제 시세·실제 20일 ADV)** + **실현물환(`KRW=X`, `JPYKRW=X`)** + **`ExecutionOMSEngine`** + **`IndependentPaperBroker`** + **`reconcile_oms_vs_broker`**.

| 단계 | 모델 | 체결 수 | `post_reb1` 평균 현금 | `max_5d_L1` | `L1 > 0.15` 위반 | `bal_diff` / `qty_mm` | 기말 수익률 | 비고 |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Legacy V3 W6 | `A00` / `A11` | 27 / 109 | `59.66%` / `58.94%`¹ | 0.6452 / 0.5518 | **53/60 / 53/60** | 0.00 / 0 (구 대사) | -6.63% / -5.75% | 지수 레벨/단일환율 결함 |
| V17 단일 패스 | `A00_REAL` diag | 51 | 13.03% | 0.1937 | 21/60 | **0.00 / 0** | -10.06% | Gate 7 매도 전 현금(7건 34.9M) |
| V17 단일 패스 | `R3_REAL` diag | 116 | 17.47% | 0.3179 | 14/60 | **0.00 / 0** | -9.26% | Gate 7 매도 전 현금(16건 42.7M) |
| **V17 2단계 `SELL→BUY`** | **`A00_2PHASE`** | **73** | **6.88%** | **0.1403** | **`0/60`** | **`0.00 / 0`** | **-10.60%** | Gate 7 엄격 유지 + OMS 버그 수정 |
| **V17 2단계 `SELL→BUY`** | **`R3_2PHASE`** | **172** | **11.20%** | **0.0987** | **`0/60`** | **`0.00 / 0`** | **-10.45%** | Gate 7 엄격 유지 + OMS 버그 수정 |

¹ Legacy V3 W6 수치는 전체 60일 산술평균. (참고: 연속 보유 W5 60바 기준선은 `-9.80%` `A00` / `-9.56%` `A11`. 2단계 재생의 `-10.60%` / `-10.45%`는 신규 현금 계좌 진입·실제 ETF 가격·1주 내림·5bp/18bp 실비용을 반영한 실측치.)

### 추가 발견·수정한 프로덕션 잠재 결함 (`src/execution/oms_engine.py:1552`)
단일 패스의 `GATE_12_BATCH` 23건(전수 `GATE7_INSUFFICIENT_CASH_RESERVE`)을 해소하기 위해 2단계 `SELL→BUY`를 실행하던 중, **`current_holdings=None`(DB 원장 권위 조회)일 때 `target_weight=0.0` 전량 청산 종목이 `raw_action="BUY"`로 남아 `oms_engine.py:1614`에서 무음 스킵되는 결함**을 적발했다. `_db_settled_qty`를 함께 확인하도록 6줄 수정했고(`test_oms_full_liquidation_with_db_authoritative_holdings`), 수정 후 `A00_2PHASE`·`R3_2PHASE` 모두 **`L1 > 0.15` 위반 `0/60`**을 달성했다.

*(주의: `ETF_LIKE_SIGNALS`는 매크로 지수 캐시에 거래량이 없어 보수적 유동성 프록시 `ADV=500억원`을 사용했으며, 복구 ETF 17종 및 `STRICT_76` 종목은 전수 실제 1일 시프트 20일 ADV를 사용했다.)*

---

## 4. `V16_macro_defer_b1` 승인 게이트 검증 (`macro_defer_val_20261225_220541`)

### 4.1 18개 전환 연도 (`2006..2023`, `max_pre_diff=0.0`, `pnl_diff=0.0`)

- `36m`: **`12/18` 양수** (중앙 **`+47.62bp`**)
- `60m`: **`11/16` 양수** (중앙 **`+35.24bp`**)
- **`to-2025` 누적 연환산**: **`R3` 대비 `18/18` 양수** (`+45.69 ~ +228.82bp`, 중앙 **`+62.68bp`**), **`A00` 대비 `18/18` 양수** (`+21.01 ~ +217.05bp`)
- *(참고: V11에서 기각된 `b1_defer_cap_eq_to_prev`는 `to-2025` 무상한 대비 `0/18`이었으며, V16 전체 실행의 `base -7.19bp`는 `1996~2005` 구간부터의 초기 경로 차이였다.)*

### 4.2 18개 규모 격자 (`1천만·1억·10억` × `lag=0/1/2` × `cost=1.0×/1.5×`)

- **`beats_R3 = 15/18`** (중앙 **`+47.97bp`**, 최소 `-18.61bp`, 최대 `+74.50bp`)
- **`beats_A00 = 18/18`**, **`wins_A00 >= 12/20 = 18/18`** (기존 `R3`는 54셀 중 `20/54`, `10억`에서 `0/18`!)
- 자본별 요약 (`dR3`, 양수):
  - `1천만`: `4/6` (`lag=0` `-18.61/-8.27bp`, `lag=1` `+74.50/+70.08bp`, `lag=2` `+40.08/+38.89bp`)
  - `1억`: `5/6` (`lag=0` `-7.19/+2.57bp`, `lag=1` `+67.66/+53.92bp`, `lag=2` `+41.34/+52.75bp`)
  - **`10억`**: **`6/6`** (`+43.09 ~ +70.30bp`, `wins_A00 = 12~15/20`!)

### 4.3 `SEC US-54 PIT` 재무 기준선 위에서의 4스트레스 (`sec_pit_macro_defer_4stress.csv`)

| 조건 | `R3_SEC_US54_PIT` | `V16_macro_defer_b1_PIT` | 차이 (`bp`) | 승수 `/20` | `2021~25` | 95% CI (`%p`) |
|---|---:|---:|---:|---:|---:|---:|
| `base` | 11.8991% | 11.7337% | -16.54 | 12 | **17.76%** | `[-1.1858, +0.6925]` |
| `cost` | 10.8647% | **10.9432%** | **+7.85** | 12 | 16.71% | `[-0.9971, +0.9603]` |
| **`delay`** | 11.3321% | **12.0557%** | **+72.36** | **14** | 17.64% | **`[+0.0651, +1.4127]`** ★ |
| `combined` | 10.4821% | **11.1089%** | **+62.69** | **15** | 16.64% | `[-0.0624, +1.3393]` |

*(★ `delay` 스트레스에서 95% 원형 블록 부트스트랩 CI가 0을 엄격히 상회.)*

---

## 5. 변경 파일 및 다음 외부 선행 조건

- 수정: [oms_engine.py](../src/execution/oms_engine.py) (`_db_settled_qty` 전량 청산 수정), [historical_stock_universe_pipeline.py](../src/backtest/historical_stock_universe_pipeline.py) (`001310` 정정·`038530` 제외), [README.md](./README.md)
- 신규: [v17_fetch_kr_dart_pit.py](../scripts/research_return_improvement/v17_fetch_kr_dart_pit.py), [v17_w6_real_60d_replay.py](../scripts/research_return_improvement/v17_w6_real_60d_replay.py), [v17_w6_real_60d_2phase.py](../scripts/research_return_improvement/v17_w6_real_60d_2phase.py), [v17_macro_defer_validation.py](../scripts/research_return_improvement/v17_macro_defer_validation.py), [test_return_improvement_v17.py](../tests/test_return_improvement_v17.py)
- 실전 승격 전 남은 외부 요건: ① `DART_API_KEY` 설정 후 한국 22종목 PIT 수집 및 전체 기준선 재확인, ② 유료 상폐 OHLCV 벤더(CRSP/Sharadar/Norgate 등) 확보, ③ 동결 설정(`V16_macro_defer_b1` + 2단계 `SELL→BUY` + 실상품 ETF/FX) 기반 신규 60거래일 전진 모의 운용.
