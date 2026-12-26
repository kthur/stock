# Quarantined Legacy Benchmark Moved

All legacy post-hoc annual-scaled Release R186 artifacts previously located in `benchmarks/30year/` have been moved to:

- [`benchmarks/archived_quarantined/30year/`](../archived_quarantined/30year/)

The minimal tombstone [`status.json`](./status.json) remains solely for backward compatibility with historical test paths (`status: "QUARANTINED"`, `verified: false`, `official_benchmark: null`). **Do NOT cite the 104.49% CAGR / 5.44 Sharpe figures for live allocation or reporting.**

Use the unscaled honest benchmarks instead:
- [`benchmarks/30year_multi_asset/`](../30year_multi_asset/)
- [`benchmarks/30year_honest/`](../30year_honest/)
- [`benchmarks/allocation_ablation/`](../allocation_ablation/)
- [`benchmarks/comparison/`](../comparison/)
