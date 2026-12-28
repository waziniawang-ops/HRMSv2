"""Accounts, logins, kiosk devices, uploads and demo seeding."""
import datetime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.accounts.models import CustomUser
from apps.attendance.models import AttendanceRecord, FaceDescriptor
from apps.audit.models import AuditLog

pytestmark = pytest.mark.django_db
AUTH = '/api/v1/auth/'
STRONG = 'Correct-Horse-42'


def login(username, password='TestPass123!'):
    return APIClient().post(f'{AUTH}login/', {'username': username, 'password': password}, format='json')


class TestPrivilegedAccounts:
    @pytest.mark.parametrize('body', [{'role': 'SYSTEM_ADMIN'}, {'role_codes': ['SYSTEM_ADMIN']}])
    def test_hr_admin_cannot_make_anyone_system_admin(self, person, body):
        hr, ali = person('hr', 'HR_ADMIN'), person('ali')
        for target in (hr, ali):
            assert hr.patch(f'{AUTH}users/{target.user.pk}/', body, format='json').status_code == 403
        new = {'username': 'x', 'email': 'x@x.test', 'password': STRONG, 'user_type': 'INTERNAL',
               'role': 'EMPLOYEE', **body}
        assert hr.post(f'{AUTH}users/', new, format='json').status_code == 403
        assert not CustomUser.objects.filter(role='SYSTEM_ADMIN').exists()

    @pytest.mark.parametrize('body', [{'password': STRONG}, {'is_active': False}, {'email': 'me@x.test'}])
    def test_hr_admin_cannot_touch_system_admin(self, person, body):
        hr, root = person('hr', 'HR_ADMIN'), person('root', 'SYSTEM_ADMIN')
        assert hr.patch(f'{AUTH}users/{root.user.pk}/', body, format='json').status_code == 403
        assert hr.delete(f'{AUTH}users/{root.user.pk}/').status_code == 403
        root.user.refresh_from_db()
        assert root.user.check_password('TestPass123!') and root.user.is_active

    def test_hr_admin_still_manages_ordinary_accounts_and_it_is_audited(self, person):
        hr, ali = person('hr', 'HR_ADMIN'), person('ali')
        r = hr.patch(f'{AUTH}users/{ali.user.pk}/', {'role': 'RECRUITER', 'password': STRONG}, format='json')
        assert r.status_code == 200, r.data
        log = AuditLog.objects.get(object_type='CustomUser', object_id=str(ali.user.pk), action='UPDATE')
        assert (log.before_json['role'], log.after_json['role']) == ('EMPLOYEE', 'RECRUITER')
        assert STRONG not in str((log.before_json, log.after_json))

    def test_demotion_removes_the_old_role(self, person):
        root, boss = person('root', 'SYSTEM_ADMIN'), person('boss', 'HR_ADMIN')
        assert root.patch(f'{AUTH}users/{boss.user.pk}/', {'role': 'EMPLOYEE'}, format='json').status_code == 200
        assert not CustomUser.objects.get(pk=boss.user.pk).has_role('HR_ADMIN')

    def test_own_profile_cannot_change_email_or_flags(self, person):
        ali = person('ali')
        r = ali.patch(f'{AUTH}profile/', {
            'first_name': 'Ali', 'email': 'ceo@hrms.test', 'is_email_verified': True, 'role': 'HR_ADMIN',
        }, format='json')
        assert r.status_code == 200
        ali.user.refresh_from_db()
        assert ali.user.first_name == 'Ali'
        assert (ali.user.email, ali.user.is_email_verified, ali.user.role) == ('ali@hrms.test', False, 'EMPLOYEE')


