from django.utils import timezone
from django.utils.dateparse import parse_date
from django.db import transaction
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet
from apps.audit.mixins import AuditMixin

from apps.accounts.permissions import IsHRMaker, IsHRChecker, IsHRStaff, IsInternalUser
from apps.audit.utils import log_action
from apps.accounts.guards import (
    FrozenRecordMixin, OwnRecordsMixin, employee_belongs_to, forbid_during_workflow, forbid_own_record,
)
from apps.core_hr.leavers import deactivate_login
from apps.core_hr.models import Employee
from apps.core_hr.work_week import DAY_WEIGHT, work_week
from apps.workflow.actions import approve_record, reject_record, submit_record
from apps.workflow.engine import WorkflowEngine
from .balances import LEFT_COMPANY, check_request, open_balances, people_per_policy, recalculate
from .holidays import local_holidays
from .leave_days import count_days
from .models import (
    WorkforcePlan, AttendancePolicy, AttendanceLog, LeaveType, LeaveBalance,
    LeaveRequest, OvertimeRequest, Roster, Transfer, Separation,
    ShiftTemplate, AttendanceException, HolidayCalendar, HolidayCalendarEntry,
    LeavePolicy, LeaveDocument,
)
from .serializers import (
    WorkforcePlanSerializer, AttendancePolicySerializer, AttendanceLogSerializer,
    LeaveTypeSerializer, LeaveBalanceSerializer, LeaveRequestSerializer,
    OvertimeRequestSerializer, RosterSerializer, TransferSerializer, SeparationSerializer,
    ShiftTemplateSerializer, AttendanceExceptionSerializer, HolidayCalendarSerializer,
    HolidayCalendarEntrySerializer, LeavePolicySerializer, LeaveDocumentSerializer, LeaveDatesSerializer,
)


class WorkforcePlanViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('DRAFT',)
    queryset = WorkforcePlan.objects.select_related('org_unit', 'prepared_by').order_by('-plan_year')
    serializer_class = WorkforcePlanSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['plan_year', 'org_unit', 'status']

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def approve(self, request, pk=None):
        plan = self.get_object()
        if plan.status != WorkforcePlan.STATUS_SUBMITTED:
            return Response({'detail': 'Plan must be submitted before approval.'}, status=400)
        plan.status = WorkforcePlan.STATUS_APPROVED
        plan.approved_by = request.user
        plan.approved_at = timezone.now()
        plan.save()
        log_action(request, 'APPROVE', 'WorkforcePlan', str(plan.id), module='workforce')
        return Response(WorkforcePlanSerializer(plan).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRMaker])
    def submit(self, request, pk=None):
        plan = self.get_object()
        if plan.status != WorkforcePlan.STATUS_DRAFT:
            return Response({'detail': 'Only draft plans can be submitted.'}, status=400)
        plan.status = WorkforcePlan.STATUS_SUBMITTED
        plan.save()
        return Response(WorkforcePlanSerializer(plan).data)


class AttendancePolicyViewSet(AuditMixin, ModelViewSet):
    queryset = AttendancePolicy.objects.all().order_by('name')
    serializer_class = AttendancePolicySerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['policy_type', 'is_active']


class AttendanceLogViewSet(OwnRecordsMixin, AuditMixin, ModelViewSet):
    queryset = AttendanceLog.objects.select_related('employee__person').order_by('-date')
    serializer_class = AttendanceLogSerializer
    filterset_fields = ['employee', 'date', 'is_present', 'source']

    def get_permissions(self):
        if self.action in ['update', 'partial_update', 'destroy']:
            return [IsHRStaff()]
        return [IsInternalUser()]

    def perform_create(self, serializer):
        self.check_ownership(serializer)
        # Self-entered punches must not pass as device readings.
        extra = {} if self.has_full_access() else {'source': AttendanceLog.SOURCE_MANUAL}
        log = serializer.save(**extra)
        log.compute_hours()
        log.save()

    @action(detail=False, methods=['get'])
    def my_attendance(self, request):
        from apps.core_hr.models import Employee
        try:
            employee = Employee.objects.get(person__user=request.user)
        except Employee.DoesNotExist:
            return Response({'detail': 'No employee record found.'}, status=404)
        logs = AttendanceLog.objects.filter(employee=employee).order_by('-date')[:30]
        return Response(AttendanceLogSerializer(logs, many=True).data)


