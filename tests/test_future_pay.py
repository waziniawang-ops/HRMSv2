from datetime import timedelta

import pytest
from django.utils import timezone

from apps.compensation.approvals import _approve_package, _package_details
from apps.compensation.models import EmployeePackage
from apps.payroll.calculation import _package_on

pytestmark = pytest.mark.django_db
SALARIES = '/api/v1/compensation/employee-salaries/'
PACKAGES = '/api/v1/compensation/employee-packages/'
TODAY = timezone.localdate()


@pytest.fixture
def hr(person):
    return person('hr', 'HR_MAKER', employee=False)


@pytest.fixture
def ali(person):
    return person('ali').employee


@pytest.fixture
def approve(hr, ali):
    """approve(3000, days=60): a package starting in 60 days, approved now."""
    def make(total, days, **extra):
        package = EmployeePackage.objects.create(
            employee=ali, effective_date=TODAY + timedelta(days=days), total_ctc=total, created_by=hr.user, **extra)
        _approve_package(package, hr.user, '')
        return package
    return make


def paid(ali, days):
    """What payroll pays on a day, checked against the query the screens use."""
    day = TODAY + timedelta(days=days)
    rows = EmployeePackage.objects.filter(employee=ali)
    by_payroll = _package_on(list(rows.approved().order_by('-effective_date', 'status', '-approved_at')), day)
    assert by_payroll == rows.in_effect(day).first()
    return int(by_payroll.total_ctc) if by_payroll else None


def salary(hr):
    row = hr.get(SALARIES).data['results'][0]
    return tuple(int(float(row[k])) if row[k] else None for k in ('current_salary', 'next_salary')) + (
        row['next_effective_date'],)


def stages(hr):
    return {int(float(p['total_ctc'])): p['stage'] for p in hr.get(PACKAGES).data['results']}


def test_a_rise_shows_from_its_start_date(hr, ali, approve):
    approve(2500, -300)
    assert salary(hr) == (2500, None, None)
    approve(3000, 60)
    assert salary(hr) == (2500, 3000, (TODAY + timedelta(days=60)).isoformat())
    assert stages(hr) == {2500: 'ACTIVE', 3000: 'SCHEDULED'}
    assert [paid(ali, d) for d in (0, 59, 60)] == [2500, 2500, 3000]


def test_it_takes_over_on_the_day(hr, ali, approve, monkeypatch):
    approve(2500, -300)
    approve(3000, 60)
    monkeypatch.setattr(timezone, 'localdate', lambda *a: TODAY + timedelta(days=60))
    assert salary(hr) == (3000, None, None)
    assert stages(hr) == {2500: 'SUPERSEDED', 3000: 'ACTIVE'}


def test_a_rise_from_today_and_a_first_package(hr, approve):
    approve(2000, 10)
    assert salary(hr)[:2] == (None, 2000)
    approve(2500, 0)
    assert salary(hr)[:2] == (2500, 2000)


def test_an_earlier_rise_does_not_cancel_a_later_one(hr, ali, approve):
    approve(2500, -300)
    approve(3500, 90)
    approve(3000, 30)
    assert [paid(ali, d) for d in (0, 29, 30, 89, 90, 500)] == [2500, 2500, 3000, 3000, 3500, 3500]
    assert stages(hr) == {2500: 'ACTIVE', 3000: 'SCHEDULED', 3500: 'SCHEDULED'}
    assert salary(hr)[:2] == (2500, 3000)
    # One that already started goes under both of them.
    approve(2600, -5)
    assert [paid(ali, d) for d in (-6, -5, 29, 30, 90)] == [2500, 2600, 2600, 3000, 3500]


def test_the_same_start_date_replaces(hr, ali, approve):
    approve(2500, -300)
    approve(9999, 60)
    approve(3000, 60)
    assert [paid(ali, d) for d in (59, 60, 500)] == [2500, 3000, 3000]
    assert stages(hr) == {2500: 'ACTIVE', 9999: 'SUPERSEDED', 3000: 'SCHEDULED'}
    assert salary(hr)[:2] == (2500, 3000)


def test_an_end_date_is_kept(ali, approve):
    approve(2500, -300, valid_to=TODAY + timedelta(days=10))
    approve(3000, 30)
    assert [paid(ali, d) for d in (10, 11, 29, 30)] == [2500, None, None, 3000]


def test_filter_by_stage(hr, approve):
    approve(2500, -300)
    approve(3000, 60)
    for stage, total in (('ACTIVE', '2500.00'), ('SCHEDULED', '3000.00')):
        assert [p['total_ctc'] for p in hr.get(PACKAGES, {'stage': stage}).data['results']] == [total]
    assert hr.get(PACKAGES, {'stage': 'DRAFT'}).data['count'] == 0


def test_the_approver_sees_what_is_paid_now_and_what_is_planned(hr, ali, approve):
    approve(2500, -300)
    approve(3500, 90)
    new = EmployeePackage.objects.create(employee=ali, effective_date=TODAY + timedelta(days=30), total_ctc=3000,
                                         created_by=hr.user)
    shown = dict(_package_details(new))
    assert shown['Current monthly total'] == 'BND 2,500.00'
    assert shown[f'Already approved from {TODAY + timedelta(days=90):%d %b %Y}'] == 'BND 3,500.00'
