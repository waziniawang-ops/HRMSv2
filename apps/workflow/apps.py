from django.apps import AppConfig


class WorkflowConfig(AppConfig):
    name = 'apps.workflow'
    label = 'workflow'
    verbose_name = 'Workflow Engine'

    def ready(self):
        from django.utils.module_loading import autodiscover_modules
        autodiscover_modules('approvals')
