
import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import FinanceProfile

from ..models import HandoffToken

SALT = "finora.streamlit.access.v1"


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def issue_code(user, finance_profile) -> str:
    code = secrets.token_urlsafe(32)
    HandoffToken.objects.create(
        user=user, finance_profile=finance_profile, code_hash=_hash(code),
        expires_at=timezone.now() + timedelta(seconds=settings.HANDOFF_CODE_TTL_SECONDS))
    return code


@transaction.atomic
def redeem_code(code: str):
    if not code or len(code) > 200:
        return None
    tok = (HandoffToken.objects.select_for_update().select_related("user", "finance_profile")
           .filter(code_hash=_hash(code)).first())
    now = timezone.now()
    if tok is None or tok.used_at is not None or tok.expires_at < now or not tok.user.is_active:
        return None
    tok.used_at = now
    tok.save(update_fields=["used_at"])
    return tok.user, tok.finance_profile


def make_access_token(user, finance_profile) -> str:
    return signing.dumps({"u": user.pk, "p": finance_profile.pk}, salt=SALT)


def verify_access_token(token: str):
    from django.contrib.auth import get_user_model
    try:
        data = signing.loads(token, salt=SALT, max_age=settings.ANALYTICS_TOKEN_TTL_SECONDS)
        user = get_user_model().objects.get(pk=data["u"], is_active=True)
        fp = FinanceProfile.objects.get(pk=data["p"], user=user)
    except (signing.BadSignature, KeyError, TypeError, get_user_model().DoesNotExist, FinanceProfile.DoesNotExist):
        return None
    return user, fp


def service_key_ok(provided: str) -> bool:
    return hmac.compare_digest(provided.encode(), settings.STREAMLIT_SERVICE_KEY.encode())
