from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("engine", "0127_hub_audit_event")]
    operations = [
        migrations.CreateModel(name="HubDatasetExampleLink", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("dataset_id", models.UUIDField(unique=True)),
            ("example_dataset_id", models.UUIDField()),
            ("updated_by", models.PositiveIntegerField()),
            ("updated_at", models.DateTimeField(auto_now=True)),
        ]),
    ]
