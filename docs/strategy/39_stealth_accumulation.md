# 39. 기관 은밀 매집 탐지 (Stealth Accumulation, `SM-01`)

> **모듈**: [`stealth_accumulation.py`](file:///d:/Finance/code/stock/src/core/stealth_accumulation.py)  
> **엔진 클래스**: `StealthAccumulationEngine`  
> **카탈로그 등록**: `stealth_accumulation` ([strategy_catalog.py](file:///d:/Finance/code/stock/src/core/strategy_catalog.py))  
> **Tier / 반감기**: `medium` (`5.0d`)  
> **출력 컬럼 / 파일**: `stealth_accumulation_score` / `stealth_accumulation_predictions.txt` (`StrategySpec`)

---

## 1. 전략 개요

단기 가격 급등을 동반하지 않으면서 거래량 집중도와 종가 위치(CLV), 또는 투신·연기금 등 장기 기관 수급이 지속적으로 누적되는 **기관 은밀 매집(Institutional Stealth Accumulation)** 패턴을 포착하는 중기 스마트머니 전략입니다.

---

## 2. 수학적 수식 및 산출 파이프라인

1. **지수감쇠 매집 집중도 (`CESD`)**:
   - **투자자별 매수 데이터 보유 시** (`InvestmentTrust`, `PensionFund`, `TotalVolume`):
     $$r_{\tau} = \frac{\text{IT}_{t-\tau} + \text{PF}_{t-\tau}}{\text{TV}_{t-\tau} + 10^{-6}}, \quad \text{CESD} = \frac{\sum_{\tau=0}^{w-1} \gamma^{\tau} r_{\tau}}{\sum_{\tau=0}^{w-1} \gamma^{\tau}}$$
   - **OHLCV 인과적 프록시 폴백** (해외/일반 종목):
     $$\text{CLV}_i = \text{clip}\!\left(\frac{(C_i - L_i) - (H_i - C_i)}{H_i - L_i},\; -1.0,\; 1.0\right)$$
     $$\text{proxy}_i = \text{CLV}_i \cdot \ln\!\left(1.0 + \frac{\max(0, V_i)}{\max(\text{ADV}_{20}, 1.0)}\right)$$
     동일하게 $\gamma^{\tau}$ 가중 지수감쇠 평균으로 `CESD` 산출.
2. **이동 Z-Score 및 정규분포 CDF 사영**:
   - 유효 이력(`history_len >= 15`, 롤링 프록시 `>= 10`) 충족 시:
     $$Z = \frac{\text{CESD} - \mu_{\text{rolling}}}{\max(\sigma_{\text{rolling}}, 10^{-4})}$$
   - 데이터 부족 시 폴백 $Z = \tanh(2.0 \cdot \text{CESD})$.
   - 개별 점수 $s_i = \text{clip}(\Phi(Z),\; 0.05,\; 0.95)$.
3. **횡단면 랭크 블렌딩** (다중 종목 `nunique > 1` 시):
   $$\text{FinalScore}_i = \text{clip}\!\left(0.60 \, s_i + 0.40 \, (0.05 + 0.90 \cdot \text{pct\_rank}(s_i)),\; 0.05,\; 0.95\right)$$

---

## 3. 레짐별 동적 앙상블 가중치 (`EnsembleScoringEngine`)

| 레짐 | `BULL_LOW_VOL` | `BULL_HIGH_VOL` | `SIDEWAYS_LOW_VOL` | `SIDEWAYS_HIGH_VOL` | `BEAR_LOW_VOL` | `BEAR_HIGH_VOL` | `CRISIS` |
|---|---|---|---|---|---|---|---|
| **가중치** | `0.021099` | `0.016879` | `0.0200` | `0.0150` | `0.0150` | `0.0100` | `0.0050` |
