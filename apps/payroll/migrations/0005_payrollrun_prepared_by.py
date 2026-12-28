from django.conf import settings
from django.db import migrations, models

RUN_ACTIONS = ('CALCULATE', 'LOCK', 'COPY_PAYSLIP_LINES', 'GENERATE_PAYSLIPS')


def find_preparers(apps, schema_editor):
    """Runs still waiting for approval: work out who has prepared them so far."""
    AuditLog = apps.get_model('audit', 'AuditLog')
    User = apps.get_model(settings.AUTH_USER_MODEL)
    for run in apps.get_model('payroll', 'PayrollRun').objects.filter(status__in=('DRAFT', 'PROCESSING', 'LOCKED')):
        people = {run.processed_by_id}
        people.update(run.adjustments.values_list('created_by_id', flat=True))
        people.update(AuditLog.objects.filter(
            object_type='PayrollRun', object_id=str(run.pk), action__in=RUN_ACTIONS,
        ).values_list('actor_user_id', flat=True))
        people.update(AuditLog.objects.filter(
            object_type='PayslipLine', after_json__payroll_run=str(run.pk),
        ).values_list('actor_user_id', flat=True))
        run.prepared_by.add(*User.objects.filter(pk__in=people - {None}))


class Migration(migrations.Migration):

    dependencies = [
        ('audit', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('payroll', '0004_brunei_payroll'),
    ]

    operations = [
        migrations.AddField(
            model_name='payrollrun',
            name='prepared_by',
            field=models.ManyToManyField(blank=True, related_name='payroll_runs_prepared', to=settings.AUTH_USER_MODEL),
        ),
        migrations.RunPython(find_preparers, migrations.RunPython.noop),
    ]
