from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.notifications.services import notify

from .currencies import ExchangeRateError, get_exchange_rate
from .forms import FinanceProfileForm, ProfileForm
from .hints import HINTS
from .models import FinanceProfile


@login_required
def profile(request):
    user = request.user
    if request.method == "POST":
        form = ProfileForm(request.POST, request.FILES)
        if form.is_valid():
            form.save(user)
            messages.success(request, "Profile updated.")
            return redirect("accounts:profile")
    else:
        form = ProfileForm(initial={
            "first_name": user.first_name, "last_name": user.last_name,
            "default_currency": user.profile.default_currency,
        })
    return render(request, "accounts/profile.html", {
        "form": form,
        "new_profile_form": FinanceProfileForm(user=user, initial={"currency": user.profile.default_currency}),
        "profiles": user.finance_profiles.all(),
    })


@login_required
@require_POST
def finance_profile_create(request):
    form = FinanceProfileForm(request.POST, user=request.user)
    if form.is_valid():
        fp = form.save(commit=False)
        fp.user = request.user  # owner is never taken from the request body
        fp.save()
        notify(request.user, "profile", "Finance profile created", f"“{fp.name}” is ready to use.", fp)
        messages.success(request, f"Profile “{fp.name}” created.")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect("accounts:profile")


@login_required
@require_POST
def finance_profile_update(request, pk):
    fp = get_object_or_404(FinanceProfile, pk=pk, user=request.user)
    old_currency = fp.currency
    form = FinanceProfileForm(request.POST, instance=fp, user=request.user)
    if form.is_valid():
        new_currency = form.cleaned_data["currency"]
        if new_currency != old_currency:
            try:
                get_exchange_rate(old_currency, new_currency)
            except ExchangeRateError as exc:
                messages.error(request, f"Could not update currency to {new_currency}: {exc}")
                return redirect("accounts:profile")
        form.save()
        messages.success(request, "Finance profile updated.")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect("accounts:profile")


@login_required
@require_POST
def finance_profile_switch(request, pk):
    fp = get_object_or_404(FinanceProfile, pk=pk, user=request.user)
    profile = request.user.profile
    profile.active_finance_profile = fp
    profile.save(update_fields=["active_finance_profile"])
    messages.success(request, f"Switched to “{fp.name}”.")
    nxt = request.POST.get("next", "")
    return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "finance:dashboard")


@login_required
@require_POST
def finance_profile_delete(request, pk):
    fp = get_object_or_404(FinanceProfile, pk=pk, user=request.user)
    if request.user.finance_profiles.count() <= 1:
        messages.error(request, "You need at least one finance profile.")
        return redirect("accounts:profile")
    name = fp.name
    fp.delete()  # cascades to this profile's transactions and budgets
    messages.success(request, f"Profile “{name}” and its data were deleted.")
    return redirect("accounts:profile")


@login_required
@require_POST
def set_theme(request):
    theme = request.POST.get("theme")
    if theme not in {"system", "light", "dark"}:
        return JsonResponse({"ok": False}, status=400)
    profile = request.user.profile
    profile.theme = theme
    profile.save(update_fields=["theme"])
    return JsonResponse({"ok": True})


@login_required
@require_POST
def dismiss_hint(request):
    key = request.POST.get("key")
    if key not in HINTS:
        return JsonResponse({"ok": False}, status=400)
    profile = request.user.profile
    if key not in profile.dismissed_hints:
        profile.dismissed_hints = [*profile.dismissed_hints, key]
        profile.save(update_fields=["dismissed_hints"])
    return JsonResponse({"ok": True})
