from unittest.mock import Mock

from django.test import SimpleTestCase
import paho.mqtt.client as mqtt

from apps.mqtt.views.web.gateway import GatewayUplinkSubscriber


class GatewayUplinkSubscriberTests(SimpleTestCase):
    def setUp(self):
        self.subscriber = GatewayUplinkSubscriber()

    def test_subscribes_to_device_uplink_after_connecting(self):
        client = Mock()
        client.subscribe.return_value = (mqtt.MQTT_ERR_SUCCESS, 1)
        reason_code = Mock(is_failure=False)

        self.subscriber.on_connect(client, None, None, reason_code, None)

        client.subscribe.assert_called_once_with("device/uplink", qos=0)

    def test_logs_received_topic_and_payload(self):
        message = Mock(topic="device/uplink", payload=b'{"device_id":"abc"}')

        with self.assertLogs("apps.mqtt.views.web.gateway", level="INFO") as logs:
            self.subscriber.on_message(None, None, message)

        self.assertIn(
            'Received MQTT message on device/uplink: {"device_id":"abc"}',
            logs.output[0],
        )
