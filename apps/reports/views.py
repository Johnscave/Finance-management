from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.ratelimit import ratelimit
from apps.finance.services.periods import resolve_period

from .data import build_report
from .forms import ReportForm
from .models import ReportExport
from .writers import render_response


@login_required
def report_list(request):
    return render(request, "reports/list.html", {
        "form": ReportForm(initial={"period": "monthly"}),
        "formats": ReportExport.Format.choices,
        "history": ReportExport.objects.filter(user=request.user)[:10],
    })


@login_required
@require_POST
@ratelimit("report", 15, 60)
def report_download(request):
    form = ReportForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose a period and a format.")
        return redirect("reports:report_list")
    today = timezone.localdate()
    cd = form.cleaned_data
    period = resolve_period(cd["period"], today, str(cd["start"] or ""), str(cd["end"] or ""))
    data = build_report(request.user, request.finance_profile, period.start, period.end, today)
    ReportExport.objects.create(user=request.user, finance_profile=request.finance_profile,
                                fmt=cd["format"], period_start=period.start, period_end=period.end)
    return render_response(cd["format"], data)
