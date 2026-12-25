# 장기 순수익률 개선 V13 실행·검증 결과 보고서 (장기 상수 재무 21/76 대조 및 `replacement_cost.csv` 단독 전략 검증)

> **상태**: `SHADOW_ONLY=True` · **`live_promotion=BLOCKED`** · **`replacement_cost_gate_promotion=NOT_PROVEN`**
> **실행 산출물**: `scratch/return_improvement_v13/audit_rep_20261225_011620/` (`elapsed_sec=101.0`, `V13_EXIT=0`)
> **선행 문서**: [PORTFOLIO_RETURN_IMPROVEMENT_V11.md](./PORTFOLIO_RETURN_IMPROVEMENT_V11.md) §6.3 | [V12 결과](./PORTFOLIO_RETURN_IMPROVEMENT_V12_RESULTS.md)

---

## 1. 상태 요약 (`execution_status` / `data_status` / `acceptance_status` 분리)

| 구분 | 항목 | 상태 | 근거 |
|---|---|---|---|
| `execution_status` | `filing_coverage_audit` | **PASS** | `STRICT_76` 전원 대조 완료 (`filing_coverage.csv` 76행, `filing_summary_v13.json`) |
| `execution_status` | `replacement_cost_standalone` | **PASS** | 4전략(`4·34·14·37`) × 2비용 × 3경로 = 24요약행, **`30,886`개** 교체 로그 (`replacement_cost.csv`, `cal_signal_bars=596`) |
| `data_status` | `recovery_db_filing_pit` | **BLOCKED_NO_FILING_DATE_AND_PRE2021_ABSENT** | `stock_fundamentals` `16,339행`(`2021-08-31..2026-10-31`)에 `filing_date`/`received_at`/`restatement` 컬럼 전부 부재, `2006~2020` **전 종목(76/76)** `ROE=0.12`/`OM=0.10` 상수 채움 |
| `data_status` | `external_filing_dates` | **BLOCKED** | DART/SEC 공시 접수일·정정 버전 원본 미연동 |
| `acceptance_status` | `live_promotion` | **BLOCKED** | 재무 PIT·상폐·실상품 W6·신규 60거래일 전진 모의 미충족 |
| `acceptance_status` | `replacement_cost_gate_standalone` | **NOT_PROVEN** | `cost_gated_swap` vs `always_swap` **16개 명목 95% CI 전수 0 포함** (`1.5×` 비용에서는 `4/4` 양수) |

> 격리 레거시 `benchmarks/30year/` (`QUARANTINED`, `verified=false`)는 인용·의사결정에서 제외했다.

---

## 2. 장기 상수 재무 21/76 대조 (`filing_coverage.csv`)

### 2.1 핵심 발견: `2006~2020` 전 종목(`76/76`)이 고정 기본값 `0.12`/`0.10`

`scratch/recovery-sp500-indicators.db`(`stock_fundamentals` `16,339행`, `3,026종목`, `fundamental_cache_meta` `3,026행`, `last_fetched=2026-07-16` 스냅샷)와 `STRICT_76`의 `panel.price_tensor[symbol]`을 교차 대조했다.

- **`2006~2025` 중앙값 기준**: **`76/76` 전 종목** `panel_roe_median == 0.12`, `panel_om_median == 0.10` (2006~2020년 15년간 전 종목이 고정 기본값으로 사전 채움돼 `notna()`가 100%로 표시됨).
- **원천 DB 메타데이터 결측**: `has_filing_date=False`, `has_received_at=False`, `has_restatement_version=False`. 관측 기간은 **`2021-08-31 .. 2026-10-31`** 뿐이다.
- **최대 괴리 사례 (`2022~2025` 실제값 vs `0.12`/`0.10` 중앙값)**:
  - `BKNG` (NASDAQ): DB ROE 중앙값 **`0.6000`** vs 패널 중앙값 `0.12` (차이 **`0.4800`**)
  - `066970` (KOSDAQ): DB ROE 중앙값 **`−0.3386`** vs 패널 중앙값 `0.12` (차이 **`0.4586`**)
  - `NVDA` (SP500): DB OM 중앙값 **`0.6000`** vs 패널 중앙값 `0.10` (차이 **`0.5000`**)
  - `AAPL` (SP500): DB ROE 중앙값 `0.4249` vs `0.12`, `pre21`: `[0.12]` 단일값 / `post22`: `0.0000..0.6000` (초기 `0`원 행 혼입)

### 2.2 시장별 분류 (`51 + 4 + 21 = 76`)

