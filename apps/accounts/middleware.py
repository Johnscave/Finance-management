from .services import get_active_finance_profile


class ActiveFinanceProfileMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.finance_profile = None
        if request.user.is_authenticated:
            request.finance_profile = get_active_finance_profile(request.user)
        return self.get_response(request)
