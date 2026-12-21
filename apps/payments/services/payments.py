from django.db import transaction
from django.utils import timezone

from apps.accounts.currencies import format_converted_amount
from apps.finance.models import Kind, Transaction
from apps.notifications.services import notify

from .schedule import advance


@transaction.atomic
def mark_paid(payment, paid_on=None) -> Transaction:
    paid_on = paid_on or timezone.localdate()

    # Save the previous values so the payment can be undone.
    payment.previous_due_date = payment.next_due_date
    payment.previous_last_paid_date = payment.last_paid_date

    tx = Transaction.objects.create(
        user=payment.user,
        finance_profile=payment.finance_profile,
        category=payment.category,
        kind=Kind.EXPENSE,
        amount=payment.amount,
        currency=payment.currency,
        date=paid_on,
        note=f"{payment.name} (regular payment)"
    )

    payment.last_paid_date = paid_on
    payment.last_paid_transaction = tx
    payment.next_due_date = advance(
        payment.next_due_date,
        payment.frequency,
        payment.anchor_day
    )

    payment.save(update_fields=[
        "last_paid_date",
        "last_paid_transaction",
        "previous_due_date",
        "previous_last_paid_date",
        "next_due_date"
    ])

    notify(
        payment.user,
        "payment",
        "Payment recorded",
        f"{payment.name}: "
        f"{format_converted_amount(payment.amount, payment.currency, payment.finance_profile.currency)}. "
        f"Next due {payment.next_due_date:%d %b %Y}.",
        payment.finance_profile
    )

    return tx


@transaction.atomic
def undo_paid(payment):
    # Delete only the transaction created by this regular payment.
    if payment.last_paid_transaction_id:
        payment.last_paid_transaction.delete()

    # Restore the previous dates.
    if payment.previous_due_date:
        payment.next_due_date = payment.previous_due_date

    payment.last_paid_date = payment.previous_last_paid_date
    payment.last_paid_transaction = None
    payment.previous_due_date = None
    payment.previous_last_paid_date = None

    payment.save(update_fields=[
        "next_due_date",
        "last_paid_date",
        "last_paid_transaction",
        "previous_due_date",
        "previous_last_paid_date"
    ])