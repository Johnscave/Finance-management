from __future__ import annotations

import logging
from typing import Any

from django.conf import settings
from django.utils import timezone
from google import genai
from google.genai import errors as genai_errors

from apps.accounts.currencies import format_amount
from apps.finance.services.budgets import prorated_budget_with_currency
from apps.finance.services.periods import resolve_period
from apps.finance.services.summary import build_summary

logger = logging.getLogger(__name__)

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
MAX_MESSAGE_LENGTH = 1000
MAX_HISTORY_ITEMS = 12
MAX_HISTORY_TEXT_LENGTH = 2000


class FinlyError(Exception):

    status_code = 502

    def __init__(self, user_message: str, status_code: int | None = None):
        super().__init__(user_message)
        self.user_message = user_message
        if status_code is not None:
            self.status_code = status_code


class FinlyConfigError(FinlyError):
    status_code = 503


class FinlyQuotaError(FinlyError):
    status_code = 429


class FinlyServiceError(FinlyError):
    status_code = 502


def is_paid_user_context_available() -> bool:
    mode = (getattr(settings, "FINLY_CONTEXT_MODE", "general") or "general").strip().lower()
    paid_confirmed = bool(getattr(settings, "FINLY_PAID_SERVICES_CONFIRMED", False))
    return mode == "paid_user_context" and paid_confirmed


def build_financial_context(user, finance_profile) -> dict[str, Any] | None:

    if not user or not getattr(user, "is_authenticated", False):
        return None
    if not finance_profile or finance_profile.user_id != user.pk:
        return None

    today = timezone.localdate()
    period = resolve_period("monthly", today)
    budget_amount, budget_currency, _b_err = prorated_budget_with_currency(user, finance_profile, period.start, period.end)
    summary = build_summary(user, finance_profile, period.start, period.end, budget_amount, budget_currency=budget_currency)
    currency = summary.currency

    return {
        "period_label": period.label,
        "currency": currency,
        "budget": format_amount(summary.budget, currency),
        "spent": format_amount(summary.spent, currency),
        "remaining": format_amount(summary.remaining, currency),
        "income": format_amount(summary.income, currency),
        "savings": format_amount(summary.savings, currency),
        "profit_loss": format_amount(summary.profit_loss, currency),
        "percent_used": f"{summary.percent_used}%" if summary.percent_used is not None else "N/A",
        "overspent": format_amount(summary.overspent, currency),
        "top_categories": [
            {
                "name": c["name"],
                "total": format_amount(c["total"], currency),
                "share": f"{c['share']}%",
            }
            for c in summary.categories[:6]
        ],
    }


def _build_system_instruction(financial_context: dict[str, Any] | None) -> str:
    base = (
        "You are Finly, the personal finance AI assistant integrated into Finsight.\n"
        "Guidelines:\n"
        "- Speak in clear, friendly, and simple language.\n"
        "- Provide concise and practical responses.\n"
        "- Explain personal finance concepts (such as budgeting, savings habits, the 50/30/20 rule, "
        "expense categorisation, and how to use Finsight).\n"
        "- Never invent financial values or assume numbers that were not provided.\n"
        "- Never claim access to unavailable financial records.\n"
        "- Clearly distinguish any actual user figures from hypothetical examples.\n"
        "- Never execute financial transactions or modify budgets, expenses, or categories.\n"
        "- Never provide personalised investment, tax, or legal advice."
    )

    if financial_context and is_paid_user_context_available():
        cat_lines = ", ".join(
            f"{c['name']}: {c['total']} ({c['share']})"
            for c in financial_context.get("top_categories", [])
        ) or "None recorded"
        ctx_block = (
            "\n\nOperating Mode: Paid User-Context Mode (consented aggregated summary only).\n"
            "You may reference ONLY the following aggregated current-month figures for the user's "
            "active finance profile. Do not claim to see individual transaction notes or unprovided details:\n"
            f"- Period: {financial_context['period_label']}\n"
            f"- Currency: {financial_context['currency']}\n"
            f"- Monthly Budget: {financial_context['budget']}\n"
            f"- Spent: {financial_context['spent']} (Budget used: {financial_context['percent_used']})\n"
            f"- Remaining Budget: {financial_context['remaining']}\n"
            f"- Overspent: {financial_context['overspent']}\n"
            f"- Income: {financial_context['income']}\n"
            f"- Savings: {financial_context['savings']}\n"
            f"- Profit / Loss: {financial_context['profit_loss']}\n"
            f"- Top Expense Categories: {cat_lines}"
        )
        return base + ctx_block

    return (
        base
        + "\n\nOperating Mode: General Mode.\n"
        "Personal financial context is currently disabled. You do NOT have access to the user's "
        "actual expenses, budgets, savings, transactions, or account balance. "
        "If the user asks for their personal financial data or balances, clearly explain that "
        "personal financial context is currently disabled, and offer general personal finance "
        "education or hypothetical examples instead."
    )


