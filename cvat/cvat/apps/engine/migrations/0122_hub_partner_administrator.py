from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("engine", "0121_hub_engagement_release")]
    operations = [migrations.AddField(model_name="hubpartnermember", name="administrator", field=models.BooleanField(default=False))]
