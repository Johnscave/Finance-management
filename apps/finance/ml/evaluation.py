import math

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

from . import MIN_WEEKS_REGRESSION
from .fallback import rule_flags
from .features import build_features

TARGET_MAPE_PERCENT = 4.5


def evaluate_anomaly_bundle(df: pd.DataFrame, bundle: dict) -> dict:
    
    pred = bundle["model"].predict(build_features(df, bundle["stats"]))
    model_ids = set(df.loc[pred == -1, "id"])
    rule_ids = set(rule_flags(df)["id"]) if len(df) else set()
    union = model_ids | rule_ids
    return {"n": int(len(df)), "flagged_fraction": round(len(model_ids) / max(len(df), 1), 3),
            "rule_agreement": round(len(model_ids & rule_ids) / len(union), 3) if union else None}


def backtest_weekly(weekly: np.ndarray, holdout: int = 2) -> float | None:
    if len(weekly) < holdout + 6:
        return None
    train, test = weekly[:-holdout], weekly[-holdout:]
    t = np.arange(len(train)).reshape(-1, 1)
    pred = LinearRegression().fit(t, train).predict(np.arange(len(train), len(train) + holdout).reshape(-1, 1))
    return float(np.mean(np.abs(np.clip(pred, 0, None) - test)))

def calculate_mape(actual: list[float], predicted: list[float]) -> float | None:
    pairs = [
        (float(a), float(p))
        for a, p in zip(actual, predicted)
        if math.isfinite(float(a)) and math.isfinite(float(p)) and float(a) > 0
    ]
    if not pairs:
        return None
    error_sum = sum(abs(a - p) / a for a, p in pairs)
    return round((error_sum / len(pairs)) * 100, 2)


def _calculate_mae(actual: list[float], predicted: list[float]) -> float | None:
    pairs = [
        (float(a), float(p))
        for a, p in zip(actual, predicted)
        if math.isfinite(float(a)) and math.isfinite(float(p))
    ]
    if not pairs:
        return None
    return round(float(np.mean([abs(a - p) for a, p in pairs])), 2)


def _score_series(actual: list[float], predicted: list[float]) -> dict:
    mape = calculate_mape(actual, predicted)
    mae = _calculate_mae(actual, predicted)
    accuracy = round(max(0.0, 100.0 - mape), 2) if mape is not None else None
    valid_mape = sum(
        1 for a, p in zip(actual, predicted)
        if math.isfinite(float(a)) and math.isfinite(float(p)) and float(a) > 0
    )
    excluded_zeros = sum(
        1 for a, p in zip(actual, predicted)
        if math.isfinite(float(a)) and math.isfinite(float(p)) and float(a) == 0
    )
    return {
        "mape": mape,
        "mae": mae,
        "accuracy": accuracy,
        "n_valid_mape": valid_mape,
        "excluded_zero_count": excluded_zeros,
    }


