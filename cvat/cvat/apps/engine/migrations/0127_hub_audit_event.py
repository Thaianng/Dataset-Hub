import django.utils.timezone
from django.db import migrations, models

# Rows may only be removed after the one-year retention period. The setting lets an
# isolated test database clean up after itself; production code never sets it.
GUARD = """
CREATE OR REPLACE FUNCTION hub_audit_append_only() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND (OLD.at < now() - interval '1 year'
            OR current_setting('dataset_hub.audit_maintenance', true) = 'on') THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit log rows are append-only (% on %)', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS hub_audit_append_only ON engine_hubauditevent;
CREATE TRIGGER hub_audit_append_only BEFORE UPDATE OR DELETE ON engine_hubauditevent
    FOR EACH ROW EXECUTE FUNCTION hub_audit_append_only();
"""
UNGUARD = """
DROP TRIGGER IF EXISTS hub_audit_append_only ON engine_hubauditevent;
DROP FUNCTION IF EXISTS hub_audit_append_only();
"""


class Migration(migrations.Migration):
    dependencies = [("engine", "0126_hub_partner_sprint")]
    operations = [
        migrations.CreateModel(name="HubAuditEvent", fields=[
            ("id", models.BigAutoField(primary_key=True, serialize=False)),
            ("at", models.DateTimeField(default=django.utils.timezone.now)),
            ("category", models.CharField(max_length=16)),
            ("action", models.CharField(max_length=64)),
            ("actor_id", models.PositiveIntegerField(null=True)),
            ("actor_name", models.CharField(blank=True, max_length=150)),
            ("subject_id", models.PositiveIntegerField(null=True)),
            ("partner_id", models.PositiveIntegerField(null=True)),
            ("job_id", models.PositiveIntegerField(null=True)),
            ("target", models.CharField(blank=True, max_length=200)),
            ("detail", models.JSONField(default=dict)),
            ("ip", models.GenericIPAddressField(null=True)),
            ("user_agent", models.CharField(blank=True, max_length=300)),
        ], options={"indexes": [
            models.Index(fields=["-at", "-id"], name="hub_audit_time_idx"),
            models.Index(fields=["partner_id", "-at"], name="hub_audit_partner_idx"),
            models.Index(fields=["actor_id", "-at"], name="hub_audit_actor_idx"),
            models.Index(fields=["subject_id", "-at"], name="hub_audit_subject_idx"),
            models.Index(fields=["job_id", "-at"], name="hub_audit_job_idx"),
        ]}),
        migrations.RunSQL(GUARD, UNGUARD),
        migrations.AddIndex(model_name="hubframereviewevent",
            index=models.Index(fields=["-created_at", "-id"], name="hub_review_event_time_idx")),
    ]
