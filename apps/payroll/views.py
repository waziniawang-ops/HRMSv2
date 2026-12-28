from django.db import transaction
from django.db.models import Prefetch, Q
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet, ReadOnlyModelViewSet
from apps.audit.mixins import AuditMixin
from apps.audit.utils import log_action
from apps.accounts.guards import FrozenRecordMixin, OwnRecordsMixin, forbid_own_record
from apps.accounts.permissions import (
    IsHRChecker, IsInternalUser, IsPayrollMaker, IsPayrollStaff, IsSystemAdmin,
)
from apps.core_hr.models import Employee, SystemSetting

from . import bank_details, calculation
from .models import (
    PayrollCalendar, PayrollElement, EmployeePayrollProfile, BankDetailChange,
    PayrollRun, PayslipLine, Payslip, PayrollAdjustment, PayrollGLPosting,
    AccountingIntegration,
)
from .serializers import (
    PayrollCalendarSerializer, PayrollElementSerializer, EmployeePayrollProfileSerializer,
    BankDetailChangeSerializer,
    PayrollRunSerializer, PayslipLineSerializer, PayslipSerializer,
    PayrollAdjustmentSerializer, PayrollGLPostingSerializer, AccountingIntegrationSerializer,
)

NET_PAY_ACCOUNT_KEY = 'PAYROLL_GL_NET_PAY_ACCOUNT'
CONTRIBUTIONS_ACCOUNT_KEY = 'PAYROLL_GL_CONTRIBUTIONS_PAYABLE_ACCOUNT'
NET_PAY_ACCOUNT_DEFAULT = '2100'
CONTRIBUTIONS_ACCOUNT_DEFAULT = '2200'


class PayrollGLSettingsView(APIView):
    """
    GET — returns the GL accounts used by GL posting auto-generation.
          All authenticated internal users can read.
    PUT — updates the accounts. System Admin only.
    """

    def get_permissions(self):
        if self.request.method == 'GET':
            return [IsInternalUser()]
        return [IsSystemAdmin()]

    def get(self, request):
        net_pay, _ = SystemSetting.objects.get_or_create(
            key=NET_PAY_ACCOUNT_KEY,
            defaults={'value': NET_PAY_ACCOUNT_DEFAULT, 'description': 'GL account credited for net pay payable when generating GL postings'},
        )
        contributions, _ = SystemSetting.objects.get_or_create(
            key=CONTRIBUTIONS_ACCOUNT_KEY,
            defaults={'value': CONTRIBUTIONS_ACCOUNT_DEFAULT, 'description': 'GL account credited for employer contributions payable when generating GL postings'},
        )
        return Response({
            'net_pay_account': net_pay.value,
            'contributions_payable_account': contributions.value,
        })

    def put(self, request):
        net_pay_account = request.data.get('net_pay_account', '').strip()
        contributions_payable_account = request.data.get('contributions_payable_account', '').strip()
        if not net_pay_account or not contributions_payable_account:
            return Response({'detail': 'Both net_pay_account and contributions_payable_account are required.'}, status=400)

        net_pay, _ = SystemSetting.objects.update_or_create(
            key=NET_PAY_ACCOUNT_KEY,
            defaults={'value': net_pay_account, 'updated_by': request.user,
                      'description': 'GL account credited for net pay payable when generating GL postings'},
        )
        contributions, _ = SystemSetting.objects.update_or_create(
            key=CONTRIBUTIONS_ACCOUNT_KEY,
            defaults={'value': contributions_payable_account, 'updated_by': request.user,
                      'description': 'GL account credited for employer contributions payable when generating GL postings'},
        )
        log_action(request, 'UPDATE', 'SystemSetting', NET_PAY_ACCOUNT_KEY, module='payroll',
                   after_json={'net_pay_account': net_pay.value, 'contributions_payable_account': contributions.value})
        return Response({
            'net_pay_account': net_pay.value,
            'contributions_payable_account': contributions.value,
        })


