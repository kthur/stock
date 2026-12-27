# 장기 수익률 향상을 위한 알파 병목 진단 및 전략 제안 보고서 (`HEAD: 0571cf61`)

- **작성 일자**: 2026-12-27
- **대상 저장소**: `c:\Users\kyung\project\stock` (`HEAD`: `0571cf615341d033b0a5b72d85e370ac6a15ff12`)
- **연계 감사 보고서**: `reports/SYSTEM_AUDIT_REPORT_20261227.md`
- **작성 원칙**: 기존 코드 무수정(`R3`) 원칙 하에 현행 검증 가능한 벤치마크(`benchmarks/*.json`) 및 실증 기록(`V13–V17`, `boost_exp1b/2b/3b_v2.json`)에 근거해 장기 순수익(Net-of-Cost) 알파 전략을 도출한다. 격리된 레거시 아티팩트(`benchmarks/archived_quarantined/30year/`)는 기준선으로 사용하지 않는다.

---

## 1. 현재 시스템 알파 병목 및 구조적 한계 정량 진단

### 1.1 `G2` 1.5× 비용 스트레스 실패: 원시 알파는 충분하나 마찰·우회 회전율이 순우위를 잠식
현행 주력 섀도우 후보인 `LEGACY46` (`MULTI_ASSET`)은 1.0× 비용 기준에서 `AA_STATIC` (`~6.5%`, Sharpe `~0.55`)을 상회하는 **`USD_1X` CAGR `10.82%` / Sharpe `0.89` (MDD `-18.13%`)** 및 **`NOFX_1X` CAGR `11.04%` / Sharpe `0.92`**를 달성했다. 그러나 `benchmarks/phase3_promotion_gates.json`의 승격 관문인 **`G2_AA_STATIC_SIGNIFICANCE_1_5X_COST`**에서는 전 구간 실패했다:
- **`USD_1X` (`1.5×` 비용)**: 1.0× 마찰 `2,022.9 bps` (`1.5×` 환산 `3,034.4 bps`) vs `AA_STATIC` `181.23 bps` (**16.7배**). 순샤프 `0.8598` vs `0.5521` (`diff = +0.3077`), 95% 양측 블록 부트스트랩 CI `[-0.0550, +0.6845]` (**`p = 0.9480`**), **`since_2007` `[-0.3145, +0.6910]` (`p = 0.7715`)**로, `evaluate_phase3_promotion_gates.py:75, 408`이 요구하는 **`ci_95_low > 0.0` (즉, 단측 `p > 0.975`) 및 Full·`since_2007` 동시 통과** 조건을 모두 충족하지 못했다.
- **`KRW_1_45X_CD91` (`1.5×` 비용)**: 1.0× 마찰 `3,691.8 bps` (`1.5×` 환산 `5,537.7 bps`) vs `AA_STATIC` `181.57 bps` (**30.5배**), 여기에 조달비용 **`1,530.9 bps`** 가산. 순샤프 `0.7613` vs `0.5783`, Full `p = 0.9280` (`[-0.0575, +0.4345]`), `since_2007` **`p = 0.6585`** (`[-0.2444, +0.3771]`) `FAIL`.
- **회전율 우회 분해 (`benchmarks/g2_turnover_bypass_audit.json`, `849946ea` 스냅샷 `BASE_ewma090`)**: 전체 회전율(연 `2.50×`, 1.5× 마찰 `3,044.3 bps`) 중 정상 밴드 이탈(`BAND_BREACH`)은 **단 `8.62%`**에 불과하며, 나머지 **`91.38%`**가 `UnifiedPortfolioAllocator.apply_leland_no_trade_buffers`의 우회 조건(`REL_DRIFT_50_BYPASS` **31.01%**, `FULL_EXIT` **28.08%**, `FRESH_ENTRY` **23.98%**, `ABS_DRIFT_10_BYPASS` **8.26%**, `SIGN_FLIP` **0.07%**)을 통해 밴드를 무력화했다. `HEAD`에서 `damp_rel_drift_bypass=0.50`을 적용했으나 `REL_DRIFT_50`만 절반 감쇠되어(`3,044.3 → 2,849.6 bps`, `-6.4%`), 여전히 `AA_STATIC` 대비 **15~16배** 과다 마찰이 발생한다. 게다가 `boost_exp1b_v2.json`의 비용인지 솔버+히스테리시스+STT 면제 선물 결합안(`LEGACY46_USD_1X__FUT_STTEX_SOLV_STACK_R10`)도 Full `p=0.9490` (`ci_low=-0.0498`), `since_2007 p=0.7865` (`ci_low=-0.2884`)로 여전히 `G2 FAIL`이었고, `KRW_1_45X`에서는 비용인지 솔버·히스테리시스(`0.7563`·`0.7240`)가 기본(`0.7613`) 대비 1.5× 샤프를 오히려 소폭 하락시켰다. (또한 `[BT-P1-3]`의 `rf=0.02` 및 `AA_STATIC` 키 누락 교정 시 기준선 자체가 이동한다.)

### 1.2 `KRW 1.45×` 조달비용(`1,530.9 bps`)·마찰 폭증 및 1997 환차익(FX Windfall) 편향
- `KRW_1_45X_CD91`의 헤드라인 CAGR **`14.39%`**는 `USD_1X`(**`10.82%`**) 대비 `+3.57%p/yr` 높지만, 실제 구조는 **`1,530.9 bps` 조달 드래그**(`funding_debt_bps = 1,507.5` + `short_borrow_bps = 23.4`, `boost_exp1b_v2.json`) + **`3,691.8 bps` 마찰비용**(총 드래그 **`5,222.7 bps`**)을 치르면서 변동성(`15.93%` vs `9.81%`)이 확대되어 **순샤프(`0.80`)는 `USD_1X`(`0.89`)·`NOFX_1X`(`0.92`)보다 오히려 하락**했다.
- 또한 `ex_1997` 구간에서 `KRW_1_45X_CD91` CAGR은 `14.39% → 12.08%` (`-2.31%p`)로 급락해, 1997년 IMF 외환위기 구간의 비헤지 USD 자산 원화 환산 차익 의존성이 높음을 시사한다.

