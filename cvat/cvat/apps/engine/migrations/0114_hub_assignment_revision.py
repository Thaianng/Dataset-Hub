from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("engine", "0113_hub_frame_progress")]
    operations = [migrations.AddField(model_name="job", name="hub_assignment_revision",
        field=models.PositiveIntegerField(default=0))]
