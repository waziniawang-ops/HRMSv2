"""Temporary lockout after repeated wrong passwords.

Counts LOGIN_FAILURE audit rows, so it works across processes without Redis,
and applies to every password login — the API and the Django admin alike.
"""
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.signals import user_login_failed
from django.core.exceptions import PermissionDenied
from django.dispatch import receiver
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.utils import log_action

LOGIN_OBJECT = 'Login'


def _key(username):
    return str(username or '').strip().lower()[:255]


def is_locked(username):
    from .models import CustomUser
    since = timezone.now() - timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
    last_login = CustomUser.objects.filter(
        username__iexact=_key(username)
    ).order_by('-last_login').values_list('last_login', flat=True).first()
    if last_login and last_login > since:
        since = last_login
    return AuditLog.objects.filter(
        object_type=LOGIN_OBJECT, object_id=_key(username),
        action=AuditLog.ACTION_LOGIN_FAILURE, created_at__gt=since,
    ).count() >= settings.LOGIN_MAX_FAILURES


class LockoutBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is not None and is_locked(username):
            raise PermissionDenied  # stops here; no other backend is tried
        return super().authenticate(request, username=username, password=password, **kwargs)


@receiver(user_login_failed)
def record_failure(sender, credentials, request=None, **kwargs):
    username = credentials.get('username')
    # Attempts made while locked don't extend the lock.
    if username and not is_locked(username):
        log_action(request, AuditLog.ACTION_LOGIN_FAILURE, LOGIN_OBJECT, _key(username), module='accounts')
