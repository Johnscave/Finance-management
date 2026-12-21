from celery import shared_task

from .services.alerts import dispatch_alerts


@shared_task(name="apps.reminders.tasks.send_due_alerts")
def send_due_alerts() -> int:
    return dispatch_alerts()
