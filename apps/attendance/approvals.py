from apps.workflow.outcomes import register

from .models import AttendanceRecord

register('ATTENDANCE_CORRECTION_APPROVAL', AttendanceRecord, subject='employee')
