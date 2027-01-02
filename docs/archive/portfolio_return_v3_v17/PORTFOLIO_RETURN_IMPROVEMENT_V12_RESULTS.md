# 장기 순수익률 개선 V12 실행·검증 결과 보고서 (후속 우선순위: 수신 시각·로컬 감사·78칸 CI·규모 216행)

> **상태**: `SHADOW_ONLY=True` · **`live_promotion=BLOCKED`** · **`b1_defer_cap_eq_to_prev_blanket=REJECTED_DO_NOT_PROMOTE`**
> **실행 산출물**:
> - 감사·78칸 CI: `scratch/return_improvement_v12/priority_20261224_210703/` (`elapsed_sec=1892.2`, `V12_CI78_EXIT=0`)
> - 규모 `162+54`행: `scratch/return_improvement_v12/capacity216_20261224_213909/` (`elapsed_sec=4155.0`, `V12_CAP216_EXIT=0`)
> **선행 문서**: [PORTFOLIO_RETURN_IMPROVEMENT_V11.md](./PORTFOLIO_RETURN_IMPROVEMENT_V11.md) | [V11 결과](./PORTFOLIO_RETURN_IMPROVEMENT_V11_RESULTS.md)

---

## 1. 상태 요약 (`execution_status` / `data_status` / `acceptance_status` 분리)

| 구분 | 항목 | 상태 | 근거 |
|---|---|---|---|
| `execution_status` | `market_data_loader_live_received_at` | **PASS** | 실시간 네트워크 조회 시에만 `usdkrw_received_at` UTC 기록, 캐시 폴백 시 미기재 유지 (`test_return_improvement_v12_priority.py` 2/2 PASS) |
| `execution_status` | `local_data_audit` | **PASS** | `local_data_audit_v12.json` (ETF 8·현물환 5·평가 구간 상폐 11·`008400` 이상치·DB 행수 점검) |
| `execution_status` | `strategy_trials_complete_78_cis` | **PASS** | **`78/78` 보완(`112/112` 산출·유한), `max_point_diff_bp=0.0049bp`(≤`0.01bp`, 불일치 `0건`)** |
| `execution_status` | `capacity_actual_162_plus_54` | **PASS** | `capacity_actual.csv` **162키 정확 일치** + 별도 `capacity_defer_cap_54.csv` **54행**, 상한 초과 **`0/3,403`**, 최대 손익차 **`0.0원`** |
| `data_status` | `usdkrw_received_at_offline_cache` | **BLOCKED** | 오프라인 캐시에는 과거 수신 시각 미보유(`now()` 백필 금지 유지) |
| `data_status` | `etf_8` / `spot_fx_5` / `eval_delisted_11` | **BLOCKED_ABSENT_LOCAL** | 로컬 캐시·DB 보유 `0/8` · `0/5` · `0/11` (`SP500_WMT.parquet` ≠ `WM` 구분) |
| `data_status` | `quarantine_008400` | **VERIFIED_EXCLUDED_FROM_STRICT_76** | `3,000행`, `min=165.0`, `max=9,999,999.0` 이상치 확인, `STRICT_76` 미포함 확인 |
| `data_status` | `filing_pit_21_constant_firms` / `w6_real_instruments_and_forward_60d` | **NOT_RUN** | 공시 원본 대조·실상품 W6·신규 60거래일 전진 모의 미실행 |
| `acceptance_status` | `live_promotion` | **BLOCKED** | 실상품·상폐 데이터 부재, 전환 18개년 열위, W6·전진 60일 미완료 |
| `acceptance_status` | `b1_defer_cap_eq_to_prev_blanket` | **REJECTED_DO_NOT_PROMOTE** | 시작 고정 216행에서는 `54/54` > R3이나, V11 18개 전환 연도(동일 연도 무상한 대비 `0/18`) 및 `1B` 자본 역전(`lag=0` `2/6`, `lag=2` `0/6`)으로 일괄 승격 불가 |

