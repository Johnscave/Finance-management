from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.accounts.services import get_active_finance_profile
from apps.finance.models import Budget, Category
from apps.notifications.models import Notification
from apps.payments.models import RegularPayment
from apps.reminders.models import Reminder
from apps.reminders.services.alerts import dispatch_alerts
from apps.reminders.services.upcoming import build_upcoming, due_datetime, total_reserve

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("a@example.com", "pw-Str0ng-123!", first_name="A")
        self.fp = get_active_finance_profile(self.u)
        self.cat = Category.objects.get(user=self.u, name="Bills")

    def pay(self, name, amount, due, lead=24):
        return RegularPayment.objects.create(user=self.u, finance_profile=self.fp, name=name, amount=Decimal(amount),
                                             frequency="monthly", category=self.cat, next_due_date=due,
                                             reminder_lead_hours=lead)


class AlertTests(Base):
    def test_alert_sent_once_when_lead_time_reached(self):
        p = self.pay("Rent", "500", date(2026, 10, 15), lead=24)
        due = due_datetime(p.next_due_date)
        self.assertEqual(dispatch_alerts(now=due - timedelta(hours=30)), 0)   
        self.assertEqual(dispatch_alerts(now=due - timedelta(hours=20)), 1)
        self.assertEqual(dispatch_alerts(now=due - timedelta(hours=19)), 0)   
        self.assertEqual(Notification.objects.filter(user=self.u, kind="reminder").count(), 1)

    def test_one_off_reminder_alert(self):
        r = Reminder.objects.create(user=self.u, finance_profile=self.fp, title="Visa", due_date=date(2026, 10, 15), lead_hours=48)
        self.assertEqual(dispatch_alerts(user=self.u, now=due_datetime(r.due_date) - timedelta(hours=40)), 1)
        r.refresh_from_db()
        self.assertIsNotNone(r.alerted_at)


class UpcomingTests(Base):
    def test_budget_coverage_draws_down(self):
        Budget.objects.create(user=self.u, finance_profile=self.fp, name="Q4", amount=Decimal("1000"),
                              start_date=date(2026, 10, 1), end_date=date(2026, 12, 31))
        self.pay("A", "600", date(2026, 10, 15))
        self.pay("B", "600", date(2026, 10, 20))
        items = build_upcoming(self.u, self.fp, date(2026, 10, 9), 30)
        self.assertEqual([i.title for i in items], ["A", "B"])
        self.assertEqual(items[0].risk, "low")
        self.assertEqual(items[1].risk, "high")
        self.assertEqual(items[1].coverage_percent, 66)
        self.assertEqual(total_reserve(items), Decimal("1200.00"))

    def test_no_budget_is_unknown(self):
        self.pay("A", "600", date(2026, 10, 15))
        self.assertEqual(build_upcoming(self.u, self.fp, date(2026, 10, 9), 30)[0].risk, "unknown")

    def test_overdue_payment_is_surfaced(self):
        self.pay("Old", "100", date(2026, 10, 1))
        item = build_upcoming(self.u, self.fp, date(2026, 10, 9), 30)[0]
        self.assertTrue(item.overdue)
