import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import cvat.apps.engine.models


class Migration(migrations.Migration):
    dependencies = [
        ("engine", "0135_hub_job_alert"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(name="HubQuestion", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("dataset_id", models.UUIDField()),
            ("frame", models.PositiveIntegerField()),
            ("position", cvat.apps.engine.models.FloatArrayField(blank=True, default=list)),
            ("label", models.CharField(blank=True, max_length=200)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("answered", models.BooleanField(default=False)),
            ("shared", models.BooleanField(default=False)),
            ("author", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
            ("job", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="hub_questions", to="engine.job")),
        ], options={"indexes": [
            models.Index(fields=["dataset_id", "answered", "-id"], name="hub_question_dataset_idx"),
        ]}),
        migrations.CreateModel(name="HubQuestionMessage", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("staff", models.BooleanField(default=False)),
            ("body", models.CharField(max_length=2000)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("author", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
            ("question", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="messages", to="engine.hubquestion")),
        ]),
        migrations.AlterField(model_name="hubworknotification", name="kind", field=models.CharField(max_length=20, choices=[
            ("assigned", "Assigned"), ("submitted", "Submitted"), ("returned", "Returned"), ("reviewed", "Reviewed"),
            ("accepted", "Accepted"), ("frame_rejected", "Frame Rejected"), ("issue_opened", "Issue Opened"),
            ("help_requested", "Help Requested"), ("issue_commented", "Issue Commented"),
            ("issue_resolved", "Issue Resolved"), ("issue_reopened", "Issue Reopened"), ("view_paused", "View Paused"),
            ("job_flagged", "Job Flagged"), ("question_asked", "Question Asked"), ("question_answered", "Question Answered"),
        ])),
    ]