### 1.3 배당 누락(`-1.83%p/yr`) 및 `GLOBAL_20C` 유니버스 확장 희석 (`boost_exp1b/2b/3b_v2`)
- **가격지수(Price-Return) 배당 갭**: `benchmarks/allocation_ablation/allocation_ablation_summary.json`에서 `SPY_TR_BH_1999` (`8.70%`) vs `SP500_PRICE_BH_1999` (`6.87%`) 간 **`-1.83%p/yr`** 배당 누락이 실측되었으며, `benchmarks/boost_exp2b_v2.json`에서도 `NASDAQ_NDX` vs `QQQ` (`+0.94pp`), `CHINA_SSE` vs `510300.SS` (`+2.12pp`) 괴리가 확인되었다. `GLOBAL_20C` 역시 `EQ_DE_DAX`·`EQ_NZ_NZX50` 외 **10/12 신규 주식 슬리브가 `PRICE_RETURN`**이다.
- **`GLOBAL_20C` 88개 확장 희석**: `global_20c_ablation_report.json` 기준 `LEGACY46` (`10.82%`, Sharpe `0.89`) → `STAGE_A_BONDS` (`9.63%`) → `STAGE_B_BONDS_EQ` (`9.50%`) → `GLOBAL_20C` (`8.61%`, Sharpe `0.82`, `FX_CARRY` 헤어컷 `151.2 bps`)로 일관되게 희석되었다. 배당 누락을 제거한 **`2011–2026` 및 `2015–2026` 클린 TR ETF 비교(`boost_exp2b_v2.json`)**에서도 6개 전 구간에서 `LEGACY46`이 `GLOBAL_20C`를 압도(`paired_1_5x_bootstrap` 포인트 차이 `-0.1818 ~ -0.1991` USD)했다.

### 1.4 `V13–V17` 개별주 팩터 한계, `mq_factor` 역전 및 프록시·우회 오염
- **`mq_factor` 레짐 역전 (`V16`)**: 20년 장기 구간 핵심 알파였던 `mq_factor`가 `2021–2025`에는 오히려 역전(제거 시 `16.36% → 16.86%`)되었고, 비위기 구간 조기 리스크 축소로 `R3`가 `27/27` 셀 전패한 뒤 `V16_macro_defer_b1`이 `STRICT_76` + `SEC US54 PIT` 1일 지연 스트레스 하에서 `R3` 대비 **`+72.36 bps`** (`95% CI [+0.0651, +1.4127]%p`, 단 `delay=0` PIT 기본에서는 `-16.54 bps`, `docs/PORTFOLIO_RETURN_IMPROVEMENT_V17_RESULTS.md:18`) 우위 및 `V17` 2단계 `SELL→BUY` (`0/60일` 현금 위반)를 기록했다.
- **무근거 프록시 및 기각 전략 잔존**: `overnight_gap_reversal`은 `V14`에서 `-19.30% ~ -35.84%`로 기각되었음에도 활성 상태이며, Phase 1에서 격리한 **16개 프록시 전략**이 클래스 속성/1D/특수분기를 통해 우회 활성화되고 있고, **활성 7개 전략**(`rim_valuation`, `accruals_quality`, `valueup_catalyst`, `order_flow`, `arm_factor`, `card_factor`, `event_driven`)은 펀더멘털/수급 결측 시 가격 프록시로 퇴화한다. `30year_honest` 역시 생존자 편향(`89/91 = 97.8%` 생존)과 Phase 0–3 드리프트(`9.09% → 8.31%`)를 노출했다.

---

## 2. 장기 알파 전략 및 아키텍처 제안 (`S1`–`S8`)

아래 8대 전략은 상호 보완적 포트폴리오로 설계되었으며, 각 전략은 필수 5대 스키마 항목을 모두 포함한다.

---

### S1. 턴오버-인지 볼록 노-트레이드 밴드 최적화 (`G2` 돌파용 비용-보존 엔진)

1. **기대 알파 원천 (Expected Alpha Source)**
   - 사후 밴드 우회(`REL_DRIFT_50_BYPASS` 31.01%, `FULL_EXIT` 28.08%, `FRESH_ENTRY` 23.98%)로 소실되는 불필요한 마찰비용(`USD_1X` `2,022.9 bps`, `KRW_1_45X` `3,691.8 bps`)을 사전 목적함수($\max_w \mu^T w - \frac{\gamma}{2} w^T \Sigma w - \lambda_{\text{tc}} \sum_i c_i |w_i - w_{i,0}|$)에 직접 내재화함으로써, **예상 순알파(Gross Alpha − 왕복 거래비용 − 시장충격)가 거래비용 허들을 초과할 때만 비중을 변경하는 비용-보존형(Cost-Retention) 순샤프 알파**. (회전율 `2.23–2.67× → 1.00–1.20×` 축소 시 연간 `+35 ~ +75 bps` 순수익 방어 기대)
2. **현재 시스템 대비 보완점 (Improvement over Current System)**
   - 현행 `UnifiedPortfolioAllocator.apply_leland_no_trade_buffers` (`src/risk/unified_portfolio_allocator.py:6283-6295`)는 전체 회전율의 **91.38%**가 밴드를 우회하며, `HEAD`에서도 `G2` 판정 기준(`evaluate_phase3_promotion_gates.py:75, 408`: Full·`since_2007` 동시 `ci_95_low > 0.0`, 즉 단측 `p > 0.975`)에 `USD_1X` Full `p=0.9480` (`ci_low=-0.0550`), `since_2007 p=0.7715` (`ci_low=-0.3145`)로 크게 미달한다. 또한 `boost_exp1b_v2.json`의 기존 스택(`FUT_STTEX_SOLV_STACK_R10`, `full p=0.9490`, `s07 p=0.7865`)은 우회 억제·TR 복원이 동반되지 않아 실패했고, 미사용 `leland_buffer_bands.py:171`은 $w_i(1-w_i)$ 분산항이 누락되어 있다.
   - 사후 휴리스틱 밴드 대신 **신규 진입(`FRESH_ENTRY`)·전량 청산(`FULL_EXIT`)까지 동일한 L1 거래비용 패널티 및 최소 보유기간·순편익 허들($\Delta \text{Sharpe}_{\text{net}} > \text{hurdle}$) 하에서 일괄 최적화**하여 휩쏘 매매를 구조적으로 제거한다.
3. **적용 대상 및 조건 (Target Universe & Applicability Conditions)**
   - `LEGACY46` (`MULTI_ASSET`) 및 `GLOBAL_20C` 멀티에셋 유니버스(현물 ETF 우선; `S2` 선물은 대용량/마이크로 계약 요건 충족 시).
   - **적용 조건**: 자산별 실거래 왕복 비용 벡터 $c_i$(KRX STT 15 bps vs 지수 선물 STT 면제 0.2 bps + 스프레드) 및 최소 60영업일 인과적 공분산 추정 가능 시 작동. 단, `is_crisis=True` 또는 VIX 급등 위기 청산 시에는 비용 패널티 면제 플래그(`crisis_cost_bypass=True`)로 신속한 방어를 보장하며, `S3` 4-코호트와 결합 시 코호트별 소액 분할 체결 대신 **신호 레벨 4-코호트 평균 후 단일 포트폴리오 집행**으로 거래 빈도 2배 증폭(`cohort_step=6d`)을 방지해야 한다.
