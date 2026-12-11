from django.db import migrations, models


def backfill_overall_progress(apps, schema_editor):
    Progress = apps.get_model("attendance", "LearnerProgress")
    for record in Progress.objects.all().iterator():
        participation = record.participation_score if record.participation_score is not None else record.attendance_rate
        milestones = record.completion_rate if record.completion_rate else record.attendance_rate
        record.overall_progress = round(0.4 * record.attendance_rate + 0.3 * milestones + 0.3 * participation, 1)
        record.save(update_fields=("overall_progress",))


class Migration(migrations.Migration):
    dependencies = [("attendance", "0002_learnerprogress")]

    operations = [
        migrations.AddField(
            model_name="learnerprogress",
            name="overall_progress",
            field=models.FloatField(default=0),
        ),
        migrations.RunPython(backfill_overall_progress, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="learnerprogress",
            constraint=models.CheckConstraint(condition=models.Q(overall_progress__gte=0) & models.Q(overall_progress__lte=100), name="chk_progress_overall_0_100"),
        ),
    ]
