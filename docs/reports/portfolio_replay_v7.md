# v7 오프라인 재현 부록

[본문으로 돌아가기](../PORTFOLIO_RETURN_IMPROVEMENT_V7.md)

커밋 `770c3c63`의 연구 함수와 기존 로컬 캐시를 사용한다. 재생에 필요한 원본은 Git에 포함되지 않을 수 있다. 실시간 파이프라인·브로커 연결·학습은 실행하지 않는다. 아래 코드는 본문 계산을 한 순서로 모은 재현 예제이며 저장 결과에는 반올림 오차를 허용한다.

## 준비

- 프로젝트 루트에서 Python 3.12 가상환경과 `HISTORICAL_OFFLINE=1`을 사용한다. [v5 연구 모듈](../../scripts/research_return_improvement/v5_followthrough.py)의 `INDICATORS_DB`, `CACHE_DIR_STOCK`, 멀티에셋 가격 캐시가 필요하다. 지표 DB는 `scratch/recovery-sp500-indicators.db`다.
- 기준 자료는 아래 1절의 `v3, v5dir, v6, audit`이다. 27개 조합·복귀일·상폐 표는 `scratch/return_improvement_v5/followthrough_20261223_184025/`의 `grid_27cell_v5.csv`, `r1_counterfactual_events.csv`, `missing_41_audit.csv`를 사용했다. 기존 주문 재생은 `scratch/return_improvement_v6/w6_c8975d45/`, 신호 계약은 `scratch/return_improvement_v6/evidence_c8975d45/contract.csv`다.
- 네 개 Python 블록은 같은 세션에서 순서대로 실행한다. 한 파일로 합치면 저장소 루트의 PowerShell에서 `Get-Content -Raw -Encoding utf8 .\scratch\v7_check.py | & .\.venv\python.exe -B -`로 실행할 수 있다. 출력 위치는 2절에서 새로 만든 경로가 표시된다.
- 이번 세션의 계산 파일이 남아 있다면 2절을 건너뛰고 `dest = Path("scratch/return_improvement_v7/review_770c3c63")`를 지정해 1·3·4절만 실행하면 된다. 이 경우 기존 일별 경로와 본문 표의 일치 여부를 검사한다. 입력 누락 또는 해시 불일치가 있으면 다른 버전 자료를 섞지 않는다.

## 1. 입력 확인

```python
from dataclasses import replace
from pathlib import Path
from tempfile import mkdtemp
import hashlib
import json
import os
import numpy as np
import pandas as pd

os.environ["HISTORICAL_OFFLINE"] = "1"
from scripts.research_return_improvement import v5_followthrough as v5
from scripts.research_return_improvement import v6_strategy_review as review
from scripts.research_return_improvement import v6_followthrough as ft

root = Path("scratch")
v3 = root / "return_improvement_v3/v3_baseline_20261223/v3_summary.json"
v5dir = root / "return_improvement_v5/review_3f2ed72a/local"
v6 = root / "return_improvement_v6/review_c8975d45"
audit = root / "return_improvement_v6/followthrough_20261224_000735"
m = json.loads((audit / "manifest.json").read_text(encoding="utf-8"))
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

assert digest(v3) == m["schedule_sha256"]
assert digest(v6 / "annual.csv") == m["annual_rules_sha256"]
assert all(digest(audit / k) == v for k, v in m["artifacts"].items())
files = json.loads((v6 / "manifest.json").read_text(encoding="utf-8"))["files"]
assert all(digest(v6 / k) == v for k, v in files.items())

def daily(p):
    return pd.read_csv(p, index_col=0, parse_dates=True)

ref5 = daily(v5dir / "returns.csv")
ref6 = daily(v6 / "returns.csv")
cases = [("base", 1, 0), ("cost", 1.5, 0), ("delay", 1, 1), ("combined", 1.5, 1)]
for case, _, _ in cases:
    k = case + "_R3"
    assert ref5.index.equals(ref6.index)
    np.testing.assert_allclose(ref5[k], ref6[k], rtol=0, atol=1e-12)
```

