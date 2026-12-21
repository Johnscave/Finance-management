
from pathlib import Path

import joblib
from django.conf import settings


def _path(user_id: int, fp_id: int) -> Path:
    d = Path(settings.ML_MODEL_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d / f"anomaly_u{int(user_id)}_p{int(fp_id)}.joblib"


def save_bundle(user_id, fp_id, bundle: dict) -> None:
    joblib.dump(bundle, _path(user_id, fp_id))


def load_bundle(user_id, fp_id):
    p = _path(user_id, fp_id)
    try:
        return joblib.load(p) if p.exists() else None
    except Exception:           
        return None


def delete_user_models(user_id) -> int:
    d = Path(settings.ML_MODEL_DIR)
    if not d.exists():
        return 0
    n = 0
    for f in d.glob(f"anomaly_u{int(user_id)}_p*.joblib"):
        f.unlink(missing_ok=True)
        n += 1
    return n
