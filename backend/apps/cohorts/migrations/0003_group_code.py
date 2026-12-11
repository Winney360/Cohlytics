import secrets

import apps.cohorts.models
from django.db import migrations, models


def populate_group_codes(apps, schema_editor):
    Group = apps.get_model("cohorts", "Group")
    for group in Group.objects.filter(code__isnull=True).iterator():
        group.code = f"GRP-{secrets.token_hex(6).upper()}"
        group.save(update_fields=("code",))


class Migration(migrations.Migration):
    dependencies = [("cohorts", "0002_group_trainers_program_trainers_and_more")]

    operations = [
        migrations.AddField(
            model_name="group",
            name="code",
            field=models.CharField(null=True, max_length=16, editable=False),
        ),
        migrations.RunPython(populate_group_codes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="group",
            name="code",
            field=models.CharField(max_length=16, unique=True, editable=False, default=apps.cohorts.models.generate_group_code),
        ),
    ]
