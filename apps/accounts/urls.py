from django.urls import path

from . import settings_views, views

app_name = "accounts"
urlpatterns = [
    path("", views.profile, name="profile"),
    path("finance-profiles/new/", views.finance_profile_create, name="fp_create"),
    path("finance-profiles/<int:pk>/update/", views.finance_profile_update, name="fp_update"),
    path("finance-profiles/<int:pk>/switch/", views.finance_profile_switch, name="fp_switch"),
    path("finance-profiles/<int:pk>/delete/", views.finance_profile_delete, name="fp_delete"),
    path("settings/", settings_views.settings_page, name="settings"),
    path("settings/export/", settings_views.export_data, name="export_data"),
    path("theme/", views.set_theme, name="set_theme"),
    path("hints/dismiss/", views.dismiss_hint, name="dismiss_hint"),
]
