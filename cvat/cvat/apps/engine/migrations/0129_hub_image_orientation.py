from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("engine", "0128_hub_dataset_example_link")]
    operations = [
        migrations.AddField(model_name="image", name="hub_orientation",
            field=models.PositiveSmallIntegerField(default=1, db_default=1)),
    ]
