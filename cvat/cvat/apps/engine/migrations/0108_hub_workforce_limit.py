from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("engine", "0107_remove_annotationguide_is_public")]

    operations = [
        migrations.CreateModel(
            name="HubWorkforceLimit",
            fields=[
                ("id", models.PositiveSmallIntegerField(primary_key=True, serialize=False)),
                ("max_active_jobs", models.PositiveIntegerField()),
                ("revision", models.PositiveIntegerField()),
            ],
            options={"constraints": [
                models.CheckConstraint(condition=models.Q(id=1), name="hub_workforce_limit_singleton"),
                models.CheckConstraint(condition=models.Q(max_active_jobs__gte=1, max_active_jobs__lte=1000), name="hub_workforce_limit_range"),
            ]},
        ),
    ]