> 격리 레거시 `benchmarks/30year/` (`QUARANTINED`, `verified=false`)는 인용·의사결정에서 제외했다.

---

## 2. 코드 변경 및 테스트

| 파일 | 변경 내용 |
|---|---|
| [market_data_loader.py](../src/pipeline/market_data_loader.py) | `_fetch_one`에서 증분(`new_df`)·전체 실시간 네트워크 조회(`_download_indicator_network`) 성공 시에만 `usdkrw_received_at` UTC ISO 시각을 해당 행에 기록. 캐시 히트·DB 폴백 시 미기재(`None`) 유지 (`ensemble_risk_stage.py:572`와 직접 연결) |
| [v12_priority_runner.py](../scripts/research_return_improvement/v12_priority_runner.py) | `audit`·`ci78`·`capacity216` 단계별 순차 실행기 신규 작성(증분 저장, 저RAM `≤3GB` 환경 안전, `strategy_trials_complete.csv` 점추정 정합성 `≤0.01bp` 및 유한성 검증, `capacity_actual.csv` 162키 + 별도 `capacity_defer_cap_54.csv` 분리 저장) |
| [test_return_improvement_v12_priority.py](../tests/test_return_improvement_v12_priority.py) | `usdkrw_received_at` 실시간 vs 캐시 정직성 검증, `SP500_WMT` vs `WM` 구분 및 `008400` 격리 검증 테스트 2건 신규 추가 |

- **검증 이력**: 1차 `v12_priority` collection 오류(`v6_analysis`→`v6_strategy_review`, `Optional` 누락) 및 `ruff` 수정 → 2차 `1/2 PASS` (`fetch_market_indicators`→`fetch_indicator_history` 테스트명 정정) → 최종 **`2/2 PASS` (`PYTEST_V12_EXIT=0`)**, `ruff`(`v12_priority_runner.py`, `test_return_improvement_v12_priority.py`, `market_data_loader.py` `E9,F63,F7,F82`) **`EXIT=0`**, `bandit -q -ll` **`EXIT=0`**. (참고: `market_data_loader.py:27`의 기존 미사용 `MarketIndicatorStorage` import는 타 모듈 참조 가능성으로 보존.)

---

## 3. 로컬 데이터 감사 결과 (`local_data_audit_v12.json`)

- **`STRICT_76`**: `76`종목 (`data/cache/stock_universe_30yr/` 총 `92`개 parquet).
- **부재 확인 (합성 대체 없음)**:
  - ETF 8종 (`EWT`, `EWS`, `CNYA`, `EWC`, `EWZ`, `QQQ`, `EWJ`, `069500.KS`): **`0/8`** (`BLOCKED_ABSENT_LOCAL`)
  - 현물환 5종 (`TWD`, `SGD`, `CNY`, `CAD`, `BRL`): **`0/5`** (`BLOCKED_ABSENT_LOCAL`)
  - 평가 구간(`2006~2025`) 상폐 누락 11종 (`NEW`, `BSC`, `CC`, `LEH`, `WB`, `WM`, `038530`, `TMA`, `BBI`, `001720`, `GTAT`): **`0/11`** (`SP500_WMT.parquet`는 월마트 `WMT`로 별도 구분)
- **`008400` 이상치·격리**: `KOSPI_008400.parquet` 존재(`1997-06-24..2009-05-12`, `3,000행`, `min_close=165.0`, `max_close=9,999,999.0`), **`in_strict_76=false`** 확인.
- **SQLite DB 현황**: 루트 `market_indicators.db`(`global_indicators=0`, `stock_fundamentals=0`, `fundamental_cache_meta=0`), `stock_prices.db`(`0행`), `scratch/recovery-sp500-indicators.db`(`global_indicators=5,186`, `stock_fundamentals=16,339`, `fundamental_cache_meta=3,026`).

---

## 4. 과거 전략표 78칸 CI 보완 (`strategy_trials_complete.csv`)

