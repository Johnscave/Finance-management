from django.urls import path

from . import views

app_name = "payments"
urlpatterns = [
    path("payments/", views.payment_list, name="regular_payments"),
    path("payments/add/", views.payment_add, name="payment_add"),
    path("payments/<int:pk>/edit/", views.payment_edit, name="payment_edit"),
    path("payments/<int:pk>/delete/", views.payment_delete, name="payment_delete"),
    path("payments/<int:pk>/paid/", views.payment_mark_paid, name="payment_paid"),
]
