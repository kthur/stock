# 우선순위 1~6 구현 및 실측 검증 종합 보고서 (`SHADOW_ONLY`)

> **작성일**: 2026-12-28 (KST)  
> **거버넌스 상태**: `SHADOW_ONLY` / **`live_promotion=BLOCKED`** / `ENABLE_PROXY_STRATEGIES=false` / `use_ranking_objective=False`  
> **원칙**: 프로덕션 기본값 및 동결 벤치마크(`benchmarks/30year*`, `data/cache/nextgen_exp1_oos.parquet`)를 변경하지 않고, 모든 신규 모듈은 opt-in으로 추가하여 `1.5×` 비용 스트레스·블록 부트스트랩(`2,000`회, block `21`)·엄격 인과성 검증을 거쳤습니다.  
> **생존편향·외부 블로커 고지**: 개별주 캐시는 미국 상장폐지 **15종목** 누락(`paid_delisted_ohlcv_vendor=false`) 상태이며, 실계좌 `KIS` 자격증명과 60영업일 포워드 섀도우(`G5`)가 미완료입니다.

---

## 총괄 요약 매트릭스 (P1 → P6)

| 우선순위 | 핵심 구현 모듈 | 실험 산출 JSON | 핵심 실측 결과 (`1.5×` 비용 스트레스) | 판정 |
|---|---|---|---|---|
| **P1** | [nextgen_shadow_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/nextgen_shadow_stage.py), [run_nextgen_shadow_logger.py](file:///c:/Users/kyung/project/stock/scripts/run_nextgen_shadow_logger.py) | [p1_base20_ranker_horizon_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/p1_base20_ranker_horizon_ab.json) | `blended_preview_count: 0` 원인 수정(`engine_scores` 로더 + `shadow_nextgen_blended_preview` 테이블 추가). 로컬 `ensemble_predictions=0`행이라 `eng=UNAVAILABLE (none)` 정직 표기.<br>`base20` 랭커/호라이즌: `z_cat20_xgb20_ema05`가 최고 `IC(+0.0367)`이나 실포트폴리오 샤프·MDD는 `ENG65_CAT20_EMA05`(`18.80%/SR 1.09/-21.60%`)가 우위(`p>CAT20=0.065~0.434`). | **로더 수정 채택**<br>**기존 `ENG65_CAT20_EMA05` 유지** (교체 기각) |
| **P2** | [cost_aware_optimizer.py](file:///c:/Users/kyung/project/stock/src/risk/cost_aware_optimizer.py) | [p2_cost_aware_and_futures_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/p2_cost_aware_and_futures_ab.json), [p2_futures_conservative_check.json](file:///c:/Users/kyung/project/stock/benchmarks/p2_futures_conservative_check.json) | **Core 선물-레포**: 낙관 조건(`15bp/roll 0bp`)에서 전 스위트 `p=0.979~1.000`, **보수 조건(`25bp/roll 15bp/yr`)**에서 `KRW_1_45X` 총 드래그 `-1,057 bps`(`12.83%→12.92%/SR 0.74`, `p=0.914`), `KRW_TR_DYNLEV` `13.80%→13.90%/SR 0.80`(`p=0.960`), `USD_1X` `10.61%→10.62%`(`p=0.728`). 공식 `G2` `since_2007`는 전부 미통과(`BLOCKED`).<br>**위성 `No-Trade Zone`**: **`NTZ_H10_D01`**이 **`1.5×` `19.02%/SR 1.12/-21.50%`**로 샤프·MDD 유지하며 **회전율 `12.52×→6.18×` (`-50.6%`), 마찰 `-772.9 bps` (`-48%`)** 절감(`p=0.550`). | **옵트인 채택** (`NTZ_H10_D01`·차량 라우터 유망) |
| **P3** | [asset_location_tax_optimizer.py](file:///c:/Users/kyung/project/stock/src/risk/asset_location_tax_optimizer.py) | [p3_tax_aware_asset_location_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/p3_tax_aware_asset_location_ab.json) | 드리프트 제거 + **법정 한도(ISA 평생 `1억`/연 `2,000만`, IRP 10년×`900만=9,000만`)** 반영(`BB_60_40`, 27년):<br>• **1억원**: 일반 `13.25%` → 래퍼 **`14.80%` (`+1.55%p/yr`)** → `+CD91` **`15.05%` (`+1.80%p/yr`)** (드리프트 참조 `15.91%`)<br>• **3억원**: `13.15%` → **`14.17%` (`+1.02%p/yr`)**<br>• **10억원**: `13.11%` → 래퍼 `13.14%` (`+0.03%p/yr`) → `+CD91` **`13.36%` (`+0.25%p/yr`)** | **옵트인 채택** (자산 규모별 전략 차등 입증) |
| **P4** | [carry_and_factor_sleeve.py](file:///c:/Users/kyung/project/stock/src/risk/carry_and_factor_sleeve.py) | [p4_carry_factors_fx_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/p4_carry_factors_fx_ab.json) | • **4A 커브 캐리**: `CARRY` `4.64%/Vol 3.39%/SR 0.76/MDD -7.24%`, `TSMOM70+C30` `7.47%/SR 0.87/MDD -11.22%` (`CORE80+20` 증분 `p=0.120` 비유의). 원자재 롤일드는 선물 커브 부재로 `UNAVAILABLE_NO_CURVE_DATA` 정직 반환.<br>• **4B 스타일 팩터 ETF (`QUAL/VLUE/MTUM/USMV`, `2013-07~2026-08`)**: `CORE_USD 8.43%/SR 0.68` → **`CORE80+FAC20 9.26%/SR 0.77`** (`+0.83%p/yr`, `p=0.894`).<br>• **4C 동적 환헤지(`Carry + 5Y Z + VIX 위기 해제`, `usd_exposure_frac=0.70` 가정)**: `KRW_1_45X` `12.83%/0.72 → 13.51%/0.79` (`09–12: -7.5%→+14.5%`, `22: +4.7%`, `p=0.833`), `KRW_TR_DYNLEV` `13.80%/0.79 → 14.48%/0.86` (`09–12: -3.4%→+19.6%`, `p=0.845`). | **옵트인 `SHADOW_ONLY` 후보** (95% 유의 미달로 기본값 미변경) |
| **P5** | [sec_form4_fetcher.py](file:///c:/Users/kyung/project/stock/src/data_layer/sec_form4_fetcher.py), [filing_nlp_pipeline.py](file:///c:/Users/kyung/project/stock/src/data_layer/filing_nlp_pipeline.py), [collect_sec_form4_daily.py](file:///c:/Users/kyung/project/stock/scripts/collect_sec_form4_daily.py), [collect_filing_sentiment_daily.py](file:///c:/Users/kyung/project/stock/scripts/collect_filing_sentiment_daily.py) | [p5_sec_form4_report.json](file:///c:/Users/kyung/project/stock/benchmarks/p5_sec_form4_report.json), [p5_filing_sentiment_report.json](file:///c:/Users/kyung/project/stock/benchmarks/p5_filing_sentiment_report.json) | • **SEC Form 4**: 미국 10종목 `10/10`, 장내 `P/S` 실거래 **`105`건** 수집(`us_insider_filings.parquet`, 오류 `0`).<br>• **공시 NLP(`filing_sentiment_cache`)**: `0`행 → **`8,183`행** 적재(SEC `8/8` `120`건 + OpenDART `8/8` `8,063`건, 오류 `0`). 모멘텀 폴백 없음. | **수집 인프라 완료** (전략 `weight=0.0` 유지) |
| **P6** | [vendor_pit_adapter.py](file:///c:/Users/kyung/project/stock/src/data_layer/vendor_pit_adapter.py), [implementation_shortfall_tracker.py](file:///c:/Users/kyung/project/stock/src/execution/implementation_shortfall_tracker.py), [run_p6_breadth_and_tr_audit.py](file:///c:/Users/kyung/project/stock/scripts/run_p6_breadth_and_tr_audit.py) | [p6_breadth_and_tr_audit.json](file:///c:/Users/kyung/project/stock/benchmarks/p6_breadth_and_tr_audit.json) | • **TR 배당 격차 감사**: `15`쌍 중앙값 **`+1.37 pp/yr`**.<br>• **글로벌 대형주 `43/43` 수집 (`0` 스킵)**: 단순 글로벌 풀링 시 `Rank IC` **`+0.0323 → +0.0163`** (Top-Bot `+0.055% → -0.351%`) 희석.<br>• **IS 트래커**: Perold 4분해 SQLite + 베이지안 수축(`NO_LIVE_FILLS_PRIOR_1_0`).<br>• **G3 유료 벤더 드롭인 어댑터**: fail-closed 스키마/SHA-256 매니페스트 검증. | **인프라 완료**<br>**단순 글로벌 풀링 기각** (격리 보관) |

---

## 주요 설계·발견 사항

1. **P1 (`ENG65_CAT20_EMA05` 유지 근거)**: `CatBoostRanker(base20, 20d)`에 `XGBRanker(rank:pairwise)`를 50/50 섞으면 `Rank IC`가 `+0.0358 → +0.0367`로 소폭 오르지만, 상위 데실 전환 시 회전율(`12.72×`)과 MDD(`-22.72%`)가 나빠져 실포트폴리오 샤프(`1.07 vs 1.09`)는 개선되지 않았습니다. `60d` 타깃 역시 IC/샤프 모두 하락했습니다.
2. **P2 (과대 추정 차단 기록)**: `historical_30yr_backtester.py`의 실제 인자명은 `futures_borrow_spread_bps`(기본 `15.0 bp`, 롤 `0.0 bp`)이며 초기 `FUT_REPO_25` 실행은 키워드 불일치(`futures_repo_spread_bps`)로 낙관 조건이 적용됐습니다. 보수 조건(`25bp repo + 15bp/yr roll`) 재검증 결과 `USD_1X`는 롤 비용으로 상쇄(`p=0.728`), 레버리지 `KRW` 북은 여전히 총 드래그를 크게 줄여(`-1,057 bps` on `KRW_1_45X`, `p=0.914~0.960`) 유망했으나 양측 95% 기준·공식 `G2 since_2007`는 미통과했습니다.
3. **P3 (자산 규모별 전략 시사점)**: 1억~3억원 계좌는 법정 절세 한도(`ISA 1억`, `IRP 9,000만`)가 자산의 대부분/과반을 감싸 **연 `+1.0~1.8%p`**의 확실한 세후 알파가 발생합니다. 반면 10억원 이상 계좌에서는 절세 한도가 `19%`에 불과하므로, **`NTZ_H10_D01`(회전율 절반 감축)**과 저비용 차량 라우팅으로 실현이익·마찰을 직접 줄이는 것이 훨씬 중요합니다.
4. **P4 (4C 동적 환헤지 주의점)**: `usd_exposure_frac=0.70` 고정 가정 기반 오버레이 시뮬레이션입니다. 향후 `historical_30yr_backtester.py` 내부 실제 일별 USD 노출 비중에 연결해 재검증하는 것이 다음 과제입니다.
5. **P6 (글로벌 브레드스 희석 원인)**: JP/TW/EU/US 대형주 `43`종목의 **현지통화 명목 수익률**을 한 모델에 그대로 합치면서 국가별 환율·금리 레짐이 혼재해 IC가 절반으로 줄었습니다(`+0.0323 → +0.0163`). 추후 국가/통화별 분리 정규화(within-market z-score) 또는 `FX-KRW` 공통통화 환산 후 재시험해야 합니다.

---

## 후속 실행 완료 (1·2·3 순차구현, 2026-12-28)

### 1. 병행 섀도우 북 추가 (`bb_60_0_40_ema05_ntz_dynfx_shadow`) 및 실제 일별 USD 노출 환헤지 검증
- **반영 코드**: [nextgen_shadow_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/nextgen_shadow_stage.py) (3번째 병행 섀도우 북, 기존 `nextgen_shadow.db` 무손실 `ALTER TABLE` 마이그레이션, `2026-08-28` 기준 `fx_hedge_ratio_target=0.364374` 기록 확인).
- **실측 결과** ([item1_dynamic_fx_real_exposure_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/item1_dynamic_fx_real_exposure_ab.json), `1.5×` 비용 스트레스):
  - 실제 일별 USD 노출: `mean=0.6143` (고정 `0.70` 가정 해소).
  - `CORE_UNHEDGED_15X`: `13.80% / Vol 15.20% / SR 0.79 / MDD -20.75%` (`09–12: -3.0%`, `08: +19.2%`, `22: +3.3%`).
  - `CORE_DYNFX_ACTUAL_USD_15X`: `13.53% / Vol 14.38% / SR 0.82 / MDD -19.85%` (`09–12: +14.3%`, `08: +10.0%`, `22: +0.9%`, `p=0.607`). *참고: `rebalance_records`에 기존 `fx_hedge_ratio` 필드가 존재하므로 향후 이중 헤지 중복 여부 정밀 점검 권장.*
  - `BB_60_0_40_EMA05_NTZ10`: `15.80% / SR 1.02 / MDD -14.25%` (`SatTurn 6.18×`, `Fric 843.0 bps`, `p=0.537`).
  - `BB_60_0_40_EMA05_NTZ10_DYNFX`: **`15.96% / SR 1.01 / MDD -13.74%`** (`SatTurn 6.18×`, `Fric 843.0 bps`, `p=0.470`).

### 2. P6 글로벌 대형주 `43`종목 `FX-KRW`·시장 내 Z-score 분리 정규화 재검증
- **실측 결과** ([item2_global_largecap_normalized_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/item2_global_largecap_normalized_ab.json), `8/8` 실환율 `CHF/DKK/EUR/GBP/JPY/KRW/TWD/USD` 수집):
  - `A_BASE_89_LOCAL`: `IC +0.0332 / ICIR +0.1971 / Spread +0.187%`
  - **`B_BASE_89_KRW_FX`**: **`IC +0.0404 / ICIR +0.2444 / Spread +0.592%`** (공통 `KRW` 환산 효과 확인)
  - `C_GLOBAL_133_LOCAL_POOL`: `IC +0.0222` (`JP -0.0469`, `EU -0.0163`, `TW -0.0058`, `KRX +0.0361`, `US +0.0113`)
  - `D_GLOBAL_133_KRW_FX_POOL`: `IC +0.0265` (`JP -0.0310`, `EU -0.0166`, `TW -0.0011`, `KRX +0.0181`, `US +0.0169`)
  - `E_GLOBAL_133_WITHIN_MKT_Z`: `IC +0.0060` (`JP -0.0232`, `EU -0.0070`, `TW +0.0093`, `KRX +0.0153`, `US +0.0076`)
  - `F_GLOBAL_133_KRW_FX_WITHIN_MKT_Z`: `IC +0.0120` (`JP -0.0228`, `EU +0.0091`, `TW +0.0079`, `KRX +0.0237`, `US +0.0163`)
- **판정**: **일본(`JP`)이 전 4개 글로벌 구성에서 강한 음의 Rank IC(`-0.0228 ~ -0.0469`)**를 기록하며 `US+KRX` 모멘텀 랭킹을 오염시킴. **단일 풀 확장 기각**(`B_BASE_89_KRW_FX` 유지; 해외 시장은 지역별 독립 모델로만 추후 연구).

### 3. `daily_pipeline.yml` P5 일일 증분 적재 연결
- **반영 파일**: [.github/workflows/daily_pipeline.yml](file:///c:/Users/kyung/project/stock/.github/workflows/daily_pipeline.yml) (`YAML OK`, `jobs: 4`), [collect_filing_sentiment_daily.py](file:///c:/Users/kyung/project/stock/scripts/collect_filing_sentiment_daily.py) (`--db-path` 옵션 추가).
- `SEC Form 4`(`data/cache/sec_pit/`)와 **격리 DB(`data/cache/filing_pit/filing_sentiment_cache.db`)** 공시 NLP를 상위 매트릭스의 `market_indicators.db` 캐시와 충돌 없이 90일 보존 아티팩트·캐시·`continue-on-error: true`로 연결했습니다(`ENABLE_PROXY_STRATEGIES=false`, 전략 `weight=0.0` 유지).

---

## 안전 항목 실행 완료 (`A`, `C`, `F`, `G-①`, 2026-12-28)

### A. 이중 환헤지 제거 순수 환헤지 단독 검증 ([safe_a_pure_fx_hedge_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/safe_a_pure_fx_hedge_ab.json), `1.5×`)
- `enable_dynamic_fx_hedge=False` 시 `max_internal_h=0.0000` 검증 완료.
- `KRW_TR_DYNLEV_DYNFIN200` (`mean_actual_usd=0.6146`): `PURE_UNHEDGED 13.70%/0.77` | **`INTERNAL_ENGINE_HEDGE(평균 6.31%) 13.80%/0.79`**(`p>unh=0.857`) | `PURE_PLUS_CARRY_PPP_VIX(평균 48.26%) 13.46%/Vol 14.65%/SR 0.80/MDD -19.85%`(`09–12: -1.6%→+16.0%`, `17: +9.0%→+16.5%`, `p>int=0.525`).
- `KRW_1_45X_CD91` (`mean_actual_usd=0.6583`): `PURE_UNHEDGED 12.71%/0.70` | **`INTERNAL_ENGINE_HEDGE 12.83%/0.72`**(`p>unh=0.845`) | `PURE_PLUS_CARRY_PPP_VIX 12.38%/0.71/MDD -20.37%`(`09–12: -7.2%→+9.3%`, `p>int=0.465`).
- **결론**: P4 `+0.68%p`는 고정 `0.70` 노출·중복 헤지 영향이었음 확인. 기본값은 기존 `INTERNAL_ENGINE_HEDGE` 유지.

### C. `TRI_50_15_35 NTZ` & `SLSQP` 비용·세금 최적화기 A/B + 엄격 상한/LOSO/세후 정밀 감사
- 산출물: [safe_c_tri_ntz_and_slsqp_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/safe_c_tri_ntz_and_slsqp_ab.json), [slsqp_tax22_loso_and_aftertax.json](file:///c:/Users/kyung/project/stock/benchmarks/slsqp_tax22_loso_and_aftertax.json) (`1.5×`, `SLSQP` 수렴률 `100.0%`).
- **세율 민감도 & 엄격 상한 (`FULL_89`)**: `tax_rate` `0%→5%→10%→15%→22%` 단조 상승(`19.02% → 19.63% → 20.58% → 21.39% → 22.49%`, `Turn 6.57× → 4.15×`).
  - `SAT_BASE`: `19.35% / SR 1.12 / MDD -21.60%` | `Turn 12.52× / Fric 1,615.9 bps` (`06–15: 13.4%/0.76`, `16–26: 25.2%/1.47`)
  - **`SLSQP_TAX22_HARD12` (`MaxW 12.0%` 엄격)**: **`22.44% / SR 1.17 / MDD -21.97%`** | `Turn 4.15× / Fric 642.7 bps` (`p=0.772`)
  - **`SLSQP_TAX22_HARD10` (`MaxW 10.0%` 엄격)**: **`22.58% / SR 1.18 / MDD -21.56%`** | **`Turn 4.13× / Fric 638.4 bps`** (`06–15: 16.5%/0.87`, `16–26: 28.6%/1.46`, `p=0.826`)
- **LOSO (`6/6` 전 시나리오 우위 유지)**:
  - `DROP_009150`: `BASE 18.79%/1.09` → **`HARD12 22.36%/1.16` (`+3.57%p`, `p=0.894`)**
  - `DROP_ALNY`: `BASE 19.40%/1.12` → **`HARD12 21.48%/1.13` (`+2.08%p`, `p=0.573`)**
  - `DROP_086520`: `BASE 18.21%/1.05` → **`HARD12 21.78%/1.13` (`+3.57%p`, `p=0.890`)**
  - `DROP_028300`: `BASE 19.51%/1.12` → **`HARD12 21.96%/1.14` (`+2.45%p`, `p=0.630`)**
  - **`DROP_TOP4_WINNERS`**: `BASE 19.19%/1.12` → **`HARD12 22.03%/1.16` (`+2.84%p`, `p=0.739`)**
- **`TRI_50_15_35` 결합**: `FULL_89` `14.62%/1.03 → 15.71%/1.06` (`p=0.877`), `DROP_TOP4` `14.54%/1.02 → 15.52%/1.05` (`p=0.860`).
- **실제 세후 복리 (`1억원`, `20.6`년, `22%`+`250만` 공제+종료 청산세)**:
  - `FULL_89`: `BASE 16.40%(24.25억, Eq65%) / 16.00%(22.59억, TurnMap 0.80)` → **`HARD12 19.11%(39.32억) / 20.17%(47.36억, TurnMap 0.35, 2.10×)`**
  - `DROP_TOP4`: `BASE 16.29%(23.80억) / 15.86%(22.02억)` → **`HARD12 18.73%(36.80억) / 19.78%(44.30억, 2.01×)`**
- **한계 및 판정**: ① 생존 `89`종목(미국 상폐 `15`종목 누락)이 승자 보유 효과를 과대평가할 가능성, ② 양측 95% 유의 기준 미달(`p=0.573~0.894`), ③ `16–26` 샤프는 `1.47 vs 1.46`으로 유사(평균 투자비중 차이 추가 점검 여지). → **`SHADOW_ONLY` 최유력 옵트인 후보로 유지** (기본값 미변경).

### C-통제. `SLSQP_TAX22_HARD10` 평균 투자비중·변동성 통제 검증 & 4번째 섀도우 북 등록 ([slsqp_tax22_exposure_control.json](file:///c:/Users/kyung/project/stock/benchmarks/slsqp_tax22_exposure_control.json))
- `SAT_BASE`: `19.35% / Vol 15.06% / SR 1.12 / MDD -21.88% / AvgGross 76.7%` (`06–15: 13.4%/0.76`, `16–26: 25.2%/1.47`).
- `HARD10_RAW`: `22.58% / Vol 16.80% / SR 1.18 / MDD -21.78% / AvgGross 77.8%` (`p=0.826`).
- **`HARD10_EXPOSURE_MATCHED` (`AvgGross 76.7%` 동일)**: **`22.28% (+2.93%p) / Vol 16.56% / SR 1.18 / MDD -21.46%`**.
- **`HARD10_VOL_MATCHED` (`Vol 15.06%` 동일, `AvgGross 69.8%`)**: **`20.43% (+1.08%p) / SR 1.18 / MDD -19.47% (+2.41%p 개선)`** (`06–15: 15.0%/0.87`, `16–26: 25.7%/1.46`, `p=0.826`).
- **해석**: 원시 `+3.23%p` 중 약 `+2.15%p`는 승자 장기 보유에 따른 변동성 상승(`15.06%→16.80%`) 효과이며, **동일 변동성 통제 하에서도 순수 `+1.08%p` CAGR·`+2.41%p` MDD 개선(투입 비중 `-6.9%p` 절감)**이 남음을 확인했습니다. 4번째 병행 섀도우 북 **`tri_50_15_35_ema05_slsqp_tax22_shadow`**를 [nextgen_shadow_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/nextgen_shadow_stage.py)에 등록 완료(`books=4`, `pytest 20 passed`, `ruff` 통과; `live_promotion=BLOCKED` 유지).

### F & G-①. CI `nextgen_engine_scores.parquet` 연결 & `.gitignore` 강화
- [export_nextgen_engine_scores.py](file:///c:/Users/kyung/project/stock/scripts/export_nextgen_engine_scores.py)를 `deploy-pages` `merged-results` 직후에 연결(`YAML OK`, 매트릭스 경합 없음, 미존재 시 `UNAVAILABLE`).
- [.gitignore](file:///c:/Users/kyung/project/stock/.gitignore)에 `data/cache/`, `data/shadow/`, `*.parquet.bak`, `benchmarks/tmp_*` 명시 가드 추가 완료.

---

## 후속 1~4 순차 실행 결과 (`SHADOW_ONLY`, 2026-12-29)

### 1. `BASE_89_KRW_FX` 20년 OOS 실포트폴리오 검증 ([next1_base89_krw_fx_portfolio_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/next1_base89_krw_fx_portfolio_ab.json))
- `2006–2026` (`1,067`개 OOS 날짜, `91`종목, `fwd_end_date < test_start` 엄격 퍼지, `1.5×` 비용) 결과 `item2`(`2018–2026`)의 IC 급등이 **재현되지 않았습니다**.
  - `A_LOCAL`: `KRW IC +0.0310 (ICIR +0.1937, Spr +0.472%)` | `SAT_BASE 17.03%/SR 0.98/MDD -25.12%` | **`HARD10 21.19%/SR 1.11/MDD -24.52%`** (`TRI_H 15.25%/SR 1.02`)
  - `B_KRW_TGT`: `SAT_BASE 16.96%/0.97` (`p=0.423`), `HARD10 20.73%/1.09` (`p=0.226`) → **기각**
  - `C_KRW_FEAT_TGT`: `SAT_BASE 16.23%/0.93` (`p=0.043`), `HARD10 20.35%/1.07` (`p=0.043`) → **기각**
  - `D_KRW_TGT_WITHIN_Z`: `SAT_BASE 17.14%/0.98` (`p=0.600`), `HARD10 20.71%/1.09` (`p=0.186`) → **기각**
- **부수 검증**: Exp 1 캐시 없이 **완전히 독립 재학습한 11-fold 4개 패널 전원**에서 `SLSQP_TAX22_HARD10`이 `SAT_BASE` 대비 **`+3.57~+4.16%p` CAGR / `+0.11~+0.13` Sharpe 우위**를 재확인했습니다.

### 2. 계좌별 이원화 최적화 (`P3` 법정 래퍼 × `SLSQP_TAX22`, [next2_dual_account_p3_slsqp_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/next2_dual_account_p3_slsqp_ab.json))
- 법정 한도(`ISA 2,000만/년·평생 1억`, `IRP 900만/년·위험자산 70% 상한`, `일반 22%+250만` 공제·이월공제 없음) 반영, **전 15개 조합(`1억/3억/10억` × 5개 스위트) 100% 만장일치 `F_LOC_SAT_FIRST_IRP7030` 1위**(`ISA + IRP 70%`에 `HARD10` 위성을 우선 배치, `CORE`를 과세계좌로 이월; 합산 비중 고정).
  - `BB6040_RAW_TURNMAP`: `1억 13.88%(15.32억)→16.76%(25.91억, +2.88%p)`, `3억 13.75%→16.29%(+2.54%p)`, `10억 13.70%→15.77%(+2.07%p)`
  - `BB6040_VOLMATCH_CONSERVATIVE` (`0.65/0.50`): `1억 14.05%→15.82%(+1.77%p)`, `3억 13.92%→15.34%(+1.42%p)`, `10억 13.87%→14.74%(+0.87%p)`
  - `BB6040_VOLMATCH_HAIRCUT2PP`: `1억 +1.82%p / 3억 +1.51%p / 10억 +1.07%p`
  - `TRI501535_VOLMATCH_TURNMAP`: `1억 12.79%→14.60%(+1.81%p)`, `3억 12.66%→14.16%(+1.50%p)`, `10억 12.61%→13.69%(+1.08%p)`
- **판정**: **구조적 최우선 옵트인 채택 후보**(이론상 `BASE`를 래퍼에 넣는 `E`안보다 `F`안이 항상 우위).

### 3. 30년 Core `SLSQP` 비용 인식 최적화 & 드리프트 바이패스 완화 ([next3_core_slsqp_cost_opt_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/next3_core_slsqp_cost_opt_ab.json))
- `CoreSLSQPCostAwareBacktester` (`1.5×`, `541~550`회 호출 전원 수렴 **`100.0%`**)가 `DAMP_0_80/0_90`, `SUPPRESS_CALM`, `FISTA_L1_1_0`을 일관되게 상회했습니다.
  - `USD_1X`: `BASE 10.61%/0.87/-18.62%/Fric 3,063.8` → **`SLSQP_1_0X 10.97%/0.91/-21.34%/Fric 2,279.0 (-784.8 bps)`** (`G2 p=0.966`, `07:0.885`, `p>base=0.813`)
  - `KRW_1_45X`: `BASE 12.83%/0.72/-21.12%/Fric 5,142.1` → **`SLSQP_1_0X 13.41%/0.74/-22.22%/Fric 4,186.8 (-955.3 bps)`** (`G2 p=0.982`, `07:0.876`, `p>base=0.786`; `2_0X`: `13.36%/0.75/Fric 3,574.7`, `G2 p=0.983`, `p>base=0.820`)
  - `KRW_TR_DYNLEV`: `BASE 13.80%/0.79/-20.75%/Fric 5,129.9` → **`SLSQP_1_0X 13.96%/0.79/-22.21%/Fric 4,091.8 (-1,038.1 bps)`** (`G2 p=0.974`, `07:0.834`, `p>base=0.467`)
- **트레이드오프 및 판정**: MDD `-1.1~-2.7%p` 소폭 확대 및 `since_2007 G2` 미통과로 기본값은 유지하되 **유력 `SHADOW_ONLY` 옵트인 후보**로 등록.

### 4. 유휴현금 스윕 · 주식-채권 상관 레짐 · 팩터 ETF 통합 · `VRP` 필터 ([next4_cash_corr_factor_vrp_ab.json](file:///c:/Users/kyung/project/stock/benchmarks/next4_cash_corr_factor_vrp_ab.json))
- **4A 유휴현금 스윕 (`recon=1.73e-18`)**: **`KRW_CD91`만 3종 모두 확정 개선(`p=1.000`, 변동성 증가 `0`)**: `SAT_BASE 19.35%→19.70%(SR 1.14)`, `HARD10_RAW 22.58%→22.93%(SR 1.19)`, **`HARD10_VOLMATCH(현금 30.2%) 20.42%→20.83%(+0.41%p, SR 1.20, MDD -19.47%→-18.98%)`**. `SHY`/`GOLDTIP`/`CORE`는 샤프 하락(`p=0.067~0.286`), `FACTOR_IV`는 `13.09`년(`2013-07~2026-08`) 구간 차이 및 `MDD -30.6%` 급증(`p=0.149~0.167`)으로 **기각**.
- **4B 주식-채권 상관 레짐 (`30Y`, `1.5×`)**: `BB6040` 채권 전환 규칙(`p=0.098~0.602`, MDD 악화 다수) 및 `CORE+TSMOM15`(`p=0.523`) 모두 후행 상관 시차로 `2022` 충격을 피하지 못해 **기각**.
- **4C 팩터 ETF × `TRI_50_15_35` (`13.09`년, `KRW`, `1.5×`)**: `TRI_50_15_35_HARD10_VM`(`16.99%/Vol 11.83%/SR 1.22/-11.74%`) 대비 `CORE_100`(`p=0.002`)·`CORE80_FAC20`(`p=0.011`) 유의하게 열위. `QUAD_40_15_15_30`(`16.48%/Vol 11.07%/SR 1.25/-11.71%`, `p=0.779`)는 저변동 `SHADOW_ONLY` 다변화 참고 후보.
- **4D `VRP`·`VIX/VIX3M` 필터 (`1.5×`)**: `VRP < 0 (CUT65)`는 **전 3종 유의 악화(`p=0.004~0.030`)**로 **기각**(급락 후 반등 놓침). `VIX/VIX3M > 1.05 (CUT60)`은 `CORE MDD -17.25%→-15.73%`, `SAT_HARD10_VM MDD -19.47%→-17.36%`(`SR` 불변, `p=0.502~0.553`)의 **선택적 MDD 방어 옵션**에 한정.

### 5. 입증된 3종 `SHADOW_ONLY` 파이프라인 반영 (2026-12-29)
- **`F_LOC_SAT_FIRST_IRP7030` 계좌 배분 플래너**: [asset_location_tax_optimizer.py](file:///c:/Users/kyung/project/stock/src/risk/asset_location_tax_optimizer.py)에 `build_dual_account_location_plan()` 추가(`IRP 70%` 위험자산 법정 상한·`KRW_CD91` 스윕 규칙·합산 비중 보존, `year1_100m`/`steady_100m`/`300m`/`1b`를 [nextgen_shadow_latest.json](file:///c:/Users/kyung/project/stock/benchmarks/nextgen_shadow_latest.json)에 출력).
- **5번째 병행 섀도우 북 & `KRW_CD91` 유휴현금 매칭**: [nextgen_shadow_stage.py](file:///c:/Users/kyung/project/stock/src/pipeline/nextgen_shadow_stage.py)에 **`tri_50_15_35_ema05_core_slsqp_tax22_shadow`**(`Core SLSQP_1.0X` + `SAT SLSQP_TAX22_HARD10` + `KRW_CD91` 유휴현금 매칭 + `F_LOC_SAT_FIRST_IRP7030`) 등록 및 `shadow_nextgen_runs` 비파괴 `ALTER TABLE` 마이그레이션 완료(`live_promotion=BLOCKED`·기존 4개 북 및 동결 벤치마크 무변경).