## 2. 경로 20개 재생

종목 단위 유효 계수는 재정규화 전후를 남기는 `score_weight_audit`에서 가져온다. 5월의 규칙 변경은 신호일 경계다. 새 규칙을 적용하기 위해 보유나 내부 상태를 초기화하지 않는다.

```python
dest = Path(mkdtemp(prefix="portfolio_v7_", dir=root))
print(dest, flush=True)
schedule = v5._load_purged_schedule(v3)
catalog = v5.build_strategy_provenance_table()
drop = {r["strategy_key"] for r in catalog
        if r["stock_bt_implementation_type"] != "RULE_BASED_FACTOR"}
eligible = {r["strategy_key"] for r in catalog} - drop - review.RISK
ma = v5.HistoricalDataPipeline(use_cache=True, auto_download=False)
pipe = v5.HistoricalStockUniversePipeline(indicators_db_path=v5.INDICATORS_DB, cache_dir=v5.CACHE_DIR_STOCK,
                                         use_cache=True, strict_pit=True)
panel = pipe.load_30year_stock_universe_panel("1996-01-01", "2026-08-31",
                                              markets=list(v5.CORE_5), symbols_per_market=35)
ref = v5.Historical30YrBacktester(data_pipeline=ma, markets="MULTI_ASSET", max_gross_leverage=1.45,
                                 enable_dynamic_fx_hedge=True)
ref.load_data()
ref._refresh_np_cache()
calendar = ref._aligned_dates
arrays = v5.build_stock_panel_calendar_and_delisting_arrays(
    panel, calendar, base_currency="KRW", use_raw_observations=True, use_unified_delisting=True,
)
vols = v5._compute_vols(panel, arrays["symbols"], calendar)
bt = v5.HistoricalStockUniverseBacktester(pipeline=pipe, start_date="1996-01-01", end_date="2026-08-31",
                                         rebalance_freq_days=10, strict_pit=True, base_currency="KRW",
                                         markets=list(v5.CORE_5), symbols_per_market=35,
                                         enable_multi_asset_portable_alpha=False)
bt._panel = panel
cfg = next(c for c in v5.make_experiment_configs(v3_fixes=True)
           if c.candidate_id == "EXP_C_NO_REDISTRIB_INCOMPLETE")
breadth = v5.local_breadth(panel, list(calendar[calendar.year >= 2006]))
assert len(arrays["symbols"]) == 76
assert not (ma.get_synthetic_row_count() or pipe.get_synthetic_row_count())
annual = pd.read_csv(v6 / "annual.csv")
selection = review.market_scales(breadth, annual, eligible)
a10 = next(x for x in v5.make_experiment_configs(v3_fixes=True)
           if x.candidate_id == "EXP_A_10_NODELAY_0")
cache = {}

def resolver(scales=None, omit=None, audit_weights=None):
    excluded = drop | (omit or set())
    return v5.audit._SelectiveLazyAlphaResolver(
        panel, bt, cache, schedule, extra_drop_fn=lambda dt, reg: excluded,
        local_scales=scales, score_weight_audit=audit_weights)

def sim(config, engine, cost=1.0, lag=0, **kwargs):
    config = v5.study._with_stress(config, fric_mult=cost, extra_lag=lag)
    return v5.run_unified_experiment(config, ma, panel, bt, arrays, vols, engine, **kwargs)

start, end = "2021-05-01", "2021-09-30"
stop = int(calendar.searchsorted(pd.Timestamp(end), side="right")) - 1
paths, pnl, weights = {}, {}, {}
for label in ["RR", "SS", "SR", "RS"]:
    scales = {k: v for k, v in selection.items()
              if (label[0] if k[0] < start else label[1]) == "S"}
    rr = resolver(scales or None, audit_weights=weights if label == "RR" else None)
    out, tel = sim(cfg, rr, capture_pnl_series=True, capture_daily_targets=True,
                   stop_after_bar=None if label == "RR" else stop)
    paths[label] = out.daily_returns
    pnl[label] = tel["daily_pnl_rows"]
    print(label, ft._pnl_component_diff_krw(pnl[label], pnl["RR"], start, end), flush=True)
pd.DataFrame(paths).to_csv(dest / "daily.csv")
pd.concat([before.assign(date=d, regime=g, market=before.index.map(panel.market_map))
           for (d, g), (before, _) in weights.items() if "2006" <= d < "2026"]
          ).to_csv(dest / "coeff.csv")
breadth.to_csv(dest / "breadth.csv", index=False)
pd.DataFrame([(d, mkt, k) for (d, mkt), scales in selection.items() for k in scales],
             columns=["date", "market", "strategy"]).to_csv(dest / "scale.csv", index=False)

engines = {
    "A10": (a10, None),
    "R3_standard": (replace(cfg, no_delay_risk_only=False), resolver()),
    "DROP_mq_factor": (cfg, resolver(omit={"mq_factor"})),
    "ANN08_sector_rotation": (cfg, resolver(
        review.market_scales(breadth, annual, {"sector_rotation"}))),
}
factorial, shortlist = {}, {}
for case, cost, lag in cases:
    for name, (config, engine) in engines.items():
        result, tel = sim(config, engine, cost, lag)
        s = result.daily_returns
        if name in ("A10", "R3_standard"):
            factorial[case + "_" + name] = s
        else:
            shortlist[name + "_" + case] = s
        print(case, name, tel["pnl_attribution_check_diff_krw"], flush=True)
pd.DataFrame(factorial).to_csv(dest / "factorial_daily.csv")
pd.DataFrame(shortlist).to_csv(dest / "shortlist_daily.csv")
```

