from decimal import Decimal

from rest_framework import serializers
from apps.accounts.guards import ControlledFieldsMixin
from apps.core_hr.models import Employee
from .models import SalaryComponent, GradeBand, EmployeePackage, CompensationChange, BonusCycle, BonusAllocation


def clean_components(items):
    """A monthly salary split into components, checked and in the stored shape."""
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise serializers.ValidationError('Must be a list of components.')
    known, cleaned = {str(c.pk): c for c in SalaryComponent.objects.all()}, []
    by_code = {c.code: c for c in known.values()}
    for item in items:
        component = known.get(str(item.get('component_id'))) or by_code.get(item.get('code'))
        if component is None:
            raise serializers.ValidationError('Unknown salary component.')
        if any(c['component_id'] == str(component.pk) for c in cleaned):
            raise serializers.ValidationError(f'{component.name} is listed twice.')
        try:
            amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0).run_validation(item.get('amount'))
        except serializers.ValidationError as exc:
            raise serializers.ValidationError(f'{component.name}: {exc.detail[0]}')
        cleaned.append({
            'component_id': str(component.pk), 'code': component.code,
            'component_name': component.name, 'amount': str(amount),
        })
    return cleaned


def check_total(items, total):
    added = sum(Decimal(str(i.get('amount') or 0)) for i in items)
    if total is None or added != total:
        raise serializers.ValidationError({'components': [f'The components add up to {added}, not {total}.']})


class SalaryComponentSerializer(serializers.ModelSerializer):
    class Meta:
        model = SalaryComponent
        fields = [
            'id', 'code', 'name', 'category', 'default_amount',
            'is_pensionable', 'is_taxable', 'is_active', 'created_at',
        ]
        read_only_fields = ['id', 'created_at']


class GradeBandSerializer(serializers.ModelSerializer):
    grade_display = serializers.CharField(source='grade.grade_name', read_only=True)
    component_display = serializers.CharField(source='component.name', read_only=True)

    class Meta:
        model = GradeBand
        fields = [
            'id', 'grade', 'grade_display', 'component', 'component_display',
            'min_amount', 'mid_amount', 'max_amount', 'currency', 'is_active', 'updated_at',
        ]
        read_only_fields = ['id', 'grade_display', 'component_display', 'updated_at']


class EmployeePackageSerializer(ControlledFieldsMixin, serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)
    employee_number = serializers.CharField(source='employee.employee_number', read_only=True)
    approved_by_display = serializers.SerializerMethodField()
    # Where it stands today: DRAFT, SCHEDULED, ACTIVE or SUPERSEDED.
    stage = serializers.SerializerMethodField()
    # Where its approval stands, or null if it was never sent.
    approval_status = serializers.CharField(source='workflow_request.status', read_only=True, default=None)
    approval_comment = serializers.SerializerMethodField()

    class Meta:
        model = EmployeePackage
        fields = [
            'id', 'employee', 'employee_name', 'employee_number',
            'effective_date', 'valid_to', 'total_ctc', 'currency', 'status', 'stage',
            'components', 'workflow_request', 'approval_status', 'approval_comment', 'approved_by', 'approved_by_display',
            'approved_at', 'created_by', 'created_at', 'updated_at',
        ]
        read_only_fields = ['workflow_request', 'approved_by',
            'id', 'employee_name', 'employee_number', 'approved_by_display',
            'approved_at', 'created_by', 'created_at', 'updated_at',
        ]

    def validate_components(self, items):
        return clean_components(items)

    def validate(self, data):
        data = super().validate(data)
        items = data.get('components', getattr(self.instance, 'components', None))
        if items and ('components' in data or 'total_ctc' in data):
            check_total(items, data.get('total_ctc', getattr(self.instance, 'total_ctc', None)))
        return data

    def get_stage(self, obj):
        # A package that has just been created didn't come from the view's query.
        return getattr(obj, 'stage', obj.status)

    def get_approval_comment(self, obj):
        """Why it was sent back, while it is waiting to be corrected."""
        workflow = obj.workflow_request
        if workflow is None or workflow.status not in ('REJECTED', 'RETURNED'):
            return ''
        reasons = [h for h in workflow.history.all() if h.to_status == workflow.status]
        return max(reasons, key=lambda h: h.created_at).comment if reasons else ''

    def get_approved_by_display(self, obj):
        if not obj.approved_by:
            return None
        return obj.approved_by.get_full_name() or obj.approved_by.username


class EmployeeSalarySerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    position_display = serializers.CharField(source='position.title', read_only=True, default='')
    org_unit_display = serializers.CharField(source='org_unit.name', read_only=True, default='')
    grade_display = serializers.CharField(source='grade.grade_name', read_only=True, default='')
    current_salary = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True, allow_null=True)
    salary_currency = serializers.CharField(read_only=True, allow_null=True)
    salary_effective_date = serializers.DateField(read_only=True, allow_null=True)
    # The next approved change, if there is one.
    next_salary = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True, allow_null=True)
    next_currency = serializers.CharField(read_only=True, allow_null=True)
    next_effective_date = serializers.DateField(read_only=True, allow_null=True)

    class Meta:
        model = Employee
        fields = [
            'id', 'employee_number', 'full_name', 'employment_status',
            'position_display', 'org_unit_display', 'grade_display',
            'current_salary', 'salary_currency', 'salary_effective_date',
            'next_salary', 'next_currency', 'next_effective_date',
        ]


class CompensationChangeSerializer(ControlledFieldsMixin, serializers.ModelSerializer):
    # No approval action exists for these yet: makers submit, HR Admin decides.
    manual_transitions = {('DRAFT', 'SUBMITTED'), ('SUBMITTED', 'DRAFT')}
    controlled_exempt_roles = ('HR_ADMIN', 'SYSTEM_ADMIN')

    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)
    created_by_display = serializers.SerializerMethodField()

    class Meta:
        model = CompensationChange
        fields = [
            'id', 'employee', 'employee_name', 'change_type',
            'previous_package', 'new_package', 'effective_date', 'reason',
            'status', 'workflow_request', 'created_by', 'created_by_display',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['workflow_request', 'id', 'employee_name', 'created_by', 'created_by_display', 'created_at', 'updated_at']

    def get_created_by_display(self, obj):
        if not obj.created_by:
            return None
        return obj.created_by.get_full_name() or obj.created_by.username


class BonusCycleSerializer(ControlledFieldsMixin, serializers.ModelSerializer):
    created_by_display = serializers.SerializerMethodField()
    allocation_count = serializers.SerializerMethodField()

    class Meta:
        model = BonusCycle
        fields = [
            'id', 'name', 'year', 'bonus_type', 'budget_pool', 'currency',
            'status', 'approved_by', 'approved_at', 'created_by', 'created_by_display',
            'allocation_count', 'created_at', 'updated_at',
        ]
        read_only_fields = ['approved_by',
            'id', 'approved_at', 'created_by', 'created_by_display', 'allocation_count', 'created_at', 'updated_at',
        ]

    def get_created_by_display(self, obj):
        if not obj.created_by:
            return None
        return obj.created_by.get_full_name() or obj.created_by.username

    def get_allocation_count(self, obj):
        return obj.allocations.count()


class BonusAllocationSerializer(ControlledFieldsMixin, serializers.ModelSerializer):
    controlled_fields = ('status', 'approved_amount')

    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)
    employee_number = serializers.CharField(source='employee.employee_number', read_only=True)
    cycle_name = serializers.CharField(source='cycle.name', read_only=True)
    approved_by_display = serializers.SerializerMethodField()

    class Meta:
        model = BonusAllocation
        fields = [
            'id', 'cycle', 'cycle_name', 'employee', 'employee_name', 'employee_number',
            'recommended_amount', 'approved_amount', 'performance_rating', 'status',
            'notes', 'recommended_by', 'approved_by', 'approved_by_display', 'created_at',
        ]
        read_only_fields = ['recommended_by', 'approved_by',
            'id', 'employee_name', 'employee_number', 'cycle_name', 'approved_by_display', 'created_at',
        ]

    def get_approved_by_display(self, obj):
        if not obj.approved_by:
            return None
        return obj.approved_by.get_full_name() or obj.approved_by.username
