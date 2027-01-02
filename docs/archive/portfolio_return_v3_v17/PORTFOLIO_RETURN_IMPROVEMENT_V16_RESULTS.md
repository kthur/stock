# 장기 순수익률 개선 V16 실행·검증 결과 보고서 (데이터 복구 · 실상품 매핑 · `R3` 위험 재진입 개선)

> **상태**: `SHADOW_ONLY=True` · **`live_promotion=BLOCKED`**  
> **선행 문서**: [V14 결과](./PORTFOLIO_RETURN_IMPROVEMENT_V14_RESULTS.md) · [연도별 분석](./PORTFOLIO_ANNUAL_BREAKDOWN_REPORT.md) · [V13 결과](./PORTFOLIO_RETURN_IMPROVEMENT_V13_RESULTS.md) · [V12 결과](./PORTFOLIO_RETURN_IMPROVEMENT_V12_RESULTS.md)  
> **비파괴 원칙**: 기존 `data/cache/` 및 `scratch/return_improvement_v2..v15/` 미수정. 모든 신규 복구 원자료·실험 산출물은 `scratch/return_improvement_v16/`에 SHA-256 매니페스트와 함께 저장.

---

## 1. 상태 요약 (`execution_status` / `data_status` / `acceptance_status` 분리)

| 구분 | 항목 | 상태 | 핵심 수치 및 근거 |
|---|---|---|---|
| `data_status` | **ETF 프록시 17종(18개 지수 전원)** | **RECOVERED** | 기존 누락 8종(`EWT`, `EWS`, `CNYA`, `EWC`, `EWZ`, `QQQ`, `EWJ`, `069500.KS`) 포함 **`17/17`종 복구**(`2026-06-17` 기준 `18/18` 거래 가능, `2006-01-01` 시점 `11/18` 상장 완료) |
| `data_status` | **현물환 5통화 (`TWD·SGD·CNY·CAD·BRL`)** | **RECOVERED** | `TWDKRW=X`/`SGDKRW=X`/`CADKRW=X`/`KRW=X`/`JPYKRW=X` 직접 + `CNY=X`/`BRL=X` 교차환율(`KRW=X / XXX=X`, 교차 중앙오차 `1.15~5.38bp`) |
| `data_status` | **미국 `STRICT_76` 54종목 `SEC EDGAR XBRL PIT`** | **RECOVERED (`2009~2026`)** | **`54/54`종목 OK**, **`54/54` `2021년 이전` 공시 보유**(`XOM`/`DIS`/`GOOGL`/`AVGO` 전신 CIK 통합, 기존 누락 `RUSSELL2000` **`12/12` 복구**), **`101,222` 팩트**, 연간 `10-K/A` **`2,411`행(`pre-2021` `1,497`행)** |
| `data_status` | **한국 `STRICT_76` 22종목 공시일(`filing_date`)** | **BLOCKED** | `DART_API_KEY` 부재. `pykrx`는 2006/2020년 시장 배수(`BPS·PER·PBR·EPS·DIV·DPS`)만 제공하며 `filing_date` 없음 |
| `data_status` | **상폐 11종(평가 구간) OHLCV** | **BLOCKED (외부 유료 필요)** | 미국 파산주 6종(`NEW/BSC/LEH/TMA/BBI/GTAT`) 무료 API `HTTP_404`. **티커 재사용/오매핑 6건(`CC`, `WB`, `WM`, `CMRC`, `001720`, `038530`) 확인 및 오인입 차단**. 단, 미국 상폐 **15종(`504`행)**은 `scratch/sec_pit_reviewed.sqlite3`에 공시일 검증 PIT 재무 보유 |
| `execution_status` | **2026-06-17 실상품 전환 & 60일 매핑 점검** | **PASS** | `2026-06-17` 누락 `41.393%p` → **`39.079%p` 주문 가능**(잔여 `2.314%p`는 1주 내림 현금). 60일(5리밸런싱일) 매핑 비중 `A00`: **`26.41% → 99.80%`**, `R3`: **`43.32% → 100.00%`** |
| `execution_status` | **`R3` 위험 재진입 `8변형 × 4스트레스` & SEC PIT 대조** | **PASS (`40/40`, `pnl_diff=0.0`, 위기 `5/5`)** | `A00_base` `10.5626%`, `R3_both` `12.0597%`, `V8_confirm_b1_same` `11.9109%` 기존 V9~V14 수치 소수 4자리 완전 재현 |
| `acceptance_status` | **`V16_macro_defer_b1`** | **`SHADOW_ONLY` 유력 후보** | `R3` 대비 4스트레스 모두 **`13~14/20` 연승**, `cost`(`+2.57bp`)·`delay`(`+67.66bp`)·`combined`(`+53.92bp`) 우세, `2021~2025` **`17.74%`**(`A00` `17.46%`·`R3` `16.36%` 상회). 단, 명목 95% CI 4건 모두 0 포함(`delay` `[-0.0341, +1.4201]%p`) 및 `2026 YTD` `7.60%` 열세로 실전 승격 보류 |
| `acceptance_status` | **`V16_ewma1_recovery`** | **보류 (지연 민감)** | `base`(`+20.85bp`, Sharpe `0.7266`)·`cost`(`+12.07bp`) 최상위이나, 1일 지연 시 `−21.22bp`/`−23.08bp` 반전 |
| `acceptance_status` | **`FAST_THRUST`/`FAST_VIX`/`UNCOND_SNAP5`** | **`REJECTED_DO_NOT_PROMOTE`** | `4/4` 스트레스 전패 (`UNCOND_SNAP5`는 `−67~−99bp`, `cost` CI 유의 열위 `[-2.2175, -0.0805]%p`) |
| `acceptance_status` | **`live_promotion`** | **`BLOCKED`** | 한국 DART 공시일, 상폐 OHLCV, 실상품 W6 원장 체결 재생 및 신규 60거래일 전진 모의 운용 미완료 |

