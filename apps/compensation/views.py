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

from apps.workflow.actions import approve_record, reject_record, submit_record
from .models import SalaryComponent, GradeBand, EmployeePackage, CompensationChange, BonusCycle, BonusAllocation
from .serializers import (
    SalaryComponentSerializer, GradeBandSerializer, EmployeePackageSerializer, check_total, clean_components,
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
        'employee__person', 'approved_by', 'created_by', 'workflow_request'
    ).prefetch_related('workflow_request__history').order_by('-effective_date')
    serializer_class = EmployeePackageSerializer
    permission_classes = [IsHRMaker]
    filterset_fields = ['employee', 'status']

    def get_queryset(self):
        packages = super().get_queryset().with_stage(timezone.localdate())
        stage = self.request.query_params.get('stage') if self.request else None
        return packages.filter(stage=stage) if stage else packages

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @action(detail=True, methods=['post'], permission_classes=[IsHRMaker])
    def add_breakdown(self, request, pk=None):
        """Splits an approved package that was saved as a single figure. The approved total
        stays as it is, so this needs no new approval."""
        pkg = self.get_object()
        forbid_own_record(request.user, pkg.employee)
        if pkg.components:
            return Response({'detail': 'This package already has a breakdown. Create a new package to change it.'}, status=400)
        items = clean_components(request.data.get('components'))
        check_total(items, pkg.total_ctc)
        pkg.components = items
        pkg.save(update_fields=['components', 'updated_at'])
        log_action(request, 'ADD_BREAKDOWN', 'EmployeePackage', str(pkg.pk), module='compensation',
                   after_json={'components': items})
        return Response(self.get_serializer(pkg).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRMaker])
    def submit_for_approval(self, request, pk=None):
        pkg = self.get_object()
        if pkg.status != EmployeePackage.STATUS_DRAFT:
            return Response({'detail': 'Only draft packages can be submitted.'}, status=400)
        return submit_record(request, 'COMPENSATION_PACKAGE_APPROVAL', pkg)
    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def approve(self, request, pk=None):
        pkg = self.get_object()
        return approve_record(request, 'COMPENSATION_PACKAGE_APPROVAL', pkg)
    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def reject(self, request, pk=None):
        pkg = self.get_object()
        return reject_record(request, 'COMPENSATION_PACKAGE_APPROVAL', pkg)


class EmployeeSalaryListView(generics.ListAPIView):
    """
    Read-only, one row per employee, showing the compensation package they are
    paid today (if any) and the next approved one. Distinct from EmployeePackageViewSet,
    which lists every package record (drafts/history/superseded included).
    """
    serializer_class = EmployeeSalarySerializer
    permission_classes = [IsHRMaker]
    filterset_fields = ['org_unit', 'grade', 'employment_status']
    search_fields = ['employee_number', 'person__legal_name']

    def get_queryset(self):
        today = timezone.localdate()
        theirs = EmployeePackage.objects.filter(employee=OuterRef('pk'))
        current, upcoming = theirs.in_effect(today), theirs.starting_after(today)
        return Employee.objects.select_related('person', 'position', 'org_unit', 'grade').annotate(
            current_salary=Subquery(current.values('total_ctc')[:1]),
            salary_currency=Subquery(current.values('currency')[:1]),
            salary_effective_date=Subquery(current.values('effective_date')[:1]),
            next_salary=Subquery(upcoming.values('total_ctc')[:1]),
            next_currency=Subquery(upcoming.values('currency')[:1]),
            next_effective_date=Subquery(upcoming.values('effective_date')[:1]),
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