class TestPasswordsAndLockout:
    @pytest.mark.parametrize('password', ['password', '12345678901', 'short1!'])
    def test_weak_passwords_refused(self, person, password):
        body = {'username': 'new', 'email': 'new@x.test', 'first_name': 'N', 'last_name': 'P',
                'password': password, 'password_confirm': password}
        assert APIClient().post(f'{AUTH}register/', body, format='json').status_code == 400
        hr, ali = person('hr', 'HR_ADMIN'), person('ali')
        assert hr.patch(f'{AUTH}users/{ali.user.pk}/', {'password': password}, format='json').status_code == 400

    def test_lockout_after_repeated_failures(self, person, settings):
        settings.LOGIN_MAX_FAILURES = 3
        person('ali'), person('bob')
        assert [login('ALI', 'wrong').status_code for _ in range(3)] == [400] * 3
        assert login('ali').status_code == 429, 'the right password must not work while locked'
        assert login('bob').status_code == 200, 'other people are unaffected'
        assert AuditLog.objects.filter(action='LOGIN_FAILURE', object_id='ali').count() == 3

    def test_lockout_expires_and_success_resets_it(self, person, settings):
        settings.LOGIN_MAX_FAILURES = 3
        person('ali')
        login('ali', 'wrong'), login('ali', 'wrong')
        assert login('ali').status_code == 200
        login('ali', 'wrong'), login('ali', 'wrong')
        assert login('ali').status_code == 200
        for _ in range(3):
            login('ali', 'wrong')
        settings.LOGIN_LOCKOUT_MINUTES = 0
        assert login('ali').status_code == 200

    def test_password_reset_ends_existing_sessions(self, person):
        hr = person('hr', 'HR_ADMIN')
        ali = person('ali')
        tokens = login('ali').data
        session = APIClient()
        session.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        assert session.get(f'{AUTH}profile/').status_code == 200
        renewed = APIClient().post(f'{AUTH}token/refresh/', {'refresh': tokens['refresh']}, format='json')
        assert renewed.status_code == 200
        hr.patch(f'{AUTH}users/{ali.user.pk}/', {'password': STRONG}, format='json')
        assert session.get(f'{AUTH}profile/').status_code == 401
        refresh = APIClient().post(f'{AUTH}token/refresh/', {'refresh': renewed.data['refresh']}, format='json')
        assert refresh.status_code == 401


class TestLeavers:
    def test_completed_separation_stops_the_login(self, person):
        from apps.workforce.models import Separation
        checker, ali = person('checker', 'HR_CHECKER'), person('ali')
        separation = Separation.objects.create(
            employee=ali.employee, separation_type='RESIGNATION', notice_date=datetime.date(2026, 1, 1),
            last_working_date=datetime.date(2026, 1, 31), reason='x', initiated_by=checker.user, status='APPROVED',
        )
        assert checker.post(f'/api/v1/workforce/separations/{separation.pk}/complete/').status_code == 200
        assert login('ali').status_code == 400

    @pytest.mark.parametrize('days,active', [(0, False), (5, True)])
    def test_offboarding_stops_the_login_on_the_last_day(self, person, days, active):
        from django.utils import timezone
        from apps.offboarding.models import OffboardingCase
        hr, ali = person('hr', 'HR_ADMIN'), person('ali')
        case = OffboardingCase.objects.create(
            employee=ali.employee, initiated_by=hr.user,
            last_working_date=timezone.localdate() + datetime.timedelta(days=days),
        )
        r = hr.post(f'/api/v1/offboarding/cases/{case.pk}/complete_case/')
        assert r.status_code == 200, r.data
        ali.user.refresh_from_db()
        assert ali.user.is_active is active


class TestKiosk:
    FACE = [0.1] * 128

    @pytest.fixture
    def enrolled(self, person):
        ali = person('ali')
        FaceDescriptor.objects.create(employee=ali.employee, descriptor=self.FACE)
        return ali

    def punch(self, **body):
        return APIClient().post('/api/v1/attendance/verify/', {'descriptor': self.FACE, **body}, format='json')

    def activate(self, client):
        return client.post('/api/v1/attendance/kiosk/activate/', {'device': 'Lobby'}, format='json')

    def test_unknown_device_cannot_punch(self, enrolled):
        for body in ({}, {'kiosk_token': 'forged'}, {'kiosk_token': None}):
            assert self.punch(**body).status_code == 403
        assert not AttendanceRecord.objects.exists()

    def test_only_hr_activates_and_revoking_works(self, person, enrolled):
        hr = person('hr', 'HR_MAKER')
        assert self.activate(enrolled).status_code == 403
        token = self.activate(hr).data['kiosk_token']
        assert self.punch(kiosk_token=token).data['action'] == 'CHECK_IN'
        assert hr.post('/api/v1/attendance/kiosk/revoke-all/').status_code == 200
        assert self.punch(kiosk_token=token).status_code == 403
        assert self.punch(kiosk_token=self.activate(hr).data['kiosk_token']).status_code == 200

    @pytest.mark.parametrize('bad', [['x'] * 128, [None] * 128, [True] * 128, [0.1] * 5, 'x'])
    def test_bad_descriptor_is_a_400(self, person, enrolled, bad):
        token = self.activate(person('hr', 'HR_MAKER')).data['kiosk_token']
        assert self.punch(kiosk_token=token, descriptor=bad).status_code == 400

    def test_leavers_are_not_recognised(self, person, enrolled):
        token = self.activate(person('hr', 'HR_MAKER')).data['kiosk_token']
        enrolled.employee.employment_status = 'RESIGNED'
        enrolled.employee.save()
        assert self.punch(kiosk_token=token).data['match'] is False


