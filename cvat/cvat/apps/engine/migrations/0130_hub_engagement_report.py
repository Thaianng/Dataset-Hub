import datetime

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("engine", "0129_hub_image_orientation"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="HubEngagementReport",
            fields=[
                ("engagement", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True,
                    serialize=False, to="engine.hubdatasetengagement")),
                ("enabled", models.BooleanField(default=True)),
                ("send_at", models.TimeField(default=datetime.time(18, 0))),
                ("last_sent_on", models.DateField(null=True)),
                ("claimed_at", models.DateTimeField(null=True)),
                ("last_error", models.TextField(blank=True, default="")),
                ("updated_by", models.PositiveIntegerField(null=True)),
                ("recipients", models.ManyToManyField(related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
