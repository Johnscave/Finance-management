from datetime import datetime, timezone

import pandas as pd
from sklearn.ensemble import IsolationForest

from . import MIN_SAMPLES_ANOMALY
from .features import FEATURES, build_features, fit_statistics, transactions_frame
from .persistence import save_bundle

CONTAMINATION = 0.05  


def train_anomaly_model(df: pd.DataFrame) -> dict | None:
    if len(df) < MIN_SAMPLES_ANOMALY:
        return None
    stats = fit_statistics(df)
    X = build_features(df, stats)
    model = IsolationForest(n_estimators=200, contamination=CONTAMINATION, random_state=42)
    model.fit(X)
    return {"model": model, "stats": stats, "features": FEATURES, "n_samples": int(len(df)),
            "trained_at": datetime.now(timezone.utc)}


def train_for(user, finance_profile) -> dict | None:
    bundle = train_anomaly_model(transactions_frame(user, finance_profile))
    if bundle:
        save_bundle(user.pk, finance_profile.pk, bundle)
    return bundle
