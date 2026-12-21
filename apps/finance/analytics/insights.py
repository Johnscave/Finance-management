
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum

from apps.accounts.currencies import ExchangeRateError, convert_amount, fetch_exchange_rates, format_amount
from apps.finance.models import Budget, Kind, SpendingInsight, Transaction
from apps.finance.services.budgets import ZERO, budget_status, q
from apps.payments.models import RegularPayment
from apps.payments.services.schedule import add_months

MAX_INSIGHTS = 14


@dataclass
class InsightData:
    key: str
    kind: str
    severity: str
    title: str
    message: str
    data: dict = field(default_factory=dict)


def _expenses(user, fp, start, end):
    return Transaction.objects.filter(user=user, finance_profile=fp, kind=Kind.EXPENSE, date__range=(start, end))


def _by_category(user, fp, start, end, target_currency: str, rates=None) -> dict:
    totals = defaultdict(Decimal)
    names = {}
    for cid, name, amt, cur in _expenses(user, fp, start, end).values_list(
        "category_id", "category__name", "amount", "currency"
    ):
        names[cid] = name
        src = (cur or "INR").upper()
        totals[cid] += amt if src == target_currency else convert_amount(
            amt, src, target_currency, rates=rates, quantize=False
        )
    return {cid: (names[cid], q(tot, target_currency)) for cid, tot in totals.items()}