> 격리 레거시 `benchmarks/30year/` (`QUARANTINED`, `verified=false`)는 인용·의사결정에서 제외했다.

---

## 2. 데이터 복구 상세

### 2.1 실상품 ETF 프록시(`17/17`) 및 현물환(`5/5`)

- 산출물: [market_data_recovery_manifest.json](../scratch/return_improvement_v16/recovered_data/market_data_recovery_manifest.json) (`elapsed_sec=130.9s`, `sha256` 전수 기록)
- **ETF 프록시**: `INDEX_TO_DOCUMENTED_ETF_PROXY`의 고유 17종(`EWA`, `EWZ`, `EWC`, `ASHR`, `CNYA`, `FEZ`, `EWH`, `INDA`, `EWJ`, `229200.KS`, `069500.KS`, `QQQ`, `IWM`, `EWS`, `SPY`, `EWT`, `VNM`) 전원 수집 완료. 상장 전 구간은 결측 유지(백필 없음).
  - `2006-01-01` 이전 상장 `11/18` 지수(`EWA/EWZ/EWC/FEZ/EWH/EWJ/QQQ/IWM/EWS/SPY/EWT`).
  - `2006-01-01` 이후 상장 `7/18` 지수(`069500.KS` `2007-01-29`, `VNM` `2009-08-14`, `INDA` `2012-02-03`, `ASHR` `2013-11-06`, `229200.KS` `2015-10-01`, `CNYA` `2016-06-16`).
- **현물환(`KRW` 환산)**: `TWDKRW=X`(2003-12~, 중앙오차 `5.38bp`), `SGDKRW=X`(2003-12~, `2.59bp`), `CADKRW=X`(2003-12~, `1.64bp`), `JPYKRW=X`(2003-12~, `1.15bp`), `KRW=X`(2003-12~). `CNYKRW=X`·`BRLKRW=X`는 Yahoo에 최근 1바만 존재하므로 이력 구간은 `KRW=X / CNY=X`(2001-06~)·`KRW=X / BRL=X`(2003-12~) 교차환율 사용(당일 교차오차 `17.51bp`, `2.40bp`).

### 2.2 미국 `STRICT_76` 54종목 `SEC EDGAR XBRL PIT` 복구

