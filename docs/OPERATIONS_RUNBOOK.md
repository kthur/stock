# 운영 런북 (Operations Runbook)

실거래 및 44대 등록 전략 예측 파이프라인 운영 시 반드시 지켜야 할 절차와 장애 대응 가이드입니다. **코드보다 운영 절차가 먼저다.**

---

## 1. 기본 원칙

| 항목 | 값 |
|------|------|
| 실매매 기본값 | **비활성** (`REALTIME_TRADE_ENABLED` 미설정 = DRY_RUN) |
| 실매매 활성 조건 | `REALTIME_TRADE_ENABLED=true` + 브로커 실연결 + 비시뮬레이션 |
| 주문 금액 상한 | `REALTIME_MAX_ORDER_VALUE_KRW` (기본 5,000만 원/건) |
| 위기 게이트 | CrisisLevel.SEVERE → 신규 주문 계획 전체 차단 |
| 킬 스위치 | `KILL_SWITCH` 파일 또는 `KILL_SWITCH=1` env |
| 12대 안전 게이트 | `oms_safety_gates.py` (Gate 1~12): 슬라이스(2,000만원), 가격, 종목 상한(5%), 서킷브레이커(29.5%), 섹터(25%), ADV(1.5%), 현금/마진(+7.1~7.8), Gate 8 인버스 헤지(+8.1, Safe-Haven 위기 우회 최대 25%), Gate 9 자본 보존(`Net <= Gross`), Gate 10 역풍 충격(<=45 bps / 500 ms), Gate 11 Hawkes-VPIN(<=0.82)/IRR(>=0.70), Gate 12 결제·크라우딩(Z>=3.0) |

실매매를 켜기 전에 아래 **체크리스트**를 통과해야 한다.

---

## 2. 파이프라인 실행

```bash
# 정기 배치 (44대 등록 전략 학습 + 추론 + 횡단면 정규화 + 2D 앙상블 + UnifiedPortfolioAllocator + 리포트 생성)
.venv/Scripts/python.exe -m src.run_pipeline

# 훈련 스킵 (기존 모델 재사용 — 빠른 재추론)
.venv/Scripts/python.exe -m src.run_pipeline --skip-training

# 특정 시장 및 Top 20 글로벌 마켓 매트릭스 실행
.venv/Scripts/python.exe -m src.run_pipeline --target KOSPI
.venv/Scripts/python.exe -m src.run_pipeline --target SP500
.venv/Scripts/python.exe -m src.run_pipeline --target KRX
.venv/Scripts/python.exe -m src.run_pipeline --target TOP_20 --prediction-limit 50
```

**반드시 성공해야 하는 검증 (실패 시 파이프라인 자체가 raise):**

| 검증 | 조건 |
|------|------|
| 핵심 출력 파일 | `pipeline_result.txt`, `surge_predictions.txt`, `ensemble_predictions.txt`, `strategy_data_coverage_report.txt` 및 전략별 예측 파일 + 7페이지 정적 대시보드(`gh-pages/index.html`, USD-Primary/KRW-Secondary) 존재 + 비어있지 않음 |
| 빈 추론 | `predict_all` 결과가 비면 런타임 오류 → 날짜 릴리즈 없음 |
| 전 종목 수익률 0.0 | 모든 expected return이 0.0이면 실패 (모델 고장 시그니처) |
| 심볼 손상 | order_plans에 `{`(dict 문자열) 심볼 또는 target_price<10 이면 실패 |
| 지표 신선도 | VIX/USDKRW 최신 날짜가 7일 초과면 실패 (크라이시스 게이트 입력) |
| 지표 값 범위 | 이름별 경계(VIX 5~150, usdkrw 900~3000 등) 벗어나면 저장 거부 |

---

## 3. 킬 스위치 (Kill Switch)

**언제**: 시스템 오작동, 계좌 이상, 시장 비정상, 원인 불명 매수가 발생하면 즉시.

### 3.1 활성화 방법 (3가지 모두 동일 효과)

```bash
# 1) 파일 방식 (가장 확실)
#     프로젝트 저장소 루트(`.`) 디렉토리에 빈 파일 생성
New-Item -ItemType File .\KILL_SWITCH

# 2) 환경변수 방식 (프로세스 재시작 시 유지됨)
$env:KILL_SWITCH = "1"

# 3) 코드 내 호출
.venv\Scripts\python -c "from src.execution.kill_switch import engage; engage('사유')"
```

