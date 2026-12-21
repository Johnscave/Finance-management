from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.currencies import format_converted_amount
from apps.notifications.services import notify

from .forms import RegularPaymentForm
from .models import RegularPayment
from .services.payments import mark_paid, undo_paid

@login_required
def payment_list(request):
    qs = RegularPayment.objects.filter(user=request.user, finance_profile=request.finance_profile
                                       ).select_related("category")
    today = timezone.localdate()
    return render(request, "payments/list.html", {
        "active": [p for p in qs if p.is_active], "inactive": [p for p in qs if not p.is_active], "today": today})


@login_required
def payment_add(request):
    form = RegularPaymentForm(request.POST or None, user=request.user, initial={"next_due_date": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        p = form.save(commit=False)
        p.user, p.finance_profile = request.user, request.finance_profile
        p.currency = request.finance_profile.currency
        p.save()
        notify(request.user, "payment", "Regular payment added",
               f"{p.name}: {format_converted_amount(p.amount, p.currency, p.finance_profile.currency)} {p.get_frequency_display().lower()}, "
               f"next due {p.next_due_date:%d %b %Y}", p.finance_profile)
        messages.success(request, "Regular payment added.")
        return redirect("payments:regular_payments")
    return render(request, "payments/form.html", {"form": form, "mode": "Add"})


@login_required
def payment_edit(request, pk):
    p = get_object_or_404(RegularPayment, pk=pk, user=request.user)
    form = RegularPaymentForm(request.POST or None, instance=p, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        notify(request.user, "payment", "Regular payment updated", p.name, p.finance_profile)
        messages.success(request, "Regular payment updated.")
        return redirect("payments:regular_payments")
    return render(request, "payments/form.html", {"form": form, "mode": "Edit"})


@login_required
@require_POST
def payment_delete(request, pk):
    p = get_object_or_404(RegularPayment, pk=pk, user=request.user)
    p.delete()
    messages.success(request, f"“{p.name}” deleted.")
    return redirect("payments:regular_payments")


@login_required
@require_POST
def payment_mark_paid(request, pk):
    p = get_object_or_404(
        RegularPayment.objects.select_related(
            "finance_profile", "category", "last_paid_transaction"
        ),
        pk=pk,
        user=request.user
    )

    today = timezone.localdate()

    if p.last_paid_transaction_id:
        undo_paid(p)
        messages.success(
            request,
            f"Payment for {p.name} was undone. You can mark it paid again."
        )
    else:
        mark_paid(p)
        messages.success(
            request,
            f"Recorded {p.name} as paid. Next due {p.next_due_date:%d %b %Y}."
        )

    return redirect("payments:regular_payments")
