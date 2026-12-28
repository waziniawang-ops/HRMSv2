import json
import re
import secrets

from django.db import transaction
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet
from apps.audit.mixins import AuditMixin
from rest_framework.decorators import action

from apps.accounts.models import CustomUser
from apps.accounts.permissions import IsHRStaff, IsHRMaker, IsHRChecker, IsInternalUser, IsPayrollStaff, IsSystemAdmin
from apps.accounts.role_rules import check_can_grant
from apps.accounts.serializers import UserCreateSerializer, UserSerializer
from apps.audit.utils import log_action
from . import work_week
from .leavers import LEAVER_STATUSES, deactivate_login
from apps.workflow.actions import approve_record, reject_record, submit_record
from .models import OrgUnit, CostCenter, JobFamily, Job, Grade, Position, Person, Employee, EmployeeAssignment, SystemSetting, Location, EmploymentContract
from .serializers import (
    OrgUnitSerializer, CostCenterSerializer, JobFamilySerializer, JobSerializer,
    GradeSerializer, PositionSerializer, PersonSerializer, EmployeeSerializer,
    EmployeeAssignmentSerializer, SystemSettingSerializer, LocationSerializer, EmploymentContractSerializer,
)


class OrgUnitViewSet(AuditMixin, ModelViewSet):
    queryset = OrgUnit.objects.all().order_by('name')
    serializer_class = OrgUnitSerializer
    filterset_fields = ['type', 'status', 'parent']
    search_fields = ['code', 'name']

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsInternalUser()]
        return [IsHRStaff()]

    @action(detail=True, methods=['post'])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'ORG_UNIT_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_approve(self, request, pk=None):
        obj = self.get_object()
        return approve_record(request, 'ORG_UNIT_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_reject(self, request, pk=None):
        obj = self.get_object()
        return reject_record(request, 'ORG_UNIT_APPROVAL', obj)


class CostCenterViewSet(AuditMixin, ModelViewSet):
    queryset = CostCenter.objects.all().order_by('code')
    serializer_class = CostCenterSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['is_active', 'org_unit']
    search_fields = ['code', 'name']


class JobFamilyViewSet(AuditMixin, ModelViewSet):
    queryset = JobFamily.objects.all().order_by('name')
    serializer_class = JobFamilySerializer
    permission_classes = [IsHRStaff]
    search_fields = ['code', 'name']


class JobViewSet(AuditMixin, ModelViewSet):
    queryset = Job.objects.select_related('job_family').order_by('job_title')
    serializer_class = JobSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['job_family', 'is_active']
    search_fields = ['job_code', 'job_title']

    @action(detail=True, methods=['post'])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'JOB_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_approve(self, request, pk=None):
        obj = self.get_object()
        return approve_record(request, 'JOB_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_reject(self, request, pk=None):
        obj = self.get_object()
        return reject_record(request, 'JOB_APPROVAL', obj)


class GradeViewSet(AuditMixin, ModelViewSet):
    queryset = Grade.objects.all().order_by('level')
    serializer_class = GradeSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['is_active']
    search_fields = ['grade_code', 'grade_name']

    @action(detail=True, methods=['post'])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'JOB_GRADE_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_approve(self, request, pk=None):
        obj = self.get_object()
        return approve_record(request, 'JOB_GRADE_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_reject(self, request, pk=None):
        obj = self.get_object()
        return reject_record(request, 'JOB_GRADE_APPROVAL', obj)


class PositionViewSet(AuditMixin, ModelViewSet):
    queryset = Position.objects.select_related(
        'job', 'org_unit', 'grade', 'cost_center', 'incumbent_employee'
    ).order_by('position_code')
    serializer_class = PositionSerializer
    permission_classes = [IsHRMaker]
    filterset_fields = ['status', 'org_unit', 'grade', 'is_critical']
    search_fields = ['position_code', 'title']

    @action(detail=True, methods=['post'], permission_classes=[IsHRMaker])
    def submit_for_approval(self, request, pk=None):
        position = self.get_object()
        if position.status != Position.STATUS_DRAFT:
            return Response({'detail': 'Only draft positions can be submitted.'}, status=400)
        return submit_record(request, 'POSITION_APPROVAL', position)
    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def approve(self, request, pk=None):
        position = self.get_object()
        return approve_record(request, 'POSITION_APPROVAL', position)
    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def reject(self, request, pk=None):
        position = self.get_object()
        return reject_record(request, 'POSITION_APPROVAL', position)


class PersonViewSet(AuditMixin, ModelViewSet):
    queryset = Person.objects.all().order_by('legal_name')
    serializer_class = PersonSerializer
    permission_classes = [IsHRStaff]
    search_fields = ['legal_name', 'email', 'phone']


# Employment statuses after which the employee may no longer sign in.


def _default_username(email):
    """The work email's local part, made unique with a numeric suffix if taken."""
    base = re.sub(r'[^a-z0-9._-]', '', email.split('@')[0].lower()) or 'user'
    candidate, n = base, 1
    while CustomUser.objects.filter(username__iexact=candidate).exists():
        n += 1
        candidate = f'{base}{n}'
    return candidate


class EmployeeViewSet(AuditMixin, ModelViewSet):
    queryset = Employee.objects.select_related(
        'person__user', 'manager__person', 'position', 'org_unit', 'grade'
    ).order_by('employee_number')
    serializer_class = EmployeeSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['employment_status', 'org_unit', 'grade', 'manager']
    search_fields = ['employee_number', 'person__legal_name', 'person__email']

    def perform_update(self, serializer):
        was_leaver = serializer.instance.employment_status in LEAVER_STATUSES
        employee = serializer.save()
        # A leaver's login stops working (and stops using a plan seat) as soon
        # as HR records that they've left. Reactivation stays a deliberate step
        # on the Users page.
        if employee.employment_status in LEAVER_STATUSES and not was_leaver:
            deactivate_login(self.request, employee, employee.employment_status)

    @action(detail=True, methods=['post'])
    def create_login(self, request, pk=None):
        """Creates a login account for this employee and links it to them, so HR
        doesn't have to add the same person again on the Users page.

        Body (all optional): username (default: the work email's local part),
        role (primary role, default EMPLOYEE), role_codes (extra roles), and
        password (default: generated and returned once in the response)."""
        employee = self.get_object()
        person = employee.person
        if person.user_id:
            return Response({'detail': 'This employee already has a login account.'}, status=status.HTTP_409_CONFLICT)

        role = request.data.get('role') or CustomUser.ROLE_EMPLOYEE
        role_codes = request.data.get('role_codes') or []
        if not isinstance(role_codes, list):
            return Response({'role_codes': ['Must be a list of role codes.']}, status=status.HTTP_400_BAD_REQUEST)
        check_can_grant(request.user, {role, *role_codes})

        password = request.data.get('password') or ''
        generated = not password
        if generated:
            password = secrets.token_urlsafe(9)
        first_name, _, last_name = person.legal_name.partition(' ')

        serializer = UserCreateSerializer(data={
            'username': request.data.get('username') or _default_username(person.email),
            'email': person.email,
            'first_name': first_name,
            'last_name': last_name,
            'phone': person.phone,
            'password': password,
            'role': role,
            'role_codes': role_codes,
            'user_type': CustomUser.USER_TYPE_INTERNAL,
            'is_active': employee.employment_status not in LEAVER_STATUSES,
        })
        serializer.is_valid(raise_exception=True)  # includes the plan's seat limit
        with transaction.atomic():
            user = serializer.save()
            person.user = user
            person.save(update_fields=['user'])
        log_action(request, 'LOGIN_CREATED', 'CustomUser', str(user.id), module='core_hr',
                   after_json={'username': user.username, 'role': user.role, 'roles': sorted(user.role_codes)},
                   extra={'employee': str(employee.id)})

        body = {'user': UserSerializer(user).data}
        if generated:
            body['generated_password'] = password
        return Response(body, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def assignments(self, request, pk=None):
        employee = self.get_object()
        assignments = employee.assignments.all()
        return Response(EmployeeAssignmentSerializer(assignments, many=True).data)

    @action(detail=True, methods=['post'])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'EMPLOYEE_RECORD_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_approve(self, request, pk=None):
        obj = self.get_object()
        return approve_record(request, 'EMPLOYEE_RECORD_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_reject(self, request, pk=None):
        obj = self.get_object()
        return reject_record(request, 'EMPLOYEE_RECORD_APPROVAL', obj)


class EmployeeAssignmentViewSet(AuditMixin, ModelViewSet):
    queryset = EmployeeAssignment.objects.all().order_by('-valid_from')
    serializer_class = EmployeeAssignmentSerializer
    permission_classes = [IsHRMaker]
    filterset_fields = ['employee', 'position', 'is_primary']

    def _sync_employee(self, assignment):
        """When a primary assignment is saved, push its fields onto the Employee record."""
        if not assignment.is_primary:
            return
        emp = assignment.employee
        emp.position = assignment.position
        emp.org_unit = assignment.org_unit
        emp.grade = assignment.grade
        emp.manager = assignment.manager
        emp.save(update_fields=['position', 'org_unit', 'grade', 'manager'])

    def perform_create(self, serializer):
        assignment = serializer.save()
        self._sync_employee(assignment)

    def perform_update(self, serializer):
        assignment = serializer.save()
        self._sync_employee(assignment)


# ── Currency list used for the select UI ──────────────────────────────────────
SUPPORTED_CURRENCIES = [
    {'code': 'BND', 'name': 'Brunei Dollar',       'symbol': 'BND$'},
    {'code': 'USD', 'name': 'US Dollar',            'symbol': 'USD$'},
    {'code': 'SGD', 'name': 'Singapore Dollar',     'symbol': 'S$'},
    {'code': 'MYR', 'name': 'Malaysian Ringgit',    'symbol': 'RM'},
    {'code': 'GBP', 'name': 'British Pound',        'symbol': '£'},
    {'code': 'EUR', 'name': 'Euro',                 'symbol': '€'},
    {'code': 'AUD', 'name': 'Australian Dollar',    'symbol': 'A$'},
    {'code': 'JPY', 'name': 'Japanese Yen',         'symbol': '¥'},
    {'code': 'CNY', 'name': 'Chinese Yuan',         'symbol': 'CN¥'},
    {'code': 'HKD', 'name': 'Hong Kong Dollar',     'symbol': 'HK$'},
    {'code': 'SAR', 'name': 'Saudi Riyal',          'symbol': '﷼'},
    {'code': 'AED', 'name': 'UAE Dirham',           'symbol': 'د.إ'},
]


class CurrencySettingView(APIView):
    """
    GET  — returns current currency + full list of supported currencies.
           All authenticated users can read.
    PUT  — updates the active currency. System Admin only.
    """

    def get_permissions(self):
        if self.request.method == 'GET':
            return [IsInternalUser()]
        return [IsSystemAdmin()]

    def get(self, request):
        setting, _ = SystemSetting.objects.get_or_create(
            key='DEFAULT_CURRENCY',
            defaults={'value': 'BND', 'description': 'System default currency code'},
        )
        active = next(
            (c for c in SUPPORTED_CURRENCIES if c['code'] == setting.value),
            SUPPORTED_CURRENCIES[0],  # fallback to BND
        )
        return Response({
            'code':       active['code'],
            'name':       active['name'],
            'symbol':     active['symbol'],
            'currencies': SUPPORTED_CURRENCIES,
        })

    def put(self, request):
        code = request.data.get('code', '').strip().upper()
        valid_codes = {c['code'] for c in SUPPORTED_CURRENCIES}
        if code not in valid_codes:
            return Response({'detail': f'Invalid currency code: {code}. Supported: {sorted(valid_codes)}'}, status=400)
        setting, _ = SystemSetting.objects.get_or_create(key='DEFAULT_CURRENCY')
        setting.value = code
        setting.description = 'System default currency code'
        setting.updated_by = request.user
        setting.save()
        log_action(request, 'UPDATE', 'SystemSetting', setting.key, module='core_hr',
                   after_json={'currency': code})
        active = next(c for c in SUPPORTED_CURRENCIES if c['code'] == code)
        return Response({
            'code':       active['code'],
            'name':       active['name'],
            'symbol':     active['symbol'],
            'currencies': SUPPORTED_CURRENCIES,
        })


class SystemSettingViewSet(AuditMixin, ModelViewSet):
    queryset = SystemSetting.objects.all()
    serializer_class = SystemSettingSerializer
    permission_classes = [IsSystemAdmin]
    http_method_names = ['get', 'patch', 'head', 'options']

    def perform_update(self, serializer):
        serializer.save(updated_by=self.request.user)


class LocationViewSet(AuditMixin, ModelViewSet):
    queryset = Location.objects.all().order_by('name')
    serializer_class = LocationSerializer
    filterset_fields = ['is_active', 'country', 'city']
    search_fields = ['code', 'name', 'city', 'country']

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsInternalUser()]
        return [IsHRStaff()]


class EmploymentContractViewSet(AuditMixin, ModelViewSet):
    queryset = EmploymentContract.objects.select_related(
        'employee__person', 'created_by'
    ).order_by('-start_date')
    serializer_class = EmploymentContractSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['employee', 'contract_type', 'status', 'is_signed']
    search_fields = ['employee__employee_number', 'employee__person__legal_name']

    @action(detail=True, methods=['post'])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'EMPLOYMENT_CONTRACT_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def mark_signed(self, request, pk=None):
        from django.utils import timezone
        obj = self.get_object()
        obj.is_signed = True
        obj.signed_at = timezone.now()
        obj.save(update_fields=['is_signed', 'signed_at'])
        log_action(request, 'UPDATE', 'EmploymentContract', str(obj.id), module='core_hr',
                   after_json={'is_signed': True})
        return Response(EmploymentContractSerializer(obj, context={'request': request}).data)


class WorkWeekView(APIView):
    """The company's normal week, Monday first. Part-month pay, unpaid leave,
    rest-day overtime and the days counted in leave all depend on it."""

    def get_permissions(self):
        return [IsPayrollStaff()] if self.request.method == 'GET' else [IsSystemAdmin()]

    def get(self, request):
        return Response({'days': work_week.work_week()})

    def put(self, request):
        days = request.data.get('days')
        if not isinstance(days, list) or len(days) != 7 or any(d not in work_week.DAY_WEIGHT for d in days):
            raise ValidationError({'days': ['Give seven days, each FULL, HALF, OFF or REST.']})
        if not any(work_week.DAY_WEIGHT[d] for d in days) or days.count(work_week.REST) != 1:
            raise ValidationError({'days': ['Choose one rest day and at least one working day.']})
        before = work_week.work_week()
        SystemSetting.objects.update_or_create(key=work_week.KEY, defaults={
            'value': json.dumps(days), 'updated_by': request.user,
            'description': 'Normal working week used by payroll and leave, Monday first'})
        log_action(request, 'UPDATE', 'SystemSetting', work_week.KEY, module='core_hr',
                   before_json={'days': before}, after_json={'days': days})
        return Response({'days': days})
