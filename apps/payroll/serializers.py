from rest_framework import serializers
from apps.accounts.guards import ControlledFieldsMixin, employee_belongs_to
from .bank_details import pending_change
from .models import (
    PayrollCalendar, PayrollElement, EmployeePayrollProfile, BankDetailChange,
    PayrollRun, PayslipLine, Payslip, PayrollAdjustment, PayrollGLPosting,
    AccountingIntegration,
)


class PayrollCalendarSerializer(serializers.ModelSerializer):
    created_by_display = serializers.SerializerMethodField()

    class Meta:
        model = PayrollCalendar
        fields = [
            'id', 'code', 'name', 'pay_group', 'frequency', 'is_active',
            'created_by', 'created_by_display', 'created_at', 'updated_at',
        ]
        read_only_fields = ['created_by', 'id', 'created_at', 'updated_at', 'created_by_display']

    def get_created_by_display(self, obj):
        if not obj.created_by:
            return None
        return obj.created_by.get_full_name() or obj.created_by.username


class PayrollElementSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollElement
        fields = [
            'id', 'code', 'name', 'category', 'is_taxable', 'is_pensionable',
            'formula', 'gl_account', 'display_order', 'is_active', 'created_at',
        ]
        read_only_fields = ['id', 'created_at']


class BankDetailChangeSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='profile.employee.person.legal_name', read_only=True)
    requested_by_name = serializers.SerializerMethodField()
    decided_by_name = serializers.SerializerMethodField()
    can_approve = serializers.SerializerMethodField()

    class Meta:
        model = BankDetailChange
        fields = [
            'id', 'profile', 'employee_name', 'bank_name', 'bank_account_number', 'bank_code', 'previous',
            'status', 'requested_by', 'requested_by_name', 'decided_by', 'decided_by_name', 'decided_at',
            'comment', 'can_approve', 'created_at',
        ]
        read_only_fields = fields

    def get_requested_by_name(self, obj):
        return (obj.requested_by.get_full_name() or obj.requested_by.username) if obj.requested_by else ''

    def get_decided_by_name(self, obj):
        return (obj.decided_by.get_full_name() or obj.decided_by.username) if obj.decided_by else ''

    def get_can_approve(self, obj):
        user = getattr(self.context.get('request'), 'user', None)
        return bool(
            user and obj.status == BankDetailChange.STATUS_PENDING
            and user.has_role('HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN')
            and obj.requested_by_id != user.pk and not employee_belongs_to(obj.profile.employee, user))


class EmployeePayrollProfileSerializer(serializers.ModelSerializer):
    # New bank details that someone else still has to approve; the ones on the profile are in use.
    pending_bank_change = serializers.SerializerMethodField()
    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)
    employee_number = serializers.CharField(source='employee.employee_number', read_only=True)
    calendar_display = serializers.CharField(source='calendar.name', read_only=True)

    class Meta:
        model = EmployeePayrollProfile
        fields = [
            'id', 'employee', 'employee_name', 'employee_number',
            'calendar', 'calendar_display',
            'bank_name', 'bank_account_number', 'bank_code', 'pending_bank_change', 'pension_scheme',
            'is_active', 'workflow_request', 'created_at', 'updated_at',
        ]
        read_only_fields = ['workflow_request', 'id', 'employee_name', 'employee_number', 'calendar_display', 'created_at', 'updated_at']
        extra_kwargs = {
            'bank_name': {'required': True, 'allow_blank': False},
            'bank_account_number': {'required': True, 'allow_blank': False},
        }

    def validate_employee(self, employee):
        # Otherwise one person's approved bank account could be handed to another.
        if self.instance is not None and employee != self.instance.employee:
            raise serializers.ValidationError("A profile can't be moved to another employee.")
        return employee

    def get_pending_bank_change(self, obj):
        change = pending_change(obj)
        return BankDetailChangeSerializer(change, context=self.context).data if change else None


class PayrollRunSerializer(ControlledFieldsMixin, serializers.ModelSerializer):
    manual_transitions = {('DRAFT', 'PROCESSING'), ('PROCESSING', 'DRAFT')}

    calendar_display = serializers.CharField(source='calendar.name', read_only=True)
    created_by_display = serializers.SerializerMethodField()
    approved_by_display = serializers.SerializerMethodField()
    prepared_by = serializers.SerializerMethodField()

    class Meta:
        model = PayrollRun
        fields = [
            'id', 'calendar', 'calendar_display', 'period_start', 'period_end',
            'status', 'pay_date', 'total_gross', 'total_deductions', 'total_net',
            'employee_count', 'calculation_notes', 'processed_by', 'prepared_by', 'approved_by', 'approved_by_display',
            'approved_at', 'locked_at', 'workflow_request',
            'created_by', 'created_by_display', 'created_at', 'updated_at',
        ]
        read_only_fields = ['processed_by', 'approved_by', 'workflow_request', 'created_by',
            'id', 'total_gross', 'total_deductions', 'total_net', 'employee_count', 'calculation_notes',
            'approved_at', 'locked_at', 'calendar_display', 'created_by_display',
            'approved_by_display', 'created_at', 'updated_at',
        ]

    def get_prepared_by(self, obj):
        return [{'id': str(u.pk), 'name': u.get_full_name() or u.username} for u in obj.prepared_by.all()]

    def get_created_by_display(self, obj):
        if not obj.created_by:
            return None
        return obj.created_by.get_full_name() or obj.created_by.username

    def get_approved_by_display(self, obj):
        if not obj.approved_by:
            return None
        return obj.approved_by.get_full_name() or obj.approved_by.username