4. **예상 리스크·제약사항 (Expected Risks & Constraints)**
   - 거래비용 패널티 $\lambda_{\text{tc}}$ 과대 설정 시 레짐 급변 초기에 리스크 축소 또는 신규 추세 진입이 지연되는 **추적 오차(Tracking Error) 및 알파 감쇠 리스크** (`boost_exp1b_v2.json`에서 `KRW_1_45X`의 `CASH_COST_SOLVER_FIXED_H05`·`CASH_GP_STACK_HYST_R50`가 기본 대비 1.5× 샤프를 `0.7613 → 0.7563/0.7240`으로 저하시킨 전례 존재).
   - 위기 직전 청산 지연 위험은 `VIX > 30` / 일일 낙폭 하드 스톱으로 오버라이드해야 하며, `since_2007` 구간의 원시 알파 부족은 `S3` TR 복원 및 `S6` 레짐 적응과 결합해야 해결 가능하다.
5. **검증 방법 (Validation Methodology)**
   - `scripts/diagnose_g2_cost_attribution.py` 및 `scripts/diagnose_g2_turnover_bypasses.py`를 `HEAD` 기준 재실행해 `FULL_EXIT`/`FRESH_ENTRY` 우회 비중 감소 및 `USD_1X` 1.5× 마찰 `<= 1,500 bps` 달성 여부 측정.
   - `scripts/evaluate_phase3_promotion_gates.py` (`[BT-P1-3]` 일간 `rf_daily` 및 `AA_STATIC` 키 교정판)의 **네이티브 1.5× 비용 재시뮬레이션**(`n_boot=2000, block_len=21`)에서 `USD_1X` Full 및 `since_2007` **동시 `ci_95_low > 0.0` (단측 `prob_diff_gt_0 > 0.975`, `G2 PASS`)** 돌파 확인 및 `scripts/check_lookahead_perturbation.py` 9/9 컷 `PASS` 검증.

---

### S2. 실행 비히클 아비트라지 (지수·국채 선물/Repo 전환, STT 면제) 및 엄격 2단계 `SELL→BUY`·다통화 네팅

1. **기대 알파 원천 (Expected Alpha Source)**
   - 현물 주식/ETF 대비 KRX 증권거래세(15~18 bps) 면제(`exempt_index_stt=True`) 및 낮은 증거금·기관 Repo 스프레드(`INSTITUTIONAL_FUTURES_REPO_SPREAD_BPS = 15.0 bps`)를 갖는 **주가지수·국채 선물 차량 전환 알파**(기초 검증 `boost_exp1b_v2.json`상 `FUT_STTEX_15_10R_25S` 적용 시 KRW 마찰 `-527 bps` 절감, USD 마찰 `-376.2 bps` 절감) + **엄격 2단계 `SELL→BUY` 및 동일 통화 결제 네팅**을 통한 미수 이자·이중 환전 스프레드 제거 알파.
2. **현재 시스템 대비 보완점 (Improvement over Current System)**
   - 현재 `SmartOrderRouter.select_optimal_execution_vehicle()` (`src/execution/smart_order_router.py:1785-1858`)은 `_futures_map`이 미국 CME/CBOT/COMEX/NYMEX/ICE 티커만 매핑하고 `is_krx`는 `KRX_SPOT` (`exempt_index_stt=False`, `120.0 bps` 대차)으로 단락시키며 `EUROPE_STOXX`·`JAPAN_NIKKEI`·`KTB_10Y` 매핑 및 `INDEX_FUTURES_STT_EXEMPT_MARKETS` 상수 자체가 부재하다. 또한 `oms_engine.py:2866-3050`은 문서(`OPERATIONS_RUNBOOK.md:106`)와 달리 2단계 `SELL→BUY`가 미구현 상태며, `trading_agent.py:22`는 구 세율 `0.0023`을 하드코딩하고 있다.
   - `_futures_map`을 KRX(`KOSPI200`·`KTB_10Y`)·유럽·일본 주가지수/국채 선물까지 확장(단, 소액/적격 계좌는 `MES/MNQ/미니코스피200` 등 마이크로·미니 계약 단위 반영)하고, 리밸런싱 순현금 흐름 기준 순편익이 양(+)인 슬리브만 선물로 라우팅하며, 패시브 미드포인트 페그 TWAP와 2단계 `SELL→BUY`·통화 버킷 네팅을 OMS 상태 머신에 내재화한다.
3. **적용 대상 및 조건 (Target Universe & Applicability Conditions)**
   - `LEGACY46` 내 유동성 지수·국채 슬리브(`SP500`, `NASDAQ`, `KOSPI`, `EUROPE_STOXX`, `JAPAN_NIKKEI`, `IEF`, `TLT`, `KTB_10Y` 등) 및 다통화 글로벌 포트폴리오.
   - **적용 조건**: `min_futures_notional_usd = $25,000` (`smart_order_router.py:1785`) 기준 상 `USD_1X` 표준 자본금(`$72,464`)에서는 단일 슬리브 비중 변화 `>= 34.5%`일 때만 일반 선물 전환이 가능하고 `S3` 4-코호트 `25%` 분할 시에는 전환 불가하다. 따라서 **선물 차량 아비트라지는 기관·고액 계좌(`>= $500k–$1M+`) 또는 마이크로 선물(`MES`/`MNQ`/미니코스피) 및 코호트 비분할 단일 집행 트랙**에 적용하고, 소액 계좌(`$72,464`)는 현물 ETF + 패시브 TWAP + 2단계 `SELL→BUY` 네팅을 기본 차량으로 사용한다.
4. **예상 리스크·제약사항 (Expected Risks & Constraints)**
   - `boost_exp1b_v2.json` (`lines 131-318, 824-1011`)의 `FUT_STTEX_15_10R_25S` 실증처럼 마찰만 보면 `-376.2 bps` USD / `-527 bps` KRW 절감되나, 선물 롤오버(`+272.3~306.0 bps`)와 `GROSS_NOTIONAL` 레포 조달비용(`+408.5 bps` USD / `+414.7 bps` KRW @ 15 bps; `+680.9 bps` USD @ 25 bps 보수 기본값)을 정직하게 합산하면 **`USD_1X` 총 드래그가 현물 ETF `2,037.6 bps` → `2,324.0 bps` (`15 bps`) / `2,727.4 bps` (`25 bps`)로 역전**되며 CAGR도 `10.82% → 10.72% / 10.58%`로 소폭 하락한다. 따라서 100% 선물 전환이 아닌 **KRX STT 과세 구간 및 고회전 슬리브에 한정한 선택적·순차입 기준 전환**만 유효하다.
   - Stage 1(SELL) 지연 체결 시 Stage 2(BUY) 진입 전 장중 현금 공백(Cash Drag) 리스크.
