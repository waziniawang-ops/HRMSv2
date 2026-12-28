import datetime
from datetime import timezone as tz

import pytest
from django.utils import timezone

from apps.attendance.models import AttendanceRecord, FaceDescriptor
from apps.core_hr.models import OrgUnit
from apps.documents.models import DocCategory, DocPolicy
from apps.ess.models import ProfileChangeRequest
from apps.payroll.models import PayrollCalendar, PayrollRun, Payslip
from apps.workforce.models import AttendanceLog, LeaveBalance, LeaveType

pytestmark = pytest.mark.django_db
CHANGES = '/api/v1/ess/profile-changes/'


def results(response):
    assert response.status_code == 200, response.data
    return response.data['results']


# ── Leave ────────────────────────────────────────────────────────────────────

def test_staff_see_leave_types_and_only_their_own_balances(person):
    ali, bob = person('ali'), person('bob')
    kind = LeaveType.objects.create(code='AL', name='Annual')
    LeaveType.objects.create(code='OLD', name='Old', is_active=False)
    for who in (ali, bob):
        LeaveBalance.objects.create(
            employee=who.employee, leave_type=kind, year=timezone.localdate().year, entitled_days=14)
    assert [t['code'] for t in results(ali.get('/api/v1/workforce/leave-types/'))] == ['AL']
    assert ali.post('/api/v1/workforce/leave-types/', {'code': 'X', 'name': 'X'}).status_code == 403
    assert [b['employee'] for b in results(ali.get('/api/v1/workforce/leave-balances/'))] == [ali.employee.pk]
    assert len(ali.get('/api/v1/workforce/leave-balances/my_balances/').data) == 1


@pytest.mark.parametrize('end,days,field', [
    ('2026-03-01', '1', 'end_date'), ('2026-03-03', '500', 'days_requested'), ('2026-03-03', '0', 'days_requested'),
])
def test_impossible_leave_dates_are_refused(person, end, days, field):
    ali = person('ali')
    kind = LeaveType.objects.create(code='AL', name='Annual')
    refused = ali.post('/api/v1/workforce/leave-requests/', {
        'employee': str(ali.employee.pk), 'leave_type': str(kind.pk),
        'start_date': '2026-03-02', 'end_date': end, 'days_requested': days,
    })
    assert refused.status_code == 400
    assert field in refused.data


# ── Payslips ─────────────────────────────────────────────────────────────────

def test_staff_see_their_own_payslips_once_the_run_is_approved(person):
    ali, bob, hr = person('ali'), person('bob'), person('hr', 'HR_MAKER')
    calendar = PayrollCalendar.objects.create(name='M', created_by=hr.user)
    run = PayrollRun.objects.create(
        calendar=calendar, period_start='2026-01-01', period_end='2026-01-31', created_by=hr.user)
    for who in (ali, bob, hr):
        Payslip.objects.create(
            payroll_run=run, employee=who.employee, gross_pay=10, total_deductions=0, net_pay=10,
            payslip_date='2026-01-31')
    assert results(ali.get('/api/v1/payroll/payslips/')) == []
    for status in ('APPROVED', 'PAID'):
        PayrollRun.objects.update(status=status)
        assert [p['employee_number'] for p in results(ali.get('/api/v1/payroll/payslips/'))] == ['ali']
    assert len(results(hr.get('/api/v1/payroll/payslips/'))) == 3
    assert [p['employee_number'] for p in results(hr.get('/api/v1/payroll/payslips/my_payslips/'))] == ['hr']


# ── Profile changes ──────────────────────────────────────────────────────────

def test_approved_change_reaches_the_employee_record(person):
    ali, hr = person('ali'), person('hr', 'HR_CHECKER')
    asked = ali.post(CHANGES, {
        'employee': str(ali.employee.pk), 'field_name': 'phone', 'new_value': ' 8123456 ', 'old_value': 'made up',
    })
    assert asked.status_code == 201, asked.data
    assert (asked.data['old_value'], asked.data['field_label']) == ('', 'Phone')
    assert hr.post(f"{CHANGES}{asked.data['id']}/approve/").status_code == 200
    ali.employee.person.refresh_from_db()
    assert ali.employee.person.phone == '8123456'


@pytest.mark.parametrize('field,value,error', [
    ('email', 'boss@hrms.test', 'field_name'), ('user', '1', 'field_name'),
    ('date_of_birth', 'yesterday', 'new_value'), ('personal_email', 'nope', 'new_value'),
])
def test_change_must_be_a_known_field_and_a_valid_value(person, field, value, error):
    ali = person('ali')
    refused = ali.post(CHANGES, {'employee': str(ali.employee.pk), 'field_name': field, 'new_value': value})
    assert refused.status_code == 400
    assert error in refused.data


