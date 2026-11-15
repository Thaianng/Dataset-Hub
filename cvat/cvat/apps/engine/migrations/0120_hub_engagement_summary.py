from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("engine", "0119_hub_review_generation")]
    operations = [migrations.AddField(model_name="hubdatasetengagement", name="summary", field=models.JSONField(null=True))]
