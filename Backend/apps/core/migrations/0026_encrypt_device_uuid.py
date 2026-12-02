from django.db import migrations, models
from django.db.migrations.exceptions import IrreversibleError

from apps.core.services.device_uuid_encryption import encrypt_device_uuid


def encrypt_existing_device_uuids(apps, schema_editor):
    Devices = apps.get_model("core", "Devices")
    database = schema_editor.connection.alias
    devices = Devices.objects.using(database)

    missing_code_count = devices.filter(secert_code="").count()
    if missing_code_count:
        raise RuntimeError(
            f"Cannot encrypt existing device UUIDs: {missing_code_count} "
            "device(s) have no secert_code. Populate codes before migrating."
        )

    for device in devices.all().iterator():
        device.uuid_ciphertext = encrypt_device_uuid(
            device.uuid,
            device.secert_code,
        )
        device.save(using=database, update_fields=["uuid_ciphertext"])


def prevent_unsafe_reverse(apps, schema_editor):
    raise IrreversibleError(
        "Encrypted device UUIDs cannot be restored to plaintext automatically."
    )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0025_devices_uuid_and_secert_code"),
    ]

    operations = [
        migrations.AddField(
            model_name="devices",
            name="uuid_ciphertext",
            field=models.CharField(max_length=255, null=True),
        ),
        migrations.RunPython(
            encrypt_existing_device_uuids,
            prevent_unsafe_reverse,
        ),
        migrations.RemoveField(
            model_name="devices",
            name="uuid",
        ),
        migrations.RenameField(
            model_name="devices",
            old_name="uuid_ciphertext",
            new_name="uuid",
        ),
        migrations.AlterField(
            model_name="devices",
            name="uuid",
            field=models.CharField(
                editable=False,
                max_length=255,
                unique=True,
            ),
        ),
    ]