def evaluate_weekly_forecast(
    weekly: np.ndarray,
    *,
    horizon_weeks: int = 4,
    min_train_weeks: int = MIN_WEEKS_REGRESSION,
    ma_window: int = 4,
    week_labels: list[str] | None = None,
) -> dict:

    horizon_weeks = max(1, int(horizon_weeks))
    min_train_weeks = max(2, int(min_train_weeks))
    ma_window = max(1, int(ma_window))
    horizon_label = f"{horizon_weeks}-week multi-step total"

    base = {
        "algorithm": "Linear Regression",
        "method": "linear_regression",
        "validation_method": "walk_forward",
        "frequency": "weekly",
        "horizon_weeks": horizon_weeks,
        "horizon_label": horizon_label,
        "target_mape": TARGET_MAPE_PERCENT,
        "status": "insufficient_data",
        "message": "",
        "mape": None,
        "mae": None,
        "accuracy": None,
        "n_observations": 0,
        "n_valid_mape": 0,
        "excluded_zero_count": 0,
        "evaluation_period": None,
        "actuals": [],
        "predictions": [],
        "origins": [],
        "benchmarks": {
            "linear_regression": {"label": "Linear Regression", "mape": None, "mae": None, "accuracy": None, "predictions": []},
            "moving_average": {"label": f"Moving Average ({ma_window}-week)", "mape": None, "mae": None, "accuracy": None, "predictions": []},
            "expanding_average": {"label": "Expanding Average", "mape": None, "mae": None, "accuracy": None, "predictions": []},
        },
    }

    arr = np.asarray(weekly, dtype=float).reshape(-1)
    if arr.size == 0 or not np.all(np.isfinite(arr)) or np.any(arr < 0):
        base["message"] = "Invalid or empty weekly expense data for evaluation."
        return base

    min_required = min_train_weeks + horizon_weeks
    if arr.size < min_required:
        base["message"] = (
            f"Walk-forward evaluation requires at least {min_required} complete weeks "
            f"({min_train_weeks} training + {horizon_weeks}-week horizon; currently {arr.size})."
        )
        return base

    actuals: list[float] = []
    lr_preds: list[float] = []
    ma_preds: list[float] = []
    exp_preds: list[float] = []
    origins: list[str] = []

    for train_end in range(min_train_weeks, arr.size - horizon_weeks + 1):
        train = arr[:train_end]
        actual_window = arr[train_end:train_end + horizon_weeks]
        actual_total = round(float(actual_window.sum()), 2)

        t_train = np.arange(train.size).reshape(-1, 1)
        t_future = np.arange(train.size, train.size + horizon_weeks).reshape(-1, 1)
        lr_future = np.clip(LinearRegression().fit(t_train, train).predict(t_future), 0.0, None)
        lr_total = round(float(lr_future.sum()), 2)

        ma_total = round(float(np.mean(train[-ma_window:]) * horizon_weeks), 2)
        exp_mean = float(pd.Series(train).expanding().mean().iloc[-1])
        exp_total = round(exp_mean * horizon_weeks, 2)

        actuals.append(actual_total)
        lr_preds.append(lr_total)
        ma_preds.append(ma_total)
        exp_preds.append(exp_total)
        if week_labels and len(week_labels) == arr.size:
            origins.append(f"{week_labels[train_end]}..{week_labels[train_end + horizon_weeks - 1]}")
        else:
            origins.append(f"w{train_end + 1}..w{train_end + horizon_weeks}")

    lr_score = _score_series(actuals, lr_preds)
    ma_score = _score_series(actuals, ma_preds)
    exp_score = _score_series(actuals, exp_preds)

    period = None
    if week_labels and len(week_labels) == arr.size:
        period = f"{week_labels[min_train_weeks]} to {week_labels[arr.size - 1]}"

    base.update({
        "status": "available" if lr_score["mape"] is not None else "no_nonzero_actuals",
        "message": (
            "" if lr_score["mape"] is not None
            else "All validation windows have zero actual expenses; MAPE is unavailable."
        ),
        "mape": lr_score["mape"],
        "mae": lr_score["mae"],
        "accuracy": lr_score["accuracy"],
        "n_observations": len(actuals),
        "n_valid_mape": lr_score["n_valid_mape"],
        "excluded_zero_count": lr_score["excluded_zero_count"],
        "evaluation_period": period,
        "actuals": actuals,
        "predictions": lr_preds,
        "origins": origins,
        "benchmarks": {
            "linear_regression": {
                "label": "Linear Regression",
                "mape": lr_score["mape"],
                "mae": lr_score["mae"],
                "accuracy": lr_score["accuracy"],
                "predictions": lr_preds,
            },
            "moving_average": {
                "label": f"Moving Average ({ma_window}-week)",
                "mape": ma_score["mape"],
                "mae": ma_score["mae"],
                "accuracy": ma_score["accuracy"],
                "predictions": ma_preds,
            },
            "expanding_average": {
                "label": "Expanding Average",
                "mape": exp_score["mape"],
                "mae": exp_score["mae"],
                "accuracy": exp_score["accuracy"],
                "predictions": exp_preds,
            },
        },
    })
    return base
