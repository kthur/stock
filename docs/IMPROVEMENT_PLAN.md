# 🚀 시스템 아키텍처 및 성능 개선 계획 (IMPROVEMENT PLAN)

> **기준일**: 2026-12-25 (Single-Root `src/` 453개 모듈, 44대 등록 전략 SSOT, Top 20 글로벌 마켓, 4Q 매크로 + 46자산, 비스케일 30년 벤치마크 & V3–V17 OMS/FX/상장폐지 무결성)

> **작성일**: 2026-06-21  
> **최종 갱신**: 2026-09-03 (KST) — 37대 전략 다변화, 초저지연 L3 LOB / FIX 4.4 / IBKR / 글로벌 SOR / RL 주문 슬라이싱 에이전트, `UnifiedPortfolioAllocator`(4-Model Blending, EWMA Cov), 3대 메가 카드 대시보드 및 2,182+ 전수 테스트 완료

본 문서는 코드베이스 정밀 검토 및 핵심 버그 픽스, 퀀트 시스템 전수 감사(Phase 1~8) 이후 수행된 개선 내역 및 운영 유지보수 계획입니다.

---

## 1. 데이터 파이프라인 및 병목 해소 - **완료**

### 1.1 시장별 동적 펀더멘탈 Filing Lag & 캐싱
- **개선 완료**:
  - `earnings_data.py` 내의 `fetch_and_store_fundamentals_batch` 함수를 고도화하여 데이터 수집 시도 결과를 `fundamental_cache_meta` 테이블에 타임스탬프로 캐싱.
  - 일률적 60일 지연 대신 시장 규정(KRX 45일, US 40일)과 공시 확인 시점(`filing_date`, `rcept_dt`)을 즉시 우선 반영하여 룩어헤드 바이어스를 원천 차단하면서도 실적 모멘텀을 적시에 반영.
  - 소켓 전역 락(`socket.setdefaulttimeout(5)`)을 제거하고 개별 적응형 타임아웃(8s/15s) 및 지터 백오프 재시도 적용.

### 1.2 층화 샘플링 (Stratified Sampling)
- **개선 완료**:
  - 모델 학습 데이터 샘플링(`prepare_training_data`) 시 단순 무작위 추출을 제거하고, Market × Sector × Market-Cap Quantile 다차원 층화 샘플링을 적용하여 표본 대표성 확보.

### 1.3 데이터베이스 동시성 문제
- **개선 완료**:
  - SQLite WAL 모드, busy_timeout 5,000ms, `threading.Lock()` 쓰기 뮤텍스 및 `threading.local` 커넥션을 전면 적용하여 다중 스레드 환경에서 `database is locked` 에러를 원천 제거.

---

## 2. 테스트 커버리지 및 안정성 확보 - **완료**

### 2.1 통합 단일 테스트 스위트 (`tests/`)
- **개선 완료**:
  - 과거 이중 트리(`trading_system/`)를 단일 루트(`src/`, `tests/`)로 완전 통합 (`25bc22f9`), `dual_tree_parity.yml` 폐기 및 `tests/` (`1,155`개 `test_*.py` 모듈 + `4`개 `tests/e2e_r1_r2/` 모듈) 단일 스위트로 검증.
  - 44대 등록 전략 엔진(`strategy_catalog.py`), `UnifiedPortfolioAllocator`, 앙상블 스코어러, 횡단면 정규화, DART/SEC PIT 매퍼, 실체결 슬리피지 피드백, 적대적 스트레스 및 V3–V17 OMS/FX/상장폐지 회귀 테스트 구성 완료.

### 2.2 CI/CD 파이프라인 도입 및 5-Matrix 최적화
- **개선 완료**:
  - GitHub Actions 워크플로우를 학습/사전시드/HPO(`training.yml`, `preseed.yml`, `weekly_hpo.yml`)와 일일 Top 20 글로벌 마켓 추론(`daily_pipeline.yml`), 장중 실시간 감시(`realtime_monitor.yml`), 품질/AST 경계 게이트(`ci.yml`: `ruff`/`mypy`/`bandit`/`pip-audit`/`duckdb`/`test_architecture_boundaries.py`)로 분리 운영.
  - `pytest.yml` CI에서 `tests/` 루트를 정확히 타겟팅하여 자동화된 회귀 검증 유지.

