import json
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.currencies import ExchangeRateError, convert_amount, fetch_exchange_rates, symbol_for
from apps.core.ratelimit import ratelimit
from apps.finance.ml.prediction import evaluate_expense_forecast
from apps.finance.models import Budget, Category, Transaction

from .services import handoff

MAX_RANGE_DAYS = 366 * 5
MAX_ROWS = 50_000


def _json(payload, status=200):
    r = JsonResponse(payload, status=status)
    r["Cache-Control"] = "no-store"
    return r


@login_required
@ratelimit("charts", 30, 60)
def charts(request):
    code = handoff.issue_code(request.user, request.finance_profile)
    theme = {"dark": "dark_theme", "light": "light_theme"}.get(request.user.profile.theme, "")
    opts = "embed=true" + (f"&embed_options={theme}" if theme else "")
    resp = render(request, "analytics/charts.html", {
        "streamlit_src": f"{settings.STREAMLIT_URL}/?handoff={code}&{opts}",
        "streamlit_url": settings.STREAMLIT_URL,
    })
    resp["Cache-Control"] = "no-store"
    return resp


@login_required
@ratelimit("charts", 30, 60)
def open_analytics(request):
    code = handoff.issue_code(request.user, request.finance_profile)
    resp = redirect(f"{settings.STREAMLIT_URL}/?handoff={code}")
    resp["Cache-Control"] = "no-store"
    return resp



@csrf_exempt                     
@require_POST
@ratelimit("handoff-exchange", 30, 60, by="ip", api=True)
def exchange(request):
    if not handoff.service_key_ok(request.headers.get("X-Finora-Service-Key", "")):
        return _json({"error": "forbidden"}, 403)
    try:
        code = json.loads(request.body or b"{}").get("code", "")
    except (ValueError, AttributeError):
        return _json({"error": "bad_request"}, 400)
    who = handoff.redeem_code(code if isinstance(code, str) else "")
    if who is None:
        return _json({"error": "invalid_or_expired"}, 401)
    user, fp = who
    return _json({"access_token": handoff.make_access_token(user, fp),
                  "expires_in": settings.ANALYTICS_TOKEN_TTL_SECONDS})


@csrf_exempt
@require_GET
@ratelimit("analytics-data", 120, 60, by="ip", api=True)
def data(request):
    auth = request.headers.get("Authorization", "")
    who = handoff.verify_access_token(auth[7:]) if auth.startswith("Bearer ") else None
    if who is None:
        return _json({"error": "unauthorized"}, 401)
    user, fp = who
    today = timezone.localdate()
    end = parse_date(request.GET.get("end", "")) or today
    start = parse_date(request.GET.get("start", "")) or end - timedelta(days=89)
    if start > end or (end - start).days > MAX_RANGE_DAYS:
        return _json({"error": "bad_range"}, 400)

    tx = list(Transaction.objects.filter(user=user, finance_profile=fp, date__range=(start, end))
              .values("date", "kind", "category_id", "amount", "currency").order_by("date")[:MAX_ROWS])
    budgets = list(Budget.objects.filter(user=user, finance_profile=fp, is_active=True))
    currencies = {(t["currency"] or "INR").upper() for t in tx} | {(b.currency or "INR").upper() for b in budgets}
    target = (fp.currency or "INR").upper()
    display_currency = target
    rates = None
    if any(c != target for c in currencies):
        try:
            rates = fetch_exchange_rates()
        except ExchangeRateError:
            if len(currencies) == 1:
                display_currency = next(iter(currencies))
            else:
                return _json({"error": "exchange_rates_unavailable"}, 503)

    def _conv_str(amount, src: str) -> str:
        s = (src or "INR").upper()
        val = amount if s == display_currency else convert_amount(amount, s, display_currency, rates=rates)
        return str(val)

    try:
        forecast_eval = evaluate_expense_forecast(user, fp, today)
    except Exception:
        forecast_eval = {
            "algorithm": "Linear Regression",
            "status": "unavailable",
            "message": "Forecast evaluation is temporarily unavailable.",
            "mape": None,
            "mae": None,
            "accuracy": None,
            "n_observations": 0,
            "n_valid_mape": 0,
            "excluded_zero_count": 0,
            "horizon_label": "4-week multi-step total",
            "benchmarks": {},
        }

    return _json({
        "profile": {"name": fp.name, "currency": display_currency, "symbol": symbol_for(display_currency), "user": user.display_name},
        "range": {"start": start.isoformat(), "end": end.isoformat()},
        "categories": [{"id": c.id, "name": c.name, "color": c.color, "kind": c.kind}
                       for c in Category.objects.filter(user=user)],
        "transactions": [{"date": t["date"].isoformat(), "kind": t["kind"], "category_id": t["category_id"],
                          "amount": _conv_str(t["amount"], t["currency"])} for t in tx],
        "budgets": [{"name": b.name, "amount": _conv_str(b.amount, b.currency), "start": b.start_date.isoformat(),
                     "end": b.end_date.isoformat()}
                    for b in budgets],
        "forecast_evaluation": forecast_eval,
    })
