from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("engine", "0115_expand_field_identity")]
    operations = [
        migrations.CreateModel(name="HubFrameReview", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("job", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="engine.job")),
            ("frame", models.PositiveIntegerField()),
            ("fingerprint", models.CharField(max_length=64)),
            ("decision", models.CharField(max_length=10, choices=[("accepted", "Accepted"), ("rejected", "Rejected")])),
            ("reason", models.TextField()),
            ("actor_id", models.PositiveIntegerField()),
            ("reviewed_at", models.DateTimeField()),
        ], options={"constraints": [models.UniqueConstraint(fields=("job", "frame"), name="hub_frame_review_unique")]}),
        migrations.CreateModel(name="HubFrameReviewEvent", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("job", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="engine.job")),
            ("frame", models.PositiveIntegerField()),
            ("fingerprint", models.CharField(max_length=64)),
            ("decision", models.CharField(max_length=12)),
            ("reason", models.TextField()),
            ("actor_id", models.PositiveIntegerField()),
            ("created_at", models.DateTimeField(auto_now_add=True)),
        ]),
    ]