5. **검증 방법 (Validation Methodology)**
   - `scripts/run_boost_experiments_v2.py` (`EXP1B`) 프레임워크에서 **S1(볼록 비용 최적화) + S2(`FUT_STTEX` 선별 전환 + `GROSS_NOTIONAL` 25 bps 보수 스트레스)** 결합 시 `G2` `1.5×` 비용 부트스트랩 통과 여부 검증.
   - `trade_logs.db` 불변식 테스트(`Stage 1 SELL 확정 정산액 범위 내 Stage 2 BUY 발행`, 현금 부족 거부 0%) 및 KIS VTS 모의호가 기반 Implementation Shortfall 비교.

---

### S3. `LEGACY46` 총수익(TR) ETF 스플라이스 복원 및 멀티코호트(Staggered Tranche) 리밸런싱

1. **기대 알파 원천 (Expected Alpha Source)**
   - (a) `LEGACY46` 주식·채권 가격지수 슬리브의 배당 누락분(미국 S&P500 기준 실증 **`-1.83%p/yr`**, `NASDAQ_NDX` vs `QQQ` `+0.94pp`, `CHINA_SSE` vs `510300.SS` `+2.12pp`)을 상장 ETF 총수익 시계열 스플라이스로 정확히 복원하여 실질 배당·분배금 복리 수익률 반영, (b) `USD_1X` `freq=24`의 단일 리밸런싱 날짜 행운(MDD `-18.13%` vs 인접 주기 `-18.88% ~ -24.12%`)을 제거하고 **4-코호트 분산(Staggered Tranche)** 집행으로 위상 리스크(Phase Luck) 감소 및 변동성·낙폭 안정화 알파 획득.
2. **현재 시스템 대비 보완점 (Improvement over Current System)**
   - 현재 `LEGACY46`은 `SP500`/`NASDAQ`/`EUROPE_STOXX` 등의 배당이 누락되어 장기 기대수익 및 펀딩 스프레드 대비 순알파가 과소평가되고 있으며(`G1` 주석 명시), `GLOBAL_20C` 확장은 오히려 10/12 신규 주식 `PRICE_RETURN` 및 `STEP_BONDS` 노이즈로 `LEGACY46` 대비 열위(`boost_exp2b_v2.json`)임이 판명되었다.
   - `src/data_layer/total_return.py` (`TotalReturnEngine`, 114행)는 현재 `prices + dividends` 결합 및 배당캡처 스코어만 제공하며 지수-ETF 연속성 비율 역접합(Backward Ratio Splice) 로직과 티커 매핑이 없다(`TR_ETF_MAP`은 `scripts/run_boost_experiments_1_2_3.py`에만 임시 구현). 따라서 `TotalReturnEngine`에 ETF(`SPY`, `QQQ`, `EFA`, `EEM`, `TLT`, `IEF`) 상장일 이후 TR 수정주가 역접합 메서드를 정식 구현해 `LEGACY46` 로더에 배선한다. 또한 `historical_30yr_backtester.py:2844`의 코호트 분할(`cohort_step = max(3, freq // n_cohorts)`)은 `4-코호트` 시 매매 빈도를 `6d`(`~1,360`회)로 2배 늘려 `S1`/`S2`와 충돌하므로, **타깃 신호(Signal/Weight)만 4-코호트로 스무딩하고 실행은 단일 리밸런스 스케줄·노-트레이드 밴드로 통합**한다.
3. **적용 대상 및 조건 (Target Universe & Applicability Conditions)**
   - `LEGACY46` (`MULTI_ASSET`) 46개 코어 슬리브(`GLOBAL_20C`는 신규 슬리브가 `LEGACY46` 대비 paired-bootstrap 우위를 증명하기 전까지 연구용 유지).
   - **적용 조건**: 스플라이스 경계일(`t_etf_start`)에서 가격 연속성 비율 조정을 통해 인위적 점프가 없도록 연결하고, 코호트 분할 시 최소 주문 단위 및 고정 수수료 하한을 침해하지 않는 계좌 규모 전제.
4. **예상 리스크·제약사항 (Expected Risks & Constraints)**
   - 1996–2003년 ETF 상장 이전 구간은 여전히 가격지수 또는 배당수익률 추정치에 의존해야 하므로 구간별 TR 커버리지 구분 리포트 필요.
   - 4-코호트 분산 시 매주 25%씩 리밸런싱하므로 `S1`의 볼록 노-트레이드 밴드와 결합하지 않으면 소액 리밸런싱 이벤트 빈도가 늘어 고정 체결비용이 증가할 수 있음.
5. **검증 방법 (Validation Methodology)**
   - `scripts/audit_phase1_robustness.py`에서 시작일 위상(`phase_offset ∈ [0..23]`) 및 `freq ∈ [18..36]` 전 구간에 대한 4-코호트 평균 MDD·Sharpe 분산 축소(`range_pp` 감소) 검증.
   - `boost_exp2b_v2.json` 방식의 `2003–2026` / `2011–2026` / `2015–2026` 클린 TR ETF 구간 대비 스플라이스 백테스트 정합성 오차(`< 0.1%p`) 및 `scripts/verify_30year_backtest.py --strict` `26/26 PASS` 확인.

---

### S4. 조달비용·세제 인지 동적 레버리지 최적화 (`KRW 1.45×` `CD91` 드래그 완화)

1. **기대 알파 원천 (Expected Alpha Source)**
   - 차입 비용(`CD91` 또는 `US3M` + 브로커 스프레드 `15~75 bps`)이 높은 고금리 국면에서는 목표 레버리지를 자동 축소하고, 저금리·저변동·강한 분산 추세 국면에서만 목표 레버리지(예: `1.15× ~ 1.35×` 변동성 타깃)를 허용하는 **동적 조달비용-조정 켈리/샤프 최적화 알파**. 무차별 `1.45×` 고정 상한 대비 `CD91` 이자 드래그(`1,530.9 bps`)와 1.45× 마찰 증폭(`+1,668.9 bps`)을 절감해 순샤프를 `0.80 → 0.88+` 수준으로 회복하는 것이 목표다.
