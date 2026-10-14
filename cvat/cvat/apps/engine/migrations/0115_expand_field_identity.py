from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("engine", "0114_hub_assignment_revision")]
    operations = [
        migrations.AlterField(
            model_name="attributespec",
            name="default_value",
            field=models.CharField(blank=True, max_length=4096),
        ),
    ]
