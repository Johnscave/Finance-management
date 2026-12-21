from .models import Notification

MAX_KEPT_PER_USER = 200


def notify(user, kind: str, title: str, message: str = "", finance_profile=None) -> Notification:
    note = Notification.objects.create(
        user=user, finance_profile=finance_profile, kind=kind, title=title[:120], message=message[:300])
    stale = list(Notification.objects.filter(user=user).values_list("id", flat=True)[MAX_KEPT_PER_USER:])
    if stale:
        Notification.objects.filter(id__in=stale).delete()
    return note
