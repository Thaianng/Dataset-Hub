from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("engine", "0124_hub_review_annotator")]
    operations = [
        migrations.CreateModel(name="HubPartnerGroup", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("name", models.CharField(max_length=150)),
            ("partner", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="engine.hubannotationpartner")),
            ("reviewers", models.ManyToManyField(related_name="review_groups", to="engine.hubpartnermember")),
        ], options={"constraints": [models.UniqueConstraint(fields=("partner", "name"), name="hub_partner_group_name_unique")]}),
        migrations.CreateModel(name="HubPartnerGroupMember", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("group", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="memberships", to="engine.hubpartnergroup")),
            ("member", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="annotation_group", to="engine.hubpartnermember")),
        ]),
        migrations.AddField(model_name="job", name="hub_group", field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to="engine.hubpartnergroup")),
        migrations.AddField(model_name="job", name="hub_retired", field=models.BooleanField(default=False)),
        migrations.CreateModel(name="HubRedistribution", fields=[
            ("id", models.UUIDField(primary_key=True, serialize=False)),
            ("actor_id", models.PositiveIntegerField()),
            ("signature", models.CharField(max_length=64)),
            ("result", models.JSONField()),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("engagement", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="engine.hubdatasetengagement")),
        ]),
        migrations.CreateModel(name="HubFrameTransfer", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("frame", models.PositiveIntegerField()),
            ("operation", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="engine.hubredistribution")),
            ("source", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="hub_outgoing_frames", to="engine.job")),
            ("destination", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="hub_incoming_frames", to="engine.job")),
        ], options={"constraints": [models.UniqueConstraint(fields=("destination", "frame"), name="hub_frame_transfer_unique")]}),
    ]
