import pytest

from apps.compensation.models import EmployeePackage, SalaryComponent

pytestmark = pytest.mark.django_db
PACKAGES = '/api/v1/compensation/employee-packages/'
REQUESTS = '/api/v1/workflow/requests/'


@pytest.fixture
def people(person, workflow_rules):
    return {'ali': person('ali'), 'maker': person('maker', 'HR_MAKER'), 'checker': person('checker', 'HR_CHECKER'),
            'admin': person('admin', 'HR_ADMIN'), 'finance': person('finance', 'FINANCE_CHECKER')}


def amounts(basic, housing):
    ids = {c.code: str(c.pk) for c in SalaryComponent.objects.all()}
    return {'total_ctc': basic + housing, 'components': [
        {'component_id': ids['SC-BASIC'], 'amount': basic}, {'component_id': ids['SC-HSNG'], 'amount': housing}]}


@pytest.fixture
def package(people):
    """Ali's rise to 3,300, sent for approval."""
    EmployeePackage.objects.create(employee=people['ali'].employee, effective_date='2026-01-01', total_ctc=2500,
                                   status='ACTIVE', created_by=people['maker'].user)
    made = people['maker'].post(PACKAGES, {
        'employee': str(people['ali'].employee.pk), 'effective_date': '2026-07-01', **amounts(3000, 300)}, format='json')
    assert made.status_code == 201, made.data
    submit(people['maker'], made.data['id'])
    return EmployeePackage.objects.get(pk=made.data['id'])


def submit(who, pk):
    sent = who.post(f'{PACKAGES}{pk}/submit_for_approval/')
    assert sent.status_code == 200, sent.data
    return sent.data


def details(who, package):
    package.refresh_from_db()
    got = who.get(f'{REQUESTS}{package.workflow_request_id}/')
    return {d['label']: d['value'] for d in got.data['record_details']} if got.status_code == 200 else None


def test_the_approver_sees_the_salary(people, package):
    assert details(people['checker'], package) == {
        'New monthly total': 'BND 3,300.00', 'Basic Salary': '3,000.00', 'Housing Allowance': '300.00',
        'Current monthly total': 'BND 2,500.00', 'Starts': '01 Jul 2026'}
    rows = people['checker'].get(REQUESTS).data['results']
    assert rows[0]['record_details']


def test_nobody_else_sees_it_there(people, package):
    for name in ('ali', 'finance', 'maker'):
        assert not details(people[name], package), name
        assert '3,300' not in str(people[name].get(REQUESTS).data), name
    # Nor does the checker once their step is done.
    assert people['checker'].post(f'{REQUESTS}{package.workflow_request_id}/approve/').status_code == 200
    assert details(people['checker'], package) == {}
    assert details(people['admin'], package)


@pytest.mark.parametrize('decision,status', [('reject', 'REJECTED'), ('return', 'RETURNED')])
def test_a_package_sent_back_can_be_corrected_and_sent_again(people, package, decision, status):
    maker, url = people['maker'], f'{PACKAGES}{package.pk}/'
    assert maker.get(url).data['approval_status'] == 'SUBMITTED'
    assert maker.patch(url, amounts(3100, 300), format='json').status_code == 400   # being reviewed
    sent_back = people['checker'].post(f'{REQUESTS}{package.workflow_request_id}/{decision}/', {'comment': 'Too high'})
    assert sent_back.status_code == 200, sent_back.data
    row = maker.get(url).data
    assert (row['status'], row['approval_status'], row['approval_comment']) == ('DRAFT', status, 'Too high')

    assert maker.patch(url, amounts(2700, 300), format='json').status_code == 200
    submit(maker, package.pk)
    assert maker.get(url).data['approval_comment'] == ''
    assert details(people['checker'], package)['New monthly total'] == 'BND 3,000.00'
    for name in ('checker', 'admin'):
        done = people[name].post(f'{REQUESTS}{package.workflow_request_id}/approve/')
        assert done.status_code == 200, done.data
    package.refresh_from_db()
    assert (package.status, package.total_ctc) == ('ACTIVE', 3000)
