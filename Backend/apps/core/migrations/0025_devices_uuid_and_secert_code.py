import uuid

from django.db import migrations, models


def populate_device_uuids(apps, schema_editor):
    Devices = apps.get_model("core", "Devices")
    for device in Devices.objects.filter(uuid__isnull=True).iterator():
        device.uuid = uuid.uuid4()
        device.save(update_fields=["uuid"])


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0024_errorlog"),
    ]

    operations = [
        migrations.AddField(
            model_name="devices",
            name="uuid",
            field=models.UUIDField(editable=False, null=True),
        ),
        migrations.RunPython(
            populate_device_uuids,
            migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="devices",
            name="uuid",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                unique=True,
            ),
        ),
        migrations.AddField(
            model_name="devices",
            name="secert_code",
            field=models.CharField(blank=True, default="", max_length=10),
        ),
    ]
