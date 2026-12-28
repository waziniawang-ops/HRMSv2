from django.db import migrations, models


def maternity_counts_every_day(apps, schema_editor):
    # Maternity leave is given in weeks, weekends included. Other types can be set by HR.
    apps.get_model('workforce', 'LeaveType').objects.filter(
        name__icontains='maternity').update(counts_every_day=True)


class Migration(migrations.Migration):

    dependencies = [
        ('workforce', '0004_leavebalance_opening_used_days'),
    ]

    operations = [
        migrations.AddField(
            model_name='leavetype',
            name='counts_every_day',
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(maternity_counts_every_day, migrations.RunPython.noop),
    ]