| 시장 | `ABSENT_IN_RECOVERY_DB` | `PRESENT_ZERO_BOOK_VALUE` | `PRESENT_2021_PLUS_NO_FILING_DATE` | 합계 |
|---|---:|---:|---:|---:|
| `KOSDAQ` | **8** | **4** | 1 | 13 |
| `KOSPI` | 1 | 0 | 8 | 9 |
| `NASDAQ` | 0 | 0 | 15 | 15 |
| `RUSSELL2000` | **12** | 0 | 2 | 14 |
| `SP500` | 0 | 0 | 25 | 25 |
| **합계** | **21** | **4** | **51** | **76** |

- **`ABSENT_IN_RECOVERY_DB` (21종목, `roe_unique<=1` & `om_unique<=1`)**: `018260`, `035760`, `035900`, `041510`, `058470`, `086520`, `091990`, `196170`, `247540`, `ALNY`, `CNO`, `CRUS`, `EXPO`, `FORM`, `GLPI`, `HALO`, `MEDP`, `POWI`, `SAIA`, `SSD`, `TKR` — 2022~2025년에도 `0.12`/`0.10` 상수 유지.
- **`PRESENT_ZERO_BOOK_VALUE` (4종목, 전부 KOSDAQ)**: `005290`, `039030`, `095660`, `278280` — DB에 `book_value=0`만 존재하여 ROE 정상 산출 불가(`005290` `post22` `0.0000..0.6000` 이상 클리핑값 혼입).
- **`KOSDAQ`(13종목 중 12종목=92.3%)과 `RUSSELL2000`(14종목 중 12종목=85.7%)의 재무 품질이 특히 취약**하다.
- **시사점**: `rim_valuation`(9), `mq_factor`(11) 품질 항, `accruals_quality`(24)는 `2006~2020` 동안 사실상 상수 재무(`0.12`/`0.10`) 위에서 가격·모멘텀만으로 작동했다. V12의 `DROP_rim_valuation/combined` **`+4.65bp`**(`[+0.0033, +0.1013]%p`) 개선도 이 구조적 결함과 일관된다.

---

## 3. 단독 전략 교체 비용 3경로 검증 (`replacement_cost.csv`, `replacement_cost_summary.csv`)

### 3.1 설계 원칙 (V11 §6.3 준수)

- 대상 전략: **4 `vcp_rule`**, **34 `range_expansion_breakout`**, **14 `short_term_reversal`**, **37 `overnight_gap_reversal`**.
- 평가 구간: `2006~2025` (`512`개 10거래일 리밸런싱 기간, `2003~2005` 워밍업 포함 총 `596`개 신호 바, `30,886`개 교체 로그), **다음 시가 체결(`exec_bar = sig_bar + 1`) → 10거래일 보유**.
- **점수→bp 직접 환산 금지**: 동일 `(전략, 시장)`의 완료된 과거 교체 쌍 **`label_end_bar < sig_bar`**(퍼징, 최소 30쌍, 미달 시 전략 전역 폴백, 그래도 미달 시 `HOLD_UNCALIBRATED`)만으로 ridge-안정화 OLS 기울기(`≥0` 클리핑)를 학습해 `expected_gross_excess_bps` 산출.
- **실측 마찰 비용**: `HistoricalStockUniverseBacktester.MARKET_FRICTIONS`(수수료·KRX 매도세·스프레드) + Gatheral 제곱근 시장충격(슬롯 200만원 / 20일 ADV), 동일 시장·동일 통화 교체 기준 환전 `0bp`, `1.0×`/`1.5×` 비용 민감도.

### 3.2 3경로 성과 비교 (`hold` / `always_swap` / `cost_gated_swap`)

