import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("engine", "0134_view_paused_notification"),
    ]
    operations = [
        migrations.AlterField(
            model_name="hubworknotification",
            name="kind",
            field=models.CharField(choices=[
                ("assigned", "Assigned"), ("submitted", "Submitted"), ("returned", "Returned"),
                ("reviewed", "Reviewed"), ("accepted", "Accepted"), ("frame_rejected", "Frame Rejected"),
                ("issue_opened", "Issue Opened"), ("help_requested", "Help Requested"),
                ("issue_commented", "Issue Commented"), ("issue_resolved", "Issue Resolved"),
                ("issue_reopened", "Issue Reopened"), ("view_paused", "View Paused"), ("job_flagged", "Job Flagged"),
            ], max_length=20),
        ),
        migrations.CreateModel(
            name="HubJobAlert",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("user_id", models.PositiveIntegerField()),
                ("user_name", models.CharField(max_length=150)),
                ("role", models.CharField(choices=[("annotator", "Annotator"), ("reviewer", "Reviewer")], max_length=10)),
                ("reasons", models.JSONField()),
                ("actions", models.PositiveIntegerField()),
                ("opened", models.PositiveIntegerField()),
                ("images", models.PositiveIntegerField()),
                ("submitted_before_by", models.PositiveIntegerField(null=True)),
                ("finished_at", models.DateTimeField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("resolved_at", models.DateTimeField(null=True)),
                ("resolved_by", models.PositiveIntegerField(null=True)),
                ("job", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="hub_alerts", to="engine.job")),
            ],
            options={
                "indexes": [models.Index(fields=["resolved_at", "-finished_at"], name="hub_job_alert_list_idx")],
                "constraints": [models.UniqueConstraint(condition=models.Q(("resolved_at__isnull", True)),
                    fields=("job", "user_id", "role"), name="hub_job_alert_open_unique")],
            },
        ),
    ]
