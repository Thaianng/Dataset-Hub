from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("engine", "0112_hub_annotator_capacity")]

    operations = [
        migrations.CreateModel(name="HubJobProgress", fields=[
            ("job", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                primary_key=True, serialize=False, to="engine.job")),
            ("complete", models.BooleanField()),
        ]),
        migrations.CreateModel(name="HubFrameProgress", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("job", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="engine.job")),
            ("frame", models.PositiveIntegerField()),
            ("edited_at", models.DateTimeField(null=True)),
            ("edited_by", models.PositiveIntegerField(null=True)),
            ("confirmed_at", models.DateTimeField(null=True)),
            ("confirmed_by", models.PositiveIntegerField(null=True)),
        ], options={"constraints": [models.UniqueConstraint(fields=("job", "frame"), name="hub_frame_progress_unique")]}),
    ]
