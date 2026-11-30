from django.core.management.base import BaseCommand

from apps.mqtt.views.web.gateway import GatewayUplinkSubscriber


class Command(BaseCommand):
    help = "Subscribe to gateway device uplink MQTT messages."

    def handle(self, *args, **options):
        subscriber = GatewayUplinkSubscriber()
        subscriber.run()
