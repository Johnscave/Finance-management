from django.conf import settings

from .currencies import symbol_for
from .hints import HINTS, NAV_SECTIONS


def finora(request):
    ctx = {"GOOGLE_OAUTH_ENABLED": settings.GOOGLE_OAUTH_ENABLED,
           "FINLY_PAID_CONTEXT_AVAILABLE": settings.FINLY_PAID_CONTEXT_AVAILABLE,
           "csp_nonce": getattr(request, "csp_nonce", "")}
    user = getattr(request, "user", None)
    fp = getattr(request, "finance_profile", None)
    if not (user and user.is_authenticated and fp):
        return ctx
    profile = user.profile
    url_name = getattr(getattr(request, "resolver_match", None), "url_name", None)
    hint = HINTS.get(url_name)
    ctx.update(
        finance_profile=fp,
        finance_profiles=user.finance_profiles.all(),
        currency=fp.currency,
        currency_symbol=symbol_for(fp.currency),
        user_theme=profile.theme,
        nav_section=NAV_SECTIONS.get(url_name, ""),
        onboarding_hint=hint if url_name and url_name not in profile.dismissed_hints else None,
        onboarding_key=url_name,
    )
    return ctx
