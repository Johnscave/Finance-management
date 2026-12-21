from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import FinanceProfile, Profile, User


@admin.register(User)
class FinoraUserAdmin(UserAdmin):
    ordering = ("email",)
    list_display = ("email", "first_name", "is_staff", "date_joined")
    search_fields = ("email", "first_name")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal", {"fields": ("first_name", "last_name")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("email", "password1", "password2")}),)


admin.site.register(Profile)
admin.site.register(FinanceProfile)
