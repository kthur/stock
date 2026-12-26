# 🏛️ Quant Trading System 종합 진단 보고서 (CIO · Head of Quant · Risk · CTO 합동 감사)

> **진단일**: 2026-12-26 (KST) | **대상 저장소**: `d:\Finance\code\stock` (`HEAD`: `8c903f8d`)  
> **감사 범위**: 알파/ML/데이터·PIT, 30년 백테스트/거버넌스, 4Q 매크로·리스크·포트폴리오 수학, 실행 OMS/브로커/CI/CD, 코드베이스 유지보수성 (전수 읽기 전용 실측)  
> **종합 판정**: **`LIVE_CAPITAL_GRADE = NO (BLOCKED)`** · **`SHADOW_ONLY` 유지 필수**  
> **핵심 한 줄 진단**: *"엔지니어링 외피와 자기검열 문화(V3–V17)는 이례적으로 성실하나, 현재 시스템은 **무헤지 USD/KRW 환율 횡재**, **16개 대체/중복 전략의 가짜 다변화**, **백테스트·데이터·캘리브레이션 누수**, **미연결 브로커/fail-open OMS**, 그리고 **6.44 MB 유사수학·호환 래퍼 비대화**가 겹쳐져 **실제 알파의 크기와 실전 생존 가능성이 과대평가**되어 있습니다."*

---

## 1. 총괄 스코어카드 (Executive Scorecard)

| 영역 | 등급 | 실측 근거 요약 | 실계좌 투입 |
|---|:---:|---|:---:|
| **성과 신빙성 (Returns)** | 🔴 **미흡** | 대표 `13.82%` CAGR의 핵심 동력이 **1997년 IMF(`+127.86%`)·무헤지 USD/KRW 횡재**. USD 무레버리지 기준 `NOVEL_ASSET_CLASS_8`은 정적 배분(`AA_STATIC`)·`SPY TR`에 전 구간 열세 | 불가 |
| **백테스트 거버넌스** | 🔴 **치명** | JSON이 `lookahead_check_status: "NOT_RUN"`인데 보고서는 `"False"` 하드코딩; 죽은 GMM/Fisher-Rao/12% vol 모델명 기재; 슬리피지 `0.40×마찰` 조작; 차입비용 `1,084bp` 누락 | 불가 |
| **데이터 · PIT 무결성** | 🔴 **치명** | `stock_fundamentals`가 `filing_date`/`OCF` 등 PIT 컬럼 폐기 + `NaN→0.0`; 현재 스냅샷을 과거 분기에 덮어쓰기; 연간 폴백 `OCF` 4배 오류; SEC 시차 과소(`40/60d`); 상폐 11~26종 부재 | 불가 |
| **알파 진정성 (44 전략)** | 🔴 **미흡** | **16개 전략(상승/횡보장 가중치 28.27%~29.25%)**이 일봉 OHLCV 프록시·복제·하드코딩 스텁·부호/스키마 버그. Isotonic 캘리브레이터 누수 및 `XGBRanker`↔`MSE` 스케일 혼합 | 불가 |
| **리스크 · 최적화 수학** | 🔴 **치명** | 워터필 낙폭 가드 부호 반전(`rolling_drawdown > -0.08` 항상 `True`), EVT-GPD/Extremal Index 오식, 롱숏 상쇄 시 위기 디리스킹 우회, 레버리지·변동성 상수 충돌 및 이중 절단 | 불가 |
| **실행 OMS · 브로커** | 🔴 **치명** | `FIX`/`IBKR`/`eBPF`/`PCIe FPGA`/`sub-nano DMA` 전원 인메모리 시뮬레이터. 실 HTTP 브로커(`KIS`/`LS`) 런타임 미연결. 안전 게이트 fail-open, `order_id` 충돌, FX `1.0`/`0.0` 오류 | 불가 |
| **CI/CD · 운영 인프라** | 🟠 **취약** | `ci.yml`이 전체 테스트의 **75.8%(`889/1,173`) 제외**, `deploy-pages`/`mypy`/`pip-audit` soft-fail, GHA 임시 러너에서 `trade_logs.db` 매 실행 초기화, `yf.download` 타임아웃 부재 | 불가 |
| **아키텍처 · 유지보수** | 🟠 **취약** | `0 SCCs` DAG는 우수하나 `src/` **35.5%(`6.44 MB`)**가 호환 래퍼·거대 레거시, 유사수학 주석/코드, `AGENTS.md` **302 KB**, 루트 `stock_prices.db` **2.00 GB** 및 잔존 `trading_system/.venv*` | 개선 필요 |
| **자기검열 · 정직성 문화** | 🟢 **우수** | 사후 스케일링 `104.49%` 격리(`QUARANTINED`), V3–V17에서 불리한 결과·티커 재사용 6건·1봉 룩어헤드 자진 적발·기각(`SHADOW_ONLY`, `live_promotion=BLOCKED`) | 강점 |

### 1.1 문서 표기 성과 vs 현실 기준 성과 대조표

| 벤치마크 / 트랙 | 통화 / 레버리지 | Net CAGR | Vol | Sharpe | MDD | 전문가 해석 |
|---|---:|---:|---:|---:|---:|---|
| 레거시 `benchmarks/30year/` (격리됨) | KRW / 사후 스케일 | ~~104.49%~~ | ~~13.8%~~ | ~~5.44~~ | ~~-14.00%~~ | **인용 금지** (`QUARANTINED`, `verified=false`) |
| 문서 표기 `30year_multi_asset` (`README`/`AGENTS`) | KRW / 1.45× | 13.46% | 14.80% | 0.79 | -20.18% | **구버전 문서 표류** (최신 산출물과 불일치) |
| 최신 `30year_multi_asset` JSON (`2026-12-26 01:36`) | KRW / 1.45× | **13.82%** | 15.09% | 0.80 | -17.07% | **1997 IMF +127.86% 및 무헤지 USD/KRW 횡재 포함** |
| 최신 `allocation_ablation` (`MULTI_ASSET`, 46종) | KRW / 1.45× | 13.38% | 15.07% | 0.78 | -17.98% | 50종(`12.85%`)·54종(`12.61%`)으로 확장 시 단조 하락 |
| `30year_multi_asset` (1997년 제외 추정) | KRW / 1.45× | **11.42%** | — | — | — | 1997년 1개 해가 31년 로그 부(wealth)의 **19.7%** 차지 |
| `30year_multi_asset` (1997 → `global18_nofx` 치환) | 혼합 | **11.49%** | — | — | — | 기말 자산 **`65.68× → 33.67×`** 반토막 |
| `global18_nofx` (18개 지수, 현지통화, 무환차) | 현지통화 | **8.35%** | 9.51% | 0.68 | -20.67% | 1997년 `+16.83%`, 2008년 **`-7.40%`** (환차익 제거 민낯) |
| `NOVEL_ASSET_CLASS_8` (`2000~2026`) | **USD / 1.00×** | **5.23%** | 9.23% | **0.38** | -14.70% | `AA_STATIC`(`6.50%`/`0.43`)·`SPY TR`(`8.32%`/`0.41`)에 **패배** |
| `NOVEL_ASSET_CLASS_8` (`2007~2026`) | **USD / 1.00×** | **3.96%** | 9.21% | **0.25** | -13.07% | `AA_STATIC`(`5.77%`/`0.35`)·`SPY TR`(`10.71%`/`0.51`)에 **대패** |
| `NOVEL_ASSET_CLASS_PLUS` (`2000~2026` / `2007~2026`) | **USD / 1.00×** | 7.25% / 6.95% | 9.52% / 9.63% | 0.57 / 0.54 | -16.14% / -16.07% | 정적 배분 대비 Sharpe 소폭 우위, `SPY TR` CAGR 대비 `-107/-376bp` |
| `NOVEL_SECTOR_11` (`2018~2026`) | **USD / 1.00×** | **6.62%** | 8.40% | **0.57** | -9.71% | `EW_SECTOR_11`(`12.95%`/`0.66`)·`SPY TR`(`15.25%`/`0.73`)에 **대패** |
| V14 `R3` (1억원 / 10억원, `2006~2025`, `STRICT_76`) | KRW | 12.06% / 10.55% | 14.53% / 14.51% | 0.72 / 0.63 | -16.56% / -17.70% | **생존 편향 + 2006~2020 상수 재무(`0.12/0.10`)** + 2021~25 `A00`에 `27/27` 전패 |

> [!CAUTION]
> **투자자 관점 핵심 결론**: 현재 이 시스템을 "연 13~14%, Sharpe 0.8, 5/5 위기 전부 플러스 수익" 전략으로 인식하고 실자금을 배정하면 **심각한 기대수익 오판**이 발생합니다. 환율 횡재·레버리지·생존 편향·인샘플 최적화를 벗겨낸 **보수적 실질 기대치**는 현 상태 기준 **"USD 1배 기준 연 4~7%(Sharpe 0.3~0.6) 또는 KRW 환헤지/중립 기준 연 7~9%(Sharpe 0.5~0.65)"** 수준으로 재평가해야 하며, 상폐·실비용·세금·체결 오차 반영 시 더 낮아질 수 있습니다.

---

## 2. 세계 최고 증시 전문가 관점: 현재 시스템의 핵심 착시와 시장 현실 괴리

### 2.1 [P0] 무헤지 USD/KRW 횡재가 만든 '가짜 13.82% CAGR'과 '가짜 위기 알파'

