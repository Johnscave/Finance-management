import logging

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from .services.forecasting import DEFAULT_HORIZON_MONTHS, MAX_HORIZON_MONTHS, build_forecast_report

logger = logging.getLogger(__name__)


@login_required
def forecasting_page(request):
    try:
        horizon = int(request.GET.get("horizon", DEFAULT_HORIZON_MONTHS))
    except (TypeError, ValueError):
        horizon = DEFAULT_HORIZON_MONTHS
    horizon = max(1, min(horizon, MAX_HORIZON_MONTHS))

    error_message = ""
    report = None
    try:
        report = build_forecast_report(request.user, request.finance_profile, horizon_months=horizon)
    except Exception:
        logger.exception("Forecast generation failed for user=%s fp=%s", request.user.pk, request.finance_profile.pk)
        error_message = "Unable to generate forecasts right now. Please try again."

    resp = render(request, "finance/forecasting.html", {
        "report": report,
        "forecast_error": error_message,
        "display_currency": report.currency if report else request.finance_profile.currency,
        "horizon_selected": horizon,
        "horizon_choices": (1, 2, 3),
        "categories": (report.expense, report.income, report.savings) if report else (),
    })
    resp["Cache-Control"] = "no-store"
    return resp
