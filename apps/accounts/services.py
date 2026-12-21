from django.conf import settings

from .models import FinanceProfile, Profile


def get_profile(user) -> Profile:
    profile, _ = Profile.objects.get_or_create(user=user, defaults={"default_currency": settings.DEFAULT_CURRENCY})
    return profile


def get_active_finance_profile(user) -> FinanceProfile:
    profile = get_profile(user)
    fp = profile.active_finance_profile
    if fp is not None and fp.user_id == user.id:
        return fp
    fp = user.finance_profiles.first() or FinanceProfile.objects.create(
        user=user, name="Personal", currency=profile.default_currency)
    profile.active_finance_profile = fp
    profile.save(update_fields=["active_finance_profile"])
    return fp