## 3. 경로·신뢰구간 확인

RR·SS 일별 수익과 보관본, 네 경로의 전환 이전 동일성, 16개 조합의 기간별 성과와 두 전략의 구간을 대조한다. `_circular_block_bootstrap_ci`는 v5와 같은 기간·월별 블록·시드를 적용한다.

```python
paths = daily(dest / "daily.csv")
fac = daily(dest / "factorial_daily.csv")
single = daily(dest / "shortlist_daily.csv")
for left, right in [("RR", "RS"), ("SS", "SR")]:
    assert paths.loc[:"2021-04-30", left].equals(paths.loc[:"2021-04-30", right])
for label, k in [("RR", "base_R3"), ("SS", "base_selection")]:
    v = paths[label].dropna()
    np.testing.assert_allclose(v, ref6.loc[v.index, k], rtol=0, atol=1e-12)
t = paths.loc["2021-05":"2021-09"]
assert len(t) == 109 and t.notna().all().all()
logs = np.log1p(t).sum() * 10000
print("window bp", logs - logs.RR)

reports = Path("docs/reports")
grid = pd.read_csv(reports / "portfolio_paths_v7.csv").set_index(["case", "period"])
trials = pd.read_csv(reports / "strategy_trials_v7.csv").set_index("experiment")
for case, _, _ in cases:
    x = pd.DataFrame({k: ref5[case + "_" + k] for k in ("A00", "C", "R3")})
    for k in ("A10", "R3_standard"):
        x[k] = fac[case + "_" + k]
    assert x.notna().all().all()
    for period in ("2006-2025", "2006-2020", "2021-2025", "2026-2026"):
        a, b = period.split("-")
        z = x.loc[a:b]
        annualizer = 1 if a == "2026" else 252 / len(z)
        y = np.expm1(np.log1p(z).sum() * annualizer) * 100
        row = grid.loc[(case, period)]
        np.testing.assert_allclose(y, row[y.index].astype(float), rtol=0, atol=1e-6)
    for name in ("DROP_mq_factor", "ANN08_sector_rotation"):
        v = single[name + "_" + case]
        ci = v5._circular_block_bootstrap_ci(v, x.R3)
        for side in ("low", "high"):
            assert ci["ci_" + side + "_pp"] == trials.at[name, case + "_" + side + "_pp"]
print("Returns and intervals OK")
```

