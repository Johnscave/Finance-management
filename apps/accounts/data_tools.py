import csv
import io
import json
import zipfile

from django.db import transaction

from apps.finance.ml.persistence import delete_user_models
from apps.finance.models import Budget, Category, SpendingInsight, Transaction
from apps.notifications.models import Notification
from apps.payments.models import RegularPayment
from apps.reminders.models import Reminder
from apps.reports.models import ReportExport


def _csv(header, rows) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow([("'" + c) if isinstance(c, str) and c[:1] in "=+-@" else c for c in r])
    return buf.getvalue()


def export_zip(user) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("transactions.csv", _csv(
            ["date", "time", "finance_profile", "type", "category", "amount", "currency", "note"],
            [[t.date, t.time or "", t.finance_profile.name, t.kind, t.category.name, t.amount,
              t.currency, t.note]
             for t in Transaction.objects.filter(user=user).select_related("category", "finance_profile")]))
        z.writestr("budgets.csv", _csv(
            ["name", "finance_profile", "amount", "start_date", "end_date", "active"],
            [[b.name, b.finance_profile.name, b.amount, b.start_date, b.end_date, b.is_active]
             for b in Budget.objects.filter(user=user).select_related("finance_profile")]))
        z.writestr("regular_payments.csv", _csv(
            ["name", "finance_profile", "amount", "frequency", "category", "next_due_date", "reminder_hours", "active"],
            [[p.name, p.finance_profile.name, p.amount, p.frequency, p.category.name, p.next_due_date,
              p.reminder_lead_hours, p.is_active]
             for p in RegularPayment.objects.filter(user=user).select_related("category", "finance_profile")]))
        z.writestr("reminders.csv", _csv(
            ["title", "finance_profile", "amount", "due_date", "lead_hours", "done"],
            [[r.title, r.finance_profile.name, r.amount or "", r.due_date, r.lead_hours, r.is_done]
             for r in Reminder.objects.filter(user=user).select_related("finance_profile")]))
        z.writestr("categories.csv", _csv(
            ["name", "type", "color"], [[c.name, c.kind, c.color] for c in Category.objects.filter(user=user)]))
        z.writestr("account.json", json.dumps({
            "email": user.email, "name": user.display_name, "joined": user.date_joined.isoformat(),
            "finance_profiles": [{"name": f.name, "currency": f.currency} for f in user.finance_profiles.all()],
        }, indent=2))
    return out.getvalue()


@transaction.atomic
def delete_financial_data(user) -> dict:
    
    counts = {}
    for label, qs in [("transactions", Transaction.objects), ("budgets", Budget.objects),
                      ("regular_payments", RegularPayment.objects), ("reminders", Reminder.objects),
                      ("insights", SpendingInsight.objects), ("notifications", Notification.objects),
                      ("reports", ReportExport.objects)]:
        counts[label] = qs.filter(user=user).delete()[0]
    delete_user_models(user.pk)
    return counts


def delete_account(user) -> None:
    if user.profile.photo:
        user.profile.photo.delete(save=False)
    delete_user_models(user.pk)
    user.delete()   