---

## 3. 코드 최적화 및 유지보수성 향상 - **완료**

### 3.1 성능 및 메모리 최적화
- **유니버스 조회 병목**: 파이프라인 내부의 O(n²)에 달하는 리스트 조회를 해시맵(Dict/Set) 기반 O(1) 조회로 최적화.
- **메모리 다운캐스팅**: float64 데이터프레임을 float32로 자동 다운캐스팅하고 중간 가비지 컬렉션(GC)을 수행하여 메모리 사용량 50% 이상 절감.
- **오케스트레이터 폴링 루프**: 데몬의 폴링 대기 시간을 60초 간격으로 설정하여 불필요한 idle CPU 점유를 축소.

---

## 4. 수익률 극대화 및 알파 창출 (44대 등록 전략 확장) - **완료**

### 4.1 횡단면 점수 정규화 & 결측 가중치 재정규화
- **CrossSectionalScoreNormalizer**: 37개 전략의 출력 점수를 Percentile Rank / Winsorized Gaussian CDF로 $[0.0, 1.0]$ 스케일에 균일 분산 매핑.
- **Missing Strategy Zero-Weighting**: 미산출 전략에 0.50 기본값을 채우지 않고 해당 종목 가중치를 0으로 제외한 뒤 활성 전략 가중치를 정확히 재정규화($\sum \tilde{w} = 1.0$).
- **1D/2D 레짐 가중치 행렬 전수 정규화**: 시장 국면별 **44대 등록 전략** (`src/core/strategy_catalog.py` SSOT) 가중치 합 strictly = 1.0000 유지.

### 4.2 포트폴리오 최적화 및 자금 관리 고도화
- **UnifiedPortfolioAllocator (4-Model Regime Blending)**: Black-Litterman, HERC, Risk Parity, EVT-CVaR 4대 최적화 모델의 레짐 적응형 결합.
- **3/2승 비선형 시장충격 목적함수**: Gatheral & Almgren-Chriss 모델 기반 비선형 대형 펀드 집행 충격 페널티 최적화.
- **EVT-CVaR 극단값 꼬리위험 예산**: POT-GPD 3단계 계층 구조로 95% CVaR를 엄밀하게 산출하여 테일 리스크 방어.
- **Leland 동적 No-Trade 버퍼 밴드**: 종목별 거래비용과 변동성을 고려한 버퍼 밴드($\delta_i \in [0.5\%, 5.0\%]$)를 적용하여 턴오버 마찰 비용 60% 이상 절감.

### 4.3 44대 전략 다변화, 직교화 및 멀티에셋 확장
- **37대 전략 완비**: 기존 31개 전략 + 전략 32~37(Cross-Asset Spillover, Supply Chain GNN, Range Expansion Breakout, Dual Correction, Index Rebalance, Overnight Gap Reversal) 완결.
- **PCA-ZCA 대칭 화이트닝 & Gram-Schmidt 직교화**를 적용하여 팩터 간 상관관계 제거 및 순수 알파 추출.

---

## 5. 자율 주식 거래 에이전트 & Execution OMS - **완료**

