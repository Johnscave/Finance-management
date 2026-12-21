from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
import json
import urllib.error
import urllib.request

from django.core.cache import cache

CURRENCIES = {
    "INR": ("Indian Rupee", "₹"),
    "USD": ("US Dollar", "$"),
    "EUR": ("Euro", "€"),
    "GBP": ("British Pound", "£"),
    "JPY": ("Japanese Yen", "¥"),
    "AUD": ("Australian Dollar", "A$"),
    "CAD": ("Canadian Dollar", "C$"),
    "SGD": ("Singapore Dollar", "S$"),
    "AED": ("UAE Dirham", "AED "),
    "CNY": ("Chinese Yuan", "CN¥"),
}
CURRENCY_CHOICES = [(code, f"{code} — {name}") for code, (name, _sym) in CURRENCIES.items()]
CURRENCY_PRECISION = {"JPY": 0}

EXCHANGE_RATE_API_URL = "https://open.er-api.com/v6/latest/USD"
EXCHANGE_RATE_CACHE_KEY = "finsight:exchange_rates:USD"
EXCHANGE_RATE_CACHE_TTL = 6 * 3600
EXCHANGE_RATE_TIMEOUT = 5


class ExchangeRateError(Exception):
    """Raised when exchange rates cannot be retrieved or validated."""


def symbol_for(code: str) -> str:
    return CURRENCIES.get(code, (code, f"{code} "))[1]


def precision_for(code: str) -> Decimal:
    places = CURRENCY_PRECISION.get(code, 2)
    return Decimal("1") if places == 0 else Decimal("1").scaleb(-places)


def _parse_positive_decimal(raw) -> Decimal:
    if isinstance(raw, bool) or raw is None:
        raise ExchangeRateError("Invalid exchange-rate value.")
    try:
        rate = Decimal(str(raw))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ExchangeRateError("Invalid exchange-rate value.") from exc
    if not rate.is_finite() or rate <= 0:
        raise ExchangeRateError("Exchange rate must be a positive finite number.")
    return rate


def fetch_exchange_rates() -> dict[str, Decimal]:
    """Fetch and cache USD-based exchange rates for all supported currencies."""
    cached = cache.get(EXCHANGE_RATE_CACHE_KEY)
    if isinstance(cached, dict) and cached:
        return cached

    try:
        req = urllib.request.Request(EXCHANGE_RATE_API_URL, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=EXCHANGE_RATE_TIMEOUT) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError) as exc:
        raise ExchangeRateError("Exchange-rate service is currently unavailable.") from exc

    if not isinstance(payload, dict) or payload.get("result") != "success":
        raise ExchangeRateError("Invalid response from exchange-rate service.")

    raw_rates = payload.get("rates")
    if not isinstance(raw_rates, dict):
        raise ExchangeRateError("Missing exchange-rate data in service response.")

    parsed: dict[str, Decimal] = {}
    for code in CURRENCIES:
        if code in raw_rates:
            parsed[code] = _parse_positive_decimal(raw_rates[code])

    if not parsed:
        raise ExchangeRateError("No supported exchange rates returned by service.")

    cache.set(EXCHANGE_RATE_CACHE_KEY, parsed, EXCHANGE_RATE_CACHE_TTL)
    return parsed


def get_exchange_rate(
    from_currency: str,
    to_currency: str,
    *,
    rates: dict[str, Decimal] | None = None,
) -> Decimal:
    """Return exact Decimal multiplier to convert from `from_currency` to `to_currency`."""
    src = (from_currency or "").upper()
    dst = (to_currency or "").upper()
    if src not in CURRENCIES:
        raise ExchangeRateError(f"Unsupported currency: {from_currency}.")
    if dst not in CURRENCIES:
        raise ExchangeRateError(f"Unsupported currency: {to_currency}.")
    if src == dst:
        return Decimal("1")

    table = rates if rates is not None else fetch_exchange_rates()
    if src not in table or dst not in table:
        raise ExchangeRateError(f"Missing exchange rate for {src} to {dst}.")

    src_rate = _parse_positive_decimal(table[src])
    dst_rate = _parse_positive_decimal(table[dst])
    return dst_rate / src_rate


