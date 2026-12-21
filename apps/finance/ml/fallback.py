import numpy as np
import pandas as pd


def rule_flags(df: pd.DataFrame) -> pd.DataFrame:
   
    if len(df) < 5:
        return df.iloc[0:0].assign(typical=[], ratio=[])
    overall = float(df["amount"].median())
    out = []
    for _, g in df.groupby("category_id"):
        if len(g) >= 5:
            med = float(g["amount"].median())
            mad = float(np.median(np.abs(g["amount"] - med))) * 1.4826
            limit = max(med + 3 * mad, 2 * med) if mad > 0 else 3 * med
            flagged = g[g["amount"] > limit].assign(typical=med)
        else:
            flagged = g[g["amount"] > 5 * overall].assign(typical=overall)
        out.append(flagged)
    res = pd.concat(out) if out else df.iloc[0:0].assign(typical=[])
    return res.assign(ratio=res["amount"] / res["typical"]) if len(res) else res.assign(ratio=[])
