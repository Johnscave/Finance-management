
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from django.conf import settings
from django.utils import timezone

from apps.accounts.currencies import (
    ExchangeRateError,
    convert_amount,
    fetch_exchange_rates,
    precision_for,
    symbol_for,
)
from apps.finance.ml.evaluation import calculate_mape
from apps.finance.models import Kind, Transaction

TARGET_ERROR_PCT = 4.5
MAPE_TARGET_PERCENT = Decimal(str(TARGET_ERROR_PCT))
MIN_TRAIN_MONTHS = 3
LOW_HISTORY_MONTHS = 6
DEFAULT_HORIZON_MONTHS = 3
MAX_HORIZON_MONTHS = 3


def _month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _month_index(year: int, month: int, base_year: int, base_month: int) -> int:
    return (year - base_year) * 12 + (month - base_month)


def _add_months(year: int, month: int, offset: int) -> tuple[int, int]:
    total = (year * 12 + (month - 1)) + offset
    return total // 12, (total % 12) + 1


def _parse_month_key(key: str) -> tuple[int, int]:
    y, m = key.split("-")
    return int(y), int(m)


def _q(val: Decimal | float, currency: str) -> Decimal:
    step = precision_for(currency)
    return Decimal(str(val)).quantize(step, rounding=ROUND_HALF_UP)


def _fit_ols(xs: list[int], ys: list[float]) -> tuple[float, float] | None:
    n = len(xs)
    if n < 2:
        return None
    x_mean = sum(xs) / n
    y_mean = sum(ys) / n
    denom = sum((x - x_mean) ** 2 for x in xs)
    if denom == 0:
        return None
    b1 = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys)) / denom
    b0 = y_mean - b1 * x_mean
    return b0, b1


def _predict_ols(b0: float, b1: float, x: int, *, clamp_non_negative: bool = True) -> float:
    val = b0 + b1 * x
    return max(0.0, val) if clamp_non_negative else val


def _trend_label(slope: float | None, mean_abs: float) -> str:
    if slope is None:
        return "insufficient_data"
    threshold = max(0.01, mean_abs * 0.01)
    if slope > threshold:
        return "increasing"
    if slope < -threshold:
        return "decreasing"
    return "stable"