def convert_amount(
    value,
    from_currency: str,
    to_currency: str,
    *,
    rates: dict[str, Decimal] | None = None,
    quantize: bool = True,
) -> Decimal:
    """Convert `value` from its original currency to `to_currency` using Decimal arithmetic."""
    amount = Decimal(value or 0)
    src = (from_currency or "").upper()
    dst = (to_currency or "").upper()
    if src == dst:
        return amount.quantize(precision_for(dst), rounding=ROUND_HALF_UP) if quantize else amount
    rate = get_exchange_rate(src, dst, rates=rates)
    converted = amount * rate
    return converted.quantize(precision_for(dst), rounding=ROUND_HALF_UP) if quantize else converted


def try_convert(
    value,
    from_currency: str,
    to_currency: str,
    *,
    rates: dict[str, Decimal] | None = None,
    quantize: bool = True,
) -> tuple[Decimal, str]:
    """Convert amount if rates are available; otherwise keep value and its original currency."""
    src = (from_currency or "INR").upper()
    dst = (to_currency or src).upper()
    try:
        return convert_amount(value, src, dst, rates=rates, quantize=quantize), dst
    except ExchangeRateError:
        amount = Decimal(value or 0)
        return (amount.quantize(precision_for(src), rounding=ROUND_HALF_UP) if quantize else amount), src


def sum_converted(
    items,
    target_currency: str,
    *,
    rates: dict[str, Decimal] | None = None,
) -> tuple[Decimal, str, bool]:
    """Sum (amount, currency) pairs into `target_currency`.

    Returns (total, actual_currency, conversion_error). Never silently relabels unconverted
    amounts or adds raw values across different currencies.
    """
    dst = (target_currency or "INR").upper()
    rows = [(Decimal(amt or 0), (cur or "INR").upper()) for amt, cur in items]
    if not rows:
        return Decimal("0").quantize(precision_for(dst), rounding=ROUND_HALF_UP), dst, False

    unique = {cur for _, cur in rows}
    if len(unique) == 1:
        src = next(iter(unique))
        total = sum((amt for amt, _ in rows), Decimal("0"))
        if src == dst:
            return total.quantize(precision_for(dst), rounding=ROUND_HALF_UP), dst, False
        try:
            return convert_amount(total, src, dst, rates=rates), dst, False
        except ExchangeRateError:
            return total.quantize(precision_for(src), rounding=ROUND_HALF_UP), src, True

    table = rates if rates is not None else fetch_exchange_rates()
    total = sum((convert_amount(amt, cur, dst, rates=table, quantize=False) for amt, cur in rows), Decimal("0"))
    return total.quantize(precision_for(dst), rounding=ROUND_HALF_UP), dst, False


def _group_indian(integer_part: str) -> str:
    if len(integer_part) <= 3:
        return integer_part
    head, tail = integer_part[:-3], integer_part[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def format_amount(value, currency: str = "INR", *, signed: bool = False) -> str:
    q = precision_for(currency)
    value = Decimal(value or 0).quantize(q, rounding=ROUND_HALF_UP)
    negative = value < 0
    if q == Decimal("1"):
        whole = f"{int(abs(value))}"
        whole = _group_indian(whole) if currency == "INR" else f"{int(whole):,}"
        sign = "-" if negative else ("+" if signed and value > 0 else "")
        return f"{sign}{symbol_for(currency)}{whole}"
    whole, _, frac = f"{abs(value):.2f}".partition(".")
    whole = _group_indian(whole) if currency == "INR" else f"{int(whole):,}"
    sign = "-" if negative else ("+" if signed and value > 0 else "")
    return f"{sign}{symbol_for(currency)}{whole}.{frac}"


def format_converted_amount(
    value,
    from_currency: str,
    to_currency: str,
    *,
    signed: bool = False,
    rates: dict[str, Decimal] | None = None,
) -> str:
    amount, actual_currency = try_convert(value, from_currency, to_currency, rates=rates)
    return format_amount(amount, actual_currency, signed=signed)
