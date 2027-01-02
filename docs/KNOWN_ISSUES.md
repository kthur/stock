# ⚠️ Known Issues & 시스템 개선 로드맵

> **Last Updated**: 2027-01-02 (KST)  
> **분석 기준**: 단일 루트 `src/`(`484`파일 / `18`패키지, `aa36b526` 전체 아키텍처 리팩토링 — **0 SCC / 0 역방향 위반 / 0 내부 2-cycle / 13/13 PEP 562 lazy export**), 44대 등록 전략 SSOT, 비스케일 30년 글로벌 TAA(`9.09%`) & 멀티에셋 4Q(KRW `14.39%` / USD `10.82%` / No-FX `11.04%`, `lookahead_check_status=PASS` 9/9), `benchmarks/30year/` 격리(`QUARANTINED`), 그리고 수익률 개선 V3–V17(`SHADOW_ONLY`, `live_promotion=BLOCKED`).

---

## 🟢 Resolved Issues (최신 완료 내역)

다음의 핵심 에이전트 연동, 37대 퀀트 고도화, 안정성 이슈 및 아키텍처 개선 사항들이 모두 반영되어 수정 및 구현이 완료되었습니다.

### 1. 기관급 초저지연 실행 레이어 완결 (R16)
- [x] **Fast LOB Engine (`fast_lob_engine.py`)**: 마이크로초 단위 제로카피 65,536 고정 크기 링버퍼, Level 3 오더북 매칭 및 Hawkes 자기여기 점 과정 도착 강도 모델 완비.
- [x] **기관 DMA FIX 4.4 Protocol Engine (`fix_protocol_engine.py`)**: Tag-Value 기반 직렬화, 주문 전송(`35=D`), 체결 리포트(`35=8`), 하트비트 세션 관리.
- [x] **Interactive Brokers 네이티브 커넥터 (`interactive_brokers.py`)**: TWS / IB Gateway 소켓 인터페이스 기반 글로벌 주문 집행 및 `MultiBrokerManager` 연동.
- [x] **글로벌 Smart Order Router (`smart_order_router.py`)**: 국내외 다중 거래소(KRX/US/JP/HK/EU/CA) 지능형 자동 분기 및 2차 베뉴 자동 페일오버.
- [x] **강화학습 주문 슬라이싱 에이전트 (`rl_execution_agent.py`)**: Q-learning 기반 동적 최적 주문 분할로 시장충격 및 타이밍 리스크 최소화.

### 2. 엔터프라이즈 6대 아키텍처 결함 해결 (R17)
- [x] **KOSDAQ 증권거래세 0.15% 동기화**: 세제 개편안을 반영하여 KOSPI와 KOSDAQ 모두 0.15%로 통일, 3 bps 불필요한 알파 마찰 페널티 해소.
- [x] **수익률 역방향 편향(`.bfill()`) 원천 제거**: 포트폴리오 수익률 및 팩터 시계열 계산 시 미래 참조 인과성 왜곡 원천 배제.
- [x] **OMS 37대 전략 Alpha Half-Life 동적 집행 라우팅**: 초단기($t_{1/2} \le 1$d) Fast-VWAP, 단기($1\text{d} < t_{1/2} \le 5\text{d}$) Almgren-Chriss, 중장기 POV 자동 분기.
- [x] **SmartOrderRouter `.KS`/`.KQ` 접미사 파싱 보정**: 국내외 종목 티커 자동 인식 및 거래소 라우팅 안정화.
- [x] **StrategyCoverageAnalyzer Standalone 격리**: 독립 장전 특수 전략 분리 격리 및 결측 사유 매핑 보정.

### 3. Master Plan Phase 1-3 퀀트 시스템 & 대시보드 고도화 (R18, R19)
- [x] **30일 롤링 RankIC 동적 알파 가중치**: 실현 예측력 기반 37대 팩터 동적 가중치 스케일링.
- [x] **패닉 역발상 알파 (Contrarian Reversal)**: 극단적 위기 국면에서 과매도 평균회귀 팩터 가중치 일시 증폭으로 반등 알파 선취.
- [x] **EWMA 공분산 행렬**: RiskMetrics 표준 반감기 $\lambda=0.94$ 적용으로 변동성 급변 적시 반영.
- [x] **연속 비례 Leland 버퍼 밴드**: 거래비용 및 변동성 비율에 비례하는 동적 불감대 적용으로 턴오버 60% 이상 절감.
- [x] **소프트 크라이시스 게이팅**: 하드 컷오프 대신 2차 함수 기반의 점진적 디리스킹(De-risking).
- [x] **대시보드 3대 통합 메가 카드 & 37-Alpha 레이더 차트**:
  - Card 1: Market Regime & Risk Gates Console
  - Card 2: Strategy Coverage & Missingness Center
  - Card 3: Portfolio Optimization & Execution OMS
  - 37-Alpha 레이더 차트, 컬럼 프리셋, 관심종목(Watchlist), 종목 상세 팩터 분해 드로어 완비.

