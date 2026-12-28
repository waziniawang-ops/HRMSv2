from django.db import migrations
from django.utils import timezone

from apps.service_desk.starter_guides import add_guides


def add(apps, schema_editor):
    add_guides(apps.get_model('service_desk', 'KnowledgeCategory'),
               apps.get_model('service_desk', 'KnowledgeArticle'), timezone.now())


class Migration(migrations.Migration):
    dependencies = [('service_desk', '0002_article_audience')]
    # Going back keeps the guides: HR may have edited them.
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
