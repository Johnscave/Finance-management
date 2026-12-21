from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import ReminderForm
from .models import Reminder
from .services.alerts import dispatch_alerts
from .services.upcoming import build_upcoming, total_reserve


@login_required
def reminder_list(request):
    user, fp = request.user, request.finance_profile
    dispatch_alerts(user=user)                       
    items = build_upcoming(user, fp, timezone.localdate(), horizon_days=30)
    display_currency = items[0].currency if items else fp.currency
    return render(request, "reminders/list.html", {
        "items": items, "reserve": total_reserve(items), "display_currency": display_currency,
        "high_risk": [i for i in items if i.risk == "high"],
        "done": Reminder.objects.filter(user=user, finance_profile=fp, is_done=True)[:10],
    })


@login_required
def reminder_add(request):
    form = ReminderForm(request.POST or None, initial={"due_date": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        r = form.save(commit=False)
        r.user, r.finance_profile = request.user, request.finance_profile
        r.currency = request.finance_profile.currency
        r.save()
        messages.success(request, "Reminder added.")
        return redirect("reminders:reminders")
    return render(request, "reminders/form.html", {"form": form, "mode": "Add"})


@login_required
def reminder_edit(request, pk):
    r = get_object_or_404(Reminder, pk=pk, user=request.user)
    form = ReminderForm(request.POST or None, instance=r)
    if request.method == "POST" and form.is_valid():
        r = form.save(commit=False)
        if {"due_date", "due_time", "lead_hours"} & set(form.changed_data):
            r.alerted_at = None                     
        r.save()
        messages.success(request, "Reminder updated.")
        return redirect("reminders:reminders")
    return render(request, "reminders/form.html", {"form": form, "mode": "Edit"})


@login_required
@require_POST
def reminder_done(request, pk):
    r = get_object_or_404(Reminder, pk=pk, user=request.user)
    r.is_done = True
    r.save(update_fields=["is_done"])
    messages.success(request, f"“{r.title}” marked as done.")
    return redirect("reminders:reminders")


@login_required
@require_POST
def reminder_delete(request, pk):
    r = get_object_or_404(Reminder, pk=pk, user=request.user)
    r.delete()
    messages.success(request, "Reminder deleted.")
    return redirect("reminders:reminders")
