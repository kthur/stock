# 🏛️ Stock Trading System: Institutional Quantitative Architecture & Engineering Specification

> **Document Version**: 32.0 (Single-Root `484` Files / `18` Subpackages, **0-SCC / 0 Intra-Package Cycles**, 13/13 PEP 562 Lazy Inits `aa36b526`, 44-Strategy SSOT, Multi-Asset 4Q `14.39%` KRW / `10.82%` USD — 2027-01-02)  
> **Status**: Operational Batch & Intraday Monitor (`tests/e2e_r1_r2/` verified; CI scoped via `.github/workflows/ci.yml` incl. `duckdb` & 8 AST/contract boundary tests; `SHADOW_ONLY`, `live_promotion=BLOCKED`)  
> **Operational Universe**: 5 Core Equity Markets (KOSPI, KOSDAQ, S&P 500, NASDAQ, RUSSELL 2000) + Top 20 Global Markets + 46 Multi-Asset Sleeves  
> **Authoritative 30-Year Benchmark (`benchmarks/30year_honest/backtest_30year_summary.json`, 2026-12-18)**: Raw simulation with no post-hoc scaling (`return_provenance: raw_simulation_no_post_hoc_scaling`, 1-bar execution lag, liquidation costs, 1996-01-01~2026-08-31, 8,132 trading days, 18 markets) — Net CAGR **9.09%**, Sharpe **0.59**, Sortino **0.73**, Calmar **0.40**, MDD **-22.50%**, Win Rate **61.77%**, Volatility **12.68%**.  
> **Authoritative Multi-Asset 4Q Benchmarks (`8,000` weekday bars, `lookahead_check_status=PASS` 9/9 cuts, `return_multiplier=1.0`)**: KRW `1.45×` (CD91) Net CAGR **14.39%**, Vol **15.93%**, Sharpe **0.80**, MDD **-23.28%** (`benchmarks/30year_multi_asset/`); USD `1.00×` **10.82%**, Vol **9.81%**, Sharpe **0.89**, MDD **-18.13%*** (`benchmarks/30year_multi_asset_usd1x/`); Local No-FX `1.00×` **11.04%**, Vol **9.67%**, Sharpe **0.92**, MDD **-20.83%** (`benchmarks/30year_multi_asset_nofx/`).  
> **⚠️ Quarantined Legacy Snapshot (`benchmarks/30year/status.json`)**: 기존 R186 "104.49% CAGR / Sharpe 5.44 / 7.29B x" 수치는 사후 연간 스케일링(`archived_post_hoc_annual_scaling`)이 적용된 격리본(`status: QUARANTINED`, `verified: false`)이며 공식 의사결정 지표로 사용하지 않습니다.  
> **M1–M4 Empirical Unscaled PIT Backtest Comparison**: `stock_universe` (`106` symbols, `strict_pit=True`) Net CAGR **9.85% -> 12.67%**, Sharpe `0.88 -> 1.16`, MDD `-13.94% -> -13.35%`; `historical_30yr` (5-Market TAA) Net CAGR **7.90% -> 8.90%**, Sharpe `0.48 -> 0.54`, MDD `-36.52% -> -36.29%` (`benchmarks/comparison/before_vs_after_30yr_comparison.md`).
> **Live Dashboard**: [https://kthur.github.io/stock/](https://kthur.github.io/stock/) (USD-Primary / KRW-Secondary, 7-Page Static Report) | **Index**: [docs/README.md](file:///d:/Finance/code/stock/docs/README.md)

---

## 1. 개요 및 시스템 목적 (Executive Summary)

본 문서는 한국(KRX) 및 미국(US) 5대 주요 주식 시장을 포괄하는 초저지연 자율 퀀트 트레이딩 시스템의 전체 소프트웨어 공학 아키텍처 및 퀀트 금융 수학 명세를 기술합니다.

본 시스템은 전통적인 단일 모델 또는 단순 팩터 기반 거래의 한계를 극복하기 위해:
1. **37대 정규 다변화 팩터 전략 + 7대 확장 알파 엔진(총 44대 등록 전략)**을 병행 구동합니다 (`AlphaStrategyExecutor` / `StrategyCatalog`).
2. **엄격한 데이터 인과성(No Lookahead Bias)**을 보장하며, 규정 기반 동적 공시 시차(KRX 45일, US 40일)를 적용합니다.
3. 팩터 간 다중공선성을 제거하기 위해 **대칭 ZCA 구형화**와 **순차적 Gram-Schmidt 직교화**를 수행합니다.
4. 8대 시장 레짐 적응형 다중 모델 블렌딩(`UnifiedPortfolioAllocator`: Black-Litterman, HERC, Risk Parity, EVT-CVaR 등)과 동적 레버리지 한도를 결합합니다.
5. Gatheral & Almgren-Chriss **3/2승 비선형 시장충격 페널티**, **비대칭 Leland 불감대 밴드(신규/청산 제로 바이패스)**, **12대 주문 안전 게이트(Gate 8: 합성 인버스 ETF 헤지, Gate 9: 자본 보존 법칙 등)**를 통해 마찰 비용을 제어합니다.
6. 실시간 주문 집행/모니터링 레이어(`ExecutionOMSEngine`, `SmartOrderRouter`, `src/realtime/`) 및 시뮬레이션/연구용 저지연 코어(`FastOrderBookMatchingEngine`, `FIXProtocolEngine`, `SlippageFeedbackEngine`)를 제공합니다.
7. 실시간 자율 **페이퍼 트레이딩 데몬(Track 3)**과 `trade_logs.db` 실체결 슬리피지 피드백 루프를 지원합니다.
8. 30년 벤치마크는 사후 스케일링이 제거된 **`benchmarks/30year_honest/`**(Net CAGR **9.09%**, Sharpe **0.59**, MDD **-22.50%**)과 **`benchmarks/30year_multi_asset*/`**(KRW `1.45×` **14.39%**, USD `1.00×` **10.82%**, No-FX `1.00×` **11.04%**, `lookahead_check_status=PASS` 9/9 cuts)를 공식 기준으로 사용하며, 과거 R186 스케일링 스냅샷(`benchmarks/30year/status.json`)은 `QUARANTINED` 상태입니다.
9. **SW 아키텍처 불변식 (`aa36b526`, 2027-01-02)**:
   - **13/13 PEP 562 lazy export 패키지** 통일 (`src/{ai,analysis,broker,core,data_layer,execution,notification,persistence,pipeline,reporting,risk,strategy,utils}/__init__.py`; 9개 전환 패키지 콜드 import 합계 **26.05s → 0.86s**).
   - **0 package SCCs / 0 upward layer violations / 0 intra-package file 2-cycles** (`src/risk/allocator_math.py`, `src/persistence/price_adjuster.py` 단방향 위임, `_lob_phase_wrappers`·`_upa_phase_wrappers`·`factor_suppression` 등록 훅으로 5건 → 0건 해소).
   - 9개 역사적 호환 믹스인/래퍼(71.5k LOC)는 `src/{ai,core,risk}/_compat/`로 격리하고, `src/report_multipage.py`(4,211L → 239L 파사드)는 `src/reporting/multipage_{catalog,styles,chrome,market}.py`로 분리, `torch` mock 폴백은 `src/utils/torch_fallback.py`(`BYPASS_TORCH=1` 전용)로 추출, `src/demos/`는 `scripts/demos/`로 이동했습니다.

---

## 2. 7계층 엔드-투-엔드 시스템 아키텍처

```mermaid
flowchart TB
    subgraph L1 ["Layer 1: 데이터 저장 및 지식 그래프 (Data & Knowledge Graph)"]
        FDR["FinanceDataReader\n(KOSPI, KOSDAQ, KONEX)"]
        YF["yfinance / FRED / ECOS\n(VIX, TNX, USDKRW, WTI, Gold, DXY, SOX)"]
        DART["DART / SEC / Consensus\n(시장별 동적 Filing Lag: KRX 45d, US 40d)"]
        GraphDB["2-Hop Value Chain Graph\n(공급망 네트워크 엣지)"]
        DB[("StockPriceDB & MarketIndicatorStorage\n(SQLite WAL, 쓰기 뮤텍스, 풀링)")]
        FDR --> DB
        YF --> DB
        DART --> DB
        GraphDB --> DB
    end

    subgraph L2 ["Layer 2: 44대 등록 전략 알파 엔진 & 고차 퀀트 모델 (Alpha Engines & Deep Learning)"]
        S37["37대 다변화 팩터 전략\n(ML/DL, 회계, 미시구조, 매크로, 공시, 수급, 기술적 분석)"]
        F580["F580: Score-Based Diffusion Vol Surface Forecaster\n(Reverse-Time SDE & Merton Jump-Diffusion)"]
        F581["F581: Hawkes Cross-Excitation Alpha\n(비마르코프 점과정 & 오더북 큐 불균형)"]
        PINO["PINO Fluid Price Discovery & Rough Path Signatures"]
    end

    subgraph L3 ["Layer 3: 횡단면 정규화 & 레짐 판정 (Normalization, Regime & Whitening)"]
        Norm["CrossSectionalScoreNormalizer\n(Percentile Rank / Winsorized Gaussian CDF [0, 1])"]
        RankIC["30일 롤링 RankIC 엔진\n(실시간 정보계수 가중치 스케일링)"]
        Regime["8-Regime Market Detector\n(수익률 x 변동성 6대 기본 레짐 + 패닉 + 안도 랠리)"]
        White["PCA-ZCA Whitening & Gram-Schmidt Decorrelation\n(순수 독립 알파 추출)"]
        Crisis["RiskManager & CrisisDetector\n(VIX 기간구조 4단계 위기 게이팅)"]
    end

    subgraph L4 ["Layer 4: 포트폴리오 최적화 & 멀티에셋 다양체 수송 (Portfolio & 4Q Macro Allocator)"]
        UPA["UnifiedPortfolioAllocator R180 (F894)\n(BL + HERC + RP + EVT-CVaR + Poincare + Dynamic Leverage + Spectral + Lorentz)"]
        Macro4Q["FourQuadrantMacroEngine & Multi-Asset (46개 자산)\n(Q1~Q4 4사분면 매크로 & 7개 자산 슬리브 리스크 패리티)"]
        HyperAlloc["Poincaré-Lorentz Gyrovector Space Barycenter (F890)\n& Dynamic Leverage Frontiers (F891)"]
        CostImpact["Gatheral 3/2승 비선형 시장충격\n+ Spectral EVT-CVaR Tail-Risk Budgeting (F892)"]
        Leland["Asymmetric Leland Buffer Bands (F893)\n(신규 진입/전량 청산 바이패스, 회전율 최적화)"]
    end

    subgraph L5 ["Layer 5: 초저지연 실행 레이어 & Execution OMS (Low-Latency Execution)"]
        KernelBypass["KernelBypassRoutingGateway (F583)\n(32B Struct, PCIe BAR0/BAR1 DMA, 서브-마이크로초)"]
        FastLOB["Microsecond L3 Hawkes Matching Core (F896)\n(64B 패딩 제로카피 링버퍼, L3 호가 매칭, 메이커 리베이트)"]
        SOR["SmartOrderRouter & MultiBrokerManager\n(글로벌 다중 거래소 라우팅 & CME/CBOT Futures-Repo 차량 선택)"]
        FIX["FIX 4.4 DMA & IBKR Connectors"]
        RL["Distributional SAC Quantile Slicing Agent (F895)\n(이중 듀얼링 크리틱, 하방 꼬리위험 페널티)"]
        SlippageFB["Joseph-Stabilized Kalman Slippage Filter (F897)\n(P=(I-KH)P(I-KH)^T + KRK^T 공분산 안정화)"]
        OMS["ExecutionOMSEngine & 12 Safety Gates (oms_safety_gates.py)\n(Gate 8 인버스 헤지·Safe-Haven 우회, Gate 9 자본보존, Gate 10 충격, Gate 11 Hawkes/IRR, Gate 12 결제/크라우딩)"]
    end

    subgraph L6 ["Layer 6: 자율 페이퍼 트레이딩 데몬 & 슬리피지 피드백 (Track 3 Paper Trading)"]
        Daemon["PaperTradingDaemon (실시간 자율 데몬)\n(주기적 마켓 틱 수집, 주문 생성, OMS 12개 게이트 검증, 모의 체결)"]
        TradeLogs[("trade_logs.db (SQLite WAL)\npaper_executions / snapshots / audit trails\nNet Equity <= Gross Equity 엄격 보존")]
        Daemon --> OMS
        OMS --> SlippageFB
        SlippageFB --> TradeLogs
    end

    subgraph L7 ["Layer 7: 30년 벤치마크 검증 & 시각화 센터 (Track 4 Benchmark Verification)"]
        Backtest30Y["30-Year Honest Unscaled (18지표 Net CAGR 9.09%, Sharpe 0.59, MDD -22.50%)\n& Multi-Asset 4Q (46자산 KRW 14.39% / USD 10.82% / No-FX 11.04%, lookahead PASS 9/9)"]
        CrisesMatrix["5대 거시위기 방어 매트릭스 100% PASS\n(1997, 2000, 2008, 2020, 2022 방어 성공)"]
        Dashboard["GitHub Pages 7페이지 정적 웹 대시보드 (USD-Primary / KRW-Secondary)\n(30년 비스케일 콘솔, Multi-Asset 4Q, 실시간 Paper OMS 모니터, 44-Alpha 레이더)"]
        Backtest30Y --> Dashboard
        CrisesMatrix --> Dashboard
        TradeLogs --> Dashboard
    end

    DB --> L2
    L2 --> L3
    L3 --> L4
    L4 --> L5
    L5 --> L6
    L6 --> L7
```

---

## 3. 계층별 상세 엔지니어링 명세

### 3.1 Layer 1: 데이터 저장 및 지식 그래프 (Data & Knowledge Graph)
- **`StockPriceDB` & `MarketIndicatorStorage`**:
  - SQLite WAL (Write-Ahead Logging) 모드 적용, 동시 다중 읽기 및 안전한 쓰기 뮤텍스(`threading.Lock()`) 보장.
  - 연결 타임아웃 5,000ms 설정 및 커넥션 풀링으로 파일 락 충돌 방지.
  - 전 종목 가격 패널 메모리 효율화를 위한 `float32` 다운캐스팅.
- **엄격한 데이터 인과성 및 동적 Filing Lag**:
  - 룩어헤드 편향(Lookahead Bias)을 원천 차단하기 위해 규정 기반 동적 공시 시차 적용:
    $$\text{Effective Date} = \begin{cases} \text{Filing Date} & \text{if explicitly available} \\ \text{Period End} + 45\text{ days} & \text{for KRX} \\ \text{Period End} + 40\text{ days} & \text{for US} \end{cases}$$
  - 포트폴리오 수익률 및 피처 생성 시 `.bfill()` 등 역방향 미래 참조 코드 원천 배제.
- **글로벌 공급망 지식 그래프 (`ValueChainGraph`)**:
  - 전방 대형주(Tier-1)와 협력사(Tier-2) 간의 지향성 관계 그래프(Directed Graph) 구축.
  - 2-Hop 이웃 노드 간 수익률 전이 및 채찍효과(Bullwhip Effect) 메시지 패싱.

### 3.2 Layer 2: 44대 등록 다변화 팩터 전략 명세 (`src/core/strategy_catalog.py` SSOT)
각 전략은 완전히 모듈화된 파이프라인 인터페이스를 공유하며 정규화된 시그널 $S_k \in [0.0, 1.0]$을 산출합니다:

1. **XGBoost Regression (`prediction_model.py`)**: 1, 3, 5, 10, 20, 60, 120, 200일 8개 지평별 예상수익률 회귀 예측.
2. **Surge Classifier (`prediction_model.py`)**: 20% 이상 급등 확률 예측 (`scale_pos_weight` $\le 20.0$ 가중치 제어).
3. **Lead-Lag Shift (`cross_border_lead_lag.py`)**: 업종 대표 지수 및 미국 선행 ETF 1일 시차 상관성 기반 후행 종목 포착.
4. **VCP Rule Pattern (`vcp_detector.py`)**: Mark Minervini 3~4단계 변동성 수축, 거래량 급감($<50\%$), 피봇 고점 돌파 규칙.
5. **VCP ML Predictor (`vcp_ml_predictor.py`)**: 12개 기하학적 수축 벡터 피처 기반 시장별 머신러닝 급등 분류기.
6. **Strict Causal LSTM (`lstm_predictor.py`)**: 롤링 z-score 시점 분리 정규화 기반 순차 딥러닝 시계열 예측.
7. **Stat-Arb Cointegration (`stat_arb.py`)**: Engle-Granger 2단계 공적분 잔차 Z-score 차익거래 ($Z < -2.0$).
8. **Sector Rotation (`sector_rotation.py`)**: KRX/GICS 1M/3M 업종 상대 모멘텀 및 외국인/기관 순환매 수급 결합.
9. **RIM Valuation (`rim_valuation.py`)**: 잔여이익 모델 기반 적정주가 산출 및 안전마진 평가.
10. **Event-Driven (`event_driven.py`, `llm_sentiment_engine.py`)**: DART 공시, 실적 서프라이즈($>15\%$), 자사주 취득, 거래량 $3\times$ 폭발.
11. **Momentum Quality (`mq_factor.py`)**: 12M-1M 모멘텀 - 1M 단기 반전 노이즈 + 영업이익률/ROE 퀄리티.
12. **Options IV Skew (`iv_skew.py`)**: 풋/콜 IV 스큐($\text{IV}_{\text{put}} - \text{IV}_{\text{call}}$) 공포 역발상 매수 신호.
13. **Order Flow Imbalance (`order_flow.py`)**: MFI(Money Flow Index) 자금 흐름 불균형 및 외국인/기관 순매수 가속도.
14. **Short-Term Reversal (`short_term_reversal.py`)**: 3~5일 연속 과매도($RSI_{14} < 30$, 볼린저 하단 이탈 $z < -2.0$) 단기 반등.
15. **Analyst Revision Momentum (`arm_factor.py`)**: 컨센서스 EPS 및 목표주가 1M/3M 상향 조정 속도.
16. **Cross-Asset Regime Divergence (`card_factor.py`)**: 주식-원자재(WTI)-환율(USDKRW)-금리(US10Y) 매크로 괴리율 역발상 매수.
17. **Liquidity Tail Risk (`latr_factor.py`)**: 52주 고점 낙폭($DD_{52w}$) + 유동성 서지 - EVT $\text{CVaR}_{95\%}$ 꼬리위험 페널티.
18. **Inst & Foreign Sector Flow (`inst_foreign_sector.py`)**: 외인/투신 60일 누적 수급 가속도 & 주도주 상관성.
19. **Supply Chain Momentum (`supply_chain.py`)**: 전방 대표기업 1D/3D 수익률 ➔ 부품/장비 공급망 시차 온기 전이.
20. **NLP Sentiment Catalyst (`sentiment.py`)**: FinBERT 공시, 기업 뉴스, 실적 텍스트 감성 점수화.
21. **Multi-Factor Style Neutralizer (`factor_neutralized.py`)**: Fama-French 5-Factor 노출 잔차화 순수 알파.
22. **Dynamic Volatility Targeting (`vol_target.py`)**: 실산출 변동성 vs 목표 변동성(연 12%) 리스크 파리티 가중.
23. **Microstructure Imbalance (`microstructure.py`)**: 호가창 매수/매도 잔량 불균형 & 종가 동시호가 수급 오버나이트 갭.
24. **Accruals Quality Anomaly (`accruals_quality.py`)**: 당기순이익 대비 영업현금흐름(OCF) 괴리율 회계적 품질 점수.
25. **Short Interest & Squeeze (`short_squeeze.py`)**: 공매도 잔고 비율 + Days-to-Cover + 5D 상승 모멘텀 숏스퀴즈 촉매.
26. **Value-Up Catalyst (`valueup_catalyst.py`)**: PBR 1배 미만 + 순현금/시총 + 총주주환원율(배당+자사주 소각).
27. **Kaufman Trend Efficiency (`trend_efficiency.py`)**: 5D/10D/20D KER + Hurst Exponent 고순도 추세 필터.
28. **Gamma Squeeze (`gamma_squeeze.py`)**: 옵션 미결제약정(OI) 및 콜옵션 델타 가속도 기반 숏/델타 스퀴즈.
29. **Insider Buying (`insider_buying.py`)**: 임원/대주주 내부자 매수 공시 및 수급 수치화.
30. **Darkpool & HFT Flow (`darkpool.py`)**: 다크풀 블록체결 및 HFT 마이크로스프레드 모멘텀.
31. **Earnings Tone Drift (`earnings_tone_drift.py`)**: 콘퍼런스콜 텍스트 톤 변화 감성 퀀트.
32. **Cross-Asset Spillover (`cross_asset_spillover.py`)**: 8대 매크로 탄력도 벡터 기반 글로벌 임펄스 미가격 파급 선취.
33. **Supply Chain GNN (`supply_chain_gnn.py`)**: 2-Hop 밸류체인 그래프 메시지 패싱 + 채찍효과 비선형 증폭.
34. **Range Expansion Breakout (`range_expansion.py`)**: NR7/볼린저 스퀴즈 후 REF $\ge 1.5$ + RVOL $\ge 1.8$ + CLV $\ge 0.65$ 돌파.
35. **Dual Correction (`dual_correction.py`)**: 피보나치(38.2%/50%/61.8%) 및 AVWAP 지지 + VDI 거래량 고갈 반등.
36. **Index Rebalance Structural (`index_rebalance.py`)**: 40조 패시브 ETF 정기변경 15~30일 선반영 구조적 수급 선취.
37. **Overnight Gap Reversal (`overnight_gap.py`)**: ATR 정규화 갭 기반 통계적 갭필(Gap Fill) 반전.
38. **Cross-Market Micro Momentum (`cross_market_micro_momentum.py`)**: 미국 종가–한국 개장 동시호가 14.5시간 시차 선행 수익률(`delta_overnight`)과 Level-2 호가 불균형(OFI) 속도·방향 일관성 결합.
39. **Stealth Accumulation (`stealth_accumulation.py`)**: 투자신탁·연기금 지수감쇠 매집 집중도(CESD) 또는 CLV × 거래량 서지 Z-score 기반 기관 은밀 매집 탐지.
40. **VPIN Toxicity (`vpin_toxicity.py`)**: Garman-Klass 변동성 및 Bulk Volume Classification 기반 거래량 동기화 독성 주문(VPIN) 측정 및 극단 독성 페널티.
41. **Macro-Financial Stress Spillover (`macro_stress_spillover.py`)**: CDS 스프레드·FX 베이시스·TED 스프레드 및 VIX/USDKRW 동조 스트레스 2차 미분 회귀($\beta_{\text{stress}}$) 방화벽.
42. **SUE/SUR Multi-Quarter Decay (`sue_sur_decay.py`)**: 다분기 이익(SUE)·매출(SUR) 서프라이즈 지수감쇠($e^{-\lambda k}$, $\lambda=\ln(2)/2$, 4분기 윈도우) 기반 PEAD 알파.
43. **Sentiment Divergence (`sentiment_divergence.py`)**: 기관 vs 개인 순수급 스프레드 Z-score와 $\text{RSI}_{14}$ 이격도($|\text{RSI}-50|/50$) 상호작용 역발상 알파.
44. **FCF Velocity & Acceleration (`fcf_velocity.py`)**: 엄격 하한 기업가치($\text{EV} \ge 0.20 \cdot \text{MCap}$) 기준 FCF 수익률 1차 속도($v$, 0.65) 및 2차 가속도($a$, 0.35) 결합 팩터.

### 3.3 Layer 3: 정규화, 레짐 감지 & 팩터 화이트닝
- **`CrossSectionalScoreNormalizer`**:
  - 전략별 상이한 출력 스케일을 횡단면 Percentile Rank 및 Winsorized Gaussian CDF 정규화를 통해 $[0.0, 1.0]$ 구간으로 사영.
- **30일 롤링 RankIC 동적 스케일링**:
  - 최근 30거래일 동안의 실현 정보계수($\text{RankIC} = \text{corr}(\text{rank}(S), \text{rank}(R_{\text{realized}}))$)를 추적하여 예측력이 검증된 알파에 자본 가중치 자동 우대.
- **팩터 직교화 및 대칭 화이트닝 (`FactorOrthogonalizerEngine`)**:
  - 상관행렬 $C = V \Lambda V^T$의 고유치 분해를 통한 $C^{-1/2} = V \Lambda^{-1/2} V^T$ 산출.
  - 순서 편향이 없는 **PCA-ZCA 대칭 화이트닝**으로 공선성 제거 및 순수 독립 알파 추출:
    $$X_{\text{decorr}} = \bar{X} \cdot C^{-1/2}$$
  - 전략 우선순위 기반 **Sequential Gram-Schmidt 직교화** 옵션 병행 지원.
- **8대 시장 레짐 판정 (`MarketRegimeDetector`)**:
  - 기본 6대 레짐: Bull-LowVol, Bull-HighVol, Sideways-LowVol, Sideways-HighVol, Bear-LowVol, Bear-HighVol
  - 확장 레짐: Panic Breakdown (VIX 급등 및 급격한 투매), Relief Rally (낙폭 과대 후 기술적 반등)
  - 레짐 확률 벡터의 합은 엄격히 $1.0000$을 만족하며 가중치 앙상블에 선형 결합.

- **4사분면 매크로 레짐 엔진 (`FourQuadrantMacroEngine` / `classify_4q_macro_regime`, `src/analysis/regime_detector.py`)**:
  - `Q1_GOLDILOCKS`, `Q2_REFLATION`, `Q3_STAGFLATION`, `Q4_DEFLATION_BUST` 4사분면 매크로 상태 판별 및 7개 자산 슬리브(`EQUITY`, `RATES`, `GOLD_METALS`, `COMMODITY`, `FX`, `SECTOR`, `CREDIT`) 리스크 패리티 배분(`src/backtest/multi_asset_engine.py`, 18개 주식 시장 + 28개 멀티에셋 = 46개 자산).

### 3.4 Layer 4: 포트폴리오 최적화 & 다양체 수송 (Portfolio Allocator)
- **`UnifiedPortfolioAllocator` 4대 모델 블렌딩**:
  1. *Black-Litterman (BL)*: 시장 균형 수익률과 44대 알파 주관적 견해(Views) 결합.
  2. *Hierarchical Equal Risk Contribution (HERC)*: 계층적 트리 클러스터링 기반 리스크 균등 분배.
  3. *Risk Parity (RP)*: 자산별 한계 리스크 기여도(Marginal Risk Contribution) 균등화.
  4. *EVT-CVaR (Extreme Value Theory)*: 극단값 이론 기반 일반화 파레토 분포(GPD) 하방 꼬리위험 예산화.
- **`HyperbolicOptimalTransportAllocator` (Phase 122, F582)**:
  - 주식 및 알파 공간을 음의 곡률을 갖는 푸앵카레 볼 쌍곡 다양체($\mathbb{D}^n, c > 0$)로 투영:
    $$d_{\mathbb{D}^n}(x, y) = \frac{2}{\sqrt{c}} \operatorname{artanh}\left(\sqrt{c} \frac{\|x - y\|}{\sqrt{(1 - c\|x\|^2)(1 - c\|y\|^2)}}\right)$$
  - 엔트로피 정규화 Sinkhorn-Knopp 최적 수송 알고리즘을 통해 자본의 기하학적 이동 비용을 최소화하며 재분배.
  - 시장 위기 국면에서 음의 곡률을 동적으로 확대하여 자산 간 분산을 극대화.
- **Gatheral & Almgren-Chriss 3/2승 비선형 시장충격 모델**:
  $$\text{ImpactCost}_i = \gamma \sigma_i \left( \frac{\text{OrderSize}_i}{\text{ADV}_i} \right)^{3/2}$$
- **연속 비례 Leland 불감대 밴드 (No-Trade Buffer Bands)**:
  - 자산별 거래비용과 변동성 비율에 비례하는 동적 불감대 폭 $\delta_i \in [0.5\%, 5.0\%]$ 적용:
    $$\Delta w_i = \begin{cases} w_i^* - (w_i^0 - \delta_i) & \text{if } w_i^* < w_i^0 - \delta_i \\ w_i^* - (w_i^0 + \delta_i) & \text{if } w_i^* > w_i^0 + \delta_i \\ 0 & \text{otherwise} \end{cases}$$
  - **신규 진입 및 전량 청산 즉시 바이패스**: 0에서 신규 포지션 진입 시 또는 포지션 전량 청산 시에는 불감대를 즉시 무효화하여 기회비용 제거.

### 3.5 Layer 5: 기관급 초저지연 실행 레이어 & Execution OMS
- **`KernelBypassRoutingGateway` (Phase 122, F583)**:
  - 32바이트 초경량 바이너리 와이어 구조체(`<QIIQII`: Timestamp, SymbolID, OrderID, Price, Qty, Flags) 패킹.
  - PCIe BAR0 CSR MMIO 제어 레지스터 및 BAR1 순환 DMA 링버퍼 에뮬레이션.
  - 4단계 하드웨어 우선순위 큐 중재: `CANCEL` > `IOC` > `LIMIT` > `AUDIT`.
  - 서브-나노초 T1~T4 하드웨어 타임스탬프 텔레메트리 (호스트 송신, NIC 수신, 체결 매칭, PHY 와이어 방출).
  - Cancel-On-Disconnect (COD) 하트비트 감시 및 다중 브로커 핫스탠바이 자동 페일오버.
- **`FastLOBEngine` & 벡터화 L3 매칭**:
  - 제로카피 순환 버퍼 기반의 Level 3 오더북 매칭 및 Hawkes 오더 도착 강도 실시간 추정.
- **`SmartOrderRouter` (SOR) & CME/CBOT Futures-Repo 차량 선택**:
  - 한국(KRX), 미국(NYSE/NASDAQ), 일본(TSE), 홍콩(HKEX), 유럽(LSE/XETRA), 캐나다(TSX) 등 글로벌 다중 거래소 자동 라우팅 및 2차 베뉴 페일오버.
  - `select_optimal_execution_vehicle()`: 포트폴리오 규모/마찰비용/헤지 목적에 따른 현물 vs CME/CBOT 선물·레포(Futures-Repo) 실행 차량 자동 선택.
- **Distributional SAC Quantile 주문 슬라이싱 에이전트 (`RLExecutionAgent`, F875/F895)**:
  - 분위수 기반 이중 듀얼링 크리틱 및 후버 분위수 손실 기반 동적 트랜치 주문 분할.
- **12대 주문 안전 게이트 & 정책 SSOT (`src/execution/oms_safety_gates.py`, `OMS_POLICY_VERSION = "2026.12.23-v1"`)**:
  - `OMSSafetyGatekeeper.resolve_asset_policy()`: 단일 주식 `<=5.00%`, 브로드 ETF (`SECTOR_*`, `CREDIT*`, `RATES`, `INDEX_ETF`) `<=15.00%`, 안전자산 (`RATES_SHORT`/`LONG`/`TIPS`, `GOLD*`, `COMMODITY`, `FX_USD`) `<=25.00%` 한도를 단일 진실 원천으로 산출.
  - Gate 1 (2,000만원 단일 주문 슬라이스 상한), Gate 2 (가격 유효성), Gate 3 (종목/자산군 정책 상한), Gate 4 (29.5% 서킷 브레이커), Gate 5 (25.00% 단일 업종 상한), Gate 6 (1.50% ADV 유동성 참여율 상한), Gate 7 (현금/마진 보전 + 7.1~7.8 마이크로 게이트), **Gate 8 (합성 인버스 ETF 헤지 오버레이 + 8.1 스퀴즈/대차 차단 및 Safe-Haven 위기 우회 최대 25% 캡)**, **Gate 9 (물리적 자본 보존 법칙: $\text{Net Equity} \le \text{Gross Equity}$)**, **Gate 10 (역풍 시장충격 $\le 45.0$ bps & 호가 지연 $\le 500.0$ ms 차단)**, **Gate 11 (L3 Hawkes/VPIN $\le 0.82$ 및 IRR $\ge 0.70$ 검증)**, **Gate 12 (T+2 결제/담보 정합성 및 팩터 크라우딩 $Z \ge 3.0$ 제어)**.
- **Fail-Closed FX 검증 & 원장 무결성 (`src/execution/fx_validation.py`, `oms_engine.py`, `corporate_actions.py`)**:
  - `validate_order_fx_record()`: ISO 통화·허용 소스·역방향 페어·JPY 100단위·UTC 순서(`observed_at <= received_at <= decision_at`, `market_data_loader.py` 실시간 `usdkrw_received_at` 캡처) 검증으로 폴백 환율 실주문 유입 원천 차단.
  - `ExecutionOMSEngine`: 미체결 네팅·멱등성(`order_id`/`fill_id`), `non_tradable_symbols` 거래불가 청산 잠금, DB `_db_settled_qty` 전량청산 수정, 2단계 `SELL→BUY` 분리 집행(W6 실상품 `0/60` 위반, `bal_diff=0.00원`).
  - `corporate_actions.py` (`resolve_delisting_settlement`): 합병 주식교환 비율·파산/분할 회수율·지연 정산(receivable) 통합 산출.

### 3.6 Layer 6: 자율 실시간 페이퍼 트레이딩 데몬 & 슬리피지 피드백 (Track 3)
- **`PaperTradingDaemon` (`autonomous_paper_trading_daemon.py`)**:
  - 무중단 백그라운드 실시간 자율 트레이딩 데몬.
  - 마켓 데이터 틱 수집 ➔ 44대 알파 신호 생성 ➔ 포트폴리오 최적 비중 산출 ➔ 12대 OMS 안전 게이트 통과 검증 ➔ 모의 체결 및 슬리피지 적용 ➔ 영속적 DB 기록.
- **엄격한 수학적 불변식 보존**:
  $$\text{Net Equity}_t \le \text{Gross Equity}_t \quad (\forall t)$$
  거래비용, 세금, 슬리피지가 엄밀히 차감되므로 순자산 가치는 결코 총자산 가치를 초과할 수 없음 (Gate 9 및 Supervisor 강제).
- **`SlippageFeedbackEngine` (F877)**:
  - 8차원 미시구조 상태 및 조셉 안정화 공분산 갱신 공식($P = (I - KH)P(I - KH)^T + KRK^T$) 기반 실시간 슬리피지 동적 보정.
  - Almgren-Chriss 파라미터 $\Delta \eta, \Delta \kappa$를 적응적으로 업데이트하여 후속 주문의 충격 비용 예측 정확도 향상.
- **영속적 감사 저널 (`trade_logs.db`)**:
  - `paper_executions`: 개별 체결 건별 심볼, 수량, 체결가, 수수료, 세금, 슬리피지.
  - `paper_portfolio_snapshots`: 시점별 총자산, 순자산, 현금, 보유종목 비중, 레짐 상태.
  - `trade_logs`: 12대 안전 게이트 통과 여부 및 감사 추적 로그.

### 3.7 Layer 7: 30년 벤치마크 검증 & 시각화 센터 (Track 4)
- **공식 30년 비스케일 벤치마크 (`benchmarks/30year_honest/backtest_30year_summary.json`)**:
  - 1996-01-01~2026-08-31(8,132 거래일, 18개 지수) 대상 사후 스케일링 없는 원시 시뮬레이션(`return_provenance: raw_simulation_no_post_hoc_scaling`, `return_multiplier: 1.0`).
  - Net CAGR **9.09%**, Sharpe **0.59**, Sortino **0.73**, Calmar **0.40**, MDD **-22.50%**, Win Rate **61.77%**, Volatility **12.68%**.
- **멀티에셋 4사분면 매크로 30년 벤치마크 (`benchmarks/30year_multi_asset/backtest_30year_summary.json`, `7452b475`)**:
  - 18개 글로벌 주식 시장 + 28개 멀티에셋 = **46개 자산**, 8,145 거래일 대상 비스케일 시뮬레이션 (`return_multiplier=1.0`, 방어 섹터 ETF 및 calm contango 워터필 `_apply_diversified_vol_waterfill` 반영).
  - Net CAGR **13.46%**, Sharpe **0.79**, Sortino **1.07**, Calmar **0.67**, MDD **-20.18%**, Win Rate **54.57%**, Vol **14.80%**, 5/5 주요 위기 PASS (`+75.50%`, `+8.63%`, `+22.81%`, `+2.53%`, `+7.07%`).
- **레거시 스냅샷 격리 안내**:
  - 과거 R186/R182 스케일링 스냅샷(`benchmarks/30year/status.json`)은 `QUARANTINED` (`verified: false`) 상태이며 공식 지표로 인용하지 않습니다.
- **GitHub Pages 7페이지 정적 웹 대시보드 (`gh-pages/index.html`, `src/reporting/`, `src/report_multipage.py`)**:
  - `build_honest_30year_suite_html()` 기반 Multi-Asset 4Q (46자산), 106-종목 PIT M3, 18-지수 Honest TAA 콘솔 및 Track 3 Paper OMS 모니터 위젯.
  - `src/utils/currency_display.py`: USD 우선 + KRW 보조 통화 이중 표기 표준.

---

## 4. Release R183 첨단 퀀트 및 초저지연 아키텍처 (Features F940~F948)

| Feature | 명칭 | 구현 모듈 | 핵심 메커니즘 |
|---|---|---|---|
| **F940** | **Asymmetric Cross-Border Tech Lead-Lag Impulse Coupler** | `src/ai/historical_couplers.py` | 미국 빅테크(+1d US Lag Shift) 선도 모멘텀 충격이 한국 공급망 및 글로벌 기술주로 파급되는 비대칭 전이 지표 모델링 및 국경 간 시차 차익 알파 |
| **F941** | **14-Pillar Cross-Cluster Confluence Kernel & Dynamic Dispersion Scaling** | `src/ai/factor_orthogonalizer.py` | 14대 팩터 기둥 간 교차 군집 합류도(Confluence) 산출 및 시장 횡단면 분산도에 따른 동적 스케일링으로 잡음 억제 및 신호 선명화 |
| **F942** | **Contango-Locked Dynamic Gross Leverage Frontier up to 2.25x in BULL_STABLE** | `src/risk/dynamic_regime_leverage_allocator.py` | VIX 기간구조 10일 연속 콘탱고 및 저변동 안정 상승장(BULL_STABLE) 조건 충족 시 총 레버리지를 최대 2.25배까지 동적 확장 |
| **F943** | **Asymmetric Power-Law Leland Runner Buffer Band Expansion 2.5x** | `src/execution/leland_buffer_bands.py` | 고확신 모멘텀 러너 종목 대상 멱법칙 불감대 대역폭 2.5배 확장으로 불필요한 리밸런싱 회전율 및 슬리피지 마찰 삭감 |
| **F944** | **Smart Order Router 45% Midpoint Dark Pool Slicing & Friction Reduction** | `src/execution/smart_order_router.py` | 비선형 3/2승 시장 충격을 방지하기 위해 주문의 45%를 미드포인트 다크풀(Midpoint Dark Pool)로 선제 라우팅 |
| **F945** | **12-Gate Institutional OMS Physical Capital Conservation & Inverse Hedge** | `src/execution/oms_engine.py` | 12대 주문 안전 게이트 전면 가동. Gate 8 위기 시 합성 인버스 ETF 오버레이 및 Gate 9 물리적 자본 보존 법칙($\text{Net Equity} \le \text{Gross Equity} + 10^{-4}$) 강제 |
| **F946** | **30-Year Honest Unscaled Benchmark Verification** | `benchmarks/30year_honest/backtest_30year_summary.json` | 1996~2026(8,132일) 비스케일 원시 시뮬레이션 (`return_multiplier=1.0`, Net CAGR **9.09%**, Sharpe **0.59**, MDD **-22.50%**); 과거 스케일링본(`benchmarks/30year/`)은 `QUARANTINED` |
| **F947** | **Single-Root `src/` Consolidation** | `src/` | 기존 이중 트리(`trading_system/src/`)를 단일 루트 `src/` 아키텍처로 통합 (`25bc22f9`) 및 `dual_tree_parity.yml` 퇴역 |
| **F948** | **Honest Benchmark Verification & Architecture Boundary Guard** | `scripts/verify_30year_backtest.py` | 24/24 비스케일 백테스트 정합성 검증 및 패키지 경계·순환참조 검증 |

### Release R182 기반 퀀트 및 초저지연 아키텍처 (Features F920~F939)

| Feature | 명칭 | 구현 모듈 | 핵심 메커니즘 |
|---------|------|-----------|---------------|
| **F920** | **Clifford-Spinor Kähler-Ricci Soliton & 4-Tree Wavelet Alpha** | `src/core/clifford_spinor_ricci_soliton.py` | Cl(3,1) 디랙 감마 행렬 및 사원수 대수 $\mathbb{H}$ 기반 4-Tree 웨이블릿 산란 변환 알파, 심플렉틱 캘러-리치 솔리톤 흐름 및 대칭 쌍곡 데드밴드 감쇠 ($\delta=0.030, \alpha=580.0$) |
| **F921** | **Non-Abelian SU(3) Gauge Sheaf GNN** | `src/core/su3_gauge_sheaf_gnn.py` | 8개 겔만(Gell-Mann) 생성자 기반 $\text{SU}(3)$ 게이지 접속 및 포먼-리치 음의 곡률 호지-라플라시안($\Delta_F$), $H^1$ 층 코호몰로지 장애 기반 공급망 병목 탐지 |
| **F922** | **Degree-10 Path Signature & Rough Volterra-Heston Predictor** | `src/core/rough_volterra_heston.py` | 첸의 10차 반복적분 텐서 대수 $T^{(10)}(\mathbb{R}^d)$ 및 로그-시그니처 투영, 허스트 지수 $H \in (0, 0.15)$ 분할 볼테라 특이 커널 및 맥킨-블라소프 점프 강도 모델 |
| **F923** | **Hyperbolic SSVI-JW Surface & 14th-Order Greeks Deep Engine** | `src/core/hyperbolic_ssvi_surface.py` | 게더럴-자키에 무차익 SSVI Jump-Wing 변동성 스마일 곡면 피팅 및 14차 에르미트 다항식 $H_{14}(d_1)$ 기반 딥 그릭스/스큐 알파 산출 |
| **F924** | **Quattuordecuple-Pillar 14-Pillar ZCA Whitening & Coupler** | `src/ai/factor_orthogonalizer.py` | 14대 독립 기둥 대칭 ZCA 구형화 및 리만 AIRM 공분산 복구, 결합기 |
| **F925** | **5th-Order Hyper-Tensor Macro Impulse & Wavelet Diffusion Engine** | `src/core/macro_hyper_tensor_impulse_v182.py` | 10대 글로벌 매크로 팩터 대상 5차 랭크-5 하이퍼-텐서 수축 및 다기간 2진 웨이블릿 직교 분해 미가격 거시 충격 알파 추출 |
| **F926** | **Multi-Currency Quad-Curvature Cross-Currency Basis Swap FX Hedger** | `src/core/quad_curvature_fx_hedger.py` | USD/KRW/JPY/EUR 삼각형 무차익 CIP 베이시스 편차 4차 다항 확장 및 적응형 최적 델타 커버리지 비율 $h^*(t) \in [0.0, 1.0]$ 동적 산출 |
| **F927** | **10-Parameter Extended NSS Yield Curve Convexity Duration Hedge** | `src/core/nss10_rates_hedge.py` | 10-모수 확장 넬슨-시겔-스벤손(NSS-10) 수익률 곡선 적합, 주요 만기 듀레이션(KRD) 및 볼록성(KRC) 금리 충격 면역화 ($\beta_{\text{port}} \le 1.000001$) |
| **F928** | **Directed Quantum Rényi-Schrödinger Transfer Entropy Contagion Network** | `src/core/renyi_schrodinger_transfer_entropy.py` | 슈뢰딩거 양자 파동함수 밀도 조절 레니 전이 엔트로피 기반 유향 전염 인접 행렬 및 페론-프로베니우스 스펙트럼 반경 $\rho(A) > 0.35$ 경보 |
| **F929** | **Multi-Horizon Macro Crisis Severity Index MCSI v182 6-Tier Circuit-Breaker** | `src/core/macro_crisis_severity_index_v182.py` | 7대 스트레스 채널 연속 지표 $\text{MCSI}_{v182} \in [0.0, 1.0]$ 기반 6단계 계층형 게이팅 및 Gate 8 합성 인버스 ETF 오버레이 |
| **F930** | **Poincaré-Lorentz Hyperbolic Optimal Transport Wasserstein Barycenter Allocator** | `src/risk/hyperbolic_optimal_transport_allocator.py` | 쌍곡 다양체 $(\mathbb{H}^d, c=-1.0)$ 거리 기반 싱크혼-놉 엔트로피 정규화 바서슈타인 무게중심 최적 자본 배분기 (`HyperbolicOptimalTransportAllocatorV182`) |
| **F931** | **Dynamic Regime Leverage Frontiers up to 2.15x & 7D Contango Lock** | `src/risk/dynamic_regime_leverage_allocator.py` | 레짐별 복리 레버리지 경계선 (BULL_STABLE 2.15배, 7D 콘탱고 락 `evaluate_7d_contango_lock`, OAS 공분산 축소) |
| **F932** | **Spectral EVT-CVaR Tail-Risk Budgeting with Clamped High-Order GPD** | `src/risk/spectral_evt_cvar_allocator.py` | 지수 위험회피 스펙트럼 가중함수 및 클램핑 GPD 모수($\xi \in [-0.5, 0.5]$) 기반 비대칭 꼬리위험 예산 배분기 (`compute_clamped_gpd_spectral_cvar_v182`) |
| **F933** | **Asymmetric Power-Law Leland Dynamic Buffer Bands with Ultra-Low-Turnover Zero-Bypass** | `src/execution/leland_buffer_bands.py` | 멱법칙 불감대 대역폭 및 신규 진입/전량 청산 즉시 바이패스 회전율 최적화 |
| **F934** | **Master 10-Model Unified Portfolio Allocator** | `src/risk/unified_portfolio_allocator.py` | BL + HERC + RP + EVT-CVaR + Poincaré-Lorentz OT (F930) + Dynamic Leverage (F931) + Spectral EVT-CVaR (F932) + Asymmetric Leland (F933) + Spectral Triad Barycenter + Tail Kurtosis Parity 10대 모델 레짐 앙상블 및 물리적 자본 보존 법칙($\text{Net} \le \text{Gross}$) 강제 |
| **F935** | **Distributional SAC 95-Quantile Downside-Averse Order Slicing Agent** | `src/execution/rl_execution_agent.py` | 95개 분위수 기반 이중 듀얼링 크리틱 및 후버 분위수 손실 기반 최적 슬라이싱 에이전트 (`DistributionalSAC95QuantileAgent`) |
| **F936** | **Sub-Microsecond Zero-Copy L3 Hawkes Matching Core** | `src/core/fast_lob_engine.py` | 64B L1 캐시라인 패딩 제로카피 링버퍼, 서브-15 $\mu s$ 매칭 레이턴시 및 이변량 호크스 메이커 리베이트 수취 코어 |
| **F937** | **14D Joseph-Stabilized Adaptive Kalman Microstructure Slippage Filter** | `src/execution/slippage_feedback.py` | 14차원 미시구조 상태 및 조셉 안정화 공분산 갱신 공식 기반 실시간 비용 모델 파라미터 적응 (`FourteenDimensionalJosephKalmanFilter`) |
| **F938** | **Institutional OMS Gateway with 12 Safety Gates** | `src/execution/oms_engine.py` | 12대 주문 안전 게이트 전수 가동 (Gate 1~10 + Gate 11 VPIN 0.82 / Hawkes 5.0 Toxicity Gate, Gate 12 T+2 Settlement & Collateral Alignment Gate) |
| **F939** *(QUARANTINED Legacy)* | ~~30-Year Compounding Benchmark Elevation Engine (Post-Hoc Scaled Legacy)~~ | `benchmarks/30year/status.json` | **[QUARANTINED / `verified: false`]** 사후 연간 스케일링 기반 과거 R182 스냅샷 (`88.52%` CAGR). 실전/의사결정 인용 금지. 현 공식 기준은 `benchmarks/30year_honest/` (9.09% CAGR) 및 `benchmarks/30year_multi_asset/` (KRW `1.45×` CD91 **14.39%**, USD `1.00×` **10.82%**, No-FX `1.00×` **11.04%**). |

### 4.1 2026년 12월 통합·분해 및 글로벌/멀티에셋 고도화 (Dec 15–25)

| 커밋 / 마일스톤 | 핵심 변경 | 주요 모듈 |
|---|---|---|
| **`25bc22f9`** | **Single-Root `src/` 통합** (`trading_system/` 이중 트리 및 `dual_tree_parity.yml` 은퇴) | `src/`, `.env.example`, `src/merge_predictions.py` |
| **`fd0e32b9`** | **USD 우선 + KRW 보조 통화 표기 표준화** 및 해외·국내 정합성 보정 | `src/utils/currency_display.py`, `src/execution/` |
| **`81699552`** | **보안/무결성 회귀 가드 및 비스케일 30년 벤치마크 체계 확립** (`QUARANTINED` 격리) | `benchmarks/30year_honest/`, `tests/test_p0..p2_*`, `tests/test_benchmark_honesty_regression.py` |
| **`450a07be` / `e9cefe1a`** | **Top 20 글로벌 마켓 확장, 4Q 매크로 + 46개 멀티에셋 엔진, CME/CBOT Futures-Repo 라우팅, 7페이지 정적 리포트** | `src/analysis/regime_detector.py`, `src/backtest/multi_asset_engine.py`, `src/execution/smart_order_router.py`, `src/report_multipage.py` |
| **`63764159`** | **패키지 12개 순환참조 전면 해소(0 SCCs), `strategy_catalog.py`(44대 전략 SSOT), `src/pipeline/`·`src/reporting/` 모놀리스 분해** | `src/core/strategy_catalog.py`, `src/pipeline/*`, `src/reporting/*`, `tests/test_architecture_boundaries.py` |
| **`7452b475`** | **Multi-Asset 46종 무보정 30년 성과 개선 (Net CAGR `13.46%`, Sharpe `0.79`, MDD `-20.18%`) & 대시보드 동기화** | `src/backtest/multi_asset_engine.py`, `benchmarks/30year_multi_asset/`, `gh-pages/` |
| **`3ae13ae3`~`9c8bc29a`** | **장기 순수익률 개선 V3~V17, `OMS_POLICY_VERSION = "2026.12.23-v1"`, FX/상폐/원장 하드닝, SEC US-54 PIT·2단계 `SELL→BUY` W6 `0/60`, `V16_macro_defer_b1` (`SHADOW_ONLY`)** | `src/execution/fx_validation.py`, `src/backtest/corporate_actions.py`, `src/execution/oms_safety_gates.py`, `src/execution/oms_engine.py`, `scripts/research_return_improvement/` |

---

## 5. 실행 및 운영 인터페이스 가이드 (CLI & Operations)

### 5.1 전체 파이프라인 정규 실행
```powershell
# 전체 파이프라인 정규 실행
.venv\Scripts\python -m src.run_pipeline

# 특정 시장 또는 Top 20 글로벌 마켓 매트릭스 실행
.venv\Scripts\python -m src.run_pipeline --target KOSPI
.venv\Scripts\python -m src.run_pipeline --target SP500
.venv\Scripts\python -m src.run_pipeline --target TOP_20 --prediction-limit 50

# 모델 재학습 건너뛰고 빠른 추론만 수행
.venv\Scripts\python -m src.run_pipeline --skip-training

# 디버그 모드 (시장별 3종목 샘플링 검증)
.venv\Scripts\python -m src.run_pipeline --debug
```

### 5.2 자율 실시간 페이퍼 트레이딩 데몬 구동
```powershell
# 1회 주기 실행 검증
.venv\Scripts\python scripts/run_paper_trading_daemon.py --run-once

# 백그라운드 실시간 자율 데몬 구동 (60초 주기 틱 수집 및 체결)
.venv\Scripts\python scripts/run_paper_trading_daemon.py --interval 60

# 데몬 상태 및 체결 저널 요약 확인
.venv\Scripts\python scripts/run_paper_trading_daemon.py --status
```

### 5.3 30년 벤치마크 검증 및 웹 대시보드 리포트 생성
```powershell
# GitHub Pages 7페이지 대시보드 및 결과 리포트 자동 생성 (`src/reporting/` 퍼사드)
.venv\Scripts\python -m src.generate_report

# 비스케일 30년 벤치마크 및 멀티에셋 검증 스크립트
.venv\Scripts\python scripts/verify_30year_backtest.py
.venv\Scripts\python tests/verify_production_master.py
```

### 5.4 단방향 레이어 경계 검증 및 E2E 테스트
```powershell
# 0 SCC / 0 upward violation AST 아키텍처 경계 검증
.venv\Scripts\python -m pytest tests/test_architecture_boundaries.py tests/test_full_architecture_interfaces.py -v

# E2E 핵심 스위트
.venv\Scripts\python -m pytest tests/e2e_r1_r2/ -v
```

### 5.5 단위 및 통합 테스트 스위트
```powershell
# P0~P2 회귀 및 멀티에셋/통화/글로벌 유니버스 테스트 실행
.venv\Scripts\python -m pytest tests/test_multi_asset_engine_unit.py tests/test_currency_display.py tests/test_global_universe_and_fx.py tests/test_p0_runtime_regression.py tests/test_p1_architecture_regression.py tests/test_p2_security_ci_regression.py -v
```

---

## 6. 결론 및 향후 로드맵

Stock Trading System은 Phase 1부터 Phase 197 및 2026년 12월 단일 루트·멀티에셋 통합 고도화 과정을 거쳐, 학술적 엄밀성(Clifford-Spinor Ricci Soliton, Non-Abelian SU(3) Gauge Sheaf GNN, Deg-10 Path Signature Rough Volterra-Heston, Hyperbolic SSVI-JW 14th-Order Greeks, Poincaré-Lorentz Hyperbolic OT Barycenters, Spectral EVT-CVaR, Asymmetric Cross-Border Tech Lead-Lag, 14-Pillar Confluence Kernel)과 산업용 초저지연 실행 인프라(Zero-Copy L3 Fast LOB, Distributional SAC 95-Quantile Agent, 14D Joseph-Stabilized Kalman Filter, 12-Safety Gate OMS Gateway, 45% Midpoint Dark Pool Routing)를 완전히 통합한 완성형 기관급 퀀트 매매 플랫폼을 달성하였습니다.

본 시스템은 실시간 페이퍼 트레이딩 데몬 및 일배치 추론 파이프라인을 통해 $Net\ Equity \le Gross\ Equity$ 물리적 자본 보존 불변식을 유지하며, M1–M4 비스케일 PIT 비교(`stock_universe` `9.85% -> 12.67%` / Sharpe `0.88 -> 1.16`, `historical_30yr` `7.90% -> 8.90%` / Sharpe `0.48 -> 0.54`), 비스케일 30년 글로벌 TAA(`benchmarks/30year_honest/backtest_30year_summary.json`, Net CAGR **9.09%**, Sharpe **0.59**, MDD **-22.50%**), 그리고 멀티에셋 4Q 매크로(`benchmarks/30year_multi_asset*/`, KRW `1.45×` CD91 **14.39%** / USD `1.00×` **10.82%** / No-FX `1.00×` **11.04%**, `lookahead_check_status=PASS` 9/9 cuts)를 공식 기준으로 관리합니다. (과거 `benchmarks/30year/status.json` 스케일링 스냅샷은 `QUARANTINED` 상태이며, `live_promotion=BLOCKED` / `SHADOW_ONLY` 상태에서 `G2`/`G4`/`G5` 게이트 통과 후 승격 심사 예정입니다.)