- **완성도**: 기존 `strategy_trials_v7.csv` 28실험 × 4조건 = **112셀** 중 미산출 **`78/78` 전수 보완** (`total_computed=112/112`, `total_finite=112/112`).
- **재현 정밀도**: `max_point_diff_bp = 0.0049bp` (`≤ 0.01bp` 기준 `0건` 위반).
- **95% 원형 블록 부트스트랩 CI가 0을 배제한 셀 (다중검정 미보정 탐색 결과)**:
  - **`110/112` 셀은 0을 포함.**
  - **`2/112` 셀만 0을 배제** (우연 기대치 약 `5.6/112` 이하이므로 단독 승격 근거로 사용하지 않음):
    1. `DROP_rim_valuation` / `combined`: **`+4.65bp`** (`[+0.0033, +0.1013]%p`) — 공시 정합성 부족 가능성이 있는 `rim_valuation` 제거 시 비용·지연 동시 조건에서 소폭 우세.
    2. `RISK_DROP_ALL_3` / `delay`: **`−9.56bp`** (`[−0.2000, −0.0128]%p`) — 위험 조정 3종(`latr_factor`, `factor_neutralized`, `vol_target`) 동시 제거 시 1일 지연에서 유의하게 악화.

---

## 5. 규모 격자 `162 + 54`행 실측 (`capacity_actual.csv`, `capacity_defer_cap_54.csv`)

### 5.1 전체 통과 집계 (`54` 셀 = `3` 자본 × `3` 기산 × `3` 지연 × `2` 비용)

| 모델 | vs A00 CAGR 양수 | vs R3 CAGR 양수 | 연간 승수 `≥12/20` | 위기 `5/5` | 상한 초과 | 최대 손익 귀속 차 |
|---|---:|---:|---:|---:|---:|---:|
| `R3` (`both`) | `54/54` | 기준 | `20/54` (`10M:12`, `100M:8`, `1B:0`) | `54/54` | — | `0.0원` |
| `confirm_b1_same` (무상한) | `54/54` | `41/54` | **`54/54`** | `54/54` | — | `0.0원` |
| `confirm_b1_same_defer_cap_lr1bp` | `54/54` | **`54/54`** | **`54/54`** | `54/54` | **`0 / 3,403`** | `0.0원` |

`defer_cap_lr1bp` vs 무상한 `confirm_b1_same`: 양수 **`37/54`** (최소 `−13.04bp`, 중앙값 **`+6.14bp`**, 최대 `+71.08bp`).

### 5.2 자본 규모 × 추가 지연별 중앙값 (`dR3` / `dUncap`)

| 자본(원) | `lag` | `R3` 중앙 CAGR / `dA00` | 무상한 `dR3` (양수) | 상한(`lr1bp`) `dR3` (양수) | 상한 vs 무상한 (양수) | 상한 초과 |
|---:|---:|---:|---:|---:|---:|---:|
| 1천만 | 0 | — (`R3` 자본별: `11.9606%`, `+118.63bp`) | `−22.82bp` (`0/6`) | **`+26.68bp`** (`6/6`) | **`+48.38bp`** (`6/6`) | `0` |
| 1천만 | 1 | — | `+70.62bp` (`6/6`) | `+70.22bp` (`6/6`) | `+1.28bp` (`3/6`) | `0` |
| 1천만 | 2 | — | `+63.57bp` (`6/6`) | `+66.63bp` (`6/6`) | `+3.05bp` (`6/6`) | `0` |
| 1억 | 0 | — (`R3` 자본별: `11.2939%`, `+116.72bp`) | `−16.18bp` (`0/6`) | **`+32.95bp`** (`6/6`) | **`+50.16bp`** (`6/6`) | `0` |
| 1억 | 1 | — | `+61.36bp` (`6/6`) | `+75.30bp` (`6/6`) | `+12.40bp` (`6/6`) | `0` |
| 1억 | 2 | — | `+69.18bp` (`6/6`) | `+72.06bp` (`6/6`) | `+2.96bp` (`3/6`) | `0` |
| 10억 | 0 | — (`R3` 자본별: `9.7921%`, `+109.77bp`) | `+49.22bp` (`5/6`) | `+45.71bp` (`6/6`) | **`−3.56bp`** (`2/6`) | `0` |
| 10억 | 1 | — | `+51.42bp` (`6/6`) | `+59.12bp` (`6/6`) | `+6.14bp` (`5/6`) | `0` |
| 10억 | 2 | — | `+81.62bp` (`6/6`) | `+75.17bp` (`6/6`) | **`−6.67bp`** (`0/6`) | `0` |