2. **현재 시스템 대비 보완점 (Improvement over Current System)**
   - 현재 `KRW_1_45X_CD91`은 고금리 구간(1996–1998년 `CD91 10–18%`, 2022–2024년 `3.5%+`)에서도 고정 `1.45×` 캡 하에서 과다 회전(`2.67×`)을 수행해 `USD_1X`(`0.89`)·`NOFX_1X`(`0.92`)보다 낮은 Sharpe(`0.80`)와 열위한 `G2` (`p=0.9280`)를 기록했다. 또한 `UnifiedPortfolioAllocator.apply_target_volatility_scaling:6072-6086`에 `1.25 → 1.15` 덮어쓰기 버그가 있고, `evaluate_phase3_promotion_gates.py`는 고정 `rf=0.02`로 평가해 고금리 구간 레버리지 비효율을 가렸다.
   - `calculate_cash_inclusive_correlation_weights`에 개별 자산의 예상 초과수익($\mu_i - r_{f,t} - c_{\text{borrow}} - c_{\text{tax},i}$)을 반영해 **단위 조달비용당 순초과샤프가 음수인 차입을 자동 회피**하도록 개선한다.
3. **적용 대상 및 조건 (Target Universe & Applicability Conditions)**
   - `KRW` 및 `USD` 기준 멀티에셋 레버리지 트랙(`max_gross_leverage ∈ [1.0, 1.45]`).
   - **적용 조건**: 인과적 지연(`month_end + 15d`)을 준수한 FRED `IR3TIB01KRM156N` (`krw_cd91_fred.parquet` 절대경로 고정 및 fail-closed 검증) 및 미국 3M T-Bill 일간 금리 시계열 필수.
4. **예상 리스크·제약사항 (Expected Risks & Constraints)**
   - 금리 인하 초입에 후행 금리 지표(`month_end + 15d`)가 높아 레버리지 재확대가 1개월 지연될 수 있음.
   - `KRW` 투자자의 경우 원화 약세 위기(1997년 등)에서 레버리지 축소가 원화 환산 헤드라인 CAGR을 일부 낮출 수 있으나, 이는 허수 FX 윈드폴 의존도를 줄이는 건전한 위험조정 개선임.
5. **검증 방법 (Validation Methodology)**
   - `historical_30yr_analytics.py`에 **동적 일간 `rf_daily` 초과수익 Sharpe**를 도입한 뒤, `1.00×`, `1.15×`, `1.25×`, `1.45×(고정)` vs `동적 조달비용-인지 레버리지` 간 `Full`, `ex_1997`, `since_2007` 순샤프·칼마·`G2` 1.5× 부트스트랩 우위 검증.

---

### S5. PIT 펀더멘털 기반 Quality + SUE/PEAD · OCF/Accruals 순수 횡단면 알파 복원

1. **기대 알파 원천 (Expected Alpha Source)**
   - 실적 공시 직후 시장의 점진적 정보 반영(Limited Attention)에 따른 **표준화 예상이익 서프라이즈(SUE) 기반 PEAD(Post-Earnings Announcement Drift)**와, 회계발생액(`(NetIncome - OCF) / TotalAssets`)이 낮고 현금창출력이 높은 **우량 기업(Quality/Cash-Flow)이 장기적으로 초과수익을 내는 저회전(반감기 30~60일) 펀더멘털 프리미엄**.
2. **현재 시스템 대비 보완점 (Improvement over Current System)**
   - 현재 `accruals_quality`는 `src/run_pipeline.py:1522`의 `operating_cash_flow`·`total_assets` 컬럼 누락으로 CMF 가격 프록시로 오염되어 있고, `rim_valuation`(`allow_price_proxy=True`)·`valueup_catalyst`·`arm_factor`·`event_driven`도 결측 시 가격/모멘텀 프록시로 퇴화하며, `sue_sur_decay`·`fcf_velocity`는 과거 가짜 `0.12/0.10` 상수 DB 문제로 격리(`weight=0.0`)되어 있다. 게다가 `dart_fundamental_fetcher.py:27-38,176-208`에 `0.0` 반환·주식수 브로드캐스트 결함이 남아 있고, 다운스트림 `market_data_loader.py`·`prediction_model.py`는 비-KRX 공시지연을 `40d/60d`로 과소 적용 중이다.
   - 가격 프록시 폴백을 전면 폐지(`allow_price_proxy=False`, 결측 시 `NaN` 커버리지 제외)하고, `stock_fundamentals_history`의 **엄격한 `filing_date`/`received_at` (`45d/90d` SSOT 지연) 기반 순수 PIT 펀더멘털 팩터**를 복원하며, 16개 격리 전략의 클래스 속성/특수분기 우회 경로(`[ST-P0-1]`)를 완전 차단한다.
3. **적용 대상 및 조건 (Target Universe & Applicability Conditions)**
   - **1단계(로컬 DB·시세 적재 후 우선 가능)**: US 유동성 유니버스(`SP500`/`NASDAQ` — 단, 현 로컬 워크스페이스의 `market_indicators.db`·`stock_prices.db`는 `0 rows`이고 `scratch/return_improvement_v16/sec_us54_xbrl_facts.parquet`는 **54개 사전 선정 US 종목**에 한정되므로, `SP500`/`NASDAQ` 전종목 적용 전 EDGAR XBRL·시세 DB 하이드레이션 선행 필수).
   - **2단계(외부 차단 해소 후)**: KR 유니버스(`KOSPI`/`KOSDAQ` — `DART_API_KEY` 확보 및 `dart_fundamental_fetcher.py` `NULL`·시점 매칭 수정, 기준 DB 레거시 `0.0` 오염 `14,978+`건 재수집 완료 후).
   - **발동 조건**: `operating_cash_flow`, `total_assets`, `bps`, `eps` 비결측 및 `filing_date <= t - lag` 충족 종목에 한해 업종 중립 Z-score 산출.
4. **예상 리스크·제약사항 (Expected Risks & Constraints)**
   - **`G3` 외부 차단**: `DART_API_KEY` 미설정 및 유료 상폐 데이터 부재(`paid_delisted_ohlcv_vendor=false`, 로컬 `stock_universe_30yr` 생존자 편향 `97.8%`)로 KR 전종목·30년 장기 개별주 검증에 구조적 제약이 존재함.
   - `V17` 실증(`SEC US54 PIT` 투입 시 `-16.06 ~ -23.29 bps` 하락, `V16_macro_defer_b1` `delay=0` PIT 기본 `-16.54 bps` vs `R3`)이 보여주듯, 가짜 상수 대비 초기 명목 백테스트 수치는 낮아질 수 있으나 이는 룩어헤드 제거에 따른 정상화 과정임.
5. **검증 방법 (Validation Methodology)**
   - `V17` 프로토콜을 준용한 **실제 `SEC US54 PIT` vs 격리 상태 아블레이션** 및 `tests/test_phase1_fixes_20261226.py` PIT 스키마 검증 확장.
   - `PurgedKFold`(전방 퍼지 수정 후) 기반 연도별 순위 상관계수(`RankIC > 0.03`), 반감기 30~60일 기준 회전율 증가폭 대비 순샤프(Net Sharpe) 기여 검증.

