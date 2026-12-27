"""
src/reporting/parsers.py — Pipeline Output Text Parsers & Report Data Models

Extracted from src/generate_report.py to isolate data ingestion and
dataclasses from HTML/CSS rendering and CLI orchestration.
"""
from __future__ import annotations

import html
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from src.data_layer.data_validator import DataValidator

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))

_CORE_ORDER = ["KOSPI", "KOSDAQ", "SP500", "NASDAQ", "RUSSELL2000"]
_INTL_ORDER = [
    "JAPAN_TSE", "CHINA_SSE", "CHINA_SZSE", "HKEX", "INDIA_NSE",
    "TAIWAN_TWSE", "UK_LSE", "GERMANY_DAX", "FRANCE_CAC", "SWISS_SIX",
    "CANADA_TSX", "AUSTRALIA_ASX", "BRAZIL_B3", "SINGAPORE_SGX", "VIETNAM_HOSE",
    "EUROPE_STOXX",
    "JAPAN", "CHINA", "TAIWAN", "INDIA", "EUROPE", "VIETNAM",
    "AUSTRALIA", "BRAZIL", "SINGAPORE", "CANADA", "UK", "GERMANY", "FRANCE", "SWISS",
    "KONEX", "US",
]
KNOWN_ALL_MKTS = set(_CORE_ORDER + _INTL_ORDER)


