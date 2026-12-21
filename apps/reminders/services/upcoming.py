
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.accounts.currencies import ExchangeRateError, convert_amount, fetch_exchange_rates
from apps.finance.models import Budget
from apps.finance.services.budgets import ZERO, budget_status, q
from apps.payments.models import RegularPayment
from apps.payments.services.schedule import occurrences
from apps.reminders.models import Reminder

DEFAULT_DUE_TIME = time(9, 0)
RISK_LABELS = {"low": "Covered", "medium": "Tight", "high": "Not covered", "unknown": "No budget", "none": "No amount"}


@dataclass
class UpcomingItem:
    source: str                   
    obj_id: int
    title: str
    amount: Decimal | None
    due: date
    due_dt: datetime
    lead_hours: int
    category_name: str = ""
    category_color: str = "#64748B"
    days_until: int = 0
    overdue: bool = False
    budget_name: str = ""
    coverage_percent: int | None = None
    recommended_reserve: Decimal = ZERO
    risk: str = "unknown"
    currency: str = "INR"

    @property
    def risk_label(self) -> str:
        return RISK_LABELS[self.risk]


def due_datetime(d: date, t: time | None = None) -> datetime:
    return timezone.make_aware(datetime.combine(d, t or DEFAULT_DUE_TIME))


def build_upcoming(user, finance_profile, today: date | None = None, horizon_days: int = 30) -> list[UpcomingItem]:
    today = today or timezone.localdate()
    end = today + timedelta(days=horizon_days)
    target = (finance_profile.currency or "INR").upper()
    payments = list(RegularPayment.objects.filter(
        user=user, finance_profile=finance_profile, is_active=True
    ).select_related("category"))
    reminders = list(Reminder.objects.filter(
        user=user, finance_profile=finance_profile, is_done=False, due_date__lte=end
    ))
    budgets = list(Budget.objects.filter(
        user=user, finance_profile=finance_profile, is_active=True, end_date__gte=today
    ).select_related("user", "finance_profile"))

    currencies = {(p.currency or "INR").upper() for p in payments}
    currencies |= {(r.currency or "INR").upper() for r in reminders if r.amount is not None}
    currencies |= {(b.currency or "INR").upper() for b in budgets}
    rates = None
    display_currency = target
    if any(c != target for c in currencies):
        try:
            rates = fetch_exchange_rates()
        except ExchangeRateError:
            if len(currencies) == 1:
                display_currency = next(iter(currencies))
            else:
                display_currency = target

    def _conv(amount: Decimal | None, src: str) -> Decimal | None:
        if amount is None:
            return None
        s = (src or "INR").upper()
        if s == display_currency:
            return q(amount, display_currency)
        try:
            return convert_amount(amount, s, display_currency, rates=rates)
        except ExchangeRateError:
            return None

    items: list[UpcomingItem] = []
    for p in payments:
        amt = _conv(p.amount, p.currency)
        item_cur = display_currency if amt is not None else (p.currency or "INR").upper()
        disp_amt = amt if amt is not None else q(p.amount, item_cur)
        for d in occurrences(p, today, end):
            items.append(UpcomingItem(
                "payment", p.pk, p.name, disp_amt, d, due_datetime(d), p.reminder_lead_hours,
                p.category.name, p.category.color, currency=item_cur))
    for r in reminders:
        amt = _conv(r.amount, r.currency) if r.amount is not None else None
        item_cur = display_currency if (r.amount is None or amt is not None) else (r.currency or "INR").upper()
        disp_amt = amt if (r.amount is None or amt is not None) else q(r.amount, item_cur)
        items.append(UpcomingItem("reminder", r.pk, r.title, disp_amt, r.due_date,
                                  due_datetime(r.due_date, r.due_time), r.lead_hours, currency=item_cur))
    items.sort(key=lambda i: (i.due_dt, i.title))

    statuses = {b.pk: budget_status(b, today, target_currency=display_currency) for b in budgets}
    pools = {b.pk: statuses[b.pk].remaining for b in budgets}

    for it in items:
        it.days_until = (it.due - today).days
        it.overdue = it.days_until < 0
        if it.amount is None:
            it.risk = "none"
            continue
        it.recommended_reserve = it.amount
        b = next((b for b in sorted(budgets, key=lambda b: b.start_date, reverse=True)
                  if b.start_date <= it.due <= b.end_date), None)
        if b is None or statuses[b.pk].currency != it.currency:
            it.risk = "unknown"
            continue
        it.budget_name = b.name
        pool = pools[b.pk]
        if pool >= it.amount:
            it.coverage_percent = 100
            it.risk = "low" if (pool - it.amount) >= statuses[b.pk].amount * Decimal("0.10") else "medium"
        else:
            it.coverage_percent = int(max(ZERO, pool) / it.amount * 100)
            it.risk = "high"
        pools[b.pk] = pool - it.amount
    return items


def total_reserve(items: list[UpcomingItem]) -> Decimal:
    cur = items[0].currency if items else None
    return q(sum((i.amount for i in items if i.amount), ZERO), cur)