---

### S6. 레짐·거시 조건부 VRP 리스크 버지팅 및 Factor Timing (`V16_macro_defer_b1` 계승 + Dual-Tilt 제거)

1. **기대 알파 원천 (Expected Alpha Source)**
   - (a) 비위기 구간에서의 조기 리스크 축소(`R3` 부진 원인)를 막으면서 위기·백워데이션(`VIX3M/VIX < 1`, 교차자산 흡수비율 급등) 국면에서만 방어적으로 익스포저를 조절하는 **변동성 위험 프리미엄(VRP) 기반 리스크 버지팅 알파**, (b) `mq_factor`의 `2021–2025` 역전(`16.36% → 16.86%`)처럼 단일 모멘텀 팩터의 레짐 붕괴를 방어하기 위해 `Quality-Value(S5)` · `Trend/MQ` · `Low-Vol` 간 비중을 느린 월간 베이지안 수축으로 조정하는 **스타일 타이밍 알파**.
2. **현재 시스템 대비 보완점 (Improvement over Current System)**
   - 현재 시스템은 (1) 백테스트(`FourQuadrantMacroEngine.classify`)와 라이브(`classify_4q_macro_regime` — 비복리 `sum()`, `Q1_GOLDILOCKS` fail-open)가 이원화되어 있고, (2) `backtester` + `multi_asset_engine`에서 `exp_tilt` → US 캡 확장(`0.72→0.84`) → `conviction**1.20` → `sr_tilt**1.35`의 **Dual-Tilt 중첩**이 과집중과 회전율 급증을 유발하며, (3) `StrategyCorrelationMonitor`가 `#32~#37`을 누락한다.
   - `V16_macro_defer_b1`(`STRICT_76` + `SEC US54 PIT` 1일 체결 지연 스트레스 하에서 `R3` 대비 `+72.36 bps`, `95% CI [+0.0651, +1.4127]%p`; 단 `delay=0` PIT 기본 `-16.54 bps`)의 비위기 조기 축소 회피 원칙을 `FourQuadrantMacroEngine` 단일 SSOT로 백테스트·라이브에 통합하고, 내부 슬리브 틸트를 제거해 최종 포트폴리오 레벨에서만 1회 리스크 버지팅·팩터 타이밍(월간 변화폭 캡 `±15%`)을 수행한다.
3. **적용 대상 및 조건 (Target Universe & Applicability Conditions)**
   - `LEGACY46` 멀티에셋 코어 및 `V16` 개별주 위성(`20~35%` 리스크 예산 배정 가능).
   - **적용 조건**: 인과적 지연 매크로(`VIX`, `VIX3M`, `10Y-3M`, `Copper/Gold`, 글로벌 주식 폭), `MarketRegimeDetector` 잔여 4개 메서드 fail-neutral/복리 수정, `CrisisDetector.evaluate` `None`→`0.0` 결함 수정 완료 전제.
4. **예상 리스크·제약사항 (Expected Risks & Constraints)**
   - 2020년 3월·2018년 Volmageddon 같은 초단기 1~3일 급락 시 후행 변동성 기반 리스크 확대가 단기 MDD를 키울 수 있음(당일 `VIX` 변화율·`NelsonSiegel` 부호 버그 수정 후 장단기 급변 가드 결합 필수).
   - 팩터 타이밍 파라미터 다중 탐색 시 과적합(PBO) 위험이 크므로, `ensemble_risk_stage.py:780-828`의 `compute_pbo` 행렬 축 버그 수정 후 엄격한 OOS 검증이 선행되어야 함.
5. **검증 방법 (Validation Methodology)**
   - `src/ai/purged_cv.py` (전방 퍼지 수정 후) 및 `src/ai/cpcv_stress_tester.py` + `src/analysis/dsr_validator.py`로 **PBO `< 0.25`, Deflated Sharpe Ratio(`DSR`) `> 0.95`** 검증.
   - `V16` 전환 연도(Transition years) 및 `2021–2025` OOS 셀 비교 프레임워크에서 `V16_macro_defer_b1` 기준선 대비 MDD·순샤프 개선 확인.

---

### S7. 비차입 멀티통화 FX 캐리 및 단일 SSOT CIP 동적 헤지 오버레이

1. **기대 알파 원천 (Expected Alpha Source)**
   - (a) 비차입 통화 선물/선도 기반 **G10·선별 EM 통화 금리차(Carry) + 추세 필터 오버레이**로 `USD_1X` 포트폴리오에 저상관 분산 알파 추가, (b) `USD/KRW` 및 주요 외환의 PPP 3년 Z-score 극단 오버슈팅 구간에서만 스왑 비용 대비 방어 효용이 양(+)인 **동적 CIP 헤지**를 적용해 환차익 윈드폴 편향을 제거하고 하방 테일 리스크를 통제.
2. **현재 시스템 대비 보완점 (Improvement over Current System)**
   - 현재 `DynamicFXHedgingEngine` (`src/risk/dynamic_fx_hedging_engine.py:125,340-357,465-476`)은 `max_gross_leverage=1.20` 충돌로 `1.45×` 운용 시 헤지가 `0.0`으로 꺼지고, `USD`/`KRW`만 인식하며, `FXAdjustedCovarianceEngine` (`:102`)에는 `.bfill()` 룩어헤드가 존재한다. 반면 `GLOBAL_20C`에서는 단순 롱/숏 `FX_CARRY`가 `151.2 bps` 헤어컷으로 오히려 성과를 깎았다(`boost_exp3b_v2.json` `G20C_UFX_MATCHED_VOL`: Sharpe `0.82 → 0.77`, MDD `-16.65% → -19.24%`).
   - 실패 원인이었던 **고위험 EM 캐리(`BRL/MXN/ZAR`) 무차별 편입과 `VIX` 급등기 캐리 크래시 노출을 차단**하고, **추세·저변동 필터가 결합된 G10 중심 비차입 오버레이 + 단일 SSOT CIP 헤지**로 백테스트와 라이브(`generate_fx_hedge_order`)를 통합한다.
