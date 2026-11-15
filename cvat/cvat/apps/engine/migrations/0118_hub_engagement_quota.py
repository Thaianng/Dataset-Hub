from django.db import migrations, models
import django.db.models.deletion
from django.conf import settings


class Migration(migrations.Migration):
    dependencies = [("engine", "0117_hub_annotation_partner")]
    operations = [migrations.CreateModel(name="HubEngagementQuota", fields=[
        ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
        ("engagement", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="engine.hubdatasetengagement")),
        ("user", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
        ("max_active_jobs", models.PositiveIntegerField()),
        ("max_rejections", models.PositiveIntegerField()),
    ], options={"constraints": [models.UniqueConstraint(fields=("engagement", "user"), name="hub_engagement_quota_unique")]})]