**해석**:
- `confirm_b1_same` 무상한은 `R3`의 규모별 승수 저하(`1B` `0/18`)를 `54/54`로 회복하지만, `1천만`·`1억`의 `lag=0`에서 전수(`0/6`씩) `R3`에 밀렸다.
- `largest_remainder_1bp` 상한은 시작 고정 경로에서 `1천만`·`1억` `lag=0`의 열세를 `+48~50bp` 만회해 `54/54`로 개선하고 상한 초과를 `0/3,403`으로 막았다.
- **그러나** `10억` `lag=0`(`2/6`, `−3.56bp`)·`lag=2`(`0/6`, `−6.67bp`)에서 무상한 대비 역전되고, V11의 18개 전환 연도(`2006..2023`, 2025년 말까지 `0/18`)에서도 무상한 대비 열위였다. 따라서 **초기 경로 의존성과 규모 민감성**이 확인된 상태로, 일괄 상한 승격 기각(`REJECTED_DO_NOT_PROMOTE`)과 실전 차단(`BLOCKED`)을 유지한다.

---

## 6. 주요 산출물 SHA-256

| 파일 | SHA-256 |
|---|---|
| `priority_20261224_210703/local_data_audit_v12.json` | `5d618cd0e9c26be3d262a831851f2a6cbe103f2999ec093232abfa2bfaea0c45` |
| `priority_20261224_210703/strategy_trials_complete.csv` | `a99746830a355818ca008a48a8c6a5d6cc3d07cac849580ece6d0e094b0e4928` |
| `priority_20261224_210703/v12_priority_summary.json` | `1d2789abe0c568fc83ded53c2cc3614f065c05bcb69eecebf7392068529015db` |
| `capacity216_20261224_213909/capacity_actual.csv` | `7c706f16684fb6c7e733ef88a717ecc43a74275e3717fa722c48030fa9baab76` |
| `capacity216_20261224_213909/capacity_defer_cap_54.csv` | `8f4ed0ae7d8968ee57a7d495e8c07b50d946394071fb1320ec7aa3f5b91b30b1` |
| `capacity216_20261224_213909/v12_priority_summary.json` | `17bfff8d2f3eeba885671c324b4b40697f29db13afd06f9e3c7bb2cee6ca84e9` |

---

## 7. 잔여 차단 항목

1. **외부 데이터 수집 필요(`BLOCKED`)**: ETF 프록시 8종(`EWT`, `EWS`, `CNYA`, `EWC`, `EWZ`, `QQQ`, `EWJ`, `069500.KS`), 현물환 5종(`TWD`, `SGD`, `CNY`, `CAD`, `BRL`), 평가 구간 상폐 11종(전체 26종), 오프라인 캐시의 `usdkrw_received_at`.
2. **재무 공시·단독 전략 실험(`NOT_RUN`)**: 장기 상수 재무 21/76 공시 원본 대조(`scratch/recovery-sp500-indicators.db`의 `stock_fundamentals` `16,339행` 우선 조사 가능) 및 `replacement_cost.csv` 기반 4·8·34·11·9·24·14·35·37 단독 검증.
3. **운영 승격(`BLOCKED`)**: 실상품 매핑 후 W6 네 계좌 대사 및 설정 동결 후 신규 60거래일 전진 모의 운용 완료 후 별도 심사.