def _compute_mape_with_stats(actuals: list[float], predicted: list[float]) -> tuple[Decimal | None, int, int]:
   
    excluded_zeros = 0
    valid_pairs: list[tuple[float, float]] = []
    for a, p in zip(actuals, predicted):
        if a == 0:
            excluded_zeros += 1
        elif math.isfinite(a) and math.isfinite(p):
            valid_pairs.append((a, p))

    if not valid_pairs:
        return None, 0, excluded_zeros

    if all(a > 0 for a, _ in valid_pairs):
        raw_mape = calculate_mape([a for a, _ in valid_pairs], [p for _, p in valid_pairs])
        if raw_mape is None:
            return None, 0, excluded_zeros
        return Decimal(str(raw_mape)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), len(valid_pairs), excluded_zeros

    error_sum = sum(abs(a - p) / abs(a) for a, p in valid_pairs)
    mape = Decimal(str((error_sum / len(valid_pairs)) * 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return mape, len(valid_pairs), excluded_zeros


def _compute_mae(actuals: list[float], predicted: list[float], currency: str) -> Decimal | None:
    pairs = [(a, p) for a, p in zip(actuals, predicted) if math.isfinite(a) and math.isfinite(p)]
    if not pairs:
        return None
    mae = sum(abs(a - p) for a, p in pairs) / len(pairs)
    return _q(mae, currency)


def _accuracy_status(mape: Decimal | None) -> tuple[str, str]:
    if mape is None:
        return "unavailable", "Accuracy unavailable"
    if mape <= MAPE_TARGET_PERCENT:
        return "meets_target", "Meets target (≤ 4.5%)"
    return "warning", "Above target (> 4.5%)"


def _snapshot_path(user_id: int, fp_id: int) -> Path:
    d = Path(settings.ML_MODEL_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d / f"forecast_history_u{int(user_id)}_p{int(fp_id)}.json"


def _load_snapshots(user_id: int, fp_id: int) -> dict[str, Any]:
    path = _snapshot_path(user_id, fp_id)
    if not path.exists():
        return {"entries": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("entries"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"entries": []}


def _save_snapshots(user_id: int, fp_id: int, data: dict[str, Any]) -> None:
    try:
        _snapshot_path(user_id, fp_id).write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


@dataclass
class MonthlyPoint:
    month: str
    value: Decimal


@dataclass
class ForecastErrorRow:
    month: str
    actual: Decimal
    forecasted: Decimal
    absolute_error: Decimal
    percentage_error: Decimal | None
    baseline_forecast: Decimal | None = None
    source: str = "rolling_backtest"  


@dataclass
class CategoryForecast:
    category: str                  
    label: str
    available: bool
    message: str = ""
    intercept: Decimal | None = None
    slope: Decimal | None = None
    trend: str = "insufficient_data"
    history: list[MonthlyPoint] = field(default_factory=list)
    predictions: list[MonthlyPoint] = field(default_factory=list)
    mape: Decimal | None = None
    mae: Decimal | None = None
    baseline_mape: Decimal | None = None
    better_than_baseline: bool | None = None
    accuracy_status: str = "unavailable"    
    accuracy_label: str = "Accuracy unavailable"
    evaluated_count: int = 0
    excluded_zero_count: int = 0
    error_rows: list[ForecastErrorRow] = field(default_factory=list)
    top_error_months: list[ForecastErrorRow] = field(default_factory=list)
    snapshot_error_rows: list[ForecastErrorRow] = field(default_factory=list)
    snapshot_mape: Decimal | None = None


@dataclass
class ForecastReport:
    currency: str
    as_of: date
    horizon_months: int
    conversion_error: bool
    currency_message: str
    excluded_incomplete_month: str | None
    last_evaluation_date: date
    mape_target: Decimal
    complete_historical_months: int
    low_history_warning: bool
    primary_mape: Decimal | None
    primary_mae: Decimal | None
    primary_accuracy_status: str
    primary_category_label: str
    expense: CategoryForecast
    income: CategoryForecast
    savings: CategoryForecast
    has_warning: bool
    warnings: list[str] = field(default_factory=list)
    chart_payload: dict[str, Any] = field(default_factory=dict)


def _aggregate_monthly_transactions(
    user,
    finance_profile,
    as_of: date,
) -> tuple[dict[str, Decimal], dict[str, Decimal], str, bool, str, str | None]:
   
    target = (finance_profile.currency or "INR").upper()
    rows = list(
        Transaction.objects.filter(
            user=user,
            finance_profile=finance_profile,
            kind__in=[Kind.EXPENSE, Kind.INCOME],
            date__lte=as_of,
        ).values_list("date", "kind", "amount", "currency")
    )

    if not rows:
        return {}, {}, target, False, "", None

    current_month_key = _month_key(as_of)
    currencies = {(cur or "INR").upper() for _, _, _, cur in rows}
    rates = None
    display_currency = target
    conversion_error = False
    currency_message = ""

    if any(c != target for c in currencies):
        try:
            rates = fetch_exchange_rates()
        except ExchangeRateError:
            conversion_error = True
            if len(currencies) == 1:
                display_currency = next(iter(currencies))
                currency_message = (
                    f"Live exchange rates are unavailable; forecasting uses original {display_currency} values "
                    "to avoid mixing or mislabelling currencies."
                )
            else:
                return (
                    {},
                    {},
                    target,
                    True,
                    "Live exchange rates are unavailable and historical transactions use multiple currencies; "
                    "forecasting is paused to avoid mixing currencies.",
                    None,
                )

    expense_months: dict[str, Decimal] = {}
    income_months: dict[str, Decimal] = {}
    excluded_incomplete: str | None = None

    for tx_date, kind, amount, cur in rows:
        if not isinstance(tx_date, date) or amount is None:
            continue
        try:
            amt = Decimal(amount)
        except (InvalidOperation, ValueError, TypeError):
            continue
        if not amt.is_finite() or amt <= 0:
            continue
        mkey = _month_key(tx_date)
        if mkey >= current_month_key:
            excluded_incomplete = current_month_key
            continue
        src = (cur or "INR").upper()
        norm = amt if src == display_currency else convert_amount(
            amt, src, display_currency, rates=rates, quantize=False
        )
        bucket = expense_months if kind == Kind.EXPENSE else income_months
        bucket[mkey] = bucket.get(mkey, Decimal("0")) + norm

    all_keys = sorted(set(expense_months.keys()) | set(income_months.keys()))
    if all_keys:
        start_y, start_m = _parse_month_key(all_keys[0])
        end_y, end_m = _parse_month_key(all_keys[-1])
        total_months = _month_index(end_y, end_m, start_y, start_m) + 1
        shared_keys = [
            f"{y:04d}-{m:02d}"
            for y, m in (_add_months(start_y, start_m, offset) for offset in range(total_months))
        ]
        expense_months = {k: expense_months.get(k, Decimal("0")) for k in shared_keys}
        income_months = {k: income_months.get(k, Decimal("0")) for k in shared_keys}

    return expense_months, income_months, display_currency, conversion_error, currency_message, excluded_incomplete


def _evaluate_and_forecast_series(
    category: str,
    label: str,
    month_map: dict[str, Decimal],
    currency: str,
    horizon_months: int,
    forecast_start_month: tuple[int, int],
    *,
    clamp_non_negative: bool = True,
) -> CategoryForecast:
    if not month_map:
        return CategoryForecast(
            category=category,
            label=label,
            available=False,
            message=f"No completed historical {label.lower()} months available yet.",
        )

    ordered_keys = sorted(month_map.keys())
    history = [MonthlyPoint(k, _q(month_map[k], currency)) for k in ordered_keys]

    if len(ordered_keys) < MIN_TRAIN_MONTHS:
        return CategoryForecast(
            category=category,
            label=label,
            available=False,
            history=history,
            message=(
                f"Need at least {MIN_TRAIN_MONTHS} completed calendar months of {label.lower()} data "
                f"(currently {len(ordered_keys)})."
            ),
        )

    base_y, base_m = _parse_month_key(ordered_keys[0])
    xs = [_month_index(*_parse_month_key(k), base_y, base_m) for k in ordered_keys]
    ys = [float(month_map[k]) for k in ordered_keys]

    fit = _fit_ols(xs, ys)
    if fit is None:
        return CategoryForecast(
            category=category,
            label=label,
            available=False,
            history=history,
            message=f"Insufficient variation in time index to fit Linear Regression for {label.lower()}.",
        )
    b0, b1 = fit

    mean_abs = sum(abs(v) for v in ys) / len(ys)
    trend = _trend_label(b1, mean_abs)

    predictions: list[MonthlyPoint] = []
    for step in range(horizon_months):
        fy, fm = _add_months(forecast_start_month[0], forecast_start_month[1], step)
        fx = _month_index(fy, fm, base_y, base_m)
        pred_val = _predict_ols(b0, b1, fx, clamp_non_negative=clamp_non_negative)
        predictions.append(MonthlyPoint(f"{fy:04d}-{fm:02d}", _q(pred_val, currency)))

    error_rows: list[ForecastErrorRow] = []
    val_actuals: list[float] = []
    val_preds: list[float] = []
    val_base_preds: list[float] = []
    for i in range(MIN_TRAIN_MONTHS, len(ordered_keys)):
        t_fit = _fit_ols(xs[:i], ys[:i])
        if t_fit is None:
            continue
        p_val = _predict_ols(t_fit[0], t_fit[1], xs[i], clamp_non_negative=clamp_non_negative)
        base_val = ys[i - 1]  # naive previous-month baseline
        actual_val = ys[i]
        abs_err = abs(actual_val - p_val)
        pct_err = (
            Decimal(str((abs_err / abs(actual_val)) * 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if actual_val != 0
            else None
        )
        error_rows.append(
            ForecastErrorRow(
                month=ordered_keys[i],
                actual=_q(actual_val, currency),
                forecasted=_q(p_val, currency),
                absolute_error=_q(abs_err, currency),
                percentage_error=pct_err,
                baseline_forecast=_q(base_val, currency),
                source="rolling_backtest",
            )
        )
        val_actuals.append(actual_val)
        val_preds.append(p_val)
        val_base_preds.append(base_val)

    mape, eval_count, excluded_zeros = _compute_mape_with_stats(val_actuals, val_preds)
    mae = _compute_mae(val_actuals, val_preds, currency)
    baseline_mape, _b_eval, _b_zero = _compute_mape_with_stats(val_actuals, val_base_preds)
    status, status_label = _accuracy_status(mape)
    better = (mape < baseline_mape) if (mape is not None and baseline_mape is not None) else None

    top_errors = sorted(
        (r for r in error_rows if r.percentage_error is not None),
        key=lambda r: r.percentage_error,
        reverse=True,
    )[:3]

    msg = ""
    if mape is None:
        msg = "Insufficient data to calculate accuracy."

    return CategoryForecast(
        category=category,
        label=label,
        available=True,
        message=msg,
        intercept=Decimal(str(b0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        slope=Decimal(str(b1)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        trend=trend,
        history=history,
        predictions=predictions,
        mape=mape,
        mae=mae,
        baseline_mape=baseline_mape,
        better_than_baseline=better,
        accuracy_status=status,
        accuracy_label=status_label,
        evaluated_count=eval_count,
        excluded_zero_count=excluded_zeros,
        error_rows=error_rows,
        top_error_months=top_errors,
    )


def _build_savings_forecast(
    expense_fc: CategoryForecast,
    income_fc: CategoryForecast,
    expense_months: dict[str, Decimal],
    income_months: dict[str, Decimal],
    currency: str,
) -> CategoryForecast:
    common_keys = sorted(set(expense_months.keys()) & set(income_months.keys()))
    history = [
        MonthlyPoint(k, _q(income_months[k] - expense_months[k], currency))
        for k in common_keys
    ]

    if not (expense_fc.available and income_fc.available):
        return CategoryForecast(
            category="savings",
            label="Savings (Income − Expenses)",
            available=False,
            history=history,
            message="Projected savings requires sufficient completed history for both income and expenses.",
        )

    inc_pred = {p.month: p.value for p in income_fc.predictions}
    exp_pred = {p.month: p.value for p in expense_fc.predictions}
    predictions = [
        MonthlyPoint(m, _q(inc_pred[m] - exp_pred[m], currency))
        for m in sorted(set(inc_pred.keys()) & set(exp_pred.keys()))
    ]

    exp_errs = {r.month: r for r in expense_fc.error_rows}
    inc_errs = {r.month: r for r in income_fc.error_rows}
    val_months = sorted(set(exp_errs.keys()) & set(inc_errs.keys()))

    error_rows: list[ForecastErrorRow] = []
    actuals: list[float] = []
    preds: list[float] = []
    baselines: list[float] = []
    for m in val_months:
        a = float(income_months[m] - expense_months[m])
        p = float(inc_errs[m].forecasted - exp_errs[m].forecasted)
        b = (
            float(inc_errs[m].baseline_forecast - exp_errs[m].baseline_forecast)
            if (inc_errs[m].baseline_forecast is not None and exp_errs[m].baseline_forecast is not None)
            else None
        )
        abs_err = abs(a - p)
        pct_err = (
            Decimal(str((abs_err / abs(a)) * 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if a != 0
            else None
        )
        error_rows.append(
            ForecastErrorRow(
                month=m,
                actual=_q(a, currency),
                forecasted=_q(p, currency),
                absolute_error=_q(abs_err, currency),
                percentage_error=pct_err,
                baseline_forecast=_q(b, currency) if b is not None else None,
                source="rolling_backtest",
            )
        )
        actuals.append(a)
        preds.append(p)
        if b is not None:
            baselines.append(b)

    mape, eval_count, excluded_zeros = _compute_mape_with_stats(actuals, preds)
    mae = _compute_mae(actuals, preds, currency)
    baseline_mape, _be, _bz = _compute_mape_with_stats(actuals, baselines) if len(baselines) == len(actuals) else (None, 0, 0)
    status, status_label = _accuracy_status(mape)
    better = (mape < baseline_mape) if (mape is not None and baseline_mape is not None) else None

    trend = "insufficient_data"
    if len(predictions) >= 2:
        delta = float(predictions[-1].value - predictions[0].value)
        mean_abs = sum(abs(float(p.value)) for p in predictions) / len(predictions)
        trend = _trend_label(delta, mean_abs)
    elif history and predictions:
        delta = float(predictions[0].value - history[-1].value)
        trend = _trend_label(delta, abs(float(history[-1].value)))

    top_errors = sorted(
        (r for r in error_rows if r.percentage_error is not None),
        key=lambda r: r.percentage_error,
        reverse=True,
    )[:3]

    msg = ""
    if mape is None:
        msg = "Insufficient data to calculate accuracy."

    return CategoryForecast(
        category="savings",
        label="Savings (Income − Expenses)",
        available=True,
        message=msg,
        trend=trend,
        history=history,
        predictions=predictions,
        mape=mape,
        mae=mae,
        baseline_mape=baseline_mape,
        better_than_baseline=better,
        accuracy_status=status,
        accuracy_label=status_label,
        evaluated_count=eval_count,
        excluded_zero_count=excluded_zeros,
        error_rows=error_rows,
        top_error_months=top_errors,
    )


def _update_and_evaluate_snapshots(
    user_id: int,
    fp_id: int,
    as_of: date,
    currency: str,
    actual_maps: dict[str, dict[str, Decimal]],
    forecasts: dict[str, CategoryForecast],
) -> None:
  
    store = _load_snapshots(user_id, fp_id)
    entries: list[dict[str, Any]] = store.get("entries", [])
    existing_keys = {(e.get("issued_month"), e.get("target_month"), e.get("category")) for e in entries}
    issued_month = _month_key(as_of)
    changed = False

    for cat, fc in forecasts.items():
        if not fc.available:
            continue
        for p in fc.predictions:
            key = (issued_month, p.month, cat)
            if key in existing_keys:
                continue
            entries.append({
                "issued_on": as_of.isoformat(),
                "issued_month": issued_month,
                "target_month": p.month,
                "category": cat,
                "forecasted": str(p.value),
                "currency": currency,
            })
            existing_keys.add(key)
            changed = True

    if changed:
        store["entries"] = entries[-360:]  
        _save_snapshots(user_id, fp_id, store)

    for cat, fc in forecasts.items():
        actuals_for_cat = actual_maps.get(cat, {})
        snap_rows: list[ForecastErrorRow] = []
        s_act: list[float] = []
        s_pred: list[float] = []
        for e in entries:
            if e.get("category") != cat or e.get("currency") != currency:
                continue
            tm = e.get("target_month")
            if tm not in actuals_for_cat:
                continue
            if (e.get("issued_month") or "") >= tm:
                continue  
            actual_val = float(actuals_for_cat[tm])
            pred_val = float(Decimal(str(e["forecasted"])))
            abs_err = abs(actual_val - pred_val)
            pct_err = (
                Decimal(str((abs_err / abs(actual_val)) * 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if actual_val != 0
                else None
            )
            snap_rows.append(
                ForecastErrorRow(
                    month=tm,
                    actual=_q(actual_val, currency),
                    forecasted=_q(pred_val, currency),
                    absolute_error=_q(abs_err, currency),
                    percentage_error=pct_err,
                    source="historical_snapshot",
                )
            )
            s_act.append(actual_val)
            s_pred.append(pred_val)
        if snap_rows:
            fc.snapshot_error_rows = sorted(snap_rows, key=lambda r: r.month)
            fc.snapshot_mape, _, _ = _compute_mape_with_stats(s_act, s_pred)


def build_forecast_report(
    user,
    finance_profile,
    *,
    as_of: date | None = None,
    horizon_months: int = DEFAULT_HORIZON_MONTHS,
    persist_snapshots: bool = True,
) -> ForecastReport:
    as_of = as_of or timezone.localdate()
    horizon = max(1, min(int(horizon_months or DEFAULT_HORIZON_MONTHS), MAX_HORIZON_MONTHS))

    (
        expense_months,
        income_months,
        display_currency,
        conversion_error,
        currency_message,
        excluded_incomplete,
    ) = _aggregate_monthly_transactions(user, finance_profile, as_of)

    forecast_start = (as_of.year, as_of.month)
    expense_fc = _evaluate_and_forecast_series(
        "expense", "Expenses", expense_months, display_currency, horizon, forecast_start, clamp_non_negative=True
    )
    income_fc = _evaluate_and_forecast_series(
        "income", "Income", income_months, display_currency, horizon, forecast_start, clamp_non_negative=True
    )
    savings_fc = _build_savings_forecast(expense_fc, income_fc, expense_months, income_months, display_currency)

    savings_months = {
        k: income_months[k] - expense_months[k]
        for k in set(expense_months.keys()) & set(income_months.keys())
    }
    if persist_snapshots and not conversion_error:
        _update_and_evaluate_snapshots(
            user.pk,
            finance_profile.pk,
            as_of,
            display_currency,
            {"expense": expense_months, "income": income_months, "savings": savings_months},
            {"expense": expense_fc, "income": income_fc, "savings": savings_fc},
        )

    complete_historical_months = len(set(expense_months.keys()) | set(income_months.keys()))
    low_history_warning = complete_historical_months < LOW_HISTORY_MONTHS

    if expense_fc.mape is not None:
        primary_fc = expense_fc
    elif income_fc.mape is not None:
        primary_fc = income_fc
    else:
        primary_fc = expense_fc

    warnings: list[str] = []
    if currency_message:
        warnings.append(currency_message)
    for fc in (expense_fc, income_fc, savings_fc):
        if fc.accuracy_status == "warning" and fc.mape is not None:
            warnings.append(
                f"{fc.label} forecast MAPE is {fc.mape}%, exceeding the {MAPE_TARGET_PERCENT}% target."
            )

    def _series_payload(fc: CategoryForecast) -> dict[str, Any]:
        return {
            "label": fc.label,
            "history": [{"month": p.month, "value": float(p.value)} for p in fc.history],
            "predictions": [{"month": p.month, "value": float(p.value)} for p in fc.predictions],
        }

    chart_payload = {
        "currency": display_currency,
        "currency_symbol": symbol_for(display_currency),
        "expense": _series_payload(expense_fc),
        "income": _series_payload(income_fc),
        "savings": _series_payload(savings_fc),
    }

    return ForecastReport(
        currency=display_currency,
        as_of=as_of,
        horizon_months=horizon,
        conversion_error=conversion_error,
        currency_message=currency_message,
        excluded_incomplete_month=excluded_incomplete,
        last_evaluation_date=as_of,
        mape_target=MAPE_TARGET_PERCENT,
        complete_historical_months=complete_historical_months,
        low_history_warning=low_history_warning,
        primary_mape=primary_fc.mape,
        primary_mae=primary_fc.mae,
        primary_accuracy_status=primary_fc.accuracy_status,
        primary_category_label=primary_fc.label,
        expense=expense_fc,
        income=income_fc,
        savings=savings_fc,
        has_warning=bool(warnings) or low_history_warning,
        warnings=warnings,
        chart_payload=chart_payload,
    )
