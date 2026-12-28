"""Copies kiosk and HR attendance records into the Workforce attendance log."""
from apps.workforce.models import AttendanceLog


def sync_attendance_log(record):
    log, created = AttendanceLog.objects.get_or_create(
        employee=record.employee, date=record.date,
        defaults={'source': AttendanceLog.SOURCE_BIOMETRIC if record.method == record.METHOD_FACE
                  else AttendanceLog.SOURCE_MANUAL},
    )
    # A log somebody typed in keeps its times; only the gaps are filled.
    typed_in = not created and log.source == AttendanceLog.SOURCE_MANUAL and record.method == record.METHOD_FACE
    if not typed_in or log.clock_in is None:
        log.clock_in = record.check_in
    if not typed_in or log.clock_out is None:
        log.clock_out = record.check_out
    log.hours_worked = None
    log.compute_hours()
    log.save()