def _normalise_history_steps(history: list[Any] | None, user_message: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    if isinstance(history, list):
        for item in history[-MAX_HISTORY_ITEMS:]:
            if not isinstance(item, dict):
                continue
            step_type = item.get("type")
            if step_type in {"user_input", "model_output", "thought"} and isinstance(item.get("content"), list):
                steps.append(item)
                continue
            role = str(item.get("role", "")).strip().lower()
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            text = text[:MAX_HISTORY_TEXT_LENGTH]
            if role == "user":
                steps.append({"type": "user_input", "content": [{"type": "text", "text": text}]})
            elif role in {"model", "assistant"}:
                steps.append({"type": "model_output", "content": [{"type": "text", "text": text}]})

    steps.append({"type": "user_input", "content": [{"type": "text", "text": user_message}]})
    return steps


def _extract_reply_text(interaction: Any) -> str:
    text = (getattr(interaction, "output_text", None) or "").strip()
    if text:
        return text

    parts: list[str] = []
    for step in getattr(interaction, "steps", None) or []:
        if getattr(step, "type", None) != "model_output":
            continue
        for block in getattr(step, "content", None) or []:
            if getattr(block, "type", None) == "text":
                block_text = getattr(block, "text", None)
                if isinstance(block_text, str) and block_text:
                    parts.append(block_text)
    return "".join(parts).strip()


def ask_finly_assistant(
    user,
    user_message: str,
    history: list[Any] | None = None,
    financial_context: dict[str, Any] | None = None,
) -> str:
    cleaned_message = (user_message or "").strip()
    if not cleaned_message:
        raise FinlyError("Please enter a message.", status_code=400)
    if len(cleaned_message) > MAX_MESSAGE_LENGTH:
        raise FinlyError(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.", status_code=400)

    api_key = (getattr(settings, "GEMINI_API_KEY", "") or "").strip()
    if not api_key:
        raise FinlyConfigError(
            "Finly is not configured yet. Please set GEMINI_API_KEY in the server environment."
        )

    model = (getattr(settings, "GEMINI_MODEL", "") or "").strip() or DEFAULT_GEMINI_MODEL
    effective_context = financial_context if is_paid_user_context_available() else None
    system_instruction = _build_system_instruction(effective_context)
    steps = _normalise_history_steps(history, cleaned_message)

    try:
        client = genai.Client(api_key=api_key)
        interaction = client.interactions.create(
            model=model,
            input=steps,
            system_instruction=system_instruction,
            store=False,
            generation_config={"temperature": 0.4, "max_output_tokens": 600},
            timeout=25.0,
        )
    except genai_errors.APIError as exc:
        code = getattr(exc, "code", None)
        status = (getattr(exc, "status", "") or "").upper()
        logger.warning("Finly Gemini API error (code=%s)", code)
        if code == 429 or status == "RESOURCE_EXHAUSTED":
            raise FinlyQuotaError(
                "Finly is temporarily unavailable because the Gemini API rate limit or quota was reached. "
                "Please try again shortly."
            ) from exc
        if code in (401, 403):
            raise FinlyConfigError(
                "Finly could not authenticate with the Gemini API. Please check the server API key configuration."
            ) from exc
        if code == 404:
            raise FinlyConfigError(
                "The configured Gemini model could not be found. Please check GEMINI_MODEL."
            ) from exc
        raise FinlyServiceError(
            "Finly is temporarily unable to reach the AI service. Please try again."
        ) from exc
    except Exception as exc:
        logger.warning("Finly Gemini request failed (%s)", type(exc).__name__)
        raise FinlyServiceError(
            "Finly could not respond right now. Please try again in a moment."
        ) from exc

    reply = _extract_reply_text(interaction)
    if not reply:
        raise FinlyServiceError("Finly did not receive a text response. Please try again.")
    return reply