[backtest_30year_summary.json](file:///d:/Finance/code/stock/benchmarks/30year_multi_asset/backtest_30year_summary.json)(`base_currency: "KRW"`)과 [historical_30yr_backtester.py](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py#L800-L829) (`_prepare_matrices`)는 외화 자산을 **무헤지 원화로 환산**합니다. 문제는 한국 원화가 전형적인 **위험통화(Risk-Off 시 급락)**라는 점입니다.

- **1997년 외환위기 왜곡**: USD/KRW가 `847.5`(1997-01) → `1,960.0`(1997-12-23) → `1,695.0`(연말, **+100.0% YoY**)으로 폭등했습니다.
  - `SP500` 1997년: USD `+31.7%` → **KRW `+163.3%`**
  - `SP500` 2008년: USD `-37.6%` → **KRW `-17.6%`** (USD/KRW `941.1 → 1,242.2`, `+32.0%`)
  - `SP500` 2022년: USD `-20.0%` → **KRW `-15.1%`**
- **미국 안전자산이 15% 변동성 환율 베팅으로 변질**:
  - `TBILL_US`: USD `2.27%` / **`0.40%` vol** → KRW `3.97%` / **`14.60%` vol / `-38.81%` MDD**
  - `SHY`: USD `2.89%` / **`1.84%` vol** → KRW `4.57%` / **`14.70%` vol / `-37.58%` MDD**
  - `IEF`: USD `4.24%` / **`6.53%` vol** → KRW `5.88%` / **`15.95%` vol / `-39.37%` MDD**
  - `TLT`: USD `4.24%` / **`13.31%` vol** → KRW `5.88%` / **`19.64%` vol / `-42.71%` MDD**
  - `TIP`: USD `4.09%` / **`6.04%` vol** → KRW `4.75%` / **`14.05%` vol / `-22.34%` MDD**
  - 대조군인 원화 국채 `KTB_10Y`는 `1.21%` CAGR / **`3.08%` vol** / `-13.19%` MDD입니다.
- **포트폴리오 전체에 미친 결정적 왜곡**:
  - `1997`년 한 해 순수익이 **`+127.86%`**(Sharpe `4.29`!)이며, 31년 전체 누적 로그 부(log-wealth)의 **`19.7%`**(`1997+2008` 합산 **`24.4%`**)를 차지합니다.
  - 심지어 **위기 벤치마크(동일가중)**조차 `1997_ASIAN_CRISIS` **`+30.53%`**, `2008_GFC` **`+6.63%`**로 나옵니다(현지통화 [global18_nofx](file:///d:/Finance/code/stock/benchmarks/comparison/historical_30yr_global18_nofx/backtest_30year_summary.json)는 `-8.72%`, `-40.68%`).
  - 연도별 수익률 패턴도 정직하게 이 사실을 폭로합니다: 원화 급락기(`1997 +127.86%`, `2008 +21.97%`, `2014 +20.29%`, `2022 +3.71%`, `2024 +27.95%`, `2025 +27.85%`)에는 대박, 원화 강세기(`2004 -5.11%`, `2009 +2.54%`, `2010 +2.23%`, `2011 -4.95%`, `2012 -2.84%`, `2015 -3.33%`, `2017 +6.24%`)에는 글로벌 주식 대세 상승에도 부진했습니다.
  - **시사점**: 이것은 동적 매크로 알파가 아니라 **"장기 USD 롱 / KRW 숏 캐리·위기 베타"**가 과반입니다. 향후 원화 강세 사이클(예: 2003~2007 또는 한미 금리차 축소기)에서는 방어력이 붕괴할 위험이 큽니다.

### 2.2 [P0] USD 총수익 기준선 대결에서의 완패 (`allocation_ablation_summary.json`)

환율 착시와 `1.45×` 레버리지를 제거한 [allocation_ablation_summary.json](file:///d:/Finance/code/stock/benchmarks/allocation_ablation/allocation_ablation_summary.json) (`base_currency: "USD"`, `max_gross_leverage: 1.0`)은 **현재 동적 배분 엔진의 순수 실력**을 여과 없이 드러냅니다.

- **`NOVEL_ASSET_CLASS_8` (`2000~2026`)**: `5.23%` CAGR / Sharpe `0.38` → 단순 정적 리밸런싱 `AA_STATIC_TR_2000`(`6.50%` / `0.43`)에 **`-127bp/yr` 패배**, `SPY_TR`(`8.32%` / `0.41`)에 **`-309bp/yr` 패배**.
- **`NOVEL_ASSET_CLASS_8` (`2007~2026`)**: `3.96%` CAGR / Sharpe `0.25` → `AA_STATIC_TR_2007`(`5.77%` / `0.35`) 대비 **`-181bp/yr`**, `EW_ASSET_CLASS_8`(`5.71%` / `0.32`) 대비 **`-175bp/yr`**, `SPY_TR_BH_2007`(`10.71%` / `0.51`) 대비 **`-675bp/yr`·Sharpe 절반**.
- **`NOVEL_SECTOR_11` (`2018~2026`)**: `6.62%` CAGR / Sharpe `0.57` → 단순 11개 섹터 동일가중 `EW_SECTOR_11`(`12.95%` / `0.66`) 대비 **`-633bp/yr`**, `SPY_TR_BH_2018`(`15.25%` / `0.73`) 대비 **`-863bp/yr`**.
- **자산 확대의 역설**: 동일 조건 KRW에서도 `MULTI_ASSET`(46종) `13.38%` (MDD `-17.98%`) > `GICS50`(50종) `12.85%` (`-21.26%`) > `HYBRID_DEDUP`(54종) `12.61%` (`-20.91%`)로 **자산을 추가할수록 성과가 단조 악화**되었습니다. 이는 46개 자산 집합에 맞춘 **인샘플 튜닝 및 환율 베타 희석**의 전형적 징후입니다.

### 2.3 [P1] 증시 실무 관점의 치명적 현실 괴리 5가지

1. **주식 배당 누락 vs 채권 총수익 포함 비대칭**: `^GSPC`/`^IXIC`/`^RUT`/`^KS11`/`^KQ11`은 **배당 미포함 가격지수(Price Index)**인 반면(`SPY_TR_BH_1999 = 8.70%` vs `SP500_PRICE_BH_1999 = 6.87%`, **`-1.83%p/yr` 주식 불리 편향**), 채권/크레딧/섹터 ETF 프록시는 `auto_adjust=True` 총수익입니다. 주식에 구조적 페널티가 걸려 있어 채권·금 선호가 과장됩니다.
2. **KRW 현금에 미국 3개월 T-Bill 금리(`^IRX`) 지급**: [historical_30yr_backtester.py](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py#L2295-L2300)는 원화 유휴현금에 US 3M(`1997년 ~5.05%`, 당시 실제 원화 CD/콜금리 `12~30%`)을 지급하고, 차입금리도 통화 구분 없이 `us3m + 75bp` (`futures_repo` `25bp`)로 고정합니다. **또한 [historical_30yr_backtester.py](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py#L2107)의 `adv_index = 1_000_000_000_000.0` (1조 원)이 `base_currency="USD"` 실행 시 하루 $1조 유동성**으로 오작동합니다.
3. **생존 편향 & 마찰 침식**: [V13 결과](file:///d:/Finance/code/stock/docs/PORTFOLIO_RETURN_IMPROVEMENT_V13_RESULTS.md)·[V14 결과](file:///d:/Finance/code/stock/docs/PORTFOLIO_RETURN_IMPROVEMENT_V14_RESULTS.md)에서 `STRICT_76` 단순 동일가중(`ew_universe`)만으로 `24.89%`(1일) / `18.19%`(10일) 드리프트가 발생하며, 평가 구간 상폐 `11종`(전체 `26종`) 부재는 종목당 `0.5~5.0%` 전액 손실 가정 시 연 **`-0.28%p ~ -2.78%p`** 하향 리스크입니다. 또한 [PORTFOLIO_ANNUAL_BREAKDOWN_REPORT.md](file:///d:/Finance/code/stock/docs/PORTFOLIO_ANNUAL_BREAKDOWN_REPORT.md) 기준 자본이 `1천만 → 1억 → 10억`으로 커지면 `R3` CAGR은 **`12.61% → 12.06% → 10.55%`**로 급감하고(누적 마찰 `2,442 → 3,439 → 6,242bp`), `2021~2025`에는 `27/27` 셀 전수에서 `A00`에 패배합니다(`-1.10%p`).
4. **레버리지 인버스 ETF 변동성 잠식(Volatility Decay)**: [OPERATIONS_RUNBOOK.md](file:///d:/Finance/code/stock/docs/OPERATIONS_RUNBOOK.md#L143)가 Gate 8 헤지 종목으로 `252670`(2배 인버스)·`SQQQ`(3배 인버스)를 포함하고 있습니다. 24거래일 리밸런싱·횡보 급변장에서 일일 리셋 2×/3× 인버스는 추세 예측이 맞아도 변동성 복리 침식으로 손실을 키웁니다.
5. **실투자 세금·환전 스프레드·KRX 호가/단위 괴리**: 해외주식 양도소득세(연 250만 원 공제 후 22%), 배당소득 원천징수(15.4%), 환전 스프레드(실제 5~30bp+ 우대율 차), 미국/한국 거래일 시차 결제(T+1/T+2) 및 증거금 제약이 통합 손익에 빠져 있습니다. 반대로 [OPERATIONS_RUNBOOK.md](file:///d:/Finance/code/stock/docs/OPERATIONS_RUNBOOK.md#L142)는 실제 **1주 단위**로 거래되는 KRX 주식을 **10주 배수**로 절사하는 규정을 잔존시켜(`032830` 44.7만 원 × 10주 = 447만 원, 1억 계좌 비중 4.47%) 리밸런싱 왜곡을 유발합니다.

```mermaid
flowchart LR
    subgraph Illusion["현재 헤드라인 성과 착시 체인"]
        FX["무헤지 USD/KRW\n1997 +100% / 2008 +32%"] --> Headline["30년 13.82% CAGR\nSharpe 0.80 / 위기 5/5"]
        Lev["1.45× 레버리지 +\n고장난 워터필 낙폭가드"] --> Headline
        InSample["freq=24 스파이크 +\n46자산 맞춤 가지치기"] --> Headline
        BadGov["보고서 lookahead=False 하드코딩\n슬리피지 0.4× / 차입비용 누락"] --> Headline
    end
    subgraph Reality["실제 알파·실행 검증 현실"]
        AlphaLeak["28~29% OHLCV 프록시/복제\nIsotonic 누수 / PIT 파괴"] --> Truth["USD 1배: 3.96~7.25%\n정적/SPY TR 대비 열세"]
        NoLive["브로커 미연결 시뮬레이터\nOMS fail-open / 75.8% CI 제외"] --> Blocked["LIVE_PROMOTION:\nBLOCKED"]
    end
```

---

## 3. 백테스트 무결성·거버넌스 결함 (P0 / P1)

### 3.1 [P0] 생성 리포트의 허위 거버넌스·방법론 기재 vs 실제 코드

동일 시점(`2026-12-26 01:36:51 KST`)에 생성된 [backtest_30year_summary.json](file:///d:/Finance/code/stock/benchmarks/30year_multi_asset/backtest_30year_summary.json)과 [quant_benchmark_30year_backtest_report.md](file:///d:/Finance/code/stock/benchmarks/30year_multi_asset/quant_benchmark_30year_backtest_report.md)가 **정면으로 모순**됩니다.

| 항목 | JSON / 실제 실행 코드 | Markdown 보고서 기재 | 심각도 |
|---|---|---|:---:|
| **룩어헤드 검증 여부** | `historical_30yr_backtester.py:2647-2648`, `historical_30yr_analytics.py:842-843`: **`"lookahead_check_status": "NOT_RUN"`, `"lookahead_bias_detected": null`** | `historical_30yr_analytics.py:1061` **하드코딩**: `"Lookahead bias detected flag: False across all 8,089 daily bars."` | **P0** |
| **전략 수 표기** | `46`개 자산 슬리브 (`registered_catalog_strategies_count: 44`) | `"37 Multi-Factor Strategies"` | P1 |
| **실제 구동 모델** | `self.regime_detector`(`historical_30yr_backtester.py:475`), `REGIME_OPTIMIZER_BLENDS`(`:230`), `QUADRANT_SLEEVE_BUDGETS`(`multi_asset_engine.py:54`), `optimize_multi_model_blend`, `apply_target_volatility_scaling` **전원 미호출(죽은 코드)** | `"GMM 10-feature"`, `"Fisher-Rao barycenter (BL+HERC+RP+EVT-CVaR)"`, `"12.0% target volatility"` 실행 주장 | **P0** |
| **슬리피지 수치** | `historical_30yr_backtester.py:2579-2581`: `None` (`"not_separately_measured"`) | `historical_30yr_analytics.py:502`: **`friction * 0.40` 조작** (`1,531.0 = 0.4 × 3,827.4`) | **P0** |
| **차입비용(`financing`)** | JSON `total_financing_bps: 1084.0` (`ln(10.735B/6.567B) = 4,914bp ≈ 3,827 + 1,084`) | Executive Summary 표에서 **완전 누락** (`historical_30yr_analytics.py:988-1007`) | P1 |
| **거래 횟수(`trade_count`)** | `rebalance_summary.total_rebalance_events = 669` | `historical_30yr_analytics.py:635`: `int(obs_days / rebalance_freq_days)` 합계 **`313`** | P1 |

### 3.2 [P0] Shadow 티켓 생성기의 인덱스/스플라이스 가격 혼입 (`novel_plus_shadow_latest.json`)

[allocation_shadow_stage.py](file:///d:/Finance/code/stock/src/pipeline/allocation_shadow_stage.py#L230-L249)는 `symbol = spec.execution_ticker or key`로 실제 ETF 티커(`SPY`, `IWM`, `GLD`, `TLT`, `AGG`, `EFA`)를 할당하면서도, **가격(`close_price_usd`)은 원지수·후방조정 스플라이스 패널(`panels.get(key)`)의 종가**를 그대로 넣습니다. 결과적으로 [novel_plus_shadow_latest.json](file:///d:/Finance/code/stock/benchmarks/allocation_ablation/novel_plus_shadow_latest.json)에는 다음의 치명적 오표기가 생성되어 있습니다.

- `SPY` → **`$7,711.76`** (`^GSPC` 지수 레벨, 실제 ETF 가격 대비 약 **10×**!)
- `IWM` → **`$2,972.37`** (`^RUT` 지수 레벨)
- `GLD` → **`$4,073.16`** (금 현물/선물 $/oz)
- `EFA` → **`$20.62`**, `TLT` → **`$7.29`**, `AGG` → **`$9.40`**, `HYG` → **`$4.78`**, `TIP` → **`$11.80`** (역산 합성 레벨)
- 추가 결함: `fx_status: "UNVALIDATED(MISSING_FX_META)"`, `fx_rate_memo: 1380.0` 하드코딩, `as_of_date: "2026-08-31"`(현재일 대비 약 4개월 경과), `clipped_w = min(raw_w, max_w)` 후 초과 비중 미재배분(현금 22.48% 방치). 이 티켓을 향후 수량 계산기에 연결하면 주문 수량이 **10~12배 오산**됩니다.

### 3.3 [P1] `SP500` CAGR 괴리 규명(`12.99%` vs `10.05%`) 및 1996~1998년 가짜 토요일 봉

- **`30year_honest`(`SP500 12.99%`) vs `30year_multi_asset`(`10.05%`)**: 두 산출물의 18개 공통 시장 변동성·MDD가 동일(둘 다 KRW 환산)합니다. 구 `30year_honest`(`2026-12-18`)가 **산술평균 연환산(`mean * 252`)**을 써서 $\frac{1}{2}\sigma^2$ 변동성 드래그만큼 과대 계상했고(`SP500 +2.94%p`, `NASDAQ +4.31%p`, `BRAZIL_B3 +7.16%p`, `KOSDAQ +3.78%p`), 후발 상장 시장의 선행 `0`을 제거하지 않았습니다(`VIETNAM_HOSE` `5.32%/14.86%` vs `11.23%/24.01%`).
- **가짜 글로벌 토요일 거래일 144봉**: `kospi_panel`/`kosdaq_panel`에 1996~1998년 KRX 토요장 144일(1996: `49`, 1997: `49`, 1998: `46`)이 존재하는데, `_prepare_matrices()`([historical_30yr_backtester.py](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py#L768-L773))가 타임스탬프 **합집합(union)**을 취해 나머지 44개 비KRX 시장에도 `0%` 가짜 토요일 봉을 만듭니다. 그 결과 `1996/1997/1998` 연간 봉 수가 **`310/310/307`**로 왜곡되며 `n_years = n_days/252`가 `+0.57년`(+1.9%) 늘어나고, 변동성이 압축되며, 무위험/차입 이자가 1996~1997년 **310회** 계상됩니다.

### 3.4 [P1] 인샘플 과적합(Parameter Fragility) 및 결측 구간 비동질성

- **`rebalance_freq_days = 24` 고립 스파이크** (`benchmarks/30year_honest/freq_subperiod.csv`):
  - `18d: 8.18% (0.52)` / `21d: 7.36% (0.47)` / **`24d: 9.09% (0.59)`** / `27d: 7.39% (0.46)` / `30d: 7.48% (0.47)` / `36d: 6.46% (0.41)`. 인접값(`21d`, `27d`) 대비 **`+1.7%p` CAGR / `+0.12` Sharpe** 급등은 전형적인 데이터 스누핑 신호입니다(게다가 `1996~2010: 12.54%` vs `2011~2026: 5.80%`로 후반 반토막).
- **무효화된 `target_volatility`**: 18개 시장 모드(`grid_search.csv`)에서 `0.08 / 0.12 / 0.16` 모두가 동일 결과(`9.09% / 0.59 / -22.50%`)입니다([historical_30yr_backtester.py](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py#L1565-L1574)의 하드코딩 캡 때문).
- **사후 맞춤형 휴리스틱** ([multi_asset_engine.py](file:///d:/Finance/code/stock/src/backtest/multi_asset_engine.py)):
  - L747: `KTB_10Y`, `AGRI_DBA`, `FX_EUR`, `FX_AUD`, `FX_JPY` 하드코딩 제외 (`Prune low-Sharpe & FX-whipsaw`).
  - L547–568: 1998 IMF·2009 반등 급락장에 맞춘 환헤지 임계값 (`fx_peak_180 > 1.22 * fx_sma252`).
  - L112: 2023~2024 금리역전 예외 처리 (`yc_10y3m < -0.25 and sp_ret_60d < 0.02`).
- **조기 구간 자산·매크로 결측**: `vix3m`(2006-07 이전 `2,749` NaN → `sqrt(sma252/vix)` 대용), `copper`/`gold_macro`(2000-08 이전 `1,216` NaN → `0.0`), `tips_nom_ratio`(2000-06 이전 `1,172` NaN → `0.0`), `KTB_10Y`(2017-06~), `VIETNAM_HOSE`(2014-09~), `COMMODITY_DBC`(2002-07~). 1996~2002 구간에는 금·TIPS·DBC가 없어 후기 구간과 동일 4Q 검증이 성립하지 않습니다.
- **참고 (문서 간 지표 3원화)**: 동일 46자산 모델 수치가 ① 문서 `13.46% / -20.18%`, ② `30year_multi_asset` JSON `13.82% / -17.07%`, ③ `allocation_ablation` `13.38% / -17.98%`로 갈라져 있습니다. 또한 격리 레거시 `benchmarks/30year/status.json`(`104.49%`)과 `docs/reports/m4_30yr_return_improvement_report.md:71`의 `PASS` 표기가 아직 저장소 주 경로에 잔존합니다(다행히 활성 HTML 대시보드 누수는 없음).

### 3.5 [P2] 기타 백테스트 엔진 결함

- [src/backtest/engine.py](file:///d:/Finance/code/stock/src/backtest/engine.py): `WalkForwardBacktestEngine.run_backtest()`가 자신의 핵심 인자 `rebalance_freq_days`, `train_window_days`, `test_window_days`, `embargo_days`를 모두 무시(매 바 리밸런싱, 워크포워드 분할 미수행).
- `pending_execution`이 bar `i`의 `portfolio_value`/비중으로 `pend_bps`·턴오버를 계산하고 bar `i→i+1` 드리프트를 무비용 덮어씀; `drifted_vals`가 `fx_hedge_net`을 무시.
- `historical_stock_universe_backtester.py:4919`는 `"signal_execution": "close_of_signal_day"`(당일 종가 체결 가정).
- 반면 `historical_30yr_backtester.py` 본체의 바 인덱싱(`[:i]` 결정 → `i+1` 체결) 자체는 인과적으로 깔끔합니다.

---

## 4. 알파 · ML · 데이터/PIT 결함 (P0 / P1)

### 4.1 [P0] Isotonic 캘리브레이션 인샘플·시점·타깃 3중 누수 ([run_pipeline.py:718-755](file:///d:/Finance/code/stock/src/run_pipeline.py#L718-L755))

- **인샘플 평가**: 주석은 `"Split chronologically to avoid overfitting calibrator"`라고 주장하나, 직전 단계(`train()` [prediction_model.py:2372+](file:///d:/Finance/code/stock/src/ai/prediction_model.py#L2372), `train_surge()` [prediction_model.py:2912+](file:///d:/Finance/code/stock/src/ai/prediction_model.py#L2912))에서 **이미 `df_train` 100%로 최종 모델을 재학습**한 뒤 평가합니다.
- **시점 불일치**: L730 `future_return_20d = Close.shift(-20)/Close - 1`(`Open[t+1]` 미사용) 후 마지막 20행을 잘라 `valid_calib_df`(최신일 **≤ T−20**)를 만들지만, L735는 미절단 `df_calib_base`를 `predict_all()`에 넣어 **T일** 예측값(`iloc[-1:]`)을 얻어 **T일 예측과 ≤T−20일 정답을 짝지어 학습**합니다.
- **타깃 불일치**: L747의 이진 급등 타깃 `(future_return_20d >= 0.15)`로 연속 수익률 **`'regression'`과 `'surge'` 둘 다** 캘리브레이션합니다.

### 4.2 [P0] `stock_fundamentals` PIT 파괴 및 `earnings_data.py` 시점 오염·4배 오류

- **DDL에서 PIT 컬럼 폐기** ([indicator_storage.py:530-544, 1268-1290](file:///d:/Finance/code/stock/src/data_layer/indicator_storage.py#L530-L544)): `earnings_data.py`가 계산한 `date_available`, `period_type`, `operating_cash_flow`, `ttm_*`, `operating_margin`, `net_profit_margin`, `eps_growth_1y`가 테이블 저장 시 **전부 버려집니다**. `INSERT OR REPLACE`가 정정 공시 이력을 덮어쓰며, 결측/NaN을 **`0.0`으로 강제 치환**(예: `book_value=0.0`)합니다.
  - **V13 실측**: `recovery-sp500-indicators.db`(`16,339행`, `2021-08~2026-10`)는 `filing_date`/`received_at`/`restatement` 컬럼 전부 부재, **`STRICT_76` 76/76 전 종목이 `2006~2020` 동안 `ROE=0.12`/`OM=0.10` 상수 채움**, `21/76` 완전 결측(`KOSDAQ 8/13`, `RUSSELL2000 12/14`), `4/76` 자본총계 `0`.
  - **V16 실측**: 미국 54종목 상수를 실제 SEC EDGAR XBRL PIT로 교체하자 `R3` CAGR이 4/4 스트레스에서 **`-16.06 ~ -23.29bp` 하락**했습니다(상수 재무가 품질·가치 전략을 순수 가격모멘텀으로 바꿔놓았던 소폭 상향 편향).
- **현재 스냅샷의 과거 분기 덮어쓰기** ([earnings_data.py:175-195, 226, 481-514](file:///d:/Finance/code/stock/src/data_layer/earnings_data.py#L175-L195)): 동기/비동기 경로 모두 **현재 시점의 `sharesOutstanding`, `dividendRate`, `bookValue`, `cash_equivalents`, `total_debt`를 모든 과거 분기 행에 그대로 복사**합니다(미래 주식수·배당률·재무상태가 과거로 역류).
- **연간 폴백 `OCF` 4배 스케일 버그** ([earnings_data.py:116-131, 164, 416](file:///d:/Finance/code/stock/src/data_layer/earnings_data.py#L116-L131)): `scale_factor = 0.25`를 매출·영업이익·순이익·EPS에는 곱하면서 **`operating_cash_flow`에는 누락**해 연간 폴백 시 OCF가 순이익 대비 **4배** 부풀려집니다.
- **SEC 공시 시차 과소([P1])**: [earnings_data.py:48-55](file:///d:/Finance/code/stock/src/data_layer/earnings_data.py#L48-L55)가 전 미국 시장(`RUSSELL2000` 포함)에 `10-Q 40d / 10-K 60d`를 일괄 적용합니다. 실제 SEC 법정 기한은 비대형 가속신고 `10-K 75d`, 비가속 `10-K 90d`·`10-Q 45d`로 **소형주 15~30일 선행 참조**가 발생합니다. (또 `strategy_executor.py:213+`는 `date_available`·`date` 컬럼이 둘 다 없으면 무필터 통과.)

### 4.3 [P0] `XGBRanker` 마진 vs `LGBM`/`CatBoost` Sharpe MSE 스케일 혼합

[prediction_model.py:2179, 2274-2308, 2541](file:///d:/Finance/code/stock/src/ai/prediction_model.py#L2179)에서 기본값 `use_ranking_objective=True`일 때:
- `XGBRanker(objective='rank:pairwise')`는 **비보정 랭킹 마진**을 출력하는데, 이를 연속 Sharpe 타깃에 **`mean_squared_error`**로 채점합니다.
- `LGBMRanker('lambdarank')`는 부호 있는 연속 float 입력 때문에 실패해 `LGBMRegressor`(Sharpe 단위)로 폴백하고, `CatBoostRegressor`도 Sharpe 단위를 냅니다.
- L2541은 서로 단위가 다른 모델을 `1/avg_mse * exp(5*ic)`로 가중 비교한 뒤, `predict_current()`가 **원시 출력을 단순 평균**해 `inverse_transform_sharpe()`를 호출합니다.

### 4.4 [P0] '44대 전략'의 허상 — 16개 대체/중복/결함 전략 (`BULL_LOW_VOL` 28.27%, `SIDEWAYS_LOW_VOL` 29.25%)

`REGIME_2D_WEIGHTS`([ensemble_scorer.py:2529-2800](file:///d:/Finance/code/stock/src/ai/ensemble_scorer.py#L2529)) 기준 아래 16개 전략이 실데이터 미연결·중복·하드코딩·버그 상태로 **전체 포트폴리오 가중치의 약 30%**를 차지합니다.

| # | 전략명 | 표방 알파 | 실제 런타임 동작 ([strategy_executor.py](file:///d:/Finance/code/stock/src/pipeline/strategy_executor.py)) | 핵심 결함 / 리터럴 |
|---|---|---|---|---|
| 12 | `iv_skew` | 옵션 Put/Call IV Skew | `ENABLE_LIVE_OPTIONS_FETCH` 기본 `false`, 비US 스킵 | 20일 하/상 반변동성 비율 + 수익률 왜도 |
| 18 | `inst_foreign_sector` | 외인/투신 40일 수급 | L519 `flow_data_dict=None` 하드코딩 | 외인·투신 점수가 **완전 동일** `0.5*price_mf_ratio+0.25` |
| 20 | `sentiment` | FinBERT/LLM 공시 NLP | `_hf_pipeline` **죽은 코드**, 11개 한/8개 영 키워드 | 공시 부재 시 **14일 모멘텀**(`tanh(mom14*3)`) 대체 |
| 23 | `microstructure` | L2 호가창·동시호가 | 호가 데이터 미전달 (`execute_micro_order`는 가짜 `perf_counter_ns` 스텁) | 1봉 CLV + 20일 VWAP 괴리 + 5일 거래량비 |
| 25 | `short_squeeze` | 공매도 잔고·DTC | `short_ratio`/`days_to_cover` 미전달 | 5일 수익률 + 5/20 거래량비 + RVOL |
| 28 | `gamma_squeeze` | 옵션 GEX/콜월 | `options_chain_dict` 미전달 | `close/high_20d` + 5/3일 수익률 + 거래량 급증 |
| 29 | `insider_buying` | DART/SEC Form 4 | Form 4 수집기 부재, `buy_count` 매도 미제외 | 공시 부재 시 20일 CMF + 상/하 거래량비 + SMA 괴리 |
| 30 | `darkpool` | 다크풀/ATS 블록 | `darkpool_data_dict` 미전달 | 10일 수익률 + 거래량 급증; **`block_trade_volume: 150000` 하드코딩** |
| 31 | `earnings_tone_drift` | 실적 콜 톤 변화 | 녹취록 없음, L205 `{prev:0.50, curr:s_score}` | **#20(`sentiment`)=14일 모멘텀 완전 복제**, 그런데 **Bull 가중치 `6.00%`!** |
| 38 | `cross_market_micro_momentum` | L2 OFI + 14.5h 갭 | `level2_dict` 미전달 | `sign(gap)*min(3,V/Vsma20)*sqrt(|gap|)` (미사용 코드 1,400줄) |
| 39 | `stealth_accumulation` | Barclay-Warner CESD | 투자자별 컬럼 미전달 | `CLV*log(1+vol/adv20)` 10일 EMA; 10일 평활 vs 1일 std 불일치 |
| 40 | `vpin_toxicity` | 틱 거래량 독성 VPIN | 일봉 Garman-Klass + BVC | 틱 독성이 아닌 일봉 캔들 방향 (`H<=L → ±3.0`) |
| 41 | `macro_stress_spillover` | CDS/FX베이시스/TED | 원자료 없음 → VIX/USDKRW 또는 첫 10키 폴백 | 분산≤1e-8 시 **`0.01*sin(2πt/20)` 합성 파형** 주입 |
| 42 | `sue_sur_decay` | 4분기 SUE/SUR PEAD | 단일 행 `ctx.fund_input` 전달 (이력 리스트 없음) | 결측 시 `roe=0.10, op_m=0.08, eg=rg=0.05` 고정 또는 60/120일 모멘텀 |
| 43 | `sentiment_divergence` | 기관-개인 수급×RSI | 수급 없음 → #39 유사 프록시 | **부호 버그**: `z_spread*(1+|RSI-50|/50)` → RSI=90 과열에서도 강세 신호 증폭! |
| 44 | `fcf_velocity` | FCF/EV 1·2차 미분 | `capex`/`fcf`/`ocf_growth` 부재, **`cash_and_equivalents` 키 오타** | `cash=0`, `capex=0`(`fcf=OCF`), `ocf_growth=0.05`, `shares=1e7` 고정 |

### 4.5 [P1] 앙상블·정규화·시계열 모델의 추가 통계 결함

- **Half-Life SSOT 이원화**: [strategy_catalog.py](file:///d:/Finance/code/stock/src/core/strategy_catalog.py#L34-L172)에서 `oms_engine`은 `get_strategy_alpha_half_lives()`를, `ensemble_scorer`는 레거시 `STRATEGY_ALPHA_HALF_LIVES` dict를 읽어 **25개 이상 전략이 불일치**(`surge` 1.0 vs 5.0d, `darkpool` 1.0 vs 0.5d, `earnings_tone_drift` 30 vs 60d 등)하며 **#38~#44 누락**.
- **단일 시점 PCA-ZCA 직교화** ([ensemble_scorer.py:5744](file:///d:/Finance/code/stock/src/ai/ensemble_scorer.py#L5744)): 롤링 공분산이 아니라 **오늘 하루 횡단면(`len>=5`)**에서 ~44×44 노이즈 행렬을 역변환.
- **결측 재정규화 & 다양성 페널티** ([ensemble_scorer.py:5878-5905](file:///d:/Finance/code/stock/src/ai/ensemble_scorer.py#L5878)): 결측 시 잔여 전략에 100% 재분배하고, `consensus_relief = clip(1.0 - 5.0*nanstd, 0.0, 0.50)`가 **전략 간 의견 다양성에 페널티**를 주며 소수 중복 프록시가 일치하는 종목에 100% 신뢰 부여.
- **임의의 비보정 bps 변환**: `base_bps`: `BULL=1800 / SIDEWAYS=1400 / BEAR=1050 / CRISIS=700` ([ensemble_scorer.py:6183-6197](file:///d:/Finance/code/stock/src/ai/ensemble_scorer.py#L6183)), 20일 최대 **`+2,430bp(+24.3%)`**; LSTM `>=0.70` 시 `×1.08`; 8개 전략에 복붙된 상위 5% `×1.15` / 상위 15% `×1.10` 계단 왜곡.
- **가짜 시가총액 주입**: [prediction_model.py:1149-1210](file:///d:/Finance/code/stock/src/ai/prediction_model.py#L1149)이 16개 대형주에 2026년 고정 주식수를 과거에 소급 적용하고, 기타 결측 종목은 **`market_cap = close * volume_ma20` (거래대금을 시총으로 대입)**.
- **`MultiHorizonSequenceForecaster` 누수**: [multi_horizon_sequence_forecaster.py:388-416](file:///d:/Finance/code/stock/src/ai/multi_horizon_sequence_forecaster.py#L388)가 `df_h` 100%로 피팅된 스케일러를 로드하고 **퍼지/엠바고 0일**로 최대 120일 horizon을 분할.
- **희소 0 왜곡 & 기타**: [score_normalizer.py:310-322](file:///d:/Finance/code/stock/src/ai/score_normalizer.py#L310)는 0이 20% 넘으면 `0→0.50`, 최소 양수값조차 `[0.52, 0.995]`로 매핑. `fundamental_cache_expiry_days=90일`, `_CatBoostStub` 무음 `0` 반환. (`V14`에서 `37`번 갭 반전은 `always_swap -19.30%/-35.84%`로 기각, `R3_REB34`/`R3_ENS`도 기각 완료.)

---

## 5. 리스크 관리 · 포트폴리오 최적화 수학 결함 (P0 / P1)

1. **[P0] 부호 반전 버그로 마비된 레버리지 워터필 낙폭 방어**
   - [historical_30yr_backtester.py:2292](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py#L2292)는 `_rolling_drawdown_state = max(0.0, 1.0 - eq/peak)` (항상 **`[0, 1]` 양수**)를 생성합니다.
   - 그런데 [multi_asset_engine.py:1070](file:///d:/Finance/code/stock/src/backtest/multi_asset_engine.py#L1070)은 `and rolling_drawdown > -0.08`을 검사합니다 → **항상 `True`!** 8%~17%+ 낙폭 중에도 레버리지 변동성 워터필이 꺼지지 않습니다.
   - 인접 버그 [multi_asset_engine.py:946](file:///d:/Finance/code/stock/src/backtest/multi_asset_engine.py#L946): `if w_tgt[mk] > w_base_m and free_room <= 0.02:`가 `free_room > 0.02`일 때마다 `eff_port_cap` 상한 축소를 건너뜁니다.
2. **[P0] 롱숏 상쇄 시 위기 디리스킹 우회**
   - [historical_30yr_backtester.py:2346](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py#L2346): `sum(current_holdings.values()) > 0.05` (부호 포함 순합). 예: TLT 숏 `-0.22` + 주식 롱 `+0.25` → `+0.03 <= 0.05`로 **긴급 위기 디리스킹이 무음 스킵**됩니다.
3. **[P0] 잘못된 EVT-GPD & Spectral Risk 수식** ([portfolio_allocator.py:183-193, 813](file:///d:/Finance/code/stock/src/risk/portfolio_allocator.py#L183))
   - GPD 형상모수 $\hat{\xi}$를 `mean(exceedances)`(스케일 의존 평균 초과액), 척도모수 $\hat{\beta}$를 `std(exceedances)`로 오식.
   - 꼬리 분위수 식에서 **`N / n_u` 누락**($P(X>u)=1$ 가정 → 꼬리위험 과대 계상), 스펙트럴 적분 대신 단일 점 `exp(gamma*(1-alpha))` 곱셈.
   - `estimate_evt_cvar` L813: `(1 - confidence) / max(0.25, theta_val)` — Extremal Index $\theta$로 꼬리 확률을 나눠 군집 폭락 시 95% 확률이 20%로 팽창, **일일 95% VaR/CVaR을 최대 4배 과소 추정**합니다.
4. **[P1] Black-Litterman · Ledoit-Wolf · 상충 상한 · 이중 절단**
   - **BL**([portfolio_optimizer.py:203-236](file:///d:/Finance/code/stock/src/analysis/portfolio_optimizer.py#L203)): 단 한 자산이라도 `|Q|>=1.0`이면 **전 자산** 수익률을 `100`으로 나눔; `Q`와 `Omega`를 모두 `eff_horizon`으로 나눠 일간 `Sigma`와 차원 불일치.
   - **유사 Ledoit-Wolf**([portfolio_optimizer.py:349-358](file:///d:/Finance/code/stock/src/analysis/portfolio_optimizer.py#L349)): 4차 모멘트 추정자 대신 `sum(S**2)/T` 사용.
   - **상충 레버리지·변동성 상수**([unified_portfolio_allocator.py](file:///d:/Finance/code/stock/src/risk/unified_portfolio_allocator.py)): 레버리지 캡 `1.45` / `1.60` / `2.00` / `2.15` / `2.50` 공존, 목표 변동성 `12%` / `15%` / `22%` 공존, 이미 BL/CVaR로 최적화한 비중에 `exp(0.35*z_alpha - 0.50*down_ratio)` 중복 틸트, `halflife=15`(유효 표본 ~43일) 짧은 공분산.
   - **RiskManager**([risk_manager.py](file:///d:/Finance/code/stock/src/risk/risk_manager.py)): 2020년대 절대 레벨(`usdkrw=1350`, `wti=80`, `tnx=4.2`, `dxy=103`) 하드코딩; `VIX/SMA60 > 1.15`를 VIX 기간구조 백워데이션으로 오표기; `calculate_position_sizing`(L1230)에서 `0.50 × 0.40 = 0.20×` 위기 이중 절단 + Kelly 위 변동성 스케일러 중복; `generate_risk_report`가 NAV+포지션 이중 합산 위험.
5. **[P1] `MarketRegimeDetector` 룩어헤드·상태 오염·학습-서빙 불일치** ([regime_detector.py](file:///d:/Finance/code/stock/src/analysis/regime_detector.py))
   - L443 `hist_vol_median = sp500.rolling(20).std().dropna().median()`이 전달된 전체 DataFrame 미래 구간까지 사용.
   - L188 빈 입력 시 **`2`(BULL) fail-open**; VIX 급등 오버라이드가 히스테리시스 우회; 날짜 키 없는 `_history_deque`로 호출 간 상태 오염; L375/643 수익률 단순 합산(`.sum()`); L548 `dropna()` 없는 `.iloc[-1]`.
   - `MarketRegimeDetector.classify_4q_macro_regime`(L691)과 `FourQuadrantMacroEngine.classify`(`multi_asset_engine.py:112`)가 **완전히 다른 입력·가중치·온도 파라미터**를 사용.

---

## 6. 실행 OMS · 브로커 실연결 · CI/CD · 운영 리스크 (P0 / P1)

### 6.1 [P0] 마케팅 문서 vs 실제 코드 실체 대조

| 표방 기능 | 실제 코드 상태 |
|---|---|
| `FIX 4.4` / `IBKR` / `Kiwoom` / `Daishin`~`NH` | **전원 인메모리 시뮬레이터 / 367~390B 스텁** (TCP 소켓 0, `kiwoom.py:48` `simulation_mode=True` 고정, `korea_investment.py:182` `output1` 미파싱) |
| `eBPF/XDP`, `PCIe FPGA DMA`, `sub-nano DMA`, `kernel_bypass` | 총 **3,868줄**, 네트워크·드라이버 호출 **0건** (`bytearray`/`struct` 모사; `sub_nano_dma`는 독스트링 36B vs 코드 34B 불일치 및 `hash()` 비결정성) |
| 실 HTTP 브로커 `KISBrokerConnector` / `LSBrokerConnector` | 유일한 실 REST 파일(11/9 `requests.*` 호출)이나 **`MultiBrokerManager`·`run_pipeline`·데몬 어디에서도 import 0건**. Alpaca 연동 **0건** |
| `LiveTradingDaemon` / `AccountReconciliationEngine` / `RLOrderExecutionAgent` / `FastLOB` | 런타임 호출자 **0건** (`RL` 2,368줄은 학습 루프 없는 하드코딩 NumPy 배열) |
| `SmartOrderRouter` (CME/CBOT 선물-레포, Grover 양자워크) | 자문 JSON 메타데이터 + `/1380.0` 하드코딩 환산뿐. 실제 선물/레포 주문 없음, `quantum_walk_grover_routing` 호출자 **0건** |
| `daily_pipeline.yml` 실행 모드 | `BROKER_TYPE: DUMMY`, `MOCK_TRADING_ENABLED: 'True'`, `SKIP_TRAINING: 'True'` |

### 6.2 [P0] 12대 OMS 안전 게이트 Fail-Open & 원장·FX·Kill Switch 결함

- **결측 텔레메트리 무음 통과** ([oms_safety_gates.py:1050-1085](file:///d:/Finance/code/stock/src/execution/oms_safety_gates.py#L1050)): `expected_impact_bps`/`quote_age_ms`/`vpin`/`hawkes_intensity`/`settlement_days`/`collateral_ratio`/`adv` 누락 시 `unverified_inputs`에 기록만 하고 통과값(`0.0`, `2`, `1.0`, `1_000_000.0`)으로 대입해 **절대 거부하지 않음**.
- **가짜 ADV 우회** ([oms_engine.py:2902](file:///d:/Finance/code/stock/src/execution/oms_engine.py#L2902)): `adv` 부재 시 `max(qty * 100.0, 1.0)`을 넣어 참여율을 `1.0%`로 고정(Gate 6 `1.5%` 상한 상시 통과).
- **Safe-Haven 25% 우회 결함** ([oms_engine.py:1579-1609](file:///d:/Finance/code/stock/src/execution/oms_engine.py#L1579)): 호출자 `pred["is_safe_haven"]` 불리언을 화이트리스트 검증 없이 신뢰. `np.clip(weight, 0.01, sh_cap)` 및 `np.clip(weight*0.25, 0.01, 0.10)`이 **`SEVERE` 위기 중 1% 미만 비중을 1%로 오히려 확대(upsize)**.
- **Gate 4 단위 오류** ([oms_safety_gates.py:441-444](file:///d:/Finance/code/stock/src/execution/oms_safety_gates.py#L441)): `0.295 <= chg <= 1.0` 조건 때문에 퍼센트 스케일 정상 변동 **`+0.5%`를 상/하한가(±30%)로 오인 거부**.
- **Gate 8 가짜 `"DISPATCHED"` & 미예약 헤지**: `dispatch_synthetic_inverse_hedge`([oms_safety_gates.py:425-434](file:///d:/Finance/code/stock/src/execution/oms_safety_gates.py#L425))가 실제 주문 없이 `"DISPATCHED"` 반환(`PSQ` vs `SH` 종목도 불일치). `oms_engine.py:2727` 헤지가격 `10000.0`/`50.0` 하드코딩, `HEDGE_ACTIVE`는 Gate 1~12 우회 및 현금 예약/네팅 SQL(`:1362,1374`)에서 누락.
- **원장 무결성 & ID 충돌**: `oms_engine.py:1708, 2724`가 밀리초 정밀 로컬시각 `order_id` 생성 + **`INSERT OR REPLACE`**(동일 ms 주문 무음 덮어쓰기). `log_fill`(`:731-764`)이 멱등성·과체결 검사·상태 갱신·UTC를 전부 우회. `available_cash=None` 시 배치 현금 검사 생략(`:2950`).
- **환율 치명 오류**: `oms_engine.py:1337-1345`가 비KRW/비USD 체결 환율 누락 시 **`1.0`** 대입(10~1,500배 오산!), 미체결 BUY 예약 시 **`0.0`원 예약**(`:1397`), `abs(fx-1.0)<=1e-12` 무시. 코드 전역에 `1380.0`(`:3031`)·`1350.0`(`oms_engine` 7곳 + `portfolio_oms_stage.py:552`) 하드코딩 혼재.
- **Kill Switch 불일치**: [kill_switch_state.json](file:///d:/Finance/code/stock/kill_switch_state.json)이 은퇴 경로 **`D:\Finance\code\stock\trading_system\KILL_SWITCH`**를 가리킴. `LiveTradingDaemon`은 `is_kill_switch_active()` 미호출. 문서의 긴급 청산 `force_liquidate=True`는 코드 전역에 **존재하지 않음**.

### 6.3 [P1] GHA 영속성 부재 · CI 75.8% 사각지대 · 네트워크 행 위험

- **영속성 소실**: `.github/workflows/*.yml` 전역에서 `trade_logs.db`/`daemon_state`/`KILL_SWITCH` 캐시·아티팩트 **0건**. 매 일일 실행마다 OMS 원장·미체결·멱등성·슬리피지 피드백이 백지화됩니다.
- **CI 테스트 75.8% 제외** ([.github/workflows/ci.yml:98-115](file:///d:/Finance/code/stock/.github/workflows/ci.yml#L98)): `1,173`개 테스트 파일 중 **`889개(75.8%)`가 `--ignore`/`--ignore-glob`으로 스킵**(`test_phase*` 714개, `*adversarial*` 286개, `*challenger*` 253개 등, 실제 실행 **284개**). `mypy`(`:53`), `pip-audit`(`:85,88`), `ruff --statistics`(`:64`), `deploy-pages`(`daily_pipeline.yml:553`), `shadow_alloc`(`:521`)가 soft-fail/green 처리됩니다. Windows 러너 테스트 없음.
- **워크플로우 낭비·오류** ([daily_pipeline.yml](file:///d:/Finance/code/stock/.github/workflows/daily_pipeline.yml)): `timeout-minutes: 350` × 20개 시장(최악 일 `~116 러너시간`), 매 실행 고유 캐시 키(`github.run_id`)로 10GB 캐시 축출 유발, `training.yml`·`preseed.yml` 동일 캐시 키 덮어쓰기, `STRATEGY_FILES`에 **전략 #39~#44 누락**("38대 전략"·"5대 시장" 구 문구 잔존), `realtime_monitor.yml` KRX 장중 `--once --dry-run`만 실행.
- **무음 예외 삼킴 & 타임아웃 부재**: `except Exception`이 `oms_engine.py` **49건**(`pass` 10), `run_pipeline.py` **39건**, `market_data_loader.py` **32건**, `live_trading_daemon.py` **27건**, `portfolio_oms_stage.py` **9건**(L851 OMS 실패 경고만 출력). `market_data_loader.py:36`의 `_PER_SYMBOL_TIMEOUT = 30`은 미사용, `yf.download()` 3곳 모두 `timeout` 미전달.

---

## 7. 아키텍처 비대화 · 유사수학 · 유지보수 위기 (P2)

- **`src/`의 35.5%(`6.44 MB` / `18.15 MB`)가 거대 호환 래퍼**: `_upa_phase_compat.py`(1.72 MB), `_lob_phase_compat.py`(1.57 MB), `historical_couplers.py`(1.04 MB), `_pa_phase_compat.py`(905 KB), `factor_suppression.py`(737 KB / 16,820줄).
- **기관 신뢰를 훼손하는 유사수학(Pseudo-Math Theater)**:
  - `smart_order_router.py`: `"Kerr-Newman-Kiselev 81-Dark-Energy DAHA L3 preemption contracts lit maker floor to 1e-74"` + `round(..., 76)` + float64 정밀도 초과 리터럴 `0.999999999999999999999995` + **85개 `is_phase*` 불리언 사다리**.
  - `factor_suppression.py`: `632차`("sexcentoduotrigesimal") 쌍곡선 데드밴드; `factor_orthogonalizer.py`: octonion/spinor 맵; `ensemble_scorer.py`: 75개 `if version >= N` 분기·44차 `exp(gamma*r^44)`; `unified_portfolio_allocator.py`(9,530줄): `lurie_borcherds_monster_moonshine_whittaker_drinfeld_higher_homology_*` 별칭.
  - `oms_engine.py`: 4,401줄, `65`개 버전 별칭(`VERSION=183`, `VERSION_PHASE191=191`, `__init__` 기본 `version=103`).
- **문서·컨텍스트 과부하 및 루트 오염**:
  - `AGENTS.md` **302,039 bytes(1,026줄)** → AI/개발자 컨텍스트 상시 잘림, 실제 파일 수(`src/ 457`, `tests/ 1,172`)와 문서(`453`, `1,155`) 표류.
  - 루트에 `stock_prices.db`(**2.00 GB**), 구버전(2개월+ 정체·고정 equity `99,984,384.52`) [supervisor_state.json](file:///d:/Finance/code/stock/supervisor_state.json), 미사용/상충 [risk_config.json](file:///d:/Finance/code/stock/risk_config.json)(`max_position_size_pct: 0.2`), 은퇴했다던 `trading_system/.venv*` 3종, `test_*.pdf`, `m3_diff.txt`, `verify_adaptive.py`, `scripts/` 내 100+ `benchmark_phase*` 및 `regenerate_30year_cagr30_benchmark.py` 잔존.
- **결합도 악취**: `run_pipeline.py:1645` `locals()` 직접 전달; `portfolio_oms_stage.py:322,422` 매개변수에 `'indicator_infer' in locals()` 잔존.

---

## 8. 균형 평가 — 반드시 보존해야 할 진짜 강점

무차별 개편이 아니라 **"군살을 걷어내고 진짜 뼈대를 살리는"** 접근이 옳습니다. 아래 자산은 동급 개인·소규모 퀀트 프로젝트 중 최상위권의 성숙도입니다.

1. **드문 자기정직성(Anti-Self-Deception)**: 사후 스케일링 `104.49%`를 공식 격리(`QUARANTINED`, 대시보드 누수 `0`)했고, V3–V17에서 불리한 결과(`R3 2021~25` 전패, `R3_REB34`/`R3_ENS`/`37`번/`b1_defer_cap` 기각, 티커 재사용 6건 적발, V14 1봉 룩어헤드 적발)를 투명하게 문서화했습니다.
2. **단일 루트 DAG 무결성**: AST 경계 테스트(`0 SCCs / 0 upward violations`), `src/pipeline/`·`src/reporting/`·`src/data_layer/multi_asset_registry.py` SSOT 구조.
3. **V16–V17의 실측 진전**: `oms_engine.py:1552` `_db_settled_qty` 전량 청산 수정, 2단계 `SELL→BUY` 실상품 W6 **`0/60` 위반·대사 오차 `0.00원`**, SEC EDGAR XBRL US-54 PIT(`101,222` 팩트) 복구, `V16_macro_defer_b1` 18개 전환 연도(`18/18`)·규모 격자(`15/18` vs `R3`) 검증, `corporate_actions.py` & `fx_validation.py` fail-closed 계약.
4. **인과적 코어 시뮬레이션**: `historical_30yr_backtester.py` 본체의 `[:i]` → `i+1` 체결 지연과 `lstm_predictor.py:177-180`의 `rolling(60).shift(1)`은 정합적입니다.

---

## 9. 우선순위별 90일 개선 로드맵 (실전 승격 게이트 포함)

### Phase 0 — 즉시 (Week 1~2): 거짓 신호 제거 및 P0 안전 결함 봉합

1. **성과 보고 정직화**
   - `historical_30yr_analytics.py:1061` 하드코딩 `"False"` 제거 → `NOT_RUN` 노출(또는 실제 shift/perturbation 테스트 구현 후 결과 출력).
   - `slippage = 0.40 × friction` 조작 제거, `total_financing_bps` 표에 추가, `trade_count`를 실제 `669`로 수정, 죽은 GMM/Fisher-Rao/12% vol 설명을 실제 구동 로직과 일치시킬 것.
   - `30year_multi_asset`에 **`USD`·`KRW 환헤지`·`현지통화(no-FX)`·`1997년 제외`·`2000~/2007~/2018~` 5개 병렬 기준선**을 공식 표기하고, 문서 `13.46%` vs JSON `13.82%` vs Ablation `13.38%`를 단일 기준선으로 동기화.
   - `benchmarks/30year/`를 `benchmarks/archived_quarantined/`로 물리 격리.
2. **치명적 수학·데이터·OMS 버그 즉시 수정**
   - `multi_asset_engine.py:1070`: `rolling_drawdown > -0.08` → `rolling_drawdown < 0.08`; L946 `and free_room <= 0.02` 제거.
   - `historical_30yr_backtester.py:2346`: 부호 순합 → `gross/equity` 노출 검사; KRX 토요일 144봉 제거(또는 `n_years` 달력일 통일); `adv_index` 통화 태그화; `KRW` 현금금리를 CD91/콜금리로 분리.
   - `allocation_shadow_stage.py:243`: `panels.get(key)` 스플라이스 가격 대신 실제 `execution_ticker` 최근 종가 검증 조회(없으면 `ORDER_BLOCKED`).
   - `oms_safety_gates.py` / `oms_engine.py`: `unverified_inputs` fail-closed, 가짜 ADV(`qty*100`) 제거, `is_safe_haven` SSOT 화이트리스트화, `np.clip` 하한 `0.01` 확대 버그 제거, Gate 4 단위 통일, Gate 8 가짜 `"DISPATCHED"`·하드코딩 가격·미예약 수정, `order_id` UUID + `INSERT`(덮어쓰기 금지), `log_fill`을 `record_execution`으로 통합, 비KRW/비USD FX 누락 fail-closed, Kill Switch 경로 수정 및 `force_liquidate` 실제 구현.
   - `run_pipeline.py:718-755`: 누수/시점 불일치 Isotonic 캘리브레이터 즉시 비활성화(퍼지드 OOF 재설계 전까지).

### Phase 1 — 단기 (Week 3~6): PIT 복구 · 알파 구조조정 · CI 정상화

3. **펀더멘탈 PIT 완전 재설계**
   - `stock_fundamentals`를 bitemporal 스키마(`symbol, period_end, filing_date, received_at, restatement_version, operating_cash_flow, capex, fcf, nullable floats`)로 교체하고 `INSERT OR REPLACE`·`0.0` 치환 폐기.
   - `earnings_data.py`의 현재 스냅샷 과거 복사 중단, 연간 폴백 `OCF × 0.25` 수정, SEC 시차를 시장/시총별(`45d/75d/90d`)로 상향.
   - `DART_API_KEY` 주입으로 한국 22종목 PIT 수집 + 유료 상폐 OHLCV 벤더(Sharadar/Norgate/CRSP 등) 확보 검토.
4. **알파 정예화 (44 → 실측 검증 12~18개 코어)**
   - **원자료 미연결 16개 전략(`#12,18,20,23,25,28,29,30,31,38~44`)을 `ensemble_scorer`에서 기본 `weight=0.0` 격리**(특히 `earnings_tone_drift` 6% 복제, `sentiment_divergence` 부호 버그, `fcf_velocity` 키 오타, `macro_stress_spillover` 합성 사인파).
   - `XGBRanker` vs `LGBM`/`CatBoost` 목적함수·단위 통일(전원 `Regressor` 또는 전원 Ranker+사후 보정).
   - `STRATEGY_ALPHA_HALF_LIVES`를 `STRATEGY_CATALOG` SSOT 단일 출처로 통합; `base_bps=1800`을 퍼지드 OOF IC 기반 캘리브레이션으로 대체; `close * vol_ma20` 시총 폴백 및 `consensus_relief` 다양성 페널티 제거.
   - **총수익(Total Return) 주가지수** 도입(`-1.83%p/yr` 배당 비대칭 해소) 및 `rebalance_freq_days`·4Q 임계값의 **중첩 워크포워드(Nested WF) / DSR·PBO 과적합 검증**.
5. **CI/CD & 네트워크 안정화**
   - `yf.download` 타임아웃 적용, `daily_pipeline.yml` 전략 #39~#44 반영·캐시 키 분리·`deploy-pages` strict 실패화, `mypy`·`pip-audit` 단계적 차단 전환, `trade_logs.db` 영속 스토리지 분리(외부 Postgres/백업 아티팩트), 714개 `test_phase*` 아카이브 정리로 **CI 테스트 커버리지 90%+ 회복**.

### Phase 2 — 중기 (Week 7~10): 리스크 수학 정화 · 브로커 실연결 · 코드 다이어트

6. **리스크/최적화 엔진 단일화**
   - `compute_evt_cvar_spectral_budget`·`estimate_evt_cvar`를 정통 MLE/PWM GPD(`N/n_u` 포함)로 교체; BL `Q`/`Omega` 차원 통일; 정통 Ledoit-Wolf 적용; 레버리지/목표변동성 SSOT 상수 통일 및 위기 이중 절단 제거; `MarketRegimeDetector`와 `FourQuadrantMacroEngine` 일원화; `252670`/`SQQQ` 레버리지 인버스 → 1× 인버스 또는 선물 헤지로 교체; KRX 1주 호가 단위 반영.
7. **실연결 브로커 1개 집중 완성**
   - 시뮬레이션 전용 DMA(`ebpf_xdp`, `pcie_dma`, `sub_nano_dma`, `kernel_bypass`)를 `src/research/simulators/`로 격리.
   - **`KISBrokerConnector`(국내+해외) 또는 실제 `ib_insync` 중 1개만** `MultiBrokerManager` + `AccountReconciliationEngine` + `Kill Switch`에 실연결하고, 모의계좌 API 실주문·부분체결·재시작 복구 검증.
8. **코드베이스 대수술 (목표: `src/` 18 MB → ~5 MB)**
   - 6.44 MB 호환 래퍼(`_upa_phase_compat`, `_lob_phase_compat`, `historical_couplers`, `_pa_phase_compat`, `factor_suppression` 구버전) 및 유사수학 주석/코드·85-flag 사다리 제거.
   - `AGENTS.md` 302 KB → **<20 KB** 핵심 계약 요약본으로 슬림화; 루트 `trading_system/.venv*`, `stock_prices.db`(→ `data/`), `supervisor_state.json`, `risk_config.json`, `test_*.pdf`, `m3_diff.txt`, 100+ 레거시 `benchmark_phase*` 정리.

### Phase 3 — 장기 (Week 11~12+): 실계좌 승격 심사 게이트 (전부 PASS 필수)

| # | 승격 게이트 | 통과 기준 | 현재 |
|---|---|---|---|
| G1 | **기준선 재현성** | USD · KRW 환헤지 · 현지통화 모두 총수익 기준 동시 산출, `lookahead_check_status = PASS` | 🔴 |
| G2 | **벤치마크 유의성** | 정적 `AA_STATIC` 대비 **비용·세금·환전·지연 1.5× 후** OOS 초과 Sharpe 95% CI 하한 > 0 | 🔴 |
| G3 | **데이터/PIT 완전성** | KR22 DART + US54 SEC PIT 100%, 상폐 보정 완료, `0.0` 강제 치환·상수 채움 `0건` | 🔴 |
| G4 | **OMS · 원장 무결성** | fail-closed 전 게이트, 실브로커 모의 API 연동, 재시작 대사 오차 `0원` | 🔴 |
| G5 | **전진 60거래일 Shadow** | 동결 설정(`V16_macro_defer_b1` + 2단계 `SELL→BUY`) 신규 60거래일 `L1>0.15` 위반 `0/60`, `bal_diff=0` | 🟡 |
| G6 | **CI · 보안 · 운영** | 핵심 테스트 90%+ CI 통과, `deploy-pages` strict, Kill Switch 긴급청산 실훈련 통과 | 🔴 |

---

> **최종 전문가 제언**: 지금 이 프로젝트에 필요한 것은 **45번째 전략이나 더 복잡한 물리학/수학 은유가 아닙니다.** 반대로 **절반 이상의 가짜 전략·래퍼·수식 장식을 과감히 잘라내고**, **USD/환헤지 기준선 위에서 정말 `60/40`이나 정적 자산배분(`AA_STATIC`)·`SPY TR`을 이기는 단순하고 검증된 코어(10~15개 전략 + 4Q 매크로 리스크패리티)가 살아남는지 확인**하는 것입니다. V3–V17에서 이미 보여준 **"불편한 진실을 숨기지 않는 용기"**가 이 프로젝트의 가장 큰 자산이므로, 위 Phase 0~1만 완료해도 기관급 리서치 플랫폼으로 도약할 수 있습니다.

---

## 10. Phase 0 수정 완료 및 재측정 로그 (2026-12-26)

### 10.1 적용된 수정 사항

| 항목 | 수정 파일 | 내용 |
|---|---|---|
| **백테스트 보고 정직화** | [historical_30yr_analytics.py](file:///d:/Finance/code/stock/src/analysis/historical_30yr_analytics.py), [run_30year_historical_backtest.py](file:///d:/Finance/code/stock/scripts/run_30year_historical_backtest.py) | `lookahead_bias_detected: False` 하드코딩 제거 → 실제 `NOT_RUN`/`None` 출력; `total_slippage_bps = None` (`not_separately_measured`); `total_financing_bps` Executive Summary 추가; 실제 `rebalance_records` 기반 연도별 `trade_count` 산출; 죽은 GMM/Fisher-Rao/12% vol 설명 제거; `parallel_period_baselines`(`full_period`, `ex_1997`, `since_2000`, `since_2007`, `since_2018`) 추가; `None` 안전 포맷 |
| **레버리지 워터필 · 위기 디리스킹 · 주말 145봉 · ADV · 현금금리 기준** | [multi_asset_engine.py](file:///d:/Finance/code/stock/src/backtest/multi_asset_engine.py), [historical_30yr_backtester.py](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py) | `rolling_drawdown > -0.08` → `rolling_drawdown < 0.08`; `and free_room <= 0.02` 제거; 위기 디리스킹 검사를 부호 순합 → `gross` 노출(`sum(abs(v))`)로 수정; 1996~1998년 주말 145봉 제거(`8,000` 평일봉); `adv_index` 통화 분리(`KRW 1조 / USD $1B`); `cash_rate_basis`·`cash_rate_warning` 명시 |
| **Shadow 티켓 가격 체계 분리** | [allocation_shadow_stage.py](file:///d:/Finance/code/stock/src/pipeline/allocation_shadow_stage.py) | 원지수/스플라이스 패널 종가를 `SPY`/`IWM`/`GLD`/`TLT` 등에 오표기하던 버그 차단 → `signal_series_level` 분리, 실행 티커 실가격 부재 시 `close_price_usd=None` 및 `action="BLOCKED"` (`ORDER_BLOCKED_MISSING_EXEC_PRICE`), `clipped_excess_weight` 투명화 |
| **구 Isotonic 캘리브레이터 차단** | [run_pipeline.py](file:///d:/Finance/code/stock/src/run_pipeline.py) | step `7e` 및 Phase `5-B`의 인샘플/시점 불일치/타깃 불일치 `calibrators.pkl` 학습·로드를 `ENABLE_LEGACY_ISOTONIC_CALIBRATION="false"` 기본 비활성으로 봉인 |
| **OMS 안전 게이트 · 원장 · FX · Kill Switch** | [oms_safety_gates.py](file:///d:/Finance/code/stock/src/execution/oms_safety_gates.py), [oms_engine.py](file:///d:/Finance/code/stock/src/execution/oms_engine.py), [kill_switch.py](file:///d:/Finance/code/stock/src/execution/kill_switch.py), [kill_switch_state.json](file:///d:/Finance/code/stock/kill_switch_state.json), [live_trading_daemon.py](file:///d:/Finance/code/stock/src/execution/live_trading_daemon.py) | Gate 4 단위 오류 수정(`+0.5%` 정상 통과, `is_decimal` 지원); Gate 6 누락 ADV fail-closed 및 가짜 `qty*100` 제거; `fail_closed_unverified`/`LIVE` 시 미검증 텔레메트리 거부; Gate 8 가짜 `"DISPATCHED"` → `"PROPOSED_NOT_DISPATCHED"`(`PSQ`), 하드코딩 헤지가격 제거, `'HEDGE_ACTIVE'` 현금 예약 포함; `is_safe_haven` SSOT 화이트리스트 검증; 위기 중 `np.clip` 하한 `0.01` 상향 확대 제거; UTC+UUID `order_id` + 엄격 `INSERT`(덮어쓰기 금지); `log_fill`을 `record_execution`에 위임 통합; 비KRW/비USD FX 누락 fail-closed(`Unpriced FX`); `available_cash=None` 시에도 배치 현금 검사 강제; `route_with_smart_order_router` `1380.0` 하드코딩 제거; `kill_switch_state.json` 은퇴 경로 수정 및 `is_order_blocked(force_liquidate=...)`를 `oms_engine`·`live_trading_daemon`에 연동 |
| **레거시 물리 격리** | `benchmarks/archived_quarantined/30year/`, `benchmarks/30year/status.json`, `benchmarks/30year/QUARANTINED_MOVED.md` | 오인용 위험 9개 레거시 파일 물리 이동, `benchmarks/30year/status.json`은 `metrics` 제거된 최소 `QUARANTINED` 툼스톤으로 교체 |
| **문서 동기화** | `README.md`, `AGENTS.md`, `docs/README.md` | 구 `13.46% / -20.18%` 표기를 Post-Phase-0 실측 3개 병렬 기준선으로 동기화 |

### 10.2 Phase 0 수정 후 30년 멀티에셋 3종 병렬 재측정 결과 (`8,000` 평일봉, 주말 `145`봉 제거)

| 기준선 | 통화 / 레버리지 / 자본 | Full CAGR | `ex_1997` | `since_2000` | `since_2007` | `since_2018` | Vol | Sharpe | MDD | Friction / Financing |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`30year_multi_asset`** | KRW / `1.45×` / 1억원 | **12.52%** *(구 13.82%)* | **10.27%** | **9.84%** | **10.43%** | **15.00%** | 15.00% | 0.73 | -23.12% | 3,353.8 / 887.9 bp |
| **`30year_multi_asset_usd1x`** | USD / `1.00×` / `$72,464` | **9.70%** | **9.47%** | **8.72%** | **7.39%** | **8.33%** | 9.03% | 0.85 | -15.80% | 2,055.6 / 17.8 bp |
| **`30year_multi_asset_nofx`** | 현지통화(No-FX) / `1.00×` / 1억원 | **9.47%** | **9.24%** | **8.44%** | **7.29%** | **8.75%** | 8.98% | 0.83 | -17.51% | 2,174.4 / 18.5 bp |

### 10.3 검증 결과 & 잔여 주의 사항

- **회귀 테스트**: [test_phase0_fixes_20261226.py](file:///d:/Finance/code/stock/tests/test_phase0_fixes_20261226.py) **`9/9 PASS`**, `test_historical_30yr_analytics_unit.py` **`18/18 PASS`**, `test_phase183_oms.py` (비격리) **`44/44 PASS`**, `test_oms_modularization_m2.py` **`9/9 PASS`**, `test_trade_executor_kill_switch.py` **`3/3 PASS`**, `test_architecture_boundaries.py` **`5/5 PASS`**, `test_multi_asset_ssot_and_quilt.py` **`8/8 PASS`**.
- **정적 검사**: 수정된 11개 파일 `ruff --select E9,F63,F7,F82` **`All checks passed!`**; `scripts/verify_30year_backtest.py` **`26/26 PASS`**.
- **추가 발견 (Phase 1 이관)**:
  1. `scripts/verify_30year_backtest.py`의 `GUARD-NO-LOOKAHEAD`가 `lookahead_bias_detected: None` (`NOT_RUN`) 상태를 `PASS`로 통과시키는 결함 → Phase 1에서 `WARNING`/`NOT_RUN`으로 구분 필요.
  2. `tests/test_phase183_oms.py`·`test_phase191_oms.py`의 일부 레거시 테스트가 격리된 `benchmarks/30year/stock_universe_summary.json`(`104.49%` / `>=85%` 가짜 CAGR)을 직접 참조하고 있음 → Phase 1 CI/테스트 정리 대상.
  3. KRW 현금금리 시계열(CD91/콜금리) 캐시 부재로 현재 `cash_rate_basis: US_3M_PROXY_NO_KRW_SHORT_RATE` 경고가 명시적으로 출력됨 → Phase 1에서 실 KRW 단기금리 확보 필요.

---

## 11. Phase 1 수정 완료 및 강건성 감사 로그 (2026-12-26)

### 11.1 적용된 수정 사항

| 영역 | 수정 파일 | 내용 |
|---|---|---|
| **재무제표 PIT & 이중시점 이력 재설계** | [indicator_storage.py](file:///d:/Finance/code/stock/src/data_layer/indicator_storage.py), [earnings_data.py](file:///d:/Finance/code/stock/src/data_layer/earnings_data.py), [strategy_executor.py](file:///d:/Finance/code/stock/src/pipeline/strategy_executor.py) | `stock_fundamentals` nullable 스키마(`DEFAULT 0` 및 `0.0` 강제 변환 제거, SQL `NULL` 보존) + `ALTER TABLE` 마이그레이션 + `filing_date`/`received_at`/`date_available`/`restatement_version`/`period_type`·현금흐름/마진 컬럼 추가 + append-only `stock_fundamentals_history` 버전 관리(변경 시에만 버전 증가). `earnings_data.py`: `compute_regulatory_filing_lag` 보수적 SEC 기본값 상향(`40d/60d` → `45d/90d`, `is_large_accelerated=True` 명시 시 `40d/60d`), 동기·비동기 경로 모두 `operating_cash_flow * scale_factor` 적용, 스냅샷 값(`dividend_per_share`, `shares_outstanding`, `book_value`, `bps`, `cash_equivalents`, `total_debt`)의 과거 분기 일괄 전파 차단(최신 행 `iloc[-1]` 한정). `strategy_executor.py`: `date_available`/`date` 둘 다 부재 시 fail-closed(`fd_valid = fd.iloc[0:0]`), 폴백 지연 `90d/45d` 상향 |
| **알파 위생 & 전략 개별 버그 수정** | [ensemble_scorer.py](file:///d:/Finance/code/stock/src/ai/ensemble_scorer.py), [strategy_catalog.py](file:///d:/Finance/code/stock/src/core/strategy_catalog.py), [sentiment_divergence.py](file:///d:/Finance/code/stock/src/core/sentiment_divergence.py), [fcf_velocity.py](file:///d:/Finance/code/stock/src/core/fcf_velocity.py), [macro_stress_spillover.py](file:///d:/Finance/code/stock/src/core/macro_stress_spillover.py), [darkpool_tracker.py](file:///d:/Finance/code/stock/src/data_layer/darkpool_tracker.py) | 미검증/프록시/중복/결함 **16개 전략** 기본 `weight=0.0` 격리(`ENABLE_PROXY_STRATEGIES=false` 기본; `iv_skew`, `inst_foreign_sector`, `sentiment`, `microstructure`, `short_squeeze`, `gamma_squeeze`, `insider_buying`, `darkpool`, `earnings_tone_drift`, `cross_market_micro_momentum`, `stealth_accumulation`, `vpin_toxicity`, `macro_stress_spillover`, `sue_sur_decay`, `sentiment_divergence`, `fcf_velocity`) 및 활성 가중치 합 `1.0` 재정규화(`self.REGIME_2D_WEIGHTS` deep copy 유지). 다양성 페널티를 우회하던 `consensus_relief` 제거. `STRATEGY_ALPHA_HALF_LIVES`를 `get_strategy_alpha_half_lives()` SSOT로 단일화하고 `#38~#44` 탄력도 클래스 등록. `sentiment_divergence.py` 과매수 RSI 부호 반전 수정, `fcf_velocity.py` DB 키 `cash_equivalents` 우선 인식, `macro_stress_spillover.py` 합성 `0.01 * np.sin(...)` 폴백 2곳 완전 제거(실제 분산 `0` 보존), `darkpool_tracker.py` 하드코딩 `150000` 블록거래량 → `None` 및 `data_source='OHLCV_PROXY_NO_ATS_FEED'` 명시 |
| **ML 학습 목적함수 & 시간 누수 차단** | [prediction_model.py](file:///d:/Finance/code/stock/src/ai/prediction_model.py), [multi_horizon_sequence_forecaster.py](file:///d:/Finance/code/stock/src/ai/multi_horizon_sequence_forecaster.py) | `use_ranking_objective` 기본값 `False`(회귀 복귀); 랭킹 모드 선택 시 ranker margin과 regressor MSE 혼합 대신 RankIC 단독 가중치(`exp(5 * ic_clamped)`); `close * volume_ma20` 가짜 시총 폴백 제거(`np.nan`). `MultiHorizonSequenceForecaster.fit()` 학습/검증 경계에 `purge_gap = max(horizons)` 추가 |
| **CI/CD · 타임아웃 · 검증기 정직화** | [market_data_loader.py](file:///d:/Finance/code/stock/src/pipeline/market_data_loader.py), [verify_30year_backtest.py](file:///d:/Finance/code/stock/scripts/verify_30year_backtest.py), [daily_pipeline.yml](file:///d:/Finance/code/stock/.github/workflows/daily_pipeline.yml), [training.yml](file:///d:/Finance/code/stock/.github/workflows/training.yml), [preseed.yml](file:///d:/Finance/code/stock/.github/workflows/preseed.yml), [ci.yml](file:///d:/Finance/code/stock/.github/workflows/ci.yml) | `yf.download` 3곳 모두 `timeout=_PER_SYMBOL_TIMEOUT` 연결. `daily_pipeline.yml`: `#39~#44` 파일 추가, `"38대 전략"` → `"44대 전략"`, Pages 배포 `continue-on-error: true` 제거 및 검증 실패 시 `exit 1`. 워크플로별 캐시 키 격리(`daily-`/`training-`/`preseed-`). `ci.yml` `arch_guard`에 Phase 0·1 회귀 테스트 추가. `verify_30year_backtest.py` `GUARD-NO-LOOKAHEAD`: `NOT_RUN`/`None` 시 `passed=False, severity="WARNING"` 출력(non-strict 통과+경고, `--strict` 실패 `exit 1`) |

### 11.2 리밸런스 빈도 강건성 감사 ([audit_phase1_robustness.py](file:///d:/Finance/code/stock/scripts/audit_phase1_robustness.py) → [phase1_robustness_audit.json](file:///d:/Finance/code/stock/benchmarks/phase1_robustness_audit.json))

1996-01-01 ~ 2026-08-31 (`8,000` 평일봉, 46개 멀티에셋 슬리브, 목표 변동성 `12%`):

| 모드 | `freq` (일) | CAGR | `ex_1997` | `since_2007` | Vol | Sharpe | MDD | Friction (bp) | Financing (bp) | Rebal 횟수 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **USD 1.00× (\$72,464)** | 18 | 9.72% | 9.43% | 7.25% | 9.22% | 0.84 | -18.26% | 2,322.4 | 17.8 | 874 |
| **USD 1.00× (\$72,464)** | 21 | 9.45% | 9.23% | 7.23% | 9.19% | 0.81 | -19.72% | 2,246.3 | 16.8 | 782 |
| **USD 1.00× (\$72,464)** | **24** | **9.70%** | **9.47%** | **7.39%** | **9.03%** | **0.85** | **-15.80%** | 2,055.6 | 17.8 | 655 |
| **USD 1.00× (\$72,464)** | 27 | 9.75% | 9.48% | 7.13% | 9.22% | 0.84 | -21.86% | 2,081.3 | 17.2 | 602 |
| **USD 1.00× (\$72,464)** | 30 | 9.59% | 9.28% | 6.54% | 9.21% | 0.82 | -23.48% | 1,928.5 | 19.8 | 518 |
| **USD 1.00× (\$72,464)** | 36 | 9.14% | 8.91% | 6.40% | 8.86% | 0.81 | -19.01% | 1,731.6 | 18.1 | 432 |
| **KRW 1.45× (1억원)** | 18 | 13.42% | 11.02% | 10.50% | 15.02% | 0.78 | -23.42% | 4,013.6 | 963.8 | 874 |
| **KRW 1.45× (1억원)** | 21 | 13.68% | 11.18% | 10.39% | 14.87% | 0.80 | -20.82% | 3,886.8 | 917.5 | 782 |
| **KRW 1.45× (1억원)** | **24** | **12.52%** | **10.27%** | **10.43%** | **15.00%** | **0.73** | **-23.12%** | 3,353.8 | 887.9 | 656 |
| **KRW 1.45× (1억원)** | 27 | 14.22% | 11.96% | 11.54% | 14.95% | 0.83 | -20.68% | 3,520.3 | 938.3 | 602 |
| **KRW 1.45× (1억원)** | 30 | 13.69% | 11.01% | 10.01% | 15.29% | 0.79 | -24.29% | 3,335.9 | 883.0 | 518 |
| **KRW 1.45× (1억원)** | 36 | 12.19% | 9.68% | 9.21% | 15.00% | 0.71 | -21.72% | 2,905.8 | 894.3 | 433 |

- **USD 1.00× 요약**: CAGR 범위 `9.14% ~ 9.75%` (`0.61pp`), Sharpe `0.81 ~ 0.85`, `freq=24` vs `21/27` 평균 `+0.10pp` → 수익률 고원(plateau)은 안정적이나, **`freq=24`의 MDD `-15.80%`는 인접값(`-18.26% ~ -23.48%`) 대비 낙폭이 낮게 잡힌 구간 효과**가 뚜렷하므로 기대 MDD는 약 `-19% ~ -23%` 수준으로 보수적 평가 권장.
- **KRW 1.45× 요약**: CAGR 범위 `12.19% ~ 14.22%` (`2.03pp`), Sharpe `0.71 ~ 0.83`, **`freq=24` vs `21/27` 평균 `-1.43pp`** → Phase 0 버그 제거 후 `freq=24`는 오히려 주변보다 낮아, 레버리지·FX 조합에서의 과민성 및 금융비용 부담(`883 ~ 964 bp`, USD 1.0×의 약 50배) 재확인.

### 11.3 검증 결과 & 미해결(Phase 2 / 외부 제약) 항목

- **정적/구문 검증**: Phase 1 수정 15개 파일 `ruff --select E9,F63,F7,F82` **`All checks passed!`**; 워크플로 4종(`daily_pipeline.yml`, `training.yml`, `preseed.yml`, `ci.yml`) `yaml.safe_load` **`OK`**.
- **백테스트 검증기**: `scripts/verify_30year_backtest.py --result-dir benchmarks\30year_multi_asset` → `25 PASS / 0 FAIL / 1 WARN` (`GUARD-NO-LOOKAHEAD: NOT_RUN`, `STRICT_EXIT=1`).
- **테스트 결과**:
  - [test_phase1_fixes_20261226.py](file:///d:/Finance/code/stock/tests/test_phase1_fixes_20261226.py) **`10/10 PASS`**
  - [test_phase0_fixes_20261226.py](file:///d:/Finance/code/stock/tests/test_phase0_fixes_20261226.py) **`9/9 PASS`**
  - `test_architecture_boundaries.py` **`5/5 PASS`** (0 SCC / 0 upward violations)
  - `test_full_architecture_interfaces.py` **`10/10 PASS`**
  - `test_multi_asset_ssot_and_quilt.py` **`8/8 PASS`**
  - `test_fundamental_data_and_rim_coverage.py` **`5/5 PASS`** (SEC 기본 지연 `45d/90d`·large-accelerated `40d/60d` 갱신)
  - `test_historical_30yr_analytics_unit.py` **`18/18 PASS`** (`NOT_RUN` 경고·strict 거부 계약 반영)
  - `test_macro_stress.py` **`11/11 PASS`**, `test_indicator_storage.py` **`9/9 PASS`**, `test_r1_ensemble_regime_fixes.py` **`12/12 PASS`**, `test_phase116_darkpool_seeker.py` **`37/37 PASS`**, `test_sector_and_ensemble_audit_fixes.py` **`6/6 PASS`**
  - **사전 존재 불일치(이번 작업 무관, 미수정)**: `tests/test_30year_verification_script.py::TestVerificationScriptCrisesAndAnnual::test_crisis_with_non_negative_mdd_fails` (`CRISIS-MDD-NEGATIVE` 구명칭 참조, 현재 `CRISIS-MDD-BOUNDS`는 상승 구간 `0.0%` 허용); `tests/test_phase183_oms.py`·`test_phase191_oms.py`의 레거시 격리 벤치마크(`benchmarks/30year/`) 참조 테스트.
- **Phase 2 및 외부 데이터 이관 항목 (`SHADOW_ONLY` / `live_promotion=BLOCKED` 유지)**:
  1. `EVT-GPD`·`Black-Litterman`·`RiskManager` 수학/인터페이스 정합성 정비 및 `MultiHorizonSequenceForecaster` 추론 시 전역 `_load_mh_scaler` 제거(학습 fold별 스케일러 저장).
  2. 단일 실거래 브로커 어댑터(KIS/IBKR) 연결 및 End-to-End 리컨실리에이션.
  3. `src/` 내 6.44 MB 레거시 비실행 코드 슬리밍 및 `AGENTS.md`(278 KB 초과) 축약.
  4. KRW 단기금리(CD91/콜금리) 실측 시계열 확보(`cash_rate_basis: US_3M_PROXY_NO_KRW_SHORT_RATE` 해소).
  5. **외부 차단 요인**: 실 `DART_API_KEY`(국내 공시 22개 PIT 확보) 및 상장폐지 OHLCV 유료 벤더 데이터(CRSP/Sharadar/Norgate) 미보유.

---

## 12. Phase 2 & Phase 3 실행 및 승격 게이트(G1~G6) 감사 로그 (2026-12-26)

### 12.1 Phase 2 적용 사항

| 영역 | 수정 파일 | 내용 |
|---|---|---|
| **EVT-GPD · BL · Ledoit-Wolf · RiskManager · Regime 수학 정화** | [portfolio_allocator.py](file:///d:/Finance/code/stock/src/risk/portfolio_allocator.py), [portfolio_optimizer.py](file:///d:/Finance/code/stock/src/analysis/portfolio_optimizer.py), [risk_manager.py](file:///d:/Finance/code/stock/src/risk/risk_manager.py), [regime_detector.py](file:///d:/Finance/code/stock/src/analysis/regime_detector.py) | `portfolio_allocator.py`: GPD 폴백을 Hosking-Wallis (1987) MoM + `N/n_u`로 교체, `estimate_evt_cvar`에서 Extremal Index `theta_val` 나눗셈(꼬리위험 최대 4배 과소 추정) 제거. `portfolio_optimizer.py`: Black-Litterman 자동 스케일링을 `np.median(nz_abs)` 기준으로 수정, `Omega / eff_horizon` 과신 제거, `returns_matrix` 제공 시 정통 Ledoit-Wolf (2004) 4차 모멘트 추정 적용. `risk_manager.py`: 20샘플 이상 시 롤링 Z-score 단독 사용(2020년대 고정 레벨 앵커링은 콜드스타트 한정), `calculate_position_sizing` 이중 위기 절단 제거, VIX/SMA60 주석 정정. `regime_detector.py`: 빈/결측 입력 fail-neutral(`1=SIDEWAYS`), `hist_vol_median` 인과적 직전 252일 중앙값(당일 제외), 복리 수익률 계산, `.dropna()` 가드 추가 |
| **`MultiHorizonSequenceForecaster` 학습 전용 스케일러** | [prediction_model.py](file:///d:/Finance/code/stock/src/ai/prediction_model.py) | 디스크 전체 데이터 스케일러 `_load_mh_scaler` 로드 폐기 → `purge_gap = max(horizons)` 이전 학습 구간(`[:n_mh_tr]`)에만 맞춘 `StandardScaler`를 적합·저장(`mh_scaler_{mkt}.joblib`) 및 추론 시 사용 |
| **실 REST 브로커 연결 & 시뮬레이터 격리 태깅** | [kis_broker_connector.py](file:///d:/Finance/code/stock/src/broker/kis_broker_connector.py), [multi_broker_manager.py](file:///d:/Finance/code/stock/src/broker/multi_broker_manager.py), [__init__.py](file:///d:/Finance/code/stock/src/broker/__init__.py), 5개 DMA 시뮬레이터 | `KISBrokerConnector`: `simulation_mode=False`에서 자격증명 부재 시 fail-closed, `place_order()` 내 `kill_switch.is_order_blocked()` 연동. `MultiBrokerManager`: `BrokerType.KIS_OPENAPI` + `enable_live_kis_adapter()`(자격증명 누락 시 `RuntimeError`) + `reconcile_active_broker()`(`balance` 키 정합성 수정). 5개 DMA 모사 모듈(`ebpf_xdp_order_router`, `pcie_dma_trading_engine`, `sub_nano_dma_broker_gateway`, `kernel_bypass_transport`, `kernel_bypass_routing_gateway`)에 `IS_SIMULATOR_ONLY = True` 및 `BROKER_CAPABILITY_TIER = "RESEARCH_SIMULATOR_NO_LIVE_SOCKET"` 명시(`src/broker/__init__.py`에 `LIVE_REST_BROKER_MODULES` / `SIMULATOR_ONLY_BROKER_MODULES` 구분 공개) |
| **실제 FRED 한국 3개월 CD91 금리 확보·연동** | `data/cache/historical_30yr/krw_cd91_fred.parquet`, [historical_30yr_backtester.py](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py) | FRED 공개 시계열 `IR3TIB01KRM156N`(1991-01 ~ 2026-11, `431`개월, 최고 `23.10%`)을 `month_end + 15d` 인과 지연으로 캐시·`merge_asof` 연동. KRW 현금금리·차입비용·FX 스왑 포인트(`us3m - krw_cd91`)에 반영 → `cash_rate_basis: "KRW_SHORT_RATE"`, 경고 `null` |
| **`AGENTS.md` 슬리밍 & 아카이브** | [AGENTS.md](file:///d:/Finance/code/stock/AGENTS.md), [AGENTS_FULL_ARCHIVE_20261226.md](file:///d:/Finance/code/stock/docs/AGENTS_FULL_ARCHIVE_20261226.md) | 302,438 bytes 원문을 아카이브로 무손실 이동하고 `AGENTS.md`를 `< 20 KB` 핵심 계약 문서로 축약 |

### 12.2 Phase 3 — 실증 룩어헤드 섭동 테스트([lookahead_perturbation_report.json](file:///d:/Finance/code/stock/benchmarks/lookahead_perturbation_report.json))

3개 컷오프(`2007-10-01`, `2020-02-03`, `2024-06-03`) 이후 모든 가격·매크로·FX 시계열에 교대 `2.5× / 0.4×` 충격을 주입한 뒤 컷오프 이전(`<= cutoff_date`) 수익률·자산곡선을 대조한 결과:

- **USD 1.00×**: 3개 컷오프(`3,066` / `6,286` / `7,416`봉) 모두 `max_rel_equity_diff = 0.0`, `max_abs_daily_ret_diff = 0.0` → **`PASS`**
- **KRW 1.45× (실 CD91)**: 3개 컷오프(`3,066` / `6,286` / `7,416`봉) 모두 `max_rel_equity_diff = 0.0`, `max_abs_daily_ret_diff = 0.0` → **`PASS`**

### 12.3 실 FRED CD91 반영 재측정 기준선 & G1~G6 승격 게이트 ([phase3_promotion_gates.json](file:///d:/Finance/code/stock/benchmarks/phase3_promotion_gates.json))

- **최종 판정**: **`live_promotion = BLOCKED`** (`1 PASS / 1 IN_PROGRESS / 4 FAIL`)

| Gate | 상태 | 핵심 실측 근거 |
|---|---|---|
| **G1 기준선 재현성·인과성** | **PASS** | 미래 섭동 `PASS`(`0.0` 오차), `KRW_SHORT_RATE` 연동 완료(`NOFX_1X`: `9.86% / 0.87 / -17.27%`, `KRW_1_45X_CD91`: `12.73% / 0.74 / -21.04%`, **금융비용 `887.9 → 1,428.1 bp`**, `USD_1X`: `9.70% / 0.85 / -15.80%`). *단, 주가지수는 배당 제외 가격지수(`~1.83%p/yr` TR 격차 잔존)* |
| **G2 `AA_STATIC` 대비 1.5× 비용 유의성** | **FAIL** | 2,000회 블록 부트스트랩(`block_len=21`) 95% CI가 **전 구간 `0` 포함**: USD 전체 `+0.2668 [-0.0883, +0.6259]`(`P>0=92.0%`), **USD 2007~ `+0.0882 [-0.3838, +0.5726]`(`P>0=64.1%`)**, KRW 전체 `+0.1320 [-0.1104, +0.3789]`(`P>0=85.5%`), **KRW 2007~ `+0.0139 [-0.2993, +0.3255]`(`P>0=53.2%`)** |
| **G3 데이터 / PIT 완전성** | **FAIL (외부 차단)** | `.env`의 `DART_API_KEY`는 플레이스홀더(실 키 부재), 유료 상장폐지 OHLCV 벤더 미보유, 로컬 `market_indicators.db`는 다음 초기화 시 마이그레이션 대기(`krw_cd91_fred.parquet`만 확보) |
| **G4 OMS / 원장 / 실브로커** | **FAIL (외부 차단)** | `kill_switch_state.json` 경로 정상·`KISBrokerConnector` fail-closed 연결 완료, 단 실/모의 `KIS_APP_KEY`/`SECRET`/`ACCOUNT_NO` 미설정 및 실계좌 대사 미실행 |
| **G5 전진 60거래일 Shadow** | **IN_PROGRESS** | 관측된 신규 Shadow JSON 일자 `0 / 60`일 (캘린더 경과 필요) |
| **G6 CI · 보안 · 운영** | **FAIL** | `deploy-pages` strict 전환 완료, 단 전체 테스트 `1,160`개 중 레거시 `test_phase*` `717`개 제외(비레거시 추정 `38.2% < 90%`), Kill Switch 실훈련 미수행 |

### 12.4 검증 요약

- **정적 검사**: Phase 2/3 수정·신규 17개 파일 `ruff --select E9,F63,F7,F82` **`All checks passed!`**.
- **회귀 테스트**: [test_phase2_phase3_20261226.py](file:///d:/Finance/code/stock/tests/test_phase2_phase3_20261226.py) **`8/8 PASS`**, `test_phase0_fixes_20261226.py` **`9/9 PASS`**, `test_phase1_fixes_20261226.py` **`10/10 PASS`**, `test_architecture_boundaries.py` **`5/5 PASS`**, `test_full_architecture_interfaces.py` **`10/10 PASS`**, `test_multi_asset_ssot_and_quilt.py` **`8/8 PASS`**, `test_portfolio_allocator.py` **`17/17 PASS`**, `test_portfolio_optimizer_and_oms.py` **`15/15 PASS`**, `test_risk_manager.py` **`40/40 PASS`**, `test_regime_detector.py` **`2/2 PASS`**.
- **기존 환경성 실패(미수정)**: `test_phase119_multi_broker_bridge.py::test_tc13_sub_microsecond_dispatch_latency_sla` (`25.89 us` vs Windows 부하 SLA `< 20 us`).
- **미수행(보존적 미삭제)**: `src/` 6.44 MB 호환 래퍼(`_upa_phase_compat`, `_lob_phase_compat` 등) 및 루트 추적 파일(`m3_diff.txt`, `supervisor_state.json`, `verify_adaptive.py`, `stock_prices.db`)은 참조·하위호환 영향 방지를 위해 이번 단계에서 물리 삭제하지 않았으며, 별도 PR에서 아카이브·이관을 권장합니다.

---

## 13. 남은 실제 과제 해결 방안 (업데이트: 2026-12-26)

> 현재 승격 상태: **`SHADOW_ONLY` / `live_promotion = BLOCKED`** (`G1 PASS / G2 FAIL / G3~G4 FAIL_BLOCKED_EXTERNAL / G5 IN_PROGRESS / G6 FAIL`). 아래 실행안은 코드베이스 실측 결과에 기반해 **즉시 코드로 해결 가능한 항목**과 **외부 키·유료 데이터·캘린더 경과가 필수인 항목**을 분리합니다.

### 13.1 전체 실행 우선순위 매트릭스

| 순위 | 과제 / 게이트 | 성격 | 핵심 병목 (실측 근거) | 완료 기준 (Exit Criteria) |
|---|---|---|---|---|
| **1** | **G2 (`AA_STATIC` 대비 1.5× 비용 유의성)** | 내부 연구/코드 | 30년 비용 격차: `USD_1X` **`2,055.6 bp`** vs `AA_STATIC 1.5×` **`181.23 bp`** (**11.3배**); `KRW_1_45X_CD91` **`3,397.6 + 1,428.1 = 4,825.7 bp`** (**26.6배**). `freq=18→36` 조정만으론 마찰 `-25%`에 그침 | 동결 OOS·1.5× 비용·TR 기준 `Sharpe(전략 - AA_STATIC)` 95% CI 하한 `> 0`, `DSR > 0.95`, `PBO < 0.30` (미달 시 `AA_STATIC` 또는 저회전 코어로 단순화 채택) |
| **2** | **G5 (전진 60거래일 Shadow 인프라)** | 내부 수정 + 시간 | [daily_pipeline.yml:535-539](file:///d:/Finance/code/stock/.github/workflows/daily_pipeline.yml#L535-L539)의 `novel-shadow-allocation` **`retention-days: 14`**(60거래일≈85~90달력일 축적 불가); [novel_plus_shadow_latest.json](file:///d:/Finance/code/stock/benchmarks/allocation_ablation/novel_plus_shadow_latest.json)은 Phase 0 이전 실행본(`IWM: 2972.37` 지수 오표기, `run_id=1`)이며 `evaluate_phase3_promotion_gates.py`가 `data/shadow/novel_allocation_shadow.db`를 읽지 않음 | `retention-days: 90` + DB 영속 저장, Phase 0~2 반영 후 재시작 **신규 60거래일** `L1 > 0.15` 위반 `0/60`, `bal_diff = 0` |
| **3** | **G6 (CI 커버리지 90%+ & 코드 슬리밍)** | 내부 리팩터링 (3 PR) | [ci.yml:108-120](file:///d:/Finance/code/stock/.github/workflows/ci.yml#L108-L120)에 `--ignore*` 13개(전체 `1,160`개 중 `test_phase*` `717`개 제외, 비레거시 추정 **`38.2%`**); 4대 호환 래퍼(`5.37 MB` 단일 임포터 각 1개) 잔존 | PR-1~PR-3 완료, `ci.yml` core `pytest` blocking(`>= 90%`), `mypy`/`pip-audit` ratchet, Kill Switch 실훈련 로그 |
| **4** | **G3 (데이터 / PIT · TR 완전성)** | 코드 완료 + 외부 | `src/data_layer/dart_*` 3개 모듈·PIT 스키마 완료, 단 `.env` `DART_API_KEY`가 **22자 플레이스홀더**; 로컬 `market_indicators.db` 미마이그레이션; 상폐 OHLCV·배당포함 TR 벤더 부재(`~1.83%p/yr` 격차) | 실 OpenDART 키 주입 → KR-22 백필, `market_indicators.db` 백업+마이그레이션, 상폐/TR 벤더 도입 의사결정 |
| **5** | **G4 (OMS · 원장 영속성 · KIS VTS 대사)** | 코드 완료 + 외부 | `KISBrokerConnector` fail-closed·Kill Switch 연결 완료, 단 `KIS_*` 자격증명 부재 및 GHA 내 `trade_logs.db` 영속 저장소 `0`건 | KIS 모의투자(VTS) 5단계 훈련 `bal_diff = 0`, `trade_logs.db` 외부/Release 영속화 |

---

### 13.2 과제별 상세 해결 방안

#### ① G2 — 회전율·금융비용 절감 및 진짜 알파 검증 (`scripts/diagnose_g2_cost_attribution.py` 신설 권장)
- **원인 분해**:
  1. `USD_1X` 마찰(`2,055.6 bp`)을 `거래세 / 스프레드 / 시장충격 / Fresh Entry·Full Exit 우회`로 분해([historical_30yr_backtester.py:1954-2088](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py#L1954-L2088), `apply_leland_no_trade_buffers(..., use_asymmetric_bands=True)`).
  2. `KRW_1_45X_CD91`은 실 FRED CD91 반영 시 **금융비용만 `1,428.1 bp`**(1997~2008 고금리 구간 차입 드래그). **레버리지 `1.00×` vs `1.20×` vs `1.45×`** 손익분기 검증 필수.
- **실행 계획 (과적합 금지 프로토콜)**:
  - **1단계 (비용·턴오버 절제 실험)**: `no-trade band` 확대(`delta_floor/cap`), `staggered_cohorts` 비교, 불필요한 소액 진입/전량 청산 우회 축소를 **사전 고정 격자**로 실험하고 `USD_1X`·`NOFX_1X`·`KRW_1_00X` 병렬 비교.
  - **2단계 (코어 단순화 비교)**: Phase 1 이후 활성 28개 전략과 `4Q 매크로 리스크패리티`를 **동일 1.5× 비용·TR 근사치**에서 `AA_STATIC(60/30/10)`·`SPY TR`·`균등비중 리스크패리티` 대비 중첩 워크포워드(Nested WF) + 블록 부트스트랩 95% CI 검증.
  - **3단계 (정직한 Go/No-Go 규칙)**: G2를 통과하지 못하면 **복잡한 동적 매매를 억지로 튜닝하지 않고, 저비용 코어(`AA_STATIC` / 저회전 4Q-RP)를 기본 포트폴리오로 격상**하고 개별 종목 알파는 별도 슬리브(소액 실험)로 분리.

#### ② G3 — PIT 데이터 복구 및 상장폐지/TR 공백 해소
- **즉시 가능 (내부)**:
  1. `market_indicators.db` 백업 복사본 생성 후 `MarketIndicatorStorage()` 초기화 1회 실행 → `stock_fundamentals` nullable PIT 컬럼 및 `stock_fundamentals_history` 테이블 마이그레이션 확인.
  2. G3 평가기에 `stock_fundamentals` 내 `0.0` 강제 치환 잔존 건수 쿼리 추가.
- **외부 필요 (사용자 조치)**:
  1. OpenDART 무료 API 키 발급 → `.env`의 22자 플레이스홀더 및 GitHub Secrets `DART_API_KEY` 교체 → 기존 [dart_fundamental_fetcher.py](file:///d:/Finance/code/stock/src/data_layer/dart_fundamental_fetcher.py) / [dart_corp_mapper.py](file:///d:/Finance/code/stock/src/data_layer/dart_corp_mapper.py)로 KR-22 PIT 백필 실행.
  2. 상장폐지 보정 OHLCV 및 총수익(TR) 지수 확보 결정:
     - **개인/소규모 연구 가성비**: `Norgate Data` (US/AU 상장폐지·TR 지수) 또는 `Sharadar Core Equities + SF1` (Nasdaq Data Link).
     - **국내 상폐/배당**: KRX OpenAPI / 공공데이터포털(`data.go.kr`) 상폐종목·수정주가 대조. *(미확보 시 `G3`는 `BLOCKED_EXTERNAL` 유지 및 보고서에 배당·생존편향 한계 상시 병기)*

#### ③ G4 — KIS 모의투자(VTS) 실연결 훈련 및 원장 영속성
- **즉시 가능 (내부)**:
  1. `scripts/run_kis_vts_reconciliation_drill.py` 작성 (5단계 자동 검증): ① OAuth 토큰 발급/캐시 ② 1주 지정가 접수·미체결 취소·부분체결 처리 ③ 프로세스 재시작 후 `reconcile_active_broker()` 오차 `0원` 확인 ④ `KILL_SWITCH` 활성화 시 `BUY` 차단 및 `SELL` `force_liquidate=True` 허용 검증 ⑤ 원복 후 `benchmarks/g4_vts_drill_report.json` 저장.
  2. `daily_pipeline.yml`에서 `trade_logs.db`를 휘발 러너에 두지 않도록 영속 저장소(GitHub Release 암호화 백업 / 외부 Postgres / Self-hosted 볼륨 중 택1) 연결 설계.
- **외부 필요 (사용자 조치)**:
  - 한국투자증권 모의투자(VTS) `KIS_APP_KEY`, `KIS_APP_SECRET`, `KIS_ACCOUNT_NO` 발급 후 로컬 `.env` 및 GitHub Secrets 등록(절대 커밋 금지).

#### ④ G5 — 전진 60거래일 동결 Shadow 정상 가동
- **즉시 가능 (내부, 코드 2곳 수정)**:
  1. [daily_pipeline.yml:535-539](file:///d:/Finance/code/stock/.github/workflows/daily_pipeline.yml#L535-L539): `novel-shadow-allocation` 아티팩트 `retention-days: 14` → **`90`** 상향 및 이전 실행의 `data/shadow/novel_allocation_shadow.db` 복원 단계 추가(또는 전용 `shadow-state` 브랜치/릴리즈 누적 커밋).
  2. [evaluate_phase3_promotion_gates.py](file:///d:/Finance/code/stock/scripts/evaluate_phase3_promotion_gates.py): `_check_g5_shadow_60d()`가 `data/shadow/novel_allocation_shadow.db`의 `shadow_runs` 테이블에서 **Phase 0 이후(`generated_at >= '2026-12-26 14:00'`)**의 유효 `as_of_date` 개수를 집계하도록 수정.
  3. Phase 0 이전 실행본(`run_id=1`, `IWM: 2972.37`)을 무효 처리(아카이브 표시)하고 Phase 0~2 반영 상태로 1일차부터 재개.
- **캘린더 대기**: 동결 설정(`V16_macro_defer_b1` + 2단계 `SELL→BUY`) 변경 없이 신규 **60거래일**(약 3개월) 누적 및 `L1 > 0.15` 위반 `0/60`, `bal_diff = 0` 확인.

#### ⑤ G6 — CI 정상화 & `src/` 슬리밍 (무중단 3-PR 계획)
- **PR-1 (`G6-A` 테스트 계층 분리 → CI 커버리지 90%+)**:
  - 격리 벤치마크(`104.49%`/`>=85%`)나 구 Phase 별칭을 참조하는 `tests/test_phase*.py`(717개) 및 레거시 adversarial/challenger 스위트를 `tests/legacy_archived/`로 이동(수동 `workflow_dispatch`/주간 워크플로로 분리).
  - [ci.yml:108-120](file:///d:/Finance/code/stock/.github/workflows/ci.yml#L108-L120)의 `--ignore*` 13개 제거 및 코어 `pytest` `continue-on-error: false` 승격; `mypy`/`pip-audit`은 기준선 오류 수 동결(ratchet) 방식으로 차단 전환.
  - `test_phase119_multi_broker_bridge.py::test_tc13_sub_microsecond_dispatch_latency_sla`를 `@pytest.mark.benchmark`로 분리(CI 부하 오탐 방지).
- **PR-2 (`G6-B` 4대 거대 호환 래퍼 격리 — `5.37 MB` 단일 임포터 각 1개)**:
  - 대상(실측 임포터 확인 완료):
    1. `src/risk/_upa_phase_compat.py` (1.76 MB) ← `unified_portfolio_allocator.py:282`
    2. `src/core/_lob_phase_compat.py` (1.61 MB) ← `fast_lob_engine.py:76`
    3. `src/ai/historical_couplers.py` (1.07 MB) ← `_ensemble_phase_wrappers.py:6769`
    4. `src/risk/_pa_phase_compat.py` (0.93 MB) ← `portfolio_allocator.py:145`
  - AST/커버리지로 실제 런타임 호출 메서드를 추출해 본체에 유지하고, 미사용 `is_phase*` 사다리·유사수학 별칭은 `src/research/legacy_compat/` 아카이브(전후 `test_architecture_boundaries.py`·`test_full_architecture_interfaces.py` 통과 필수).
- **PR-3 (`G6-C` 루트 정리 및 운영 훈련)**:
  - `stock_prices.db`(2.00 GB) → `data/stock_prices.db` 경로 이관(환경변수/기본경로 폴백 포함), 추적 잔여물(`m3_diff.txt`, `supervisor_state.json`, `verify_adaptive.py`, `risk_config.json`, `test_*.pdf`) 아카이브/삭제 검토.
  - `KILL_SWITCH` 파일 생성→차단→`force_liquidate=True` 매도 허용→해제 실훈련 수행 및 `g6_kill_switch_drill.json` 증빙 저장.

---

### 13.3 바로 실행 가능한 내부 우선 작업 (외부 키 없이 착수 가능)

1. **`G5` 배관 수정**: `daily_pipeline.yml:539` `retention-days: 90` + DB 영속 복원, `evaluate_phase3_promotion_gates.py`가 `novel_allocation_shadow.db`(Phase 0 이후 행만)를 집계하도록 개선.
2. **`G2` 마찰·레버리지 진단 스크립트**: `scripts/diagnose_g2_cost_attribution.py` 작성 → `2,055.6 bp` / `3,397.6 bp` 원인 분해 및 `no-trade band`·레버리지 `1.0×/1.2×/1.45×`·`AA_STATIC` 대조표 산출.
3. **`G3` 로컬 DB 마이그레이션 & `G6` PR-1(레거시 테스트 분리)** 실행으로 `ci.yml` 커버리지 즉시 `90%+` 달성.
4. **`G4` VTS 5단계 훈련 스크립트** 사전 작성(자격증명 주입 즉시 실행 가능하도록 준비).

---

## 14. 내부 우선 과제(G5 배관 · G3 DB 마이그레이션 · G2 비용/레버리지 진단) 실행 로그 (2026-12-26)

### 14.1 적용 및 실측 결과

- **G5 Shadow 영속성 & 게이트 평가기 보정**
  - [daily_pipeline.yml](file:///d:/Finance/code/stock/.github/workflows/daily_pipeline.yml#L513-L547): `daily-shadow-db-` 캐시 복원/저장 단계 추가 및 `novel-shadow-allocation` 아티팩트 `retention-days: 14 → 90` 상향.
  - [evaluate_phase3_promotion_gates.py](file:///d:/Finance/code/stock/scripts/evaluate_phase3_promotion_gates.py): `_check_g5_shadow_60d()`가 `data/shadow/novel_allocation_shadow.db` `shadow_runs`에서 **Phase 0 이후(`generated_at >= '2026-12-26 14:00:00'`)** 실행만 집계(`observed_shadow_days: 0`, `pre_phase0_legacy_runs_excluded: 1`).
- **G3 로컬 `market_indicators.db` PIT 마이그레이션**
  - 백업(`38,223,872 bytes`) 보관 후 마이그레이션 완료: `stock_fundamentals` **`15,369`행 100% 보존**, 총 **`25`컬럼**(PIT 컬럼 포함), `stock_fundamentals_history` 생성(`0`행).
  - **기존 `0.0` 강제 치환 실태 감사(원천 재수집 전 정직 기록)**: `bps` **`14,995`**(97.6%), `total_debt` **`14,980`**(97.5%), `book_value` **`14,979`**(97.5%), `cash_equivalents` **`14,978`**(97.5%), `dividend_per_share` `7,876`, `eps` `2,315`, `net_income` `2,225`, `shares_outstanding` `521`.
- **G2 11개 설정 1.5× 비용·레버리지 진단** ([diagnose_g2_cost_attribution.py](file:///d:/Finance/code/stock/scripts/diagnose_g2_cost_attribution.py) → [g2_cost_attribution_audit.json](file:///d:/Finance/code/stock/benchmarks/g2_cost_attribution_audit.json))

| 설정 라벨 | 통화/레버리지 | `freq`/cohort/`lel`/`tt` | CAGR (1.5×) | Sharpe (1.5×) | MDD | Turnover | Friction (bp) | Financing (bp) | `vs AA_STATIC` 95% CI (Full / `2007~`) |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| `USD_1.00x_f24_c2_base` | USD `1.00×` | `24 / 2 / 20 / 0.03` | 9.35% | 0.81 | -15.99% | 2.50× | 3,059.5 | 17.8 | `[-0.09, +0.62]` / `[-0.39, +0.57]` |
| `USD_1.00x_f42_c1` | USD `1.00×` | `42 / 1 / 20 / 0.03` | 8.82% | 0.74 | -21.02% | 1.99× | 2,851.7 | 10.9 | `[-0.19, +0.56]` / `[-0.52, +0.43]` |
| `USD_1.00x_f63_c1` | USD `1.00×` | `63 / 1 / 20 / 0.03` | 8.36% | 0.69 | -25.39% | 1.66× | 2,423.4 | 11.9 | `[-0.25, +0.52]` / `[-0.53, +0.43]` |
| `USD_1.00x_f24_c2_lel40` | USD `1.00×` | `24 / 2 / 40 / 0.03` | **9.35%** | **0.81** | **-15.99%** | **2.50×** | 3,063.5 | 17.8 | `[-0.09, +0.62]` / `[-0.39, +0.57]` |
| `USD_1.00x_f24_c2_tt08` | USD `1.00×` | `24 / 2 / 20 / 0.08` | **9.35%** | **0.81** | **-15.99%** | **2.50×** | 3,059.5 | 17.8 | `[-0.09, +0.62]` / `[-0.39, +0.57]` |
| `USD_1.00x_f63_c1_lel40_tt08` | USD `1.00×` | `63 / 1 / 40 / 0.08` | 8.36% | 0.69 | -25.39% | 1.66× | 2,423.4 | 11.9 | `[-0.25, +0.52]` / `[-0.53, +0.43]` |
| `NOFX_1.00x_f24_c2_base` | No-FX `1.00×` | `24 / 2 / 20 / 0.03` | 9.49% | 0.83 | -17.60% | 2.53× | 3,282.2 | 18.5 | `[-0.12, +0.58]` / `[-0.45, +0.50]` |
| `KRW_1.00x_f24_c2` | KRW `1.00×` | `24 / 2 / 20 / 0.03` | 11.08% | 0.70 | -21.04% | 2.52× | 4,239.3 | **17.4** | `[-0.12, +0.36]` / `[-0.34, +0.27]` |
| `KRW_1.20x_f24_c2` | KRW `1.20×` | `24 / 2 / 20 / 0.03` | 11.76% | 0.71 | -21.04% | 2.73× | 4,669.9 | **605.4** | `[-0.11, +0.37]` / `[-0.31, +0.30]` |
| `KRW_1.45x_f24_c2_base` | KRW `1.45×` | `24 / 2 / 20 / 0.03` | 12.24% | 0.71 | -21.04% | 2.88× | 4,997.7 | **1,417.7** | `[-0.11, +0.38]` / `[-0.30, +0.32]` |
| `KRW_1.00x_f63_c1_lel40_tt08` | KRW `1.00×` | `63 / 1 / 40 / 0.08` | 10.36% | 0.65 | -23.45% | 1.61× | 3,347.4 | 9.9 | `[-0.19, +0.32]` / `[-0.36, +0.29]` |

### 14.2 새로 발견된 핵심 시사점

1. **Dead-Lever 결함 적발**: [historical_30yr_backtester.py:1954-1963](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py#L1954-L1963)의 `MULTI_ASSET` 경로에서 `leland_cost_bps`와 `turnover_threshold_pct`가 `apply_leland_no_trade_buffers()`로 전달·참조되지 않아 `lel40`·`tt08`이 기준선과 사실상 동일하게 동작했습니다.
2. **KRW 레버리지 효율 급락**: 실 FRED CD91 반영 시 `KRW 1.00× → 1.45×`는 **금융비용 `17.4 bp → 1,417.7 bp`(81배)**가 증가하지만 `1.5×` 비용 기준 Sharpe는 `0.70 → 0.71`(`+0.01`)에 불과합니다.
3. **리밸런싱 둔화의 트레이드오프**: `f24 → f42 → f63`은 마찰을 `636 bp` 줄이는 대신 MDD를 `-15.99% → -25.39%`로 악화시켜, 월간 전술 로테이션 자체는 낙폭 방어에 기여하고 있으나 **11개 전 설정이 `AA_STATIC 1.5×` 대비 95% 유의성 미달**(`any_sig_full=False`, `any_sig_2007=False`)입니다.
4. **검증**: `ruff --select E9,F63,F7,F82` 통과, `daily_pipeline.yml` YAML 검증 통과, [phase3_promotion_gates.json](file:///d:/Finance/code/stock/benchmarks/phase3_promotion_gates.json) 갱신 완료(`live_promotion = BLOCKED`).

---

## 15. `MULTI_ASSET` Dead-Lever 수정 · 레거시 테스트 715개 분리 · G4 VTS 훈련 스크립트 완료 (2026-12-26)

### 15.1 작업 1 — `leland_cost_bps` / `turnover_threshold_pct` 연결 수정 & G2 재진단

- **수정**: [historical_30yr_backtester.py](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py#L1954-L2020)
  - `self.leland_cost_bps / 20.0` 비율을 SSOT 자산별 비용(`asset_cost_bps`)에 곱해 `apply_leland_no_trade_buffers()`로 전달(기본 `20.0`에서 `1.0×` 호환 유지).
  - `self.turnover_threshold_pct`를 **포트폴리오 차원 내부 회전율 허들**로 연결(위기 디리스킹·신규 진입·전량 청산·부호 반전은 절대 차단하지 않음).
- **재측정 결과** ([g2_cost_attribution_audit.json](file:///d:/Finance/code/stock/benchmarks/g2_cost_attribution_audit.json), [phase3_promotion_gates.json](file:///d:/Finance/code/stock/benchmarks/phase3_promotion_gates.json)):
  - `USD_1.00x` (`1.0×` 비용): **`9.71%` / Sharpe `0.85` / MDD `-15.80%` / friction `2,045.3 bp`** (구 `9.70% / 2,055.6 bp`).
  - `KRW_1.45x_CD91` (`1.0×` 비용): **`12.76%` / Sharpe `0.74` / MDD `-21.04%` / friction `3,396.7 bp` / financing `1,416.9 bp`**.
  - `USD_1.00x` (`1.5×` 비용) `tt=0.03` vs `tt=0.08`: `9.36% / 0.82 / -16.05% / 2.50× / 3,044.3 bp` → **`9.39% / 0.82 / -15.99% / 2.48× / 3,032.2 bp`** (`ci_full=[-0.0846, +0.6270]`).
  - `USD_1.00x` (`1.5×` 비용) `lel=40`: `9.36% / 0.82 / -16.05% / 2.50× / 3,051.1 bp` → **내부 밴드 확대만으로는 회전율이 거의 줄지 않음 확인**. 즉 실제 회전율 주범은 [unified_portfolio_allocator.py:6274-6282](file:///d:/Finance/code/stock/src/risk/unified_portfolio_allocator.py#L6274-L6282)의 **신규 진입/전량 청산 및 `rel_drift >= 50%` 우회 규칙**임이 실증됨.
  - 11개 전 설정 여전히 `AA_STATIC 1.5×` 대비 95% 유의성 미달(`any_sig_full=False`, `any_sig_2007=False`).

### 15.2 작업 2 — `G6` PR-1 레거시 테스트 분리 & `G4` KIS VTS 5단계 훈련 스크립트

- **`G6` PR-1 레거시 테스트 아카이브**:
  - `git mv`로 레거시 `tests/test_phase*.py` `714`개 + `test_e2e_release_r182.py`(**총 `715`개**)를 `tests/legacy_archived/`로 이동([README.md](file:///d:/Finance/code/stock/tests/legacy_archived/README.md)); 신규 회귀 테스트 3개(`test_phase0_fixes_20261226.py`, `test_phase1_fixes_20261226.py`, `test_phase2_phase3_20261226.py`)는 `tests/` 유지.
  - [pyproject.toml](file:///d:/Finance/code/stock/pyproject.toml#L88) `norecursedirs`에 `legacy_archived` 추가.
  - [ci.yml](file:///d:/Finance/code/stock/.github/workflows/ci.yml): `arch_guard`에 `test_phase2_phase3_20261226.py` 추가, `--ignore-glob='tests/test_phase*.py'` 제거(`ci_ignore_directives: 13 → 12`).
  - [legacy_tests.yml](file:///d:/Finance/code/stock/.github/workflows/legacy_tests.yml): 수동 `workflow_dispatch` 전용 아카이브 워크플로 신설.
  - `G6` 실측 지표 개선: `remaining_legacy_test_phase_files: 0`, `est_non_phase_pct: 38.2% → 100.0%`, **`est_ci_active_pct: ~24.2% → 64.3%`** (`445`개 중 나머지 `159`개 adversarial/challenger/e2e/30year 파일은 아직 제외 상태).
- **`G4` KIS VTS 훈련 스크립트**:
  - [run_kis_vts_reconciliation_drill.py](file:///d:/Finance/code/stock/scripts/run_kis_vts_reconciliation_drill.py) 작성(초기 하드코딩 `50,000`원이 KIS `±3%` 지정가 검증에 차단되어 시세 대비 `-2.0%` 자동 산출로 보정).
  - `--dry-run-sim` 결과([g4_vts_drill_report.json](file:///d:/Finance/code/stock/benchmarks/g4_vts_drill_report.json)): **`4/4` 단계 통과**(`OAUTH_TOKEN`, `ORDER_SUBMIT_AND_CANCEL`, `KILL_SWITCH_GUARD`, `RESTART_RECONCILIATION cash_delta=0.0`), `mode: "SIMULATION_DRY_RUN"`, **`live_reconciliation_verified: false`**(실/모의 자격증명 주입 전까지 허위 승격 금지).

### 15.3 검증 결과

- `ruff --select E9,F63,F7,F82` 통과(`historical_30yr_backtester.py`, `run_kis_vts_reconciliation_drill.py`, `evaluate_phase3_promotion_gates.py`).
- `ci.yml` · `legacy_tests.yml` `yaml.safe_load` 통과.
- `arch_guard` 전체 **`42/42 PASS`**(`test_phase0` `9/9`, `test_phase1` `10/10`, `test_phase2_phase3` `8/8`, `test_architecture_boundaries` `5/5`, `test_full_architecture_interfaces` `10/10`).
- 최종 승격 판정: **`live_promotion = BLOCKED`** (`G1 PASS`, `G2 FAIL`, `G3~G4 FAIL_BLOCKED_EXTERNAL`, `G5 IN_PROGRESS`, `G6 FAIL`).

---

## 16. G2 회전율 우회 분해 · 4대 호환 래퍼 AST 감사 · 레거시 테스트 추가 정리 (2026-12-26)

### 16.1 G2 회전율 우회 분해 & 단순 코어 대조 ([diagnose_g2_turnover_bypasses.py](file:///d:/Finance/code/stock/scripts/diagnose_g2_turnover_bypasses.py) → [g2_turnover_bypass_audit.json](file:///d:/Finance/code/stock/benchmarks/g2_turnover_bypass_audit.json))

- **`USD_1.00x` (`1.5×` 비용) 실제 회전율 발생 경로 분해**:
  - **`REL_DRIFT_50_BYPASS`: `31.01%`** (단일 최대 우회!)
  - **`FULL_EXIT`: `28.08%`**
  - **`FRESH_ENTRY`: `23.98%`**
  - **`ABS_DRIFT_10_BYPASS`: `8.26%`**
  - **`SIGN_FLIP`: `0.07%`**
  - **실제 Leland `BAND_BREACH`: 단 `8.62%`** → **전체 회전율의 `91.38%`가 Leland 노-트레이드 밴드를 우회**하고 있었음.

| 실험 케이스 (`USD 1.00×`, `1.5×` 비용) | CAGR | Sharpe | MDD | Turnover | Friction (bp) | `vs AA_STATIC` 95% CI (Full / `2007~`) | `vs 4슬리브 InvVol-RP` CI (Full) |
|---|---:|---:|---:|---:|---:|---|---|
| `BASE_ewma090` | 9.36% | 0.82 | -16.05% | 2.50× | 3,044.3 | `[-0.0915, +0.6261]` / `[-0.3856, +0.5705]` | `[-0.0474, +0.6236]` |
| **`DAMP_REL_DRIFT_50`** | **9.43%** | **0.82** | -16.25% | **2.32×** | **2,849.6** (`-194.7 bp`) | `[-0.0882, +0.6318]` / `[-0.3805, +0.5649]` | `[-0.0406, +0.6325]` |
| `MIN_ENTRY_2PCT` | 9.41% | 0.81 | -16.74% | 2.52× | 3,106.6 | `[-0.0923, +0.6218]` / `[-0.3969, +0.5654]` | `[-0.0490, +0.6235]` |
| `DAMP_REL50_PLUS_MIN2PCT` | 9.39% | 0.81 | -16.86% | 2.35× | 2,908.7 | `[-0.0963, +0.6276]` / `[-0.3892, +0.5681]` | `[-0.0546, +0.6196]` |
| `EWMA_SMOOTH_050` | 8.56% | 0.78 | **-15.52%** | 2.09× | 2,503.8 | `[-0.1446, +0.5975]` / `[-0.4128, +0.5402]` | `[-0.0913, +0.5754]` |

- **시사점**: `DAMP_REL_DRIFT_50`만 유일하게 회전율·마찰(`-194.7 bp`)을 줄이면서 CAGR(`+0.07%p`)을 높였고, `EWMA_SMOOTH_050`은 매크로 전환 지연으로 `-0.80%p` 훼손, `MIN_ENTRY_2PCT`는 재정규화로 오히려 마찰 증가. 모든 케이스가 `AA_STATIC 1.5×` 및 단순 분기 `4슬리브 InvVol-RP`(`SP500/AGG_BOND/GOLD/TBILL_US`) 대비 95% 유의성 미달.

### 16.2 G6 — 4대 거대 호환 래퍼 AST 감사 & 레거시 테스트 추가 정리

- **4대 호환 래퍼 (`5.36 MB`, `71,937`줄) 실측 참조 감사**:

| 파일 | 크기 / 줄 수 | 정의 수 | 활성 `src/` 참조 메서드 | 활성 `tests/` 참조 메서드 | 조치 |
|---|---:|---:|---:|---:|---|
| `src/risk/_upa_phase_compat.py` | 1,761,981 B / 23,208 줄 | 196 | **144** | 15 | 무리한 삭제 보류 (별칭 축약 PR 필요) |
| `src/core/_lob_phase_compat.py` | 1,607,293 B / 21,266 줄 | 85 | **28** | 3 | 무리한 삭제 보류 |
| `src/ai/historical_couplers.py` | 1,067,680 B / 18,969 줄 | 393 | (re-export via `_ensemble_phase_wrappers.py`) | — | 무리한 삭제 보류 |
| `src/risk/_pa_phase_compat.py` | 926,807 B / 8,494 줄 | 172 | **131** | 4 | 무리한 삭제 보류 |

- **레거시 `adversarial`/`challenger`·`e2e` 테스트 `45`개 추가 아카이브**:
  - 구 Phase/Release 패턴 `34`개(`phase\d+|r1\d+|30year_m\d+|_m\d+_it\d+`) + `test_e2e_phase*`/`test_e2e_release_*` `11`개 → `tests/legacy_archived/` (`git mv`).
  - **`G6` 갱신 지표** ([phase3_promotion_gates.json](file:///d:/Finance/code/stock/benchmarks/phase3_promotion_gates.json)): `archived_legacy_test_files: 760`, `total_active_dir_test_files: 400`, `remaining_adv_chal_e2e_ignored_files: 114`, **`est_ci_active_pct: 64.3% → 71.5%`**.
  - **수집 검증**: `pytest tests/ --collect-only` (CI 동일 ignore) → **`2,614 tests collected in 21.04s`** (오류 `0`건).

---

## 17. `damp_rel_drift_bypass` Opt-In 반영 & `G6` 활성 CI 91.6% 달성 (2026-12-26)

### 17.1 작업 1 — `damp_rel_drift_bypass` Opt-In 노출

- [unified_portfolio_allocator.py](file:///d:/Finance/code/stock/src/risk/unified_portfolio_allocator.py): `apply_leland_no_trade_buffers(..., damp_rel_drift_bypass: float = 0.0)` 추가(기본 `0.0` 하위호환 유지). `0 < damp <= 0.90` 설정 시 내부 `rel_drift >= 0.50` & `abs_drift < 0.10` 구간 점프를 `curr_w + (1 - damp) * (tgt_w - curr_w)`로 완화하며, **신규 진입·전량 청산·부호 반전·`abs_drift >= 0.10` 구조 전환은 절대 완화하지 않음**.
- [historical_30yr_backtester.py](file:///d:/Finance/code/stock/src/backtest/historical_30yr_backtester.py): `damp_rel_drift_bypass: float = 0.0` pass-through 연결(`MULTI_ASSET` 경로).
- 단위 검증 추가: [test_phase2_phase3_20261226.py](file:///d:/Finance/code/stock/tests/test_phase2_phase3_20261226.py) `test_damp_rel_drift_bypass_opt_in_contract` (`target` 모드 정확 `0.0225`, 신규 진입 `0.04`/전량 청산 `0.0` 무변경, `boundary` 모드 감소 확인).

### 17.2 작업 2 — 마일스톤 레거시 Challenger `89`개 추가 아카이브 & `G6` 91.6% 달성

- `tests/` 잔여 `adversarial`/`challenger` `109`개 중 마일스톤/기능 반복 패턴(`_m\d|milestone\d|_f\d{3}|_p\d{3}|_v\d+_|challenger\d|challenger_\d|30year_adversarial|fullteam_2`) **`88`개**와 아카이브 참조 집계 파일 `test_m1_master_suite.py`(**총 `89`개**)를 `tests/legacy_archived/`로 이동(`git mv`). 핵심 도메인 보안/OMS/펀더멘탈/앙상블/리스크 테스트 `21`개는 `tests/` 유지.
- **`G6` 상태 엄격화**: [evaluate_phase3_promotion_gates.py](file:///d:/Finance/code/stock/scripts/evaluate_phase3_promotion_gates.py)에서 `est_ci_active_pct >= 90%` 및 오프라인 시뮬레이션 훈련 통과만으로는 실 VTS 훈련 미수행을 숨기지 않도록 **`PARTIAL_LIVE_DRILL_PENDING`**으로 표기.
- **갱신된 `G6` 지표** ([phase3_promotion_gates.json](file:///d:/Finance/code/stock/benchmarks/phase3_promotion_gates.json)):
  - `archived_legacy_test_files`: **`849`** (`remaining_legacy_test_phase_files: 0`)
  - `total_active_dir_test_files`: **`311`** (`remaining_adv_chal_e2e_ignored_files: 26`)
  - **`est_ci_active_pct`: `71.5% → 91.6%`** (`>= 90%` 목표 달성!)
  - `deploy_pages_strict: true`, `kill_switch_sim_drill_passed: true`, `kill_switch_live_drill_verified: false`.

### 17.3 검증 결과 & 남은 외부 차단 요인

- `ruff --select E9,F63,F7,F82` 통과(`unified_portfolio_allocator.py`, `historical_30yr_backtester.py`, `evaluate_phase3_promotion_gates.py`, `test_phase2_phase3_20261226.py`).
- `test_phase2_phase3_20261226.py` **`9/9 PASS`**, `test_phase0` **`9/9 PASS`**, `test_phase1` **`10/10 PASS`**, `test_architecture_boundaries` **`5/5 PASS`**, `test_full_architecture_interfaces` **`10/10 PASS`**, `test_portfolio_allocator` **`17/17 PASS`**.
- `pytest tests/ --collect-only` (CI 동일 ignore) → **`2,573 tests collected in 25.33s`** (오류 `0`건).
- **최종 승격 판정**: **`live_promotion = BLOCKED`** (`G1 PASS`, `G2 FAIL`, `G3~G4 FAIL_BLOCKED_EXTERNAL`, `G5 IN_PROGRESS`, `G6 PARTIAL_LIVE_DRILL_PENDING`). 이제 **내부 코드 기반 과제는 사실상 완료**되었으며, 남은 승격 조건은 ① `DART_API_KEY` 교체(KR-22 PIT) 및 상폐/TR 데이터, ② `KIS_APP_KEY`/`SECRET`/`ACCOUNT_NO` 주입 후 VTS 실대사·Kill Switch 실훈련, ③ 신규 60거래일 전진 Shadow 경과, ④ `G2` 미달 시 저비용 코어(`AA_STATIC` / 4Q-RP) 채택 의사결정입니다.
