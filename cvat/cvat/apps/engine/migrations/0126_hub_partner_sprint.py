from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("engine", "0125_hub_partner_groups")]
    operations = [
        migrations.CreateModel(name="HubPartnerSprint", fields=[
            ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("name", models.CharField(max_length=150)),
            ("starts_on", models.DateField()),
            ("ends_on", models.DateField()),
            ("engagements", models.ManyToManyField(to="engine.hubdatasetengagement")),
            ("partner", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="engine.hubannotationpartner")),
        ], options={"constraints": [models.CheckConstraint(
            condition=models.Q(ends_on__gte=models.F("starts_on")), name="hub_sprint_date_order",
        )]}),
    ]
