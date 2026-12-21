from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.currencies import ExchangeRateError, format_converted_amount, sum_converted
from apps.notifications.services import notify

from .forms import BudgetForm, CategoryForm, TransactionFilterForm, TransactionForm
from .models import Budget, Category, Kind, Transaction
from .analytics.insights import refresh_insights
from .ml.prediction import detect_anomalies, forecast_spending
from .services.budgets import budget_status, prorated_budget_with_currency
from .services.periods import PERIOD_CHOICES, resolve_period
from .services.summary import build_summary


def _today() -> date:
    from django.utils import timezone
    return timezone.localdate()


@login_required
def dashboard(request):
    user, fp, today = request.user, request.finance_profile, _today()
    kind = request.GET.get("period", "monthly")
    selected_budget = None

    if kind.startswith("budget"):  
        selected_budget = Budget.objects.filter(pk=request.GET.get("budget") or 0,
                                                user=user, finance_profile=fp).first()
    if selected_budget:
        start, end, label = selected_budget.start_date, selected_budget.end_date, selected_budget.name
        budget_amount = selected_budget.amount
        budget_currency = selected_budget.currency
        kind = "budget"
    else:
        period = resolve_period(kind if kind != "budget" else "monthly", today,
                                request.GET.get("start"), request.GET.get("end"))
        kind, start, end, label = period.kind, period.start, period.end, period.label
        budget_amount, budget_currency, _b_err = prorated_budget_with_currency(user, fp, start, end)

    summary = build_summary(user, fp, start, end, budget_amount, budget_currency=budget_currency)
    if summary.conversion_error:
        messages.warning(
            request,
            f"Live exchange rates are unavailable; showing amounts in {summary.currency} to avoid mislabelling.",
        )
    insights = refresh_insights(user, fp, today)
    return render(request, "finance/dashboard.html", {
        "insights": insights[:4], "insight_total": len(insights),
        "summary": summary, "period_kind": kind, "period_label": label,
        "display_currency": summary.currency,
        "period_choices": PERIOD_CHOICES, "start": start, "end": end,
        "budgets": Budget.objects.filter(user=user, finance_profile=fp),
        "selected_budget": selected_budget,
        "chart_data": summary.chart_payload(),
        "has_budget": budget_amount > 0,
    })


@login_required
def expense_list(request):
    user, fp = request.user, request.finance_profile
    period = resolve_period(request.GET.get("period", "monthly"), _today(),
                            request.GET.get("start"), request.GET.get("end"))
    f = TransactionFilterForm(request.GET)
    f.is_valid()
    qs = Transaction.objects.filter(user=user, finance_profile=fp,
                                    date__range=(period.start, period.end)).select_related("category")
    cd = getattr(f, "cleaned_data", {})
    if cd.get("q"):
        qs = qs.filter(note__icontains=cd["q"])
    if cd.get("kind"):
        qs = qs.filter(kind=cd["kind"])
    if cd.get("category"):
        qs = qs.filter(category_id=cd["category"], category__user=user)

    totals = {}
    display_currency = fp.currency
    conversion_error = False
    for k in Kind.values:
        items = qs.filter(kind=k).values_list("amount", "currency")
        try:
            tot, cur, err = sum_converted(items, fp.currency)
        except ExchangeRateError:
            tot, cur, err = 0, fp.currency, True
        totals[k] = tot
        if err:
            conversion_error = True
            display_currency = cur
    if conversion_error:
        messages.warning(
            request,
            f"Live exchange rates are unavailable; showing amounts in {display_currency} to avoid mislabelling.",
        )
    page = Paginator(qs, 20).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "finance/expense_list.html", {
        "page": page, "totals": totals, "display_currency": display_currency,
        "period": period, "period_choices": PERIOD_CHOICES,
        "categories": Category.objects.filter(user=user), "kinds": Kind.choices,
        "filter": cd, "querystring": params.urlencode(),
    })


def _category_kinds(user) -> dict:
    return {str(pk): kind for pk, kind in Category.objects.filter(user=user).values_list("pk", "kind")}


def _tx_event(request, verb, tx):
    amt = format_converted_amount(tx.amount, tx.currency, request.finance_profile.currency)
    notify(request.user, "expense", f"Transaction {verb}",
           f"{tx.get_kind_display()} {amt} · {tx.category.name} · {tx.date:%d %b}",
           request.finance_profile)


