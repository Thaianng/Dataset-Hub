from django.db import migrations, models


def backfill_annotators(apps, schema_editor):
    """Attribute older decisions only when the current assignment predates them."""
    for model_name, timestamp in [("HubFrameReview", "reviewed_at"), ("HubFrameReviewEvent", "created_at")]:
        table = apps.get_model("engine", model_name)._meta.db_table
        job_table = apps.get_model("engine", "Job")._meta.db_table
        schema_editor.execute(f"""UPDATE {table} r SET annotator_id=j.assignee_id FROM {job_table} j
            WHERE r.job_id=j.id AND r.annotator_id IS NULL AND j.assignee_id IS NOT NULL
                AND j.assignee_updated_date IS NOT NULL AND j.assignee_updated_date<=r.{timestamp}""")


class Migration(migrations.Migration):
    dependencies = [("engine", "0123_hub_work_notification")]
    operations = [
        migrations.AddField(model_name="hubframereview", name="annotator_id", field=models.PositiveIntegerField(null=True)),
        migrations.AddField(model_name="hubframereviewevent", name="annotator_id", field=models.PositiveIntegerField(null=True)),
        migrations.RunPython(backfill_annotators, migrations.RunPython.noop),
    ]
