
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.accounts.currencies import format_converted_amount
from apps.notifications.services import notify
from apps.payments.models import RegularPayment
from apps.reminders.models import Reminder

from .upcoming import DEFAULT_DUE_TIME, due_datetime


def _when(now, due_dt) -> str:
    delta = due_dt - now
    if delta.total_seconds() < 0:
        days = (now.date() - due_dt.date()).days
        return "is overdue" if days == 0 else f"is overdue by {days} day{'s' if days != 1 else ''}"
    hours = int(delta.total_seconds() // 3600)
    return f"is due in {hours} hour{'s' if hours != 1 else ''}" if hours < 48 else f"is due in {hours // 24} days"


def dispatch_alerts(user=None, now=None) -> int:
    now = now or timezone.now()
    horizon = (timezone.localtime(now) + timedelta(hours=49)).date()
    sent = 0

    payments = RegularPayment.objects.filter(is_active=True, next_due_date__lte=horizon
                                             ).select_related("user", "finance_profile")
    reminders = Reminder.objects.filter(is_done=False, alerted_at__isnull=True, due_date__lte=horizon
                                        ).select_related("user", "finance_profile")
    if user is not None:
        payments, reminders = payments.filter(user=user), reminders.filter(user=user)

    for p in payments:
        if p.last_alerted_due == p.next_due_date:
            continue
        due_dt = due_datetime(p.next_due_date)
        if now >= due_dt - timedelta(hours=p.reminder_lead_hours):
            notify(p.user, "reminder", f"{p.name} {_when(now, due_dt)}",
                   f"{format_converted_amount(p.amount, p.currency, p.finance_profile.currency)} · {p.next_due_date:%d %b %Y}",
                   p.finance_profile)
            p.last_alerted_due = p.next_due_date
            p.save(update_fields=["last_alerted_due"])
            sent += 1
    for r in reminders:
        due_dt = due_datetime(r.due_date, r.due_time)
        if now >= due_dt - timedelta(hours=r.lead_hours):
            amount = f"{format_converted_amount(r.amount, r.currency, r.finance_profile.currency)} · " if r.amount else ""
            notify(r.user, "reminder", f"{r.title} {_when(now, due_dt)}", f"{amount}{r.due_date:%d %b %Y}",
                   r.finance_profile)
            r.alerted_at = now
            r.save(update_fields=["alerted_at"])
            sent += 1
    return sent
