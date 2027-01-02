# 🧪 테스트 및 검증 가이드 (Test & Verification Guide)

> **Last Updated**: 2027-01-02 (`aa36b526` 반영)  
> **Architecture**: Single-Root `src/` (`484` Python files, `18` subpackages, **0 SCCs / 0 upward layer violations / 0 intra-package 2-cycles**, **13/13 PEP 562 lazy packages**)  
> **Test Inventory**: `tests/` active suites + `tests/legacy_archived/` (`850` tracked files, invoked via `.github/workflows/legacy_tests.yml`) + `tests/e2e_r1_r2/` + `scripts/research_return_improvement/` (`36` modules)

---

## 1. 테스트 및 정적 분석 아키텍처

프로젝트는 과거 `trading_system/` 이중 트리 구조를 `25bc22f9`에서 완전히 통합하고, `.github/workflows/dual_tree_parity.yml`을 폐기했습니다. 현재 모든 코드와 테스트는 단일 루트 `src/` 및 `tests/` 아래에서 실행되며, `.github/workflows/ci.yml`과 AST 기반 레이어 경계 테스트가 무결성을 보증합니다.

| 계층 | 대상 / 도구 | 목적 |
|------|-------------|------|
| **1. 레이어 DAG & 인터페이스** | `tests/test_architecture_boundaries.py`, `tests/test_full_architecture_interfaces.py` | 18개 패키지 `LAYER_ORDER` 단방향 DAG(**0 SCCs**, 역방향 0건), **0 intra-package 2-cycles**, `13/13` PEP 562 lazy `__init__.py` 계약, 전체 서브패키지 `__init__.py` 존재, `torch_fallback.py` 외 `sys.modules` 변이 차단 |
| **2. 44대 전략 & 레포트** | `tests/test_canonical_31_strategies.py`, `tests/test_multi_asset_engine_unit.py` | `src/core/strategy_catalog.py` SSOT, `src/reporting/`, 4Q 매크로 & 46자산 리스크 패리티 검증 |
| **3. 통화/FX/상폐 무결성** | `tests/test_currency_display.py`, `tests/test_global_universe_and_fx.py`, `tests/test_benchmark_honesty_regression.py` | USD 우선+KRW 보조, fail-closed FX(`fx_validation.py`), 상폐 정산(`corporate_actions.py`), 비스케일 벤치마크 격리 회귀 감시 |
| **4. V3~V17 OMS/원장/연구 회귀** | `tests/test_return_improvement_v3.py` ~ `v17.py`, `tests/test_backtester_reliability.py` | 미체결 네팅, `_db_settled_qty` 전량청산, 2단계 `SELL→BUY` W6 `0/60`, SEC US-54 PIT, `V16_macro_defer_b1` 검증 |
| **5. P0/P1/P2 보안·런타임 회귀** | `tests/test_p0_runtime_regression.py`, `tests/test_p1_architecture_regression.py`, `tests/test_p2_security_ci_regression.py` | OMS 안전 게이트, SQLite WAL 동시성, CI 보안/품질 경계 회귀 검증 |
| **6. E2E 통합 파이프라인** | `tests/e2e_r1_r2/` | 모의 시장 데이터 기반 종단간 파이프라인 실행 및 산출물 정합성 |
| **7. CI 정적·보안 게이트** | `.github/workflows/ci.yml` (`ruff`, `mypy`, `bandit`, `pip-audit`, `duckdb`) | 린트, 정적 타입 체크, 보안 취약점 스캔, 의존성 CVE 감사 |

---

## 2. 핵심 검증 명령어 (Single-Root `src/`)

### 2.1 아키텍처 경계 및 핵심 회귀 스위트 (빠른 필수 점검)

```powershell
# 아키텍처 경계(0 SCC), 전체 인터페이스, 멀티에셋, 통화표기, 글로벌 유니버스, P0~P2 회귀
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

### 2.2 E2E R1/R2 및 전략/문서 계약 테스트

```powershell
# E2E 종단간 파이프라인 스위트
.venv\Scripts\python -m pytest tests/e2e_r1_r2/ -v

# 전략 보고/문서/OMS 계약 검증
.venv\Scripts\python -m pytest `
  tests/test_canonical_31_strategies.py `
  tests/test_adversarial_challenger_m2.py `
  tests/test_phase45_adversarial_oms_benchmark.py `
  tests/test_phase46_adversarial_oms_benchmark.py -v
