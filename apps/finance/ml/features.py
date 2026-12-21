import numpy as np
import pandas as pd

from apps.accounts.currencies import ExchangeRateError, convert_amount, fetch_exchange_rates
from apps.finance.models import Kind, Transaction

FEATURES = ["log_amount", "ratio_to_category_median", "day_of_week", "is_weekend", "day_of_month", "category_share"]
COLUMNS = ["id", "date", "amount", "amount_dec", "category_id", "category"]


def transactions_frame(user, finance_profile) -> pd.DataFrame:
    target = (finance_profile.currency or "INR").upper()
    rows = list(Transaction.objects.filter(user=user, finance_profile=finance_profile, kind=Kind.EXPENSE)
                .values("id", "date", "amount", "currency", "category_id", "category__name"))
    if not rows:
        df = pd.DataFrame(columns=COLUMNS)
        df.attrs["currency"] = target
        return df

    currencies = {(r["currency"] or "INR").upper() for r in rows}
    rates = None
    display_currency = target
    if any(c != target for c in currencies):
        try:
            rates = fetch_exchange_rates()
        except ExchangeRateError:
            if len(currencies) == 1:
                display_currency = next(iter(currencies))
            else:
                df = pd.DataFrame(columns=COLUMNS)
                df.attrs["currency"] = target
                return df

    for r in rows:
        src = (r["currency"] or "INR").upper()
        if src != display_currency:
            r["amount"] = convert_amount(r["amount"], src, display_currency, rates=rates)
        r.pop("currency", None)

    df = pd.DataFrame(rows).rename(columns={"category__name": "category"})
    df["amount_dec"] = df["amount"]                       # keep the exact Decimal for display
    df["amount"] = df["amount"].astype(float)             # model input only
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values(["date", "id"]).reset_index(drop=True)
    df.attrs["currency"] = display_currency
    return df


def fit_statistics(df: pd.DataFrame) -> dict:
    return {
        "medians": df.groupby("category_id")["amount"].median().to_dict(),
        "shares": df["category_id"].value_counts(normalize=True).to_dict(),
        "global_median": float(df["amount"].median()),
    }


def build_features(df: pd.DataFrame, stats: dict) -> pd.DataFrame:
    med = df["category_id"].map(stats["medians"]).fillna(stats["global_median"]).clip(lower=0.01)
    return pd.DataFrame({
        "log_amount": np.log1p(df["amount"]),
        "ratio_to_category_median": df["amount"] / med,
        "day_of_week": df["date"].dt.dayofweek,
        "is_weekend": (df["date"].dt.dayofweek >= 5).astype(int),
        "day_of_month": df["date"].dt.day,
        "category_share": df["category_id"].map(stats["shares"]).fillna(0.0),
    })[FEATURES]
