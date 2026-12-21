# 44. 잉여현금흐름 수익률 속도 및 가속도 (FCF Velocity & Acceleration, `FM-02`)

> **모듈**: [`fcf_velocity.py`](file:///d:/Finance/code/stock/src/core/fcf_velocity.py)  
> **엔진 클래스**: `FCFVelocityEngine`  
> **카탈로그 등록**: `fcf_velocity` ([strategy_catalog.py](file:///d:/Finance/code/stock/src/core/strategy_catalog.py))  
> **Tier / 반감기**: `slow` (`30.0d`)  
> **출력 컬럼 / 파일**: `fcf_velocity_score` / `fcf_velocity_predictions.txt` (`StrategySpec`)

---

## 1. 전략 개요

단순 현금흐름 수익률(`FCF Yield`)의 정적 수준이 아니라 **현금창출력 개선의 1차 속도(Velocity)와 2차 가속도(Acceleration)** 를 결합하여 턴어라운드 및 수익성 가속 기업을 조기 포착하는 가치·품질 결합 팩터입니다. 과다 보유 현금으로 인한 기업가치(EV) 0/음수 발산을 막기 위해 **엄격한 최소 기업가치 하한(`EV >= 0.20 * MarketCap`)** 을 적용합니다.

---

## 2. 수학적 수식 및 산출 파이프라인

1. **엄격 하한 기업가치 (Strict Floored EV)**:
   $$\text{EV}_{\text{floored}} = \max\!\left(\text{MCap} + \text{TotalDebt} - \text{CashEq},\; 0.20 \cdot \text{MCap},\; 10^{-4}\right)$$
2. **FCF 수익률 1차 속도($v$) 및 2차 가속도($a$)**:
   - **다분기 FCF 이력(3분기 이상) 보유 시**:
     $$v_0 = y_t - y_{t-1}, \qquad v_1 = y_{t-1} - y_{t-2}, \qquad a_0 = v_0 - v_1$$
   - **단일 기간 FCF 보유 시**: $\text{FCF} = \text{OCF} - \text{CapEx}$ (`free_cash_flow` 미존재 시), $\text{FCF\_Yield} = \text{FCF} / \text{EV}_{\text{floored}}$, $v = \text{FCF\_Yield} \cdot g_{\text{OCF}}$, $a = 0.5 v$.
   - **주가 기반 폴백**: 60일/120일/180일 수익률 1차·2차 차분 사용.
3. **횡단면 Z-Score 가중 결합 (`v_weight=0.65`, `a_weight=0.35`)**:
   $$z_v = \text{clip}\!\left(\frac{v_i - \mu_v}{\max(\sigma_v, 10^{-4})},\; -3.0,\; 3.0\right), \qquad z_a = \text{clip}\!\left(\frac{a_i - \mu_a}{\max(\sigma_a, 10^{-4})},\; -3.0,\; 3.0\right)$$
   $$\text{Score}_i = \text{clip}\!\left(\Phi(0.65 \, z_v + 0.35 \, z_a),\; 0.05,\; 0.95\right)$$

---

## 3. 레짐별 동적 앙상블 가중치 (`EnsembleScoringEngine`)

| 레짐 | `BULL_LOW_VOL` | `BULL_HIGH_VOL` | `SIDEWAYS_LOW_VOL` | `SIDEWAYS_HIGH_VOL` | `BEAR_LOW_VOL` | `BEAR_HIGH_VOL` | `CRISIS` |
|---|---|---|---|---|---|---|---|
| **가중치** | `0.021101` | `0.021097` | `0.0200` | `0.0200` | `0.0250` | `0.0250` | `0.0250` |