### 3.2 킬 스위치가 하는 일

- `ExecutionOMSEngine.generate_order_plan` → 신규 주문 계획 **전체 차단**
- `TradeExecutor.execute` → 신규 매수/매도 **전체 차단**
- 단, `force_liquidate=True`로 호출하는 **긴급 청산 매도는 허용** (포지션 정리 용도)

### 3.3 상태 확인

```bash
Get-Content .\kill_switch_state.json   # engaged/disengaged + 사유 + 시각
Test-Path .\KILL_SWITCH                # 파일 존재 확인
```

### 3.4 해제

```bash
Remove-Item .\KILL_SWITCH
# 또는 코드: disengage()
```

**주의**: 원인을 기록하고 해결한 뒤에만 해제할 것. 해제 후 첫 주문은 소액으로 확인.

---

## 4. 실매매 활성화 체크리스트

실거래를 시작하기 전:

- [ ] `REALTIME_TRADE_ENABLED` 가 의도적으로 `true`로 설정됐는가 (기본 false)
- [ ] `BROKER_TYPE` 이 올바른가 (`KIS` → `KOREA_INVESTMENT` 별칭, 그 외 `KIWOOM/DAISHIN/...`)
  - 잘못된 값이면 설정 로드 시점에 **명시적 오류로 즉시 종료** (조용한 기본 브로커 대체 없음)
- [ ] 브로커가 실연결(비시뮬레이션) 상태인가
- [ ] `MOCK_TRADING_ENABLED` 의도 확인
- [ ] `REALTIME_MAX_ORDER_VALUE_KRW` 상한 확인
- [ ] `KILL_SWITCH` 파일이 없어야 실거래 가능 (있으면 계획 생성 자체가 차단)
- [ ] VIX/USDKRW 지표 및 수신 메타데이터가 최근(7일 이내)인가 — `usdkrw_received_at` 실시간 UTC 기록 및 `fx_validation.py` (`validate_order_fx_record`) fail-closed 검증 통과 여부 (폴백/역전 환율 실주문 차단)
- [ ] 통화 변환 및 표기(`src/utils/currency_display.py`): USD 우선 + KRW 보조 표기 및 해외 주식 주문 시 USD 환산 단가 정상 여부
- [ ] 주문수량 및 원장 정합성(`oms_engine.py`): KRX 10주/US 1주 정수 절사(`floor`), `_db_settled_qty` 기반 전량 청산 및 미체결 네팅·2단계 `SELL→BUY` 순서 준수 확인
- [ ] 자산군 정책 한도(`OMS_POLICY_VERSION = "2026.12.23-v1"`, `resolve_asset_policy`): 단일주 `<=5%`, 브로드ETF `<=15%`, 안전자산/Safe-Haven 우회 `<=25%` 캡 확인
- [ ] 상장폐지·거래불가 종목 차단: `non_tradable_symbols` 주문/자동 청산 잠금 및 `corporate_actions.py` 정산 반영 여부 확인
- [ ] Shadow vs 실계좌 승격 게이트: `PORTFOLIO_RETURN_IMPROVEMENT` 연구 후보(`V16_macro_defer_b1` 등)는 `SHADOW_ONLY=True` 상태이므로, `DART_API_KEY`·유료 상폐 OHLCV·신규 60거래일 전진 모의 통과 전 실거래 자동 승격 금지
- [ ] 12대 OMS 게이트(Gate 9 `Net Equity <= Gross Equity`, Gate 10 `<=45 bps / 500 ms`, Gate 11 Hawkes/VPIN·IRR, Gate 12 결제·크라우딩) 통과 여부 점검
- [ ] FIX 4.4 세션 점검: Heartbeat(30s) 정상 수신 및 TargetCompID/SenderCompID 일치 여부 확인
- [ ] IBKR Gateway/TWS 상태 점검: API Port(7497/4002) 리스닝 및 클라이언트 ID 충돌 여부 확인
- [ ] Fast LOB Ring Buffer 점검: 65,536 고정 버퍼 포인터 랩어라운드 및 Hawkes 점 과정 모니터링
- [ ] SmartOrderRouter 페일오버 및 CME/CBOT Futures-Repo 차량 선택(`select_optimal_execution_vehicle`) 점검: 1차 베뉴 타임아웃 시 페일오버 및 대규모 주문 선물/레포 실행 라우팅 정상 여부