- 산출물: [sec_recovery_summary.json](../scratch/return_improvement_v16/recovered_sec_pit/sec_recovery_summary.json) (`sec_us54_xbrl_facts.parquet`, `sec_us54_annual_pit.parquet`, `sec_us54_coverage_audit.csv`)
- **지주회사 개편 전신 CIK 정합성 수정** (`entityName` API 실측 확인):
  - `XOM`: `CIK0002115436` 단독(`66건`, 2026+) → 전신 `CIK0000034088` Exxon Mobil Corp 통합(**`1,877건`, `pre-2021` `1,138건`**)
  - `DIS`: `CIK0001744489` 단독(`837건`, 2019+) → 전신 `CIK0001001039` WALT DISNEY CO 통합(**`2,163건`, `pre-2021` `1,554건`**)
  - `GOOGL`: `CIK0001652044` 단독(`1,107건`, 2015+) → 전신 `CIK0001288776` Google Inc. 통합(**`1,672건`, `pre-2021` `1,074건`**)
  - `AVGO`: `CIK0001730168` 단독(`1,112건`, 2018+) → 전신 `CIK0001441634` Avago Technologies LTD + `CIK0001649338` Broadcom Ltd 통합(**`1,957건`, `pre-2021` `1,280건`**)
- V13에서 `ABSENT_IN_RECOVERY_DB`였던 미국 `RUSSELL2000` **12/12 전수 복구**(2010~2016년 XBRL 시작 시점부터 `filed_date` 보유).
- `date_available = filed_date + 1d` (10-K/10-K/A/20-F 정정 이력 보존, `2,411` 연간 행 중 `roe_pit=1,491`, `op_margin_pit=1,196`, `fcf_pit=1,542`, `pre-2021=1,497`).

### 2.3 상폐 종목 감사 및 **티커 재사용·오매핑 6건 적발**

무료 Yahoo/FDR 응답의 `shortName`/`longName`·상장 기간을 대조해 다음 6건의 **오염 후보를 전원 거부**했다:

| 코드 | 레포 내 기존 메타데이터 | 실제 API 종목명 및 기간 | 조치 |
|---|---|---|---|
| `CC` | Circuit City Stores (2008 파산) | **The Chemours Company** (`2015-06-19~`) | 거부(티커 재사용) |
| `WB` | Wachovia Corp. (2008 합병) | **Weibo Corporation** (`2014-04-17~`) | 거부(티커 재사용) |
| `WM` | Washington Mutual (2008 파산) | **Waste Management, Inc.** (`1996-01-02~`) | 거부(티커 재사용) |
| `CMRC` | Commerce One (2004 상폐) | **Commerce.com, Inc.** (`2020-08-05~`) | 거부(티커 재사용) |
| `001720` | `pipeline.py:799` 풍림산업 (2013 파산) | **Shinyoung Securities Co., Ltd. (신영증권)** (`2000-01-04~`) | **메타데이터 코드 오기 확인, 거부** |
| `038530` | `pipeline.py:804` 골드뱅크 (2009 파산) | **KBIO LABS Inc.** (`2000-06-13~`, 거래 중) | **사명/업종 변경·존속 확인, 거부** |

미국 파산주 `NEW/BSC/LEH/TMA/BBI/GTAT/ETYS/IPET/ENE/WCOM/WBVN`는 무료 Yahoo `HTTP_404`로 OHLCV 복구 불가(CRSP/Sharadar/Norgate 등 유료 원장 필요). 단, 기존 [sec_pit_reviewed.sqlite3](../scratch/sec_pit_reviewed.sqlite3)(`504행`, `15종목`, 1996~2014)에 공시일 검증 PIT 재무가 이미 보존되어 있다.

---

## 3. 실상품 매핑 진단 (`2026-06-17` & 60일 `A00`/`R3`)

### 3.1 `2026-06-17` 기존 누락 8종 (`1억원`, `USD/KRW=1,525.42` `YAHOO_KRW_X`)

