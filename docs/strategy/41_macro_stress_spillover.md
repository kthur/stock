# 41. 거시금융 스트레스 전이 방화벽 (Macro-Financial Stress Spillover, `AD-04`)

> **모듈**: [`macro_stress_spillover.py`](file:///d:/Finance/code/stock/src/core/macro_stress_spillover.py)  
> **엔진 클래스**: `MacroStressSpilloverEngine`  
> **카탈로그 등록**: `macro_stress_spillover` ([strategy_catalog.py](file:///d:/Finance/code/stock/src/core/strategy_catalog.py))  
> **Tier / 반감기**: `fast` (`3.0d`)  
> **출력 컬럼 / 파일**: `macro_stress_spillover_score` / `macro_stress_spillover_predictions.txt` (`StrategySpec`)

---

## 1. 전략 개요

국가 CDS 스프레드, FX 베이시스(통화 스와프 베이시스), TED 스프레드 및 VIX/USDKRW 동조 충격을 통해 시스템 전체 **거시 스트레스 지수($S_t$)** 와 변화량($\Delta S_t$)을 추정하고, 각 종목의 스트레스 민감도($\beta_{\text{stress}}$)를 계산하여 급성 위기(`curr_stress > 0.70`) 시 취약 종목을 선제 차단하는 **방어형 크로스-애셋 스트레스 방화벽 전략**입니다.

---

## 2. 수학적 수식 및 산출 파이프라인

1. **3단계 계층형 거시 스트레스 지수 (`curr_stress` $\in (0, 1)$, $\Delta S_t$)**:
   - **1순위 (`cds_spread` + `fx_basis`, 선택적 `ted_spread`)**: FX 베이시스 2차 가속도($d^2 x$), CDS EMA20 대비 속도($v_{\text{CDS}}$), CDS/베이시스 절대 레벨을 선형 결합 후 로지스틱 함수로 사영.
   - **2순위 (`vix` + `usdkrw`)**: 20일 평균 대비 임펄스 `u = 2.5 * vix_impulse + 2.0 * fx_impulse`의 로지스틱 변환.
   - **3순위 (주식 시장 내재 변동성 폴백)**: 대표 종목군 평균 수익률의 20일 연율화 변동성 및 10일 하방 수익률 합산.
2. **개별 종목 스트레스 베타 및 국내 모멘텀 프록시**:
   $$\beta_{\text{stress}} = \text{clip}\!\left(\frac{\text{Cov}(r_i, \Delta S)}{\text{Var}(\Delta S)},\; -3.0,\; 3.0\right), \qquad \text{domestic\_proxy} = \tanh(3.0 \cdot \text{ret}_{20})$$
3. **급성 스트레스 방화벽 (`curr_stress > 0.70`)**:
   - **위기 차단 조건** (`curr_stress > 0.70` 이고 `ret20 < -1e-4` 또는 `beta_stress < 0`):
     $$z_{\text{composite}} = -\max\!\left(1.8,\; |\beta_{\text{stress}}| + 2|\text{domestic\_proxy}|\right) \cdot \frac{\text{curr\_stress}}{0.70}$$
   - **평시(`curr_stress <= 0.70`)**:
     $$z_{\text{composite}} = \text{curr\_stress} \cdot \beta_{\text{stress}} + (1 - \text{curr\_stress}) \cdot \text{domestic\_proxy}$$
   - $\Phi(z_{\text{composite}})$ 사영 후 평시에만 랭크 블렌딩(`0.70 * s + 0.30 * (0.05 + 0.90 * pct_rank)`) 적용, `[0.05, 0.95]` 클리핑.

---

## 3. 레짐별 동적 앙상블 가중치 (`EnsembleScoringEngine`)

| 레짐 | `BULL_LOW_VOL` | `BULL_HIGH_VOL` | `SIDEWAYS_LOW_VOL` | `SIDEWAYS_HIGH_VOL` | `BEAR_LOW_VOL` | `BEAR_HIGH_VOL` | `CRISIS` |
|---|---|---|---|---|---|---|---|
| **가중치** | `0.008439` | `0.012659` | `0.0150` | `0.0200` | `0.0250` | `0.0300` | `0.0350` |
