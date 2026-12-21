from django.urls import path

from . import views

app_name = "reminders"
urlpatterns = [
    path("reminders/", views.reminder_list, name="reminders"),
    path("reminders/add/", views.reminder_add, name="reminder_add"),
    path("reminders/<int:pk>/edit/", views.reminder_edit, name="reminder_edit"),
    path("reminders/<int:pk>/done/", views.reminder_done, name="reminder_done"),
    path("reminders/<int:pk>/delete/", views.reminder_delete, name="reminder_delete"),
]
