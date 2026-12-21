# 40. 거래량 동기화 독성 주문 flow (VPIN Toxicity, `MF-01`)

> **모듈**: [`vpin_toxicity.py`](file:///d:/Finance/code/stock/src/core/vpin_toxicity.py)  
> **엔진 클래스**: `VPINToxicityEngine`  
> **카탈로그 등록**: `vpin_toxicity` ([strategy_catalog.py](file:///d:/Finance/code/stock/src/core/strategy_catalog.py))  
> **Tier / 반감기**: `fast` (`1.0d`)  
> **출력 컬럼 / 파일**: `vpin_toxicity_score` / `vpin_toxicity_predictions.txt` (`StrategySpec`)

---

## 1. 전략 개요

일봉 OHLCV로부터 **Garman-Klass 변동성 추정치**와 **Bulk Volume Classification(BVC)** 을 결합해 매수·매도 체결량을 확률적으로 분해한 뒤, 거래량 동기화 정보비대칭 독성 지표(**VPIN**)를 측정하여 고독성 구간(역선택 위험)을 감쇠하고 저독성 순수 매수 압력 종목을 선별하는 미시구조 알파 전략입니다.

---

## 2. 수학적 수식 및 산출 파이프라인

1. **Garman-Klass 변동성 및 BVC 매수/매도 분해**:
   $$\sigma_{\text{GK}, i}^2 = \max\!\left(0.5 \ln\!\left(\frac{H_i}{L_i}\right)^2 - (2\ln 2 - 1)\ln\!\left(\frac{C_i}{O_i}\right)^2,\; 10^{-8}\right)$$
   $$z_{\text{ret}, i} = \frac{\ln(C_i / O_i)}{\sigma_{\text{GK}, i}}, \qquad \phi_i = \Phi(z_{\text{ret}, i})$$
   $$V_i^B = V_i \cdot \phi_i, \qquad V_i^S = V_i \cdot (1 - \phi_i)$$
2. **이동 윈도우 VPIN 및 방향성 플로우 (`window <= 20`)**:
   $$\text{VPIN}_{\text{curr}} = \text{mean}\!\left(\frac{|V^B - V^S|}{V + 10^{-6}}\right), \qquad \text{DirFlow} = \text{mean}\!\left(\frac{V^B - V^S}{V + 10^{-6}}\right)$$
3. **역선택 독성 감쇠(Calm Conviction) 및 극단 독성 페널티**:
   - 과거 롤링 VPIN 분포 기준 Z-score $z_{\text{VPIN}}$ 산출 (데이터 부족 시 $(\text{VPIN}_{\text{curr}} - 0.20) / 0.10$):
   $$\text{calm\_conviction} = 1.0 - \frac{1.0}{1.0 + \exp(-\text{clip}(z_{\text{VPIN}}, -6, 6))}$$
   - `z_VPIN > vpin_threshold_z` 시 `extreme_penalty = self.toxicity_penalty` 부과:
   $$s_i = \text{clip}\!\left(0.50 + 0.35 \cdot \text{DirFlow} \cdot \text{calm\_conviction} - \text{extreme\_penalty},\; 0.05,\; 0.95\right)$$
4. **횡단면 랭크 블렌딩**:
   $$\text{FinalScore}_i = \text{clip}\!\left(0.65 \, s_i + 0.35 \, (0.05 + 0.90 \cdot \text{pct\_rank}(s_i)),\; 0.05,\; 0.95\right)$$

---

## 3. 레짐별 동적 앙상블 가중치 (`EnsembleScoringEngine`)

| 레짐 | `BULL_LOW_VOL` | `BULL_HIGH_VOL` | `SIDEWAYS_LOW_VOL` | `SIDEWAYS_HIGH_VOL` | `BEAR_LOW_VOL` | `BEAR_HIGH_VOL` | `CRISIS` |
|---|---|---|---|---|---|---|---|
| **가중치** | `0.012659` | `0.016879` | `0.0150` | `0.0200` | `0.0200` | `0.0250` | `0.0300` |