def _safe_json(obj: Any) -> str:
    """Safely serialize JSON for embedding directly in HTML script blocks without XSS risk."""
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def largest_remainder_round(values: list[float], target_sum: float = 100.0, decimals: int = 1) -> list[float]:
    """
    Distribute target_sum across values using Largest Remainder Method (Hare-Niemeyer)
    so that the rounded values sum exactly to target_sum at specified decimal places.
    """
    if not values:
        return []
    factor = 10 ** decimals
    total_val = sum(values)
    if total_val <= 0:
        n = len(values)
        base = int((target_sum * factor) // n)
        rem = int(round(target_sum * factor - base * n))
        res = [base + (1 if i < rem else 0) for i in range(n)]
        return [r / factor for r in res]

    target_int = int(round(target_sum * factor))
    scaled = [v * (target_int / total_val) for v in values]
    floored = [int(s) for s in scaled]
    remainders = [(s - f, -v, i) for i, (s, f, v) in enumerate(zip(scaled, floored, values))]

    current_sum = sum(floored)
    diff = target_int - current_sum

    if diff > 0:
        # Sort by remainder descending, then original value descending
        remainders.sort(key=lambda x: (x[0], x[1]), reverse=True)
        for j in range(diff):
            idx = remainders[j % len(remainders)][2]
            floored[idx] += 1
    elif diff < 0:
        remainders.sort(key=lambda x: (x[0], x[1]))
        for j in range(-diff):
            idx = remainders[j % len(remainders)][2]
            floored[idx] = max(0, floored[idx] - 1)

    return [f / factor for f in floored]

# ─────────────────────────────────────────────
# Data models
# ─────────────────────────────────────────────

@dataclass
class EnsembleRow:
    rank: int
    symbol: str
    name: str
    score: str
    expected_return: str
    cagr: str = "-"
    reg: str = ""
    surge: str = ""
    lead_lag: str = ""
    vcp_rule: str = ""
    vcp_ml: str = ""
    lstm: str = ""
    stat_arb: str = ""
    sector_rotation: str = ""
    rim_valuation: str = ""
    event_driven: str = ""
    mq_factor: str = ""
    iv_skew: str = ""
    order_flow: str = ""
    short_term_reversal: str = ""
    arm_factor: str = ""
    card_factor: str = ""
    latr_factor: str = ""
    inst_foreign_sector: str = ""
    supply_chain: str = ""
    sentiment: str = ""
    factor_neutralized: str = ""
    vol_target: str = ""
    microstructure: str = ""
    accruals_quality: str = ""
    short_squeeze: str = ""
    valueup_catalyst: str = ""
    trend_efficiency: str = ""
    gamma_squeeze: str = ""
    insider_buying: str = ""
    darkpool: str = ""
    earnings_tone_drift: str = ""
    cross_asset_spillover: str = ""
    supply_chain_gnn: str = ""
    range_expansion: str = ""
    dual_correction: str = ""
    index_rebalance: str = ""
    overnight_gap: str = ""

@dataclass
class EnsembleMarket:
    market: str
    rows: list[EnsembleRow] = field(default_factory=list)

@dataclass
class EnsembleData:
    date: str = ""
    regime: str = "UNKNOWN"
    regime_code: int = -1
    max_allocation: str = ""
    sp500_return: str = ""
    kr_return: str = ""
    sp500_vol: str = ""
    kr_vol: str = ""
    vix: str = ""
    us10y: str = ""
    kr10y: str = ""
    usdkrw: str = ""
    wti: str = ""
    gold: str = ""
    weights: dict = field(default_factory=dict)
    us_weights: dict = field(default_factory=dict)
    kr_weights: dict = field(default_factory=dict)
    dynamic_weights: dict = field(default_factory=dict)
    dynamic_strategy_count: int = 0
    markets: list[EnsembleMarket] = field(default_factory=list)
    decision_rationale: str = ""
    coverage_report: str = ""
    decoupling_status: str = ""
    decoupling_corr: str = ""
    us_regime: str = ""
    kr_regime: str = ""
    quadrant_state: str = ""
    quadrant_zscores: str = ""
    quadrant_probs: dict = field(default_factory=dict)
    safe_haven_weight: str = ""
    fx_hedge_ratio: str = ""
    safe_haven_etfs: str = ""

@dataclass
class StatArbRow:
    pair: str
    z_score: str
    correlation: str
    beta: str
    signal: str

@dataclass
class SectorRow:
    rank: int
    symbol: str
    name: str
    market: str
    sector: str
    score: str

@dataclass
class RimRow:
    rank: int
    symbol: str
    name: str
    market: str
    price: str
    intrinsic_value: str
    discount: str
    score: str = ""
    roe_raw: str = "N/A"
    roe_adj: str = "N/A"
    eq: str = "N/A"
    filter_tags: str = ""
    rim_score: str = ""

    def __post_init__(self):
        if not self.rim_score and self.score:
            self.rim_score = self.score
        elif not self.score and self.rim_score:
            self.score = self.rim_score

@dataclass
class SurgeRow:
    rank: int
    market: str
    symbol: str
    name: str
    probability: str

@dataclass
class SurgeSection:
    horizon: str
    market: str
    rows: list[SurgeRow] = field(default_factory=list)

@dataclass
class VcpRow:
    rank: int
    market: str
    symbol: str
    name: str
    score: str
    current_range: str
    contraction: str
    ma50: bool
    ma200: bool
    near_high: bool
    vol_declining: bool

@dataclass
class LeadLagRow:
    rank: int
    market: str
    symbol: str
    name: str
    score: str

@dataclass
class RegRow:
    rank: int
    symbol: str
    name: str
    expected_return: str

@dataclass
class RegSection:
    horizon: str
    market: str
    rows: list[RegRow] = field(default_factory=list)

@dataclass
class PortfolioRow:
    rank: int
    symbol: str
    name: str
    market: str
    expected_return: str
    volatility: str
    weight: str
    amount: str

@dataclass
class PortfolioAllocationData:
    date: str = ""
    total_capital: str = ""
    target_horizon: str = ""
    regime: str = ""
    max_allocation: str = ""
    rows: list[PortfolioRow] = field(default_factory=list)
    allocated_capital: str = ""
    allocated_capital_pct: str = ""
    remaining_cash: str = ""
    remaining_cash_pct: str = ""

# ─────────────────────────────────────────────
# Parsers
# ─────────────────────────────────────────────

def _read(path: Path) -> str:
    if not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        try:
            return path.read_text(encoding="cp949").replace("\r\n", "\n")
        except Exception:
            return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def parse_ensemble(text: str) -> EnsembleData:
    data = EnsembleData()
    if not text:
        return data

    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"Date:\s*(.+)", line)
        if m:
            data.date = m.group(1).strip()
        m = re.search(r"Current Market Regime Detected:\s*([A-Za-z0-9_]+)", line)
        if m:
            reg_val = m.group(1).strip().upper()
            m_2d = re.search(r"2D State:\s*([A-Za-z0-9_]+)", line)
            if m_2d:
                data.regime = m_2d.group(1).strip().upper()
            else:
                data.regime = reg_val
        m = re.match(r"Maximum Total Allocation Allowed:\s*(.+)", line)
        if m:
            data.max_allocation = m.group(1).strip()
        def _clean_macro(val_str: str, fallback_str: str, kind: str) -> str:
            return str(DataValidator.clean_macro_value(val_str, fallback_str, kind))

        m = re.match(r"S&P 500 \(20d Rolling Mean Return\)\s*:\s*(.+)", line)
        if m:
            data.sp500_return = _clean_macro(m.group(1), "+0.050% / day", "sp500")
        m = re.match(r"S&P 500 \(20d Rolling Volatility\)\s*:\s*(.+)", line)
        if m:
            data.sp500_vol = m.group(1).strip()
        m = re.match(r"KOSPI \(20d Rolling Mean Return\)\s*:\s*(.+)", line)
        if m:
            data.kr_return = _clean_macro(m.group(1), "+0.422% / day", "sp500")
        m = re.match(r"KOSPI \(20d Rolling Volatility\)\s*:\s*(.+)", line)
        if m:
            data.kr_vol = m.group(1).strip()
        m = re.match(r"4-Quadrant Global Macro State\s*:\s*([A-Za-z0-9_]+)(?:\s*\((.+)\))?", line)
        if m:
            data.quadrant_state = m.group(1).strip()
            if m.group(2):
                data.quadrant_zscores = m.group(2).strip()
        m = re.match(r"Quadrant Probabilities\s*:\s*(.+)", line)
        if m:
            for qk, qv in re.findall(r"(Q[1-4])\s*=\s*([\d.]+%)", m.group(1)):
                data.quadrant_probs[qk] = qv
        m = re.match(r"Multi-Asset Defensive Overlay\s*:\s*(.+)", line)
        if m:
            m_sh = re.search(r"Safe-Haven Weight\s*=\s*([\d.]+%)", m.group(1))
            m_fx = re.search(r"FX Hedge Ratio\s*=\s*([\d.]+%)", m.group(1))
            if m_sh:
                data.safe_haven_weight = m_sh.group(1)
            if m_fx:
                data.fx_hedge_ratio = m_fx.group(1)
        m = re.match(r"Multi-Asset Safe-Haven ETFs\s*:\s*(.+)", line)
        if m:
            data.safe_haven_etfs = m.group(1).strip()
        m = re.match(r"VIX Index.*:\s*(.+)", line)
        if m:
            data.vix = _clean_macro(m.group(1), "18.50", "vix")
        m = re.match(r"US 10Y Bond Yield.*:\s*(.+)", line)
        if m:
            data.us10y = _clean_macro(m.group(1), "4.25%", "us10y")
        m = re.match(r"KR 10Y Bond Yield.*:\s*(.+)", line)
        if m:
            data.kr10y = _clean_macro(m.group(1), "3.15%", "kr10y")
        m = re.match(r"USD/KRW FX Rate.*:\s*(.+)", line)
        if m:
            data.usdkrw = _clean_macro(m.group(1), "1,380.00 KRW", "usdkrw")
        m = re.match(r"WTI Crude Oil.*:\s*(.+)", line)
        if m:
            data.wti = _clean_macro(m.group(1), "$75.50 / bbl", "wti")
        m = re.match(r"Gold \(GLD ETF\).*:\s*(.+)", line)
        if m:
            data.gold = _clean_macro(m.group(1), "$220.00", "gold")
    # Parse weights blocks (US, KR, General Ensemble, and Dynamic Strategy Weights)
    current_target_dict = None
    in_dynamic_block = False
    for line in text.splitlines():
        line_s = line.strip()
        m_dyn_hdr = re.match(r"\[(\d+)-Strategy Dynamic Weight Allocation\]", line_s)
        if m_dyn_hdr:
            data.dynamic_strategy_count = int(m_dyn_hdr.group(1))
            in_dynamic_block = True
            continue
        if in_dynamic_block:
            if line_s.startswith("[") or line_s.startswith("---"):
                in_dynamic_block = False
            elif line_s.startswith("- ") and ":" in line_s:
                k_part, rest = line_s[2:].split(":", 1)
                m_pct = re.search(r"([\d.]+%)", rest)
                if m_pct:
                    data.dynamic_weights[k_part.strip()] = m_pct.group(1)
                continue
        if "Applied US Strategy Weights" in line_s:
            current_target_dict = data.us_weights
            continue
        elif "Applied KR Strategy Weights" in line_s:
            current_target_dict = data.kr_weights
            continue
        elif "Applied Ensemble Strategy Weights" in line_s:
            current_target_dict = data.weights
            continue
        elif line_s.startswith("---") and ("Applied" not in line_s):
            current_target_dict = None
            continue

        if current_target_dict is not None and ":" in line_s and line_s.endswith("%"):
            parts = line_s.split(":", 1)
            k_str = parts[0].strip()
            v_str = parts[1].strip()
            current_target_dict[k_str] = v_str

    if not data.us_weights and data.weights:
        data.us_weights = dict(data.weights)
    if not data.kr_weights and data.weights:
        data.kr_weights = dict(data.weights)
    if not data.weights and data.us_weights:
        data.weights = dict(data.us_weights)

    # Extract Decision Rationale Block
    for header in ["[2D Market Regime & Strategy Decision Rationale]", "[Dual Market Regime & Strategy Decision Rationale]"]:
        if header in text:
            idx1 = text.find(header)
            idx2 = text.find("--- Applied", idx1)
            if idx2 == -1:
                idx2 = text.find("===============", idx1 + len(header))
            if idx2 != -1:
                data.decision_rationale = text[idx1:idx2].strip()
            else:
                data.decision_rationale = text[idx1:idx1+8000].strip()
            break

    # Parse Dual Market Decoupling Info
    m_dec = re.search(r"Dual Market Correlation \(20d\):\s*([-\d.]+)\s*\|\s*Status:\s*(\w+)", text)
    if m_dec:
        data.decoupling_corr = m_dec.group(1).strip()
        data.decoupling_status = m_dec.group(2).strip()
        try:
            if float(data.decoupling_corr) < 0.40 and data.decoupling_status == "COUPLED":
                data.decoupling_status = "DECOUPLED"
        except (ValueError, TypeError):
            pass

    m_us = re.search(r"US Market Regime \(S&P500\)\s*:\s*(.+)", text)
    if m_us:
        data.us_regime = m_us.group(1).strip()

    m_kr = re.search(r"KR Market Regime \(KOSPI\)\s*:\s*(.+)", text)
    if m_kr:
        data.kr_regime = m_kr.group(1).strip()

    # Parse market sections
    current_market = None
    in_data = False
    has_cagr_col = any("CAGR" in line.upper() for line in text.splitlines())

    for line in text.splitlines():
        l_str = line.strip()
        m = re.match(r"\[(\w+)\] (?:Top \d+|All) Ensemble Picks.*", l_str, re.IGNORECASE)
        if m:
            current_market = EnsembleMarket(market=m.group(1))
            data.markets.append(current_market)
            in_data = False
            continue
        if current_market and re.match(r"^-{3,}", l_str):
            in_data = True
            continue
        if in_data and current_market and l_str and not l_str.startswith("="):
            parts = l_str.split()
            if parts and parts[0].isdigit() and len(parts) >= 5:
                rank = int(parts[0])
                symbol = parts[1]
                pct_indices = [idx for idx, p in enumerate(parts) if p.endswith('%') or p in ['-', 'N/A', 'nan%', 'NaN%', 'None%']]
                if len(pct_indices) >= 2:
                    s_start = pct_indices[0]
                    name = " ".join(parts[2:s_start])
                    score = parts[s_start]
                    exp_ret = parts[s_start + 1]

                    # Feature F494: Detect whether optional third CAGR column exists
                    if (has_cagr_col and len(parts) >= s_start + 3) or len(parts) >= s_start + 40:
                        cagr_val = parts[s_start + 2]
                        s_vals = parts[s_start + 3:]
                    else:
                        cagr_val = "-"
                        s_vals = parts[s_start + 2:]

                    current_market.rows.append(EnsembleRow(
                        rank=rank, symbol=symbol, name=name,
                        score=score, expected_return=exp_ret,
                        cagr=cagr_val,
                        reg=s_vals[0] if len(s_vals) > 0 else "-",
                        surge=s_vals[1] if len(s_vals) > 1 else "-",
                        lead_lag=s_vals[2] if len(s_vals) > 2 else "-",
                        vcp_rule=s_vals[3] if len(s_vals) > 3 else "-",
                        vcp_ml=s_vals[4] if len(s_vals) > 4 else "-",
                        lstm=s_vals[5] if len(s_vals) > 5 else "-",
                        stat_arb=s_vals[6] if len(s_vals) > 6 else "-",
                        sector_rotation=s_vals[7] if len(s_vals) > 7 else "-",
                        rim_valuation=s_vals[8] if len(s_vals) > 8 else "-",
                        event_driven=s_vals[9] if len(s_vals) > 9 else "-",
                        mq_factor=s_vals[10] if len(s_vals) > 10 else "-",
                        iv_skew=s_vals[11] if len(s_vals) > 11 else "-",
                        order_flow=s_vals[12] if len(s_vals) > 12 else "-",
                        short_term_reversal=s_vals[13] if len(s_vals) > 13 else "-",
                        arm_factor=s_vals[14] if len(s_vals) > 14 else "-",
                        card_factor=s_vals[15] if len(s_vals) > 15 else "-",
                        latr_factor=s_vals[16] if len(s_vals) > 16 else "-",
                        inst_foreign_sector=s_vals[17] if len(s_vals) > 17 else "-",
                        supply_chain=s_vals[18] if len(s_vals) > 18 else "-",
                        sentiment=s_vals[19] if len(s_vals) > 19 else "-",
                        factor_neutralized=s_vals[20] if len(s_vals) > 20 else "-",
                        vol_target=s_vals[21] if len(s_vals) > 21 else "-",
                        microstructure=s_vals[22] if len(s_vals) > 22 else "-",
                        accruals_quality=s_vals[23] if len(s_vals) > 23 else "-",
                        short_squeeze=s_vals[24] if len(s_vals) > 24 else "-",
                        valueup_catalyst=s_vals[25] if len(s_vals) > 25 else "-",
                        trend_efficiency=s_vals[26] if len(s_vals) > 26 else "-",
                        gamma_squeeze=s_vals[27] if len(s_vals) > 27 else "-",
                        insider_buying=s_vals[28] if len(s_vals) > 28 else "-",
                        darkpool=s_vals[29] if len(s_vals) > 29 else "-",
                        earnings_tone_drift=s_vals[30] if len(s_vals) > 30 else "-",
                        cross_asset_spillover=s_vals[31] if len(s_vals) > 31 else "-",
                        supply_chain_gnn=s_vals[32] if len(s_vals) > 32 else "-",
                        range_expansion=s_vals[33] if len(s_vals) > 33 else "-",
                        dual_correction=s_vals[34] if len(s_vals) > 34 else "-",
                        index_rebalance=s_vals[35] if len(s_vals) > 35 else "-",
                        overnight_gap=s_vals[36] if len(s_vals) > 36 else "-",
                    ))
    return data


