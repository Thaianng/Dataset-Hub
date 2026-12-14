import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("engine", "0130_hub_engagement_report"),
    ]
    operations = [
        migrations.AddField(
            model_name="hubdatasetengagement",
            name="acceptance_auto_assign",
            field=models.BooleanField(default=True),
        ),
        migrations.CreateModel(
            name="HubAcceptanceReviewer",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("user_id", models.PositiveIntegerField()),
                ("added_by", models.PositiveIntegerField()),
                ("added_at", models.DateTimeField(auto_now_add=True)),
                ("engagement", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                    related_name="acceptance_reviewers", to="engine.hubdatasetengagement")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("engagement", "user_id"), name="hub_acceptance_reviewer_unique")]},
        ),
        migrations.CreateModel(
            name="HubAcceptanceAssignment",
            fields=[
                ("job", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True,
                    related_name="hub_acceptance", serialize=False, to="engine.job")),
                ("reviewer_id", models.PositiveIntegerField()),
                ("assigned_by", models.PositiveIntegerField(null=True)),
                ("assigned_at", models.DateTimeField()),
                ("engagement", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                    related_name="acceptance_assignments", to="engine.hubdatasetengagement")),
            ],
            options={"indexes": [models.Index(fields=["engagement", "reviewer_id"], name="hub_acceptance_reviewer_idx")]},
        ),
        migrations.CreateModel(
            name="HubAcceptanceSample",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reviewer_id", models.PositiveIntegerField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("jobs", models.JSONField()),
                ("items", models.JSONField()),
                ("closed_at", models.DateTimeField(null=True)),
                ("engagement", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                    related_name="acceptance_samples", to="engine.hubdatasetengagement")),
            ],
            options={"indexes": [models.Index(fields=["engagement", "reviewer_id", "closed_at"], name="hub_acceptance_sample_idx")]},
        ),
    ]