def test_older_request_that_cannot_be_applied_stays_pending(person):
    ali, hr = person('ali'), person('hr', 'HR_CHECKER')
    old = ProfileChangeRequest.objects.create(employee=ali.employee, field_name='bank', new_value='1')
    assert hr.post(f'{CHANGES}{old.pk}/approve/').status_code == 400
    old.refresh_from_db()
    assert old.status == 'PENDING'


# ── Policies, requests, lists ────────────────────────────────────────────────

def test_revised_policy_needs_acknowledging_again(person):
    ali = person('ali')
    policy = DocPolicy.objects.create(
        code='P', name='P', content='x', status='PUBLISHED', requires_acknowledgement=True, created_by=ali.user,
        category=DocCategory.objects.create(code='C', name='C'))
    url = '/api/v1/documents/policies/'
    assert len(ali.get(f'{url}pending_acknowledgements/').data) == 1
    assert ali.post(f'{url}{policy.pk}/acknowledge/').status_code == 201
    assert ali.get(f'{url}pending_acknowledgements/').data == []
    DocPolicy.objects.update(version='2.0')
    assert len(ali.get(f'{url}pending_acknowledgements/').data) == 1


def test_my_requests_is_paged_like_other_lists(person):
    assert results(person('ali').get('/api/v1/ess/ess-requests/my_requests/')) == []


def test_lists_honour_page_size(person):
    hr = person('hr', 'HR_MAKER')
    OrgUnit.objects.bulk_create(OrgUnit(code=f'U{i}', name=f'U{i}') for i in range(30))
    url = '/api/v1/core/org-units/'
    assert len(results(hr.get(url))) == 20
    assert len(results(hr.get(f'{url}?page_size=200'))) == 30


def test_profile_names_the_employee_record(person):
    ali = person('ali')
    assert ali.get('/api/v1/auth/profile/').data['employee_id'] == str(ali.employee.pk)
    assert person('svc', employee=False).get('/api/v1/auth/profile/').data['employee_id'] is None


# ── Kiosk ────────────────────────────────────────────────────────────────────

@pytest.fixture
def scan(person, monkeypatch):
    hr, ali = person('hr', 'HR_MAKER'), person('ali')
    token = hr.post('/api/v1/attendance/kiosk/activate/', {'name': 'Lobby'}).data['kiosk_token']
    face = {'employee': str(ali.employee.pk), 'descriptor': [0.1] * 128}
    assert hr.post('/api/v1/attendance/faces/', face, format='json').status_code == 201

    def at(moment):
        monkeypatch.setattr('django.utils.timezone.now', lambda: moment)
        return ali.post('/api/v1/attendance/verify/', {
            'kiosk_token': token, 'descriptor': [0.1] * 128}, format='json').data
    at.hr, at.ali, at.face = hr, ali, face
    return at


def test_early_punch_is_filed_under_the_local_day_and_reaches_workforce(scan):
    base = timezone.now().replace(hour=23, minute=30, second=0, microsecond=0) - datetime.timedelta(days=1)
    first = scan(base)  # 7:30 the next morning in Brunei
    assert (first['action'], first['check_in']) == ('CHECK_IN', '07:30 AM'), first
    record = AttendanceRecord.objects.get()
    assert record.date == base.astimezone(tz.utc).date() + datetime.timedelta(days=1)
    assert scan(base + datetime.timedelta(seconds=2))['action'] == 'ALREADY_CHECKED_IN'
    out = scan(base + datetime.timedelta(hours=9))
    assert (out['action'], out['check_out']) == ('CHECK_OUT', '04:30 PM')
    log = AttendanceLog.objects.get()
    assert (log.date, log.source, float(log.hours_worked)) == (record.date, 'BIOMETRIC', 9.0)


def test_kiosk_fills_gaps_in_a_typed_log_without_overwriting_it(scan):
    now = timezone.now()
    typed = now - datetime.timedelta(hours=1)
    AttendanceLog.objects.create(
        employee=scan.ali.employee, date=timezone.localdate(), clock_in=typed, source='MANUAL')
    scan(now)
    assert AttendanceLog.objects.get().clock_in == typed


def test_a_face_can_be_enrolled_again(scan):
    again = scan.hr.post('/api/v1/attendance/faces/', {**scan.face, 'descriptor': [0.2] * 128}, format='json')
    assert again.status_code == 201, again.data
    assert FaceDescriptor.objects.get().descriptor[0] == 0.2