class AccountingIntegrationSettingsView(APIView):
    """
    GET — returns the accounting integration config (API key never included, only
          whether one is set). Readable by HR/payroll staff so the GL Postings page
          can decide whether to enable "Send to Accounting System".
    PUT — updates the config. System Admin only.
    """

    def get_permissions(self):
        if self.request.method == 'GET':
            return [IsPayrollStaff()]
        return [IsSystemAdmin()]

    def get(self, request):
        integration = AccountingIntegration.get_settings()
        return Response(AccountingIntegrationSerializer(integration).data)

    def put(self, request):
        integration = AccountingIntegration.get_settings()
        serializer = AccountingIntegrationSerializer(integration, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save(updated_by=request.user)
        log_action(request, 'UPDATE', 'AccountingIntegration', 'settings', module='payroll')
        return Response(AccountingIntegrationSerializer(integration).data)


class AccountingIntegrationTestView(APIView):
    permission_classes = [IsSystemAdmin]

    def post(self, request):
        integration = AccountingIntegration.get_settings()
        if not integration.is_configured:
            return Response({'detail': 'Set the API URL and API key before testing.'}, status=400)

        import requests
        headers = _accounting_auth_headers(integration)
        try:
            resp = requests.post(
                integration.api_url,
                json={'test': True, 'source': 'HRMSv2'},
                headers=headers,
                timeout=8,
            )
            success = resp.ok
            detail = f'HTTP {resp.status_code}' if success else f'HTTP {resp.status_code}: {resp.text[:200]}'
        except requests.RequestException as exc:
            success = False
            detail = str(exc)[:500]

        integration.last_test_at = timezone.now()
        integration.last_test_success = success
        integration.last_test_detail = detail
        integration.save(update_fields=['last_test_at', 'last_test_success', 'last_test_detail'])
        log_action(request, 'TEST_CONNECTION', 'AccountingIntegration', 'settings', module='payroll')
        return Response(AccountingIntegrationSerializer(integration).data, status=200 if success else 502)


def _accounting_auth_headers(integration):
    headers = {'Content-Type': 'application/json'}
    if integration.auth_header_name:
        prefix = f'{integration.auth_header_prefix} ' if integration.auth_header_prefix else ''
        headers[integration.auth_header_name] = f'{prefix}{integration.api_key}'
    return headers


class PayrollCalendarViewSet(AuditMixin, ModelViewSet):
    queryset = PayrollCalendar.objects.all().order_by('name')
    serializer_class = PayrollCalendarSerializer
    filterset_fields = ['pay_group', 'is_active']
    search_fields = ['code', 'name']

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsPayrollStaff()]
        return [IsSystemAdmin()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class PayrollElementViewSet(AuditMixin, ModelViewSet):
    queryset = PayrollElement.objects.all().order_by('display_order', 'name')
    serializer_class = PayrollElementSerializer
    filterset_fields = ['category', 'is_active', 'is_taxable', 'is_pensionable']
    search_fields = ['code', 'name']

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsPayrollStaff()]
        return [IsSystemAdmin()]


class EmployeePayrollProfileViewSet(AuditMixin, ModelViewSet):
    queryset = EmployeePayrollProfile.objects.select_related(
        'employee__person', 'calendar'
    ).prefetch_related(
        Prefetch('bank_changes', BankDetailChange.objects.filter(status=BankDetailChange.STATUS_PENDING)
                 .select_related('requested_by', 'decided_by', 'profile__employee__person'))
    ).order_by('employee__employee_number')
    serializer_class = EmployeePayrollProfileSerializer
    permission_classes = [IsPayrollStaff]
    filterset_fields = ['employee', 'calendar', 'is_active', 'bank_changes__status']
    search_fields = ['employee__person__legal_name', 'employee__employee_number']

    @action(detail=False, methods=['get'])
    def missing(self, request):
        """Current staff who don't have a profile yet, for the form's list."""
        staff = Employee.objects.filter(payroll_profile__isnull=True).exclude(
            employment_status__in=('TERMINATED', 'RESIGNED', 'RETIRED'),
        ).select_related('person').order_by('person__legal_name')
        return Response([
            {'id': e.pk, 'name': e.person.legal_name, 'employee_number': e.employee_number} for e in staff])

    @transaction.atomic
    def perform_create(self, serializer):
        bank = self._take_bank_details(serializer)
        profile = serializer.save(created_by=self.request.user)
        bank_details.request_change(self.request, profile, bank)

    @transaction.atomic
    def perform_update(self, serializer):
        # Read again under the lock, or saving could undo a bank change approved meanwhile.
        serializer.instance = EmployeePayrollProfile.objects.select_for_update().get(pk=serializer.instance.pk)
        bank = self._take_bank_details(serializer)
        profile = serializer.save()
        bank_details.request_change(self.request, profile, bank)

    @staticmethod
    def _take_bank_details(serializer):
        data = serializer.validated_data
        return {name: data.pop(name) for name in bank_details.FIELDS if name in data}