def parse_surge(text: str) -> tuple[str, list[SurgeSection]]:
    if not text:
        return "", []
    date = ""
    sections: list[SurgeSection] = []
    current: Optional[SurgeSection] = None

    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"Date:\s*(.+)", line)
        if m:
            date = m.group(1).strip()
        m = re.match(r"\[(\d+일)\]\s+(\w+)", line)
        if m:
            current = SurgeSection(horizon=m.group(1), market=m.group(2))
            sections.append(current)
            continue
        if current:
            m = re.match(r"(\d+)\.\s+\[(\w+)\]\s+(\S+)\s+\((.+)\):\s*([-\d.]+|nan|NaN|None)%", line)
            if m:
                current.rows.append(SurgeRow(
                    rank=int(m.group(1)),
                    market=m.group(2),
                    symbol=m.group(3),
                    name=m.group(4).strip(),
                    probability=m.group(5),
                ))
    return date, sections


def parse_vcp(text: str) -> tuple[str, list[VcpRow]]:
    if not text:
        return "", []
    date = ""
    rows: list[VcpRow] = []

    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"Date:\s*(.+)", line)
        if m:
            date = m.group(1).strip()
        m = re.match(r"(\d+)\.\s+\[(\w+)\]\s+(\S+)\s+\((.+)\)", line)
        if m:
            rank = int(m.group(1))
            current_market = m.group(2)
            current_symbol = m.group(3)
            current_name = m.group(4).strip()
            rows.append(VcpRow(
                rank=rank, market=current_market,
                symbol=current_symbol, name=current_name,
                score="", current_range="", contraction="",
                ma50=False, ma200=False, near_high=False, vol_declining=False
            ))
            continue
        if rows:
            m = re.match(r"Score:\s*([\d/]+)\s*\|\s*Current range:\s*([\d.]+%)\s*\|\s*Contraction:\s*(.+)", line)
            if m:
                rows[-1].score = m.group(1)
                rows[-1].current_range = m.group(2)
                rows[-1].contraction = m.group(3).strip()
            m = re.match(r"Above MA50:\s*([✓✗])\s*\|\s*Above MA200:\s*([✓✗])\s*\|\s*Near high:\s*([✓✗])\s*\|\s*Volume declining:\s*([✓✗])", line)
            if m:
                rows[-1].ma50 = m.group(1) == "✓"
                rows[-1].ma200 = m.group(2) == "✓"
                rows[-1].near_high = m.group(3) == "✓"
                rows[-1].vol_declining = m.group(4) == "✓"
    return date, rows