class TestUploads:
    @pytest.fixture
    def upload(self, person, settings, tmp_path):
        from apps.recruitment.models import Applicant
        settings.MEDIA_ROOT = tmp_path
        settings.MAX_UPLOAD_SIZE = 2000
        cand = person('cand', 'APPLICANT', employee=False, user_type='EXTERNAL')
        Applicant.objects.get_or_create(user=cand.user, defaults={'email': cand.user.email, 'full_name': 'C'})

        def send(name, content):
            return cand.post('/api/v1/recruitment/my-documents/', {
                'doc_type': 'OTHER', 'name': 'x', 'file': SimpleUploadedFile(name, content),
            }, format='multipart')
        return send

    @pytest.mark.parametrize('name,content', [
        ('a.html', b'<script>alert(1)</script>'),
        ('a.pdf', b'<script>alert(1)</script>'),
        ('a.html', b'%PDF-1.7'),
        ('a.exe', b'MZ' + b'0' * 50),
        ('big.pdf', b'%PDF-' + b'0' * 5000),
    ])
    def test_refused(self, upload, name, content):
        r = upload(name, content)
        assert r.status_code == 400 and 'file' in r.data

    @pytest.mark.parametrize('name,content', [('a.PDF', b'%PDF-1.7 x'), ('a.jpeg', b'\xff\xd8\xff\xe0 x')])
    def test_accepted(self, upload, name, content):
        r = upload(name, content)
        assert r.status_code == 201, r.data

    def test_every_file_field_is_covered(self):
        """New upload endpoints get the policy without anyone remembering to add it."""
        from django.db import models
        from rest_framework.serializers import ModelSerializer
        from apps.accounts.uploads import SafeFileField

        def subclasses(cls):
            for sub in cls.__subclasses__():
                yield sub
                yield from subclasses(sub)
        import config.urls  # noqa: F401 — loads every serializer
        seen = 0
        for cls in subclasses(ModelSerializer):
            meta = getattr(cls, 'Meta', None)
            if not cls.__module__.startswith('apps.') or not hasattr(meta, 'model'):
                continue
            names = {f.name for f in meta.model._meta.fields if isinstance(f, models.FileField)}
            for name, field in cls().fields.items():
                if name in names and not field.read_only:
                    assert isinstance(field, SafeFileField), f'{cls.__name__}.{name}'
                    seen += 1
        assert seen >= 15


class TestSeeding:
    def test_seed_users_leaves_existing_accounts_alone(self):
        call_command('seed_users', verbosity=0)
        root = CustomUser.objects.get(username='sysadmin')
        root.set_password(STRONG)
        root.role, root.is_superuser = 'EMPLOYEE', False
        root.save()
        call_command('seed_users', verbosity=0)
        root.refresh_from_db()
        assert root.check_password(STRONG) and root.role == 'EMPLOYEE' and not root.is_superuser

    def test_deploy_keeps_customised_workflow_rules(self, workflow_rules):
        from apps.workflow.models import WorkflowRule
        rule = WorkflowRule.objects.get(workflow_code='OFFER_APPROVAL')
        rule.steps = [{'step': 1, 'role': 'HR_ADMIN'}]
        rule.save()
        WorkflowRule.objects.filter(workflow_code='JOB_APPROVAL').delete()
        call_command('seed_workflow_rules', missing_only=True, verbosity=0)
        rule.refresh_from_db()
        assert rule.steps == [{'step': 1, 'role': 'HR_ADMIN'}]
        assert WorkflowRule.objects.filter(workflow_code='JOB_APPROVAL').exists()


def test_api_schema_is_not_public(person):
    assert APIClient().get('/api/schema/').status_code in (401, 403)
    assert person('ali').get('/api/schema/').status_code == 403