| 전략 | 비용 배수 | `hold` CAGR / Sharpe | `always_swap` CAGR / Sharpe / 교체 / 비용합 | `cost_gated_swap` CAGR / Sharpe / 교체 / 비용합 | `cost_gated − always_swap` (10일 평균, 95% CI) |
|---|---:|---:|---:|---:|---:|
| `vcp_rule` (4) | 1.0× | `11.8559%` / `0.5687` | **`14.0191%`** / `0.6337` / `2,230` / `20,012.71bp` | `12.7936%` / `0.5728` / `902` / `6,231.49bp` | `−3.7533bp` `[−24.3925, +15.6373]` |
| `vcp_rule` (4) | 1.5× | `11.8559%` / `0.5687` | `12.8394%` / `0.5843` / `2,230` / `30,019.06bp` | **`13.8349%`** / `0.6120` / `811` / `8,125.10bp` | `+4.2577bp` `[−17.4104, +26.5496]` |
| `range_expansion_breakout` (34) | 1.0× | `11.9381%` / `0.5206` | `11.9907%` / `0.5446` / `4,167` / `41,627.48bp` | **`14.2208%`** / `0.6193` / `843` / `18,791.53bp` | **`+8.6458bp`** `[−15.1917, +33.1809]` |
| `range_expansion_breakout` (34) | 1.5× | `11.9381%` / `0.5206` | `9.5889%` / `0.4430` / `4,167` / `62,441.22bp` | **`14.2689%`** / `0.6417` / `634` / `20,696.96bp` | **`+16.6468bp`** `[−6.9291, +40.4451]` |
| `short_term_reversal` (14) | 1.0× | **`19.7867%`** / `0.9494` | `16.2890%` / `0.6860` / `3,914` / `39,537.80bp` | `14.9724%` / `0.6582` / `2,467` / `18,516.52bp` | `−5.3265bp` `[−21.3950, +10.3124]` |
| `short_term_reversal` (14) | 1.5× | **`19.7867%`** / `0.9494` | `13.9303%` / `0.5962` / `3,914` / `59,306.70bp` | `15.9447%` / `0.6877` / `2,004` / `17,293.53bp` | `+6.5292bp` `[−12.8817, +24.1569]` |
| `overnight_gap_reversal` (37) | 1.0× | **`17.8154%`** / `0.7981` | `14.7630%` / `0.6362` / `4,119` / `41,726.23bp` | `14.5177%` / `0.6499` / `1,367` / `19,266.67bp` | `−1.8664bp` `[−20.6798, +17.4844]` |
| `overnight_gap_reversal` (37) | 1.5× | **`17.8154%`** / `0.7981` | `12.3021%` / `0.5397` / `4,119` / `62,589.34bp` | `14.3208%` / `0.6702` / `694` / `10,216.11bp` | `+5.1170bp` `[−20.7877, +31.4724]` |

- **16개 명목 95% CI(`hold`/`cost_gated` vs `always_swap`) 전원 0 포함** → 단독 교체 게이트 실전 승격 불가(`NOT_PROVEN`).
- **`1.5×` 비용 스트레스에서는 4/4 전략 전부 `cost_gated_swap > always_swap`** (교체 횟수 **`49~85%` 감축**, 누적 비용 **`67~84%` 절감**).
- **`range_expansion_breakout`(34)**은 `1.0×`/`1.5×` 모두 `hold`와 `always_swap`을 동시에 상회(`+8.65bp`, `+16.65bp`).
- **`short_term_reversal`(14)·`overnight_gap_reversal`(37)**은 10거래일 고정 보유 창에서 **무교체 `hold`(`19.79%`/`17.82%`)가 양 교체 경로를 압도**했다. (`STRICT_76` 생존 편향 + 1~3일 단기 신호의 10일 회전 불일치 + 과다 마찰비용 누적 `~40,000~62,589bp` 복합 효과.)

---

## 4. 변경 파일, 테스트, SHA-256

- **신규 파일**:
  - [v13_fundamentals_and_replacement.py](../scripts/research_return_improvement/v13_fundamentals_and_replacement.py)
  - [test_return_improvement_v13.py](../tests/test_return_improvement_v13.py) (`3/3 PASS`, `ruff`/`bandit` `EXIT=0`)
- **검증 SHA-256** (`manifest.json`, `recovery_db_sha256=4ff23380449b35c7ee687bf99beb1039b0e626152ba4c22ad6651c220bdaa1bf`):
  - `filing_coverage.csv`: `3f1895e3b48eef05539931cb65c559942b9b93647a7081f9b647d66507a09407`
  - `filing_summary_v13.json`: `2bd6e5042a6f80dc81cb1236a9f2a68f0b51b735e2c247596aa5514ff2dba69c`
  - `replacement_cost.csv`: `d083b109ff7788482c084fb96f50bf72c206d8e972b36dfce97a3a034f24da9f`
  - `replacement_cost_summary.csv`: `6516e986ab134044f44f097b044099294d9e73f9108438eb11e2307223c45879`
  - `v13_summary.json`: `a9b5a3b99a5dfde43d52dc795119461cc59c8cd3df553c618589026cfb2c5494`

---

## 5. 다음 권장 우선순위

1. **외부 PIT 데이터 확보 (`BLOCKED`)**: `DART`/`SEC` 공시 접수일(`filing_date`/`received_at`/정정 이력)·`2006~2021` 과거 재무, ETF 8종·현물환 5종·상폐 11(전체 26)종.
2. **단기 신호 주기 정합 검증**: `14`(단기 반전)·`37`(갭 반전)은 10일 리밸런싱 대신 1·3·5일 보유 주기에서 비용 차감 후 `hold` 대비 초과 여부를 재검증하고, `34`(레인지 돌파)의 `cost_gated_swap`을 R3 통합 원장 단일 변경 실험으로 검증.
3. **운영 승격 (`BLOCKED`)**: 실상품 매핑 후 W6 네 계좌 대사 및 동결 설정 신규 60거래일 전진 모의 운용.
