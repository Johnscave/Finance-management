from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounts.services import get_active_finance_profile
from apps.finance.models import Category, Transaction
from apps.payments.models import RegularPayment
from apps.payments.services.payments import mark_paid
from apps.payments.services.schedule import add_months, advance, occurrences

User = get_user_model()


def make_user(email):
    u = User.objects.create_user(email, "pw-Str0ng-123!", first_name="T")
    return u, get_active_finance_profile(u)


class ScheduleTests(TestCase):
    def test_month_end_does_not_drift(self):
        d = add_months(date(2026, 1, 31), 1, 31)
        self.assertEqual(d, date(2026, 2, 28))
        self.assertEqual(add_months(d, 1, 31), date(2026, 3, 31))

    def test_weekly_and_yearly(self):
        self.assertEqual(advance(date(2026, 10, 9), "weekly"), date(2026, 10, 16))
        self.assertEqual(advance(date(2028, 2, 29), "yearly", 29), date(2029, 2, 28))


class PaymentTests(TestCase):
    def setUp(self):
        self.u, self.fp = make_user("a@example.com")
        self.cat = Category.objects.get(user=self.u, name="Bills")
        self.p = RegularPayment.objects.create(
            user=self.u, finance_profile=self.fp, name="Rent", amount=Decimal("12000.00"), frequency="monthly",
            category=self.cat, next_due_date=date(2026, 10, 31))

    def test_anchor_day_set_on_save(self):
        self.assertEqual(self.p.anchor_day, 31)

    def test_mark_paid_creates_expense_and_advances(self):
        mark_paid(self.p, paid_on=date(2026, 10, 30))
        self.p.refresh_from_db()
        self.assertEqual(self.p.next_due_date, date(2026, 11, 30))
        tx = Transaction.objects.get()
        self.assertEqual((tx.amount, tx.kind, tx.user), (Decimal("12000.00"), "expense", self.u))
        mark_paid(self.p, paid_on=date(2026, 11, 30))
        self.p.refresh_from_db()
        self.assertEqual(self.p.next_due_date, date(2026, 12, 31))   

    def test_occurrences_window(self):
        got = list(occurrences(self.p, date(2026, 10, 9), date(2027, 1, 5)))
        self.assertEqual(got, [date(2026, 10, 31), date(2026, 11, 30), date(2026, 12, 31)])

    def test_cannot_touch_other_users_payment(self):
        other, _ = make_user("b@example.com")
        self.client.force_login(other)
        self.assertEqual(self.client.post(reverse("payments:payment_paid", args=[self.p.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("payments:payment_delete", args=[self.p.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("payments:payment_edit", args=[self.p.pk])).status_code, 404)

    def test_cannot_use_foreign_category(self):
        other, _ = make_user("b@example.com")
        foreign = Category.objects.get(user=other, name="Bills")
        self.client.force_login(self.u)
        r = self.client.post(reverse("payments:payment_add"), {
            "name": "X", "amount": "10", "frequency": "monthly", "category": foreign.pk,
            "next_due_date": "2026-10-20", "reminder_lead_hours": 24})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(RegularPayment.objects.filter(user=self.u).count(), 1)
