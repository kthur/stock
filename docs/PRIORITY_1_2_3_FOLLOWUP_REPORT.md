# 1·2·3순위 후속 작업 및 검증 보고서 (`SHADOW_ONLY`)

> **작성일**: 2026-12-28 (KST)  
> **승격 상태**: `SHADOW_ONLY` / **`live_promotion=BLOCKED`** ([phase3_promotion_gates.json](file:///c:/Users/kyung/project/stock/benchmarks/phase3_promotion_gates.json))  
> **면책 / 편향 고지**: 개별종목 캐시(`89`개)에는 **미국 상장폐지 15종목 파케이 누락**(`BBI, BSC, CC, CMRC, ENE, ETYS, GTAT, IPET, LEH, NEW, TMA, WB, WBVN, WCOM, WM`) 및 `KOSPI 003550` 시작일 스킵(`2004-11-05`)이 존재하며, 한국 유료 상폐 OHLCV 벤더 데이터가 없습니다. 격리된 레거시 수치(`benchmarks/archived_quarantined/30year/` 등)는 인용하지 않습니다.

---

## 1순위: 환경 위생 정리 및 `G3` 게이트 갱신

- **`.gitignore` 반영**: OpenDartReader/DARTCorpMapper 로컬 캐시 `docs_cache/`, `src/data_layer/dart_corp_codes.json` 추가([.gitignore](file:///c:/Users/kyung/project/stock/.gitignore#L147-L149)). `git check-ignore -v`로 두 항목과 `.env` 무시 확인 완료.
- **경고 정리**: [dart_fundamental_fetcher.py](file:///c:/Users/kyung/project/stock/src/data_layer/dart_fundamental_fetcher.py#L290) `pct_change(4)` → `pct_change(4, fill_method=None)` 적용(`FutureWarning` 제거).
- **`G3` 동적 문구 수정 및 재평가**: [evaluate_phase3_promotion_gates.py](file:///c:/Users/kyung/project/stock/scripts/evaluate_phase3_promotion_gates.py#L208-L232) 재실행으로 [phase3_promotion_gates.json](file:///c:/Users/kyung/project/stock/benchmarks/phase3_promotion_gates.json) 갱신.
  - `dart_api_key_present`: `false` → **`true`** (`dart_api_key_is_placeholder: false`)
  - `stock_fundamentals_rows`: 갱신 시점 `44`행(백필 완료 후 현재 로컬 DB **`1,419`행**)
  - `paid_delisted_ohlcv_vendor`: **`false`** (`G3=FAIL_BLOCKED_EXTERNAL`, `live_promotion=BLOCKED` 유지)
  - 참고: `G1=PASS` (`USD_1X 10.96%/SR 0.90`, `NOFX_1X 10.94%/SR 0.91`, `KRW_1_45X_CD91 13.38%/SR 0.75`), `G2=FAIL` (`USD_1X p=0.952/0.860`), `G4=FAIL_BLOCKED_EXTERNAL`, `G5=IN_PROGRESS (0/60)`, `G6=PARTIAL_LIVE_DRILL_PENDING (91.9%)`.

---

## 2순위: KRX OpenDART PIT 백필 및 격리 전략 회복 OOS 평가

### 2.1 실데이터 PIT 백필 결과 ([backfill_krx_dart_pit.py](file:///c:/Users/kyung/project/stock/scripts/backfill_krx_dart_pit.py))
- **요약**: `37`개 KRX 캐시 종목(`2015~2026`), `502.2s`, API 호출 **`2,855`건** (일일 한도 `20,000`건의 ~14%). [backfill_summary.json](file:///c:/Users/kyung/project/stock/data/cache/dart_pit/backfill_summary.json)
- **`stock_fundamentals` / `stock_fundamentals_history`**: **`1,419`행** (`36/37`종목, `008400`은 `2009-05-12` 상폐로 XBRL 범위 외 `0`행 유지), 분기(`1Q~4Q` 비누적화) `1,387`행 + 연간 단독 `32`행, **`pit_violations_avail_lt_period=0`**, 중앙 공시지연 **`1Q~3Q: 45.0일` / `Q4·FY: 89.0일`**.
- **정합성·위생 검증**:
  - `005930` 2024년 `Q1+Q2+Q3+Q4` 합계: 매출 `300.871T`, 영업이익 `32.726T`, OCF `72.983T`, CapEx `53.742T` (사업보고서와 정확히 일치).
  - `exact 0.0` 개수: `revenue=0`, `operating_income=0`, `shares_outstanding=0`, `book_value=0`, `bps=0`, `total_debt=0`, `cash_equivalents=0` (미제공 1Q/3Q `주식총수`는 `NULL` `715`행 유지).
  - **멱등성**: 동일 행 재저장 시 `stock_fundamentals_history 1419→1419`, `restatement_version 1→1`.
- **내부자 공시(`major_shareholders_exec` / `elestock.json`)**: **`6,176`건** 저장(`data/cache/dart_pit/krx_insider_filings.parquet`, `31`종목). **중요 발견**: OpenDART API가 최근 ~2년(`2024-12-30 ~ 2026-12-22`)만 반환함.
- **참고**: `filing_sentiment_cache`는 **`0`행**(컨퍼런스콜·공시 NLP 감성 데이터 부재).

### 2.2 격리 전략 OOS 평가 ([eval_krx_dart_strategies_oos.py](file:///c:/Users/kyung/project/stock/scripts/eval_krx_dart_strategies_oos.py), [priority2_krx_dart_strategy_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/priority2_krx_dart_strategy_ab.json))
- 조건: `2017-01 ~ 2026-08`, 비겹침 `21d`, Top-10 롱온리, KRX 매도 `28 bps`(STT `18 bps`+수수료·스프레드 `10 bps`) / 매수 `12 bps`, `1.5×` 비용 스트레스, **프록시 폴백 비활성**.
- 벤치마크: `KRX_EW_UNIV` `112`기간 **`25.95% / SR 1.08 / MDD -20.67%`** (생존·대형 승자 편향 주의).

| 전략 | 기간(월) | 평균 커버 | Rank IC | Top-Bot (21d) | `1.5×` CAGR | `1.5×` SR | `MOM` 상관 | `p>EW` | `p>MOM` | 판정 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `mom_12_1_sc` (기준선) | 112 | 34.9 | `+0.0415` | `+2.03%` | 43.55% | 1.27 | `1.000` | 0.881 | — | 기준선 |
| `sue_sur_decay` | 107 | 30.0 | `+0.0045` | `-0.24%` | 20.01% | 0.76 | `0.292` | 0.034 | **0.003** | **격리 유지** (열위) |
| `fcf_velocity` | 107 | 29.0 | `+0.0088` | `-0.07%` | 26.76% | 0.96 | `0.034` | 0.350 | 0.111 | **격리 유지** (유의성 없음) |
| `fcf_yield_lvl` (대조) | 109 | 30.3 | `+0.0224` | `-0.62%` | 22.24% | 0.95 | `0.023` | 0.272 | 0.104 | 참고 대조군 |
| `insider_buying`* | **17** | 5.3 | `+0.0633` | `+2.14%` | 90.09%* | 1.81* | `-0.072` | 표본부족 | 표본부족 | **격리 유지** (표본부족·유망후보) |
| `mom_plus_sue` | 112 | 34.9 | `+0.0387` | `+1.72%` | 38.19% | 1.16 | `0.958` | 0.710 | **0.048** | 비채택 (`MOM` 훼손) |
| `mom_plus_fcf_v` | 112 | 34.9 | `+0.0371` | `+1.91%` | 41.85% | 1.25 | `0.940` | 0.887 | 0.409 | 비채택 |
| `earnings_tone_drift` | 0 | 0.0 | — | — | — | — | — | — | — | **차단** (`filing_sentiment_cache=0`) |

\* **`insider_buying` 주의**: API 제공 구간(`2024-12-30 ~ 2026-12-22`) 한정 `17`개월 강세장 표본입니다. 동일 구간(`2025-01-31 ~ 2026-08-20`, `18`개월) `KRX_EW_UNIV`도 **CAGR `55.12%` (누적 `+93.19%`)**였으며 `n<20`이라 부트스트랩 유의성 판정 불가(`{}`). 직교성(`corrM=-0.072`)과 신호 강도는 유망하므로 **일일 공시 장기 누적 + `src/core/insider_buying.py`의 숫자 증감(`sp_stock_lmp_irds_cnt`) 파싱 리팩터링 + 전 종목(`2,000+`) 재검증** 후에만 해제를 검토합니다.

**발견된 코드 갭(격리 유지 사유)**:
- `src/core/sue_sur_decay.py`: `stock_fundamentals`의 `revenue`/`net_income`을 직접 읽지 않고 `historical_eps`/`roe`/`earnings_growth` 또는 주가 모멘텀 폴백을 사용.
- `src/data_layer/dart_fundamental_fetcher.py`: `finstate()` 사용으로 CF(`operating_cash_flow`/`capex`)가 `NaN` (`finstate_all()` 비누적화 전환 필요).
- `src/core/insider_buying.py`: 한글 `report_nm`(`장내매수` 등) 문자열 파싱에 의존해 OpenDART `elestock.json` 숫자 증감(`sp_stock_lmp_irds_cnt`) 미지원.

---

## 3순위: Ranker 풀 파이프라인 A/B 및 Barbell·드리프트 트림

### 3.0 추가 버그 수정: `LGBMRanker` 그룹 가중치 길이 오류
- [prediction_model.py](file:///c:/Users/kyung/project/stock/src/ai/prediction_model.py#L2419), [prediction_model.py](file:///c:/Users/kyung/project/stock/src/ai/prediction_model.py#L2563)에서 `LGBMRanker.fit(..., sample_weight=tr_group_weights/all_group_weights)`가 그룹 길이 배열을 전달해 LightGBM `Fatal: Length of weights differs from the length of #data`로 폴드마다 회귀 폴백·최종 무가중 폴백되던 버그를 행 길이(`tr_row_gw`/`all_row_gw`)로 수정했습니다.
- 회귀 테스트(`test_ranker_walkforward_fold_path_uses_row_length_group_weights`)를 [test_boost_exit_and_ranking_20261228.py](file:///c:/Users/kyung/project/stock/tests/test_boost_exit_and_ranking_20261228.py#L160-L210)에 추가해 통과를 확인했습니다.

### 3A. Ranker 풀 파이프라인 A/B ([run_ranker_and_barbell_followup.py](file:///c:/Users/kyung/project/stock/scripts/run_ranker_and_barbell_followup.py), [priority3a_ranker_pipeline_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/priority3a_ranker_pipeline_ab.json))
- 조건: `2006-01 ~ 2026-08` (10개 확장 워크포워드 폴드, 엄격한 `fwd_end_date < test_start` 퍼지, 공유 US+KR 그리드 FX-KRW, `1,006` OOS 날짜, **폴백 `xgb:0, lgb:0, cat:0`**).
- **시그널 지표 (단독 Top-Decile Spread / Rank IC)**:
  - `REG_DEFAULT_CSZ`: IC `+0.0183` | DecSprd `+0.587%` | NDCG `0.4846` | Hit15% `9.16%` | Top10 1.5× `23.54%`
  - `RANK_PR2_PROD_CSZ`: IC `+0.0321` | DecSprd `+0.704%` | NDCG `0.4888` | Hit15% `9.88%` | Top10 1.5× `23.87%`
  - `XGB_PAIRWISE_ONLY`: IC `+0.0324` | DecSprd **`+0.921%`** | NDCG `0.4870` | Hit15% `9.55%` | Top10 1.5× **`24.62%`**
  - `LGB_LAMBDA_ROWGW_ONLY`: IC `+0.0203` | DecSprd `+0.633%` | NDCG `0.4791` | Hit15% `8.90%` | Top10 1.5× `19.25%`
  - `CAT_YETIRANK_ONLY`: IC **`+0.0346`** | DecSprd `+0.699%` | NDCG **`0.4941`** | Hit15% **`10.27%`** | Top10 1.5× `23.80%`

- **실제 엔진 투입 (`SMA200` + 히스테리시스 + `-25%` 트레일링 / `-8.5%` SL, `rebalance_freq_days=10`, T-1 백분위 `[0.05, 0.95]`)**:

| 설정 | 변형 | `1.0×` CAGR | `1.5×` CAGR | `1.5×` SR | MDD | 회전율 | MaxW | `p>REG` (1.5×) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `W10_K26_V35` | `ENGINE_BASE_ALPHA` | **16.95%** | **16.45%** | **0.95** | **-19.46%** | **13.50** | 15.0% | 0.722 |
| `W10_K26_V35` | `REG_DEFAULT_CSZ` | 13.96% | 13.27% | 0.87 | -20.92% | 20.26 | 12.6% | — |
| `W10_K26_V35` | `RANK_PR2_PROD_CSZ` | 12.79% | 12.18% | 0.77 | -24.90% | 18.48 | 12.2% | 0.121 |
| `W10_K26_V35` | `XGB_PAIRWISE_ONLY` | 13.66% | 12.97% | 0.86 | -21.80% | 20.62 | 12.0% | 0.470 |
| `W10_K26_V35` | `LGB_LAMBDA_ROWGW_ONLY` | 12.21% | 11.57% | 0.75 | -25.13% | 19.62 | 12.1% | 0.071 |
| `W10_K26_V35` | **`CAT_YETIRANK_ONLY`** | 15.32% | 14.71% | 0.92 | -21.28% | 17.63 | 11.7% | 0.719 |
| `W10_K26_V35` | `HYBRID_REG_XGB_CAT` | 14.67% | 14.02% | 0.91 | -21.49% | 19.03 | 12.6% | 0.753 |
| `W12_K10_V35` | `ENGINE_BASE_ALPHA` | **17.78%** | **17.25%** | **0.92** | **-23.56%** | **13.52** | 19.1% | 0.829 |
| `W12_K10_V35` | `REG_DEFAULT_CSZ` | 13.13% | 12.42% | 0.75 | -25.50% | 20.93 | 17.9% | — |
| `W12_K10_V35` | `RANK_PR2_PROD_CSZ` | 12.31% | 11.69% | 0.69 | -35.08% | 18.92 | 15.1% | 0.295 |
| `W12_K10_V35` | **`CAT_YETIRANK_ONLY`** | 16.03% | 15.41% | 0.89 | -24.17% | 17.81 | 14.9% | 0.890 |
| `W12_K10_V35` | `HYBRID_REG_XGB_CAT` | 15.20% | 14.53% | 0.87 | -28.06% | 19.45 | 15.1% | 0.921 |

- **결론**: ① 기존 `ENGINE_BASE_ALPHA` 44-팩터 직교화 점수를 단독 ML 점수로 대체해서는 안 됨(회전율 급증 `13.5 → 17.6~22.1`), ② `use_ranking_objective=False` 기본값 유지가 타당, ③ 랭커 연구 시 **`LGBMRanker(lambdarank)`가 3종 앙상블 성능을 끌어내리므로 `CatBoostRanker(YetiRank)` 중심 또는 `HYBRID_REG_XGB_CAT` 구성을 우선** 검토.

### 3B. Barbell 비중 스윕 및 단일종목 드리프트 트림 ([priority3b_barbell_and_drift_trim.json](file:///c:/Users/kyung/project/stock/benchmarks/priority3b_barbell_and_drift_trim.json))
- **정합성**: `drift_trim(NO_TRIM)` vs 기존 기준 루프 **`max_abs_diff = 0.000e+00`**! (`KOSPI_000660.parquet`의 음수 종가 `778`행 정제 후 실행하여 Exp 2 대비 소폭 차이 발생: `W10_K26_V35` `19.62%→19.88%`, `W12_K10_V35` `19.18%→18.01%`.)

#### Barbell 비중 스윕 (`Core = KRW_TR_DYNLEV` + `SAT_W10_K26_V35_ENG`, 합집합 캘린더 `6,913`일)
| Core/Sat | CAGR | HC `-2%p` | HC `-4%p` | Vol | Sharpe | MDD | ≥15% 해 | `p(HC4>Core)` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `100/0` (Core) | 11.92% | 11.92% | 11.92% | 14.73% | 0.70 | -19.47% | 12/27 | — |
| `85/15` | 13.24% | 12.90% | 12.56% | 13.87% | 0.82 | -16.57% | 13/27 | 0.997 |
| `80/20` | 13.67% | 13.21% | 12.76% | 13.65% | 0.86 | -15.60% | 13/27 | 0.995 |
| `75/25` | 14.09% | 13.52% | 12.95% | 13.46% | 0.90 | -15.13% | 13/27 | 0.994 |
| `70/30` | 14.51% | 13.82% | 13.14% | 13.31% | 0.93 | -14.79% | 14/27 | 0.992 |
| **`60/40`** | 15.32% | 14.40% | 13.49% | 13.10% | 1.00 | **-14.09%** | 13/27 | 0.988 |
| **`50/50`** | 16.12% | 14.96% | 13.82% | **13.05%** | 1.06 | -14.38% | 14/27 | 0.982 |
| `0/100` (Sat) | 19.76% | 17.41% | 15.09% | 14.83% | 1.16 | -18.91% | 17/27 | 0.836 |

- 위기 상관관계(전 구간 동일 페어): `full 0.547`, `2008 0.149`, `2020 Q1 0.395`, `2022 0.538`. (`-4%p` 헤어컷은 가정 기반 스트레스이며 미국 상폐 15종목 누락을 완전 해소하지 않음.)

#### 단일종목 드리프트 트림 규칙 (T 종가 감지 → T+1 종가 체결, Gatheral 3/2·KRX STT 반영)
| 위성 | 규칙 | `1.0×` CAGR | `1.5×` CAGR | `1.5×` SR | MaxW | p99W | `>cap` 일수 | 트림 횟수 (+비용) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `W10_K26_V35` | `NO_TRIM` | 19.88% | 19.40% | 1.13 | 16.01% | 11.03% | 437 | 0 (+0.0 bps) |
| `W10_K26_V35` | `WEEKLY_1_15X_TO_1_00X` | 19.89% | 19.41% | 1.13 | 16.01% | 10.96% | 427 | 2 (+0.7 bps) |
| `W10_K26_V35` | **`DAILY_1_20X_TO_1_00X`** | **19.88%** | **19.40%** | **1.13** | **13.37%** | **10.93%** | 434 | **3 (+2.2 bps)** |
| `W10_K26_V35` | **`DAILY_1_30X_TO_1_10X`** | **19.88%** | **19.40%** | **1.13** | **13.37%** | 11.03% | 437 | **1 (+1.0 bps)** |
| `W10_K26_V35` | `DAILY_1_00X_HARD_CAP` | 19.53% | 19.05% | 1.12 | 11.67% | 10.26% | 220 | 133 (+12.9 bps) |
| `W12_K10_V35` | `NO_TRIM` | 18.01% | 17.50% | 0.96 | 19.15% | 13.37% | 622 | 0 (+0.0 bps) |
| `W12_K10_V35` | **`DAILY_1_20X_TO_1_00X`** | **17.99%** | **17.48%** | **0.96** | **16.06%** | **13.15%** | 621 | **3 (+2.6 bps)** |
| `W12_K10_V35` | **`DAILY_1_30X_TO_1_10X`** | **18.00%** | **17.49%** | **0.96** | **16.06%** | 13.32% | 623 | **1 (+1.2 bps)** |
| `W12_K10_V35` | `DAILY_1_00X_HARD_CAP` | 17.97% | 17.47% | 0.96 | 13.92% | 12.39% | 321 | 192 (+16.0 bps) |

- **결론**: `WEEKLY_*`는 주중 급등을 놓쳐 `MaxW`를 제어하지 못했고, `DAILY_1_00X_HARD_CAP`은 `133~192`회 과매매로 `W10`에서 `-0.35%p/yr` 손실을 유발했습니다. **`DAILY_1_20X_TO_1_00X` 또는 `DAILY_1_30X_TO_1_10X`**가 수익·샤프 손실 사실상 `0`(`+1.0~2.6 bps`, 26.5년간 `1~3`회)으로 `MaxW`를 `2.6~3.1%p` 절감하는 최적 균형점입니다.

---

## 검증 및 보안 점검

- **Ruff**: 수정·신규 Python 파일 6개 전체 `All checks passed!` (`src/ai/prediction_model.py`는 기존 미수정 L1459 `F841 is_krx`만 유지).
- **Pytest** (`37`건): `36 passed, 1 failed`
  - `test_phase0_fixes_20261226.py`: `9/9 PASS`
  - `test_phase1_fixes_20261226.py`: `10/10 PASS`
  - `test_architecture_boundaries.py`: `5/5 PASS`
  - `test_boost_exit_and_ranking_20261228.py`: `5/5 PASS` (신규 `LGBMRanker` 워크포워드 폴드 회귀 테스트 포함)
  - `test_multi_asset_ssot_and_quilt.py`: `7/8 PASS` (`test_shadow_allocation_stage_blocks_live_and_isolates_db` 1건 실패는 로컬 `historical_30yr` 캐시의 `synthetic_rows=24003`에 따른 기존 fail-closed 동작)
- **보안**: `.env` 및 `DART_API_KEY` 미노출·미커밋 확인. 이전 채팅에 키가 노출된 바 있으므로 OpenDART 포털에서 추후 키 로테이션을 권장합니다.
