# ⚙️ 환경 변수 완전 참조 (Configuration Reference)

> **Source**: `src/config.py` — `TradingConfig` dataclass  
> **File**: `.env` (프로젝트 루트 단일 설정 파일), 템플릿: `.env.example`

---

## 1. 시스템 및 데이터베이스

| 변수명 | 기본값 | 타입 | 설명 |
|--------|--------|------|------|
| `DB_DIR` / `DATA_DIR` | *(프로젝트 루트)* | 경로 | DB·캐시 저장 기준 디렉토리 오버라이드 (`_resolve_db_paths()` 적용) |
| `DB_PATH` | `market_indicators.db` | 경로 | 시장 지표 SQLite DB 경로 (상대/절대) |
| `STOCK_PRICE_DB_PATH` | `stock_prices.db` | 경로 | 주가 캐시 SQLite DB 경로 |
| `TRADE_LOGS_DB_PATH` | `trade_logs.db` | 경로 | Execution OMS 감사 로그 및 페이퍼 트레이딩 DB 경로 |
| `STOCK_PRICE_FRESHNESS_DAYS` | `7` | 정수/문자열 | 캐시 유효 기간 (일). 특수값: `none`, `never`, `all`, `-1` → 오프라인 모드 (네트워크 미사용) |
| `DEBUG_MODE` | `False` | bool | 디버그 모드 활성화. `True` 시 학습 샘플을 시장당 3~5개로 제한 |
| `LOG_LEVEL` | `INFO` | 문자열 | 로깅 레벨 (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `MARKET_COSTS_JSON` | *(기본 JSON)* | JSON 문자열 | `MARKET_COST_REGISTRY`(18개 주식 시장) 및 `MULTI_ASSET_COST_REGISTRY`(28개 멀티에셋) 마찰비용 오버라이드 JSON |

### 경로 해석 규칙
- 상대 경로 지정 시 프로젝트 저장소 루트(`.`) 기준으로 해석되며, `DB_DIR` 또는 `DATA_DIR` 설정 시 해당 디렉토리 하위로 해석됩니다 (`TradingConfig._resolve_db_paths()`).
- 절대 경로 지정 시 그대로 사용됩니다

### 오프라인 모드
`STOCK_PRICE_FRESHNESS_DAYS`를 `none`으로 설정하면 네트워크 요청 없이 로컬 DB 캐시만 사용합니다:
```ini
STOCK_PRICE_FRESHNESS_DAYS=none
```

---

## 2. 데이터 수집 및 추론

| 변수명 | 기본값 | 타입 | 설명 |
|--------|--------|------|------|
| `UPDATE_INTERVAL` | `0` | 정수 | 종목 데이터 수집 간 대기 시간 (초). 0 = 대기 없음 |
| `INFERENCE_TARGET` | `ALL` | 콤마 구분 | 추론 대상 시장 (`CORE_5`, `TOP_20`, `ALL`, `KRX`, 또는 20개 개별 글로벌 마켓 코드) |
| `BACKTEST_YEARS` | `5` | 정수/`all` | 백테스트 기간 (년). `all` = 전체 데이터 |
| `ENABLE_LIVE_OPTIONS_FETCH` | `False` | bool | 실시간 옵션 체인 API 호출 활성화 여부 |
| `CROSS_SECTION_NORM_METHOD`| `percentile_rank` | 문자열 | 44대 등록 전략 점수 횡단면 정규화 방식 (`percentile_rank`, `gaussian_cdf`) |
| `PREDICTION_OUTPUT_LIMIT` | *(선택)* | 정수 | `PredictionReporter` 리포트 출력 종목 수 상한 (`--prediction-limit` / `--output-limit` 연동) |
| `MAX_COUNTRY_WEIGHT` | *(포트폴리오 한도)* | 실수 | 글로벌 포트폴리오 단일 국가 최대 투자 비중 캡 |

---

## 3. AI 모델 학습 및 하이퍼파라미터

| 변수명 | 기본값 | 타입 | 설명 |
|--------|--------|------|------|
| `TRAIN_SAMPLE_SP500` | `50` | 정수/`%`/`all` | SP500 층화 샘플링 종목 수. `all` = 전량, `50%` = 절반 |
| `TRAIN_SAMPLE_KRX` | `50` | 정수/`%`/`all` | KRX(KOSPI+KOSDAQ) 층화 샘플링 종목 수 |
| `TRAIN_START_DATE` | `2023-01-01` | 날짜 | 학습 데이터 시작일 (YYYY-MM-DD) |
| `TRAIN_SEED` | `42` | 정수/`none` | 학습 데이터 층화 샘플링 시드. `none` = 무작위 |
| `SKIP_TRAINING` | `False` | bool | `True` 시 기존 모델 파일 재사용 (학습 건너뛰기) |

### 학습 샘플 크기 설정 예시
```ini
# 전량 학습 (3,379 종목 전체)
TRAIN_SAMPLE_SP500=all
TRAIN_SAMPLE_KRX=all

# 시장당 100개씩 층화 샘플링
TRAIN_SAMPLE_SP500=100
TRAIN_SAMPLE_KRX=100

# 비율 기반 (SP500의 50%, KRX의 30%)
TRAIN_SAMPLE_SP500=50%
TRAIN_SAMPLE_KRX=30%
```

---

## 4. 브로커 및 실거래 주문 관리 (Execution OMS)

| 변수명 | 기본값 | 타입 | 설명 |
|--------|--------|------|------|
| `BROKER_TYPE` | `KIS` | 문자열 | 브로커 타입 (`KIS` = 한국투자증권, `KIWOOM`, `DAISHIN` 등) |
| `MOCK_TRADING_ENABLED` | `True` | bool | 모의투자 모드 활성화 (`False` 시 실계좌 주문 가능) |
| `REALTIME_TRADE_ENABLED` | `False` | bool | 실시간 자동 주문 활성화 여부 |
| `REALTIME_MAX_ORDER_VALUE_KRW` | `50,000,000` | 정수 | 건당 최대 주문 금액 (원) |
| `PORTFOLIO_CAPITAL_KRW` | *(자본금 설정)* | 실수 | KRW 기준 포트폴리오 기준 자본금 (`UnifiedPortfolioAllocator` / OMS 사이징) |
| `PORTFOLIO_CAPITAL_USD` | *(자본금 설정)* | 실수 | USD 기준 포트폴리오 기준 자본금 (USD 우선 표기 및 글로벌 리밸런싱 기준) |
| `REALTIME_STATE_DB` | *(선택 경로)* | 경로 | 실시간 데몬/모니터 상태 SQLite DB 경로 |
| `KIS_MOCK_APP_KEY` | *(빈 문자열)* | 문자열 | KIS 모의투자 App Key |
| `KIS_MOCK_APP_SECRET` | *(빈 문자열)* | 문자열 | KIS 모의투자 App Secret |
| `KIS_MOCK_ACCOUNT` | *(빈 문자열)* | 문자열 | KIS 모의투자 계좌번호 |
| `KIWOOM_ACCOUNT` | *(빈 문자열)* | 문자열 | 키움증권 계좌번호 (`BROKER_TYPE=KIWOOM` 사용 시) |
| `KILL_SWITCH` | `0` | `0`/`1` | 하드웨어 킬 스위치 (1 설정 시 신규 주문 100% 즉시 차단) |
| `ENABLE_INVERSE_HEDGE` | `True` | bool | Gate 8 합성 인버스 헤지 활성화 여부 (Bear/Crisis 국면) |

---

## 5. 외부 데이터 및 AI/LLM API 설정

| 변수명 | 기본값 | 타입 | 설명 |
|--------|--------|------|------|
| `DART_API_KEY` | *(빈 문자열)* | 문자열 | 금융감독원 DART 전자공시 API 키 (국내 공시·재무 이벤트 수집) |
| `ECOS_API_KEY` | *(빈 문자열)* | 문자열 | 한국은행 ECOS 경제통계 API 키 (국내 금리·거시지표 수집) |
| `FRED_API_KEY` | *(빈 문자열)* | 문자열 | 미국 연준 FRED API 키 (글로벌 금리·신용스프레드·매크로 수집) |
| `LLM_PROVIDER` | `gemini` | 문자열 | LLM 제공자 (`openai`, `gemini`, `deepseek`) |
| `OPENAI_API_KEY` | *(빈 문자열)* | 문자열 | OpenAI API 키 |
| `OPENAI_MODEL` | `gpt-4o-mini` | 문자열 | OpenAI 모델명 |
| `GEMINI_API_KEY` | *(빈 문자열)* | 문자열 | Google Gemini API 키 |
| `GEMINI_MODEL` | `gemini-1.5-flash` | 문자열 | Gemini 모델명 |
| `DEEPSEEK_API_KEY` | *(빈 문자열)* | 문자열 | DeepSeek API 키 |
| `DEEPSEEK_MODEL` | `deepseek-chat` | 문자열 | DeepSeek 모델명 |

> **참고**: LLM/외부 API 키가 미설정되어도 로컬 FinBERT 감성 엔진 및 44대 전략 파이프라인 정량 예측(yfinance/캐시 기반 폴백)은 정상 작동합니다.

---

## 6. 텔레그램 알림

| 변수명 | 기본값 | 타입 | 설명 |
|--------|--------|------|------|
| `TELEGRAM_BOT_TOKEN` | *(빈 문자열)* | 문자열 | 텔레그램 봇 토큰 (BotFather에서 발급) |
| `TELEGRAM_CHAT_ID` | *(빈 문자열)* | 문자열 | 파이프라인 알림 수신 대상 채팅방 ID |
| `TELEGRAM_AUTHORIZED_USER_IDS` | *(빈 문자열)* | 콤마 구분 정수 | 봇 명령 허가 사용자 ID 목록 |

---

## 7. 주요 퀀트 & 시스템 상수 일람

| 위치 | 상수 | 값 | 설명 |
|------|------|----|------|
| `config.py` | `ensemble_return_multiplier` | `20.0` | ensemble_score → expected_return 환산 계수 (20일 기준) |
| `config.py` | `min_daily_volume_krx` | `500,000,000.0` | KRX 최소 일평균 거래대금 (5억 원) |
| `config.py` | `min_daily_volume_sp500` | `1,000,000.0` | US 최소 일평균 거래대금 ($1M USD) |
| `config.py` | `slippage_krx_market_order` | `0.005` | KRX 시가 슬리피지 기본값 (0.5%) |
| `run_pipeline.py` | `_CPU_WORKERS` | `os.cpu_count()` | 병렬 작업자 수 |
| `run_pipeline.py` | `_PER_SYMBOL_TIMEOUT` | `30` | 종목당 타임아웃 (초) |
| `network_clients` | `adaptive_timeouts` | `connect=8s, read=15s` | 소스별 개별 적응형 타임아웃 및 지터 백오프 (전역 락 제거) |
| `earnings_data.py` | `dynamic_filing_lag` | `KRX: 45d, US: 40d` | 시장별 법정 공시 시차 및 실공시일(`filing_date`) 즉시 우선 반영 |
| `prediction_model.py` | `horizons` | `[1,3,5,10,20,60,120,200]` | 예측 horizon |
| `prediction_model.py` | `surge_horizons` | `[1,3,5,20]` | Surge horizon |
| `prediction_model.py` | `surge_threshold` | `0.20` | 급등 임계치 (20%) |
| `prediction_model.py` | `us_etf_lag_shift` | `shift(1)` | Lead-Lag US 섹터 ETF 1일 시차 Shift |
| `score_normalizer.py`| `percentile_rank` | `[0.0, 1.0]` | 44대 등록 전략 출력 횡단면 균일 분산 점수 정규화 |
| `strategy_catalog.py` | `STRATEGY_CATALOG` | `44개 전략 (SSOT)` | 44대 등록 전략 메타데이터, 예측 horizon 계층(`slow`/`medium`/`fast`) 및 알파 반감기 단일 원천 |
| `config.py` | `Cost Registries` | `18 Equity + 28 Multi-Asset` | `MARKET_COST_REGISTRY`(18개 주식 시장) 및 `MULTI_ASSET_COST_REGISTRY`(28개 멀티에셋) = 총 46개 자산 비용 레지스트리 |
| `regime_detector.py` | `FourQuadrantMacroEngine` | `Q1~Q4 4사분면` | `Q1_GOLDILOCKS`, `Q2_REFLATION`, `Q3_STAGFLATION`, `Q4_DEFLATION_BUST` 및 7개 자산 슬리브 리스크 패리티 |
| `multi_asset_engine.py` | `_apply_diversified_vol_waterfill` | `max_scale=1.38` | 비위기 저변동 콘탱고 국면 다각화 포트폴리오 목표 변동성 워터필 배분 (`13.46%` CAGR) |
| `ensemble_scorer.py` | V3 §8.4 Explicit BPS Contract | `gross/cost/net_expected_bps` | `horizon_days`, `gross_expected_bps`, `incremental_cost_bps`, `net_expected_bps`, `net_expected_return`, `risk_scale` 단일 계약 출력 |
| `ensemble_scorer.py` | 44대 전략 앙상블 | 44개 Factor/Model (`39~44` 신규 포함) | 44대 전략 동적 가중치 결합 (2D 레짐 가중치 합 strictly = 1.0000) |
| `ensemble_scorer.py` | Missing Strategy Weight | `Dynamic Zero-Weight` | 미산출 전략 가중치 0 처리 및 활성 전략 가중치 재정규화 |
| `ensemble_scorer.py` | Microstructure Cost | STT/SEC + Spread + Impact | KOSPI 0.15%, KOSDAQ 0.15%, US SEC 0.003%, 동적 스프레드, Kyle/Almgren 시장충격 |
| `ensemble_scorer.py` | Dynamic RankIC Weighting | `30-Day Rolling RankIC` | 실현 예측력 기반 44대 알파 가중치 동적 스케일링 |
| `unified_portfolio_allocator.py` | 4-Model Regime Blending | `BL+HERC+RP+CVaR` | 레짐 기반 최적화 모델 동적 혼합 가중치 |
| `unified_portfolio_allocator.py` | Non-linear Impact Penalty | `1.5-power (3/2승)` | Gatheral & Almgren-Chriss 비선형 시장충격 비용 패널티 |
| `unified_portfolio_allocator.py` | EWMA Covariance Matrix | `lambda = 0.94` | RiskMetrics 표준 지수이동평균 변동성/공분산 추정 |
| `portfolio_allocator.py`| `HRP Ledoit-Wolf delta` | `0.15` | 공분산 행렬 수축 강도 |
| `portfolio_allocator.py`| `Continuous Leland Bands` | `[0.5%, 5.0%]` | 연속 비례 No-Trade 버퍼 밴드 ($c \cdot \text{Cost}_i / \sigma_i$) |
| `almgren_chriss.py` | `risk_aversion_lambda` | `1e-6` | 충격과 타이밍 리스크 절충 최적 집행 트랜치 파라미터 |
| `oms_safety_gates.py` | `OMS_POLICY_VERSION` & `12 Gates` | `"2026.12.23-v1"` / `5%·15%·25%` | `resolve_asset_policy()`: 단일주 `5%`, 브로드ETF `15%`, 안전자산 `25%` 상한 + Gates 1~12 (슬라이스 2,000만원/가격/서킷 29.5%/섹터 25%/ADV 1.5%/현금/Gate 8 헤지·우회/Gate 9 자본보존/Gate 10 45bps·500ms/Gate 11 VPIN 0.82·IRR 0.70/Gate 12 결제·Z>=3.0) |
| `fx_validation.py` | `validate_order_fx_record` | `max_age_days=7.0`, `dev=0.20` | 실주문용 ISO 통화·허용 소스·UTC 시점(`observed_at <= received_at <= decision_at`)·JPY 100단위 fail-closed 검증 (폴백 환율 차단) |
| `corporate_actions.py` | `resolve_delisting_settlement` | `merger / recovery / terminal_loss` | 합병 주식교환비·회수율·지연 정산(receivable) 통합 상폐 정산 헬퍼 |
| `smart_order_router.py` | `Global Venue & Futures-Repo` | `Multi-Venue + CME/CBOT` | 글로벌 거래소 라우팅, 2차 베뉴 페일오버 및 `select_optimal_execution_vehicle`(선물·레포 대용 차량 선택) |
| `rl_execution_agent.py` | `Dynamic Order Slicing` | `Q-learning Policy` | 강화학습 기반 시장 충격 및 기회비용 최소화 최적 주문 분할 |
| `fast_lob_engine.py` | `Zero-Copy Ring Buffer` | `65,536 entries` | GC 오버헤드 없는 마이크로초 단위 Level 3 호가 매칭 및 Hawkes 점 과정 강도 |
| `fix_protocol_engine.py`| `FIX 4.4 DMA Protocol` | `Heartbeat 30s` | 기관 전용 초고속 Direct Market Access 주문 집행 세션 |
| `interactive_brokers.py`| `IBKR TWS/Gateway Client` | `Port 7497/4002` | EClient/EWrapper 소켓 인터페이스 기반 글로벌 브로커 체결 연동 |
| `trading_agent.py` | `ATR_LOOKBACK_DAYS` | `14` | ATR 계산 Lookback 기간 |
| `trading_agent.py` | `ATR_MULTIPLIER` | `2.5` | ATR 손절 및 트레일링 스탑 승수 |
| `trading_agent.py` | `CORRELATION_BLOCK_THRESHOLD` | `0.85` | 포트폴리오 상관관계 BLOCK(매수 차단) 임계치 |
| `trading_agent.py` | `CRISIS_RISK_CAP` | `NONE: 2%, WATCH: 1.5%, ACTIVE: 1%, SEVERE: 0%` | 위기 레벨별 단일 종목 최대 리스크 캡 |