class BankDetailChangeViewSet(ReadOnlyModelViewSet):
    """Requests are made by saving a payroll profile; here they are decided."""
    queryset = BankDetailChange.objects.select_related('profile__employee__person', 'requested_by', 'decided_by')
    serializer_class = BankDetailChangeSerializer
    permission_classes = [IsPayrollStaff]
    filterset_fields = ['status', 'profile']

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    @transaction.atomic
    def approve(self, request, pk=None):
        return self._answer(bank_details.approve(request, self.get_object()))

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    @transaction.atomic
    def reject(self, request, pk=None):
        comment = str(request.data.get('comment') or '').strip()
        return self._answer(bank_details.reject(request, self.get_object(), comment))

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def cancel(self, request, pk=None):
        return self._answer(bank_details.cancel(request, self.get_object()))

    def _answer(self, change):
        return Response(self.get_serializer(change).data)


class PayrollRunViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('DRAFT', 'PROCESSING')
    queryset = PayrollRun.objects.select_related(
        'calendar', 'created_by', 'approved_by').prefetch_related('prepared_by').order_by('-period_start')
    serializer_class = PayrollRunSerializer
    permission_classes = [IsPayrollStaff]
    filterset_fields = ['calendar', 'status']

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @transaction.atomic
    def perform_update(self, serializer):
        super().perform_update(serializer)
        serializer.instance.prepared_by.add(self.request.user)

    @action(detail=True, methods=['post'], permission_classes=[IsPayrollMaker])
    @transaction.atomic
    def calculate(self, request, pk=None):
        run = calculation.calculate(self.get_object())
        run.prepared_by.add(request.user)
        log_action(request, 'CALCULATE', 'PayrollRun', str(run.id), module='payroll')
        return Response(PayrollRunSerializer(run).data)

    @action(detail=True, methods=['post'], permission_classes=[IsPayrollMaker])
    @transaction.atomic
    def lock_run(self, request, pk=None):
        run = calculation.lock(self.get_object(), request.user)
        run.prepared_by.add(request.user)
        log_action(request, 'LOCK', 'PayrollRun', str(run.id), module='payroll')
        return Response(PayrollRunSerializer(run).data)

    @action(detail=True, methods=['post'], permission_classes=[IsPayrollStaff])
    @transaction.atomic
    def unlock(self, request, pk=None):
        """Sends a locked run back to be corrected, before it is approved."""
        run = calculation.lock_row(self.get_object())
        if run.status != PayrollRun.STATUS_LOCKED:
            return Response({'detail': 'Only locked runs can be unlocked.'}, status=400)
        if run.gl_postings.filter(is_posted=True).exists():
            return Response({'detail': 'GL entries for this run are already posted.'}, status=400)
        run.gl_postings.all().delete()
        run.status, run.locked_at = PayrollRun.STATUS_PROCESSING, None
        run.save(update_fields=['status', 'locked_at', 'updated_at'])
        log_action(request, 'UNLOCK', 'PayrollRun', str(run.id), module='payroll')
        return Response(PayrollRunSerializer(run).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    @transaction.atomic
    def approve(self, request, pk=None):
        run = calculation.lock_row(self.get_object())
        if run.status != PayrollRun.STATUS_LOCKED:
            return Response({'detail': 'Only locked runs can be approved.'}, status=400)
        calculation.require_second_person(run, request.user)
        if run.lines.exists() and not run.payslips.exists():
            return Response({'detail': 'Generate the payslips first.'}, status=400)
        run.status = PayrollRun.STATUS_APPROVED
        run.approved_by = request.user
        run.approved_at = timezone.now()
        run.save(update_fields=['status', 'approved_by', 'approved_at', 'updated_at'])
        log_action(request, 'APPROVE', 'PayrollRun', str(run.id), module='payroll')
        return Response(PayrollRunSerializer(run).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def mark_paid(self, request, pk=None):
        run = self.get_object()
        if run.status != PayrollRun.STATUS_APPROVED:
            return Response({'detail': 'Only approved runs can be marked as paid.'}, status=400)
        pay_date = request.data.get('pay_date')
        run.status = PayrollRun.STATUS_PAID
        if pay_date:
            run.pay_date = pay_date
        run.save(update_fields=['status', 'pay_date', 'updated_at'])
        log_action(request, 'MARK_PAID', 'PayrollRun', str(run.id), module='payroll')
        return Response(PayrollRunSerializer(run).data)

    @action(detail=True, methods=['post'], permission_classes=[IsPayrollMaker])
    @transaction.atomic
    def copy_payslip_lines_from(self, request, pk=None):
        run = self.get_object()
        calculation.require_open(run)

        source_run_id = request.data.get('source_run')
        if not source_run_id:
            return Response({'detail': 'source_run is required.'}, status=400)
        if str(source_run_id) == str(run.id):
            return Response({'detail': 'Source run must be different from the target run.'}, status=400)

        # Calculated and adjustment lines belong to their own month.
        source_lines = PayslipLine.objects.filter(
            payroll_run_id=source_run_id, source=PayslipLine.SOURCE_MANUAL)
        if not source_lines.exists():
            return Response({'detail': 'That run has no lines entered by hand to copy.'}, status=400)

        existing = set(PayslipLine.objects.filter(payroll_run=run).values_list('employee_id', 'element_id'))
        new_lines = [
            PayslipLine(
                payroll_run=run, employee_id=line.employee_id, element_id=line.element_id,
                amount=line.amount, taxable_amount=line.taxable_amount, is_deduction=line.is_deduction,
                note=line.note,
            )
            for line in source_lines
            if (line.employee_id, line.element_id) not in existing
        ]
        PayslipLine.objects.bulk_create(new_lines)
        calculation.mark_changed(run)
        run.prepared_by.add(request.user)
        skipped = source_lines.count() - len(new_lines)
        log_action(request, 'COPY_PAYSLIP_LINES', 'PayrollRun', str(run.id), module='payroll')
        return Response({'copied': len(new_lines), 'skipped': skipped})

    @action(detail=True, methods=['post'], permission_classes=[IsPayrollMaker])
    @transaction.atomic
    def generate_payslips(self, request, pk=None):
        run = self.get_object()
        if run.status not in [PayrollRun.STATUS_PROCESSING, PayrollRun.STATUS_LOCKED]:
            return Response({'detail': 'Payslips can only be generated for processing or locked runs.'}, status=400)

        before = run.payslips.count()
        calculation.build_payslips(run)
        run.prepared_by.add(request.user)
        log_action(request, 'GENERATE_PAYSLIPS', 'PayrollRun', str(run.id), module='payroll')
        return Response({'created': max(0, run.employee_count - before), 'total_employees': run.employee_count})

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def generate_gl_postings(self, request, pk=None):
        run = self.get_object()
        if run.status not in [PayrollRun.STATUS_LOCKED, PayrollRun.STATUS_APPROVED, PayrollRun.STATUS_PAID]:
            return Response({'detail': 'GL postings can only be generated for locked, approved, or paid runs.'}, status=400)
        if not Payslip.objects.filter(payroll_run=run).exists():
            return Response({'detail': 'Generate payslips before creating GL postings.'}, status=400)

        existing = PayrollGLPosting.objects.filter(payroll_run=run)
        if existing.filter(is_posted=True).exists():
            return Response({'detail': 'GL postings for this run have already been posted and cannot be regenerated.'}, status=400)
        existing.delete()

        from collections import defaultdict
        from django.db.models import Sum
        from apps.core_hr.models import EmployeeAssignment

        def gl_setting(key, default):
            return SystemSetting.objects.filter(key=key).values_list('value', flat=True).first() or default

        net_pay_account = gl_setting(NET_PAY_ACCOUNT_KEY, NET_PAY_ACCOUNT_DEFAULT)
        contributions_account = gl_setting(CONTRIBUTIONS_ACCOUNT_KEY, CONTRIBUTIONS_ACCOUNT_DEFAULT)
        posting_date = run.pay_date or run.period_end

        lines = PayslipLine.objects.filter(payroll_run=run).select_related('element')
        emp_ids = lines.values_list('employee_id', flat=True).distinct()
        cost_centers = {
            a.employee_id: a.position.cost_center
            for a in EmployeeAssignment.objects.filter(
                employee_id__in=emp_ids, is_primary=True, valid_to__isnull=True
            ).select_related('position__cost_center')
        }

        debit_totals = defaultdict(lambda: 0)
        credit_totals = defaultdict(lambda: 0)
        contribution_totals = defaultdict(lambda: 0)

        for line in lines:
            cc = cost_centers.get(line.employee_id)
            key = (line.element.name, line.element.gl_account or 'UNMAPPED', cc)
            kind = calculation.line_kind(line)
            if kind == 'earning':
                debit_totals[key] += line.amount
            elif kind == 'deduction':
                credit_totals[key] += line.amount
            else:
                debit_totals[key] += line.amount
                contribution_totals[cc] += line.amount

        postings = []
        for (elem_name, gl_account, cc), amount in debit_totals.items():
            if amount:
                postings.append(PayrollGLPosting(
                    payroll_run=run, gl_account=gl_account, entry_type=PayrollGLPosting.ENTRY_DEBIT,
                    description=f'{elem_name} expense', amount=amount, cost_center=cc, posting_date=posting_date,
                ))
        for (elem_name, gl_account, cc), amount in credit_totals.items():
            if amount:
                postings.append(PayrollGLPosting(
                    payroll_run=run, gl_account=gl_account, entry_type=PayrollGLPosting.ENTRY_CREDIT,
                    description=f'{elem_name} payable', amount=amount, cost_center=cc, posting_date=posting_date,
                ))
        for cc, amount in contribution_totals.items():
            if amount:
                postings.append(PayrollGLPosting(
                    payroll_run=run, gl_account=contributions_account, entry_type=PayrollGLPosting.ENTRY_CREDIT,
                    description='Employer contributions payable', amount=amount, cost_center=cc, posting_date=posting_date,
                ))

        net_by_cc = defaultdict(lambda: 0)
        for p in Payslip.objects.filter(payroll_run=run):
            net_by_cc[cost_centers.get(p.employee_id)] += p.net_pay
        for cc, amount in net_by_cc.items():
            if amount:
                postings.append(PayrollGLPosting(
                    payroll_run=run, gl_account=net_pay_account, entry_type=PayrollGLPosting.ENTRY_CREDIT,
                    description='Net pay payable', amount=amount, cost_center=cc, posting_date=posting_date,
                ))

        PayrollGLPosting.objects.bulk_create(postings)

        totals = PayrollGLPosting.objects.filter(payroll_run=run).values('entry_type').annotate(total=Sum('amount'))
        total_debit = next((t['total'] for t in totals if t['entry_type'] == PayrollGLPosting.ENTRY_DEBIT), 0) or 0
        total_credit = next((t['total'] for t in totals if t['entry_type'] == PayrollGLPosting.ENTRY_CREDIT), 0) or 0

        log_action(request, 'GENERATE_GL_POSTINGS', 'PayrollRun', str(run.id), module='payroll')
        return Response({
            'created': len(postings),
            'total_debit': total_debit,
            'total_credit': total_credit,
            'balanced': total_debit == total_credit,
        })

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def post_gl_postings(self, request, pk=None):
        run = self.get_object()
        postings = PayrollGLPosting.objects.filter(payroll_run=run, is_posted=False)
        count = postings.count()
        if count == 0:
            return Response({'detail': 'No unposted GL postings for this run.'}, status=400)
        postings.update(is_posted=True, posted_at=timezone.now())
        log_action(request, 'POST_ALL_GL', 'PayrollRun', str(run.id), module='payroll')
        return Response({'posted': count})

    @action(detail=True, methods=['get'], permission_classes=[IsPayrollStaff])
    def export_gl_csv(self, request, pk=None):
        import csv
        from django.http import HttpResponse

        run = self.get_object()
        postings = PayrollGLPosting.objects.filter(payroll_run=run).select_related('cost_center').order_by('posting_date', 'gl_account')

        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="gl_postings_{run.period_start}_{run.period_end}.csv"'
        writer = csv.writer(response)
        writer.writerow(['Date', 'GL Account', 'Description', 'Debit', 'Credit', 'Cost Center', 'Payroll Run', 'Posted'])
        for p in postings:
            writer.writerow([
                p.posting_date.isoformat(),
                p.gl_account,
                p.description,
                p.amount if p.entry_type == PayrollGLPosting.ENTRY_DEBIT else '',
                p.amount if p.entry_type == PayrollGLPosting.ENTRY_CREDIT else '',
                p.cost_center.code if p.cost_center else '',
                str(run.id),
                'Yes' if p.is_posted else 'No',
            ])
        log_action(request, 'EXPORT_GL_CSV', 'PayrollRun', str(run.id), module='payroll')
        return response

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def send_gl_to_accounting(self, request, pk=None):
        import requests

        run = self.get_object()
        integration = AccountingIntegration.get_settings()
        if not integration.is_configured:
            return Response({'detail': 'Accounting system API is not configured. Set it up in Settings first.'}, status=400)

        postings = PayrollGLPosting.objects.filter(
            payroll_run=run, is_posted=True, sent_to_accounting_at__isnull=True
        ).select_related('cost_center')
        if not postings.exists():
            return Response({'detail': 'No posted GL entries pending send for this run.'}, status=400)

        payload = {
            'source': 'HRMSv2',
            'payroll_run': str(run.id),
            'period_start': str(run.period_start),
            'period_end': str(run.period_end),
            'entries': [
                {
                    'date': p.posting_date.isoformat(),
                    'account': p.gl_account,
                    'description': p.description,
                    'entry_type': p.entry_type,
                    'amount': str(p.amount),
                    'cost_center': p.cost_center.code if p.cost_center else None,
                }
                for p in postings
            ],
        }

        try:
            resp = requests.post(integration.api_url, json=payload, headers=_accounting_auth_headers(integration), timeout=15)
            if not resp.ok:
                return Response(
                    {'detail': f'Accounting system rejected the request: HTTP {resp.status_code} — {resp.text[:300]}'},
                    status=502,
                )
        except requests.RequestException as exc:
            return Response({'detail': f'Failed to reach accounting system: {exc}'}, status=502)

        count = postings.update(sent_to_accounting_at=timezone.now())
        log_action(request, 'SEND_GL_TO_ACCOUNTING', 'PayrollRun', str(run.id), module='payroll')
        return Response({'sent': count})


class PayslipLineViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    # Locking a run freezes its figures; unlock it to correct them.
    frozen_by = 'payroll_run'
    editable_statuses = ('DRAFT', 'PROCESSING')
    queryset = PayslipLine.objects.select_related(
        'employee__person', 'element', 'payroll_run'
    ).order_by('element__display_order')
    serializer_class = PayslipLineSerializer
    permission_classes = [IsPayrollStaff]
    filterset_fields = ['payroll_run', 'employee', 'element', 'is_deduction', 'source']

    def _forbid_adjustment(self, line):
        if line.source == PayslipLine.SOURCE_ADJUSTMENT:
            raise ValidationError({'detail': 'This line comes from an approved adjustment.'})

    def _changed(self, run):
        calculation.mark_changed(run)
        run.prepared_by.add(self.request.user)

    @transaction.atomic
    def perform_create(self, serializer):
        super().perform_create(serializer)
        self._changed(serializer.instance.payroll_run)

    @transaction.atomic
    def perform_update(self, serializer):
        self._forbid_adjustment(serializer.instance)
        # A corrected line counts as entered by hand, so calculating again keeps it.
        serializer.instance.source = PayslipLine.SOURCE_MANUAL
        super().perform_update(serializer)
        self._changed(serializer.instance.payroll_run)

    @transaction.atomic
    def perform_destroy(self, instance):
        self._forbid_adjustment(instance)
        run = instance.payroll_run
        super().perform_destroy(instance)
        self._changed(run)


class PayslipViewSet(OwnRecordsMixin, AuditMixin, ModelViewSet):
    full_access_roles = ('PAYROLL_OFFICER',)
    queryset = Payslip.objects.select_related(
        'employee__person', 'payroll_run__calendar'
    ).order_by('-payslip_date')
    serializer_class = PayslipSerializer
    permission_classes = [IsInternalUser]
    filterset_fields = ['payroll_run', 'employee', 'is_locked']
    http_method_names = ['get', 'head', 'options']

    def own_rows_q(self):
        # Staff see a payslip once the run is approved, not while it is worked on.
        return super().own_rows_q() & Q(
            payroll_run__status__in=[PayrollRun.STATUS_APPROVED, PayrollRun.STATUS_PAID]
        )

    @action(detail=False, methods=['get'])
    def my_payslips(self, request):
        """The caller's own payslips, whatever else their role lets them see."""
        rows = self.paginate_queryset(self.queryset.filter(self.own_rows_q()))
        return self.get_paginated_response(self.get_serializer(rows, many=True).data)


    @action(detail=True, methods=['get'])
    def breakdown(self, request, pk=None):
        """What the payslip is made of."""
        payslip = self.get_object()
        lines = PayslipLine.objects.filter(
            payroll_run=payslip.payroll_run_id, employee=payslip.employee_id,
        ).select_related('element').order_by('element__display_order', 'element__name')
        return Response([{
            'id': line.pk, 'name': line.element.name, 'amount': str(line.amount),
            'kind': calculation.line_kind(line), 'note': line.note,
        } for line in lines])


class PayrollAdjustmentViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('PENDING',)
    queryset = PayrollAdjustment.objects.select_related(
        'employee__person', 'element', 'payroll_run'
    ).order_by('-created_at')
    serializer_class = PayrollAdjustmentSerializer
    permission_classes = [IsPayrollStaff]
    filterset_fields = ['payroll_run', 'employee', 'status']

    @transaction.atomic
    def perform_create(self, serializer):
        run = serializer.validated_data['payroll_run']
        calculation.require_open(run)
        serializer.save(created_by=self.request.user)
        run.prepared_by.add(self.request.user)

    @transaction.atomic
    def perform_update(self, serializer):
        super().perform_update(serializer)
        serializer.instance.payroll_run.prepared_by.add(self.request.user)

    @transaction.atomic
    def perform_destroy(self, instance):
        run = instance.payroll_run
        super().perform_destroy(instance)
        run.prepared_by.add(self.request.user)

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def approve(self, request, pk=None):
        adj = self.get_object()
        if adj.status != PayrollAdjustment.STATUS_PENDING:
            return Response({'detail': 'Only pending adjustments can be approved.'}, status=400)
        forbid_own_record(request.user, adj.employee)
        calculation.require_open(adj.payroll_run)
        calculation.require_second_person(adj.payroll_run, request.user)
        adj.status = PayrollAdjustment.STATUS_APPROVED
        adj.approved_by = request.user
        adj.save(update_fields=['status', 'approved_by', 'updated_at'])
        return Response(PayrollAdjustmentSerializer(adj).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def reject(self, request, pk=None):
        adj = self.get_object()
        if adj.status != PayrollAdjustment.STATUS_PENDING:
            return Response({'detail': 'Only pending adjustments can be rejected.'}, status=400)
        adj.status = PayrollAdjustment.STATUS_REJECTED
        adj.save(update_fields=['status', 'updated_at'])
        return Response(PayrollAdjustmentSerializer(adj).data)


class PayrollGLPostingViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    status_field = 'is_posted'
    editable_statuses = (False,)
    queryset = PayrollGLPosting.objects.select_related('payroll_run', 'cost_center').order_by('posting_date')
    serializer_class = PayrollGLPostingSerializer
    permission_classes = [IsPayrollStaff]
    filterset_fields = ['payroll_run', 'is_posted', 'cost_center']

    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def post_to_gl(self, request, pk=None):
        posting = self.get_object()
        if posting.is_posted:
            return Response({'detail': 'Already posted.'}, status=400)
        posting.is_posted = True
        posting.posted_at = timezone.now()
        posting.save(update_fields=['is_posted', 'posted_at'])
        log_action(request, 'POST_GL', 'PayrollGLPosting', str(posting.id), module='payroll')
        return Response(PayrollGLPostingSerializer(posting).data)
