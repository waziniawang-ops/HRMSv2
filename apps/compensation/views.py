from django.db.models import OuterRef, Subquery
from django.utils import timezone
from rest_framework import generics
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet
from apps.audit.mixins import AuditMixin
from apps.audit.utils import log_action
from apps.accounts.guards import FrozenRecordMixin, forbid_own_record
from apps.accounts.permissions import IsHRStaff, IsHRMaker, IsHRChecker, IsSystemAdmin
from apps.core_hr.models import Employee

from .models import SalaryComponent, GradeBand, EmployeePackage, CompensationChange, BonusCycle, BonusAllocation
from .serializers import (
    SalaryComponentSerializer, GradeBandSerializer, EmployeePackageSerializer,
    EmployeeSalarySerializer, CompensationChangeSerializer, BonusCycleSerializer, BonusAllocationSerializer,
)


class SalaryComponentViewSet(AuditMixin, ModelViewSet):
    queryset = SalaryComponent.objects.all().order_by('name')
    serializer_class = SalaryComponentSerializer
    filterset_fields = ['category', 'is_active', 'is_taxable', 'is_pensionable']
    search_fields = ['code', 'name']

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsHRStaff()]
        return [IsSystemAdmin()]


class GradeBandViewSet(AuditMixin, ModelViewSet):
    queryset = GradeBand.objects.select_related('grade', 'component').order_by('grade', 'component')
    serializer_class = GradeBandSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['grade', 'component', 'is_active']


class EmployeePackageViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('DRAFT',)
    queryset = EmployeePackage.objects.select_related(
        'employee__person', 'approved_by', 'created_by'
    ).order_by('-effective_date')
    serializer_class = EmployeePackageSerializer
    permission_classes = [IsHRMaker]
    filterset_fields = ['employee', 'status']

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @action(detail=True, methods=['post'], permission_classes=[IsHRMaker])
    def submit_for_approval(self, request, pk=None):
        pkg = self.get_object()
        if pkg.status != EmployeePackage.STATUS_DRAFT:
            return Response({'detail': 'Only draft packages can be submitted.'}, status=400)
        from apps.workflow.engine import WorkflowEngine
        engine = WorkflowEngine('COMPENSATION_PACKAGE_APPROVAL')
        if not pkg.workflow_request:
            wf_req = engine.create_request(request.user, 'EmployeePackage', pkg.id)
            pkg.workflow_request = wf_req
            pkg.save(update_fields=['workflow_request'])
        wf_req = engine.submit(request, pkg.workflow_request)
        from apps.workflow.serializers import WorkflowRequestSerializer
        return Response(WorkflowRequestSerializer(wf_req).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def approve(self, request, pk=None):
        pkg = self.get_object()
        if not pkg.workflow_request:
            return Response({'detail': 'No workflow request.'}, status=400)
        from apps.workflow.engine import WorkflowEngine
        from apps.workflow.models import WorkflowRequest
        engine = WorkflowEngine('COMPENSATION_PACKAGE_APPROVAL')
        forbid_own_record(request.user, pkg.employee)
        wf_req = engine.approve(request, pkg.workflow_request, request.data.get('comment', ''))
        if wf_req.status == WorkflowRequest.STATUS_APPROVED:
            EmployeePackage.objects.filter(
                employee=pkg.employee, status=EmployeePackage.STATUS_ACTIVE
            ).update(status=EmployeePackage.STATUS_SUPERSEDED, valid_to=pkg.effective_date)
            pkg.status = EmployeePackage.STATUS_ACTIVE
            pkg.approved_by = request.user
            pkg.approved_at = timezone.now()
            pkg.save(update_fields=['status', 'approved_by', 'approved_at', 'updated_at'])
        from apps.workflow.serializers import WorkflowRequestSerializer
        return Response(WorkflowRequestSerializer(wf_req).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def reject(self, request, pk=None):
        pkg = self.get_object()
        if not pkg.workflow_request:
            return Response({'detail': 'No workflow request.'}, status=400)
        from apps.workflow.engine import WorkflowEngine
        engine = WorkflowEngine('COMPENSATION_PACKAGE_APPROVAL')
        wf_req = engine.reject(request, pkg.workflow_request, request.data.get('comment', ''))
        # Still a draft: it can be corrected and sent for approval again.
        pkg.workflow_request = None
        pkg.save(update_fields=['workflow_request', 'updated_at'])
        from apps.workflow.serializers import WorkflowRequestSerializer
        return Response(WorkflowRequestSerializer(wf_req).data)


class EmployeeSalaryListView(generics.ListAPIView):
    """
    Read-only, one row per employee, showing their currently active
    compensation package (if any). Distinct from EmployeePackageViewSet,
    which lists every package record (drafts/history/superseded included).
    """
    serializer_class = EmployeeSalarySerializer
    permission_classes = [IsHRMaker]
    filterset_fields = ['org_unit', 'grade', 'employment_status']
    search_fields = ['employee_number', 'person__legal_name']

    def get_queryset(self):
        active_packages = EmployeePackage.objects.filter(
            employee=OuterRef('pk'), status=EmployeePackage.STATUS_ACTIVE
        ).order_by('-effective_date')
        return Employee.objects.select_related('person', 'position', 'org_unit', 'grade').annotate(
            current_salary=Subquery(active_packages.values('total_ctc')[:1]),
            salary_currency=Subquery(active_packages.values('currency')[:1]),
            salary_effective_date=Subquery(active_packages.values('effective_date')[:1]),
        ).order_by('employee_number')


class CompensationChangeViewSet(AuditMixin, ModelViewSet):
    queryset = CompensationChange.objects.select_related('employee__person', 'created_by').order_by('-created_at')
    serializer_class = CompensationChangeSerializer
    permission_classes = [IsHRMaker]
    filterset_fields = ['employee', 'change_type', 'status']

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class BonusCycleViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('DRAFT', 'OPEN')
    queryset = BonusCycle.objects.select_related('created_by').order_by('-year', 'name')
    serializer_class = BonusCycleSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['year', 'bonus_type', 'status']

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @action(detail=True, methods=['post'], permission_classes=[IsHRMaker])
    def open_cycle(self, request, pk=None):
        cycle = self.get_object()
        if cycle.status != BonusCycle.STATUS_DRAFT:
            return Response({'detail': 'Only draft cycles can be opened.'}, status=400)
        cycle.status = BonusCycle.STATUS_OPEN
        cycle.save(update_fields=['status', 'updated_at'])
        log_action(request, 'OPEN', 'BonusCycle', str(cycle.id), module='compensation')
        return Response(BonusCycleSerializer(cycle).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def close_cycle(self, request, pk=None):
        cycle = self.get_object()
        if cycle.status != BonusCycle.STATUS_OPEN:
            return Response({'detail': 'Only open cycles can be closed.'}, status=400)
        cycle.status = BonusCycle.STATUS_CLOSED
        cycle.approved_by = request.user
        cycle.approved_at = timezone.now()
        cycle.save(update_fields=['status', 'approved_by', 'approved_at', 'updated_at'])
        return Response(BonusCycleSerializer(cycle).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def mark_paid(self, request, pk=None):
        cycle = self.get_object()
        if cycle.status != BonusCycle.STATUS_CLOSED:
            return Response({'detail': 'Only closed cycles can be marked as paid.'}, status=400)
        cycle.status = BonusCycle.STATUS_PAID
        cycle.save(update_fields=['status', 'updated_at'])
        return Response(BonusCycleSerializer(cycle).data)


class BonusAllocationViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('PENDING',)
    queryset = BonusAllocation.objects.select_related(
        'cycle', 'employee__person', 'approved_by'
    ).order_by('-created_at')
    serializer_class = BonusAllocationSerializer
    permission_classes = [IsHRStaff]
    filterset_fields = ['cycle', 'employee', 'status']

    def perform_create(self, serializer):
        serializer.save(recommended_by=self.request.user)

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def approve(self, request, pk=None):
        alloc = self.get_object()
        if alloc.status != BonusAllocation.STATUS_PENDING:
            return Response({'detail': 'Only pending allocations can be approved.'}, status=400)
        forbid_own_record(request.user, alloc.employee)
        approved_amount = request.data.get('approved_amount', alloc.recommended_amount)
        alloc.status = BonusAllocation.STATUS_APPROVED
        alloc.approved_amount = approved_amount
        alloc.approved_by = request.user
        alloc.save(update_fields=['status', 'approved_amount', 'approved_by'])
        return Response(BonusAllocationSerializer(alloc).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def reject(self, request, pk=None):
        alloc = self.get_object()
        if alloc.status != BonusAllocation.STATUS_PENDING:
            return Response({'detail': 'Only pending allocations can be rejected.'}, status=400)
        alloc.status = BonusAllocation.STATUS_REJECTED
        alloc.save(update_fields=['status'])
        return Response(BonusAllocationSerializer(alloc).data)
