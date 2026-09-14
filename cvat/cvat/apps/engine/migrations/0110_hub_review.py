from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("engine", "0109_hub_allocation")]
    operations = [
        migrations.AddField(model_name="hubworkforcelimit", name="max_rejections_per_unit", field=models.PositiveIntegerField(null=True)),
        migrations.CreateModel(name="HubJobReview", fields=[
            ("job", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True, serialize=False, to="engine.job")),
            ("reviewed_by", models.PositiveIntegerField(null=True)),
        ]),
        migrations.CreateModel(name="HubRejectionCount", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("dataset_id", models.UUIDField()), ("annotator_id", models.PositiveIntegerField()),
            ("unit_key", models.CharField(max_length=70)), ("count", models.PositiveIntegerField()),
        ], options={"constraints": [models.UniqueConstraint(fields=("dataset_id", "annotator_id", "unit_key"), name="hub_rejection_unit_unique")]}),
    ]
