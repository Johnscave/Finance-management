from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from apps.accounts.currencies import ExchangeRateError, convert_amount, fetch_exchange_rates, sum_converted
from apps.finance.models import Kind, Transaction

from .budgets import ZERO, q


def _total(user, fp, kind, start, end, target_currency: str, rates=None) -> tuple[Decimal, str, bool]:
    items = Transaction.objects.filter(
        user=user, finance_profile=fp, kind=kind, date__range=(start, end)
    ).values_list("amount", "currency")
    return sum_converted(items, target_currency, rates=rates)


@dataclass
class DashboardSummary:
    start: date
    end: date
    budget: Decimal
    spent: Decimal
    remaining: Decimal
    income: Decimal
    savings: Decimal
    profit_loss: Decimal
    percent_used: Decimal | None
    overspent: Decimal
    categories: list = field(default_factory=list)   # most spent -> least spent
    currency: str = "INR"
    conversion_error: bool = False

    def chart_payload(self) -> dict:
        return {
            "budget": str(self.budget), "spent": str(self.spent), "remaining": str(self.remaining),
            "overspent": str(self.overspent), "currency": self.currency,
            "categories": [{"name": c["name"], "color": c["color"], "total": str(c["total"])}
                           for c in self.categories],
        }


def build_summary(
    user,
    finance_profile,
    start: date,
    end: date,
    budget_amount: Decimal,
    *,
    display_currency: str | None = None,
    budget_currency: str | None = None,
) -> DashboardSummary:
    target = (display_currency or finance_profile.currency).upper()
    tx_rows = list(
        Transaction.objects.filter(user=user, finance_profile=finance_profile, date__range=(start, end))
        .values("kind", "amount", "currency", "category_id", "category__name", "category__color")
    )
    currencies = {(r["currency"] or "INR").upper() for r in tx_rows}
    if budget_currency:
        currencies.add(budget_currency.upper())
    elif budget_amount:
        currencies.add(target)

    rates = None
    conversion_error = False
    actual_currency = target
    if any(c != target for c in currencies):
        try:
            rates = fetch_exchange_rates()
        except ExchangeRateError:
            conversion_error = True
            if len(currencies) == 1:
                actual_currency = next(iter(currencies))
            else:
                raise

    def _conv(amount, src_cur: str, *, quantize: bool = False) -> Decimal:
        src = (src_cur or "INR").upper()
        if src == actual_currency:
            return q(amount, actual_currency) if quantize else Decimal(amount or 0)
        return convert_amount(amount, src, actual_currency, rates=rates, quantize=quantize)

    b_src = (budget_currency or target).upper()
    budget_val = q(_conv(budget_amount, b_src), actual_currency)

    cat_totals = defaultdict(Decimal)
    cat_meta = {}
    income_raw = ZERO
    savings_raw = ZERO
    for r in tx_rows:
        amt = _conv(r["amount"], r["currency"])
        if r["kind"] == Kind.EXPENSE:
            cid = r["category_id"]
            cat_totals[cid] += amt
            cat_meta[cid] = (r["category__name"], r["category__color"])
        elif r["kind"] == Kind.INCOME:
            income_raw += amt
        elif r["kind"] == Kind.SAVINGS:
            savings_raw += amt

    spent_raw = sum(cat_totals.values(), ZERO)
    spent = q(spent_raw, actual_currency)
    rows = sorted(cat_totals.items(), key=lambda kv: (-kv[1], cat_meta[kv[0]][0]))
    categories = [{
        "id": cid, "name": cat_meta[cid][0], "color": cat_meta[cid][1],
        "total": q(tot, actual_currency),
        "share": (tot / spent_raw * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) if spent_raw else ZERO,
        "of_budget": (tot / budget_val * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        if budget_val else None,
    } for cid, tot in rows]
    income = q(income_raw, actual_currency)
    savings = q(savings_raw, actual_currency)
    remaining = q(budget_val - spent, actual_currency)
    pct = (spent / budget_val * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) if budget_val else None
    return DashboardSummary(
        start=start, end=end, budget=budget_val, spent=spent, remaining=remaining,
        income=income, savings=savings, profit_loss=q(income - spent, actual_currency), percent_used=pct,
        overspent=q(-remaining, actual_currency) if remaining < 0 else ZERO, categories=categories,
        currency=actual_currency, conversion_error=conversion_error)