```

### 2.3 코드 커버리지 및 전체 스위트

```powershell
# 단일 루트 src/ 커버리지 측정 (구 --cov=trading_system/src 대체)
.venv\Scripts\python -m pytest tests/ --cov=src --cov-report=term-missing

# CI 정적 분석 / 보안 스캔 (.github/workflows/ci.yml 준거)
.venv\Scripts\python -m ruff check src/
.venv\Scripts\python -m mypy src/
.venv\Scripts\python -m bandit -r src/
```

---

## 3. 30년 벤치마크 및 GHA 아티팩트 무결성 검증

> ⚠️ **주의**: 레거시 `benchmarks/30year/status.json`(104.49% CAGR)은 사후 연간 스케일링이 적용된 **`QUARANTINED` (`verified=false`)** 스냅샷입니다. 공식 성과 검증에는 반드시 아래 비스케일 산출물을 사용하십시오.

```powershell
# 비스케일 30년 글로벌 TAA 백테스트 검증 (benchmarks/30year_honest/backtest_30year_summary.json)
.venv\Scripts\python scripts/verify_30year_backtest.py

# 106-종목 PIT M1~M4 백테스트 검증
.venv\Scripts\python scripts/verify_30year_stock_universe_backtest.py

# GitHub Actions 배치 산출물 및 GitHub Pages 검증 (strict 모드)
.venv\Scripts\python scripts/verify_gha_artifacts.py --result-dir result --gh-pages-dir gh-pages --strict

# 벤치마크 무결성(사후 스케일링 차단/격리) 회귀 테스트
.venv\Scripts\python -m pytest tests/test_benchmark_honesty_regression.py -v
```

| 공식 검증 기준 (Unscaled / Honest) | 산출물 경로 | 핵심 검증 지표 |
|---|---|---|
| **30-Year Global TAA (18지표, 8,132일)** | `benchmarks/30year_honest/backtest_30year_summary.json` | Net CAGR **9.09%**, Sharpe **0.59**, MDD **-22.50%**, `return_multiplier=1.0`, `synthetic_rows=0` |
| **30-Year Multi-Asset 4Q Macro (KRW 1.45× CD91, 8,000 평일봉)** | `benchmarks/30year_multi_asset/backtest_30year_summary.json` | Net CAGR **14.39%**, Vol **15.93%**, Sharpe **0.80**, MDD **-23.28%**, `lookahead_check_status=PASS` (9/9) |
| **30-Year Multi-Asset 4Q Macro (USD 1.00×, 8,000 평일봉)** | `benchmarks/30year_multi_asset_usd1x/backtest_30year_summary.json` | Net CAGR **10.82%**, Vol **9.81%**, Sharpe **0.89**, MDD **-18.13%**\*, `lookahead_check_status=PASS` (9/9) |
| **30-Year Multi-Asset 4Q Macro (No-FX 1.00×, 8,000 평일봉)** | `benchmarks/30year_multi_asset_nofx/backtest_30year_summary.json` | Net CAGR **11.04%**, Vol **9.67%**, Sharpe **0.92**, MDD **-20.83%**, `lookahead_check_status=PASS` (9/9) |
| **M1–M4 PIT Stock Universe (106종목, 8,000일)** | `benchmarks/comparison/after_metrics.json` | Net CAGR `9.85% -> 12.67%`, Sharpe `0.88 -> 1.16`, MDD `-13.94% -> -13.35%` |

---

## 4. 트러블슈팅 및 작성 원칙

1. **Import 경로**: 모든 테스트는 프로젝트 루트에서 `from src...` 단일 경로만 임포트해야 합니다. 레거시 `trading_system/` 경로 참조는 금지됩니다.
2. **외부 네트워크 격리**: 단위 테스트는 `tmp_path`, `monkeypatch`, 로컬 픽스처 DB를 사용하여 외부 API 장애에 독립적으로 동작하도록 유지합니다.
3. **Shadow 승격 및 외부 선행 요건**: 수익률 개선 연구 스위트(`test_return_improvement_v3..v17.py`) 및 `scripts/research_return_improvement/` 실험은 `SHADOW_ONLY=True` 기준으로 검증되며, `DART_API_KEY`·유료 상폐 OHLCV·신규 60거래일 전진 모의 운용 완료 전까지는 실계좌 자동 승격이 차단됩니다.
4. **패키지 경계 준수**: 새 모듈 작성 후 반드시 `tests/test_architecture_boundaries.py`를 통과해 `0 SCCs`를 유지해야 합니다.