class LeaveTypeViewSet(AuditMixin, ModelViewSet):
    queryset = LeaveType.objects.all().order_by('name')
    serializer_class = LeaveTypeSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['is_paid', 'is_active']

    def get_permissions(self):
        # Staff pick a leave type when they ask for leave.
        if self.action in ['list', 'retrieve']:
            return [IsInternalUser()]
        return super().get_permissions()

    def get_queryset(self):
        qs = super().get_queryset()
        return qs if self.request.user.is_hr_staff else qs.filter(is_active=True)

    @action(detail=True, methods=['post'])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'LEAVE_TYPE_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_approve(self, request, pk=None):
        obj = self.get_object()
        return approve_record(request, 'LEAVE_TYPE_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_reject(self, request, pk=None):
        obj = self.get_object()
        return reject_record(request, 'LEAVE_TYPE_APPROVAL', obj)


class LeaveBalanceViewSet(OwnRecordsMixin, AuditMixin, ModelViewSet):
    team_access = 'read'
    queryset = LeaveBalance.objects.select_related(
        'employee__person', 'leave_type'
    ).order_by('-year', 'leave_type__name')
    serializer_class = LeaveBalanceSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['employee', 'leave_type', 'year']
    search_fields = ['employee__person__legal_name', 'employee__employee_number']

    def get_permissions(self):
        if self.action in ['list', 'retrieve', 'my_balances']:
            return [IsInternalUser()]
        return super().get_permissions()

    @action(detail=False, methods=['get'])
    def my_balances(self, request):
        current_year = timezone.localdate().year
        try:
            employee = Employee.objects.select_related('person').get(person__user=request.user)
        except Employee.DoesNotExist:
            return Response({'detail': 'No employee record found.'}, status=404)
        open_balances(current_year, [employee])
        balances = self.queryset.filter(employee=employee, year=current_year)
        # Leave they aren't entitled to and never took is only noise.
        shown = [b for b in balances if b.entitled_days or b.carried_forward or b.used_days or b.pending_days]
        return Response(LeaveBalanceSerializer(shown, many=True).data)

    @action(detail=False, methods=['post'])
    def set_up_year(self, request):
        """Creates everyone's balances for a year, from the leave types and policies."""
        this_year = timezone.localdate().year
        try:
            year = int(request.data.get('year', this_year))
        except (TypeError, ValueError):
            year = 0
        if year not in (this_year, this_year + 1):
            raise ValidationError({'year': [f'Choose {this_year} or {this_year + 1}.']})
        staff = Employee.objects.exclude(employment_status__in=LEFT_COMPANY).select_related('person')
        created, updated = open_balances(year, staff, add_carried=True)
        log_action(request, 'SET_UP_YEAR', 'LeaveBalance', module='workforce',
                   extra={'year': year, 'created': created, 'updated': updated})
        return Response({'year': year, 'created': created, 'updated': updated})

    def _save(self, serializer, save):
        for employee in {serializer.validated_data.get('employee'), getattr(serializer.instance, 'employee', None)}:
            forbid_own_record(self.request.user, employee)
        with transaction.atomic():
            save(serializer)
            row = serializer.instance
            recalculate(row.employee_id, row.leave_type_id, row.year)
            row.refresh_from_db()

    def perform_create(self, serializer):
        self._save(serializer, super().perform_create)

    def perform_update(self, serializer):
        self._save(serializer, super().perform_update)

    def perform_destroy(self, instance):
        forbid_own_record(self.request.user, instance.employee)
        super().perform_destroy(instance)


class LeaveRequestViewSet(OwnRecordsMixin, FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('DRAFT', 'PENDING')
    # Managers are the first approval step, so they see their team's requests.
    team_access = 'read'
    queryset = LeaveRequest.objects.select_related(
        'employee__person', 'leave_type', 'reviewed_by', 'workflow_request'
    ).order_by('-created_at')
    serializer_class = LeaveRequestSerializer
    permission_classes = [IsInternalUser]
    filterset_fields = ['status', 'employee', 'leave_type']

    @transaction.atomic
    def perform_create(self, serializer):
        super().perform_create(serializer)
        check_request(serializer.instance)

    @transaction.atomic
    def perform_update(self, serializer):
        old = serializer.instance
        changed = any(
            name in serializer.validated_data and serializer.validated_data[name] != getattr(old, name)
            for name in ('employee', 'leave_type', 'start_date', 'end_date', 'days_requested'))
        super().perform_update(serializer)
        if changed:
            check_request(serializer.instance)

    @action(detail=False, methods=['get'])
    def count_days(self, request):
        """What the dates on the form come to, and the holidays left out."""
        dates = LeaveDatesSerializer(data=request.query_params)
        dates.is_valid(raise_exception=True)
        days, holidays = count_days(**{
            'leave_type': dates.validated_data['leave_type'],
            'start': dates.validated_data['start_date'], 'end': dates.validated_data['end_date']})
        return Response({'days': days, 'holidays': holidays})

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def cancel(self, request, pk=None):
        """Withdraws leave and gives the days back. Staff can do this until it starts;
        after that, or for someone else, it takes HR."""
        leave = self.get_object()
        reason = str(request.data.get('reason', ''))
        mine = employee_belongs_to(leave.employee, request.user)
        if not mine and not self.has_full_access():
            raise PermissionDenied('Only the employee or HR can cancel this leave.')
        # Same order as the approval engine: the approval first, then the leave.
        if leave.workflow_request_id:
            workflow = leave.workflow_request
            WorkflowEngine(workflow.workflow_rule.workflow_code).cancel(request, workflow, reason)
        leave = LeaveRequest.objects.select_for_update().get(pk=leave.pk)
        if leave.status not in (LeaveRequest.STATUS_PENDING, LeaveRequest.STATUS_APPROVED):
            raise ValidationError({'detail': f'This leave is {leave.get_status_display().lower()} and cannot be cancelled.'})
        if mine and leave.status == LeaveRequest.STATUS_APPROVED and leave.start_date <= timezone.localdate():
            raise ValidationError({'detail': 'This leave has already started. Please ask HR to cancel it.'})
        leave.status = LeaveRequest.STATUS_CANCELLED
        if reason:
            leave.review_notes = reason
        leave.save()
        log_action(request, 'CANCEL', 'LeaveRequest', str(leave.pk), module='workforce', extra={'reason': reason})
        return Response(self.get_serializer(leave).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRStaff])
    def approve(self, request, pk=None):
        leave = self.get_object()
        if leave.status != LeaveRequest.STATUS_PENDING:
            return Response({'detail': 'Only pending requests can be approved.'}, status=400)
        forbid_own_record(request.user, leave.employee)
        forbid_during_workflow(leave)
        leave.status = LeaveRequest.STATUS_APPROVED
        leave.reviewed_by = request.user
        leave.reviewed_at = timezone.now()
        leave.review_notes = request.data.get('notes', '')
        leave.save()
        log_action(request, 'APPROVE', 'LeaveRequest', str(leave.id), module='workforce')
        return Response(LeaveRequestSerializer(leave).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRStaff])
    def reject(self, request, pk=None):
        leave = self.get_object()
        if leave.status not in [LeaveRequest.STATUS_PENDING, LeaveRequest.STATUS_DRAFT]:
            return Response({'detail': 'Cannot reject this request.'}, status=400)
        forbid_during_workflow(leave)
        leave.status = LeaveRequest.STATUS_REJECTED
        leave.reviewed_by = request.user
        leave.reviewed_at = timezone.now()
        leave.review_notes = request.data.get('notes', '')
        leave.save()
        log_action(request, 'REJECT', 'LeaveRequest', str(leave.id), module='workforce')
        return Response(LeaveRequestSerializer(leave).data)

    @action(detail=True, methods=['post'])
    def submit(self, request, pk=None):
        leave = self.get_object()
        if leave.status != LeaveRequest.STATUS_DRAFT:
            return Response({'detail': 'Only draft requests can be submitted.'}, status=400)
        submit_record(request, 'LEAVE_REQUEST_APPROVAL', leave)
        return Response(LeaveRequestSerializer(leave).data)

    @action(detail=True, methods=['post'])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'LEAVE_REQUEST_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_approve(self, request, pk=None):
        obj = self.get_object()
        return approve_record(request, 'LEAVE_REQUEST_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_reject(self, request, pk=None):
        obj = self.get_object()
        return reject_record(request, 'LEAVE_REQUEST_APPROVAL', obj)


class OvertimeRequestViewSet(OwnRecordsMixin, FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('PENDING',)
    # Managers are the first approval step, so they see their team's requests.
    team_access = 'read'
    queryset = OvertimeRequest.objects.select_related('employee__person', 'workflow_request').order_by('-date')
    serializer_class = OvertimeRequestSerializer
    permission_classes = [IsInternalUser]
    filterset_fields = ['status', 'employee', 'date']

    @action(detail=True, methods=['post'], permission_classes=[IsHRStaff])
    def approve(self, request, pk=None):
        ot = self.get_object()
        if ot.status != OvertimeRequest.STATUS_PENDING:
            return Response({'detail': 'Only pending requests can be approved.'}, status=400)
        forbid_own_record(request.user, ot.employee)
        forbid_during_workflow(ot)
        hours_approved = request.data.get('hours_approved', ot.hours_requested)
        ot.status = OvertimeRequest.STATUS_APPROVED
        ot.hours_approved = hours_approved
        ot.approved_by = request.user
        ot.approved_at = timezone.now()
        ot.save()
        log_action(request, 'APPROVE', 'OvertimeRequest', str(ot.id), module='workforce')
        return Response(OvertimeRequestSerializer(ot).data)

    @action(detail=True, methods=['post'])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'OVERTIME_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_approve(self, request, pk=None):
        obj = self.get_object()
        return approve_record(request, 'OVERTIME_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_reject(self, request, pk=None):
        obj = self.get_object()
        return reject_record(request, 'OVERTIME_APPROVAL', obj)


class RosterViewSet(AuditMixin, ModelViewSet):
    queryset = Roster.objects.select_related('employee__person').order_by('-effective_date')
    serializer_class = RosterSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['employee']


class TransferViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('PENDING',)
    queryset = Transfer.objects.select_related(
        'employee__person', 'from_position', 'to_position'
    ).order_by('-created_at')
    serializer_class = TransferSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['status', 'movement_type', 'employee']

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def approve(self, request, pk=None):
        transfer = self.get_object()
        if transfer.status != Transfer.STATUS_PENDING:
            return Response({'detail': 'Only pending transfers can be approved.'}, status=400)
        forbid_during_workflow(transfer)
        transfer.status = Transfer.STATUS_APPROVED
        transfer.approved_by = request.user
        transfer.approved_at = timezone.now()
        transfer.save()
        log_action(request, 'APPROVE', 'Transfer', str(transfer.id), module='workforce')
        return Response(TransferSerializer(transfer).data)

    @action(detail=True, methods=['post'])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'TRANSFER_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_approve(self, request, pk=None):
        obj = self.get_object()
        return approve_record(request, 'TRANSFER_APPROVAL', obj)
    @action(detail=True, methods=['post'])
    def workflow_reject(self, request, pk=None):
        obj = self.get_object()
        return reject_record(request, 'TRANSFER_APPROVAL', obj)
    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def complete(self, request, pk=None):
        from apps.core_hr.models import Employee
        transfer = self.get_object()
        if transfer.status != Transfer.STATUS_APPROVED:
            return Response({'detail': 'Transfer must be approved before completion.'}, status=400)
        employee = transfer.employee
        employee.position = transfer.to_position
        employee.org_unit = transfer.to_position.org_unit
        if transfer.to_grade:
            employee.grade = transfer.to_grade
        employee.save()
        transfer.to_position.status = 'OCCUPIED'
        transfer.to_position.incumbent_employee = employee
        transfer.to_position.save()
        transfer.from_position.status = 'VACANT'
        transfer.from_position.incumbent_employee = None
        transfer.from_position.save()
        transfer.status = Transfer.STATUS_COMPLETED
        transfer.save()
        log_action(request, 'COMPLETE', 'Transfer', str(transfer.id), module='workforce')
        return Response(TransferSerializer(transfer).data)


class SeparationViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('INITIATED',)
    queryset = Separation.objects.select_related('employee__person').order_by('-notice_date')
    serializer_class = SeparationSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['status', 'separation_type']

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def approve(self, request, pk=None):
        sep = self.get_object()
        if sep.status != Separation.STATUS_INITIATED:
            return Response({'detail': 'Only initiated separations can be approved.'}, status=400)
        sep.status = Separation.STATUS_APPROVED
        sep.approved_by = request.user
        sep.approved_at = timezone.now()
        sep.save()
        log_action(request, 'APPROVE', 'Separation', str(sep.id), module='workforce')
        return Response(SeparationSerializer(sep).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def complete(self, request, pk=None):
        sep = self.get_object()
        if sep.status != Separation.STATUS_APPROVED:
            return Response({'detail': 'Separation must be approved before completion.'}, status=400)
        employee = sep.employee
        status_map = {
            Separation.TYPE_RESIGNATION: 'RESIGNED',
            Separation.TYPE_TERMINATION: 'TERMINATED',
            Separation.TYPE_RETIREMENT: 'RETIRED',
            Separation.TYPE_END_OF_CONTRACT: 'TERMINATED',
            Separation.TYPE_REDUNDANCY: 'TERMINATED',
            Separation.TYPE_DEATH: 'TERMINATED',
        }
        employee.employment_status = status_map.get(sep.separation_type, 'TERMINATED')
        employee.termination_date = sep.last_working_date
        employee.save()
        if employee.position:
            employee.position.status = 'VACANT'
            employee.position.incumbent_employee = None
            employee.position.save()
        sep.status = Separation.STATUS_COMPLETED
        sep.save()
        log_action(request, 'COMPLETE', 'Separation', str(sep.id), module='workforce')
        deactivate_login(request, employee, employee.employment_status)
        return Response(SeparationSerializer(sep).data)


class ShiftTemplateViewSet(AuditMixin, ModelViewSet):
    queryset = ShiftTemplate.objects.select_related('policy').order_by('name')
    serializer_class = ShiftTemplateSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['is_active', 'policy']
    search_fields = ['name']


class AttendanceExceptionViewSet(AuditMixin, ModelViewSet):
    queryset = AttendanceException.objects.select_related('log__employee__person', 'resolved_by').order_by('-detected_at')
    serializer_class = AttendanceExceptionSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['exception_type', 'is_resolved', 'log__employee']

    @action(detail=True, methods=['post'])
    def resolve(self, request, pk=None):
        exc = self.get_object()
        from django.utils import timezone
        exc.is_resolved = True
        exc.resolution_notes = request.data.get('resolution_notes', '')
        exc.resolved_by = request.user
        exc.resolved_at = timezone.now()
        exc.save()
        log_action(request, 'UPDATE', 'AttendanceException', str(exc.id), module='workforce')
        return Response(AttendanceExceptionSerializer(exc).data)


class HolidayCalendarViewSet(AuditMixin, ModelViewSet):
    queryset = HolidayCalendar.objects.all().order_by('-year', 'country')
    serializer_class = HolidayCalendarSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['year', 'country', 'is_active']


class HolidayCalendarEntryViewSet(AuditMixin, ModelViewSet):
    queryset = HolidayCalendarEntry.objects.select_related('calendar').order_by('date')
    serializer_class = HolidayCalendarEntrySerializer
    filterset_fields = {
        'calendar': ['exact'], 'calendar__year': ['exact'], 'holiday_type': ['exact'], 'is_paid': ['exact'],
    }

    def get_permissions(self):
        return [IsInternalUser()] if self.action in ['list', 'retrieve'] else [IsHRStaff()]

    def get_queryset(self):
        # Other countries' calendars stay reachable for HR by asking for one by id.
        if self.action == 'list' and not (
                self.request.user.is_hr_staff and self.request.query_params.get('calendar')):
            return local_holidays().select_related('calendar').order_by('date')
        if not self.request.user.is_hr_staff:
            return local_holidays().select_related('calendar')
        return super().get_queryset()

    @action(detail=False, methods=['get'])
    def leave_on_day(self, request):
        """Leave whose days this date affects. It is not recounted when a holiday changes,
        because some of it was entered by hand, so HR is shown whose to check."""
        day = parse_date(request.query_params.get('date', ''))
        if day is None:
            raise ValidationError({'date': ['Give a date.']})
        if not DAY_WEIGHT[work_week()[day.weekday()]]:
            return Response([])
        leave = LeaveRequest.objects.filter(
            start_date__lte=day, end_date__gte=day, leave_type__is_paid=True, leave_type__counts_every_day=False,
            status__in=(LeaveRequest.STATUS_DRAFT, LeaveRequest.STATUS_PENDING, LeaveRequest.STATUS_APPROVED),
        ).select_related('employee__person', 'leave_type', 'workflow_request').order_by('employee__person__legal_name')
        return Response(LeaveRequestSerializer(leave, many=True).data)


class LeavePolicyViewSet(AuditMixin, ModelViewSet):
    queryset = LeavePolicy.objects.select_related('leave_type', 'grade').order_by('leave_type', 'grade')
    serializer_class = LeavePolicySerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['leave_type', 'grade', 'employment_type', 'is_active']
    ordering_fields = ['leave_type__name', 'min_service_months', 'days_entitled']

    def get_serializer_context(self):
        return {**super().get_serializer_context(), 'people': people_per_policy()}


class LeaveDocumentViewSet(OwnRecordsMixin, AuditMixin, ModelViewSet):
    employee_path = 'leave_request__employee'
    queryset = LeaveDocument.objects.select_related('leave_request').order_by('-uploaded_at')
    serializer_class = LeaveDocumentSerializer
    permission_classes = [IsInternalUser]
    filterset_fields = ['leave_request', 'document_type']
    http_method_names = ['get', 'post', 'head', 'options']
