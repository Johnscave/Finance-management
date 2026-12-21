from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("allauth.urls")),  
    path("profile/", include("apps.accounts.urls")),
    path("settings/", RedirectView.as_view(pattern_name="accounts:settings")),
    path("notifications/", include("apps.notifications.urls")),
    path("", include("apps.finance.urls")),
    path("", include("apps.payments.urls")),
    path("", include("apps.reminders.urls")),
    path("", include("apps.analytics.urls")),
    path("", include("apps.reports.urls")),
    path("", include("apps.core.urls")),
]

if settings.DEBUG:  
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
