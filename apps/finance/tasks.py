from celery import shared_task
from django.contrib.auth import get_user_model
from django.utils import timezone

from .analytics.insights import refresh_insights
from .ml.training import train_for


@shared_task(name="apps.finance.tasks.refresh_all_insights")
def refresh_all_insights() -> int:
    today, n = timezone.localdate(), 0
    for user in get_user_model().objects.filter(is_active=True):
        for fp in user.finance_profiles.all():
            refresh_insights(user, fp, today)
            n += 1
    return n


@shared_task(name="apps.finance.tasks.retrain_all_models")
def retrain_all_models() -> int:
    n = 0
    for user in get_user_model().objects.filter(is_active=True):
        for fp in user.finance_profiles.all():
            if train_for(user, fp):
                n += 1
    return n
