import datetime

import pytest

from apps.core_hr.models import Grade
from apps.payroll.models import PayrollCalendar, PayrollRun
from apps.workforce.models import HolidayCalendar, HolidayCalendarEntry, LeavePolicy, LeaveType

pytestmark = pytest.mark.django_db
HOLIDAYS = '/api/v1/workforce/holiday-entries/'
POLICIES = '/api/v1/workforce/leave-policies/'


@pytest.fixture
def hr(person):
    return person('hr', 'HR_MAKER')


def add(who, date, name='Holiday', **extra):
    return who.post(HOLIDAYS, {'date': date, 'name': name, **extra})


# ── Holidays ─────────────────────────────────────────────────────────────────

def test_the_calendar_is_made_once_per_year(hr):
    for date in ('2027-01-01', '2027-02-23', '2028-01-01'):
        assert add(hr, date).status_code == 201
    assert list(HolidayCalendar.objects.order_by('year').values_list('year', 'country')) == [
        (2027, 'Brunei'), (2028, 'Brunei')]


def test_an_existing_calendar_is_used(hr):
    old = HolidayCalendar.objects.create(name='BN', year=2027, country='Brunei Darussalam')
    assert add(hr, '2027-01-01').data['calendar'] == old.pk
    old.is_active = False
    old.save()
    assert add(hr, '2027-02-23').status_code == 400


def test_a_date_is_a_holiday_once(hr):
    first = add(hr, '2027-01-01', 'New Year').data
    again = add(hr, '2027-01-01', 'Other')
    assert again.status_code == 400 and 'New Year' in str(again.data)
    assert hr.patch(f"{HOLIDAYS}{first['id']}/", {'name': "New Year's Day"}).status_code == 200


def test_moving_a_holiday_to_another_year_moves_its_calendar(hr):
    first = add(hr, '2027-01-01').data
    moved = hr.patch(f"{HOLIDAYS}{first['id']}/", {'date': '2028-01-01'})
    assert moved.status_code == 200
    assert HolidayCalendarEntry.objects.get().calendar.year == 2028


def test_staff_can_see_holidays_but_not_change_them(hr, person):
    ali = person('ali')
    entry = add(hr, '2027-01-01').data
    abroad = HolidayCalendar.objects.create(name='MY', year=2027, country='Malaysia')
    HolidayCalendarEntry.objects.create(calendar=abroad, date='2027-08-31', name='Merdeka')
    for query in ('', f'?calendar={abroad.pk}'):
        assert 'Merdeka' not in str(ali.get(HOLIDAYS + query).data)
    assert [h['date'] for h in ali.get(f'{HOLIDAYS}?calendar__year=2027').data['results']] == ['2027-01-01']
    assert hr.get(f'{HOLIDAYS}?calendar={abroad.pk}').data['count'] == 1
    assert add(ali, '2027-02-23').status_code == 403
    assert ali.patch(f"{HOLIDAYS}{entry['id']}/", {'name': 'x'}).status_code == 403
    assert ali.delete(f"{HOLIDAYS}{entry['id']}/").status_code == 403


def test_changing_a_holiday_asks_for_a_new_calculation(hr):
    calendar = PayrollCalendar.objects.create(code='M', name='Monthly', created_by=hr.user)

    def run(month, status='PROCESSING'):
        return PayrollRun.objects.create(
            calendar=calendar, period_start=datetime.date(2027, month, 1), period_end=datetime.date(2027, month, 28),
            status=status, calculation_notes={'problems': [], 'warnings': [], 'stale': False})

    def stale():
        found = [r.period_start.month for r in PayrollRun.objects.all() if r.calculation_notes['stale']]
        for r in PayrollRun.objects.all():
            r.calculation_notes['stale'] = False
            r.save()
        return sorted(found)

    run(1), run(2), run(3, 'APPROVED')
    entry = add(hr, '2027-01-04').data
    assert stale() == [1]
    hr.patch(f"{HOLIDAYS}{entry['id']}/", {'date': '2027-02-04'})
    assert stale() == [1, 2]
    hr.delete(f"{HOLIDAYS}{entry['id']}/")
    assert stale() == [2]
    add(hr, '2027-03-04')
    assert stale() == []


# ── Leave policies ───────────────────────────────────────────────────────────

@pytest.fixture
def annual(db):
    return LeaveType.objects.create(code='AL', name='Annual', days_per_year=10)


def test_policies_show_how_many_staff_they_cover(hr, person, annual):
    grade = Grade.objects.create(grade_code='G1', grade_name='Senior')
    ali, _, left = person('ali'), person('siti'), person('left')
    ali.employee.grade = grade
    ali.employee.save()
    left.employee.employment_status = 'RESIGNED'
    left.employee.save()
    for body in ({'days_entitled': 14}, {'days_entitled': 20, 'grade': str(grade.pk)}):
        assert hr.post(POLICIES, {'leave_type': str(annual.pk), **body}, format='json').status_code == 201
    found = {float(p['days_entitled']): p['people'] for p in hr.get(POLICIES).data['results']}
    assert found == {14: 2, 20: 1}


def test_two_active_policies_cannot_cover_the_same_staff(hr, annual):
    body = {'leave_type': str(annual.pk), 'days_entitled': 14}
    first = hr.post(POLICIES, body, format='json').data
    assert hr.post(POLICIES, {**body, 'days_entitled': 16}, format='json').status_code == 400
    assert hr.post(POLICIES, {**body, 'min_service_months': 24}, format='json').status_code == 201
    spare = hr.post(POLICIES, {**body, 'is_active': False}, format='json')
    assert spare.status_code == 201
    assert hr.patch(f"{POLICIES}{spare.data['id']}/", {'is_active': True}, format='json').status_code == 400
    assert hr.patch(f"{POLICIES}{first['id']}/", {'days_entitled': 15}, format='json').status_code == 200


def test_policy_figures_are_checked_and_staff_are_kept_out(hr, person, annual):
    for bad in ({'days_entitled': -1}, {'days_entitled': 400}, {'days_entitled': 5, 'max_carry_forward': -1}):
        assert hr.post(POLICIES, {'leave_type': str(annual.pk), **bad}, format='json').status_code == 400
    assert person('ali').get(POLICIES).status_code == 403
    assert not LeavePolicy.objects.exists()
