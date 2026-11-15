from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("engine", "0120_hub_engagement_summary")]
    operations = [
        migrations.AddField(model_name="hubdatasetengagement", name="accepted_by", field=models.PositiveIntegerField(null=True)),
        migrations.AddField(model_name="hubdatasetengagement", name="released_version", field=models.CharField(max_length=128, null=True)),
        migrations.AddField(model_name="hubdatasetengagement", name="release_error", field=models.TextField(blank=True, default="")),
    ]
