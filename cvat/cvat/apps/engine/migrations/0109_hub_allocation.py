from django.db import migrations, models
from django.utils import timezone


def preserve_existing_assignments(apps, schema_editor):
    # Historical activity cannot be reconstructed reliably from imported annotations.
    apps.get_model("engine", "Job").objects.filter(assignee_id__isnull=False).update(hub_started_at=timezone.now())


class Migration(migrations.Migration):
    dependencies = [("engine", "0108_hub_workforce_limit")]
    operations = [
        migrations.AddField(model_name="job", name="hub_started_at", field=models.DateTimeField(null=True)),
        migrations.RunPython(preserve_existing_assignments, migrations.RunPython.noop),
        migrations.CreateModel(name="HubAllocation", fields=[
            ("dataset_id", models.UUIDField(primary_key=True, serialize=False)),
            ("team_revision", models.PositiveIntegerField()),
            ("annotator_ids", models.JSONField()),
            ("error", models.TextField()),
        ]),
    ]