### 4. V8 시스템 정밀 감사 결함 전수 해결 (43개)
- [x] **Critical 13건**:
  1. `run_pipeline.py` dynamic filing lag KRX/US 누락 해결
  2. `earnings_data.py` 미래 데이터 누수(lookahead bias) 차단
  3. `portfolio_optimizer.py` Ledoit-Wolf 공분산 비양정치(Non-PSD) 고유치 플로어링($\lambda_{\min} \ge 10^{-6}$)
  4. `indicator_storage.py` 커넥션 풀 누수 및 WAL 체크포인트 블로킹 해소
  5. `order_manager.py` 환율 변환 분모(FX Denominator) US 달러화 역산 버그 수정
  6. `oms_engine.py` Gate 8 합성 인버스 헤지 주문량 생성 및 부호 오류 수정
  7. `ensemble_scorer.py` 37대 전략 가중치 합 정규화 오차 해소
  8. `vcp_detector.py` 분할 조정 미반영으로 인한 허위 VCP 감지 수정
  9. `stat_arb.py` 반감기 계산 시 log(2)/theta 분모 0 보호
  10. `unified_portfolio_allocator.py` SLSQP 실패 시 HERC fallback 안전장치
  11. `trade_journal.py` 트랜잭션 롤백 시 락 잔존 버그 수정
  12. `generate_report.py` 특수문자 및 NaN 미이스케이프로 인한 HTML 파싱 실패 방지
  13. `preseed_data.py` 무한 루프 재시도 방지 및 지수 백오프 적용
- [x] **High 16건**: Top-K 켈리 폴백 안전장치, Index Rebalance 3월/9월 정기변경 확장, Overnight Gap 장중 미해소 왜곡 보정 등.
- [x] **Medium 14건**: 로깅 포맷 표준화, KST 타임존 변환 일관성 유지, 결측치 보간 안전화 등.

