import os
from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

API = os.environ.get("DJANGO_API_URL", "http://localhost:8000").rstrip("/")
SERVICE_KEY = os.environ.get("STREAMLIT_SERVICE_KEY", "dev-only-streamlit-service-key")

st.set_page_config(page_title="Finsight analytics", page_icon="📊", layout="wide")
st.markdown("<style>.block-container{padding-top:1.2rem}</style>", unsafe_allow_html=True)


def exchange(code: str) -> str | None:
    try:
        r = requests.post(f"{API}/api/analytics/exchange/", json={"code": code},
                          headers={"X-Finora-Service-Key": SERVICE_KEY}, timeout=10)
        return r.json().get("access_token") if r.ok else None
    except requests.RequestException:
        return None


handoff_code = st.query_params.pop("handoff", None)
if handoff_code:
    tok = exchange(handoff_code)
    if tok:
        st.session_state["token"] = tok
if "token" not in st.session_state:
    st.error("This analytics session has expired or was not started from Finsight. "
             "Open **Charts** in Finsight again (use the “Reload analytics” button).")
    st.stop()
TOKEN = st.session_state["token"]


@st.cache_data(ttl=60, show_spinner=False)
def fetch(token: str, start: str, end: str):
    r = requests.get(f"{API}/api/analytics/data/", params={"start": start, "end": end},
                     headers={"Authorization": f"Bearer {token}"}, timeout=20)
    return (r.status_code, r.json() if r.content else {})


today = date.today()
PERIODS = {
    "Daily": (today, today),
    "Weekly": (today - timedelta(days=today.weekday()), today - timedelta(days=today.weekday()) + timedelta(days=6)),
    "Monthly": (today.replace(day=1), (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)),
    "Yearly": (date(today.year, 1, 1), date(today.year, 12, 31)),
}
c1, c2, c3 = st.columns([2, 2, 2])
choice = c1.radio("Period", [*PERIODS, "Custom"], index=2, horizontal=True)
if choice == "Custom":
    rng = c2.date_input("Custom range", value=(today - timedelta(days=89), today))
    if not isinstance(rng, tuple) or len(rng) != 2:
        st.info("Pick both a start and an end date.")
        st.stop()
    start, end = rng
else:
    start, end = PERIODS[choice]
    c2.caption(f"{start:%d %b %Y} → {end:%d %b %Y}")
span = (end - start).days + 1
auto = "Daily" if span <= 62 else "Weekly" if span <= 400 else "Monthly"
gran = c3.selectbox("Trend granularity", ["Daily", "Weekly", "Monthly"], index=["Daily", "Weekly", "Monthly"].index(auto))

status, payload = fetch(TOKEN, start.isoformat(), end.isoformat())
if status == 401:
    st.session_state.pop("token", None)
    st.error("Your analytics session expired. Reopen Charts in Finsight.")
    st.stop()
if status != 200:
    st.error("Could not load your data right now.")
    st.stop()

sym = payload["profile"]["symbol"]
cats = {c["id"]: c for c in payload["categories"]}
color_map = {c["name"]: c["color"] for c in cats.values()}   
st.title(f"Analytics · {payload['profile']['name']}")
st.caption(f"{start:%d %b %Y} → {end:%d %b %Y}")

df = pd.DataFrame(payload["transactions"])
if df.empty:
    st.info("No transactions in this period. Add some in Finsight and they will appear here.")
    st.stop()
df["date"] = pd.to_datetime(df["date"])
df["amount"] = df["amount"].astype(float)                   # plotting only; money is Decimal in Django
df["category"] = df["category_id"].map(lambda i: cats.get(i, {}).get("name", "Unknown"))
def compute_forecast_mape(df: pd.DataFrame) -> tuple[float | None, float | None]:
    """Legacy monthly expanding-average baseline helper (NOT Linear Regression)."""
    expenses = df[df["kind"] == "expense"].copy()
    if expenses.empty:
        return None, None

    monthly = expenses.set_index("date")["amount"].resample("MS").sum().sort_index()
    if len(monthly) < 3:
        return None, None

    predicted = monthly.expanding().mean().shift(1)
    valid = (monthly > 0) & predicted.notna()
    if not valid.any():
        return None, None

    actual_vals = monthly[valid]
    pred_vals = predicted[valid]
    mape = float(((actual_vals - pred_vals).abs() / actual_vals).mean() * 100)
    accuracy = max(0.0, 100.0 - mape)
    return round(mape, 1), round(accuracy, 1)

