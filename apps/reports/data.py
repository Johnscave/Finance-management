from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from apps.accounts.currencies import try_convert
from apps.finance.analytics.insights import generate_insights
from apps.finance.models import Kind, Transaction
from apps.finance.services.budgets import prorated_budget_with_currency
from apps.finance.services.summary import build_summary
from apps.reminders.services.upcoming import build_upcoming


@dataclass
class ReportData:
    user_name: str
    profile_name: str
    currency: str
    start: date
    end: date
    generated_on: date
    income: Decimal
    expenses: Decimal
    savings: Decimal
    profit_loss: Decimal
    budget: Decimal
    remaining: Decimal
    categories: list          
    major_expenses: list      
    insights: list            
    upcoming: list            
    transactions: list        


def build_report(user, fp, start: date, end: date, today: date) -> ReportData:
    budget, budget_currency, _b_err = prorated_budget_with_currency(user, fp, start, end)
    s = build_summary(user, fp, start, end, budget, budget_currency=budget_currency)
    tx = list(Transaction.objects.filter(user=user, finance_profile=fp, date__range=(start, end))
              .select_related("category").order_by("date", "id"))
    converted_tx = []
    for t in tx:
        amt, _cur = try_convert(t.amount, t.currency, s.currency)
        converted_tx.append((t, amt))
    major = sorted((item for item in converted_tx if item[0].kind == Kind.EXPENSE),
                   key=lambda item: item[1], reverse=True)[:10]
    upcoming = build_upcoming(user, fp, today, 30)
    return ReportData(
        user_name=user.display_name, profile_name=fp.name, currency=s.currency, start=start, end=end,
        generated_on=today, income=s.income, expenses=s.spent, savings=s.savings, profit_loss=s.profit_loss,
        budget=s.budget, remaining=s.remaining,
        categories=[{"name": c["name"], "total": c["total"], "share": c["share"]} for c in s.categories],
        major_expenses=[{"date": t.date, "category": t.category.name, "note": t.note, "amount": amt} for t, amt in major],
        insights=[i.message for i in generate_insights(user, fp, today)],
        upcoming=[{"title": u.title, "due": u.due, "amount": u.amount if u.amount is not None else None,
                   "risk": u.risk_label} for u in upcoming],
        transactions=[{"date": t.date, "type": t.get_kind_display(), "category": t.category.name,
                       "note": t.note, "amount": amt} for t, amt in converted_tx],
    )