### 5. 시스템 인프라, 보안 & 아키텍처 무결성
- [x] **단일 루트 `src/` 통합 및 `trading_system/` 은퇴 (`25bc22f9`)**: 과거 `src/`와 `trading_system/` 이중 트리 구조 및 `dual_tree_parity.yml`을 폐기하고 단일 루트 `src/` · 루트 `.env.example` · `src/merge_predictions.py`로 통합.
- [x] **단일 방향 레이어 아키텍처(0 SCCs) 및 모놀리스 분해 (`63764159`)**: 패키지 순환 의존성 12건을 모두 해소하여 `tests/test_architecture_boundaries.py` AST 경계 가드 기준 0 SCCs / 0 upward violations 달성. `src/pipeline/`, `src/reporting/`, `src/core/strategy_catalog.py`(44대 전략 SSOT)로 책임을 분리.
- [x] **30년 벤치마크 무결성 회복 및 사후 스케일링 격리 (`81699552`, `7452b475`)**: 사후 연간 수익률 스케일링이 적용된 레거시 `benchmarks/30year/`(104.49% CAGR)을 `QUARANTINED` (`verified=false`) 처리하고, 무보정 정직 시뮬레이션 `benchmarks/30year_honest/` (Net CAGR 9.09%, 18개 지수) 및 `benchmarks/30year_multi_asset/` (Net CAGR **13.46%**, Sharpe **0.79**, MDD **-20.18%**, 4Q 매크로 + 46개 자산, 방어 ETF 및 calm contango 워터필 `_apply_diversified_vol_waterfill`)를 기준 지표로 전환.
- [x] **4사분면 매크로 & 글로벌 Top 20 / 멀티에셋 확장 (`450a07be`, `e9cefe1a`)**: `FourQuadrantMacroEngine` 7개 자산 슬리브 리스크 패리티 및 CME/CBOT Futures-Repo 차량 선택 라우팅, Top 20 글로벌 주식 시장 매트릭스(`daily_pipeline.yml`, `training.yml`), USD 우선 + KRW 보조 통화 표기(`src/utils/currency_display.py`) 적용 (`fd0e32b9`).
- [x] **수익률 개선 V3–V17 OMS/FX/상폐·원장 하드닝 (`3ae13ae3`..`9c8bc29a`)**: `OMSSafetyGatekeeper.resolve_asset_policy()` (`OMS_POLICY_VERSION = "2026.12.23-v1"`: 단일주 `5%`/브로드ETF `15%`/안전자산 `25%`), [`fx_validation.py`](file:///d:/Finance/code/stock/src/execution/fx_validation.py) fail-closed 환율·UTC 수신시각(`usdkrw_received_at`) 검증, [`corporate_actions.py`](file:///d:/Finance/code/stock/src/backtest/corporate_actions.py) 상폐 정산 통합, `oms_engine.py` 미체결 네팅·멱등성·`non_tradable_symbols` 청산 잠금·DB `_db_settled_qty` 전량청산 수정 및 2단계 `SELL→BUY` W6 `0/60` 위반 해소, KRX `001310`/`038530` 정정·티커 재사용 6건 차단, `ensemble_scorer.py` V3 §8.4 명시적 bps 계약, `prediction_model.py` 퍼지드 OOF 분리 적용 (`d2c8a7f8` Bandit/DuckDB/Gate4 CI 결함 해결 포함).
- [x] **전역 소켓 락 제거 & 적응형 타임아웃**: 소스별(FRED, ECOS, DART, yfinance) 개별 적응형 타임아웃(8s/15s) 및 지터 백오프 재시도 적용.
- [x] **Execution OMS 12대 주문 안전 게이트 (`src/execution/oms_safety_gates.py`)**: Gate 1 슬라이스 상한(`<=20M KRW`), Gate 2 가격 이상치/비양수 차단, Gate 3 자산군별 정책 상한(`resolve_asset_policy`), Gate 4 서킷브레이커(`>=29.5%`), Gate 5 섹터 한도(`<=25.00%`), Gate 6 ADV 유동성 상한(`<=1.50%`), Gate 7 현금/마진 보전(+ 7.1~7.8 마이크로 게이트), Gate 8 위기 인버스 헤지(+ 8.1 스퀴즈/대차 차단 & Safe-Haven 위기 우회), Gate 9 물리적 자본 보존(`Net Equity <= Gross Equity`), Gate 10 역풍 시장충격/호가 지연(`<=45.0 bps` / `<=500.0 ms`), Gate 11 L3 Hawkes/VPIN(`<=0.82`) & IRR(`>=0.70`), Gate 12 결제/담보 정합성 및 팩터 크라우딩(`Z>=3.0`) 차단.
- [x] **SQLite WAL & Mutex Lock**: `indicator_storage.py` 컨텍스트 매니저 통일 및 `StockPriceDB` `_write_lock` 적용으로 동시성 DB Lock 예외 원천 제거.
- [x] **전체 아키텍처 리팩토링 및 내부 순환 참조 0건 달성 (`aa36b526`, 2027-01-02)**:
  - 11개 eager 배럴 `__init__.py`를 PEP 562 lazy export로 전환(13/13 통일, 9개 패키지 콜드 import 합계 **26.05s → 0.86s**), `__all__` 내 존재하지 않는 15개 stale 심볼 제거, `src/backtest/`·`src/feature_store/` `__init__.py` 추가.
  - 9개 역사적 호환 믹스인/래퍼(71.5k LOC)를 `src/{ai,core,risk}/_compat/`로 격리하고 `src/demos/`를 `scripts/demos/`로 이동.
  - 잔여 패키지 내부 파일 2-cycle **5건 → 0건** 완전 제거(`persistence.data_validator → price_adjuster`, `core.fast_lob_engine → _compat._lob_phase_wrappers`, `risk.unified_portfolio_allocator → _compat._upa_phase_wrappers`, `ai.ensemble_scorer → factor_suppression` 단일 리졸버 훅, `risk.allocator_math.py` 리프 모듈 추출).
  - `src/report_multipage.py`(4,211L → 239L 파사드)를 `src/reporting/multipage_{catalog,styles,chrome,market}.py`로 분리하고 `src/__init__.py`(276L → 47L)의 `torch`/SB3 mock을 `src/utils/torch_fallback.py`(`BYPASS_TORCH=1` 전용)로 추출.
  - `tests/test_architecture_boundaries.py`를 8개 불변식 테스트(18패키지 `LAYER_ORDER`, `__init__.py` 전수 검사, lazy 계약, 내부 2-cycle `set()` 고정)로 확장.
- [x] **CI 품질/아키텍처 게이트 강화 (`.github/workflows/ci.yml`)**: `tests/` 통합 스위트 외에 `mypy`, `ruff`, `bandit`, `pip-audit`, `duckdb`, `tests/test_architecture_boundaries.py` 상시 검증.
- **후속 관찰 항목 (`aa36b526`에서 발견)**:
  - `src/reporting/multipage_catalog.py`의 `get_ssot_catalog_sync_report()` 기준, UI 백과사전(`37`개, 예: `leadlag`/`vcp`/`stat-arb`)과 런타임 SSOT(`src/core/strategy_catalog.py`, `44`개, 예: `lead_lag`/`vcp_rule`/`stat_arb`) 간 키 네이밍 불일치 및 7개 신규 전략 UI 카드 미동기화.
  - `trading_system/` 폴더는 코드 0개이나 미추적 로컬 캐시(`trading_system/data/cache/historical_30yr/*.parquet`, `orchestrator.log`)가 남아 있어 보존 중.

---

## 🟡 운영 유지보수, Shadow 승격 대기 & 모니터링 수칙

1. **GitHub Actions Top 20 글로벌 마켓 매트릭스 모니터링**:
   - 학습/사전시드/HPO 배치: `training.yml` (모델 학습 및 아티팩트 캐싱), `preseed.yml` (글로벌 시장 OHLCV/지표 사전 적재), `weekly_hpo.yml` (주간 하이퍼파라미터 최적화).
   - 일일 추론 및 상태 감시: `daily_pipeline.yml` (Top 20 글로벌 시장 분할 추론 및 GitHub Pages 릴리즈), `realtime_monitor.yml` (장중 실시간 감시), `ci.yml` (정적 분석/보안/아키텍처 경계 검증).
2. **실시간 슬리피지 및 결제 정합성 추적**:
   - `trade_logs.db`의 `tracking_error_bps`와 `realized_slippage`를 주기적으로 검토하여 비용 모델(18개 주식 시장 + 28개 멀티에셋 레지스트리) 정합성 유지.
3. **기관 실행 및 선물/레포 라우팅 세션 모니터링**:
   - FIX 4.4 하트비트 세션, IBKR TWS/Gateway 연결 포트, CME/CBOT Futures-Repo 실행 차량 선택(`SmartOrderRouter.select_optimal_execution_vehicle`), Fast LOB 링버퍼 오버플로우 여부 모니터링.
4. **거시 위기 및 4사분면 레짐 모니터링**:
   - VIX > 30 또는 4사분면(`Q1_GOLDILOCKS`~`Q4_DEFLATION_BUST`) 전이 시 `CrisisLevel` 게이트, Safe-Haven 위기 우회(최대 25% 캡), Gate 8 인버스 헤지가 정상 작동하는지 알림 확인.
5. **수익률 개선 연구(`V3~V17`) 실전 승격 게이트 (`SHADOW_ONLY`, `live_promotion=BLOCKED`)**:
   - 핵심 후보 **`V16_macro_defer_b1`** (`18/18` 전환연도, `15/18` 규모격자 vs `R3`, SEC US-54 PIT 지연 스트레스 `+72.36bp`)은 `SHADOW_CANDIDATE_PRIMARY`로 유지하되, ① `DART_API_KEY` 주입 후 한국 22종목 PIT 수집·재검증, ② 유료 상폐 OHLCV 벤더 데이터 확보, ③ 동결 설정 기반 신규 60거래일 전진 모의(`bal_diff=0.00`, `L1<=0.15`) 통과 전까지 실계좌 자동 전환을 보류합니다. 상세 미해결 요건은 [PORTFOLIO_ISSUES_SUMMARY.md](./PORTFOLIO_ISSUES_SUMMARY.md) 및 [V17 결과](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V17_RESULTS.md)를 참조하십시오.