FREQ = {"Daily": "D", "Weekly": "W-MON", "Monthly": "MS"}[gran]


def series(kind: str) -> pd.Series:
    s = df[df["kind"] == kind].set_index("date")["amount"].resample(FREQ).sum()
    full = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq=FREQ)
    return s.reindex(s.index.union(full), fill_value=0.0).sort_index()


exp, inc, sav = series("expense"), series("income"), series("savings")
idx = exp.index.union(inc.index).union(sav.index)
exp, inc, sav = (x.reindex(idx, fill_value=0.0) for x in (exp, inc, sav))
net = inc - exp
fe = payload.get("forecast_evaluation") or {}
mape = fe.get("mape")
accuracy = fe.get("accuracy")
mae = fe.get("mae")

k = st.columns(6)
k[0].metric("Expenses", f"{sym}{exp.sum():,.2f}")
k[1].metric("Income", f"{sym}{inc.sum():,.2f}")
k[2].metric("Savings", f"{sym}{sav.sum():,.2f}")
k[3].metric("Profit / Loss", f"{sym}{net.sum():,.2f}")
k[4].metric("Avg daily spend", f"{sym}{exp.sum() / span:,.2f}")
if fe.get("status") == "available" and mape is not None:
    mae_note = f", MAE {sym}{mae:,.2f}" if mae is not None else ""
    k[5].metric(
        "Forecast Accuracy",
        f"{accuracy:.2f}%",
        delta=f"{mape:.2f}% MAPE",
        delta_color="inverse",
        help=(
            f"Linear Regression walk-forward evaluation ({fe.get('horizon_label', '4-week multi-step total')}, "
            f"n={fe.get('n_valid_mape', 0)}{mae_note})."
        ),
    )
else:
    k[5].metric(
        "Forecast Accuracy",
        "N/A",
        delta="Insufficient history",
        delta_color="off",
        help=fe.get("message") or "More complete weekly expense history is needed to evaluate Linear Regression.",
    )

if fe:
    with st.expander("Forecast Evaluation & Baseline Benchmark (Linear Regression)", expanded=False):
        eval_cols = st.columns(4)
        eval_cols[0].metric("Linear Regression MAPE", f"{mape:.2f}%" if mape is not None else "N/A")
        eval_cols[1].metric("Linear Regression MAE", f"{sym}{mae:,.2f}" if mae is not None else "N/A")
        eval_cols[2].metric("Validation windows", str(fe.get("n_observations", 0)))
        eval_cols[3].metric("Excluded zero windows", str(fe.get("excluded_zero_count", 0)))
        st.caption(
            f"Algorithm: **{fe.get('algorithm', 'Linear Regression')}** · "
            f"Frequency: **{fe.get('frequency', 'weekly')}** · "
            f"Horizon: **{fe.get('horizon_label', '4-week multi-step total')}** · "
            f"Validation: **{fe.get('validation_method', 'walk_forward')}** · "
            f"Status: **{fe.get('status', 'unavailable')}**"
            + (f" · Period: **{fe['evaluation_period']}**" if fe.get("evaluation_period") else "")
        )
        if fe.get("message"):
            st.info(fe["message"])
        benchmarks = fe.get("benchmarks") or {}
        if benchmarks:
            rows = [
                {
                    "Forecasting method": info.get("label", key),
                    "MAPE (%)": f"{info['mape']:.2f}%" if info.get("mape") is not None else "N/A",
                    "MAE": f"{sym}{info['mae']:,.2f}" if info.get("mae") is not None else "N/A",
                }
                for key, info in benchmarks.items()
            ]
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

LAYOUT = dict(margin=dict(l=10, r=10, t=40, b=10), hovermode="x unified", legend=dict(orientation="h"))
t1, t2, t3, t4 = st.tabs(["Trends", "Categories", "Income vs Expense vs Savings", "Spending patterns"])

