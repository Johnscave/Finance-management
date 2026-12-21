import os
import uuid

from django.conf import settings
from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.db import models

from .currencies import CURRENCY_CHOICES
from .validators import validate_profile_photo


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email, password, **extra):
        if not email:
            raise ValueError("Email is required.")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)  
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        return self._create(email, password, **extra)


class User(AbstractUser):

    username = None
    email = models.EmailField("email address", unique=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []
    objects = UserManager()

    @property
    def display_name(self) -> str:
        return (self.first_name or self.email.split("@")[0]).strip()

    def __str__(self):
        return self.email


def profile_photo_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"
    return f"profiles/{instance.user_id}/{uuid.uuid4().hex}{ext}"  


class FinanceProfile(models.Model):

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="finance_profiles")
    name = models.CharField(max_length=60)
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default="INR")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "name"], name="uniq_financeprofile_user_name")]
        indexes = [models.Index(fields=["user", "created_at"])]

    def __str__(self):
        return f"{self.name} ({self.user})"


class Profile(models.Model):
    THEME_CHOICES = [("system", "System"), ("light", "Light"), ("dark", "Dark")]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    photo = models.ImageField(upload_to=profile_photo_path, blank=True, validators=[validate_profile_photo])
    default_currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default="INR")
    theme = models.CharField(max_length=6, choices=THEME_CHOICES, default="system")
    dismissed_hints = models.JSONField(default=list, blank=True)
    active_finance_profile = models.ForeignKey(FinanceProfile, null=True, blank=True,
                                               on_delete=models.SET_NULL, related_name="+")

    def __str__(self):
        return f"Profile<{self.user}>"