- `TradeJournal`(`trade_logs.db`) 실시간 체결 기록 및 통계 산출.
- **12대 주문 안전 게이트 (`src/execution/oms_safety_gates.py`)** 완비:
  - 기존 Gate 1~8 (슬라이스 상한, 가격 이상치, 5% 종목 상한, 29.5% 서킷 브레이커, 25% 섹터 상한, 1.5% ADV 상한, 현금/마진 보전, Gate 8 합성 인버스 헤지 오버레이 및 Safe-Haven 위기 우회 최대 25% 캡) + Gate 9(물리적 자본 보존 `Net Equity <= Gross Equity`), Gate 10(역풍 시장충격 <= 45 bps / 호가 지연 <= 500 ms), Gate 11(L3 Hawkes/VPIN <= 0.82 & IRR >= 0.70), Gate 12(결제/담보 정합성 & 팩터 크라우딩 Z >= 3.0) 및 CME/CBOT Futures-Repo 실행 차량 선택(`SmartOrderRouter.select_optimal_execution_vehicle`) 통합.
  - [과거 Gate 1~8 세부 목록]:
  - Gate 1: Severe 위기 차단
  - Gate 2: 하드웨어 킬 스위치
  - Gate 3: 심볼 정규식 검증
  - Gate 4: 가격 이상치 및 틱 그리드 정렬
  - Gate 5: 10주/1주 단위 라운딩
  - Gate 6: 포지션 및 섹터 캡
  - Gate 7: 어드밴스드 실행 서브게이트 (단기 과열, 유동성, 순알파 허들)
  - **Gate 8: 합성 베타 인버스 헤지 오버레이 (Bear/Crisis 국면 하락 방어)**
- **Almgren-Chriss 최적 집행 스케줄러**를 통한 비선형 트랜치 주문 분할.
- 실체결 슬리피지 피드백 루프(`SlippageFeedbackEngine`)를 통한 비용 파라미터 적응형 보정.

---

## 6. V8 시스템 정밀 감사 결함 전수 해결 (43개) - **완료**

- Critical 13건: Dynamic filing lag, lookahead bias, PSD covariance flooring, connection pool 누수, FX 환산 분모 버그 등 전수 해결.
- High 16건: Top-K 켈리 폴백, Index Rebalance 3월/9월 정기변경 확장, Overnight Gap 장중 미해소 왜곡 보정 등 전수 해결.
- Medium 14건: 로깅 표준화, KST 타임존 변환 일관성 등 전수 해결.

---

## 7. 초저지연 기관급 실행 레이어 & Master Plan 퀀트 시스템 고도화 - **완료**

### 7.1 Fast LOB Engine (`fast_lob_engine.py`)
- 마이크로초 단위 제로카피 65,536 링버퍼 및 Level 3 오더북 매칭.
- Hawkes 자기여기 점 과정 도착 강도 모델을 통한 주문 폭주 및 유동성 증발 감지.

### 7.2 기관 DMA FIX 4.4 & Interactive Brokers 커넥터
- `fix_protocol_engine.py`: 기관 직결 FIX 4.4 프로토콜 클라이언트 세션 및 하트비트 제어.
- `interactive_brokers.py`: IBKR TWS/Gateway 네이티브 소켓 API 연동.

### 7.3 글로벌 Smart Order Router (SOR) & 강화학습 주문 슬라이싱
- `smart_order_router.py`: `.KS`, `.KQ` 접미사 자동 파싱 및 글로벌 거래소 자동 분기, 베뉴 페일오버.
- `rl_execution_agent.py`: Q-learning 기반 동적 최적 주문 분할 에이전트.

### 7.4 Master Plan Phase 1-3 퀀트 시스템
- **30일 롤링 RankIC 동적 가중치**: 실현 예측력 기반 44대 알파 가중치 스케일링.
- **패닉 역발상 알파 부스트**: 위기 시 과매도 평균회귀 팩터 가중치 일시 증폭.
- **EWMA 공분산 행렬**: RiskMetrics 표준 $\lambda=0.94$ 지수이동평균 추정.
- **연속 비례 Leland 버퍼 밴드**: 거래비용 및 변동성에 비례하는 동적 밴드.
- **KOSDAQ 증권거래세 0.15% 동기화**: 세제 개편안 반영 (3 bps 알파 마찰 제거).
- **대시보드 3대 통합 메가 카드**: Regime Console, Coverage Center, Portfolio OMS 3대 카드 완비.

---

## 8. 2026년 12월 아키텍처 통합, 멀티에셋 확장 & 벤치마크 무결성 완결 (`25bc22f9` ~ `7452b475`) - **완료**

