# 38. 크로스마켓 마이크로 모멘텀 (Cross-Market Micro Momentum, `F681`)

> **모듈**: [`cross_market_micro_momentum.py`](file:///d:/Finance/code/stock/src/core/cross_market_micro_momentum.py)  
> **엔진 클래스**: `CrossMarketMicroMomentumEngine`  
> **카탈로그 등록**: `cross_market_micro_momentum` ([strategy_catalog.py](file:///d:/Finance/code/stock/src/core/strategy_catalog.py))  
> **Tier / 반감기**: `fast` (`1.0d`)  
> **출력 컬럼 / 파일**: `cross_market_micro_mom_score` / `cross_market_micro_momentum_predictions.txt` (`StrategySpec`)

---

## 1. 전략 개요

미국 증시 정규장 마감과 한국/아시아 시장 개장 동시호가 사이의 **14.5시간 시차 갭(Timezone Trading Gap)**에서 발생하는 미반영 선행 수익률(`delta_overnight`)과, 장 초반 호가 불균형 속도(**Level-2 OFI Velocity**) 및 방향 일관성(**Directional Coherence**)을 결합하여 단기 마이크로 알파를 추출하는 초단기 알파 전략입니다.  
(모듈 내 확장 피처로 `F742` 다변량 Hawkes-VPIN-OFI 결합 및 `F762` 비마르코프 거친 분할 헤스턴(Rough Volterra-Heston) 변동성 예측 함수를 함께 제공합니다.)

---

## 2. 수학적 수식 및 산출 파이프라인

1. **미국 선행 야간 수익률 추출 (`_extract_us_overnight_return`)**:
   - 종목/섹터 매핑(`SYMBOL_BENCHMARK_OVERRIDES`, `SECTOR_BENCHMARK_DRIVERS`)으로 미국 선도 티커(`us_lead`) 및 민감도 $\beta$ 결정 (`indicators_df` 폴백 지원):
     $$r_{\text{US}} = \frac{C_{\text{US}, t}}{C_{\text{US}, t-1}} - 1$$
2. **KRX 개장 전 갭 및 미가격 야간 델타**:
   $$r_{\text{KRX, preopen}} = \frac{\text{Open}_t}{\text{Close}_{t-1}} - 1$$
   $$\Delta_{\text{overnight}} = \text{compute\_overnight\_tailwind\_delta}(r_{\text{US}}, r_{\text{KRX, preopen}}, \beta)$$
3. **Level-2 OFI 속도 / OHLCV 프록시 폴백**:
   - `level2_dict`가 제공되면 `compute_level2_ofi_velocity()` 산출, 미제공 시 `compute_ohlcv_ofi_proxy(Open_t, Close_{t-1}, Volume_t, SMA20_V)`로 대체.
4. **방향 일관성 보너스 (`coherence`)**:
   $$\text{coherence} = \begin{cases} +0.025 & \text{if } \Delta_{\text{overnight}} > 0.005 \text{ and } v_{\text{OFI}} > 0.05 \\ -0.025 & \text{if } \Delta_{\text{overnight}} < -0.005 \text{ and } v_{\text{OFI}} < -0.05 \\ 0.0 & \text{otherwise} \end{cases}$$
5. **복합 스코어 및 시그모이드 정규화**:
   $$\text{lin\_sig} = 0.35 \tanh(12.0 \, \Delta_{\text{overnight}}) + 0.25 \tanh(0.80 \, v_{\text{OFI}}) + \text{coherence}$$
   $$\text{Score} = \text{clip}\!\left(\frac{1}{1 + \exp(\text{clip}(-14.0 \cdot \text{lin\_sig}, -50, 50))},\; 0.05,\; 0.95\right)$$

---

## 3. 레짐별 동적 앙상블 가중치 (`EnsembleScoringEngine`)

| 레짐 | `BULL_LOW_VOL` | `BULL_HIGH_VOL` | `SIDEWAYS_LOW_VOL` | `SIDEWAYS_HIGH_VOL` | `BEAR_LOW_VOL` | `BEAR_HIGH_VOL` | `CRISIS` |
|---|---|---|---|---|---|---|---|
| **가중치** | `0.010853` | `0.010853` | `0.0178` | `0.0177` | `0.0088` | `0.0088` | `0.0088` |
