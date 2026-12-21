from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Sum

from apps.accounts.currencies import (
    ExchangeRateError,
    convert_amount,
    precision_for,
    sum_converted,
)
from apps.finance.models import Budget, Kind, Transaction

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def q(value, currency: str | None = None) -> Decimal:
    step = precision_for(currency) if currency else CENT
    return Decimal(value).quantize(step, rounding=ROUND_HALF_UP)


def _spent_between_with_currency(user, finance_profile, start: date, end: date, target_currency: str):
    items = Transaction.objects.filter(
        user=user, finance_profile=finance_profile, kind=Kind.EXPENSE, date__range=(start, end)
    ).values_list("amount", "currency")
    return sum_converted(items, target_currency)


def spent_between(user, finance_profile, start: date, end: date, target_currency: str | None = None) -> Decimal:
    target = (target_currency or finance_profile.currency).upper()
    total, _actual, _err = _spent_between_with_currency(user, finance_profile, start, end, target)
    return total


@dataclass
class BudgetStatus:
    budget: Budget
    spent: Decimal
    remaining: Decimal
    percent_used: Decimal        
    health: str                  
    risk: str                    
    risk_label: str
    projected: Decimal | None    
    days_total: int
    days_elapsed: int
    days_left: int
    amount: Decimal = ZERO
    currency: str = "INR"
    conversion_error: bool = False

    @property
    def bar_percent(self) -> Decimal:
        return min(self.percent_used, Decimal("100"))


RISK_LABELS = {
    "not_started": "Not started", "low": "On track", "medium": "Watch closely",
    "high": "Likely to exceed", "closed_ok": "Finished within budget", "closed_over": "Finished over budget",
}


def budget_status(budget: Budget, today: date | None = None, target_currency: str | None = None) -> BudgetStatus:
    today = today or date.today()
    target = (target_currency or budget.finance_profile.currency).upper()
    conversion_error = False
    display_currency = target
    try:
        budget_amount = convert_amount(budget.amount, budget.currency, target)
        spent, actual_spent_cur, spent_err = _spent_between_with_currency(
            budget.user, budget.finance_profile, budget.start_date, budget.end_date, target
        )
        if spent_err:
            raise ExchangeRateError("Exchange-rate service is currently unavailable.")
    except ExchangeRateError:
        conversion_error = True
        display_currency = (budget.currency or "INR").upper()
        budget_amount = q(budget.amount, display_currency)
        try:
            spent, _cur, _err = _spent_between_with_currency(
                budget.user, budget.finance_profile, budget.start_date, budget.end_date, display_currency
            )
            if _err:
                spent = ZERO
        except ExchangeRateError:
            spent = ZERO

    remaining = budget_amount - spent
    pct = (spent / budget_amount * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) if budget_amount else ZERO
    health = "over" if pct >= 100 else "warning" if pct >= 75 else "healthy"

    total = budget.total_days
    if today < budget.start_date:
        elapsed, left, projected, risk = 0, total, None, "not_started"
    elif today > budget.end_date:
        elapsed, left, projected = total, 0, spent
        risk = "closed_over" if spent > budget_amount else "closed_ok"
    else:
        elapsed = (today - budget.start_date).days + 1
        left = total - elapsed
        projected = q(spent / elapsed * total, display_currency)  # linear burn-rate projection
        if projected > budget_amount:
            risk = "high"
        elif projected > budget_amount * Decimal("0.9"):
            risk = "medium"
        else:
            risk = "low"
        if spent > budget_amount:
            risk = "high"
    return BudgetStatus(budget, spent, remaining, pct, health, risk, RISK_LABELS[risk],
                        projected, total, elapsed, left,
                        amount=budget_amount, currency=display_currency, conversion_error=conversion_error)


def prorated_budget_with_currency(
    user, finance_profile, start: date, end: date, target_currency: str | None = None
) -> tuple[Decimal, str, bool]:
    target = (target_currency or finance_profile.currency).upper()
    budgets = list(Budget.objects.filter(
        user=user, finance_profile=finance_profile, is_active=True,
        start_date__lte=end, end_date__gte=start,
    ))
    weighted = [
        (b.amount * ((min(end, b.end_date) - max(start, b.start_date)).days + 1) / b.total_days, b.currency)
        for b in budgets
    ]
    return sum_converted(weighted, target)


def prorated_budget(user, finance_profile, start: date, end: date, target_currency: str | None = None) -> Decimal:
   
    total, _cur, _err = prorated_budget_with_currency(user, finance_profile, start, end, target_currency)
    return total
