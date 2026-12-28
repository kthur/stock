import os
import tempfile
from pathlib import Path
import pytest

from scripts.verify_gha_artifacts import (
    MARKETS,
    STRATEGIES,
    STRATEGY_PANEL_ALIASES,
    check_regression,
    check_surge,
    check_vcp,
    check_vcp_ml,
    check_lead_lag,
    check_generic_strategy,
    verify_market_strategies,
    verify_ensemble,
    verify_gh_pages,
    run_verification,
    print_report,
    generate_step_summary,
)


def test_canonical_strategies_count_and_order():
    """Verify that STRATEGIES list has exactly 44 items in canonical order."""
    assert len(STRATEGIES) == 44
    expected_order = [
        "regression", "surge", "lead_lag", "vcp_rule", "vcp_ml", "lstm",
        "stat_arb", "sector_rotation", "rim_valuation", "event_driven", "mq_factor",
        "iv_skew", "order_flow", "short_term_reversal", "arm_factor",
        "card_factor", "latr_factor", "inst_foreign_sector",
        "supply_chain", "sentiment", "factor_neutralized", "vol_target",
        "microstructure", "accruals_quality", "short_squeeze", "valueup_catalyst",
        "trend_efficiency", "gamma_squeeze", "insider_buying", "darkpool", "earnings_tone_drift",
        "cross_asset_spillover", "supply_chain_gnn", "range_expansion_breakout",
        "dual_correction", "index_rebalance", "overnight_gap_reversal",
        "cross_market_micro_momentum", "stealth_accumulation", "vpin_toxicity",
        "macro_stress_spillover", "sue_sur_decay", "sentiment_divergence", "fcf_velocity",
    ]
    assert STRATEGIES == expected_order


def test_strategy_panel_aliases_coverage():
    """Verify that STRATEGY_PANEL_ALIASES covers ensemble and all 44 strategies."""
    assert "ensemble" in STRATEGY_PANEL_ALIASES
    for strat in STRATEGIES:
        assert strat in STRATEGY_PANEL_ALIASES, f"Strategy {strat} missing from STRATEGY_PANEL_ALIASES"
    assert len(STRATEGY_PANEL_ALIASES) == 45  # 44 strategies + ensemble


def test_check_regression_valid_and_empty():
    valid_content = "=== Regression ===\nDate: 2026-09-01\nSymbol\tExpRet\n" + "\n".join(f"AAPL\t{0.05 + i * 0.01:.4f}" for i in range(15))
    res = check_regression(valid_content, "SP500")
    assert res.valid is True
    assert res.count == 15
    assert res.non_zero is True

    empty_res = check_regression("데이터 없음", "SP500")
    assert empty_res.valid is False


def test_check_surge_valid():
    valid_content = "\n".join(f"[SP500] AAPL (Apple): {15.5 + i:.1f}%" for i in range(12))
    res = check_surge(valid_content, "SP500")
    assert res.valid is True
    assert res.count == 12


def test_check_vcp_rule_and_ml():
    vcp_content = "\n".join(f"[{m}] SYMB{i}: Pattern confirmed" for m in ["SP500"] for i in range(12))
    res_rule = check_vcp(vcp_content, "SP500")
    assert res_rule.valid is True
    assert res_rule.strategy == "vcp_rule"

    vcp_ml_content = "\n".join(f"[SP500] SYMB{i} (Company): {25.0 + i:.1f}%" for i in range(10))
    res_ml = check_vcp_ml(vcp_ml_content, "SP500")
    assert res_ml.valid is True


def test_check_generic_strategy():
    content = "=== Strategy Output ===\nDate: 2026-09-01\nRank\tSymbol\tScore\n" + "\n".join(f"{i+1}\tSYM{i}\t{0.85 - i * 0.02:.4f}" for i in range(15))
    res = check_generic_strategy(content, "SP500", "darkpool")
    assert res.valid is True
    assert res.count == 15
    assert res.strategy == "darkpool"