3. **적용 대상 및 조건 (Target Universe & Applicability Conditions)**
   - `LEGACY46` (`USD_1X` 및 `KRW` 베이스 포트폴리오)의 CIP 동적 헤지 및 비차입 G10 통화 선물/선도 오버레이(`EUR`, `JPY`, `GBP`, `AUD`, `CAD`, `CHF`, `KRW/USD`). 단, 현재 `FX_CARRY_*` 슬리브는 `LEGACY46`이 아닌 `GLOBAL_20C_MULTI_ASSET`에만 존재하며, 기존 `EXP3B` 실증(`boost_exp3b_v2.json`)에서는 `unfunded_fx_carry_overlay` 적용 시 `GLOBAL_20C` 샤프가 `0.82 → 0.77`, MDD가 `-16.65% → -19.24%`로 악화되었음을 전제해야 한다.
   - **적용 조건**: `fx_overlay_vol_budget <= 0.03` (`multi_asset_engine.py:461`), `VIX` 백워데이션/DXY 급등 시 캐리 포지션 자동 중립화, `historical_30yr_backtester.py:969`의 Bar-0 `1.0` 폴백 제거 및 자가통화(`FX_CARRY_{base}`) 필터링, 로컬 부재 캐시(`krw_cd91_fred.parquet` 및 `data/cache/global_20c/`) 하이드레이션 완료.
4. **예상 리스크·제약사항 (Expected Risks & Constraints)**
   - `boost_exp3b_v2.json`에서 실증된 것처럼 캐리 크래시(Carry Unwind) 시 주식과 동반 하락해 포트폴리오 MDD(`-16.65% → -19.24%`)를 악화시킬 수 있음.
   - 크로스 스왑 스프레드·증거금 헤어컷 확대 시 기대 캐리 소멸 및 `krw_cd91_fred.parquet` / 각국 단기금리(`fred_3m` 5개 통화 실패 이력) 데이터 공백 위험.
5. **검증 방법 (Validation Methodology)**
   - `scripts/run_boost_experiments_v2.py` (`EXP3B`, 로컬 캐시 적재 후)에서 G10 한정 + VIX 레짐 게이트 오버레이 모듈을 **`LEGACY46_USD_1X` (`Sharpe 0.89`, `MDD -18.13%`) 전용 확장 실험으로 이식해 동일 변동성(`matched_funded_vol`) 기준 한계 샤프 상승($\Delta \text{Sharpe} > 0$) 및 MDD 비악화** 여부를 엄격 반증 테스트(미달 시 비차입 캐리 오버레이는 기각하고 CIP 동적 헤지만 채택).
   - `tests/test_unified_portfolio_engine.py::TestDynamicFXOverlay` 및 `1.45×` 레버리지 상태에서의 `DynamicFXHedgingEngine` 헤지 비차단 단위 테스트 추가.

---

### S8. 크로스마켓 선행지연(Cross-Border Lead-Lag) · `MetaLabeler` 기대순알파 및 비대칭 Conformal 불확실성 게이팅

1. **기대 알파 원천 (Expected Alpha Source)**
   - 미국 정규장(`SP500`/`NASDAQ` 및 반도체·AI·자동차 등 글로벌 밸류체인 섹터)에서 발생한 펀더멘털/업황 충격이 시차 및 투자자 주의 분산(Limited Attention)으로 한국 및 아시아 시장에서 **`3~10일` 중기 드리프트로 점진 반영되는 크로스보더 선행지연(Lead-Lag) 알파** + 현재 호출자(caller)가 `0`건인 **`MetaLabeler`와 `ConformalPredictionCalibrator`를 SSOT(44개 전략)로 정비·배선하여, OOF 승률 기반 기대순알파($E[\text{Net Alpha}] > 2 \times \text{Cost}$)와 분위수 불확실성 스케일링을 적용하는 메타 게이팅 알파**.
2. **현재 시스템 대비 보완점 (Improvement over Current System)**
   - 현재 동일 전이 메커니즘이 `supply_chain`, `supply_chain_gnn`, `lead_lag`, `cross_asset_spillover`, `card_factor`로 중복 파편화되어 있고, `V14`에서 `-19.30% ~ -35.84%`로 기각된 `overnight_gap_reversal` (1일 보유)과 상시 활성 `index_rebalance` (`today()` 누수)가 잔존해 고회전 손실을 유발했다(`V13`/`V14` 단순 `cost_gated_swap`은 16/16 CI 미입증).
   - 또한 `MultiHorizonSequenceForecaster`의 행 단위 `purge_gap` 누수(`[DM-P1-1]`)와 `_predict_regression`의 `mh_scaler` 스킵 버그(`[DM-P1-2]`), `PurgedKFold` 전방 퍼지 누락(`[DM-P1-3]`)으로 ML 스왑 신호의 신뢰도가 훼손되어 있었으며, `ConformalPredictionCalibrator`는 구식 `STRATEGIES_37`이 하드코딩된 채 미배선 상태다.
   - **주의할 통계적 한계**: 3–10일 개별주 수익률($\sigma_{5d} \approx 400\text{–}600\text{ bps}$)에 대칭 95% Conformal 하한(`lower = forecast - half_width`, `half_width ~ 800–1,200 bps`)을 그대로 `lower > 2 * cost` 조건으로 쓰면 거의 100% 거래가 거부되어 작동 불가하다. 따라서 **대칭 95% 하한 게이트 대신 `MetaLabeler` OOF 기대순알파(`p_win * E[win] - (1-p_win)*E[loss] - 2*cost > 0`)를 스왑 게이트로 쓰고, Conformal 구간 폭(`interval_width`)은 테일 리스크 비대칭 거부 및 포지션 역비례 스케일링(`1 / width`)**에 사용한다.
3. **적용 대상 및 조건 (Target Universe & Applicability Conditions)**
   - 미국-한국 밸류체인 연동 대형 유동성 종목(`KOSPI200`, `SP500`/`NASDAQ` 일평균 거래대금 상위) 및 `V16_macro_defer_b1` 개별주 위성 슬리브.
   - **적용 조건**: EST/KST 서머타임 및 휴장일 캘린더 엄격 정렬(`t_US_close < t_KR_open`), 시가 갭(`|gap|`) 과다 선반영 종목 제외 필터, `ConformalPredictionCalibrator`의 `STRATEGIES_37 → 44` SSOT 동기화, `MultiHorizonSequenceForecaster` 날짜 기준 퍼지 및 `MetaLabeler` OOF 학습 완료.
4. **예상 리스크·제약사항 (Expected Risks & Constraints)**
   - 프리마켓/야간선물에서 시가 갭으로 대부분 선반영될 경우 장중 추격 손실(Reverse Slippage) 발생 가능.
   - `V13/V14`에서 단순 `cost_gated_swap`이 `NOT_PROVEN`이었던 전례처럼, 메타 게이트가 너무 보수적이면 기회손실(Under-investment)로 `always_swap` 대비 열위될 수 있으며, `MetaLabeler` 자체가 과적합될 위험 존재.
