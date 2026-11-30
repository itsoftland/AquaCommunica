import logging

import paho.mqtt.client as mqtt
from django.conf import settings


logger = logging.getLogger(__name__)


class GatewayUplinkSubscriber:
    topic = "device/uplink"

    def __init__(self):
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message

        if settings.MQTT_USERNAME:
            self.client.username_pw_set(
                settings.MQTT_USERNAME,
                settings.MQTT_PASSWORD or None,
            )

    def run(self):
        self.client.connect_async(
            settings.MQTT_BROKER_HOST,
            settings.MQTT_BROKER_PORT,
            settings.MQTT_KEEPALIVE,
        )
        logger.info(
            "Starting MQTT subscriber for topic %s at %s:%s",
            self.topic,
            settings.MQTT_BROKER_HOST,
            settings.MQTT_BROKER_PORT,
        )
        self.client.loop_forever(retry_first_connection=True)

    def on_connect(self, client, _userdata, _connect_flags, reason_code, _properties):
        if reason_code.is_failure:
            logger.error("MQTT connection rejected: %s", reason_code)
            return

        result, _ = client.subscribe(self.topic, qos=0)
        if result != mqtt.MQTT_ERR_SUCCESS:
            logger.error("Failed to subscribe to MQTT topic %s: %s", self.topic, result)
            return

        logger.info("Subscribed to MQTT topic %s", self.topic)

    def on_message(self, _client, _userdata, message):
        payload = message.payload.decode("utf-8", errors="replace")
        logger.info("Received MQTT message on %s: %s", message.topic, payload)




