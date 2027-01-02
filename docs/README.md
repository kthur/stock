# 📚 문서 디렉토리 안내 (Documentation Index)

> **기준일**: 2027-01-02 (Single-Root `src/` `484`파일 / `18`패키지, **0 SCC / 0 역방향 위반 / 0 내부 2-cycle**, 13/13 PEP 562 lazy export `aa36b526`, 44대 등록 전략 SSOT, 비스케일 30년 & 멀티에셋 4Q KRW `14.39%` / USD `10.82%` / No-FX `11.04%`, `lookahead_check_status=PASS` 9/9)

---

## 1. 현행 살아있는 문서 (Living Documentation)

시스템 구조, 전략, 환경설정, 운영 및 테스트 절차의 공식 단일 기준 문서입니다.

| 문서 | 설명 |
|---|---|
| [README.md](file:///d:/Finance/code/stock/README.md) | 프로젝트 개요, 공식 30년 비스케일/멀티에셋 벤치마크 및 빠른 시작 |
| [PROJECT.md](file:///d:/Finance/code/stock/PROJECT.md) | 프로젝트 목표, 아키텍처 계약 및 단일 루트·무결성 달성 현황 |
| [AGENTS.md](file:///d:/Finance/code/stock/AGENTS.md) | 44대 전략 일람, 파이프라인 흐름, 핵심 모듈 및 Phase 이력 레퍼런스 |
| [SYSTEM_ARCHITECTURE.md](file:///d:/Finance/code/stock/docs/SYSTEM_ARCHITECTURE.md) | 7계층 시스템 아키텍처, 44대 전략, 4Q 매크로·46자산, 12대 OMS 게이트, 0-SCC 경계 |
| [ALGORITHMS_AND_STRATEGY.md](file:///d:/Finance/code/stock/docs/ALGORITHMS_AND_STRATEGY.md) | 44대 전략 수식, 4Q 매크로 엔진, 포트폴리오 최적화 및 OMS 알고리즘 명세 |
| [strategy/README.md](file:///d:/Finance/code/stock/docs/strategy/README.md) | 44대 개별 전략 세부 명세 인덱스 ([01](file:///d:/Finance/code/stock/docs/strategy/01_xgboost_regression.md) ~ [44](file:///d:/Finance/code/stock/docs/strategy/44_fcf_velocity.md)) |
| [CONFIGURATION_REFERENCE.md](file:///d:/Finance/code/stock/docs/CONFIGURATION_REFERENCE.md) | `TradingConfig` (`.env`), `MARKET_COST_REGISTRY`(18) + `MULTI_ASSET_COST_REGISTRY`(28), 퀀트 상수 참조 |
| [OPERATIONS_RUNBOOK.md](file:///d:/Finance/code/stock/docs/OPERATIONS_RUNBOOK.md) | 일일/실매매 운영 절차, Kill Switch, 12대 안전 게이트, 장애 대응 및 DB/GHA 런북 |
| [KNOWN_ISSUES.md](file:///d:/Finance/code/stock/docs/KNOWN_ISSUES.md) | 해결 내역, 단일 루트 통합/0-SCC/벤치마크 격리 현황 및 운영 유지보수 수칙 |
| [TEST_GUIDE.md](file:///d:/Finance/code/stock/docs/TEST_GUIDE.md) | 통합 `tests/` 스위트, `ci.yml` 게이트(`ruff`/`mypy`/`bandit`/`pip-audit`) 및 AST 경계 검증 가이드 |
| [TEST_INFRA.md](file:///d:/Finance/code/stock/docs/archive/root_reports/TEST_INFRA.md) / [TEST_READY.md](file:///d:/Finance/code/stock/docs/archive/root_reports/TEST_READY.md) | 단일 루트 테스트 인프라 및 시스템 검증 준비 상태 요약 |
| [IMPROVEMENT_PLAN.md](file:///d:/Finance/code/stock/docs/IMPROVEMENT_PLAN.md) | 아키텍처, 알파 다변화, 초저지연 OMS 및 단일 루트·멀티에셋 고도화 완료 기록 |
| [PORTFOLIO_RETURN_IMPROVEMENT_REPORT.md](./PORTFOLIO_RETURN_IMPROVEMENT_REPORT.md) | 전체 포트폴리오 순수익률 개선 1~6주차 재현·단일원장·OMS 대조 최종 보고서 |
| [PORTFOLIO_RETURN_CODE_REVIEW.md](./PORTFOLIO_RETURN_CODE_REVIEW.md) | 순수익률 개선 후속 코드 리뷰, 체결 잔량·위기 판정 재현, 후보 재검증과 추가 실험 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V3.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V3.md) | 전체 순수익률 개선 계획 v3, 후보 5종 재계산, 최근 손익 분해, 주문·원장 수정과 44개 전략 검증 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V3_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V3_RESULTS.md) | V3 P0-1~P0-3·P1(E1~E7)·P2 44개 전략·W6 60일 재생 실측 수정 결과 및 판정 변경 보고서 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V4.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V4.md) | v3 재점검과 보완 결과, 44개 전략별 국면·시장 적응 계획, 개별 제외 실험, 주문 재생과 승격 기준 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V4_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V4_RESULTS.md) | V4 순차 수정·R1~R5·E1~E7·W6(SECTOR ETF 정책 수정) 검증 결과 보고서 |
| [strategy_regime_v4.csv](./reports/strategy_regime_v4.csv) | 5개 시장 × 44개 전략 × 7개 국면의 10거래일 순위 상관과 유효 신호일 수 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V5.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V5.md) | v4 검증 오류 정정, 현지 시장에 따른 44개 전략별 수정안, 주문 재생과 장기 순수익률 평가 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V5_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V5_RESULTS.md) | V5 후속 P0(제외41종·91종 확장·W6 `order_id` 수정)·P1(R1 인과 복제·개별 6종·중복도)·P2(27셀 격자) 결과 보고서 |
| [strategy_local_v5.csv](./reports/strategy_local_v5.csv) | C 종목 선정일의 5개 시장·44개 전략·5/10/20일별 현지 국면 순위 상관과 표본 수 |
| [strategy_scenarios_v5.csv](./reports/strategy_scenarios_v5.csv) | 기본·비용·체결 지연·동시 조건 24개 경로의 A00 및 R3 대비 비교 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V6.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V6.md) | v5 재검증, 거래 불가 보유 종목의 자동 청산 수정, 전략별 지연 민감도와 44개 수정안 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V6_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V6_RESULTS.md) | V6 후속 P0(실시간 `non_tradable_symbols` 연동·정지→재개→부분체결 재생)·P1(2021년 5~9월 원복 귀속·활성 12+3 검증)·LOYO 결과 보고서 |
| [strategy_local_v6.csv](./reports/strategy_local_v6.csv) | 44개 전략 × 5개 시장 × 3개 현지 상태의 동일 표본 진입 시차 분석 |
| [strategy_scenarios_v6.csv](./reports/strategy_scenarios_v6.csv) | R3와 전략별 연간 조정 두 가지의 마찰비용·체결 지연 실험 12건 |
| [strategy_overlap_v6.csv](./reports/strategy_overlap_v6.csv) | 동점과 무작위 선택 기대 중복률을 고려한 전략 쌍별 결과 |
| [strategy_confirmation_v6.csv](./reports/strategy_confirmation_v6.csv) | 현지 세션과 실제 종목 선택일을 구분한 여섯 전략의 적용 기회 |
| [PORTFOLIO_ISSUES_SUMMARY.md](./PORTFOLIO_ISSUES_SUMMARY.md) | V3~V6 검증 기준 미해결 문제점(P0~P2)·해결 완료 결함·우선 해결 순서 총정리 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V7.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V7.md) | v6 구현 검토, 조기 위험 축소와 개별주 대체 효과 분리, 주문·상폐 보완 및 44개 전략별 시장 적응 계획 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V7_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V7_RESULTS.md) | V7 실행·검증 결과: 주문 자격·실제 SQLite OMS 통합, 상폐 정산 대사, `rd_mode`/`confirm_2` 40회, `neutral_shrink`·11/8번 단독 비교 및 재무 사전채움 정직 보고 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V8.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V8.md) | v7 코드 검토, 주문 환율·계좌 우회 반례 11건, 복귀 노출 재정의, `confirm_b1_same` 1차 가설 및 44개 전략 검증 순서 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V8_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V8_RESULTS.md) | V8 실행·검증 결과: 공통 환율 검증기·이중 계좌 11/11 PASS, 보유 정수 수량 절사 수정, `confirm_b1_same` 4조건 양수(단 변동성·MDD·CI로 `SHADOW_ONLY` 유지), 정합 복귀율 재현 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V8_TEST_REPORT.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V8_TEST_REPORT.md) | V8 테스트·검증 결과 보고서: pytest 83/83·ruff·bandit·SQLite OMS 11건·시장 폭 상태 머신 8건·미검증 범위 및 재현 명령 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V9.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V9.md) | v8 테스트·실행 검토와 v9 계획. 계좌 가용액·통화 오류, 분기 2 누락과 교정 실험, 전환 시점 민감도 및 시장별 전략 검증 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V9_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V9_RESULTS.md) | V9 실행·검증 결과: V8 `confirm_b1_same` 4/4 결론 철회(`−14.88/−16.41/+62.64/+59.66bp`), 계좌·환율 23건·통화 PIT 8행·시장 폭 16행 PASS, `switch_windows` 17개년 민감도(`SHADOW_ONLY` 유지) |
| [PORTFOLIO_RETURN_IMPROVEMENT_V9_TEST_REPORT.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V9_TEST_REPORT.md) | V9 실행·검증 상세 보고서: pytest 100/100·ruff·bandit·계좌 6건·환율 23건·통화 PIT 8행·`mode_contract`·`paired_events`·`switch_windows` 17개년·`session_trace` 16행·SHA-256 해시 전문 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V10.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V10.md) | V9 실행 검토와 V10 계획: 미체결 중복 예약, UTC `datetime` 시점 불일치, 원장 현금·수수료 분리, 환율 출처 허용 목록, 거래소 세션 ID, `b1_defer_cap_eq_to_prev` 가설 및 승인 기준 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V10_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V10_RESULTS.md) | V10 실행·검증 결과: P0-1~P0-3(재시도 11/11·UTC 16/16·현금 원장 10/10·FX 3/3·세션 16/16 PASS), 완결 전환 창 18/16, `defer_cap` 4조건 양수(`+24.31/+42.79/+71.64/+75.27bp`, `SHADOW_ONLY` 유지) |
| [PORTFOLIO_RETURN_IMPROVEMENT_V11.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V11.md) | V10 재검증과 V11 계획. 감액·체결 경합과 계좌 평가, 위험 상한의 전환 18개년·신뢰구간·반올림 대안, 시장별 전략 실험 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V11_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V11_RESULTS.md) | V11 실행·검증 결과: P0(주문 16·평가 12·FX 3·세션 20·경계 4 PASS), `largest_remainder_1bp` 상한 초과 `0/267`, 전환 18개년 무상한 대비 `0/18`(`REJECTED_DO_NOT_PROMOTE`), `SHADOW_ONLY` 유지 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V12_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V12_RESULTS.md) | V12 후속 우선순위 실행 결과: 실시간 `usdkrw_received_at` 연동, 로컬 감사(ETF8/FX5/상폐11 `0`, `008400` 격리), 78칸 CI 완성(`112/112`, 오차 `0.0049bp`), 규모 `162+54`행(`0/3,403` 초과, `SHADOW_ONLY` 유지) |
| [PORTFOLIO_RETURN_IMPROVEMENT_V13_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V13_RESULTS.md) | V13 재무·교체 비용 검증 결과: `STRICT_76` `2006~2020` `76/76` `0.12/0.10` 상수 채움·DB 분류(`51/4/21`, `filing_date` 부재), `4·34·14·37` `30,886`건 3경로 교체 비용(`1.5×` 비용 `4/4` 양수, CI 16/16 0 포함, `SHADOW_ONLY` 유지) |
| [PORTFOLIO_RETURN_IMPROVEMENT_V14_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V14_RESULTS.md) | V14 단기 재검증·R3 교체 게이트 결과: `max_abs_diff=0.0` 인과 정합성 확보, `14`번 1·3일 `1.5×` 유의 개선(`ew` 대비 0 포함), `37`번 열세, `R3_REB34`(`0/4`)·`R3_ENS`(`1/4`) 기각(`SHADOW_ONLY` 유지) |
| [PORTFOLIO_ANNUAL_BREAKDOWN_REPORT.md](./PORTFOLIO_ANNUAL_BREAKDOWN_REPORT.md) | 규모별(`1천만·1억·10억`) `2006~2026*` 연도별 순수익률 및 1억원 기준 분기·월별·연도별 손익 기여(멀티에셋·개별주·환헤지·현금·차입·마찰) 분해 보고서 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V16_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V16_RESULTS.md) | V16 데이터 복구(ETF 17·FX 5·미국 SEC XBRL PIT 54/54·티커 재사용 6건 차단)·60일 매핑 점검(`R3` `43.32→100%`)·`R3` 위험 재진입(`V16_macro_defer_b1` 4스트레스 `13~14/20승`)·SEC PIT 대조(`−16~−23bp`, `SHADOW_ONLY`) |
| [RETURN_ENHANCEMENTS_AND_GHA_CACHE_SYNC_20261229.md](./RETURN_ENHANCEMENTS_AND_GHA_CACHE_SYNC_20261229.md) | 2026-12-29 GHA 캐시 패리티 및 장기 수익률 개선 A/B 결과 보고서 |
| [SYSTEM_DIAGNOSTIC_REPORT_20261226.md](./SYSTEM_DIAGNOSTIC_REPORT_20261226.md) | Phase 0~3 시스템 종합 진단 및 결함 개선 기록 |
| [PORTFOLIO_RETURN_IMPROVEMENT_V17_RESULTS.md](./archive/portfolio_return_v3_v17/PORTFOLIO_RETURN_IMPROVEMENT_V17_RESULTS.md) | V17 미완료 전수 처리: `oms_engine` DB 전량청산 버그 수정, 2단계 `SELL→BUY` 실상품 W6 **`0/60` 위반**, `V16_macro_defer_b1` `18전환연도(to25 18/18)`·`18규모격자(18/18 vs A00)`·`SEC PIT delay +72.36bp*`, `001310` 정정·OpenDART 수집기(`SHADOW_ONLY`) |

