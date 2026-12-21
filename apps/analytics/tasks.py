from celery import shared_task
from django.utils import timezone

from .models import HandoffToken


@shared_task(name="apps.analytics.tasks.purge_expired_handoffs")
def purge_expired_handoffs() -> int:
    deleted, _ = HandoffToken.objects.filter(expires_at__lt=timezone.now()).delete()
    return deleted