5. **검증 방법 (Validation Methodology)**
   - 타임존 경계 인과성 테스트(KST 09:00 기준 미래 US 바 차단) 및 `V14` 1일 시프트 룩어헤드 검증(`max_abs_diff == 0.0`).
   - 수정된 `PurgedKFold` 기반 워크포워드 OOS 검증에서 `overnight_gap_reversal` 제거 + `S8` 결합 시 `always_swap` 및 `V16_macro_defer_b1` 기준선 대비 `1.5×` 비용 하 순샤프·회전율 개선 여부 판정(95% CI 하한 `> 0.0`일 때만 채택).

---

## 3. 전략 간 시너지 및 우선순위 연구·검증 로드맵

### 3.1 전략 간 기대 효과 및 승격 게이트 매핑

| 전략 | 핵심 표적 병목 | 직접 연결 게이트 | 기대 순효과 (구현 전 추정, 검증 필요) | 선행 코드 수정 선결요건 |
|---|---|---|---|---|
| **S1** 볼록 노-트레이드 밴드 | Leland 91.38% 우회, 마찰 `2,023~3,692 bps` | **`G2`** (1.5× `ci_95_low > 0`, `p>0.975`) | 턴오버 `~50%` 축소, 1.5× 순샤프 차 확대 | `apply_leland_no_trade_buffers` 볼록 QP 대체 |
| **S2** 선물/Repo + 2-Stage `SELL→BUY` | KRX STT/현물 마찰, 미구현 2단계 주문 | **`G2`**, **`G4`** | KRW 마찰 `-500+ bps`, 현금 불일치 0% | `oms_engine` 2-stage 구현, `_futures_map` 확장, `GROSS` 레포 정밀 회계 |
| **S3** `LEGACY46` TR 스플라이스 + 신호 4-코호트 | `-1.83%p/yr` 배당 누락, `freq=24` MDD 편향 | **`G1`**, **`G3`** | 배당 복리 복원, 위상별 MDD 편차 완화 | `TotalReturnEngine` 역접합 구현, 신호 스무딩 통합 |
| **S4** 조달비용 인지 동적 레버리지 | `KRW 1.45×` `CD91` `1,530.9 bps` 드래그 | **`G2`** (`KRW_1_45X`) | 고금리 구간 차입 억제, KRW 샤프 회복 | `krw_cd91` 절대경로 고정, 일간 `rf` 샤프 도입 |
| **S5** PIT Quality + SUE/PEAD 복원 | 16개 격리 우회, 활성 7종 프록시 퇴화 | **`G3`** (`SEC` 선행) | 펀더멘털/기술적 알파 직교성 복원 | `run_pipeline` OCF 복구, 클래스 격리 차단, `DART_API_KEY` |
| **S6** VRP 버지팅 + Factor Timing | `mq_factor` 2021–25 역전, 4Q 이원화·Dual-Tilt | **`G1`**, **`G5`** | 레짐 전환 손실 방어, 백테스트-라이브 일치 | `FourQuadrantMacroEngine` SSOT 통합, PBO 축 수정 |
| **S7** G10 비차입 FX 캐리 + CIP 오버레이 | `DynamicFXHedgingEngine` `1.20x` 차단, FX 편향 | **`G2`**, **`G4`** | `USD_1X` 무상관 분산 추가, `1.45x` 헤지 복원 | Bar-0 `1.0` 폴백 제거, `.bfill()` 제거, 한도 분리 |
| **S8** Cross-Border + Meta/Conformal | `overnight_gap` 손실, ML 퍼지/스킵 버그 | **`G2`** (위성 알파) | 고비용 단타 제거, `3~10일` 순알파 선별 | `MultiHorizon` 날짜 퍼지, `PurgedKFold` 전방 퍼지 |

### 3.2 단계별 실행 및 검증 로드맵

1. **Stage 0 — 신뢰성·안전 기초 복구 및 빠른 반증 (선행 필수, 1~2주)**
   - **실행 안전/인과성 P0 일괄 해소**: `TradeExecutor` 킬스위치 방향 검증, `oms_engine` LIVE 모드 전달, `TradingAgent` `100.0/15.0` 제거, `EnsembleScoringEngine` 16개 격리 우회 차단, `index_rebalance` 12개월 활성·`today()` 수정, `historical_30yr_backtester.py:969` Bar-0 FX `1.0` 폴백 및 `:892` 상대경로 수정, `FourQuadrantMacroEngine` 백테스트-라이브 통합, `ensemble_risk_stage.py` 난수 폴백·PBO 축 수정.
   - **도메인 테스트 및 아티팩트 동기화**: `30year_honest` 재생성(`8.31%` vs `9.09%` 및 `4Q_V1` 스키마 정렬), `test_crisis_with_non_negative_mdd_fails` 계약 일치화, 로컬 DB/캐시 부트스트랩 문서화.
2. **Stage 1 — `G2` 돌파 핵심 패키지 (`S1 + S2 + S3 + S4`, 2~4주)**
   - **최우선 목표**: `S1` (볼록 L1 비용 최적화) + `S2` (선택적 `FUT_STTEX` 전환 + 2-Stage `SELL→BUY`) + `S3` (TR 스플라이스 + 신호 레벨 4-코호트)를 `LEGACY46`에 결합해 `evaluate_phase3_promotion_gates.py` (일간 `rf` 및 `AA_STATIC` 키·네이티브 `1.5×` 비용 수정판)에서 **`G2_AA_STATIC_SIGNIFICANCE_1_5X_COST` `PASS` (Full·`since_2007` 동시 `ci_95_low > 0.0`, 단측 `p > 0.975`)** 달성.
   - 동시에 `S4`를 통해 `KRW_1_45X` vs `동적 레버리지(1.15~1.35×)`의 비용·조달 효율 파레토 프론티어를 확정한다.
3. **Stage 2 — 알파 다각화, 외부 게이트 해소 및 60일 Shadow (`S5 + S6 + S7 + S8`, 4주~)**
   - `S5` (로컬 DB 적재 후 US `SEC PIT` 선행 적용; `DART_API_KEY` 확보 후 KR 확장), `S6` (VRP·Factor Timing CPCV/PBO/DSR 검증), `S7` (CIP 동적 헤지 + G10 캐리 확장 검증), `S8` (Cross-Border + `MetaLabeler` 기대순알파 / Conformal 스케일링)을 **각각 독립적인 incremental paired-bootstrap (`LEGACY46 + S1~S4` 기준선 대비 1.5× 비용 하 순샤프 우위)**으로 엄격 검증해 채택한다.
   - 외부 차단 요소(`DART_API_KEY`·KIS VTS 실인증 `G4` 대사 드릴·Shadow DB 영속 스토리지 이관) 완료 후 **`G5_FORWARD_60D_SHADOW` (`0/60 → 60/60`)**를 완주하여 최종 `LIVE` 승격 여부를 결정한다.