---

## 2. 벤치마크 산출물 (Verified Benchmarks vs Quarantined Legacy)

- **공식 Global TAA 30년 (비스케일, 18개 지수, 8,132일)**: [benchmarks/30year_honest/backtest_30year_summary.json](file:///d:/Finance/code/stock/benchmarks/30year_honest/backtest_30year_summary.json) — Net CAGR **9.09%**, Sharpe **0.59**, MDD **-22.50%**, `return_multiplier=1.0`, `synthetic_rows=0`.
- **공식 Multi-Asset 4Q 매크로 30년 (Raw Unscaled `1.0×`, 46개 자산, 8,000 평일봉, `lookahead_check_status: PASS` 9/9 cuts)**:
  - KRW `1.45×` (CD91): [benchmarks/30year_multi_asset/backtest_30year_summary.json](file:///d:/Finance/code/stock/benchmarks/30year_multi_asset/backtest_30year_summary.json) — Net CAGR **14.39%** (`ex_1997` **12.08%**, `since_2000` **11.30%**, `since_2007` **11.88%**), Vol **15.93%**, Sharpe **0.80**, MDD **-23.28%**.
  - USD `1.00×` (`$72,464`): [benchmarks/30year_multi_asset_usd1x/backtest_30year_summary.json](file:///d:/Finance/code/stock/benchmarks/30year_multi_asset_usd1x/backtest_30year_summary.json) — Net CAGR **10.82%** (`ex_1997` **10.51%**, `since_2000` **9.68%**, `since_2007` **8.82%**), Vol **9.81%**, Sharpe **0.89**, MDD **-18.13%**\*.
  - 현지통화 No-FX `1.00×`: [benchmarks/30year_multi_asset_nofx/backtest_30year_summary.json](file:///d:/Finance/code/stock/benchmarks/30year_multi_asset_nofx/backtest_30year_summary.json) — Net CAGR **11.04%** (`ex_1997` **10.74%**, `since_2000` **9.79%**, `since_2007` **9.10%**), Vol **9.67%**, Sharpe **0.92**, MDD **-20.83%**.
- **시스템 종합 진단 보고서 (Phase 0~3 & 잔여 과제 실행안 반영)**: [docs/SYSTEM_DIAGNOSTIC_REPORT_20261226.md](file:///d:/Finance/code/stock/docs/SYSTEM_DIAGNOSTIC_REPORT_20261226.md)
- **M1–M4 PIT 무보정 전후 비교**: [benchmarks/comparison/before_vs_after_30yr_comparison.md](file:///d:/Finance/code/stock/benchmarks/comparison/before_vs_after_30yr_comparison.md) — `stock_universe`(106종목) Net CAGR **9.85% → 12.67%**, `historical_30yr`(5대 시장 TAA) **7.90% → 8.90%**.
- ⚠️ **물리 격리된 레거시 (사용 금지)**: [benchmarks/archived_quarantined/30year/](file:///d:/Finance/code/stock/benchmarks/archived_quarantined/30year/) (`benchmarks/30year/status.json` 최소 툼스톤만 유지, `QUARANTINED` / `verified: false`).

---

## 3. 시점 보존 역사적 아카이브 (Point-in-Time Historical Archives)

아래 문서들은 각 시점의 감사(Audit), 리서치, 로드맵 및 마일스톤 기록으로 **당시 맥락 보존을 위해 원문을 유지**합니다. 최신 시스템 사양은 반드시 위 §1 Living Documentation을 우선 참조하십시오.

- **루트 시점 보고서/계획서 (`docs/archive/root_reports/`로 이동됨)**: `ACCURACY_IMPROVEMENT_PLAN.md`, `IMPROVEMENT_ROADMAP.md`, `OPTIMIZATION_REPORT.md`, `ORIGINAL_REQUEST.md`, `SYSTEM_IMPROVEMENT_REPORT.md`, `TEST_INFRA.md`, `TEST_READY.md`, `system_improvement_plan_v8.md`, `system_improvement_report_v5.md`, `system_improvement_report_v6.md`, `comprehensive_return_maximization_master_report.md`
- **Phase 벤치마크 및 감사 아카이브**: `docs/archive/benchmark_phases/benchmark_phase*.md`, `docs/reports/*`, `docs/research/*`, `docs/improvement_report.md`, `docs/expert_review_report.md`, `docs/ux_review_report.md`, `docs/PORTFOLIO_SYSTEM_IMPROVEMENT_REPORT.md`, `docs/MULTI_FACTOR_ARCHITECTURAL_FEASIBILITY_REPORT.md`, `docs/QUANT_RETURN_ENHANCEMENT_ROADMAP_35_40.md`