def _pct(a: Decimal, b: Decimal) -> int:
    return int(((a - b) / b * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _month_start(d: date, back: int) -> date:
    return add_months(d.replace(day=1), -back, 1)


def generate_insights(user, fp, today: date) -> list[InsightData]:
    target = (fp.currency or "INR").upper()
    tx_currencies = set(
        Transaction.objects.filter(user=user, finance_profile=fp, kind=Kind.EXPENSE)
        .values_list("currency", flat=True)
        .distinct()
    )
    tx_currencies = {(c or "INR").upper() for c in tx_currencies}
    rates = None
    display_currency = target
    if any(c != target for c in tx_currencies):
        try:
            rates = fetch_exchange_rates()
        except ExchangeRateError:
            if len(tx_currencies) == 1:
                display_currency = next(iter(tx_currencies))
            else:
                return [InsightData(
                    "fx_unavailable", "data_needed", "warning", "Exchange rates unavailable",
                    "Live exchange rates are temporarily unavailable, so multi-currency insights are paused.",
                    {},
                )]

    fmt = lambda v: format_amount(v, display_currency)  
    out: list[InsightData] = []
    n_expenses = _expenses(user, fp, date(2000, 1, 1), today).count()

    month_start, days = today.replace(day=1), today.day
    current = _by_category(user, fp, month_start, today, display_currency, rates)
    current_total = sum((v[1] for v in current.values()), ZERO)
    priors = []
    for back in (1, 2, 3):
        ps = _month_start(today, back)
        pe = min(ps + timedelta(days=days - 1), add_months(ps, 1, 1) - timedelta(days=1))
        cats = _by_category(user, fp, ps, pe, display_currency, rates)
        if cats:
            priors.append(cats)
    if priors:
        movers = []
        for cid, (name, cur) in current.items():
            avg = sum((p.get(cid, (name, ZERO))[1] for p in priors), ZERO) / len(priors)
            if avg > 0:
                movers.append((cur - avg, name, cur, avg))
        movers.sort(key=lambda m: abs(m[0]), reverse=True)
        n = len(priors)
        for diff, name, cur, avg in movers[:3]:
            pct = _pct(cur, avg)
            if pct >= 20:
                out.append(InsightData(
                    f"cat_up:{name}", "category_trend", "warning" if pct >= 40 else "info",
                    f"{name} spending is up {pct}%",
                    f"You are spending {pct}% more on {name} than your recent average: {fmt(cur)} so far this month "
                    f"versus {fmt(q(avg))} over the same days in the previous {n} month{'s' if n > 1 else ''}.",
                    {"category": name, "current": str(cur), "average": str(q(avg)), "percent": pct}))
            elif pct <= -25:
                out.append(InsightData(
                    f"cat_down:{name}", "category_trend", "info", f"{name} spending is down {abs(pct)}%",
                    f"Nice — you have spent {abs(pct)}% less on {name} than your recent average "
                    f"({fmt(cur)} vs {fmt(q(avg))}).", {"category": name, "percent": pct}))
    elif n_expenses:
        out.append(InsightData("need_history", "data_needed", "info", "More history needed",
                               "Category comparisons need at least one previous month of expenses. "
                               "Keep logging and Finsight will start comparing.", {"months_available": 0}))

    for b in Budget.objects.filter(user=user, finance_profile=fp, is_active=True,
                                   start_date__lte=today, end_date__gte=today).select_related("user", "finance_profile"):
        s = budget_status(b, today, target_currency=display_currency)
        bfmt = lambda v, _cur=s.currency: format_amount(v, _cur)  
        if s.spent > s.amount:
            out.append(InsightData(f"burn:{b.pk}", "burn_rate", "critical", f"“{b.name}” is over budget",
                                   f"You have already spent {bfmt(s.spent)} of {bfmt(s.amount)} — "
                                   f"{bfmt(s.spent - s.amount)} over.", {"budget": b.name}))
        elif s.risk == "high":
            out.append(InsightData(f"burn:{b.pk}", "burn_rate", "warning", f"“{b.name}” may be exceeded",
                                   f"Your current spending rate suggests that you may exceed “{b.name}” by "
                                   f"{bfmt(q(s.projected - s.amount))} (projected {bfmt(s.projected)} vs {bfmt(s.amount)}).",
                                   {"budget": b.name, "projected": str(s.projected)}))
        elif s.risk == "medium":
            out.append(InsightData(f"burn:{b.pk}", "burn_rate", "info", f"“{b.name}” is close to its limit",
                                   f"At the current pace “{b.name}” will end at about {bfmt(s.projected)} "
                                   f"of {bfmt(s.amount)} — close to the limit.", {"budget": b.name}))

    from apps.reminders.services.upcoming import build_upcoming, total_reserve
    upcoming = build_upcoming(user, fp, today, 30)
    paying = [i for i in upcoming if i.amount]
    if paying:
        reserve = total_reserve(paying)
        res_fmt = lambda v: format_amount(v, paying[0].currency)  
        risky = [i for i in paying if i.risk == "high"]
        out.append(InsightData(
            "reserve", "reserve", "warning" if risky else "info", "Reserve for upcoming payments",
            f"Keep at least {res_fmt(reserve)} reserved for {len(paying)} upcoming payment{'s' if len(paying) > 1 else ''} "
            f"in the next 30 days." + (f" Your budget may not cover {risky[0].title} due {risky[0].due:%d %b}." if risky else ""),
            {"reserve": str(reserve), "count": len(paying)}))

    window_start = today - timedelta(days=29)
    daily = defaultdict(lambda: ZERO)
    for d, amt, cur in _expenses(user, fp, window_start, today).values_list("date", "amount", "currency"):
        src = (cur or "INR").upper()
        daily[d] += amt if src == display_currency else convert_amount(
            amt, src, display_currency, rates=rates, quantize=False
        )
    if len(daily) >= 10:
        vals = [float(v) for v in daily.values()]
        mean, sd = statistics.fmean(vals), statistics.pstdev(vals)
        spikes = sorted(((d, v) for d, v in daily.items() if float(v) > mean + 2 * sd and float(v) >= 1.5 * mean),
                        key=lambda x: x[1], reverse=True)[:2]
        for d, v in spikes:
            out.append(InsightData(f"spike:{d}", "spike", "info", f"Spending spike on {d:%d %b}",
                                   f"You spent {fmt(v)} on {d:%d %b} — {float(v) / mean:.1f}× your typical day "
                                   f"({fmt(q(Decimal(str(mean))))}).", {"date": str(d), "amount": str(v)}))

    groups = defaultdict(list)
    for t in Transaction.objects.filter(user=user, finance_profile=fp, kind=Kind.EXPENSE).exclude(note="")\
            .values("note", "category_id", "amount", "currency", "date"):
        if "(regular payment)" in t["note"]:
            continue
        src = (t["currency"] or "INR").upper()
        t["amount"] = t["amount"] if src == display_currency else convert_amount(
            t["amount"], src, display_currency, rates=rates, quantize=False
        )
        groups[(t["note"].strip().lower(), t["category_id"])].append(t)
    known = [p.name.lower() for p in RegularPayment.objects.filter(user=user, finance_profile=fp)]
    found = 0
    for (note, _cid), rows in groups.items():
        months = {(r["date"].year, r["date"].month) for r in rows}
        if len(rows) < 3 or len(months) < 3 or any(note in k or k in note for k in known):
            continue
        amounts = [float(r["amount"]) for r in rows]
        if statistics.pstdev(amounts) / statistics.fmean(amounts) > 0.10:
            continue
        avg = q(Decimal(str(statistics.fmean(amounts))), display_currency)
        out.append(InsightData(f"recurring:{note}", "recurring", "info", f"“{note}” looks recurring",
                               f"“{note}” appeared in {len(months)} different months at about {fmt(avg)} each time. "
                               f"Add it under Regular Payments to get reminders.", {"note": note, "average": str(avg)}))
        found += 1
        if found >= 2:
            break

    ps = _month_start(today, 1)
    pe = min(ps + timedelta(days=days - 1), month_start - timedelta(days=1))
    prev_total = sum((v[1] for v in _by_category(user, fp, ps, pe, display_currency, rates).values()), ZERO)
    if prev_total > 0 and current_total > 0:
        pct = _pct(current_total, prev_total)
        if abs(pct) >= 10:
            out.append(InsightData("period", "period", "info",
                                   f"Overall spending {'up' if pct > 0 else 'down'} {abs(pct)}% vs last month",
                                   f"So far this month you have spent {fmt(current_total)}, compared with "
                                   f"{fmt(prev_total)} over the same days last month.",
                                   {"percent": pct}))

    from apps.finance.ml.prediction import detect_anomalies, forecast_spending
    result = detect_anomalies(user, fp, since=today - timedelta(days=30), limit=3)
    for a in result.anomalies:
        out.append(InsightData(f"anomaly:{a.transaction_id}", "anomaly", "warning",
                               f"Unusual {a.category} spend on {a.date:%d %b}", a.explanation,
                               {"transaction_id": a.transaction_id, "method": a.method}))
    if result.message and n_expenses:
        out.append(InsightData("need_history_ml", "data_needed", "info", "More history needed", result.message,
                               {"transactions": result.n_transactions}))
    fc = forecast_spending(user, fp, today)
    if fc.available:
        fc_fmt = lambda v: format_amount(v, fc.currency)  
        out.append(InsightData("forecast", "forecast", "info", "Next 4 weeks forecast",
                               f"If your recent pattern continues you will spend about {fc_fmt(fc.predicted_total)} "
                               f"over the next {fc.horizon_days} days. {fc.message}",
                               {"method": fc.method, "predicted": str(fc.predicted_total)}))
    if n_expenses == 0:
        out.append(InsightData("empty", "data_needed", "info", "Add your first expenses",
                               "Insights are built from your own transactions. Add a few expenses to get started.", {}))
    return out[:MAX_INSIGHTS]


def refresh_insights(user, fp, today: date) -> list[SpendingInsight]:
    items = generate_insights(user, fp, today)
    with transaction.atomic():
        SpendingInsight.objects.filter(user=user, finance_profile=fp).delete()
        return SpendingInsight.objects.bulk_create([
            SpendingInsight(user=user, finance_profile=fp, key=i.key[:80], kind=i.kind, severity=i.severity,
                            title=i.title[:120], message=i.message[:500], data=i.data) for i in items])
