"""Settings for the automatic tests: no Redis, no real email, nothing kept on disk."""
import tempfile

from .base import *

CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
SESSION_ENGINE = 'django.contrib.sessions.backends.db'
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
MEDIA_ROOT = tempfile.mkdtemp(prefix='hrms-test-media-')

# Real password hashing is slow on purpose; the tests create hundreds of users.
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