V3 §4.2에서 지수 레벨 및 단일 환율 오적용으로 주문량 `0`이 되었던 **41.393%p** 중 **`39.079%p`가 즉시 주문 가능**으로 전환됐다(잔여 **`2.314%p`**는 실제 1주 단위 내림 현금). 참고: 기존 V3 캐시의 당일 USD/KRW는 `1,514.24`(공급자/마감 시각 차 약 0.7%).

| 자산 | 원목표 | 실상품 | 통화 | 실가격 | 정수 수량 | 체결 가능 비중 | 단계/사유 |
|---|---:|---|---|---:|---:|---:|---|
| `TAIWAN_TWSE` | 14.420% | `EWT` | USD | 105.11 | 89 | **14.270%** | `OK: ORDERABLE` |
| `CHINA_SZSE` | 9.650% | `CNYA` | USD | 37.53 | 168 | **9.618%** | `OK: ORDERABLE` |
| `CANADA_TSX` | 5.280% | `EWC` | USD | 58.19 | 59 | **5.237%** | `OK: ORDERABLE` |
| `NASDAQ` | 4.382% | `QQQ` | USD | 722.51 | 3 | **3.306%** | `OK: ORDERABLE` (1주 약 110만원) |
| `JAPAN_TSE` | 3.950% | `EWJ` | USD | 94.45 | 27 | **3.890%** | `OK: ORDERABLE` |
| `BRAZIL_B3` | 2.760% | `EWZ` | USD | 34.11 | 53 | **2.758%** | `OK: ORDERABLE` |
| `AVGO` | 0.505% | `AVGO` | USD | 390.85 | 0 | 0.000% | `LOT_FLOOR_DELTA` (`raw_qty=0.8470`) |
| `032830` | 0.446% | `032830` | KRW | 447,000 | 0 | 0.000% | `LOT_FLOOR_DELTA` (`raw_qty=0.9978`) |

### 3.2 60일(`2026-06-17~08-24`, 5개 리밸런싱일) 매핑 가능 비중

| 모델 | 평균 총 목표 비중 | 기존 매핑 가능(총 목표 대비) | V16 복구 후 매핑 가능 | 증가폭 | 잔여 파생/현물 | 미매핑 |
|---|---:|---:|---:|---:|---:|---:|
| `A00` | 96.35% | 26.41% | **99.80%** | **+73.38%p** | 0.20%p | 0.00%p |
| `R3` | 94.86% | 43.32% | **100.00%** | **+56.68%p** | 0.00%p | 0.00%p |

*(매핑 가능 비중 기준이며, 1주 단위 내림·OMS 한도·체결 슬리피지를 포함한 전액 60일 모의 계좌 대사는 후속 과제다.)*

---

## 4. `R3` 위험 재진입 실험 (`reentry_matrix_v16.csv`)

[unified_ledger.py](../scripts/research_return_improvement/unified_ledger.py)에 기본값 `reentry_policy="NONE"`(기존 V2~V15 100% 동일)으로 옵션 훅을 추가했다. 특히 기존 코드에서 `in_post_risk_down_reentry`가 `True`로만 설정되고 실제로 읽히거나 해제되지 않던 구조를 분리 검증했다.

### 4.1 `base` 조건 성과 비교 (`100M KRW`, `2006~2025`, `pnl_diff=0.0`, 위기 `5/5`)

