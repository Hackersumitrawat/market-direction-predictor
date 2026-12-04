"""Unit tests for the multi-market direction predictor."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from predictor import (
    build_features,
    evaluate_and_predict,
    format_results_table,
    generate_synthetic_ohlcv,
    normalize_ohlcv,
    resolve_targets,
)


def test_normalize_ohlcv_handles_multiindex() -> None:
    base = generate_synthetic_ohlcv(seed=7, n_days=160)
    multi = pd.concat({"RELIANCE.NS": base}, axis=1).swaplevel(axis=1)
    norm = normalize_ohlcv(multi)
    assert list(norm.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert len(norm) == 160


def test_build_features_causal_alignment_no_future_leak() -> None:
    df = generate_synthetic_ohlcv(seed=11, n_days=300)
    X_orig, _, _, _ = build_features(df, horizon=1)

    # Mutate only the final bar's prices sharply and verify earlier feature rows are unchanged.
    df_mut = df.copy()
    df_mut.iloc[-1, df_mut.columns.get_loc("Close")] *= 3.0
    df_mut.iloc[-1, df_mut.columns.get_loc("High")] *= 3.0
    X_mut, _, _, _ = build_features(df_mut, horizon=1)

    common_idx = X_orig.index.intersection(X_mut.index)
    # Exclude the last labeled row whose next bar was mutated only in target, not features before it.
    prior_idx = common_idx[:-1]
    pd.testing.assert_frame_equal(X_orig.loc[prior_idx], X_mut.loc[prior_idx])


def test_evaluate_and_predict_valid_outputs() -> None:
    df = generate_synthetic_ohlcv(seed=21, n_days=500, start_price=2500.0)
    res = evaluate_and_predict(
        df=df,
        market="INDIA",
        ticker="RELIANCE.NS",
        name="Reliance Industries",
        horizon=1,
        conf_threshold=0.55,
    )
    assert res.direction in {"UP", "DOWN"}
    assert res.p_up_pct + res.p_down_pct == pytest.approx(100.0, abs=1e-6)
    assert 50.0 <= res.predicted_win_pct <= 100.0
    assert 0.0 <= res.oos_win_pct <= 100.0
    assert res.oos_samples > 0
    assert np.isfinite(res.avg_strategy_ret_pct)

    table = format_results_table([res])
    assert "RELIANCE.NS" in table
    assert res.direction in table


def test_zero_volume_index_supported() -> None:
    df = generate_synthetic_ohlcv(seed=33, n_days=350)
    df["Volume"] = 0.0
    res = evaluate_and_predict(
        df=df,
        market="GLOBAL",
        ticker="^GSPC",
        name="S&P 500",
        horizon=3,
    )
    assert res.horizon_days == 3
    assert res.direction in {"UP", "DOWN"}


def test_resolve_targets_presets_and_custom() -> None:
    all_targets = resolve_targets("all", None)
    markets = {m for m, _, _ in all_targets}
    assert markets == {"INDIA", "GLOBAL", "CRYPTO"}

    custom = resolve_targets("india", ["TCS.NS", "BTC-USD"])
    assert custom == [("INDIA", "TCS.NS", "TCS.NS"), ("INDIA", "BTC-USD", "BTC-USD")]
