from django.apps import AppConfig


class WorkforceConfig(AppConfig):
    name = 'apps.workforce'
    label = 'workforce'
    verbose_name = 'Workforce Management'

    def ready(self):
        from . import balances
        balances.connect()
