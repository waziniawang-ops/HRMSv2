import math
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet
from apps.audit.mixins import AuditMixin

from apps.accounts.permissions import IsHRStaff
from apps.audit.utils import log_action
from apps.core_hr.models import SystemSetting
from apps.workflow.actions import approve_record, reject_record, submit_record
from .sync import sync_attendance_log
from .models import FaceDescriptor, AttendanceRecord
from .serializers import FaceDescriptorSerializer, AttendanceRecordSerializer


class FaceDescriptorViewSet(AuditMixin, ModelViewSet):
    queryset = FaceDescriptor.objects.select_related('employee__person', 'enrolled_by').order_by('employee__employee_number')
    serializer_class = FaceDescriptorSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['employee']
    http_method_names = ['get', 'post', 'delete', 'head', 'options']


class AttendanceRecordViewSet(AuditMixin, ModelViewSet):
    queryset = AttendanceRecord.objects.select_related('employee__person').order_by('-date', '-check_in')
    serializer_class = AttendanceRecordSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['employee', 'date', 'method']
    search_fields = ['employee__person__legal_name', 'employee__employee_number']

    def perform_create(self, serializer):
        super().perform_create(serializer)
        sync_attendance_log(serializer.instance)

    def perform_update(self, serializer):
        super().perform_update(serializer)
        sync_attendance_log(serializer.instance)

    @action(detail=True, methods=['post'])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'ATTENDANCE_CORRECTION_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_approve(self, request, pk=None):
        obj = self.get_object()
        return approve_record(request, 'ATTENDANCE_CORRECTION_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_reject(self, request, pk=None):
        obj = self.get_object()
        return reject_record(request, 'ATTENDANCE_CORRECTION_APPROVAL', obj)


KIOSK_SALT = 'attendance.kiosk'
KIOSK_VERSION_KEY = 'KIOSK_TOKEN_VERSION'


def _kiosk_version():
    return SystemSetting.objects.filter(key=KIOSK_VERSION_KEY).values_list('value', flat=True).first() or '1'


def _is_trusted_kiosk(token):
    try:
        claims = signing.loads(token or '', salt=KIOSK_SALT, max_age=settings.KIOSK_TOKEN_DAYS * 86400)
    except signing.BadSignature:
        return False
    return claims.get('v') == _kiosk_version()


class KioskActivateView(APIView):
    """HR signs in on the kiosk device once and exchanges that for a token that
    can do nothing but record attendance."""
    permission_classes = [IsHRStaff]

    def post(self, request):
        device = str(request.data.get('device') or 'Kiosk')[:100]
        token = signing.dumps({'v': _kiosk_version(), 'device': device}, salt=KIOSK_SALT)
        log_action(request, 'KIOSK_ACTIVATED', 'Kiosk', device, module='attendance')
        return Response({'kiosk_token': token}, status=status.HTTP_201_CREATED)


class KioskRevokeAllView(APIView):
    """Lost or replaced device: every kiosk must be activated again."""
    permission_classes = [IsHRStaff]

    def post(self, request):
        SystemSetting.objects.update_or_create(
            key=KIOSK_VERSION_KEY,
            defaults={
                'value': str(int(_kiosk_version()) + 1), 'updated_by': request.user,
                'description': 'Raising this signs out every attendance kiosk',
            },
        )
        log_action(request, 'KIOSKS_REVOKED', 'Kiosk', module='attendance')
        return Response({'detail': 'All kiosks must be activated again.'})


class FaceVerifyView(APIView):
    """
    Kiosk endpoint — the device proves itself with the token from
    KioskActivateView (sent in the body, so no extra CORS header is needed).
    Accepts a 128-float face descriptor, finds the closest enrolled employee,
    and records check-in or check-out for today.
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'kiosk'

    def post(self, request):
        if not _is_trusted_kiosk(request.data.get('kiosk_token')):
            return Response(
                {'detail': 'This device is not an activated kiosk.', 'code': 'kiosk_not_activated'},
                status=status.HTTP_403_FORBIDDEN,
            )
        descriptor = request.data.get('descriptor')
        if not isinstance(descriptor, list) or len(descriptor) != 128 or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in descriptor
        ):
            return Response({'error': 'Invalid descriptor — expected list of 128 floats.'}, status=status.HTTP_400_BAD_REQUEST)

        face_match, distance = FaceDescriptor.find_best_match(descriptor)
        if face_match is None:
            return Response({'match': False, 'message': 'Face not recognised.'}, status=status.HTTP_200_OK)

        employee = face_match.employee
        today = timezone.localdate()
        now = timezone.now()

        with transaction.atomic():
            AttendanceRecord.objects.get_or_create(
                employee=employee, date=today, defaults={'method': AttendanceRecord.METHOD_FACE},
            )
            # Locked, so two scans at the same moment are handled one after the other.
            record = AttendanceRecord.objects.select_for_update().get(employee=employee, date=today)
            if record.check_in is None:
                record.check_in = now
                action = 'CHECK_IN'
            elif record.check_out is not None:
                action = 'ALREADY_COMPLETE'
            elif now - record.check_in < timedelta(minutes=settings.KIOSK_RESCAN_MINUTES):
                # Still standing at the kiosk, not leaving for the day.
                action = 'ALREADY_CHECKED_IN'
            else:
                record.check_out = now
                action = 'CHECK_OUT'
            if action in ('CHECK_IN', 'CHECK_OUT'):
                record.save()
                sync_attendance_log(record)

        def clock(moment):
            return timezone.localtime(moment).strftime('%I:%M %p') if moment else None

        check_in_str, check_out_str = clock(record.check_in), clock(record.check_out)

        return Response({
            'match': True,
            'employee_name': employee.full_name,
            'employee_number': employee.employee_number,
            'action': action,
            'check_in': check_in_str,
            'check_out': check_out_str,
        })
