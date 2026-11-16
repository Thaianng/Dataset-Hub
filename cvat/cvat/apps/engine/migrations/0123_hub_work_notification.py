from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("engine", "0122_hub_partner_administrator"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name="HubWorkNotification", fields=[
        ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
        ("frame", models.PositiveIntegerField(null=True)),
        ("kind", models.CharField(max_length=20, choices=[
            ("assigned", "Assigned"), ("submitted", "Submitted"), ("returned", "Returned"),
            ("reviewed", "Reviewed"), ("accepted", "Accepted"), ("frame_rejected", "Frame Rejected"),
            ("issue_opened", "Issue Opened"), ("help_requested", "Help Requested"),
            ("issue_commented", "Issue Commented"), ("issue_resolved", "Issue Resolved"),
            ("issue_reopened", "Issue Reopened"),
        ])),
        ("message", models.CharField(max_length=500)),
        ("created_at", models.DateTimeField(auto_now_add=True)),
        ("read_at", models.DateTimeField(null=True)),
        ("recipient", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="hub_work_notifications", to=settings.AUTH_USER_MODEL)),
        ("actor", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="hub_work_events", to=settings.AUTH_USER_MODEL)),
        ("job", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="engine.job")),
        ("issue", models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, to="engine.issue")),
    ], options={"indexes": [models.Index(fields=["recipient", "-id"], name="hub_work_recipient_idx")]})]
