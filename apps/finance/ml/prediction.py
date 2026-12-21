from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

from . import MIN_SAMPLES_ANOMALY, MIN_WEEKS_REGRESSION
from .evaluation import backtest_weekly, evaluate_weekly_forecast
from .fallback import rule_flags
from .features import build_features, transactions_frame
from .persistence import load_bundle, save_bundle
from .training import train_anomaly_model

STALE_AFTER = timedelta(days=1)


@dataclass
class Anomaly:
    transaction_id: int
    date: date
    category: str
    amount: Decimal
    ratio: float            
    typical: float
    method: str             #isolation forest
    explanation: str
    score: float | None = None


@dataclass
class AnomalyResult:
    anomalies: list[Anomaly] = field(default_factory=list)
    method: str = "rules"
    message: str = ""
    n_transactions: int = 0
    currency: str = "INR"


def _dec(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _explain(row, typical: float, ratio: float, method: str, currency_fmt) -> str:
    if ratio >= 1.5:
        return (f"{currency_fmt(row['amount_dec'])} is {ratio:.1f}× your typical {row['category']} spend "
                f"(median {currency_fmt(_dec(typical))}).")
    return (f"This {row['category']} purchase on {row['date']:%d %b} ({currency_fmt(row['amount_dec'])}) has an unusual "
            f"mix of amount, day and category compared with your history.")


def _bundle_for(user, fp, df):
    bundle = load_bundle(user.pk, fp.pk)
    now = datetime.now(timezone.utc)
    if (bundle is None or now - bundle["trained_at"] > STALE_AFTER
            or len(df) >= bundle["n_samples"] * 1.1):
        bundle = train_anomaly_model(df)
        if bundle:
            save_bundle(user.pk, fp.pk, bundle)
    return bundle


def detect_anomalies(user, fp, since: date | None = None, limit: int = 10, currency_fmt=None) -> AnomalyResult:

    from apps.accounts.currencies import format_amount
    df = transactions_frame(user, fp)
    display_currency = df.attrs.get("currency", fp.currency)
    currency_fmt = currency_fmt or (lambda v: format_amount(v, display_currency))
    res = AnomalyResult(n_transactions=len(df), currency=display_currency)
    if df.empty:
        res.message = "No expenses yet. Add transactions so Finsight can learn your normal spending."
        return res
    since_ts = pd.Timestamp(since) if since else None

    if len(df) < MIN_SAMPLES_ANOMALY:
        res.method = "rules"
        res.message = (f"You have {len(df)} expense transactions; the ML model needs at least "
                       f"{MIN_SAMPLES_ANOMALY}. Simple rules are used until then — more history will improve accuracy.")
        flagged = rule_flags(df)
        for _, r in flagged.iterrows():
            if since_ts is None or r["date"] >= since_ts:
                res.anomalies.append(Anomaly(int(r["id"]), r["date"].date(), r["category"], r["amount_dec"],
                                             float(r["ratio"]), float(r["typical"]), "rules",
                                             _explain(r, r["typical"], r["ratio"], "rules", currency_fmt)))
    else:
        bundle = _bundle_for(user, fp, df)
        res.method = "isolation_forest"
        X = build_features(df, bundle["stats"])
        pred = bundle["model"].predict(X)
        score = bundle["model"].decision_function(X)
        med = df["category_id"].map(bundle["stats"]["medians"]).fillna(bundle["stats"]["global_median"])
        for i in np.where(pred == -1)[0]:
            r = df.iloc[i]
            if since_ts is not None and r["date"] < since_ts:
                continue
            typical = float(med.iloc[i])
            ratio = float(r["amount"]) / max(typical, 0.01)
            res.anomalies.append(Anomaly(int(r["id"]), r["date"].date(), r["category"], r["amount_dec"], ratio,
                                         typical, "isolation_forest",
                                         _explain(r, typical, ratio, "isolation_forest", currency_fmt),
                                         float(score[i])))
    res.anomalies.sort(key=lambda a: (a.score if a.score is not None else -a.ratio))
    res.anomalies = res.anomalies[:limit]
    return res


@dataclass
class Forecast:
    available: bool
    method: str = ""
    horizon_days: int = 28
    predicted_total: Decimal | None = None
    daily_average: Decimal | None = None
    mae_weekly: float | None = None
    message: str = ""
    currency: str = "INR"
    evaluation: dict | None = None


def _weekly_expense_series(user, fp, today: date) -> tuple[pd.Series, str]:
    df = transactions_frame(user, fp)
    display_currency = df.attrs.get("currency", fp.currency)
    if df.empty:
        return pd.Series(dtype=float), display_currency
    first = df["date"].min().date()
    idx = pd.date_range(first, today, freq="D")
    daily = df.groupby("date")["amount"].sum().reindex(idx, fill_value=0.0)
    weekly = daily.resample("W-SUN").sum()
    if today.weekday() != 6:                       
        weekly = weekly.iloc[:-1]
    return weekly, display_currency


def evaluate_expense_forecast(user, fp, today: date, horizon_days: int = 28) -> dict:
    weekly, display_currency = _weekly_expense_series(user, fp, today)
    n_future = max(1, horizon_days // 7)
    labels = [d.date().isoformat() for d in weekly.index] if not weekly.empty else []
    result = evaluate_weekly_forecast(
        weekly.to_numpy(dtype=float) if not weekly.empty else np.array([]),
        horizon_weeks=n_future,
        min_train_weeks=MIN_WEEKS_REGRESSION,
        week_labels=labels,
    )
    result["currency"] = display_currency
    return result


def forecast_spending(user, fp, today: date, horizon_days: int = 28) -> Forecast:
    
    df = transactions_frame(user, fp)
    display_currency = df.attrs.get("currency", fp.currency)
    if len(df) < 10:
        return Forecast(False, horizon_days=horizon_days,
                        message=f"Forecasting needs at least 10 expense transactions (you have {len(df)}).",
                        currency=display_currency)
    first = df["date"].min().date()
    span = (today - first).days + 1
    if span < 14:
        return Forecast(False, horizon_days=horizon_days,
                        message="Forecasting needs at least two weeks of history.",
                        currency=display_currency)
    idx = pd.date_range(first, today, freq="D")
    daily = df.groupby("date")["amount"].sum().reindex(idx, fill_value=0.0)
    weekly = daily.resample("W-SUN").sum()
    if today.weekday() != 6:                       # drop the incomplete current week
        weekly = weekly.iloc[:-1]
    weeks = weekly.to_numpy(dtype=float)
    if len(weeks) >= MIN_WEEKS_REGRESSION:
        t = np.arange(len(weeks)).reshape(-1, 1)
        model = LinearRegression().fit(t, weeks)
        n_future = horizon_days // 7
        future = np.clip(model.predict(np.arange(len(weeks), len(weeks) + n_future).reshape(-1, 1)), 0, None)
        total = float(future.sum())
        evaluation = evaluate_weekly_forecast(
            weeks,
            horizon_weeks=max(1, n_future),
            min_train_weeks=MIN_WEEKS_REGRESSION,
            week_labels=[d.date().isoformat() for d in weekly.index],
        )
        evaluation["currency"] = display_currency
        return Forecast(True, "linear_regression", horizon_days, _dec(total), _dec(total / horizon_days),
                        backtest_weekly(weeks), "Linear trend fitted to your weekly spending totals.",
                        currency=display_currency, evaluation=evaluation)
    window = min(span, 60)
    avg = float(daily.iloc[-window:].mean())
    return Forecast(True, "average", horizon_days, _dec(avg * horizon_days), _dec(avg), None,
                    f"Based on your average daily spend over the last {window} days "
                    f"(regression needs {MIN_WEEKS_REGRESSION} complete weeks).",
                    currency=display_currency)