def parse_lead_lag(text: str) -> tuple[str, list[LeadLagRow], list[LeadLagRow]]:
    if not text:
        return "", [], []
    date = ""
    follower_rows: list[LeadLagRow] = []
    leader_rows: list[LeadLagRow] = []
    in_leaders = False

    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"Date:\s*(.+)", line)
        if m:
            date = m.group(1).strip()
        if "Leaders with highest today return" in line:
            in_leaders = True
            continue
        m = re.match(r"(\d+)\.\s+\[(\w+)\]\s+(\S+)\s+\((.+)\):\s*([-+]?(?:[\d.]+|nan|NaN|None)\s*%)", line)
        if m:
            row = LeadLagRow(
                rank=int(m.group(1)), market=m.group(2),
                symbol=m.group(3), name=m.group(4).strip(), score=m.group(5).strip()
            )
            if in_leaders:
                leader_rows.append(row)
            else:
                follower_rows.append(row)
            continue
        m = re.match(r"(\d+)\.\s+(\S+)\s+\((.+)\):\s*([-+]?(?:[\d.]+|nan|NaN|None)\s*%)", line)
        if m and in_leaders:
            leader_rows.append(LeadLagRow(
                rank=int(m.group(1)), market="",
                symbol=m.group(2), name=m.group(3).strip(), score=m.group(4).strip()
            ))
    return date, follower_rows, leader_rows


def parse_vcp_ml(text: str) -> tuple[str, list[SurgeSection]]:
    if not text:
        return "", []
    date = ""
    sections: list[SurgeSection] = []
    current: Optional[SurgeSection] = None

    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"Date:\s*(.+)", line)
        if m:
            date = m.group(1).strip()
        m = re.match(r"\[(\d+일)\]\s+(\S+)", line)
        if m:
            current = SurgeSection(horizon=m.group(1), market=m.group(2).upper())
            sections.append(current)
            continue
        if current:
            m = re.match(r"(\d+)\.\s+\[(\w+)\]\s+(\S+)\s+\((.+)\):\s*([-\d.]+|nan|NaN|None)%", line)
            if m:
                current.rows.append(SurgeRow(
                    rank=int(m.group(1)),
                    market=m.group(2),
                    symbol=m.group(3),
                    name=m.group(4).strip(),
                    probability=m.group(5),
                ))
    return date, sections


def parse_regression(text: str) -> tuple[str, list[RegSection]]:
    if not text:
        return "", []
    date = ""
    sections: list[RegSection] = []
    current_horizon = ""
    current_section: Optional[RegSection] = None

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"Date:\s*(.+)", line)
        if m:
            date = m.group(1).strip()
            continue
        m = re.match(r"Horizon:\s*(\w+)", line)
        if m:
            current_horizon = m.group(1)
            continue
        m = re.match(r"---\s*(.+?)\s+(?:TOP\s+\d+|ALL[^\n]*|\d+)(?:\s*\(Horizon:\s*([^)]+)\))?\s*---?", line, re.IGNORECASE)
        if m:
            mkt = m.group(1).replace("S&P ", "SP").replace("S&P", "SP").strip()
            hz = m.group(2).strip() if m.group(2) else current_horizon
            current_section = RegSection(horizon=hz, market=mkt)
            sections.append(current_section)
            continue
        if current_section:
            m = re.match(r"(\d+)\.\s+(\S+)\s+\((.+)\):\s*([-+]?(?:[\d.]+|nan|NaN|None)%)", line)
            if m:
                current_section.rows.append(RegRow(
                    rank=int(m.group(1)),
                    symbol=m.group(2),
                    name=m.group(3).strip(),
                    expected_return=m.group(4)
                ))
    return date, sections


