from django import template

from apps.accounts.currencies import format_amount, format_converted_amount

register = template.Library()


@register.simple_tag(takes_context=True)
def money(context, value, signed=False, from_currency=None):

    target = context.get("display_currency") or context.get("currency", "INR")
    if from_currency:
        return format_converted_amount(value, from_currency, target, signed=bool(signed))
    return format_amount(value, target, signed=bool(signed))


@register.filter
def initials(user):
    name = (user.display_name or "?").strip()
    return name[:1].upper()
