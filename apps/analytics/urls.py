from django.urls import path

from . import views

app_name = "analytics"
urlpatterns = [
    path("charts/", views.charts, name="charts"),
    path("charts/open/", views.open_analytics, name="open"),
    path("api/analytics/exchange/", views.exchange, name="exchange"),
    path("api/analytics/data/", views.data, name="data"),
]