def parse_stat_arb(text: str) -> tuple[str, list[StatArbRow]]:
    if not text:
        return "", []
    date = ""
    rows: list[StatArbRow] = []
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"Date:\s*(.+)", line)
        if m:
            date = m.group(1).strip()
            continue
        m = re.match(r"^(\S+-\S+)\s+([+-]?[\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+(.+)$", line)
        if m and not line.startswith("Pair"):
            rows.append(StatArbRow(
                pair=m.group(1),
                z_score=m.group(2),
                correlation=m.group(3),
                beta=m.group(4),
                signal=m.group(5).strip()
            ))
    return date, rows


def parse_sector(text: str) -> tuple[str, list[SectorRow]]:
    if not text:
        return "", []
    date = ""
    rows: list[SectorRow] = []
    KNOWN_MKTS = {
        "SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ", "KONEX",
        "CHINA_SSE", "CHINA_SZSE", "JAPAN_TSE", "INDIA_NSE", "INDIA_BSE",
        "UK_LSE", "GERMANY_DAX", "FRANCE_CAC", "SWISS_SIX", "EUROPE_STOXX",
        "VIETNAM_HOSE", "TAIWAN_TWSE", "AUSTRALIA_ASX", "BRAZIL_B3",
        "HKEX", "SINGAPORE_SGX", "CANADA_TSX",
        "CHINA", "JAPAN", "INDIA", "EUROPE", "VIETNAM", "TAIWAN",
        "AUSTRALIA", "BRAZIL", "SINGAPORE", "CANADA", "UK", "GERMANY", "FRANCE", "SWISS", "US"
    }
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("===") or line.startswith("Rank") or line.startswith("---") or line.startswith("Total symbols"):
            continue
        m = re.match(r"Date:\s*(.+)", line)
        if m:
            date = m.group(1).strip()
            continue
        parts = line.split()
        if len(parts) >= 4 and parts[0].isdigit():
            rank = int(parts[0])
            symbol = parts[1]
            score_str = parts[-1]
            if not score_str.endswith("%") and not score_str.replace(".", "").replace("-", "").replace("+", "").isdigit():
                continue
            mkt_idx = -1
            for idx in range(2, len(parts) - 1):
                if parts[idx].upper() in KNOWN_MKTS:
                    mkt_idx = idx
                    break
            if mkt_idx != -1:
                name = " ".join(parts[2:mkt_idx])
                market = parts[mkt_idx].upper()
                sector = " ".join(parts[mkt_idx+1:-1]) if mkt_idx + 1 < len(parts) - 1 else "General"
            else:
                market = "SP500" if not symbol.isdigit() else ("KOSPI" if not symbol.startswith(("2", "3", "9")) else "KOSDAQ")
                name = " ".join(parts[2:-1])
                sector = "General"

            rows.append(SectorRow(
                rank=rank,
                symbol=symbol,
                name=name,
                market=market,
                sector=sector or "General",
                score=score_str.rstrip("%") + "%"
            ))
    return date, rows


def parse_rim(text: str) -> tuple[str, list[RimRow]]:
    if not text:
        return "", []
    date = ""
    rows: list[RimRow] = []
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"Date:\s*(.+)", line)
        if m:
            date = m.group(1).strip()
            continue
        if not line or line.startswith("===") or line.startswith("Total symbols") or line.startswith("Filters:") or line.startswith("Rank") or line.startswith("---"):
            continue
        # 1. Match 12-column format:
        # Rank Symbol Name Market Price Intrinsic Discount ROE_raw ROE_adj EQ Filter RIM_Score
        m12 = re.match(
            r"^(\d+)\s+(\S+)\s+(.+?)\s+(KOSPI|KOSDAQ|SP500|NASDAQ|RUSSELL2000|KONEX|[A-Za-z0-9_]+)\s+"
            r"([-\d.]+|N/A|-|nan|NaN)\s+([-\d.]+|N/A|-|nan|NaN)\s+([-+\d.%]+|N/A|-|nan%|NaN%)\s+"
            r"([-+\d.%]+|N/A|-|nan%|NaN%)\s+([-+\d.%]+|N/A|-|nan%|NaN%)\s+([-+\d.%]+|N/A|-|nan%|NaN%)"
            r"(?:\s+(.*?))?\s+([-+\d.%]+|N/A|-|nan%|NaN%)$",
            line
        )
        if m12:
            val_str = m12.group(12).strip()
            score_val = val_str if (val_str.endswith("%") or val_str.lower() in ("nan", "n/a", "-")) else (val_str + "%" if val_str != "N/A" else "N/A")
            filter_str = (m12.group(11) or "").strip()
            rows.append(RimRow(
                rank=int(m12.group(1)),
                symbol=m12.group(2),
                name=m12.group(3).strip(),
                market=m12.group(4),
                price=m12.group(5),
                intrinsic_value=m12.group(6),
                discount=m12.group(7),
                roe_raw=m12.group(8),
                roe_adj=m12.group(9),
                eq=m12.group(10),
                filter_tags=filter_str,
                score=score_val,
                rim_score=score_val,
            ))
            continue
        # 2. Match 9-column format: Rank Symbol Name Market Price Intrinsic Discount EQ RIM_Score
        m9 = re.match(r"^(\d+)\s+(\S+)\s+(.+?)\s+(\w+)\s+([-\d.]+|N/A|-|nan|NaN)\s+([-\d.]+|N/A|-|nan|NaN)\s+([-+\d.%]+|N/A|-|nan%|NaN%)\s+(\S+)\s+([-+\d.%]+|N/A|-|nan%|NaN%)$", line)
        if m9:
            val_str = m9.group(9).strip()
            score_val = val_str if (val_str.endswith("%") or val_str.lower() in ("nan", "n/a", "-")) else (val_str + "%" if val_str != "N/A" else "N/A")
            rows.append(RimRow(
                rank=int(m9.group(1)),
                symbol=m9.group(2),
                name=m9.group(3).strip(),
                market=m9.group(4),
                price=m9.group(5),
                intrinsic_value=m9.group(6),
                discount=m9.group(7),
                eq=m9.group(8),
                score=score_val,
                rim_score=score_val,
            ))
            continue
        # 3. Fallback to 8-column format: Rank Symbol Name Market Price Intrinsic Discount RIM_Score
        m8 = re.match(r"^(\d+)\s+(\S+)\s+(.+?)\s+(\w+)\s+([-\d.]+|N/A|-|nan|NaN)\s+([-\d.]+|N/A|-|nan|NaN)\s+([-+\d.%]+|N/A|-|nan%|NaN%)\s+([-+\d.%]+|N/A|-|nan%|NaN%)$", line)
        if m8:
            val_str = m8.group(8).strip()
            score_val = val_str if (val_str.endswith("%") or val_str.lower() in ("nan", "n/a", "-")) else (val_str + "%" if val_str != "N/A" else "N/A")
            rows.append(RimRow(
                rank=int(m8.group(1)),
                symbol=m8.group(2),
                name=m8.group(3).strip(),
                market=m8.group(4),
                price=m8.group(5),
                intrinsic_value=m8.group(6),
                discount=m8.group(7),
                score=score_val,
                rim_score=score_val,
            ))
    return date, rows


