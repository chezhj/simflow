import django.utils.timezone
from django.db import migrations, models
from django.db.models.functions import Coalesce


def backfill(apps, schema_editor):
    """Idle time of existing flights counts from their last contact, so a flight
    left active for days ends on first use instead of getting a fresh 12 hours."""
    FlightSession = apps.get_model("checklist", "FlightSession")
    FlightSession.objects.update(
        last_activity=Coalesce("last_plugin_contact", "created_at")
    )


class Migration(migrations.Migration):

    dependencies = [
        ("checklist", "0042_checkitem_info_flightinfo_ofp"),
    ]

    operations = [
        migrations.AddField(
            model_name="flightsession",
            name="last_activity",
            field=models.DateTimeField(
                default=django.utils.timezone.now,
                help_text="Last time a browser or the plugin used this flight. A flight idle for FLIGHT_SESSION_IDLE_HOURS is ended (checklist/flight_session.py).",
            ),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
