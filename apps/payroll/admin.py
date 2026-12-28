from django.contrib import admin
from .models import (
    PayrollCalendar, PayrollElement, EmployeePayrollProfile,
    PayrollRun, PayslipLine, Payslip, PayrollAdjustment, PayrollGLPosting,
    AccountingIntegration,
)

admin.site.register(PayrollCalendar)
admin.site.register(PayrollElement)


@admin.register(EmployeePayrollProfile)
class EmployeePayrollProfileAdmin(admin.ModelAdmin):
    # Changed on the Payroll Profiles page, where a second person approves them.
    readonly_fields = ('bank_name', 'bank_account_number', 'bank_code')

    def get_readonly_fields(self, request, obj=None):
        # Nor may an approved account be handed to someone else.
        return (*self.readonly_fields, 'employee') if obj else self.readonly_fields


admin.site.register(PayrollRun)
admin.site.register(PayslipLine)
admin.site.register(Payslip)
admin.site.register(PayrollAdjustment)
admin.site.register(PayrollGLPosting)
admin.site.register(AccountingIntegration)
