import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from apps.core.ratelimit import ratelimit

from .services.chatbot import (
    MAX_HISTORY_ITEMS,
    MAX_HISTORY_TEXT_LENGTH,
    MAX_MESSAGE_LENGTH,
    FinlyError,
    ask_finly_assistant,
    build_financial_context,
    is_paid_user_context_available,
)


def _validate_history(raw_history):
    if raw_history is None:
        return []
    if not isinstance(raw_history, list):
        raise FinlyError("Conversation history must be a list.", status_code=400)

    cleaned = []
    for item in raw_history[-MAX_HISTORY_ITEMS:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        text = item.get("text")
        if not isinstance(role, str) or not isinstance(text, str):
            continue
        norm_role = role.strip().lower()
        norm_text = text.strip()
        if norm_role not in {"user", "model", "assistant"} or not norm_text:
            continue
        cleaned.append({"role": norm_role, "text": norm_text[:MAX_HISTORY_TEXT_LENGTH]})
    return cleaned


@login_required
@require_POST
@ratelimit("finly_chat", 20, 60, by="user", api=True)
def chatbot_api(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON request body."}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"error": "Request body must be a JSON object."}, status=400)

    raw_message = payload.get("message")
    if not isinstance(raw_message, str):
        return JsonResponse({"error": "Message must be a text string."}, status=400)

    message = raw_message.strip()
    if not message:
        return JsonResponse({"error": "Please enter a message before sending."}, status=400)
    if len(message) > MAX_MESSAGE_LENGTH:
        return JsonResponse(
            {"error": f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer."},
            status=400,
        )

    try:
        history = _validate_history(payload.get("history"))
    except FinlyError as exc:
        return JsonResponse({"error": exc.user_message}, status=exc.status_code)

    fp = getattr(request, "finance_profile", None)
    if fp is None or fp.user_id != request.user.pk:
        return JsonResponse({"error": "Active finance profile could not be verified."}, status=403)

    consent = payload.get("consent") is True
    financial_context = None
    if consent and is_paid_user_context_available():
        financial_context = build_financial_context(request.user, fp)

    try:
        reply = ask_finly_assistant(
            request.user,
            message,
            history=history,
            financial_context=financial_context,
        )
    except FinlyError as exc:
        return JsonResponse({"error": exc.user_message}, status=exc.status_code)

    return JsonResponse({"reply": reply})