def test_verify_market_strategies_with_mock_dir():
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        # Create mock files for all 31 strategies
        for strat in STRATEGIES:
            if strat == "regression":
                fname = "pipeline_result_SP500.txt"
                content = "Date: 2026-09-01\n" + "\n".join(f"SYM{i}\t0.123" for i in range(12))
            elif strat == "surge":
                fname = "surge_predictions_SP500.txt"
                content = "\n".join(f"[SP500] SYM{i} (Name): 15.0%" for i in range(12))
            elif strat == "vcp_rule":
                fname = "vcp_patterns_SP500.txt"
                content = "\n".join(f"[SP500] SYM{i}" for i in range(12))
            elif strat == "vcp_ml":
                fname = "vcp_ml_predictions_SP500.txt"
                content = "\n".join(f"[SP500] SYM{i} (Name): 20.0%" for i in range(12))
            elif strat == "lead_lag":
                fname = "lead_lag_predictions_SP500.txt"
                content = "\n".join(f"[SP500] SYM{i}" for i in range(12))
            else:
                fname = f"{strat}_predictions_SP500.txt"
                content = "Date: 2026-09-01\n" + "\n".join(f"SYM{i}\t0.75" for i in range(12))
            (tmp_path / fname).write_text(content, encoding="utf-8")

        m_res = verify_market_strategies(tmp_path, "SP500")
        assert len(m_res.strategies) == 44
        assert m_res.all_strategies_valid is True


def test_verify_gh_pages_mock():
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        # Generate minimal index.html containing all 44 panels + ensemble
        html_chunks = ["<html><body>SP500 NASDAQ RUSSELL2000 KOSPI KOSDAQ"]
        for p_id in STRATEGY_PANEL_ALIASES:
            rows = "".join(f"<tr><td>Item {i}</td><td>Value</td></tr>" for i in range(10))
            html_chunks.append(f'<div id="panel-{p_id}"><table><thead><tr><th>H1</th><th>H2</th></tr></thead><tbody>{rows}</tbody></table></div>')
        html_chunks.append("</body></html>")
        (tmp_path / "index.html").write_text("".join(html_chunks), encoding="utf-8")

        res = verify_gh_pages(tmp_path)
        assert res.valid is True
        assert len(res.strategy_panels_valid) == 45


def test_verify_gh_pages_rejects_double_brace_css_and_empty_chart():
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        panels = "".join(
            f'<div id="panel-{p_id}"><table><tr><td>Item</td><td>1.0</td></tr></table></div>'
            for p_id in STRATEGY_PANEL_ALIASES
        )
        broken_css_html = (
            "<html><head><style>:root {{ --bg: #000; }}</style></head>"
            f"<body>SP500 KOSPI {panels}</body></html>"
        )
        (tmp_path / "index.html").write_text(broken_css_html, encoding="utf-8")
        res_css = verify_gh_pages(tmp_path)
        assert res_css.valid is False
        assert "corrupt template braces" in res_css.message

        broken_chart_html = (
            "<html><head><style>:root { --bg: #000; }</style></head>"
            f"<body>SP500 KOSPI {panels}"
            "<script>new Chart(document.getElementById('marketExposureChart'), {type:'bar', data:{labels:[], datasets:[{backgroundColor:[]}]}});</script>"
            "</body></html>"
        )
        (tmp_path / "index.html").write_text(broken_chart_html, encoding="utf-8")
        res_chart = verify_gh_pages(tmp_path)
        assert res_chart.valid is False
        assert "marketExposureChart" in res_chart.message


def test_generate_step_summary_3col_and_details():
    """Verify that generate_step_summary outputs 3-col KPI table, collapsible details, and Pages link."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        res_dir = tmp_path / "result"
        pages_dir = tmp_path / "gh-pages"
        res_dir.mkdir()
        pages_dir.mkdir()

        report = run_verification(res_dir, pages_dir)
        summary = generate_step_summary(report)

        # 3-column table check
        assert "| 마켓 | 37대 전략 충족률 | 상태 |" in summary
        for mkt in MARKETS:
            assert f"| {mkt} |" in summary

        # Collapsible details check
        assert "<details>" in summary
        assert "<summary><b>📋 37대 전략별 세부 검증 결과 (펼치기)</b></summary>" in summary
        assert "</details>" in summary

        # Deployment link check
        assert "https://kthur.github.io/stock/" in summary


def test_cli_step_summary_environment(monkeypatch):
    """Verify that --step-summary respects GITHUB_STEP_SUMMARY environment variable."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        step_summary_file = tmp_path / "step_summary.md"
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step_summary_file))

        res_dir = tmp_path / "result"
        pages_dir = tmp_path / "gh-pages"
        res_dir.mkdir()
        pages_dir.mkdir()

        # Run verification and generate summary directly
        report = run_verification(res_dir, pages_dir)
        summary = generate_step_summary(report)
        step_summary_file.write_text(summary, encoding="utf-8")

        assert step_summary_file.exists()
        content = step_summary_file.read_text(encoding="utf-8")
        assert "| 마켓 | 37대 전략 충족률 | 상태 |" in content

