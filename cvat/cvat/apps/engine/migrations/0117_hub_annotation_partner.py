from django.db import migrations, models
import django.db.models.deletion
from django.conf import settings


class Migration(migrations.Migration):
    dependencies = [("engine", "0116_hub_frame_review"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(name="HubAnnotationPartner", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("name", models.CharField(max_length=200, unique=True)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
        ]),
        migrations.CreateModel(name="HubPartnerMember", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("partner", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="engine.hubannotationpartner")),
            ("user", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ("reviewer", models.BooleanField()),
        ], options={"constraints": [models.UniqueConstraint(fields=("partner", "user"), name="hub_partner_member_unique")]}),
        migrations.CreateModel(name="HubDatasetEngagement", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("dataset_id", models.UUIDField()),
            ("partner", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="engine.hubannotationpartner")),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("created_by", models.PositiveIntegerField()),
            ("closed_at", models.DateTimeField(null=True)),
            ("max_active_jobs", models.PositiveIntegerField()),
            ("max_rejections", models.PositiveIntegerField()),
        ], options={"constraints": [models.UniqueConstraint(fields=("dataset_id",), condition=models.Q(closed_at__isnull=True), name="hub_active_engagement_unique")]}),
    ]
