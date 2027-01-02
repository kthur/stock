# P2 · P3 · P4 재검증 및 후속 조치 보고서 (2027-01-02)

> **Status**: `SHADOW_ONLY` / `live_promotion=BLOCKED`  
> **Artifact**: [benchmarks/p2_p3_p4_reverified_20270102.json](file:///c:/Users/kyung/project/stock/benchmarks/p2_p3_p4_reverified_20270102.json)  
> **Code Added/Updated**: [scripts/export_filing_sentiment_pit.py](file:///c:/Users/kyung/project/stock/scripts/export_filing_sentiment_pit.py), [src/risk/carry_and_factor_sleeve.py](file:///c:/Users/kyung/project/stock/src/risk/carry_and_factor_sleeve.py) (`internal_fx_hedge_active` double-hedge guard)

---

## 1. Track A — Swarm P2 & 실데이터 활성화

### 1.1 PIT 슬리브 실측 복구 현황
| 슬리브 | 소스 | 결과 | 비고 |
|---|---|---|---|
| **US 내부자 (`trans_code` 수정 후)** | `data/cache/sec_pit/us_insider_filings.parquet` (`105`행) | `OK`, 활성 `2`종목 (**음수 `2` / 양수 `0`**) | 기존 매도→양수 매수 부호 반전 완전 제거 (`weight=0.0` 격리 유지) |
| **KR 내부자 (`rcept_dt` 수정 후)** | `data/cache/dart_pit/krx_insider_filings.parquet` (`6,176`행) | `OK`, 활성 **`29`종목** | 기존 `UNAVAILABLE_NO_PIT_DATE` 해소 (`weight=0.0` 격리 유지) |
| **SEC 공시 감성 P5 (`8,183`행 이관 완료)** | `data/cache/filing_pit/filing_sentiment_cache.db` | `2024-06`: `8/8`, `2025-06`: `8/8`, `2026-06`: `16/15`, `2026-12`: `16/16` (`OK`) | `market_indicators.db`에서 `export_filing_sentiment_pit.py`로 원자적 읽기전용 이관 |

### 1.2 Return-Stacking 조달금리 정정 후 실증 비교 (`1.45×`, `rf=3.2%`, 5Y controlled)
| 비용 배수 | `cash_etf_margin` | `futures_repo` | `embedded_return_stack` | 비고 |
|---|---:|---:|---:|---|
| **`1.0×`** | `7.36%` (`168.7 bps`) | `7.37%` (`165.0 bps`) | **`7.44%`** (`133.7 bps`) | `excess_lev * rf_lag` 차감 후 순수 스프레드 절감 `+0.01 ~ +0.08%p` |
| **`1.5×`** | `7.18%` (`253.1 bps`) | `7.19%` (`247.5 bps`) | **`7.40%`** (`150.6 bps`) | `1.5×` 스트레스 시 **`+0.01 ~ +0.22%p`** (기존 누락 버그 `~1.0-1.2%p` 허수 제거) |

### 1.3 코어 중복 제거 (`46 → 41`, `winner_robustness_audit.json` 인용)
- `USD_DEDUP_NOFX_TR_1X` (`41`자산): **11.84%**, `sh_dyn_rf 0.96`, MDD `-19.41%`, `G2 full p=0.9295 / s07 p=0.8105`
- `USD_DEDUP_NOFX_TR_145X_DYN` (`41`자산): **13.93%**, `sh_dyn_rf 0.96`, MDD `-20.60%`, `G2 full p=0.936 / s07 p=0.798`
- `KRW_NOFX_TR_DYNLEV` (`43`자산): **14.57%**, `sh_dyn_rf 0.68`, MDD `-20.75%`, `G2 full p=0.9825 / s07 p=0.8735`

### 1.4 CI 수집기 & 외부 블로커 점검 (정직 보고)
- `.github/workflows/daily_pipeline.yml`: `deploy-pages` job이 경량 `requirements-report.txt` 프로필을 사용하면서 `pykrx` / `OpenDartReader` / `defusedxml` 수집을 `continue-on-error: true`로 병행 실행 중 → **별도 수집 job 분리**가 권장됨 (`deploy-pages` 프로필 비대화 방지).
- **로컬 `.env` 상태**: `DART_API_KEY`=`SET`, `FRED_API_KEY`/`SEC_EDGAR_USER_AGENT`/`KRX_ID`/`KRX_PW`/`KIS_APP_KEY`=`MISSING`.
- **보존/유료 데이터 블로커**: 미국 상폐 15종목 OHLCV(`G3`), KIS VTS/실계좌 체결(`G4`), 60거래일 동결 Shadow(`G5`), 원자재 선물 커브(`UNAVAILABLE_NO_CURVE_DATA`).

---

## 2. Track B — P3 (자산배치 · 세무) 재검증 (`fair_rebalance_cgt=True` vs `False`)

`TRI_35_15_50` 통제 20년 수익률 스트림(`ISA 2천만`, `IRP 900만` 법정 한도 준수, `realization_ratio=0.35`):

| 자산 규모 | 규칙 | `fair_rebalance_cgt` | 종료 자산(KRW) | 세후 CAGR | 누적 세금(KRW) | vs `GENERAL_NAIVE` |
|---|---|---|---:|---:|---:|---:|
| **1억** | `F_LOC_SAT_FIRST_IRP7030` | `False` | 813,290,334 | 11.05% | 59,201,057 | +0.82%p |
| **1억** | `F_LOC_SAT_FIRST_IRP7030` | **`True`** | **810,073,108** | **11.03%** | 59,454,431 | **+0.80%p** |
| **1억** | `F_LOC_SAT_CORE_TSMOM_IRP7030` | `False` | 814,981,953 | 11.06% | 58,454,007 | +0.83%p |
| **1억** | `F_LOC_SAT_CORE_TSMOM_IRP7030` | **`True`** | **809,743,268** | **11.02%** | 58,913,251 | **+0.79%p** |
| **3억** | `F_LOC_SAT_CORE_TSMOM_IRP7030` | `False` | 2,294,157,337 | 10.71% | 276,009,787 | +0.61%p |
| **3억** | `F_LOC_SAT_CORE_TSMOM_IRP7030` | **`True`** | **2,254,735,849** | **10.61%** | 272,607,052 | **+0.51%p** (`-3,942만` 과대 제거) |
| **10억** | `F_LOC_SAT_CORE_TSMOM_IRP7030` | `False` | 7,031,716,497 | 10.24% | 1,410,988,626 | +0.19%p |
| **10억** | `F_LOC_SAT_CORE_TSMOM_IRP7030` | **`True`** | **6,926,227,679** | **10.16%** | 1,383,631,342 | **+0.11%p** (`-1.05억` 과대 제거) |

- `DEFAULT_INCOME_SHIELD_TR_MAP` 듀레이션/벤치마크 일치 UCITS 매핑 검증 완료: `SPY/VOO→CSPX.L`, `SCHD→SWRD.L`, `QQQ→CNDX.L`, `069500.KS→278530.KS`, `IEF→CBU0.L`, `TLT→DTLA.L`.

---

## 3. Track B — P4 (캐리 · 스타일 팩터 · 동적 환헤지) 인과성 및 가드 재검증

| 검증 항목 | 결과 | 판정 |
|---|---|---|
| `4A` `compute_commodity_roll_yield_carry(None, None)` | `UNAVAILABLE_NO_CURVE_DATA` | **PASS** (합성 커브 미생성) |
| `4A` `compute_bond_curve_carry_weights` 미래 교란(`cut=400`) | `max_abs_diff = 0.0` | **PASS** (엄격 T-1 인과) |
| `4B` `compute_factor_etf_sleeve_weights` 미래 교란(`cut=400`) | `max_abs_diff = 0.0` | **PASS** (엄격 T-1 인과) |
| `4C` `compute_causal_fx_hedge_budget` 미래 교란(`cut=400`) | `max_abs_diff = 0.0` | **PASS** (엄격 T-1 인과) |
| `4C` `apply_fx_hedge_overlay_to_krw_returns(..., internal_fx_hedge_active=True)` | `hedge_pnl == 0.0` | **PASS** (내부 환헤지 중복 차단) |
