"""One upload policy for every FileField exposed through a ModelSerializer
(registered in AccountsConfig.ready), so new endpoints are covered by default."""
import os

from django.conf import settings
from rest_framework import serializers

_OLE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
# MIME type -> (extensions, leading bytes). Content is checked, not just the name.
_SIGNATURES = {
    'application/pdf': (('.pdf',), b'%PDF-'),
    'image/jpeg': (('.jpg', '.jpeg'), b'\xff\xd8\xff'),
    'image/png': (('.png',), b'\x89PNG\r\n\x1a\n'),
    'application/msword': (('.doc',), _OLE),
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document': (('.docx',), b'PK\x03\x04'),
}


class SafeFileField(serializers.FileField):
    def to_internal_value(self, data):
        upload = super().to_internal_value(data)
        if upload.size > settings.MAX_UPLOAD_SIZE:
            limit = settings.MAX_UPLOAD_SIZE // (1024 * 1024)
            raise serializers.ValidationError(f'File is too large. The limit is {limit} MB.')
        extension = os.path.splitext(upload.name)[1].lower()
        head = upload.read(16)
        upload.seek(0)
        for mime in settings.ALLOWED_DOCUMENT_TYPES:
            extensions, magic = _SIGNATURES[mime]
            if extension in extensions and head.startswith(magic):
                return upload
        raise serializers.ValidationError('Only PDF, Word, JPG and PNG files are accepted.')