| 변형 | `rd_mode` / 정책 | 2006~25 CAGR | `dR3` (bp) | 2021~25 | 2026* | Sharpe | Vol | MDD | 최악36(vs A00) | 마찰(bp) | 승수 /20 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `A00_base` | `none` / `NONE` | 10.5626% | — | 17.46% | 12.48% | 0.6228 | 14.63% | -16.97% | 0.00%p | 2,936.82 | — |
| `R3_both` | `both` / `NONE` | 12.0597% | 0.00 | 16.36% | 9.23% | 0.7188 | 14.53% | -16.56% | -1.80%p | 3,478.47 | — |
| `V8_confirm_b1_same` | `confirm_b1_same` / `NONE` | 11.9109% | -14.88 | 18.13% | 7.60% | 0.7021 | 14.73% | -16.76% | -0.58%p | 3,203.53 | 9 |
| **`V16_macro_defer_b1`** | `confirm_b1_same` / `MACRO_DEFER_B1` | **11.9878%** | **-7.19** | **17.74%** | 7.60% | 0.7112 | **14.61%** | -16.76% | **-1.03%p** | **3,251.17** | **13** |
| `V16_fast_thrust` | `both` / `FAST_THRUST_REENTRY` | 11.9697% | -9.00 | 15.34% | 9.22% | 0.7012 | 14.85% | -16.59% | -3.61%p | 3,915.34 | 8 |
| `V16_fast_vix` | `both` / `FAST_VIX_REENTRY` | 12.0240% | -3.57 | 14.91% | 7.80% | 0.7039 | 14.86% | -16.58% | -3.52%p | 3,989.04 | 8 |
| `V16_uncond_snap5` | `both` / `UNCOND_SNAP_UP_5PCT` | 11.2139% | -84.58 | 14.83% | 8.70% | 0.6572 | 14.80% | -17.50% | -3.51%p | 4,166.29 | 9 |
| `V16_ewma1_recovery` | `both` / `EWMA_ALPHA_1_RECOVERY` | **12.2682%** | **+20.85** | 16.69% | 7.81% | **0.7266** | 14.66% | **-16.54%** | -1.91%p | 3,605.29 | 12 |
| `V16_comb_macro_thrust` | `confirm_b1_same` / `COMBINED` | 12.1338% | +7.41 | 17.30% | 8.33% | 0.7187 | 14.65% | -16.84% | -1.00%p | 3,523.92 | 13 |

### 4.2 4개 스트레스(`base / cost / delay / combined`) 강건성 비교 (`dR3`, 승수 `/20`)

| 변형 | `base` | `cost` (1.5×) | `delay` (+1일) | `combined` (1.5× & +1일) | 판정 |
|---|---:|---:|---:|---:|---|
| `V8_confirm_b1_same` | -14.88bp (9승) | -16.41bp (11승) | +62.64bp (13승) | +59.66bp (13승) | `base`/`cost` 열세 |
| **`V16_macro_defer_b1`** | -7.19bp (**13승**) | **+2.57bp (13승)** | **+67.66bp (14승)** | **+53.92bp (13승)** | **`SHADOW_ONLY` 최우선 후보** |
| `V16_ewma1_recovery` | **+20.85bp** (12승) | **+12.07bp** (11승) | -21.22bp (11승) | -23.08bp (10승) | 지연 민감 (보류) |
| `V16_comb_macro_thrust` | +7.41bp (13승) | +29.92bp (15승) | -0.52bp (12승) | -8.73bp (14승) | `delay`/`combined` 약화 (보류) |
| `V16_fast_thrust` | -9.00bp (8승) | -19.19bp (7승) | -15.24bp (10승) | -51.17bp (7승) | 기각 |
| `V16_fast_vix` | -3.57bp (8승) | -20.25bp (7승) | -1.22bp (8승) | -29.47bp (10승) | 기각 |
| `V16_uncond_snap5` | -84.58bp (9승) | -99.47bp* (9승) | -67.28bp (8승) | -80.02bp (8승) | 기각(`*` 유의 열위) |

**핵심 인과 해석**:
- `2021~2025` 열세의 주원인은 **하락 후 코호트 복귀가 느렸기 때문이 아니었다.** 무조건·조건부 빠른 스냅 복귀(`UNCOND_SNAP5`, `FAST_THRUST`, `FAST_VIX`)는 모두 마찰비용을 `+437~+688bp` 키우며 `2021~2025` 수익률을 오히려 `16.36% → 14.83~15.34%`로 깎았다.
- 진짜 원인은 **평온장(`VIX < 24`, `breadth >= 0.50`)에서 발생한 불필요한 분기 1 조기 축소**였으며, 스트레스 시 즉시 축소를 유지하고 평온장에서만 1회 확인 대기하는 **`V16_macro_defer_b1`**이 마찰을 `3,478 → 3,251bp`로 줄이면서 전 스트레스 `13~14/20` 연승·`2021~2025` **`17.74%`**(`A00` 상회)·`cost` MDD **`-16.04%`**를 동시에 달성했다.

---

