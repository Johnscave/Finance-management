from functools import wraps

from django.core.cache import cache
from django.http import HttpResponse, JsonResponse


def client_ip(request) -> str:
    return request.META.get("REMOTE_ADDR", "unknown")


def hit(key: str, limit: int, window: int) -> bool:
    cache.add(key, 0, window)
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, window)
        count = 1
    return count > limit


def ratelimit(scope: str, limit: int, window: int = 60, by: str = "user", api: bool = False):
    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            ident = request.user.pk if by == "user" and request.user.is_authenticated else client_ip(request)
            if hit(f"rl:{scope}:{ident}", limit, window):
                if api:
                    return JsonResponse({"error": "rate_limited"}, status=429)
                return HttpResponse("Too many requests — please wait a minute and try again.", status=429)
            return view(request, *args, **kwargs)
        return wrapper
    return deco