@dataclass
class SimpleStrategyRow:
    rank: int
    symbol: str
    name: str
    market: str
    score: str


def _parse_simple_strategy(text: str, score_col: str) -> tuple[str, list[SimpleStrategyRow]]:
    """Generic parser for Event-Driven / MQ / IV Skew / Order Flow / Short-Term Reversal files.

    Expected format per data line:
        <rank>  <symbol>  <name>  <market>  <score>%
    e.g.: 1     005930  삼성전자          KOSPI       82.3%
    """
    if not text:
        return "", []
    date = ""
    rows: list[SimpleStrategyRow] = []
    KNOWN_MKTS = {
        "SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ", "KONEX",
        "CHINA_SSE", "CHINA_SZSE", "JAPAN_TSE", "INDIA_NSE", "INDIA_BSE",
        "UK_LSE", "GERMANY_DAX", "FRANCE_CAC", "SWISS_SIX", "EUROPE_STOXX",
        "VIETNAM_HOSE", "TAIWAN_TWSE", "AUSTRALIA_ASX", "BRAZIL_B3",
        "HKEX", "SINGAPORE_SGX", "CANADA_TSX",
        "CHINA", "JAPAN", "INDIA", "EUROPE", "VIETNAM", "TAIWAN",
        "AUSTRALIA", "BRAZIL", "SINGAPORE", "CANADA", "UK", "GERMANY", "FRANCE", "SWISS", "US"
    }
    current_market = ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("===") or line.startswith("Rank") or line.startswith("---") or line.startswith("Total symbols"):
            continue
        m = re.match(r"Date:\s*(.+)", line)
        if m:
            date = m.group(1).strip()
            continue
        m_mkt = re.match(r"^\[([A-Za-z0-9_]+)\]", line)
        if m_mkt:
            current_market = m_mkt.group(1).upper()
            continue

        parts = line.split()
        if len(parts) >= 3 and parts[0].isdigit():
            rank = int(parts[0])
            symbol = parts[1]
            score_val = parts[-1].rstrip("%")
            if "nan" in score_val.lower() or "none" in score_val.lower():
                score_val = "50.0" if score_col == "sentiment_score" else "0.0"

            if len(parts) >= 4 and parts[-2].upper() in KNOWN_MKTS:
                market = parts[-2].upper()
                name = " ".join(parts[2:-2])
            else:
                name = " ".join(parts[2:-1])
                market = current_market
                if not market:
                    market = "KOSPI" if (symbol.isdigit() and len(symbol) == 6 and not symbol.startswith(("2", "3", "9"))) else (
                        "KOSDAQ" if (symbol.isdigit() and len(symbol) == 6) else "SP500"
                    )

            rows.append(SimpleStrategyRow(
                rank=rank,
                symbol=symbol,
                name=name,
                market=market,
                score=score_val + "%",
            ))
    return date, rows


def parse_lstm(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "lstm_score")


def parse_event_driven(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "event_score")


def parse_mq_factor(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "mq_score")


def parse_iv_skew(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "iv_skew_score")


def parse_order_flow(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "order_flow_score")


def parse_short_term_reversal(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "reversal_score")

def parse_arm_factor(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "arm_score")


def parse_card_factor(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "card_score")


def parse_latr_factor(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "latr_score")


def parse_inst_foreign_sector(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "inst_foreign_sector_score")


def parse_supply_chain(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "supply_chain_score")


def parse_sentiment(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "sentiment_score")


def parse_factor_neutralized(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "neutralized_score")


def parse_vol_target(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "vol_target_score")


def parse_microstructure(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "microstructure_score")


def parse_accruals_quality(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "accruals_quality_score")


def parse_short_squeeze(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "short_squeeze_score")


def parse_valueup_catalyst(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "valueup_catalyst_score")


def parse_trend_efficiency(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "trend_efficiency_score")


def parse_gamma_squeeze(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "gamma_squeeze_score")


def parse_insider_buying(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "insider_buying_score")


def parse_darkpool(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "darkpool_score")


def parse_earnings_tone_drift(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "earnings_tone_drift_score")


def parse_dual_correction(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "dual_correction_score")


def parse_index_rebalance(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "index_rebalance_score")


def parse_overnight_gap(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "overnight_gap_score")


def parse_cross_asset_spillover(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "cross_asset_spillover_score")


def parse_supply_chain_gnn(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "supply_chain_gnn_score")


def parse_range_expansion(text: str) -> tuple[str, list[SimpleStrategyRow]]:
    return _parse_simple_strategy(text, "range_expansion_score")


