import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("engine", "0131_hub_acceptance"),
    ]
    operations = [
        migrations.CreateModel(
            name="HubSprintHandover",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("job_ids", models.JSONField(default=list)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("engagement", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                    related_name="sprint_handovers", to="engine.hubdatasetengagement")),
                ("sprint", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                    related_name="handovers", to="engine.hubpartnersprint")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("sprint", "engagement"), name="hub_sprint_handover_unique")]},
        ),
        migrations.CreateModel(
            name="HubJobHandover",
            fields=[
                ("job", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True,
                    related_name="hub_handover", serialize=False, to="engine.job")),
                ("previous_stage", models.CharField(max_length=32)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("sprint", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                    related_name="job_handovers", to="engine.hubpartnersprint")),
            ],
        ),
    ]