with t1:
    a, b = st.columns(2)
    f = px.bar(x=exp.index, y=exp.values, labels={"x": "", "y": f"Expenses ({sym})"}, title="Expense trend",
               color_discrete_sequence=["#EF4444"])
    f.update_layout(**LAYOUT); a.plotly_chart(f, use_container_width=True)
    f = px.line(x=inc.index, y=inc.values, markers=True, labels={"x": "", "y": f"Income ({sym})"},
                title="Income trend", color_discrete_sequence=["#10B981"])
    f.update_layout(**LAYOUT); b.plotly_chart(f, use_container_width=True)
    a, b = st.columns(2)
    f = px.area(x=sav.index, y=sav.cumsum().values, labels={"x": "", "y": f"Cumulative savings ({sym})"},
                title="Savings trend (cumulative)", color_discrete_sequence=["#6366F1"])
    f.update_layout(**LAYOUT); a.plotly_chart(f, use_container_width=True)
    f = go.Figure(go.Bar(x=net.index, y=net.values, marker_color=["#10B981" if v >= 0 else "#EF4444" for v in net.values]))
    f.update_layout(title="Profit / Loss (income − expenses)", yaxis_title=sym, **LAYOUT)
    b.plotly_chart(f, use_container_width=True)

with t2:
    by_cat = (df[df["kind"] == "expense"].groupby("category")["amount"].sum().sort_values(ascending=False)
              .reset_index())
    if by_cat.empty:
        st.info("No expenses in this period.")
    else:
        a, b = st.columns(2)
        f = px.pie(by_cat, names="category", values="amount", hole=0.55, color="category",
                   color_discrete_map=color_map, title="Where your money went")
        f.update_traces(textinfo="percent"); a.plotly_chart(f, use_container_width=True)
        f = px.bar(by_cat.sort_values("amount"), x="amount", y="category", orientation="h", color="category",
                   color_discrete_map=color_map, title="Category ranking", labels={"amount": sym, "category": ""})
        f.update_layout(showlegend=False, margin=LAYOUT["margin"]); b.plotly_chart(f, use_container_width=True)
        over_time = (df[df["kind"] == "expense"].groupby([pd.Grouper(key="date", freq=FREQ), "category"])["amount"]
                     .sum().reset_index())
        f = px.bar(over_time, x="date", y="amount", color="category", color_discrete_map=color_map,
                   title="Category mix over time", labels={"amount": sym, "date": ""})
        f.update_layout(**LAYOUT); st.plotly_chart(f, use_container_width=True)

with t3:
    comp = pd.DataFrame({"Income": inc, "Expenses": exp, "Savings": sav}).reset_index(names="date").melt(
        "date", var_name="Type", value_name="Amount")
    f = px.bar(comp, x="date", y="Amount", color="Type", barmode="group", title="Income vs expenses vs savings",
               color_discrete_map={"Income": "#10B981", "Expenses": "#EF4444", "Savings": "#6366F1"},
               labels={"date": "", "Amount": sym})
    f.update_layout(**LAYOUT); st.plotly_chart(f, use_container_width=True)
    tot = pd.DataFrame({"Type": ["Income", "Expenses", "Savings"], "Amount": [inc.sum(), exp.sum(), sav.sum()]})
    f = px.bar(tot, x="Type", y="Amount", color="Type", title="Totals for the period",
               color_discrete_map={"Income": "#10B981", "Expenses": "#EF4444", "Savings": "#6366F1"})
    f.update_layout(showlegend=False, margin=LAYOUT["margin"]); st.plotly_chart(f, use_container_width=True)

with t4:
    d = df[df["kind"] == "expense"].groupby("date")["amount"].sum().reindex(
        pd.date_range(start, end), fill_value=0.0)
    f = go.Figure()
    f.add_bar(x=d.index, y=d.values, name="Daily spend", marker_color="#94A3B8")
    f.add_scatter(x=d.index, y=d.rolling(7, min_periods=1).mean(), name="7-day average", line=dict(color="#4F46E5"))
    f.add_scatter(x=d.index, y=d.cumsum(), name="Cumulative", yaxis="y2", line=dict(color="#F97316", dash="dot"))
    f.update_layout(title="Spending trend", yaxis2=dict(overlaying="y", side="right", showgrid=False), **LAYOUT)
    st.plotly_chart(f, use_container_width=True)
