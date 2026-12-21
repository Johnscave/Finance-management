from django.urls import path

from . import views

app_name = "notifications"
urlpatterns = [
    path("api/recent/", views.recent, name="recent"),
    path("api/read/", views.mark_all_read, name="mark_all_read"),
]
