import json

import pytest
from django.apps import apps as django_apps

from apps.core_hr.models import SystemSetting
from apps.workforce.models import HolidayCalendar, HolidayCalendarEntry, LeaveRequest, LeaveType

pytestmark = pytest.mark.django_db
LEAVE = '/api/v1/workforce/leave-requests/'
ON_DAY = '/api/v1/workforce/holiday-entries/leave_on_day/'

# 2027-02-19 is a Friday; National Day, 2027-02-23, is a Tuesday.
FRI, MON, WED = '2027-02-19', '2027-02-22', '2027-02-24'


@pytest.fixture
def annual(db):
    return LeaveType.objects.create(code='AL', name='Annual')


@pytest.fixture
def national_day(db):
    calendar = HolidayCalendar.objects.create(name='BN', year=2027, country='Brunei')
    return HolidayCalendarEntry.objects.create(calendar=calendar, date='2027-02-23', name='National Day')


@pytest.fixture
def ali(person):
    return person('ali')


@pytest.fixture
def hr(person):
    return person('hr', 'HR_MAKER')


def count(who, kind, start, end):
    got = who.get(f'{LEAVE}count_days/', {'leave_type': str(kind.pk), 'start_date': start, 'end_date': end})
    assert got.status_code == 200, got.data
    return float(got.data['days']), [h['name'] for h in got.data['holidays']]


def ask(who, kind, start, end, days=None, employee=None):
    body = {'employee': str((employee or who).employee.pk), 'leave_type': str(kind.pk),
            'start_date': start, 'end_date': end}
    return who.post(LEAVE, body if days is None else {**body, 'days_requested': days}, format='json')


def test_weekends_and_holidays_are_left_out(ali, annual, national_day):
    assert count(ali, annual, FRI, WED) == (3, ['National Day'])
    national_day.holiday_type = 'RESTRICTED'
    national_day.save()
    assert count(ali, annual, FRI, WED) == (4, [])


def test_a_holiday_on_a_day_off_changes_nothing(ali, annual, national_day):
    national_day.date = '2027-02-21'
    national_day.save()
    assert count(ali, annual, FRI, WED) == (4, [])


def test_some_leave_counts_every_day(ali, annual, national_day):
    annual.counts_every_day = True
    annual.save()
    assert count(ali, annual, FRI, WED) == (6, [])


def test_holidays_count_in_unpaid_leave(ali, annual, national_day):
    annual.is_paid = False
    annual.save()
    assert count(ali, annual, FRI, WED) == (4, [])


def test_the_work_week_setting_is_used(ali, annual):
    SystemSetting.objects.create(key='PAYROLL_WORK_WEEK', value=json.dumps(['FULL'] * 4 + ['REST', 'HALF', 'OFF']))
    assert count(ali, annual, FRI, MON) == (1.5, [])


def test_dates_are_checked(ali, annual):
    for start, end in ((WED, FRI), ('0001-01-01', '9999-12-31'), ('', FRI)):
        bad = ali.get(f'{LEAVE}count_days/', {'leave_type': str(annual.pk), 'start_date': start, 'end_date': end})
        assert bad.status_code == 400
        assert ask(ali, annual, start, end).status_code == 400


def test_staff_get_the_counted_days_or_half_a_day_less(ali, annual, national_day):
    made = ask(ali, annual, FRI, WED)
    assert float(made.data['days_requested']) == 3
    url = f"{LEAVE}{made.data['id']}/"
    assert ali.patch(url, {'days_requested': 2.5}, format='json').status_code == 200
    for wrong in (1, 2, 3.5, 4, 0, -1):
        assert ali.patch(url, {'days_requested': wrong}, format='json').status_code == 400
    moved = ali.patch(url, {'end_date': MON}, format='json')
    assert float(moved.data['days_requested']) == 2
    nothing = ask(ali, annual, '2027-03-06', '2027-03-07')
    assert nothing.status_code == 400 and 'shifts' in str(nothing.data)


def test_hr_sets_other_days_for_others_but_not_themselves(hr, ali, annual):
    weekend = ('2027-03-06', '2027-03-07')
    shift = ask(hr, annual, *weekend, days=2, employee=ali)
    assert shift.status_code == 201
    assert ask(hr, annual, *weekend, days=3, employee=ali).status_code == 400
    assert ask(hr, annual, *weekend, days=2).status_code == 400
    # The employee can still correct the reason without losing them.
    url = f"{LEAVE}{shift.data['id']}/"
    assert ali.patch(url, {'reason': 'Family'}, format='json').status_code == 200
    assert LeaveRequest.objects.get(pk=shift.data['id']).days_requested == 2


def test_hr_sees_whose_leave_a_new_holiday_affects(hr, ali, annual):
    ask(ali, annual, FRI, WED)
    assert [r['employee_name'] for r in hr.get(ON_DAY, {'date': '2027-02-23'}).data] == ['ali']
    for day in ('2027-02-21', '2027-03-01'):
        assert hr.get(ON_DAY, {'date': day}).data == []
    assert hr.get(ON_DAY, {'date': 'x'}).status_code == 400
    assert ali.get(ON_DAY, {'date': '2027-02-23'}).status_code == 403


def test_the_update_marks_maternity_leave(annual):
    import importlib
    maternity = LeaveType.objects.create(code='ML', name='Maternity Leave')
    importlib.import_module(
        'apps.workforce.migrations.0005_leavetype_counts_every_day').maternity_counts_every_day(django_apps, None)
    maternity.refresh_from_db()
    annual.refresh_from_db()
    assert (maternity.counts_every_day, annual.counts_every_day) == (True, False)