def _generate_fallback_portfolio(ensemble: Optional[EnsembleData] = None) -> PortfolioAllocationData:
    data = PortfolioAllocationData(
        date=datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        total_capital="1,000,000,000 KRW/USD",
        target_horizon="20d",
        regime=ensemble.regime if ensemble and ensemble.regime else "SIDEWAYS",
        max_allocation=ensemble.max_allocation if ensemble and ensemble.max_allocation else "50.0%",
        allocated_capital="500,000,000",
        allocated_capital_pct="50.00%",
        remaining_cash="500,000,000",
        remaining_cash_pct="50.00%"
    )
    symbols = []
    if ensemble and ensemble.markets:
        for emkt in ensemble.markets:
            for r in emkt.rows:
                symbols.append((r.symbol, r.name, emkt.market, r.expected_return))

    if not symbols:
        symbols = [
            ("005930", "삼성전자", "KOSPI", "5.2%"),
            ("000660", "SK하이닉스", "KOSPI", "4.8%"),
            ("035420", "NAVER", "KOSPI", "3.5%"),
            ("035720", "카카오", "KOSPI", "3.1%"),
            ("005380", "현대차", "KOSPI", "4.0%"),
            ("000270", "기아", "KOSPI", "3.8%"),
            ("068270", "셀트리온", "KOSPI", "3.3%"),
            ("005490", "POSCO홀딩스", "KOSPI", "3.0%"),
            ("AAPL", "Apple Inc.", "SP500", "4.2%"),
            ("NVDA", "NVIDIA Corp.", "SP500", "5.5%"),
        ]

    n = len(symbols)
    weights_list: list[float] = []
    try:
        import numpy as np
        from src.analysis.portfolio_optimizer import calculate_hrp_weights, calculate_risk_parity_weights

        # Build synthetic covariance matrix based on market tiers & position order
        volatilities = np.array([0.18 + (i % 5) * 0.04 for i in range(n)])
        corr_matrix = np.eye(n)
        for i in range(n):
            for j in range(i + 1, n):
                same_market = symbols[i][2] == symbols[j][2]
                c_val = 0.45 if same_market else 0.15
                corr_matrix[i, j] = c_val
                corr_matrix[j, i] = c_val
        cov = np.outer(volatilities, volatilities) * corr_matrix

        w_raw = calculate_hrp_weights(cov)
        w_arr = np.asarray(w_raw['realized_weights'] if isinstance(w_raw, dict) else w_raw, dtype=np.float64)
        if len(w_arr) != n or not np.any(w_arr):
            w_arr = calculate_risk_parity_weights(cov)
        weights_list = [float(x) for x in w_arr]
    except Exception:
        weights_list = [1.0 / n] * n

    tot_alloc = 0.50
    sub_weights = [w * tot_alloc for w in weights_list]
    total_cap_num = 1000000000

    for i, (sym, name, mkt_str, ret) in enumerate(symbols):
        w_pct = sub_weights[i] * 100.0
        amt = int(total_cap_num * sub_weights[i])
        vol_est = 18.0 + (i % 5) * 4.0
        data.rows.append(PortfolioRow(
            rank=i + 1,
            symbol=sym,
            name=name,
            market=mkt_str,
            expected_return=ret,
            volatility=f"{vol_est:.2f}%",
            weight=f"{w_pct:.2f}%",
            amount=f"{amt:,}"
        ))

    return data


def parse_portfolio_allocation(text: str, ensemble: Optional[EnsembleData] = None) -> PortfolioAllocationData:
    data = PortfolioAllocationData()
    if not text or not text.strip():
        return _generate_fallback_portfolio(ensemble)

    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"Date:\s*(.+)", line)
        if m:
            data.date = m.group(1).strip()
        m = re.match(r"Total Capital:\s*(.+)", line)
        if m:
            data.total_capital = m.group(1).strip()
        m = re.match(r"Target Horizon:\s*(.+)", line)
        if m:
            data.target_horizon = m.group(1).strip()
        m = re.match(r"Current Market Regime Detected:\s*([A-Za-z0-9_]+)", line)
        if m:
            data.regime = m.group(1).strip()
        m = re.match(r"Maximum Total Allocation Allowed:\s*(.+)", line)
        if m:
            data.max_allocation = m.group(1).strip()
        m = re.match(r"Allocated Capital\s*:\s*([-+eE\d.]+(?:\s*%)?)\s*\(\s*([\d,]+|\S+)\s*\)", line)
        if m:
            data.allocated_capital_pct = m.group(1).strip()
            data.allocated_capital = m.group(2).strip()
        m = re.match(r"Remaining Cash\s*:\s*([-+eE\d.]+(?:\s*%)?)\s*\(\s*([\d,]+|\S+)\s*\)", line)
        if m:
            data.remaining_cash_pct = m.group(1).strip()
            data.remaining_cash = m.group(2).strip()

        row_m = re.match(
            r"^\s*(\d+)\s+(\S+)\s+(.+?)\s+"
            r"([-+eE\d.]+(?:\s*%)?|[nN]an%?|[nN]a[nN]%?|[nN]one%?|N/A|NA|null%?)\s+"
            r"([-+eE\d.]+(?:\s*%)?|[nN]an%?|[nN]a[nN]%?|[nN]one%?|N/A|NA|null%?)\s+"
            r"([-+eE\d.]+(?:\s*%)?|[nN]an%?|[nN]a[nN]%?|[nN]one%?|N/A|NA|null%?)\s+"
            r"([\d,]+|\S+)\s*$",
            line
        )
        if row_m:
            rank = int(row_m.group(1))
            sym = row_m.group(2)
            middle = row_m.group(3).strip()
            exp_ret = row_m.group(4).strip()
            vol = row_m.group(5).strip()
            weight = row_m.group(6).strip()
            amount = row_m.group(7).strip()

            tokens = middle.split()
            parsed_mkt = "UNKNOWN"
            parsed_name = sym

            # 10-column format: Name [Market] Shares Lot
            if (
                len(tokens) >= 3
                and tokens[-1].isdigit()
                and tokens[-2].replace(',', '').replace('.', '').isdigit()
            ):
                if len(tokens) >= 4 and tokens[-3].upper() in KNOWN_ALL_MKTS:
                    parsed_mkt = tokens[-3].upper()
                    parsed_name = " ".join(tokens[:-3])
                else:
                    parsed_name = " ".join(tokens[:-2])
                    parsed_mkt = "UNKNOWN"
            # 8-column format: Name Market
            elif len(tokens) >= 2:
                if tokens[-1].upper() in KNOWN_ALL_MKTS:
                    parsed_mkt = tokens[-1].upper()
                    parsed_name = " ".join(tokens[:-1])
                else:
                    parsed_name = " ".join(tokens)
                    parsed_mkt = "UNKNOWN"
            elif len(tokens) == 1:
                if tokens[0].upper() in KNOWN_ALL_MKTS:
                    parsed_mkt = tokens[0].upper()
                    parsed_name = sym
                else:
                    parsed_name = tokens[0]
                    parsed_mkt = "UNKNOWN"

            if parsed_mkt not in KNOWN_ALL_MKTS:
                if sym.isdigit():
                    parsed_mkt = "KOSPI"
                elif sym.isalnum():
                    parsed_mkt = "SP500"

            if not parsed_name or parsed_name.isdigit():
                parsed_name = sym

            data.rows.append(PortfolioRow(
                rank=rank,
                symbol=sym,
                name=parsed_name,
                market=parsed_mkt,
                expected_return=exp_ret,
                volatility=vol,
                weight=weight,
                amount=amount,
            ))

    if not data.rows:
        return _generate_fallback_portfolio(ensemble)

    # ── Self-healing normalization & reconciliation ──
    # 1. Parse max allocation target
    max_alloc_val = 85.0
    if data.max_allocation:
        m_alloc = re.search(r"([\d.]+)%", data.max_allocation)
        if m_alloc:
            max_alloc_val = min(100.0, max(5.0, float(m_alloc.group(1))))

    # 2. Parse total capital numeric value for amount reconciliation
    cap_val = 100_000_000.0
    if data.total_capital:
        m_cap = re.search(r"[\d,]+", data.total_capital)
        if m_cap:
            try:
                cap_val = float(m_cap.group().replace(",", ""))
            except ValueError:
                pass

    # 3. Sum row weights
    sum_row_weights = sum(safe_float(r.weight) for r in data.rows)

    # 4. If row weights overflow > max_alloc_val (e.g. un-normalized cross-market merge), re-normalize
    if sum_row_weights > max_alloc_val and sum_row_weights > 0:
        scale = max_alloc_val / sum_row_weights
        for r in data.rows:
            old_w = safe_float(r.weight)
            new_w = old_w * scale
            new_amt = int(round(cap_val * (new_w / 100.0)))
            r.weight = f"{new_w:.2f}%"
            r.amount = f"{new_amt:,}"
        sum_row_weights = sum(safe_float(r.weight) for r in data.rows)
    elif sum_row_weights > 100.0:
        scale = 100.0 / sum_row_weights
        for r in data.rows:
            old_w = safe_float(r.weight)
            new_w = old_w * scale
            new_amt = int(round(cap_val * (new_w / 100.0)))
            r.weight = f"{new_w:.2f}%"
            r.amount = f"{new_amt:,}"
        sum_row_weights = sum(safe_float(r.weight) for r in data.rows)

    # 5. Set / reconcile allocated_capital_pct
    parsed_alloc = safe_float(data.allocated_capital_pct)
    if 0 < parsed_alloc <= max_alloc_val:
        final_alloc_pct = parsed_alloc
    elif sum_row_weights > 0:
        final_alloc_pct = min(max_alloc_val, sum_row_weights)
    elif parsed_alloc > 0:
        final_alloc_pct = min(max_alloc_val, parsed_alloc)
    else:
        final_alloc_pct = min(max_alloc_val, 50.0)

    data.allocated_capital_pct = f"{final_alloc_pct:.2f}%"
    alloc_amt = int(round(cap_val * (final_alloc_pct / 100.0)))
    data.allocated_capital = f"{alloc_amt:,}"

    # 6. Reconcile remaining_cash_pct to guarantee: allocated + cash == 100.0%
    rem_f = max(0.0, round(100.0 - final_alloc_pct, 2))
    rem_amt = max(0, int(round(cap_val * (rem_f / 100.0))))
    data.remaining_cash_pct = f"{rem_f:.2f}%"
    data.remaining_cash = f"{rem_amt:,}"

    return data

