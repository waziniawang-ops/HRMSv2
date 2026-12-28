from django.apps import AppConfig


class PayrollConfig(AppConfig):
    name = 'apps.payroll'
    label = 'payroll'
    verbose_name = 'Payroll Management'

    def ready(self):
        from . import calculation
        calculation.connect()
