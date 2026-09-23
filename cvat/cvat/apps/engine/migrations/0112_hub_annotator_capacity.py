from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("engine", "0111_expand_annotation_attribute_value"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="HubAnnotatorCapacity",
            fields=[
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                    primary_key=True, serialize=False, to=settings.AUTH_USER_MODEL)),
                ("max_active_images", models.PositiveIntegerField(null=True)),
                ("revision", models.PositiveIntegerField()),
            ],
        ),
    ]