class PayslipLineSerializer(serializers.ModelSerializer):
    element_display = serializers.CharField(source='element.name', read_only=True)
    element_category = serializers.CharField(source='element.category', read_only=True)
    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)

    class Meta:
        model = PayslipLine
        fields = [
            'id', 'payroll_run', 'employee', 'employee_name',
            'element', 'element_display', 'element_category',
            'amount', 'taxable_amount', 'is_deduction', 'source', 'note',
        ]
        read_only_fields = ['id', 'source', 'element_display', 'element_category', 'employee_name']


class PayslipSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)
    employee_number = serializers.CharField(source='employee.employee_number', read_only=True)
    payroll_period = serializers.SerializerMethodField()

    class Meta:
        model = Payslip
        fields = [
            'id', 'payroll_run', 'payroll_period', 'employee', 'employee_name', 'employee_number',
            'basic_pay', 'total_allowances', 'gross_pay', 'total_deductions',
            'tax_amount', 'pension_amount', 'employer_contributions', 'net_pay', 'payslip_date',
            'is_locked', 'generated_at',
        ]
        read_only_fields = ['id', 'employee_name', 'employee_number', 'payroll_period', 'generated_at']

    def get_payroll_period(self, obj):
        return f"{obj.payroll_run.period_start} to {obj.payroll_run.period_end}"


class PayrollAdjustmentSerializer(ControlledFieldsMixin, serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)
    element_display = serializers.CharField(source='element.name', read_only=True)
    approved_by_display = serializers.SerializerMethodField()

    class Meta:
        model = PayrollAdjustment
        fields = [
            'id', 'payroll_run', 'employee', 'employee_name',
            'element', 'element_display', 'amount', 'reason', 'status',
            'approved_by', 'approved_by_display', 'workflow_request',
            'created_by', 'created_at', 'updated_at',
        ]
        read_only_fields = ['approved_by', 'workflow_request', 'created_by', 'id', 'employee_name', 'element_display', 'approved_by_display', 'created_at', 'updated_at']

    def get_approved_by_display(self, obj):
        if not obj.approved_by:
            return None
        return obj.approved_by.get_full_name() or obj.approved_by.username


class PayrollGLPostingSerializer(ControlledFieldsMixin, serializers.ModelSerializer):
    controlled_fields = ('is_posted',)

    cost_center_display = serializers.CharField(source='cost_center.name', read_only=True, default='')

    class Meta:
        model = PayrollGLPosting
        fields = [
            'id', 'payroll_run', 'gl_account', 'entry_type', 'description', 'amount',
            'cost_center', 'cost_center_display', 'posting_date', 'is_posted', 'posted_at',
            'sent_to_accounting_at',
        ]
        read_only_fields = ['id', 'cost_center_display', 'posted_at', 'sent_to_accounting_at']


class AccountingIntegrationSerializer(serializers.ModelSerializer):
    """
    Never exposes the raw api_key. `api_key_set` tells the frontend whether one
    is already stored; the write-only `api_key` field only overwrites it when a
    non-empty value is actually submitted.
    """
    api_key = serializers.CharField(write_only=True, required=False, allow_blank=True)
    api_key_set = serializers.SerializerMethodField()
    is_configured = serializers.BooleanField(read_only=True)
    updated_by_display = serializers.SerializerMethodField()

    class Meta:
        model = AccountingIntegration
        fields = [
            'id', 'name', 'api_url', 'api_key', 'api_key_set',
            'auth_header_name', 'auth_header_prefix', 'is_configured',
            'last_test_at', 'last_test_success', 'last_test_detail',
            'updated_by_display', 'updated_at',
        ]
        read_only_fields = [
            'id', 'api_key_set', 'is_configured', 'last_test_at',
            'last_test_success', 'last_test_detail', 'updated_by_display', 'updated_at',
        ]

    def get_api_key_set(self, obj):
        return bool(obj.api_key)

    def get_updated_by_display(self, obj):
        if not obj.updated_by:
            return None
        return obj.updated_by.get_full_name() or obj.updated_by.username

    def update(self, instance, validated_data):
        new_key = validated_data.pop('api_key', None)
        if new_key:
            instance.api_key = new_key
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        return instance
