from allauth.account.models import EmailAddress
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.core.ratelimit import ratelimit
from apps.notifications.services import notify

from . import data_tools
from .currencies import ExchangeRateError, get_exchange_rate
from .forms import CurrencyForm, DeleteAccountForm, DeleteDataForm, EmailChangeForm, ProfileForm


def _forms(request, **bound):
    user, fp = request.user, request.finance_profile
    PwForm = PasswordChangeForm if user.has_usable_password() else SetPasswordForm
    return {
        "profile_form": bound.get("profile_form") or ProfileForm(initial={
            "first_name": user.first_name, "last_name": user.last_name,
            "default_currency": user.profile.default_currency}),
        "email_form": bound.get("email_form") or EmailChangeForm(user=user, prefix="email"),
        "password_form": bound.get("password_form") or PwForm(user, prefix="pw"),
        "currency_form": bound.get("currency_form") or CurrencyForm(initial={"currency": fp.currency}, prefix="cur"),
        "delete_data_form": bound.get("delete_data_form") or DeleteDataForm(prefix="dd"),
        "delete_account_form": bound.get("delete_account_form") or DeleteAccountForm(user=user, prefix="da"),
        "has_password": user.has_usable_password(),
    }


@login_required
@ratelimit("settings", 40, 60)
def settings_page(request):
    user, fp = request.user, request.finance_profile
    if request.method != "POST":
        return render(request, "accounts/settings.html", _forms(request))

    action, bound = request.POST.get("action"), {}
    if action == "profile":
        form = ProfileForm(request.POST, request.FILES)
        if form.is_valid():
            form.save(user)
            messages.success(request, "Profile updated.")
            return redirect("accounts:settings")
        bound["profile_form"] = form
    elif action == "email":
        form = EmailChangeForm(request.POST, user=user, prefix="email")
        if form.is_valid():
            new = form.cleaned_data["new_email"]
            user.email = new
            user.save(update_fields=["email"])
            EmailAddress.objects.filter(user=user).delete()
            EmailAddress.objects.create(user=user, email=new, primary=True, verified=False)
            notify(user, "system", "Email changed", f"Your login email is now {new}.", fp)
            messages.success(request, "Email updated.")
            return redirect("accounts:settings")
        bound["email_form"] = form
    elif action == "password":
        PwForm = PasswordChangeForm if user.has_usable_password() else SetPasswordForm
        form = PwForm(user, request.POST, prefix="pw")
        if form.is_valid():
            form.save()
            update_session_auth_hash(request, user)       # keep the user logged in
            notify(user, "system", "Password changed", "Your password was updated.", fp)
            messages.success(request, "Password updated.")
            return redirect("accounts:settings")
        bound["password_form"] = form
    elif action == "currency":
        form = CurrencyForm(request.POST, prefix="cur")
        if form.is_valid():
            new_currency = form.cleaned_data["currency"]
            if new_currency != fp.currency:
                try:
                    get_exchange_rate(fp.currency, new_currency)
                except ExchangeRateError as exc:
                    messages.error(request, f"Could not update currency to {new_currency}: {exc}")
                    return redirect("accounts:settings")
            fp.currency = new_currency
            fp.save(update_fields=["currency"])
            messages.success(request, f"“{fp.name}” now uses {fp.currency}.")
            return redirect("accounts:settings")
        bound["currency_form"] = form
    elif action == "delete_data":
        form = DeleteDataForm(request.POST, prefix="dd")
        if form.is_valid():
            counts = data_tools.delete_financial_data(user)
            messages.success(request, f"Deleted {counts['transactions']} transactions and all related financial data.")
            return redirect("accounts:settings")
        bound["delete_data_form"] = form
    elif action == "delete_account":
        form = DeleteAccountForm(request.POST, user=user, prefix="da")
        if form.is_valid():
            data_tools.delete_account(user)
            logout(request)
            return redirect("account_login")
        bound["delete_account_form"] = form
    return render(request, "accounts/settings.html", _forms(request, **bound))


@login_required
@ratelimit("export", 5, 60)
def export_data(request):
    body = data_tools.export_zip(request.user)
    resp = HttpResponse(body, content_type="application/zip")
    resp["Content-Disposition"] = f'attachment; filename="finsight-export-{timezone.localdate()}.zip"'
    resp["Cache-Control"] = "no-store"
    return resp
