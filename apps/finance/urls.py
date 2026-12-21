from django.urls import path

from . import chatbot_views, forecast_views, views

app_name = "finance"
urlpatterns = [
    path("api/chatbot/", chatbot_views.chatbot_api, name="chatbot_api"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("forecasting/", forecast_views.forecasting_page, name="forecasting"),
    path("insights/", views.insights_page, name="insights"),
    path("expenses/", views.expense_list, name="expense_list"),
    path("expenses/add/", views.transaction_add, name="transaction_add"),
    path("expenses/<int:pk>/edit/", views.transaction_edit, name="transaction_edit"),
    path("expenses/<int:pk>/delete/", views.transaction_delete, name="transaction_delete"),
    path("expenses/categories/", views.category_list, name="category_list"),
    path("expenses/categories/add/", views.category_add, name="category_add"),
    path("expenses/categories/<int:pk>/edit/", views.category_edit, name="category_edit"),
    path("expenses/categories/<int:pk>/delete/", views.category_delete, name="category_delete"),
    path("budgets/", views.budget_list, name="budget_list"),
    path("budgets/add/", views.budget_add, name="budget_add"),
    path("budgets/<int:pk>/edit/", views.budget_edit, name="budget_edit"),
    path("budgets/<int:pk>/delete/", views.budget_delete, name="budget_delete"),
]
