from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = 'apps.accounts'
    label = 'accounts'
    verbose_name = 'Accounts & Authentication'

    def ready(self):
        from django.db import models
        from rest_framework.serializers import ModelSerializer
        from . import lockout  # noqa: F401 — connects the failed-login receiver
        from .uploads import SafeFileField
        ModelSerializer.serializer_field_mapping[models.FileField] = SafeFileField