## 5. 미국 54종목 `SEC EDGAR PIT` 펀더멘털 교체 대조실험 (`sec_pit_overlay_ablation.csv`)

`54/54` 미국 종목에 `date_available <= bar_date` 조건으로 실제 XBRL 연간 `ROE`/`OM`을 주입(**`roe_cells_changed=198,134`**, **`om_cells_changed=158,510`**)하고 기존 상수(`0.12/0.10`) `R3`와 비교했다(XBRL 개시 전 ~2009~2011년 및 한국 22종목은 기존 값 유지).

| 조건 | `R3` (상수 `0.12/0.10`) | `R3_SEC_US54_PIT` | `dR3` (bp) | 95% CI (`%p`) | Vol 변화 | MDD 변화 |
|---|---:|---:|---:|---:|---:|---:|
| `base` | 12.0597% | **11.8991%** | -16.06 | `[-0.5551, +0.1511]` | 14.53% → **14.48%** | -16.56% → **-16.54%** |
| `cost` | 11.0812% | **10.8647%** | -21.65 | `[-0.6082, +0.1054]` | 14.55% → **14.49%** | -17.02% → **-17.00%** |
| `delay` | 11.5543% | **11.3321%** | -22.22 | `[-0.5577, +0.0549]` | 14.70% → **14.65%** | -14.69% → **-14.49%** |
| `combined` | 10.7150% | **10.4821%** | -23.29 | `[-0.5892, +0.0950]` | 14.72% → **14.68%** | -15.08% → **-14.56%** |

**해석**:
- `4/4` 스트레스 모두 **변동성(`-0.04~-0.06%p`)·MDD(`-0.02~-0.52%p`)가 소폭 개선**된 반면, 순 CAGR은 **`-16.06 ~ -23.29bp` 소폭 하락**(4개 CI 모두 0 포함)했다.
- 즉, 기존 `R3`(`12.06%`)에는 미국 종목의 상수 재무(`0.12/0.10`)가 품질/가치 전략(`9·11·24`)을 순수 가격·모멘텀에 가깝게 만들었던 **소폭의 상향 편차(`~16~23bp`)**가 섞여 있었음을 정직하게 확인했다. (V12/V13의 `DROP_rim_valuation/combined = +4.65bp`와도 방향이 일관됨.)

---

## 6. 변경 파일, 테스트 및 다음 단계

- **코드 변경**:
  - [unified_ledger.py](../scripts/research_return_improvement/unified_ledger.py) (기본 `reentry_policy="NONE"` 옵션 훅 추가, `ruff EXIT=0`)
  - [v16_recover_market_data.py](../scripts/research_return_improvement/v16_recover_market_data.py), [v16_recover_sec_pit.py](../scripts/research_return_improvement/v16_recover_sec_pit.py)
  - [v16_real_instrument_w6_diag.py](../scripts/research_return_improvement/v16_real_instrument_w6_diag.py), [v16_w6_60d_coverage.py](../scripts/research_return_improvement/v16_w6_60d_coverage.py), [v16_risk_reentry_experiments.py](../scripts/research_return_improvement/v16_risk_reentry_experiments.py)
  - [test_return_improvement_v16.py](../tests/test_return_improvement_v16.py) (**`4/4 PASS`**, `ruff EXIT=0`)
- **남은 외부/후속 과제**:
  1. 한국 `STRICT_76` 22종목 `DART_API_KEY` 연동 및 `filing_date` PIT 복구 후 **재무 복구 기준선(`R3` + US54 + KR22)** 재확정.
  2. `historical_stock_universe_pipeline.py:799,804` (`001720`/`038530`) 메타데이터 코드 정정 검토 및 유료 상폐 OHLCV(CRSP/Sharadar/Norgate 등) 확보.
  3. 복구된 ETF 17종·현물환 5종을 실제 W6 `ExecutionOMSEngine` 60거래일 원장 재생에 연결(1주 내림·현금·OMS 한도 대사).
  4. `V16_macro_defer_b1`의 `18개 전환 연도(2006..2023)` 민감도·규모 격자(`1천만·1억·10억`) 검증 후 동결 설정 60거래일 라이브 shadow 심사.
