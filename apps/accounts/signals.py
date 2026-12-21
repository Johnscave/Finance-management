from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import FinanceProfile, Profile, User


@receiver(post_save, sender=User)
def bootstrap_new_user(sender, instance, created, **kwargs):
    if not created:
        return
    from apps.finance.services.categories import seed_default_categories

    currency = settings.DEFAULT_CURRENCY
    profile = Profile.objects.create(user=instance, default_currency=currency)
    fp = FinanceProfile.objects.create(user=instance, name="Personal", currency=currency)
    profile.active_finance_profile = fp
    profile.save(update_fields=["active_finance_profile"])
    seed_default_categories(instance)