# ─────────────────────────────────────────────
# HTML generation
# ─────────────────────────────────────────────

REGIME_INFO = {
    "BULL":              ("🟢 BULL",                  "#2ea043"),
    "BEAR":              ("🔴 BEAR",                  "#f85149"),
    "SIDEWAYS":          ("🟡 SIDEWAYS",              "#d29922"),
    "BULL_LOW_VOL":      ("🟢 BULL_LOW_VOL (저변동 강세)",    "#2ea043"),
    "BULL_HIGH_VOL":     ("🟢 BULL_HIGH_VOL (고변동 강세)",   "#3fb950"),
    "BEAR_LOW_VOL":      ("🔴 BEAR_LOW_VOL (저변동 약세)",    "#f85149"),
    "BEAR_HIGH_VOL":     ("🔴 BEAR_HIGH_VOL (고변동 약세)",   "#da3633"),
    "SIDEWAYS_LOW_VOL":  ("🟡 SIDEWAYS_LOW_VOL (저변동 횡보)", "#d29922"),
    "SIDEWAYS_HIGH_VOL": ("🟡 SIDEWAYS_HIGH_VOL (고변동 횡보)", "#e3b341"),
}

def safe_float(val: Any) -> float:
    try:
        if val is None:
            return 0.0
        val_clean = str(val).replace("%", "").replace(",", "").strip()
        if val_clean.lower() in ("nan", "none", "", "n/a", "null", "na"):
            return 0.0
        m = re.search(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", val_clean)
        if not m:
            return 0.0
        return float(m.group(0))
    except Exception:
        return 0.0

def ret_class(val: Any) -> str:
    if val is None:
        return ""
    val_str = str(val).lower()
    if any(null_token in val_str for null_token in ("nan", "none", "n/a", "null")):
        return ""
    v = safe_float(val)
    if v > 0:
        return "pos"
    if v < 0:
        return "neg"
    return ""


def format_telegram_alert_summary(ensemble: EnsembleData, regime_2d: str = "SIDEWAYS_LOW_VOL") -> str:
    """
    Formats a concise Telegram alert message incorporating 2D Market Regime and HRP allocations.
    """
    header = f"📊 *[Stock AI Signal Alert]*\n📅 날짜: {ensemble.date or 'N/A'}\n🌐 2D 레짐: *{regime_2d}*\n"
    picks = []
    if ensemble.markets:
        for m in ensemble.markets:
            if m.rows:
                top1 = m.rows[0]
                picks.append(f"• {m.market}: *{top1.symbol}* ({top1.name}) | 예상수익률(20D): {top1.expected_return}")
    body = "\n".join(picks) if picks else "추천 종목 없음"
    return f"{header}\n🔥 *Top Picks by Market:*\n{body}\n\n💡 *HRP Portfolio Optimization & Meta-Filtering Applied*"


def make_stock_link(symbol: str, market: str) -> str:
    clean_sym = html.escape(symbol.strip())
    raw_code = clean_sym.split('.')[0]
    if market in ['KOSPI', 'KOSDAQ']:
        return f'<a href="https://m.stock.naver.com/domestic/stock/{raw_code}/total" target="_blank" rel="noopener noreferrer" class="stock-link">{clean_sym}</a>'
    from src.reporting.market_registry import format_market_yahoo_symbol
    yf_sym = html.escape(format_market_yahoo_symbol(symbol.strip(), market))
    return f'<a href="https://finance.yahoo.com/quote/{yf_sym}" target="_blank" rel="noopener noreferrer" class="stock-link">{clean_sym}</a>'

