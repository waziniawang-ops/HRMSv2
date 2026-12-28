import pytest

from apps.audit.models import AuditLog
from apps.notification.models import Notification
from apps.payroll.models import BankDetailChange, EmployeePayrollProfile, PayrollCalendar

pytestmark = pytest.mark.django_db
PROFILES = '/api/v1/payroll/payroll-employee-profiles/'
CHANGES = '/api/v1/payroll/bank-detail-changes/'
NEW = {'bank_name': 'BIBD', 'bank_account_number': '00112233', 'bank_code': ''}


@pytest.fixture
def calendar():
    return PayrollCalendar.objects.create(code='M', name='Monthly')


@pytest.fixture
def people(person):
    return {'ali': person('ali'), 'officer': person('officer', 'PAYROLL_OFFICER'), 'maker': person('maker', 'HR_MAKER'),
            'checker': person('checker', 'HR_CHECKER'), 'admin': person('admin', 'HR_ADMIN'),
            'root': person('root', 'SYSTEM_ADMIN')}


@pytest.fixture
def profile(people, calendar):
    return EmployeePayrollProfile.objects.create(
        employee=people['ali'].employee, calendar=calendar, bank_name='Baiduri', bank_account_number='999888')


def in_use(profile):
    profile.refresh_from_db()
    return profile.bank_name, profile.bank_account_number


def ask(who, profile, **values):
    r = who.patch(f'{PROFILES}{profile.pk}/', {**NEW, **values}, format='json')
    assert r.status_code == 200, r.data
    return r.data['pending_bank_change']


def test_a_change_waits_for_someone_else(people, profile):
    change = ask(people['admin'], profile)
    assert in_use(profile) == ('Baiduri', '999888')
    assert change['can_approve'] is False
    for name, code in (('admin', 403), ('officer', 403), ('maker', 403), ('ali', 403)):
        assert people[name].post(f"{CHANGES}{change['id']}/approve/").status_code == code, name
    assert in_use(profile) == ('Baiduri', '999888')

    done = people['checker'].post(f"{CHANGES}{change['id']}/approve/")
    assert done.status_code == 200, done.data
    assert in_use(profile) == ('BIBD', '00112233')
    assert done.data['previous']['bank_account_number'] == '999888'
    assert people['root'].post(f"{CHANGES}{change['id']}/approve/").status_code == 400
    log = AuditLog.objects.get(object_type='BankDetailChange', action='APPROVE')
    assert (log.before_json['bank_name'], log.after_json['bank_name']) == ('Baiduri', 'BIBD')


@pytest.mark.parametrize('role', ['admin', 'root'])
def test_no_role_can_do_both(people, profile, role):
    change = ask(people[role], profile)
    assert people[role].post(f"{CHANGES}{change['id']}/approve/").status_code == 403


def test_nobody_approves_their_own_account(people, calendar):
    mine = EmployeePayrollProfile.objects.create(employee=people['checker'].employee, calendar=calendar,
                                                 bank_name='B', bank_account_number='1')
    change = ask(people['officer'], mine)
    assert people['checker'].get(f'{PROFILES}{mine.pk}/').data['pending_bank_change']['can_approve'] is False
    assert people['checker'].post(f"{CHANGES}{change['id']}/approve/").status_code == 403


def test_a_new_profile_has_no_account_until_approved(people, calendar):
    body = {'employee': str(people['ali'].employee.pk), 'calendar': str(calendar.pk), 'pension_scheme': 'SPK', **NEW}
    assert people['officer'].post(PROFILES, {**body, 'bank_account_number': ''}, format='json').status_code == 400
    made = people['officer'].post(PROFILES, body, format='json')
    assert made.status_code == 201, made.data
    assert made.data['bank_account_number'] == ''
    change = made.data['pending_bank_change']
    assert people['checker'].post(f"{CHANGES}{change['id']}/approve/").status_code == 200
    assert in_use(EmployeePayrollProfile.objects.get()) == ('BIBD', '00112233')


def test_other_edits_save_at_once(people, profile):
    def edit(**values):
        r = people['officer'].patch(f'{PROFILES}{profile.pk}/', values, format='json')
        assert r.status_code == 200, r.data
        return r.data
    assert edit(pension_scheme='SPK', bank_name='Baiduri', bank_account_number='999888')['pending_bank_change'] is None
    first = ask(people['officer'], profile)
    # Resending either the used or the waiting details leaves the request alone.
    assert edit(pension_scheme='NONE', **NEW)['pending_bank_change']['id'] == first['id']
    assert edit(bank_name='Baiduri', bank_account_number='999888')['pending_bank_change']['id'] == first['id']
    profile.refresh_from_db()
    assert profile.pension_scheme == 'NONE'


def test_a_newer_request_replaces_the_one_waiting(people, profile):
    first = ask(people['admin'], profile)
    second = ask(people['officer'], profile, bank_account_number='777')
    assert people['checker'].post(f"{CHANGES}{first['id']}/approve/").status_code == 400
    assert people['checker'].get(f'{CHANGES}?status=PENDING').data['count'] == 1
    # Whoever changed it last can't approve it, even if someone else asked first.
    assert people['officer'].post(f"{CHANGES}{second['id']}/approve/").status_code == 403
    assert people['admin'].post(f"{CHANGES}{second['id']}/approve/").status_code == 200
    assert in_use(profile) == ('BIBD', '777')


def test_reject_and_cancel(people, profile):
    change = ask(people['officer'], profile)
    url = f"{CHANGES}{change['id']}/"
    assert people['checker'].post(f'{url}reject/').status_code == 400   # needs a reason
    assert people['maker'].post(f'{url}reject/', {'comment': 'no'}).status_code == 403
    assert people['checker'].post(f'{url}cancel/').status_code == 403   # only the requester
    assert people['checker'].post(f'{url}reject/', {'comment': 'Wrong branch'}).status_code == 200
    assert 'Wrong branch' in Notification.objects.get(recipient=people['officer'].user).body

    again = ask(people['officer'], profile)
    assert people['officer'].post(f"{CHANGES}{again['id']}/cancel/").status_code == 200
    assert in_use(profile) == ('Baiduri', '999888')
    assert not BankDetailChange.objects.filter(status='PENDING').exists()


def test_the_employee_is_told(people, profile):
    change = ask(people['officer'], profile)
    people['checker'].post(f"{CHANGES}{change['id']}/approve/")
    told = list(Notification.objects.filter(recipient=people['ali'].user).order_by('created_at'))
    assert len(told) == 2
    assert all('ending 2233' in n.body and '00112233' not in n.body and 'tell HR' in n.body for n in told)


def test_ways_around_it(people, profile):
    # Handing an approved account to someone else.
    r = people['admin'].patch(f'{PROFILES}{profile.pk}/', {'employee': str(people['maker'].employee.pk)}, format='json')
    assert r.status_code == 400
    # Writing to the requests directly, or reading them without a payroll role.
    change = ask(people['admin'], profile)
    assert people['admin'].patch(f"{CHANGES}{change['id']}/", {'status': 'APPROVED'}, format='json').status_code == 405
    assert people['admin'].post(CHANGES, {'profile': str(profile.pk), **NEW}, format='json').status_code == 405
    assert people['ali'].get(CHANGES).status_code == 403
    assert in_use(profile) == ('Baiduri', '999888')
