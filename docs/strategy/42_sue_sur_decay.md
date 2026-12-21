# 42. 다분기 실적·매출 서프라이즈 기억감쇠 (SUE/SUR Decay, `FM-01`)

> **모듈**: [`sue_sur_decay.py`](file:///d:/Finance/code/stock/src/core/sue_sur_decay.py)  
> **엔진 클래스**: `SUESURDecayEngine`  
> **카탈로그 등록**: `sue_sur_decay` ([strategy_catalog.py](file:///d:/Finance/code/stock/src/core/strategy_catalog.py))  
> **Tier / 반감기**: `slow` (`20.0d`)  
> **출력 컬럼 / 파일**: `sue_sur_decay_score` / `sue_sur_decay_predictions.txt` (`StrategySpec`)

---

## 1. 전략 개요

실적발표 후 주가 표류(**PEAD**: Post-Earnings Announcement Drift) 효과를 단일 분기가 아닌 최근 $K=4$개 분기에 걸쳐 확장하여, 표준화 이익 서프라이즈(**SUE**)와 매출 서프라이즈(**SUR**)의 누적 모멘텀을 분기 단위 지수감쇠 가중치(반감기 2분기)로 결합하는 장기 펀더멘탈 팩터입니다.

---

## 2. 수학적 수식 및 산출 파이프라인

1. **다분기 지수감쇠 가중 SUE / SUR** (`k_quarters = 4`, `decay_lambda = ln(2)/2 ≈ 0.3466`):
   $$w_k = \exp(-\lambda k), \quad k \in \{0, 1, \dots, K-1\}$$
   $$K_{\text{SUE}} = \frac{\sum_k w_k \, \text{EPS\_Surprise}_k}{\sum_k w_k}, \qquad K_{\text{SUR}} = \frac{\sum_k w_k \, \text{Rev\_Surprise}_k}{\sum_k w_k}$$
2. **폴백 계층 (단일 TTM / 가격 기반 인과 PEAD 프록시)**:
   - 다분기 이력 미제공 + 단일 TTM 재무 존재 시:
     $$K_{\text{SUE}} = 2.0 \cdot \text{ROE} + \text{EarningsGrowth}, \qquad K_{\text{SUR}} = 1.5 \cdot \text{OperatingMargin} + \text{RevenueGrowth}$$
   - 재무 미제공 + 주가 60일 이상 존재 시: 60일 및 120일 변동성 조정 수익률($\text{ret}_{60}/\sigma, \text{ret}_{120}/\sigma$) 사용.
3. **횡단면 가중 랭크 결합 (`nunique > 1` & 종목 수 `>= 2`)**:
   $$\text{blended}_i = 0.55 \cdot \text{pct\_rank}(K_{\text{SUE}, i}) + 0.45 \cdot \text{pct\_rank}(K_{\text{SUR}, i})$$
   $$\text{Score}_i = \text{clip}\!\left(0.05 + 0.90 \cdot \text{blended}_i,\; 0.05,\; 0.95\right)$$
   (단일 종목 폴백 시 $\Phi(\tanh(2.0 \cdot (0.55 K_{\text{SUE}} + 0.45 K_{\text{SUR}})))$ 사용)

---

## 3. 레짐별 동적 앙상블 가중치 (`EnsembleScoringEngine`)

| 레짐 | `BULL_LOW_VOL` | `BULL_HIGH_VOL` | `SIDEWAYS_LOW_VOL` | `SIDEWAYS_HIGH_VOL` | `BEAR_LOW_VOL` | `BEAR_HIGH_VOL` | `CRISIS` |
|---|---|---|---|---|---|---|---|
| **가중치** | `0.021099` | `0.021099` | `0.0200` | `0.0150` | `0.0150` | `0.0150` | `0.0100` |