@login_required
def transaction_add(request):
    initial = {"date": _today(), "kind": request.GET.get("kind", Kind.EXPENSE)}
    form = TransactionForm(request.POST or None, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        tx = form.save(commit=False)
        tx.user = request.user                      
        tx.finance_profile = request.finance_profile
        tx.currency = request.finance_profile.currency
        tx.save()
        _tx_event(request, "added", tx)
        messages.success(request, "Transaction added.")
        return redirect("finance:expense_list")
    return render(request, "finance/transaction_form.html",
                  {"form": form, "mode": "Add", "category_kinds": _category_kinds(request.user)})


@login_required
def transaction_edit(request, pk):
    tx = get_object_or_404(Transaction, pk=pk, user=request.user)
    form = TransactionForm(request.POST or None, instance=tx, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        _tx_event(request, "updated", tx)
        messages.success(request, "Transaction updated.")
        return redirect("finance:expense_list")
    return render(request, "finance/transaction_form.html",
                  {"form": form, "mode": "Edit", "tx": tx, "category_kinds": _category_kinds(request.user)})


@login_required
@require_POST
def transaction_delete(request, pk):
    tx = get_object_or_404(Transaction.objects.select_related("category"), pk=pk, user=request.user)
    _tx_event(request, "deleted", tx)
    tx.delete()
    messages.success(request, "Transaction deleted.")
    return redirect("finance:expense_list")


@login_required
def category_list(request):
    cats = Category.objects.filter(user=request.user)
    return render(request, "finance/category_list.html", {
        "groups": [(label, [c for c in cats if c.kind == value]) for value, label in Kind.choices],
        "form": CategoryForm(user=request.user),
    })


@login_required
@require_POST
def category_add(request):
    form = CategoryForm(request.POST, user=request.user)
    if form.is_valid():
        cat = form.save(commit=False)
        cat.user = request.user
        cat.save()
        messages.success(request, f"Category “{cat.name}” added.")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect("finance:category_list")


@login_required
def category_edit(request, pk):
    cat = get_object_or_404(Category, pk=pk, user=request.user)
    form = CategoryForm(request.POST or None, instance=cat, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Category updated.")
        return redirect("finance:category_list")
    return render(request, "finance/category_form.html", {"form": form, "cat": cat})


@login_required
@require_POST
def category_delete(request, pk):
    cat = get_object_or_404(Category, pk=pk, user=request.user)
    if cat.is_default:
        messages.error(request, "Default categories can't be deleted (you can change their colour).")
    else:
        try:
            cat.delete()
            messages.success(request, "Category deleted.")
        except ProtectedError:
            messages.error(request, "This category has transactions. Move or delete them first.")
    return redirect("finance:category_list")


def _budget_event(request, verb, b):
    amt = format_converted_amount(b.amount, b.currency, request.finance_profile.currency)
    notify(request.user, "budget", f"Budget {verb}",
           f"{b.name}: {amt}, {b.start_date:%d %b} → {b.end_date:%d %b %Y}", request.finance_profile)


@login_required
def budget_list(request):
    qs = Budget.objects.filter(user=request.user, finance_profile=request.finance_profile
                               ).select_related("user", "finance_profile")
    return render(request, "finance/budget_list.html", {"statuses": [budget_status(b, _today()) for b in qs]})


@login_required
def budget_add(request):
    form = BudgetForm(request.POST or None, initial={"start_date": _today().replace(day=1)})
    if request.method == "POST" and form.is_valid():
        b = form.save(commit=False)
        b.user, b.finance_profile = request.user, request.finance_profile
        b.currency = request.finance_profile.currency
        b.save()
        _budget_event(request, "created", b)
        messages.success(request, "Budget created.")
        return redirect("finance:budget_list")
    return render(request, "finance/budget_form.html", {"form": form, "mode": "Create"})


@login_required
def budget_edit(request, pk):
    b = get_object_or_404(Budget, pk=pk, user=request.user)
    form = BudgetForm(request.POST or None, instance=b)
    if request.method == "POST" and form.is_valid():
        form.save()
        _budget_event(request, "updated", b)
        messages.success(request, "Budget updated.")
        return redirect("finance:budget_list")
    return render(request, "finance/budget_form.html", {"form": form, "mode": "Edit", "budget": b})


@login_required
@require_POST
def budget_delete(request, pk):
    b = get_object_or_404(Budget, pk=pk, user=request.user)
    notify(request.user, "budget", "Budget deleted", b.name, request.finance_profile)
    b.delete()
    messages.success(request, "Budget deleted.")
    return redirect("finance:budget_list")


@login_required
def insights_page(request):
    user, fp, today = request.user, request.finance_profile, _today()
    insights = refresh_insights(user, fp, today)
    anomalies = detect_anomalies(user, fp, since=today - timedelta(days=90), limit=10)
    forecast = forecast_spending(user, fp, today)
    return render(request, "finance/insights.html", {
        "insights": insights, "anomalies": anomalies, "forecast": forecast,
        "display_currency": getattr(forecast, "currency", None) or getattr(anomalies, "currency", None) or fp.currency,
    })