---

## 5. 장애 대응

| 증상 | 1차 조치 | 2차 조치 |
|------|----------|----------|
| 예상 외 매수 주문 발생 | **킬 스위치 즉시 활성화** (3.1) | order_plans/execution_logs 조회, 포지션 청산 |
| 파이프라인 실패 (검증 raise) | 로그 확인 (`logs/pipeline.log*`) | 원인 수정 후 재실행. 실패한 날짜는 재발행하지 말 것 |
| FIX 세션 연결 끊김 (MsgSeqNum 오류) | FIX 세션 재설정 (`ResetSeqNumFlag=Y`) | 방화벽 포트 및 FIX 엔진 로그 확인 |
| IBKR API 연결 거부 | TWS/Gateway 재시작 및 API 설정 확인 | "Enable ActiveX and Socket Clients" 체크 및 Trusted IP 점검 |
| SOR 베뉴 라우팅 실패 | 심볼 접미사(`.KS`, `.KQ`) 포맷 점검 | 단일 브로커 직접 지정 모드로 전환 |
| Fast LOB 버퍼 오버플로우 | 메모리 링버퍼 크기 증설 | 틱 데이터 다운샘플링 또는 큐 드레인 스레드 점검 |
| VIX가 갑자기 100 이상 | 지표 sanity 게이트가 저장 거부(VIX 5~150) | yfinance 데이터 확인, `market_indicators` 테이블 수동 점검 |
| 추론 결과 0건 | 빈 결과 → 파이프라인 실패(의도된 동작) | 데이터 페치 실패 원인 확인 (유니버스/가격 캐시) |
| 심볼이 `{...}` 형태 | OMS 게이트가 차단 + 검증 실패 | upstream 전략(앙상블) dict 변환 버그 점검 |
| 주문 체결 안 됨 | DRY_RUN 모드인지 확인 (mode=dry_run) | 브로커 연결 상태 확인 |
| 텔레그램 알림 안 옴 | `is_enabled()`: placeholder 토큰이면 비활성으로 간주 | 실제 봇 토큰(콜론 포함) + chat_id 설정 |

---

## 6. 데이터 무결성 점검

| 점검 | 명령/방법 | 기준 |
|------|-----------|------|
| 유니버스 신선도 | `get_universe_max_age_days()` | ≤ 30일 (기본 `universe_refresh_days`) |
| 지표 최신일 | `SELECT MAX(date) FROM market_indicators WHERE name='VIX'` | 7일 이내 |
| 펀더멘탈 분기 여부 | fundamentals 테이블 `fiscal_period` | `quarterly` 우선 (annual은 fallback), 동적 Filing Lag (KRX 45d, US 40d) 적용 |
| 가격 조정 컨벤션 | Tier1(yfinance)=조정, Tier2~4=비조정 → 분할 역조정 적용됨 | 최근 가격 수준 보존 |
| order_plans 수량 | `SELECT symbol, quantity, target_amount, target_price FROM order_plans` | KRX 10주 배수, US 1주 |
| OMS Gate 8 헤지 주문 | `SELECT * FROM order_plans WHERE symbol IN ('114800', '252670', 'PSQ', 'SQQQ')` | Bear/Crisis 시 델타 헤지 정상 발주 여부 |

---

## 7. 상태 파일 / DB 위치 (단일 루트 또는 `DB_DIR` / `DATA_DIR` 지정 경로)

| 항목 | 경로 (`DB_DIR`/`DATA_DIR` 미지정 기본값) |
|------|--------------------------------------|
| 킬 스위치 파일 | `./KILL_SWITCH` |
| 킬 스위치 상태 | `./kill_switch_state.json` |
| 거래 로그 | `./trade_logs.db` (`TRADE_LOGS_DB_PATH` 오버라이드 가능, `order_plans`, `execution_logs`) |
| 지표 DB | `./market_indicators.db` (`DB_PATH`) |
| 주가 DB | `./stock_prices.db` (`STOCK_PRICE_DB_PATH`) |
| 파이프라인 로그 | `./logs/pipeline.log*` |
| GitHub Actions 워크플로우 | `.github/workflows/daily_pipeline.yml`, `training.yml`, `preseed.yml`, `weekly_hpo.yml`, `realtime_monitor.yml`, `ci.yml` |
