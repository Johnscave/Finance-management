from django.contrib import admin

from .models import Budget, Category, Transaction

admin.site.register(Category)
admin.site.register(Budget)


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("date", "user", "kind", "category", "amount")
    list_filter = ("kind",)
