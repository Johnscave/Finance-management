import secrets
from urllib.parse import urlparse

from django.conf import settings


class CSPMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response
        u = urlparse(settings.STREAMLIT_URL)
        self.streamlit_origin = f"{u.scheme}://{u.netloc}" if u.netloc else ""

    def __call__(self, request):
        request.csp_nonce = secrets.token_urlsafe(16)
        response = self.get_response(request)
        if not request.path.startswith("/admin/") and "Content-Security-Policy" not in response:
            response["Content-Security-Policy"] = "; ".join([
                "default-src 'self'",
                f"script-src 'self' 'nonce-{request.csp_nonce}'",
                "style-src 'self' 'unsafe-inline'",
                "img-src 'self' data:",
                "frame-src " + (self.streamlit_origin or "'none'"),
                "frame-ancestors 'none'",
                "base-uri 'self'",
                "object-src 'none'",
            ])
            response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response