## 4. 재정규화와 시장별 IC 확인

계수 0인 행은 감액 대상에서 제외한다. 다른 전략의 최대 변화량은 감액 대상을 뺀 각 행의 최대값이다. 시장 지표는 결정일보다 앞선 현지 관측일로 계산한 국면에 대해 재집계한다. 신호 도착 시각은 별도 검증 과제로 남아 있다.

```python
weights = pd.read_csv(dest / "coeff.csv", dtype={"symbol": str})
keys = list(weights.columns[1:45])
assert len(keys) == 44 and len(weights) == 28831
scales = pd.read_csv(dest / "scale.csv")
shifts = pd.read_csv(reports / "strategy_shifts_v7.csv").set_index("strategy")
for name, expected in shifts.iterrows():
    eligible = scales[scales.strategy == name]
    q = weights.merge(eligible, on=["date", "market"], validate="m:1")
    q = q[q[name] > 0]
    old = q[keys]
    new = old.div(1 - 0.2 * old[name], axis=0)
    new[name] *= 0.8
    delta = (new - old).abs() * 100
    peer = delta.drop(columns=name).max(axis=1)
    assert len(q) == expected.symbol_days and q.date.nunique() == expected.days
    np.testing.assert_allclose(
        [delta[name].max(), peer.max(), peer.quantile(0.95)],
        [expected.self_max_pp, expected.peer_max_pp, expected.peer_p95_rowmax_pp],
        atol=1e-6, rtol=0)

breadth = pd.read_csv(dest / "breadth.csv")
dates = weights[["date", "market"]].drop_duplicates()
b = breadth.merge(dates, on=["date", "market"], validate="1:1")

def state(n, k):
    if n < 5:
        return "UNKNOWN"
    if k / n >= 0.55:
        return "BULL"
    return "BEAR" if k / n < 0.35 else "SIDEWAYS"

def unstable(r):
    if r.local_trend == "UNKNOWN":
        return np.nan
    n = r.n_symbols
    k = round(n * r.local_breadth_200d)
    assert state(n, k) == r.local_trend
    return int(any(state(n - 1, k - j) != r.local_trend
                   for j in (0, 1) if 0 <= k - j <= n - 1))

b["flip"] = b.apply(unstable, axis=1)
print(b.groupby("market").flip.agg(["sum", "count"]))
pairs = pd.read_csv(v6 / "paired.csv")
keys = ["strategy", "market", "local_trend"]
target = pd.read_csv(reports / "strategy_market_v7.csv").set_index(keys, verify_integrity=True)
for label, period in [("prior", pairs.realized < "2021"), ("recent", pairs.date >= "2021")]:
    data = pairs[period & pairs.active].merge(
        b[["date", "market", "local_trend", "flip"]], how="left",
        on=["date", "market", "local_trend"], validate="m:1")
    assert data.flip.notna().all()
    stats = data.groupby(keys).agg(n=("date", "size"),
        years=("date", lambda d: d.str[:4].nunique()),
        ic1=("ic1", "mean"), ic2=("ic2", "mean"), unstable=("flip", "sum"))
    stats["stable_ic2"] = data[data.flip == 0].groupby(keys).ic2.mean()
    assert stats.index.isin(target.index).all()
    stats = stats.reindex(target.index)
    for k in stats:
        col = stats[k].fillna(0) if k in ("n", "years", "unstable") else stats[k]
        np.testing.assert_allclose(col, target[label + "_" + k], atol=1e-6, rtol=0, equal_nan=True)
print("OK")
```
