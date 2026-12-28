import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

User = get_user_model()


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def system_admin(db):
    return User.objects.create_user(
        username='sysadmin',
        email='sysadmin@hrms.test',
        password='TestPass123!',
        user_type='INTERNAL',
        role='SYSTEM_ADMIN',
        is_staff=True,
    )


@pytest.fixture
def hr_maker(db):
    return User.objects.create_user(
        username='hr_maker',
        email='hr.maker@hrms.test',
        password='TestPass123!',
        user_type='INTERNAL',
        role='HR_MAKER',
    )


@pytest.fixture
def hr_checker(db):
    return User.objects.create_user(
        username='hr_checker',
        email='hr.checker@hrms.test',
        password='TestPass123!',
        user_type='INTERNAL',
        role='HR_CHECKER',
    )


@pytest.fixture
def recruiter(db):
    return User.objects.create_user(
        username='recruiter',
        email='recruiter@hrms.test',
        password='TestPass123!',
        user_type='INTERNAL',
        role='RECRUITER',
    )


@pytest.fixture
def hiring_manager(db):
    return User.objects.create_user(
        username='hiring_mgr',
        email='hiring.mgr@hrms.test',
        password='TestPass123!',
        user_type='INTERNAL',
        role='HIRING_MANAGER',
    )


@pytest.fixture
def applicant_user(db):
    return User.objects.create_user(
        username='applicant1',
        email='applicant1@external.test',
        password='TestPass123!',
        user_type='EXTERNAL',
        role='APPLICANT',
    )


@pytest.fixture
def auth_client(api_client, hr_maker):
    from rest_framework_simplejwt.tokens import RefreshToken
    refresh = RefreshToken.for_user(hr_maker)
    api_client.credentials(HTTP_AUTHORIZATION=f'Bearer {str(refresh.access_token)}')
    return api_client


@pytest.fixture
def admin_client(api_client, system_admin):
    from rest_framework_simplejwt.tokens import RefreshToken
    refresh = RefreshToken.for_user(system_admin)
    api_client.credentials(HTTP_AUTHORIZATION=f'Bearer {str(refresh.access_token)}')
    return api_client


@pytest.fixture
def checker_client(api_client, hr_checker):
    from rest_framework_simplejwt.tokens import RefreshToken
    refresh = RefreshToken.for_user(hr_checker)
    api_client.credentials(HTTP_AUTHORIZATION=f'Bearer {str(refresh.access_token)}')
    return api_client


# ── People with a login and an employee record, each with their own client ────

@pytest.fixture(autouse=True)
def fresh_rate_limits():
    from django.core.cache import cache
    cache.clear()


@pytest.fixture
def person(db):
    """person('ali') or person('ali', 'HR_MAKER', manager=boss) → a signed-in client
    with .user and .employee."""
    import datetime
    from apps.core_hr.models import Employee, Person

    def make(username, role='EMPLOYEE', manager=None, employee=True, **user_fields):
        user = User.objects.create_user(
            username=username, email=f'{username}@hrms.test', password='TestPass123!',
            role=role, **{'user_type': 'INTERNAL', **user_fields},
        )
        client = APIClient()
        client.force_authenticate(user)
        client.user = user
        if employee:
            client.employee = Employee.objects.create(
                person=Person.objects.create(user=user, legal_name=username, email=user.email),
                employee_number=username, hire_date=datetime.date(2024, 1, 1),
                employment_status='ACTIVE', manager=manager.employee if manager else None,
            )
        return client
    return make


@pytest.fixture
def workflow_rules(db):
    from django.core.management import call_command
    call_command('seed_workflow_rules', missing_only=True, verbosity=0)