1. **Single-Root `src/` 통합 (`25bc22f9`)**: `trading_system/` 이중 트리 및 `dual_tree_parity.yml` 은퇴, 루트 `.env.example` 및 `src/merge_predictions.py` 단일화.
2. **통화 이중 표기 (`fd0e32b9`)**: `src/utils/currency_display.py` 기반 USD 우선 + KRW 보조 표기 표준화.
3. **벤치마크 정직성 회복 및 격리 (`81699552`)**: 사후 스케일링 레거시 `benchmarks/30year/status.json`(104.49% CAGR)을 `QUARANTINED` (`verified=false`) 격리하고, 무보정 `benchmarks/30year_honest/` (Net CAGR **9.09%**, Sharpe **0.59**, 18개 지수) 및 PIT M1–M4 (`stock_universe` **12.67%**, `historical_30yr` **8.90%**) 확립.
4. **4Q 매크로 + 46자산 멀티에셋 & 글로벌 Top 20 (`450a07be`, `e9cefe1a`, `7452b475`)**: `FourQuadrantMacroEngine` (`Q1~Q4`, 7개 슬리브, `_apply_diversified_vol_waterfill`, `max_scale=1.38`, Net CAGR **13.46%**, Sharpe **0.79**, Sortino **1.07**, Calmar **0.67**, MDD **-20.18%**), CME/CBOT Futures-Repo 라우팅, Top 20 글로벌 마켓 매트릭스 및 7페이지 정적 리포트(`src/report_multipage.py`).
5. **단방향 DAG (0 SCCs) 및 모놀리스 분해 (`63764159`)**: 12개 순환참조 전면 제거(`tests/test_architecture_boundaries.py`), 44대 전략 SSOT (`src/core/strategy_catalog.py`), `src/pipeline/` 및 `src/reporting/` 책임 분리.

---

## 9. V3–V17 포트폴리오 수익률 개선 및 OMS/FX/상장폐지 무결성 (`3ae13ae3` ~ `9c8bc29a`) - **Shadow 검증 진행 중 (`SHADOW_ONLY`)**

1. **Fail-Closed FX 타임스탬프 및 원장 우선 OMS (`3ae13ae3` ~ `c9c1d303`, `9c8bc29a`)**:
   - `src/execution/fx_validation.py` (`validate_order_fx_record`, `observed_at <= received_at <= decision_at`, `max_age_days=7.0`, `max_deviation_ratio=0.20`) 및 `market_data_loader.py` 실시간 `usdkrw_received_at` 캡처 도입.
   - `OMSSafetyGatekeeper.resolve_asset_policy()` (`OMS_POLICY_VERSION = "2026.12.23-v1"`: Single Equity `5%`, Broad ETF `15%`, Safe-Haven `25%`), `oms_engine.py` 원장 우선 현금/보유, 미체결 주문 네팅, `_db_settled_qty` 전량 청산 버그 수정, 2-phase `SELL→BUY`(W6 실종목 리플레이 위반 `0/60`).
2. **상장폐지 정산·PIT 유니버스 및 리서치 워크벤치 (`scripts/research_return_improvement/`, 36개 모듈)**:
   - `src/backtest/corporate_actions.py` (`resolve_delisting_settlement`) 및 KRX `001310`/`038530`·재사용 티커 6종 수정, SEC US-54 100%(`54/54`) 복구, OpenDART 수집기(`DART_API_KEY` 대기).
   - **승격 게이트 (`SHADOW_ONLY=True`, `live_promotion=BLOCKED`)**: `V16_macro_defer_b1`이 `SHADOW_CANDIDATE_PRIMARY`로 선정되었으나(`docs/V16_RESULTS.md`, `docs/V17_RESULTS.md`, `docs/PORTFOLIO_ISSUES_SUMMARY.md`), 실전 승격은 `DART_API_KEY`·유료 상폐 OHLCV·60일 동결 섀도우 통과 전까지 차단됩니다.

