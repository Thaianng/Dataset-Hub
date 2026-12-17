from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("engine", "0132_hub_sprint_handover"),
    ]
    operations = [
        migrations.AddField(
            model_name="hubacceptancereviewer",
            name="auto_assign",
            field=models.BooleanField(default=True),
        ),
    ]
