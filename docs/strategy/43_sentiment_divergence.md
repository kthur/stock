# 43. 기관·개인 수급 센티먼트 괴리 (Sentiment Divergence, `SM-05`)

> **모듈**: [`sentiment_divergence.py`](file:///d:/Finance/code/stock/src/core/sentiment_divergence.py)  
> **엔진 클래스**: `SentimentDivergenceEngine`  
> **카탈로그 등록**: `sentiment_divergence` ([strategy_catalog.py](file:///d:/Finance/code/stock/src/core/strategy_catalog.py))  
> **Tier / 반감기**: `medium` (`5.0d`)  
> **출력 컬럼 / 파일**: `sentiment_divergence_score` / `sentiment_divergence_predictions.txt` (`StrategySpec`)

---

## 1. 전략 개요

공포 또는 과열로 인해 가격 모멘텀이 극단값($\text{RSI}_{14}$이 50에서 멀어진 상태)에 놓였을 때, **개인(Retail) 추격·투매와 반대 방향으로 유입되는 기관/외국인(Institutional/Foreign) 순매수 스프레드 Z-score**를 증폭하여 스마트머니와 소매 투자자 간의 행동적 괴리를 포착하는 역발상·수급 팩터입니다.

---

## 2. 수학적 수식 및 산출 파이프라인

1. **수급 스프레드 Z-score ($Z_{\text{spread}} \in [-3.0, 3.0]$)**:
   - 직접 수급 Z-score (`inst_flow_z`, `retail_flow_z`) 보유 시: $Z_{\text{spread}} = \text{clip}(Z_{\text{inst}} - Z_{\text{retail}}, -3.0, 3.0)$.
   - 거래량 컬럼(`inst_volume`/`retail_volume` 또는 `foreign_net_buy`/`retail_net_buy`) 보유 시: 거래량 대비 순수급 비율 시계열의 20일 이동 Z-score 산출.
   - OHLCV 폴백 프록시:
     $$\text{spread}_t = \text{CLV}_t \cdot \ln\!\left(1 + \text{clip}\!\left(\frac{V_t}{\text{ADV}_{20}}, 0.1, 10.0\right)\right) - 0.5 \, r_{t, 1\text{d}}$$
2. **$\text{RSI}_{14}$ 극단 이격도 상호작용 (`DivAlpha`)**:
   $$\text{DivAlpha}_t = Z_{\text{spread}} \cdot \left(1.0 + \frac{|\text{RSI}_{14} - 50.0|}{50.0}\right)$$
3. **연속 로지스틱 사영 및 횡단면 블렌딩**:
   $$s_i = \text{clip}\!\left(\frac{1}{1 + \exp(-\text{clip}(\text{slope} \cdot \text{DivAlpha}_t, -6, 6))},\; 0.05,\; 0.95\right)$$
   $$\text{FinalScore}_i = \text{clip}\!\left(0.65 \, s_i + 0.35 \, (0.05 + 0.90 \cdot \text{pct\_rank}(s_i)),\; 0.05,\; 0.95\right)$$

---

## 3. 레짐별 동적 앙상블 가중치 (`EnsembleScoringEngine`)

| 레짐 | `BULL_LOW_VOL` | `BULL_HIGH_VOL` | `SIDEWAYS_LOW_VOL` | `SIDEWAYS_HIGH_VOL` | `BEAR_LOW_VOL` | `BEAR_HIGH_VOL` | `CRISIS` |
|---|---|---|---|---|---|---|---|
| **가중치** | `0.016879` | `0.012659` | `0.0200` | `0.0250` | `0.0200` | `0.0150` | `0.0150` |
