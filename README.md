# 📈 Stock Trading System — 통합 퀀트 예측·멀티에셋 배분·자율 실행 시스템

> **기준일**: 2027-01-02 (`aa36b526` 전체 아키텍처 리팩토링 반영)  
> **Architecture**: Single-Root `src/` (`484` Python files, `18` subpackages, **0 package SCCs / 0 upward layer violations / 0 intra-package 2-cycles**, **13/13 PEP 562 lazy packages**) | **44 Registered Strategies** (`src/core/strategy_catalog.py` SSOT)  
> **30-Year Unscaled Global TAA (18 Indices, 8,132 Days)**: Net CAGR **9.09%**, Sharpe **0.59**, Sortino **0.73**, Calmar **0.40**, MDD **-22.50%**, Win Rate **61.77%**, Vol **12.68%** (`return_multiplier=1.0`, `synthetic_rows=0`, [summary](file:///d:/Finance/code/stock/benchmarks/30year_honest/backtest_30year_summary.json))  
> **30-Year Multi-Asset 4Q Macro (Raw Unscaled `1.0×`, 46 Assets, 8,000 Weekday Bars, `lookahead_check_status=PASS` 9/9 Cuts)**:
> - **KRW 1.45× (CD91)** (`benchmarks/30year_multi_asset/`): Net CAGR **14.39%**, Sharpe **0.80**, MDD **-23.28%**, Vol **15.93%**, `ex_1997` **12.08%**, `since_2000` **11.30%**, `since_2007` **11.88%**.
> - **USD 1.00× ($72,464)** (`benchmarks/30year_multi_asset_usd1x/`): Net CAGR **10.82%**, Sharpe **0.89**, MDD **-18.13%**\*, Vol **9.81%**, `ex_1997` **10.51%**, `since_2000` **9.68%**, `since_2007` **8.82%**.
> - **Local No-FX 1.00×** (`benchmarks/30year_multi_asset_nofx/`): Net CAGR **11.04%**, Sharpe **0.92**, MDD **-20.83%**, Vol **9.67%**, `ex_1997` **10.74%**, `since_2000` **9.79%**, `since_2007` **9.10%**.  
> **Live Dashboard**: [https://kthur.github.io/stock/](https://kthur.github.io/stock/) (USD-Primary / KRW-Secondary, 7-Page Static Report) | **Policy & Shadow Status**: `SHADOW_ONLY` / `live_promotion=BLOCKED` (see [benchmarks/phase3_promotion_gates.json](file:///d:/Finance/code/stock/benchmarks/phase3_promotion_gates.json))

> ⚠️ **레거시 벤치마크 격리 안내**: 과거 "Verified Institutional Benchmark" (**104.49% CAGR / Sharpe 5.44**) 수치는 사후 연간 수익률 스케일링(post-hoc annual scaling)으로 산출된 레거시 스냅샷([`benchmarks/30year/status.json`](file:///d:/Finance/code/stock/benchmarks/30year/status.json))으로, 현재 **`QUARANTINED` (`verified=false`)** 상태입니다. 실전 배분이나 공식 성과 비교에는 반드시 위 무보정 시뮬레이션(`30year_honest`, `30year_multi_asset`, `comparison/`)을 사용하십시오.

---

## 🏛️ 시스템 개요 (Executive Summary)

본 프로젝트는 한국(KOSPI, KOSDAQ, KONEX) 및 미국(S&P 500, NASDAQ, RUSSELL 2000) 5대 핵심 주식 시장(3,379종목)을 기반으로 **Top 20 글로벌 마켓 매트릭스**와 **46개 글로벌/멀티에셋 유니버스(18개 주식 시장 + 28개 채권·금·원자재·통화·크레딧·섹터 자산)**를 포괄하는 자율 퀀트 매매 플랫폼입니다.

- **Single-Root `src/` & 0-Cycle DAG (`25bc22f9`, `63764159`, `aa36b526`)**: `484` Python files across `18` subpackages, **0** package SCCs, **0** upward layer violations, **0** intra-package file 2-cycles (`tests/test_architecture_boundaries.py` 8개 AST/계약 테스트로 강제). 13개 배럴 패키지 모두 **PEP 562 lazy export**로 통일(9개 전환 패키지 콜드 import **26.05s → 0.86s**), 레거시 호환 믹스인 9개(71.5k LOC)는 `src/{ai,core,risk}/_compat/`로 격리, `src/report_multipage.py`는 239줄 파사드 + `src/reporting/multipage_{catalog,styles,chrome,market}.py`로 분리, `src/__init__.py`의 `torch` mock은 `src/utils/torch_fallback.py`로 추출, `src/demos/`는 `scripts/demos/`로 이동했습니다.
- **44대 등록 전략 엔진 (`src/core/strategy_catalog.py` SSOT)**: ML/딥러닝, 통계적 차익거래, 펀더멘탈, 옵션/수급, 공급망/LLM, 거시 파급, 그리고 신규 팩터 `#38–#44`(크로스마켓 마이크로 모멘텀, 은밀 매집, VPIN 독성, 거시 스트레스 전이, SUE/SUR 기억감쇠, 수급 괴리, FCF 속도·가속도)를 3-Tier(`Slow` 14 · `Medium` 21 · `Fast` 9)로 병렬 스코어링합니다.
- **4사분면 매크로 & 멀티에셋 리스크 패리티 (`FourQuadrantMacroEngine`, `multi_asset_engine.py`)**: `Q1_GOLDILOCKS`, `Q2_REFLATION`, `Q3_STAGFLATION`, `Q4_DEFLATION_BUST` 국면 판정에 따라 7개 자산 슬리브(`EQUITY`, `RATES`, `GOLD_METALS`, `COMMODITY`, `FX`, `SECTOR`, `CREDIT`)와 calm contango 변동성 워터필(`_apply_diversified_vol_waterfill`)을 결합해 동적 배분합니다.
- **포트폴리오 최적화, 12대 OMS 게이트 & FX/원장 무결성 (`3ae13ae3`..`9c8bc29a`)**: `UnifiedPortfolioAllocator`의 4-Model 블렌딩 + Leland 버퍼 밴드를 거쳐 [`oms_safety_gates.py`](file:///d:/Finance/code/stock/src/execution/oms_safety_gates.py) `resolve_asset_policy()` (`SINGLE_EQUITY<=5%`, `BROAD_ETF<=15%`, `SAFE_HAVEN<=25%`) 기반 12대 게이트, [`fx_validation.py`](file:///d:/Finance/code/stock/src/execution/fx_validation.py) fail-closed 환율·UTC 수신시각 검증, DB 원장 기반 전량 청산·2단계 `SELL→BUY` · 미체결 네팅([`oms_engine.py`](file:///d:/Finance/code/stock/src/execution/oms_engine.py)), 상폐 정산 헬퍼([`corporate_actions.py`](file:///d:/Finance/code/stock/src/backtest/corporate_actions.py)), [`SmartOrderRouter`](file:///d:/Finance/code/stock/src/execution/smart_order_router.py) CME/CBOT Futures-Repo 차량 선택으로 집행합니다.
- **통화 이중 표기 (`fd0e32b9`)**: [`currency_display.py`](file:///d:/Finance/code/stock/src/utils/currency_display.py) 기반 **USD 우선 + KRW 보조** 표기를 전 파이프라인 및 7페이지 정적 웹 대시보드(`src/report_multipage.py`)에 일관 적용합니다.

---

## 🏗️ 전체 아키텍처 (Single-Root 7-Layer Pipeline)

```mermaid
flowchart TB
    subgraph Data ["1. 데이터 인프라 & 글로벌 유니버스"]
        OHLCV[("StockPriceDB & MarketIndicatorStorage\n(SQLite WAL, Write Mutex, Top 20 Markets)")]
        Fund["DART/SEC 펀더멘탈\n(KRX 45d / US 40d 동적 Filing Lag)"]
        CostReg["Cost Registries (46개 자산)\nMARKET_COST_REGISTRY(18) + MULTI_ASSET(28)"]
    end

    subgraph Alpha ["2. 44대 등록 전략 엔진 (src/core/strategy_catalog.py SSOT)"]
        ML["ML / 딥러닝 (#1~6): XGBoost, Surge, Lead-Lag, VCP, LSTM"]
        FundVal["가치 / 펀더멘탈 (#9,11,15,24,26,42,44): RIM, MQ, ARM, Accruals, Value-Up, SUE/SUR, FCF Vel"]
        FlowTech["수급 / 미시구조 / 촉매 (#7,8,10,12~14,17~23,25,27~31,34~40,43):\nStat-Arb, Stealth, VPIN, Sent-Div, Cross-Market Micro, Darkpool"]
        MacroNet["매크로 / 그래프 (#16,19,32,33,41): CARD, Supply Chain GNN, Cross-Asset Spillover, Macro Stress"]
    end

    subgraph RegimeNorm ["3. 정규화, 2D 레짐 & 4Q 매크로"]
        Norm["CrossSectionalScoreNormalizer & PCA-ZCA Whitening"]
        Regime2D["2D 시장 레짐 & 30일 롤링 RankIC"]
        Macro4Q["FourQuadrantMacroEngine (Q1~Q4, 7-Sleeve Risk Parity)"]
    end

    subgraph PortfolioOMS ["4. 포트폴리오 최적화, 12대 OMS 게이트 & 실행"]
        UPA["UnifiedPortfolioAllocator (BL+HERC+RP+EVT-CVaR, 3/2승 충격, Leland Bands)"]
        OMS["ExecutionOMSEngine + 12 Safety Gates (Safe-Haven 우회, Net <= Gross)"]
        SOR["SmartOrderRouter (Global Multi-Venue & CME/CBOT Futures-Repo)"]
        LOB["FastLOBEngine & FIX 4.4 / IBKR & RLExecutionAgent"]
    end

    subgraph ReportsBench ["5. 리포팅 & 비스케일 벤치마크 검증"]
        GenRep["src/reporting/ + src/report_multipage.py\n(7페이지 HTML 대시보드, USD-Primary)"]
        Bench["30year_honest (9.09% CAGR)\n30year_multi_asset (KRW 14.39% / USD 10.82% / No-FX 11.04%)\ncomparison/ M1-M4 PIT (12.67% / 8.90%)"]
    end

    Data --> Alpha --> RegimeNorm --> PortfolioOMS --> ReportsBench
```

---

## 🎯 44대 등록 전략 아키텍처 (Single Source of Truth)

전체 전략 목록 및 수식 상세는 [`docs/strategy/README.md`](file:///d:/Finance/code/stock/docs/strategy/README.md) 와 [`docs/ALGORITHMS_AND_STRATEGY.md`](file:///d:/Finance/code/stock/docs/ALGORITHMS_AND_STRATEGY.md)를 참조하십시오.

- **핵심 ML·통계·구조적 알파 (`#1–37`)**: XGBoost Regression, Surge, Lead-Lag(+1d US Shift), VCP Rule/ML, Strict Causal LSTM, Stat-Arb Cointegration, Sector Rotation, RIM Valuation, Event-Driven, MQ Factor, IV Skew, Order Flow, Short-Term Reversal, ARM, CARD, LATR, Inst & Foreign Sector, Supply Chain, NLP Sentiment, Factor Neutralized, Vol Target, Microstructure(`hft_engine.py`), Accruals Quality, Short Squeeze, Value-Up Catalyst, Trend Efficiency, Gamma Squeeze, Insider Buying, Darkpool & HFT, Earnings Tone Drift, Cross-Asset Spillover, Supply Chain GNN, Range Expansion Breakout, Dual Correction, Index Rebalance, Overnight Gap Reversal.
- **확장 마이크로·스마트머니·펀더멘탈 알파 (`#38–44`)**:
  - **38. Cross-Market Micro Momentum** ([문서](file:///d:/Finance/code/stock/docs/strategy/38_cross_market_micro_momentum.md)): 미국 마감–KRX 개장 14.5h 갭 + Level-2 OFI 속도·일관성 (`cross_market_micro_momentum.py`)
  - **39. Stealth Accumulation** ([문서](file:///d:/Finance/code/stock/docs/strategy/39_stealth_accumulation.md)): 기관 매집 집중도(CESD) & CLV×거래량 서지 Z-score (`stealth_accumulation.py`)
  - **40. VPIN Toxicity** ([문서](file:///d:/Finance/code/stock/docs/strategy/40_vpin_toxicity.md)): Garman-Klass + BVC 거래량 독성 감지·감쇠 (`vpin_toxicity.py`)
  - **41. Macro-Financial Stress Spillover** ([문서](file:///d:/Finance/code/stock/docs/strategy/41_macro_stress_spillover.md)): CDS·FX 베이시스·TED / VIX·USDKRW 급성 스트레스 방화벽 (`macro_stress_spillover.py`)
  - **42. SUE/SUR Multi-Quarter Decay** ([문서](file:///d:/Finance/code/stock/docs/strategy/42_sue_sur_decay.md)): 4분기 이익·매출 서프라이즈 지수감쇠 PEAD (`sue_sur_decay.py`)
  - **43. Sentiment Divergence** ([문서](file:///d:/Finance/code/stock/docs/strategy/43_sentiment_divergence.md)): 기관 vs 개인 수급 스프레드 × $\text{RSI}_{14}$ 이격 역발상 (`sentiment_divergence.py`)
  - **44. FCF Velocity & Acceleration** ([문서](file:///d:/Finance/code/stock/docs/strategy/44_fcf_velocity.md)): 엄격 하한 EV 기준 FCF 수익률 1차 속도·2차 가속도 (`fcf_velocity.py`)

---

## 📊 공식 벤치마크 성과 (Unscaled Simulations)

| 벤치마크 트랙 | 범위 / 일수 | Net CAGR | Sharpe | Sortino | Calmar | MDD | Win Rate | 산출물 |
|---|---|---|---|---|---|---|---|---|
| **Global 18-Index TAA (`30year_honest`)** | 18개 지수, 8,132일 | **9.09%** | **0.59** | **0.73** | **0.40** | **-22.50%** | **61.77%** | [`backtest_30year_summary.json`](file:///d:/Finance/code/stock/benchmarks/30year_honest/backtest_30year_summary.json) |
| **Multi-Asset 4Q Macro (`30year_multi_asset`, KRW 1.45× CD91)** | 46개 자산, 8,000 평일봉 | **14.39%** *(ex-1997: 12.08%)* | **0.80** | — | — | **-23.28%** | — | [`backtest_30year_summary.json`](file:///d:/Finance/code/stock/benchmarks/30year_multi_asset/backtest_30year_summary.json) |
| **Multi-Asset 4Q Macro (`30year_multi_asset_usd1x`, USD 1.0×)** | 46개 자산, 8,000 평일봉 ($72,464) | **10.82%** *(ex-1997: 10.51%)* | **0.89** | — | — | **-18.13%**\*\* | — | [`backtest_30year_summary.json`](file:///d:/Finance/code/stock/benchmarks/30year_multi_asset_usd1x/backtest_30year_summary.json) |
| **Multi-Asset 4Q Macro (`30year_multi_asset_nofx`, No-FX 1.0×)** | 46개 자산, 8,000 평일봉 (현지통화) | **11.04%** *(ex-1997: 10.74%)* | **0.92** | — | — | **-20.83%** | — | [`backtest_30year_summary.json`](file:///d:/Finance/code/stock/benchmarks/30year_multi_asset_nofx/backtest_30year_summary.json) |
| **M1–M4 PIT Stock Universe (`after_metrics`)** | 106개 종목, 8,000일 | **12.67%** *(9.85%→)* | **1.16** *(0.88→)* | **1.52** | **0.95** | **-13.35%** | **65.08%** *(active)* | [`after_metrics.json`](file:///d:/Finance/code/stock/benchmarks/comparison/after_metrics.json) |
| **M1–M4 5-Market TAA (`after_metrics`)** | 5개 지수, 8,089일 | **8.90%** *(7.90%→)* | **0.54** *(0.48→)* | **0.63** | **0.25** | **-36.29%** | **62.28%** | [`before_vs_after_30yr_comparison.md`](file:///d:/Finance/code/stock/benchmarks/comparison/before_vs_after_30yr_comparison.md) |

---

## 🛠️ 빠른 시작 및 실행 가이드 (Single-Root CLI)

### 1. 설치 및 환경 설정

```powershell
# 루트 가상환경 활성화 후 패키지 설치
pip install -r requirements.txt

# 루트 .env 구성 (템플릿 복사 후 API 키 설정)
Copy-Item .env.example .env
```

### 2. 전체 파이프라인 & Top 20 글로벌 마켓 실행 (`src/run_pipeline.py`)

```powershell
# 기본 전체 실행 (데이터 수집 -> 학습 -> 44대 전략 추론 -> 앙상블 -> 포트폴리오/OMS -> 7페이지 리포트)
.venv\Scripts\python -m src.run_pipeline

# Top 20 글로벌 마켓 / 특정 시장 / 빠른 추론
.venv\Scripts\python -m src.run_pipeline --target TOP_20 --prediction-limit 50
.venv\Scripts\python -m src.run_pipeline --target SP500
.venv\Scripts\python -m src.run_pipeline --skip-training --debug
```

### 3. 자율 페이퍼 트레이딩, 대시보드 & 검증

```powershell
# Track 3: 자율 페이퍼 트레이딩 데몬 (1회 점검 / 상태 확인)
.venv\Scripts\python scripts/run_paper_trading_daemon.py --run-once
.venv\Scripts\python scripts/run_paper_trading_daemon.py --status

# Track 4: 7페이지 정적 HTML 대시보드 빌드 (`src/reporting/` 퍼사드)
.venv\Scripts\python -m src.generate_report

# 비스케일 30년 벤치마크 & GHA 산출물 검증
.venv\Scripts\python scripts/verify_30year_backtest.py
.venv\Scripts\python scripts/verify_gha_artifacts.py --result-dir result --gh-pages-dir gh-pages --strict

# AST 레이어 경계(0 SCC) 및 핵심 회귀 테스트 스위트
.venv\Scripts\python -m pytest `
  tests/test_architecture_boundaries.py `
  tests/test_full_architecture_interfaces.py `
  tests/test_multi_asset_engine_unit.py `
  tests/test_currency_display.py `
  tests/test_global_universe_and_fx.py `
  tests/test_p0_runtime_regression.py `
  tests/test_p1_architecture_regression.py `
  tests/test_p2_security_ci_regression.py -v
```

---

## 📂 핵심 산출물 및 문서 인덱스

| 경로 | 유형 / 역할 | 설명 |
|---|---|---|
| [`docs/README.md`](file:///d:/Finance/code/stock/docs/README.md) | 문서 인덱스 | 살아있는 문서(V3~V17 개선 연구 보고서 포함) vs 역사적 아카이브 분류 안내 |
| [`docs/PORTFOLIO_ISSUES_SUMMARY.md`](file:///d:/Finance/code/stock/docs/PORTFOLIO_ISSUES_SUMMARY.md) | 미해결/해결 요약 | V3~V17 실전 승격 차단 요건(`P0~P2`), Shadow 검증 현황 및 해결된 OMS/원장 결함 총정리 |
| [`docs/archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V17_RESULTS.md`](file:///d:/Finance/code/stock/docs/archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V17_RESULTS.md) | 최신 V17 결과 | 2단계 `SELL→BUY` 실상품 W6 `0/60`, `oms_engine` DB 전량청산 수정, `V16_macro_defer_b1` 승인 게이트 검증 |
| [`docs/SYSTEM_ARCHITECTURE.md`](file:///d:/Finance/code/stock/docs/SYSTEM_ARCHITECTURE.md) | 시스템 아키텍처 | 7계층 구조, 0-SCC 단방향 DAG, 4Q 매크로, 12대 OMS 게이트 명세 |
| [`docs/CONFIGURATION_REFERENCE.md`](file:///d:/Finance/code/stock/docs/CONFIGURATION_REFERENCE.md) | 설정 참조 | `.env`, `DB_DIR`/`DATA_DIR`, 18+28 비용 레지스트리 및 퀀트 상수 일람 |
| [`docs/OPERATIONS_RUNBOOK.md`](file:///d:/Finance/code/stock/docs/OPERATIONS_RUNBOOK.md) | 운영 런북 | 실매매 체크리스트, Kill Switch (`./KILL_SWITCH`), 장애 대응, 6종 GHA 워크플로우 |
| `result/ensemble_predictions.txt` | 텍스트 요약 | 44대 전략 동적 앙상블 순위, 순예상수익률 및 Decision Rationale |
| `result/strategy_data_coverage_report.txt` | 커버리지 리포트 | 44대 등록 전략 데이터 커버리지 및 최빈 결측 분석 |
| `result/trade_logs.db` | SQLite WAL | 페이퍼 트레이딩 실체결 저널, 스냅샷, 12대 OMS 게이트 감사 로그 |
| `gh-pages/index.html` | 웹 대시보드 | Multi-Asset 4Q, 30년 비스케일 콘솔, Paper OMS, USD-Primary 7페이지 대시보드 |

---

## 📜 면책 조항

본 시스템은 정량적 통계 분석 및 퀀트 연구·페이퍼 트레이딩 목적으로 설계되었으며, 과거 시뮬레이션 성과(무보정 포함)가 미래 수익률을 보장하지 않습니다. 실계좌 매매 시 반드시 [`OPERATIONS_RUNBOOK.md`](file:///d:/Finance/code/stock/docs/OPERATIONS_RUNBOOK.md) 와 Kill Switch 안전 절차를 준수하십시오.
