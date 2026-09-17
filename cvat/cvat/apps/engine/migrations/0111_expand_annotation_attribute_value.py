import cvat.apps.engine.models
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("engine", "0110_hub_review")]
    operations = [
        migrations.AlterField(
            model_name=model_name,
            name="value",
            field=cvat.apps.engine.models.SafeCharField(max_length=65535),
        )
        for model_name in (
            "labeledimageattributeval",
            "labeledshapeattributeval",
            "labeledtrackattributeval",
            "trackedshapeattributeval",
            "labeledintervalattributeval",
        )
    ]
