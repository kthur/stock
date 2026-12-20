"""
trading_system/src/ai/score_normalizer.py
Cross-Sectional Score Normalization Engine for 31 Multi-Factor Strategies.
Eliminates scale, mean, and variance disparities across heterogeneous strategy signals
while strictly preserving NaNs for missing factors.
"""

from collections import defaultdict
import logging
from typing import List, Optional, Union
import numpy as np
import pandas as pd
from scipy.special import erf
from scipy.stats import rankdata
try:
    from scipy.stats import t as student_t_dist
except ImportError:
    student_t_dist = None

logger = logging.getLogger(__name__)


def _student_t4_cdf(z: np.ndarray) -> np.ndarray:
    """
    Exact closed-form CDF for Student-t distribution with nu = 4.0:
      F_4(z) = 0.5 + z * (z^2 + 6) / (2 * (z^2 + 4)^(3/2))
    Matches scipy.stats.t.cdf(z, df=4.0) to machine precision (< 1e-14)
    without SciPy per-column dispatch overhead.
    """
    z_arr = np.asarray(z, dtype=np.float64)
    z_sq = z_arr * z_arr
    return 0.5 + (z_arr * (z_sq + 6.0)) / (2.0 * np.power(z_sq + 4.0, 1.5))


class CrossSectionalScoreNormalizer:
    """
    Normalizes multi-factor strategy scores across stock cross-sections
    to eliminate scale and variance disparities while strictly preserving NaNs.
    """

    REGION_MAP = {
        'KOSPI': 'KR',
        'KOSDAQ': 'KR',
        'KRX': 'KR',
        'SP500': 'US',
        'NASDAQ': 'US',
        'RUSSELL2000': 'US',
        'US': 'US',
    }

    def __init__(self, method: str = 'winsorized_zscore', min_symbols_per_market: int = 10):
        """
        Parameters
        ----------
        method : str
            'winsorized_zscore' / 'zscore' : Gaussian CDF mapping Phi(Z) in [0.005, 0.995] (Preserves fat-tail dispersion, default)
            'percentile_rank' / 'rank_percentile' : Uniform ranking in [0.005, 0.995]
            'student_t' / 'student_t_zscore' / 'student_t_4' / 'student_t_nu4' : Student-t (nu=4.0) tail-preserving CDF mapping (Phase 102)
        min_symbols_per_market : int
            Minimum symbol count to perform per-market partitioning before falling back to regional/global.
        """
        self.method = method
        self.min_symbols_per_market = min_symbols_per_market

    def normalize_cross_section(
        self,
        df: pd.DataFrame,
        score_cols: List[str],
        method: Optional[str] = None,
        group_col: Optional[str] = 'market',
        sector_col: Optional[str] = None,
    ) -> pd.DataFrame:
        """Alias for normalize_scores matching interface contract."""
        return self.normalize_scores(df=df, strategy_cols=score_cols, market_col=group_col, method=method, sector_col=sector_col)

    def normalize(
        self,
        data: Union[pd.DataFrame, pd.Series],
        score_cols: Optional[List[str]] = None,
        method: Optional[str] = None,
        group_col: Optional[str] = 'market',
        sector_col: Optional[str] = None,
    ) -> Union[pd.DataFrame, pd.Series]:
        """
        Versatile normalization interface supporting both DataFrame and Series inputs.
        - If data is a Series, normalizes the 1D series and returns a normalized Series.
        - If data is a DataFrame and score_cols is None, defaults to all numeric columns.
        """
        if isinstance(data, pd.Series):
            df = data.to_frame(name="__score__")
            norm_df = self.normalize_scores(df, ["__score__"], market_col=None, method=method, sector_col=None)
            res = norm_df["__score__"]
            res.name = data.name
            return res

        if score_cols is None:
            score_cols = [c for c in data.select_dtypes(include=['number']).columns if c not in (group_col, sector_col)]
        return self.normalize_scores(df=data, strategy_cols=score_cols, market_col=group_col, method=method, sector_col=sector_col)


    def normalize_scores(
        self,
        df: pd.DataFrame,
        strategy_cols: List[str],
        market_col: Optional[str] = 'market',
        method: Optional[str] = None,
        sector_col: Optional[str] = None,
    ) -> pd.DataFrame:
        """
        Applies cross-sectional normalization to specified strategy score columns.
        NaN values are preserved strictly as NaN.
        Supports sector neutralization if sector_col is provided.
        """
        eff_method = method or self.method
        if df.empty:
            return df.copy()

        valid_cols = [c for c in strategy_cols if c in df.columns]
        if not valid_cols:
            return df.copy()

        # Extract single contiguous (N, K) float64 matrix without per-group pandas .loc indexing
        x_cols = []
        for col in valid_cols:
            col_s = df[col]
            if pd.api.types.is_numeric_dtype(col_s):
                arr = col_s.to_numpy(dtype=np.float64, copy=False)
            else:
                arr = pd.to_numeric(col_s, errors='coerce').to_numpy(dtype=np.float64, copy=False)
            x_cols.append(arr)
        X_work = np.column_stack(x_cols).astype(np.float64, copy=False)
        X_out = np.full(X_work.shape, np.nan, dtype=np.float64)

        has_market = market_col is not None and market_col in df.columns and df[market_col].notna().any()
        has_sector = sector_col is not None and sector_col in df.columns and df[sector_col].notna().any()
        min_n = self.min_symbols_per_market

        if has_market and has_sector:
            mkt_vals = df[market_col].fillna('UNKNOWN').astype(str).tolist()
            sec_vals = df[sector_col].fillna('UNKNOWN').astype(str).tolist()
            sec_groups: dict = defaultdict(list)
            for pos, (m_v, s_v) in enumerate(zip(mkt_vals, sec_vals)):
                sec_groups[f"{m_v}__{s_v}"].append(pos)

            small_positions: List[int] = []
            for idxs in sec_groups.values():
                if len(idxs) >= min_n:
                    pos_arr = np.asarray(idxs, dtype=np.intp)
                    X_out[pos_arr] = self._normalize_numpy(X_work[pos_arr], eff_method)
                else:
                    small_positions.extend(idxs)

            if small_positions:
                mkt_groups: dict = defaultdict(list)
                for pos in small_positions:
                    mkt_groups[mkt_vals[pos]].append(pos)
                still_small: List[int] = []
                for idxs in mkt_groups.values():
                    if len(idxs) >= min_n:
                        pos_arr = np.asarray(idxs, dtype=np.intp)
                        X_out[pos_arr] = self._normalize_numpy(X_work[pos_arr], eff_method)
                    else:
                        still_small.extend(idxs)

                if still_small:
                    reg_groups: dict = defaultdict(list)
                    region_map = self.REGION_MAP
                    for pos in still_small:
                        reg_groups[region_map.get(mkt_vals[pos].upper(), 'GLOBAL')].append(pos)
                    for idxs in reg_groups.values():
                        pos_arr = np.asarray(idxs, dtype=np.intp)
                        X_out[pos_arr] = self._normalize_numpy(X_work[pos_arr], eff_method)
        elif has_market:
            mkt_vals = df[market_col].fillna('UNKNOWN').astype(str).tolist()
            mkt_groups = defaultdict(list)
            for pos, m_v in enumerate(mkt_vals):
                mkt_groups[m_v].append(pos)

            small_positions = []
            for idxs in mkt_groups.values():
                if len(idxs) >= min_n:
                    pos_arr = np.asarray(idxs, dtype=np.intp)
                    X_out[pos_arr] = self._normalize_numpy(X_work[pos_arr], eff_method)
                else:
                    small_positions.extend(idxs)

            if small_positions:
                reg_groups = defaultdict(list)
                region_map = self.REGION_MAP
                for pos in small_positions:
                    reg_groups[region_map.get(mkt_vals[pos].upper(), 'GLOBAL')].append(pos)
                for idxs in reg_groups.values():
                    pos_arr = np.asarray(idxs, dtype=np.intp)
                    X_out[pos_arr] = self._normalize_numpy(X_work[pos_arr], eff_method)
        elif has_sector:
            sec_vals = df[sector_col].fillna('UNKNOWN').astype(str).tolist()
            sec_groups = defaultdict(list)
            for pos, s_v in enumerate(sec_vals):
                sec_groups[s_v].append(pos)

            small_positions = []
            for idxs in sec_groups.values():
                if len(idxs) >= min_n:
                    pos_arr = np.asarray(idxs, dtype=np.intp)
                    X_out[pos_arr] = self._normalize_numpy(X_work[pos_arr], eff_method)
                else:
                    small_positions.extend(idxs)

            if small_positions:
                pos_arr = np.asarray(small_positions, dtype=np.intp)
                X_out[pos_arr] = self._normalize_numpy(X_work[pos_arr], eff_method)
        else:
            X_out = self._normalize_numpy(X_work, eff_method)

        norm_df = pd.DataFrame(X_out, index=df.index, columns=valid_cols)
        if len(valid_cols) == len(df.columns) and list(df.columns) == valid_cols:
            return norm_df
        valid_set = set(valid_cols)
        other_cols = [c for c in df.columns if c not in valid_set]
        if not other_cols:
            return norm_df.reindex(columns=df.columns)
        out_df = pd.concat([df[other_cols], norm_df], axis=1)
        if list(out_df.columns) != list(df.columns):
            out_df = out_df.reindex(columns=df.columns)
        return out_df

    @staticmethod
    def _fast_winsorize_mad_2d(X: np.ndarray) -> tuple:
        """Single-sort 2D linear winsorization (0.5%, 99.5%) and MAD estimation across axis=0."""
        n = X.shape[0]
        S = np.sort(X, axis=0)
        k_lo = 0.005 * (n - 1)
        f_lo = int(k_lo)
        c_lo = min(f_lo + 1, n - 1)
        q005 = S[f_lo] + (k_lo - f_lo) * (S[c_lo] - S[f_lo])

        k_hi = 0.995 * (n - 1)
        f_hi = int(k_hi)
        c_hi = min(f_hi + 1, n - 1)
        q995 = S[f_hi] + (k_hi - f_hi) * (S[c_hi] - S[f_hi])

        W = np.clip(X, q005, q995)
        WS = np.clip(S, q005, q995)
        m = n >> 1
        med = 0.5 * (WS[m - 1] + WS[m]) if (n & 1) == 0 else WS[m]
        abs_s = np.sort(np.abs(WS - med), axis=0)
        mad = 0.5 * (abs_s[m - 1] + abs_s[m]) if (n & 1) == 0 else abs_s[m]
        return W, med, mad

    @staticmethod
    def _fast_winsorize_mad_1d(vals: np.ndarray) -> tuple:
        """Single-sort 1D linear winsorization (0.5%, 99.5%) and MAD estimation."""
        n = len(vals)
        S = np.sort(vals)
        k_lo = 0.005 * (n - 1)
        f_lo = int(k_lo)
        c_lo = min(f_lo + 1, n - 1)
        q005 = S[f_lo] + (k_lo - f_lo) * (S[c_lo] - S[f_lo])

        k_hi = 0.995 * (n - 1)
        f_hi = int(k_hi)
        c_hi = min(f_hi + 1, n - 1)
        q995 = S[f_hi] + (k_hi - f_hi) * (S[c_hi] - S[f_hi])

        W = np.clip(vals, q005, q995)
        WS = np.clip(S, q005, q995)
        m = n >> 1
        med = float(0.5 * (WS[m - 1] + WS[m]) if (n & 1) == 0 else WS[m])
        abs_s = np.sort(np.abs(WS - med))
        mad = float(0.5 * (abs_s[m - 1] + abs_s[m]) if (n & 1) == 0 else abs_s[m])
        return W, med, mad

    @staticmethod
    def _z_to_cdf_clean(z: np.ndarray, is_t4: bool) -> np.ndarray:
        """Compute Student-t(4) or Gaussian CDF with clipped bounds and NaN fallback."""
        cdf_raw = (
            _student_t4_cdf(np.clip(z, -12.0, 12.0))
            if is_t4
            else 0.5 * (1.0 + erf(np.clip(z, -8.0, 8.0) / np.sqrt(2.0)))
        )
        return np.nan_to_num(cdf_raw, nan=0.50, posinf=0.995, neginf=0.005)

    def _normalize_numpy(self, X_in: np.ndarray, method: str) -> np.ndarray:
        n_rows, n_cols = X_in.shape
        out_arr = np.full((n_rows, n_cols), np.nan, dtype=np.float64)
        if n_rows == 0 or n_cols == 0:
            return out_arr

        method_clean = method.lower()
        is_rank = method_clean in ('rank_percentile', 'percentile_rank', 'rank')
        is_gauss = method_clean in ('winsorized_zscore', 'zscore')
        is_t4 = method_clean in (
            'student_t', 'student_t_zscore', 'student_t_4',
            'student_t_nu4', 'student_t_cdf', 't_student',
        )

        # Fast column-partitioned NumPy vectorized path for finite non-sparse columns
        remaining_cols = range(n_cols)
        if n_rows >= 2 and (is_gauss or is_t4):
            col_finite = np.isfinite(X_in).all(axis=0)
            if np.any(col_finite):
                if n_rows >= 4:
                    col_nonneg = (X_in >= 0.0).all(axis=0)
                    zero_mask = (X_in == 0.0)
                    zero_frac = zero_mask.mean(axis=0)
                    col_sparse = (
                        col_nonneg
                        & zero_mask.any(axis=0)
                        & (~zero_mask.all(axis=0))
                        & (zero_frac > 0.20)
                    )
                else:
                    col_sparse = np.zeros(n_cols, dtype=bool)

                dense_mask = col_finite & (~col_sparse)
                if np.any(dense_mask):
                    X_d = X_in[:, dense_mask]
                    col_stds = np.std(X_d, axis=0)
                    const_cols = col_stds < 1e-6

                    W, med, mad = self._fast_winsorize_mad_2d(X_d)
                    robust_std = 1.4826 * mad
                    low_mad = robust_std < 1e-6
                    if np.any(low_mad):
                        sample_std = np.std(W, axis=0)
                        robust_std = np.where(low_mad, np.where(sample_std > 1e-6, sample_std, 1.0), robust_std)
                    denom = np.where(robust_std > 1e-6, robust_std, 1.0)
                    z = (W - med) / denom

                    cdf_clean = self._z_to_cdf_clean(z, is_t4)
                    res = np.clip(cdf_clean, 0.005, 0.995)
                    if np.any(const_cols):
                        res[:, const_cols] = 0.50
                    out_arr[:, dense_mask] = res

                    if np.all(dense_mask):
                        return out_arr
                    remaining_cols = np.where(~dense_mask)[0]

        for j in remaining_cols:
            arr_full = X_in[:, j]
            valid_mask_arr = np.isfinite(arr_full)
            n_valid = int(valid_mask_arr.sum())
            if n_valid == 0:
                continue
            if n_valid == 1:
                out_arr[valid_mask_arr, j] = 0.50
                continue

            vals = arr_full[valid_mask_arr]
            val_std = float(np.std(vals))
            if val_std < 1e-6:
                out_arr[valid_mask_arr, j] = 0.50
                continue

            if is_rank:
                ranks = rankdata(vals, method='average')
                norm_vals = np.clip((ranks - 0.5) / float(n_valid), 0.005, 0.995)

                is_exact_zero = (vals == 0.0)
                if (
                    n_valid >= 4
                    and (vals >= 0.0).all()
                    and is_exact_zero.any()
                    and not is_exact_zero.all()
                    and (is_exact_zero.sum() / float(n_valid)) > 0.20
                ):
                    nz_mask = ~is_exact_zero
                    norm_vals = np.full(n_valid, 0.50, dtype=np.float64)
                    nz_count = int(nz_mask.sum())
                    if nz_count > 1:
                        nz_vals = vals[nz_mask]
                        nz_rank = rankdata(nz_vals, method='average')
                        norm_vals[nz_mask] = np.clip(0.52 + 0.475 * ((nz_rank - 0.5) / float(nz_count)), 0.52, 0.995)
                    elif nz_count == 1:
                        norm_vals[nz_mask] = 0.75

                out_arr[valid_mask_arr, j] = norm_vals
            elif is_gauss or is_t4:
                is_exact_zero = (vals == 0.0)
                has_sparse_zero_col = (
                    n_valid >= 4
                    and (vals >= 0.0).all()
                    and is_exact_zero.any()
                    and not is_exact_zero.all()
                    and (is_exact_zero.sum() / float(n_valid)) > 0.20
                )
                if has_sparse_zero_col:
                    nz_mask = ~is_exact_zero
                    norm_vals = np.full(n_valid, 0.50, dtype=np.float64)
                    nz_count = int(nz_mask.sum())
                    if nz_count > 1:
                        nz_vals = vals[nz_mask]
                        w_vals, med, mad = self._fast_winsorize_mad_1d(nz_vals)
                        robust_std = 1.4826 * mad
                        if robust_std < 1e-6:
                            sample_std = float(np.std(w_vals))
                            robust_std = sample_std if sample_std > 1e-6 else 1.0
                        z = (w_vals - med) / (robust_std if robust_std > 1e-6 else 1.0)
                        cdf_clean = self._z_to_cdf_clean(z, is_t4)
                        norm_vals[nz_mask] = np.clip(0.52 + 0.475 * cdf_clean, 0.52, 0.995)
                    elif nz_count == 1:
                        norm_vals[nz_mask] = 0.75
                    out_arr[valid_mask_arr, j] = norm_vals
                else:
                    w_vals, med, mad = self._fast_winsorize_mad_1d(vals)
                    robust_std = 1.4826 * mad
                    if robust_std < 1e-6:
                        sample_std = float(np.std(w_vals))
                        robust_std = sample_std if sample_std > 1e-6 else 1.0
                    z = (w_vals - med) / (robust_std if robust_std > 1e-6 else 1.0)
                    cdf_clean = self._z_to_cdf_clean(z, is_t4)
                    out_arr[valid_mask_arr, j] = np.clip(cdf_clean, 0.005, 0.995)
            else:
                clean_vals = np.nan_to_num(vals, nan=0.50, posinf=1.0, neginf=0.0)
                out_arr[valid_mask_arr, j] = np.clip(clean_vals, 0.0, 1.0)

        return out_arr

    def _normalize_matrix(self, sub_df: pd.DataFrame, method: str) -> pd.DataFrame:
        n_rows, n_cols = sub_df.shape
        if n_rows == 0 or n_cols == 0:
            return pd.DataFrame(index=sub_df.index, columns=sub_df.columns, dtype=float)
        x_cols = []
        for col in sub_df.columns:
            col_s = sub_df[col]
            if pd.api.types.is_numeric_dtype(col_s):
                arr = col_s.to_numpy(dtype=np.float64, copy=False)
            else:
                arr = pd.to_numeric(col_s, errors='coerce').to_numpy(dtype=np.float64, copy=False)
            x_cols.append(arr)
        X_sub = np.column_stack(x_cols).astype(np.float64, copy=False)
        out_arr = self._normalize_numpy(X_sub, method)
        return pd.DataFrame(out_arr, index=sub_df.index, columns=sub_df.columns, dtype=float)
