from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("engine", "0133_hub_acceptance_reviewer_auto_assign"),
    ]
    operations = [
        migrations.AlterField(
            model_name="hubworknotification",
            name="kind",
            field=models.CharField(choices=[
                ("assigned", "Assigned"), ("submitted", "Submitted"), ("returned", "Returned"),
                ("reviewed", "Reviewed"), ("accepted", "Accepted"), ("frame_rejected", "Frame Rejected"),
                ("issue_opened", "Issue Opened"), ("help_requested", "Help Requested"),
                ("issue_commented", "Issue Commented"), ("issue_resolved", "Issue Resolved"),
                ("issue_reopened", "Issue Reopened"), ("view_paused", "View Paused"),
            ], max_length=20),
        ),
    ]
