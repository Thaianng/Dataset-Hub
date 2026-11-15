from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("engine", "0118_hub_engagement_quota")]
    operations = [migrations.AddField(model_name="hubframereview", name="workspace_generation",
        field=models.PositiveIntegerField(default=0))]
