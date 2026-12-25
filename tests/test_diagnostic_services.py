"""Unit tests for diagnostic services (dump_mqtt_values and record_topic_changes)."""

import asyncio
import json
import os
import sys
import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401
from homeassistant.exceptions import HomeAssistantError

from custom_components.arotherm_genia_ebusd import (
    _async_register_services,
    async_unload_entry,
)
from custom_components.arotherm_genia_ebusd.const import (
    CONF_ENABLE_EBUSD_TCP,
    CONF_ENABLE_SEND_HEX,
    DOMAIN,
    SERVICE_DUMP_MQTT_VALUES,
    SERVICE_READ_PARAMETER,
    SERVICE_RECORD_TOPIC_CHANGES,
    SERVICE_SEND_HEX_COMMAND,
    SERVICE_WRITE_PARAMETER,
)
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator


class TestDiagnosticServices(unittest.TestCase):
    """Test suite for dump_mqtt_values and record_topic_changes services."""

    def setUp(self) -> None:
        """Set up test environment."""
        self.hass = MagicMock()
        self.registered_services: dict[str, Any] = {}
        self.service_kwargs: dict[str, dict[str, Any]] = {}

        def mock_register(
            domain: str,
            service_name: str,
            handler: Any,
            schema: Any = None,
            *args: Any,
            **kwargs: Any,
        ) -> None:
            self.registered_services[service_name] = handler
            self.service_kwargs[service_name] = kwargs

        self.hass.services.has_service.return_value = False
        self.hass.services.async_register.side_effect = mock_register

        mock_entry = MagicMock()
        mock_entry.options = {CONF_ENABLE_SEND_HEX: True, CONF_ENABLE_EBUSD_TCP: True}
        self.hass.config_entries.async_entries.return_value = [mock_entry]

    def test_services_registered_with_supports_response_only(self) -> None:
        """Verify services register with SupportsResponse.ONLY."""
        from homeassistant.core import SupportsResponse

        _async_register_services(self.hass)

        self.assertIn(SERVICE_DUMP_MQTT_VALUES, self.registered_services)
        self.assertIn(SERVICE_RECORD_TOPIC_CHANGES, self.registered_services)
        self.assertIn(SERVICE_SEND_HEX_COMMAND, self.registered_services)
        self.assertIn(SERVICE_READ_PARAMETER, self.registered_services)
        self.assertIn(SERVICE_WRITE_PARAMETER, self.registered_services)
        self.assertEqual(
            self.service_kwargs[SERVICE_DUMP_MQTT_VALUES].get("supports_response"),
            SupportsResponse.ONLY,
        )
        self.assertEqual(
            self.service_kwargs[SERVICE_RECORD_TOPIC_CHANGES].get("supports_response"),
            SupportsResponse.ONLY,
        )
        self.assertEqual(
            self.service_kwargs[SERVICE_SEND_HEX_COMMAND].get("supports_response"),
            SupportsResponse.ONLY,
        )
        self.assertEqual(
            self.service_kwargs[SERVICE_READ_PARAMETER].get("supports_response"),
            SupportsResponse.ONLY,
        )
        self.assertEqual(
            self.service_kwargs[SERVICE_WRITE_PARAMETER].get("supports_response"),
            SupportsResponse.OPTIONAL,
        )

    def test_dump_mqtt_values_no_instances_raises(self) -> None:
        """Verify dump_mqtt_values raises HomeAssistantError when no coordinators exist."""
        self.hass.data = {DOMAIN: {}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_DUMP_MQTT_VALUES]

        call = MagicMock()
        call.data = {}

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn("No configured instances", str(ctx.exception))

    def test_dump_mqtt_values_single_instance(self) -> None:
        """Verify dump_mqtt_values returns structured dump for single coordinator."""
        from custom_components.arotherm_genia_ebusd.const import (
            CONF_INDOOR_MODEL,
            CONF_OUTDOOR_MODEL,
        )

        entry = MagicMock()
        entry.entry_id = "test_entry_1"
        entry.data = {
            "mqtt_prefix": "ebusd",
            CONF_OUTDOOR_MODEL: "aroTHERM plus VWL 55/6",
            CONF_INDOOR_MODEL: "MiPro Sense",
        }
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_outdoor_circuit = "08.hmux0"
        coord._active_controller_circuit = "15.bass3"
        coord._state[("08.hmux0", "YieldThisYear")] = {"0": {"value": 1500.0}}
        coord._state[("15.bass3", "z1RoomTemp")] = {"temp": {"value": 21.5}}

        self.hass.data = {DOMAIN: {entry.entry_id: coord}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_DUMP_MQTT_VALUES]

        call = MagicMock()
        call.data = {}

        result = asyncio.run(handler(call))
        self.assertIsInstance(result, dict)
        self.assertEqual(result["domain"], DOMAIN)
        self.assertEqual(result["entry_id"], "anonymized_entry_id")
        self.assertEqual(result["mqtt_prefix"], "ebusd")
        self.assertEqual(result["outdoor_model"], "aroTHERM plus VWL 55/6")
        self.assertEqual(result["indoor_model"], "MiPro Sense")
        self.assertEqual(result["active_outdoor_circuit"], "08.hmux0")
        self.assertEqual(result["active_controller_circuit"], "15.bass3")
        self.assertEqual(result["cached_messages_count"], 2)
        self.assertIn("08.hmux0", result["values"])
        self.assertIn("15.bass3", result["values"])
        self.assertEqual(
            result["values"]["08.hmux0"]["YieldThisYear"], {"0": {"value": 1500.0}}
        )

    def test_dump_mqtt_values_filtered_by_circuit(self) -> None:
        """Verify dump_mqtt_values filters results when circuit is specified."""
        entry = MagicMock()
        entry.entry_id = "test_entry_1"
        entry.data = {"mqtt_prefix": "ebusd"}
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_outdoor_circuit = "08.hmux0"
        coord._active_controller_circuit = "15.bass3"
        coord._state[("08.hmux0", "YieldThisYear")] = {"0": {"value": 1500.0}}
        coord._state[("15.bass3", "z1RoomTemp")] = {"temp": {"value": 21.5}}

        self.hass.data = {DOMAIN: {entry.entry_id: coord}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_DUMP_MQTT_VALUES]

        call = MagicMock()
        call.data = {"circuit": "08"}

        result = asyncio.run(handler(call))
        self.assertIn("08.hmux0", result["values"])
        self.assertNotIn("15.bass3", result["values"])
        self.assertEqual(result["cached_messages_count"], 1)

    def test_dump_mqtt_values_multiple_instances(self) -> None:
        """Verify dump_mqtt_values returns keyed dictionary when multiple coordinators exist."""
        entry1 = MagicMock(
            entry_id="entry_1", data={"mqtt_prefix": "ebusd1"}, options={}
        )
        entry2 = MagicMock(
            entry_id="entry_2", data={"mqtt_prefix": "ebusd2"}, options={}
        )

        coord1 = SaunierGeniaCoordinator(self.hass, entry1)
        coord2 = SaunierGeniaCoordinator(self.hass, entry2)

        self.hass.data = {DOMAIN: {entry1.entry_id: coord1, entry2.entry_id: coord2}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_DUMP_MQTT_VALUES]

        call = MagicMock()
        call.data = {}

        result = asyncio.run(handler(call))
        self.assertIn("anonymized_entry_1", result)
        self.assertIn("anonymized_entry_2", result)
        self.assertEqual(result["anonymized_entry_1"]["mqtt_prefix"], "ebusd1")
        self.assertEqual(result["anonymized_entry_2"]["mqtt_prefix"], "ebusd2")

    def test_dump_mqtt_values_anonymization(self) -> None:
        """Verify dump_mqtt_values anonymizes long serial numbers when anonymize=True and preserves when False."""
        entry = MagicMock()
        entry.entry_id = "test_entry_anon"
        entry.data = {"mqtt_prefix": "ebusd"}
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_outdoor_circuit = "08.hmux0"
        coord._active_controller_circuit = "15.bass3"
        raw_serial = "21210500100234560000001234N5"
        coord._state[("08.hmux0", "Scan.08")] = {"id": raw_serial}
        coord._state[("15.bass3", "z1RoomTemp")] = {"temp": {"value": 21.5}}

        self.hass.data = {DOMAIN: {entry.entry_id: coord}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_DUMP_MQTT_VALUES]

        # 1. Test with default anonymize=True
        call_anon = MagicMock()
        call_anon.data = {"anonymize": True}
        res_anon = asyncio.run(handler(call_anon))
        self.assertTrue(res_anon["anonymized"])
        self.assertEqual(res_anon["entry_id"], "anonymized_entry_id")
        masked_id = res_anon["values"]["08.hmux0"]["Scan.08"]["id"]
        self.assertNotEqual(masked_id, raw_serial)
        self.assertEqual(masked_id, "2121********************34N5")
        self.assertTrue(masked_id.startswith("2121"))
        self.assertTrue(masked_id.endswith("34N5"))

        # 2. Test with anonymize=False
        call_raw = MagicMock()
        call_raw.data = {"anonymize": False}
        res_raw = asyncio.run(handler(call_raw))
        self.assertFalse(res_raw["anonymized"])
        self.assertEqual(res_raw["entry_id"], "test_entry_anon")
        self.assertEqual(res_raw["values"]["08.hmux0"]["Scan.08"]["id"], raw_serial)

    def test_record_topic_changes_no_instances_raises(self) -> None:
        """Verify record_topic_changes raises HomeAssistantError when no coordinators exist."""
        self.hass.data = {DOMAIN: {}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_RECORD_TOPIC_CHANGES]

        call = MagicMock()
        call.data = {"duration": 5}

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn("No configured instances", str(ctx.exception))

    def test_record_topic_changes_captures_and_unsubscribes(self) -> None:
        """Verify record_topic_changes collects messages and unsubscribes cleanly."""
        entry = MagicMock(
            entry_id="test_entry", data={"mqtt_prefix": "ebusd"}, options={}
        )
        coord = SaunierGeniaCoordinator(self.hass, entry)
        self.hass.data = {DOMAIN: {entry.entry_id: coord}}

        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_RECORD_TOPIC_CHANGES]

        captured_callback = None
        mock_unsub = MagicMock()

        async def fake_subscribe(
            hass: Any, topic: str, msg_callback: Any, qos: int = 0
        ) -> Any:
            nonlocal captured_callback
            captured_callback = msg_callback
            return mock_unsub

        call = MagicMock()
        call.data = {"duration": 10}

        async def run_test() -> dict[str, Any]:
            with (
                patch(
                    "custom_components.arotherm_genia_ebusd.mqtt.async_subscribe",
                    side_effect=fake_subscribe,
                ),
                patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
            ):

                async def deliver_messages(duration: int) -> None:
                    # Deliver JSON message
                    msg1 = MagicMock()
                    msg1.topic = "ebusd/08/YieldThisYear"
                    msg1.payload = json.dumps({"value": 1200})
                    msg1.retain = True
                    msg1.qos = 0
                    captured_callback(msg1)

                    # Deliver raw text message
                    msg2 = MagicMock()
                    msg2.topic = "ebusd/global/status"
                    msg2.payload = "running;ok"
                    msg2.retain = False
                    msg2.qos = 1
                    captured_callback(msg2)

                    # Deliver bytes message
                    msg3 = MagicMock()
                    msg3.topic = "ebusd/15/temp"
                    msg3.payload = b"21.5"
                    msg3.retain = False
                    msg3.qos = 0
                    captured_callback(msg3)

                    # Deliver serial message with sensitive hardware ID
                    msg4 = MagicMock()
                    msg4.topic = "ebusd/08/Scan.08"
                    msg4.payload = json.dumps({"id": "21210500100234560000001234N5"})
                    msg4.retain = True
                    msg4.qos = 0
                    captured_callback(msg4)

                mock_sleep.side_effect = deliver_messages
                res = await handler(call)
                return res

        result = asyncio.run(run_test())

        self.assertEqual(result["duration_seconds"], 10)
        self.assertTrue(result["anonymized"])
        self.assertEqual(result["mqtt_prefixes"], "ebusd")
        self.assertEqual(result["message_count"], 4)
        self.assertEqual(len(result["records"]), 4)

        self.assertEqual(result["records"][0]["topic"], "ebusd/08/YieldThisYear")
        self.assertEqual(result["records"][0]["payload"], {"value": 1200})
        self.assertTrue(result["records"][0]["retained"])

        self.assertEqual(result["records"][1]["topic"], "ebusd/global/status")
        self.assertEqual(result["records"][1]["payload"], "running;ok")
        self.assertFalse(result["records"][1]["retained"])

        self.assertEqual(result["records"][2]["topic"], "ebusd/15/temp")
        self.assertEqual(
            result["records"][2]["payload"],
            21.5 if isinstance(result["records"][2]["payload"], float) else "21.5",
        )

        self.assertEqual(result["records"][3]["topic"], "ebusd/08/Scan.08")
        self.assertEqual(
            result["records"][3]["payload"]["id"], "2121********************34N5"
        )

        mock_unsub.assert_called_once()

    def test_record_topic_changes_anonymize_disabled(self) -> None:
        """Verify record_topic_changes preserves raw serial numbers when anonymize=False."""
        entry = MagicMock(
            entry_id="test_entry", data={"mqtt_prefix": "ebusd"}, options={}
        )
        coord = SaunierGeniaCoordinator(self.hass, entry)
        self.hass.data = {DOMAIN: {entry.entry_id: coord}}

        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_RECORD_TOPIC_CHANGES]

        captured_callback = None
        mock_unsub = MagicMock()

        async def fake_subscribe(
            hass: Any, topic: str, msg_callback: Any, qos: int = 0
        ) -> Any:
            nonlocal captured_callback
            captured_callback = msg_callback
            return mock_unsub

        call = MagicMock()
        call.data = {"duration": 10, "anonymize": False}
        raw_serial = "21210500100234560000001234N5"

        async def run_test() -> dict[str, Any]:
            with (
                patch(
                    "custom_components.arotherm_genia_ebusd.mqtt.async_subscribe",
                    side_effect=fake_subscribe,
                ),
                patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
            ):

                async def deliver_messages(duration: int) -> None:
                    msg = MagicMock()
                    msg.topic = "ebusd/08/Scan.08"
                    msg.payload = json.dumps({"id": raw_serial})
                    msg.retain = True
                    msg.qos = 0
                    captured_callback(msg)

                mock_sleep.side_effect = deliver_messages
                res = await handler(call)
                return res

        result = asyncio.run(run_test())

        self.assertFalse(result["anonymized"])
        self.assertEqual(result["message_count"], 1)
        self.assertEqual(result["records"][0]["payload"]["id"], raw_serial)
        mock_unsub.assert_called_once()

    def test_record_topic_changes_filtered_by_circuit(self) -> None:
        """Verify record_topic_changes filters messages by circuit parameter."""
        entry = MagicMock(
            entry_id="test_entry", data={"mqtt_prefix": "ebusd"}, options={}
        )
        coord = SaunierGeniaCoordinator(self.hass, entry)
        self.hass.data = {DOMAIN: {entry.entry_id: coord}}

        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_RECORD_TOPIC_CHANGES]

        captured_callback = None
        mock_unsub = MagicMock()

        async def fake_subscribe(
            hass: Any, topic: str, msg_callback: Any, qos: int = 0
        ) -> Any:
            nonlocal captured_callback
            captured_callback = msg_callback
            return mock_unsub

        call = MagicMock()
        call.data = {"duration": 10, "circuit": "08"}

        async def run_test() -> dict[str, Any]:
            with (
                patch(
                    "custom_components.arotherm_genia_ebusd.mqtt.async_subscribe",
                    side_effect=fake_subscribe,
                ),
                patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep,
            ):

                async def deliver_messages(duration: int) -> None:
                    # Message matching 08
                    msg1 = MagicMock(
                        topic="ebusd/08/temp", payload="45.0", retain=False, qos=0
                    )
                    captured_callback(msg1)

                    # Message on 15 (should be filtered out)
                    msg2 = MagicMock(
                        topic="ebusd/15/temp", payload="21.0", retain=False, qos=0
                    )
                    captured_callback(msg2)

                mock_sleep.side_effect = deliver_messages
                res = await handler(call)
                return res

        result = asyncio.run(run_test())
        self.assertEqual(result["message_count"], 1)
        self.assertEqual(result["records"][0]["topic"], "ebusd/08/temp")
        mock_unsub.assert_called_once()

    def test_record_topic_changes_subscribe_failure(self) -> None:
        """Verify record_topic_changes raises HomeAssistantError if subscription fails."""
        entry = MagicMock(
            entry_id="test_entry", data={"mqtt_prefix": "ebusd"}, options={}
        )
        coord = SaunierGeniaCoordinator(self.hass, entry)
        self.hass.data = {DOMAIN: {entry.entry_id: coord}}

        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_RECORD_TOPIC_CHANGES]

        call = MagicMock()
        call.data = {"duration": 5}

        async def run_test() -> None:
            with patch(
                "custom_components.arotherm_genia_ebusd.mqtt.async_subscribe",
                side_effect=RuntimeError("MQTT broker disconnected"),
            ):
                await handler(call)

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(run_test())
        self.assertIn("Error recording MQTT topics", str(ctx.exception))

    def test_services_unregistered_on_unload(self) -> None:
        """Verify services are removed when the last config entry is unloaded."""
        entry = MagicMock()
        entry.entry_id = "test_entry_1"
        self.hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)

        coord = MagicMock()
        coord.async_unload = AsyncMock()
        self.hass.data = {DOMAIN: {entry.entry_id: coord}}

        success = asyncio.run(async_unload_entry(self.hass, entry))
        self.assertTrue(success)

        # Ensure all services including new diagnostic services were removed
        expected_removed = [
            SERVICE_DUMP_MQTT_VALUES,
            SERVICE_RECORD_TOPIC_CHANGES,
            SERVICE_SEND_HEX_COMMAND,
            SERVICE_READ_PARAMETER,
            SERVICE_WRITE_PARAMETER,
        ]
        for srv in expected_removed:
            self.hass.services.async_remove.assert_any_call(DOMAIN, srv)

    def test_send_hex_command_success(self) -> None:
        """Verify send_hex_command connects, sends hex with spaces stripped, and returns response."""
        entry = self.hass.config_entries.async_entries(DOMAIN)[0]
        entry.options = {
            **entry.options,
            "ebusd_tcp_host": "192.168.1.50",
            "ebusd_tcp_port": 8888,
        }
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_SEND_HEX_COMMAND]

        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=b"0aff021b2a0028003c0001\n")
        mock_writer = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_writer.wait_closed = AsyncMock()

        call = MagicMock()
        call.data = {
            "command": "08 b5 1a 04 05 ff 34 28",
            "host": "192.168.1.50",
            "port": 8888,
            "timeout": 5.0,
        }

        with patch(
            "asyncio.open_connection", return_value=(mock_reader, mock_writer)
        ) as mock_connect:
            result = asyncio.run(handler(call))

        mock_connect.assert_called_once_with("192.168.1.50", 8888)
        mock_writer.write.assert_called_once_with(b"hex 08b51a0405ff3428\n")
        mock_writer.close.assert_called_once()
        self.assertEqual(result["command"], "08b51a0405ff3428")
        self.assertEqual(result["response"], "0aff021b2a0028003c0001")
        self.assertTrue(result["success"])
        self.assertEqual(result["host"], "192.168.1.50")
        self.assertEqual(result["port"], 8888)

    def test_send_hex_command_uses_configured_tcp_options_when_omitted(self) -> None:
        """Verify send_hex_command uses configured ebusd_tcp_host/port when omitted."""
        entry = self.hass.config_entries.async_entries(DOMAIN)[0]
        entry.options = {
            **entry.options,
            "enable_send_hex": True,
            "enable_ebusd_tcp": True,
            "ebusd_tcp_host": "ebusd.internal",
            "ebusd_tcp_port": 8899,
        }

        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_SEND_HEX_COMMAND]

        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=b"00\n")
        mock_writer = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_writer.wait_closed = AsyncMock()

        call = MagicMock()
        call.data = {"command": "08 b5 1a 04"}

        with patch(
            "asyncio.open_connection", return_value=(mock_reader, mock_writer)
        ) as mock_connect:
            result = asyncio.run(handler(call))

        mock_connect.assert_called_once_with("ebusd.internal", 8899)
        self.assertEqual(result["host"], "ebusd.internal")
        self.assertEqual(result["port"], 8899)

    def test_send_hex_command_disabled_by_default_raises(self) -> None:
        """Verify send_hex_command raises HomeAssistantError when not enabled in options."""
        mock_entry = MagicMock()
        mock_entry.options = {CONF_ENABLE_SEND_HEX: False}
        self.hass.config_entries.async_entries.return_value = [mock_entry]
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_SEND_HEX_COMMAND]

        call = MagicMock()
        call.data = {"command": "08b51a"}

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn("service is disabled for security reasons", str(ctx.exception))

    def test_send_hex_command_invalid_hex_raises(self) -> None:
        """Verify send_hex_command raises HomeAssistantError on non-hex characters."""
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_SEND_HEX_COMMAND]

        call = MagicMock()
        call.data = {"command": "08b51a0405ffZZ"}

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn("Invalid hexadecimal command", str(ctx.exception))

    def test_send_hex_command_empty_hex_raises(self) -> None:
        """Verify send_hex_command raises HomeAssistantError on empty string."""
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_SEND_HEX_COMMAND]

        call = MagicMock()
        call.data = {"command": "   "}

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn("Invalid hexadecimal command", str(ctx.exception))

    def test_send_hex_command_err_response(self) -> None:
        """Verify send_hex_command flags success=False when ebusd returns ERR."""
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_SEND_HEX_COMMAND]

        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=b"ERR: command not enabled\n")
        mock_writer = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_writer.wait_closed = AsyncMock()

        call = MagicMock()
        call.data = {"command": "08b51a"}

        with patch("asyncio.open_connection", return_value=(mock_reader, mock_writer)):
            result = asyncio.run(handler(call))

        self.assertFalse(result["success"])
        self.assertEqual(result["response"], "ERR: command not enabled")

    def test_send_hex_command_connection_error_raises(self) -> None:
        """Verify send_hex_command raises HomeAssistantError on TCP connection refusal."""
        entry = self.hass.config_entries.async_entries(DOMAIN)[0]
        entry.options = {
            **entry.options,
            "ebusd_tcp_host": "10.0.0.99",
            "ebusd_tcp_port": 8888,
        }
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_SEND_HEX_COMMAND]

        call = MagicMock()
        call.data = {"command": "08b51a", "host": "10.0.0.99"}

        with (
            patch("asyncio.open_connection", side_effect=OSError("Connection refused")),
            self.assertRaises(HomeAssistantError) as ctx,
        ):
            asyncio.run(handler(call))
        self.assertIn("Could not connect to eBUSd TCP daemon", str(ctx.exception))

    def test_send_hex_command_falls_back_to_addon_hostname(self) -> None:
        """Verify send_hex_command tries HA add-on hostnames first and falls back to 127.0.0.1."""
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_SEND_HEX_COMMAND]

        call = MagicMock()
        call.data = {"command": "08b51a", "host": "127.0.0.1"}

        mock_writer = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_writer.wait_closed = AsyncMock()
        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=b"0aff021b\n")

        calls = []

        async def fake_open_connection(h: str, p: int):
            calls.append((h, p))
            if h == "b4d7ad18-ebusd":
                return mock_reader, mock_writer
            raise OSError("Connection refused")

        with patch("asyncio.open_connection", side_effect=fake_open_connection):
            result = asyncio.run(handler(call))

        self.assertEqual(calls, [("b4d7ad18-ebusd", 8888)])
        self.assertTrue(result["success"])
        self.assertEqual(result["response"], "0aff021b")
        self.assertEqual(result["host"], "b4d7ad18-ebusd")

        calls.clear()

        async def fake_open_loopback_only(h: str, p: int):
            calls.append((h, p))
            if h == "127.0.0.1":
                return mock_reader, mock_writer
            raise OSError("Connection refused")

        with patch("asyncio.open_connection", side_effect=fake_open_loopback_only):
            result_loopback = asyncio.run(handler(call))

        self.assertEqual(
            calls,
            [
                ("b4d7ad18-ebusd", 8888),
                ("2ad9b828-ebusd", 8888),
                ("local-ebusd", 8888),
                ("ebusd", 8888),
                ("ebusd.local", 8888),
                ("127.0.0.1", 8888),
            ],
        )
        self.assertEqual(result_loopback["host"], "127.0.0.1")

    def test_send_hex_command_timeout_raises(self) -> None:
        """Verify send_hex_command raises HomeAssistantError on TCP timeout."""
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_SEND_HEX_COMMAND]

        call = MagicMock()
        call.data = {"command": "08b51a", "timeout": 2.0}

        with (
            patch("asyncio.open_connection", side_effect=TimeoutError()),
            self.assertRaises(HomeAssistantError) as ctx,
        ):
            asyncio.run(handler(call))
        self.assertIn("Timeout", str(ctx.exception))

    def test_read_parameter_no_instances_raises(self) -> None:
        """Verify read_parameter raises HomeAssistantError when no coordinators exist."""
        self.hass.data = {DOMAIN: {}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_READ_PARAMETER]

        call = MagicMock()
        call.data = {"circuit": "08", "name": "Status01"}

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn("No configured instances", str(ctx.exception))

    def test_read_parameter_empty_parameters_raises(self) -> None:
        """Verify read_parameter raises HomeAssistantError if circuit or name is empty."""
        entry = MagicMock()
        coord = SaunierGeniaCoordinator(self.hass, entry)
        self.hass.data = {DOMAIN: {"e1": coord}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_READ_PARAMETER]

        call = MagicMock()
        call.data = {"circuit": "  ", "name": "Status01"}
        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn(
            "Both 'circuit' and 'name' parameters must be non-empty", str(ctx.exception)
        )

        call.data = {"circuit": "08", "name": "  "}
        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn(
            "Both 'circuit' and 'name' parameters must be non-empty", str(ctx.exception)
        )

    def test_read_parameter_returns_cached_value(self) -> None:
        """Verify read_parameter returns cached dictionary when force=False without publishing /get."""
        entry = MagicMock()
        entry.data = {"mqtt_prefix": "ebusd"}
        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_outdoor_circuit = "08.hmux0"
        coord._state[("08.hmux0", "Status01")] = {"temp1": 42.5, "return_temp": 38.0}
        coord.async_request_get = AsyncMock()

        self.hass.data = {DOMAIN: {"e1": coord}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_READ_PARAMETER]

        call = MagicMock()
        call.data = {"circuit": "hmu", "name": "Status01", "force": False}

        result = asyncio.run(handler(call))
        self.assertEqual(result["circuit"], "hmu")
        self.assertEqual(result["target_circuit"], "08.hmux0")
        self.assertEqual(result["name"], "Status01")
        self.assertEqual(result["value"], {"temp1": 42.5, "return_temp": 38.0})
        self.assertTrue(result["cached"])
        coord.async_request_get.assert_not_called()

    def test_read_parameter_force_fetches_via_mqtt(self) -> None:
        """Verify read_parameter forces active request and resolves when listener is notified."""
        entry = MagicMock()
        entry.data = {"mqtt_prefix": "ebusd"}
        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_outdoor_circuit = "08.hmux0"

        async def fake_request_get(circuit: str, message: str) -> None:
            coord._state[("08.hmux0", "Status01")] = {"temp1": 45.0}
            coord._async_notify_message_listeners("08.hmux0", "Status01")

        coord.async_request_get = AsyncMock(side_effect=fake_request_get)

        self.hass.data = {DOMAIN: {"e1": coord}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_READ_PARAMETER]

        call = MagicMock()
        call.data = {
            "circuit": "08",
            "name": "Status01",
            "force": True,
            "timeout": 2.0,
        }

        result = asyncio.run(handler(call))
        self.assertEqual(result["circuit"], "08")
        self.assertEqual(result["name"], "Status01")
        self.assertEqual(result["value"], {"temp1": 45.0})
        self.assertFalse(result["cached"])
        coord.async_request_get.assert_awaited_once_with("08", "Status01")

    def test_read_parameter_timeout_raises(self) -> None:
        """Verify read_parameter raises HomeAssistantError on timeout waiting for MQTT response."""
        entry = MagicMock()
        entry.data = {"mqtt_prefix": "ebusd"}
        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_outdoor_circuit = "08.hmux0"
        coord.async_request_get = AsyncMock()

        self.hass.data = {DOMAIN: {"e1": coord}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_READ_PARAMETER]

        call = MagicMock()
        call.data = {
            "circuit": "08",
            "name": "Status01",
            "force": True,
            "timeout": 0.05,
        }

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn("Timeout waiting for eBUSd MQTT response", str(ctx.exception))

    def test_write_parameter_no_instances_raises(self) -> None:
        """Verify write_parameter raises HomeAssistantError when no coordinators exist."""
        self.hass.data = {DOMAIN: {}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_WRITE_PARAMETER]

        call = MagicMock()
        call.data = {"circuit": "08", "name": "Status01", "value": 1}

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn("No configured instances", str(ctx.exception))

    def test_write_parameter_empty_parameters_raises(self) -> None:
        """Verify write_parameter raises HomeAssistantError if circuit or name is empty."""
        entry = MagicMock()
        coord = SaunierGeniaCoordinator(self.hass, entry)
        self.hass.data = {DOMAIN: {"e1": coord}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_WRITE_PARAMETER]

        call = MagicMock()
        call.data = {"circuit": "", "name": "Z1OpMode", "value": "night"}
        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn(
            "Both 'circuit' and 'name' parameters must be non-empty", str(ctx.exception)
        )

    def test_write_parameter_success(self) -> None:
        """Verify write_parameter invokes coordinator.async_write_parameter and returns status."""
        entry = MagicMock()
        entry.data = {"mqtt_prefix": "ebusd"}
        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_controller_circuit = "15.bass3"
        coord.async_write_parameter = AsyncMock()

        self.hass.data = {DOMAIN: {"e1": coord}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_WRITE_PARAMETER]

        call = MagicMock()
        call.data = {"circuit": "bass3", "name": "Z1OpMode", "value": "night"}

        result = asyncio.run(handler(call))
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["circuit"], "bass3")
        self.assertEqual(result["target_circuit"], "15.bass3")
        self.assertEqual(result["name"], "Z1OpMode")
        self.assertEqual(result["value"], "night")
        self.assertEqual(result["topic"], "ebusd/15.bass3/Z1OpMode/set")
        coord.async_write_parameter.assert_awaited_once_with(
            "bass3", "Z1OpMode", "night"
        )

    def test_write_parameter_publish_error_raises(self) -> None:
        """Verify write_parameter raises HomeAssistantError when publishing fails."""
        entry = MagicMock()
        entry.data = {"mqtt_prefix": "ebusd"}
        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_controller_circuit = "15.bass3"
        coord.async_write_parameter = AsyncMock(
            side_effect=RuntimeError("MQTT connection lost")
        )

        self.hass.data = {DOMAIN: {"e1": coord}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_WRITE_PARAMETER]

        call = MagicMock()
        call.data = {"circuit": "bass3", "name": "Z1OpMode", "value": "night"}

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(handler(call))
        self.assertIn("Failed to publish write parameter", str(ctx.exception))

    def test_diagnostics_redacts_serial_and_counter(self) -> None:
        """Verify TO_REDACT includes counter/serialnumber and diagnostics calls async_redact_data."""
        from custom_components.arotherm_genia_ebusd.diagnostics import (
            TO_REDACT,
            async_get_config_entry_diagnostics,
        )

        self.assertIn("counter", TO_REDACT)
        self.assertIn("serialnumber", TO_REDACT)
        self.assertIn("serial_number", TO_REDACT)
        self.assertIn("serial", TO_REDACT)
        self.assertIn("mac", TO_REDACT)

        entry = MagicMock()
        entry.entry_id = "diag_entry"
        entry.version = 1
        entry.domain = DOMAIN
        entry.title = "Saunier"
        entry.data = {"mqtt_prefix": "ebusd"}
        entry.options = {"ebusd_tcp_host": "192.168.1.50", "api_token": "secret-val"}
        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._state[("scan.08", "Id")] = {
            "product": "00201",
            "counter": "999999",
            "SerialNumber": "SN-12345",
        }
        self.hass.data = {DOMAIN: {"diag_entry": coord}}

        diag = asyncio.run(async_get_config_entry_diagnostics(self.hass, entry))
        self.assertIn("bus_state", diag)
        self.assertEqual(diag["entry"]["options"]["ebusd_tcp_host"], "**REDACTED**")
        self.assertEqual(diag["entry"]["options"]["api_token"], "**REDACTED**")
        self.assertEqual(diag["bus_state"]["scan.08"]["Id"]["counter"], "**REDACTED**")
        self.assertEqual(
            diag["bus_state"]["scan.08"]["Id"]["SerialNumber"], "**REDACTED**"
        )
        self.assertEqual(diag["bus_state"]["scan.08"]["Id"]["product"], "00201")

    def test_read_parameter_offline_and_multi_instance_selection(self) -> None:
        """read_parameter fails fast offline and prefers operational multi-instance coordinator."""
        entry_off = MagicMock()
        entry_off.data = {"mqtt_prefix": "ebusd_off"}
        coord_off = SaunierGeniaCoordinator(self.hass, entry_off)
        coord_off._state[("global", "signal")] = {"value": "false"}
        coord_off.async_request_get = AsyncMock()

        self.hass.data = {DOMAIN: {"e_off": coord_off}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_READ_PARAMETER]

        call_off = MagicMock()
        call_off.data = {"circuit": "08", "name": "Status01", "force": True}
        with self.assertRaises(HomeAssistantError):
            asyncio.run(handler(call_off))
        coord_off.async_request_get.assert_not_called()

        entry_on = MagicMock()
        entry_on.data = {"mqtt_prefix": "ebusd_on"}
        coord_on = SaunierGeniaCoordinator(self.hass, entry_on)
        coord_on._active_outdoor_circuit = "hmux0"
        coord_on._state[("hmux0", "Status01")] = {"temp1": 33.5}
        coord_on._last_telemetry_time = 999999999.0
        coord_on.async_request_get = AsyncMock()

        with patch("time.monotonic", return_value=999999999.0):
            self.hass.data = {DOMAIN: {"e_off": coord_off, "e_on": coord_on}}
            call_on = MagicMock()
            call_on.data = {"circuit": "hmu", "name": "Status01", "force": False}
            result = asyncio.run(handler(call_on))
            self.assertTrue(result["cached"])
            self.assertEqual(result["value"], {"temp1": 33.5})

    def test_dump_mqtt_values_includes_ebusd_info_and_redacts_when_anonymized(
        self,
    ) -> None:
        """dump_mqtt_values appends sanitized ebusd TCP info, repair issues, and device versions."""
        from pathlib import Path

        entry = MagicMock()
        entry.entry_id = "test_tcp_dump"
        entry.data = {"mqtt_prefix": "ebusd"}
        entry.options = {CONF_ENABLE_EBUSD_TCP: True}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_repair_issues.add("outdated_controller_csv")
        coord._device_versions["outdoor_unit"] = {
            "sw_version": "05.02",
            "hw_version": "51.03",
            "serial_number": "21244100100353470001001234",
        }
        sample_info = (
            "version: ebusd 26.1.26.1\n"
            "device: enh:192.168.1.45:9999, enhanced 1.0\n"
            'address 08: slave #11, scanned "MF=Vaillant;ID=HMUX0;SW=0502;HW=5103", loaded "vaillant/08.hmux0.csv"\n'
            "serial: 21244100100353470001001234\n"
        )

        self.hass.data = {DOMAIN: {entry.entry_id: coord}}
        _async_register_services(self.hass)
        handler = self.registered_services[SERVICE_DUMP_MQTT_VALUES]

        with patch.object(
            coord,
            "_async_send_ebusd_tcp_command",
            new=AsyncMock(return_value=sample_info),
        ):
            call = MagicMock()
            call.data = {"anonymize": True}
            result = asyncio.run(handler(call))

        self.assertEqual(result["active_repair_issues"], ["outdated_controller_csv"])
        self.assertEqual(
            result["device_versions"]["outdoor_unit"]["serial_number"], "**REDACTED**"
        )
        self.assertIn("ebusd_info", result)
        joined = "\n".join(result["ebusd_info"])
        self.assertIn("version: ebusd 26.1.26.1", joined)
        self.assertIn("enh:**REDACTED_IP**:9999", joined)
        self.assertIn("**REDACTED_SERIAL**", joined)
        self.assertNotIn("192.168.1.45", joined)
        self.assertNotIn("21244100100353470001001234", joined)

        # Fallback to cached info when live TCP command fails; anonymize=False keeps raw lines
        with patch.object(
            coord,
            "_async_send_ebusd_tcp_command",
            new=AsyncMock(side_effect=OSError("connection refused")),
        ):
            call_raw = MagicMock()
            call_raw.data = {"anonymize": False}
            result_raw = asyncio.run(handler(call_raw))

        self.assertIn("ebusd_info", result_raw)
        self.assertIn("192.168.1.45", "\n".join(result_raw["ebusd_info"]))

        # When TCP is disabled, ebusd_info is omitted cleanly
        entry.options = {CONF_ENABLE_EBUSD_TCP: False}
        call_no_tcp = MagicMock()
        call_no_tcp.data = {}
        result_no_tcp = asyncio.run(handler(call_no_tcp))
        self.assertNotIn("ebusd_info", result_no_tcp)

        # Verify GitHub Issue Form templates exist with LF endings and request key diagnostics
        tpl_dir = Path(__file__).resolve().parent.parent / ".github" / "ISSUE_TEMPLATE"
        for name in ("config.yml", "bug_report.yml", "hardware_support.yml"):
            p = tpl_dir / name
            self.assertTrue(p.is_file(), f"Missing issue template: {name}")
            raw = p.read_bytes()
            self.assertNotIn(b"\r\n", raw, f"{name} must use LF line endings")
        for form_name in ("bug_report.yml", "hardware_support.yml"):
            txt = (tpl_dir / form_name).read_text(encoding="utf-8")
            self.assertIn("dump_mqtt_values", txt)
            self.assertIn("ebusctl info", txt)

    def test_privileged_services_security_and_zone_bounds(self) -> None:
        """Verify admin-only gating, identifier/payload validation, SSRF protection, and zone bounds."""
        from custom_components.arotherm_genia_ebusd.const import (
            SERVICE_CANCEL_QUICK_VETO,
            SERVICE_QUICK_VETO,
            SERVICE_SET_WEEKLY_TIMER,
        )

        # Configure hass.auth to distinguish non-admin vs admin users
        non_admin_user = MagicMock(is_admin=False)
        admin_user = MagicMock(is_admin=True)

        async def fake_get_user(uid: str):
            if uid == "admin-1":
                return admin_user
            if uid == "user-1":
                return non_admin_user
            return None

        self.hass.auth = MagicMock()
        self.hass.auth.async_get_user = AsyncMock(side_effect=fake_get_user)

        entry = self.hass.config_entries.async_entries(DOMAIN)[0]
        entry.entry_id = "entry_1"
        entry.options = {
            CONF_ENABLE_SEND_HEX: True,
            "enable_ebusd_tcp": True,
            "ebusd_tcp_host": "127.0.0.1",
            "ebusd_tcp_port": 8888,
        }

        coord = MagicMock()
        coord.is_ebus_operational = True
        coord.mqtt_prefix = "ebusd"
        coord.outdoor_model = "GeniaAir Max ES 12"
        coord.indoor_model = "Hydraulic Module"
        coord.active_outdoor_circuit = "hmux0"
        coord.active_controller_circuit = "bass3"
        coord._state = {("bass3", "Z1OpMode"): {"value": "auto"}}
        coord._device_versions = {}
        coord._active_repair_issues = set()
        coord.async_get_ebusd_info_lines = AsyncMock(return_value=None)
        coord.resolve_circuit = lambda c: c
        coord.has_zone = lambda z: z == 1
        coord.heating_circuits = 1
        coord.async_write_parameter = AsyncMock(return_value=True)
        coord.async_request_get = AsyncMock()
        coord.get_message = MagicMock(return_value=None)
        coord.get_str = MagicMock(return_value=None)
        coord._last_telemetry_time = None
        self.hass.data = {DOMAIN: {"entry_1": coord}}

        _async_register_services(self.hass)

        def make_call(data: dict, user_id: str | None) -> MagicMock:
            c = MagicMock()
            c.data = data
            c.context = MagicMock()
            c.context.user_id = user_id
            return c

        # 1. Non-admin human users are blocked on privileged services
        for srv, payload in (
            (SERVICE_SEND_HEX_COMMAND, {"command": "08b51a"}),
            (
                SERVICE_WRITE_PARAMETER,
                {"circuit": "bass3", "name": "Z1OpMode", "value": "auto"},
            ),
            (SERVICE_READ_PARAMETER, {"circuit": "bass3", "name": "Z1OpMode"}),
            (SERVICE_DUMP_MQTT_VALUES, {"anonymize": False}),
            (SERVICE_RECORD_TOPIC_CHANGES, {"duration": 5, "anonymize": False}),
        ):
            with self.assertRaises(HomeAssistantError) as ctx:
                asyncio.run(self.registered_services[srv](make_call(payload, "user-1")))
            self.assertIn("administrator privileges", str(ctx.exception))

        # 2. Anonymized dump_mqtt_values remains accessible to non-admin users
        res_anon = asyncio.run(
            self.registered_services[SERVICE_DUMP_MQTT_VALUES](
                make_call({"anonymize": True}, "user-1")
            )
        )
        self.assertTrue(res_anon["anonymized"])

        # 3. Admin user and automation (user_id=None) are allowed on write_parameter
        res_admin = asyncio.run(
            self.registered_services[SERVICE_WRITE_PARAMETER](
                make_call(
                    {"circuit": "bass3", "name": "Z1OpMode", "value": "auto"},
                    "admin-1",
                )
            )
        )
        self.assertEqual(res_admin["status"], "success")
        res_auto = asyncio.run(
            self.registered_services[SERVICE_WRITE_PARAMETER](
                make_call(
                    {"circuit": "bass3", "name": "Z1OpMode", "value": "auto"},
                    None,
                )
            )
        )
        self.assertEqual(res_auto["status"], "success")

        # 4. Topic/CLI injection and non-finite numeric writes fail closed before MQTT
        coord.async_write_parameter.reset_mock()
        for bad_call in (
            {"circuit": "bass3/../evil", "name": "Z1OpMode", "value": "auto"},
            {"circuit": "bass3", "name": "Z1OpMode#", "value": "auto"},
            {"circuit": "bass3", "name": "Z1OpMode", "value": "auto\nquit"},
            {"circuit": "bass3", "name": "Z1OpMode", "value": float("nan")},
            {"circuit": "bass3", "name": "Z1OpMode", "value": float("inf")},
        ):
            with self.assertRaises(HomeAssistantError):
                asyncio.run(
                    self.registered_services[SERVICE_WRITE_PARAMETER](
                        make_call(bad_call, "admin-1")
                    )
                )
        coord.async_write_parameter.assert_not_awaited()

        # 5. send_hex_command rejects odd length, oversized (>128), unconfigured host/port override,
        #    and marks empty or lowercase 'err:' responses as success=False
        hex_handler = self.registered_services[SERVICE_SEND_HEX_COMMAND]
        for bad_hex in (
            {"command": "08b"},
            {"command": "aa" * 65},
            {"command": "08b51a", "host": "169.254.169.254"},
            {"command": "08b51a", "port": 9999},
            {"command": "08b51a", "entry_id": "nonexistent"},
        ):
            with self.assertRaises(HomeAssistantError):
                asyncio.run(hex_handler(make_call(bad_hex, "admin-1")))

        mock_writer = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_writer.wait_closed = AsyncMock()
        for raw_resp in (b"err: invalid\n", b""):
            mock_reader = AsyncMock()
            mock_reader.readline = AsyncMock(return_value=raw_resp)
            with patch(
                "asyncio.open_connection", return_value=(mock_reader, mock_writer)
            ):
                res_err = asyncio.run(
                    hex_handler(
                        make_call({"command": "08b51a", "entry_id": "entry_1"}, None)
                    )
                )
            self.assertFalse(res_err["success"])

        # 6. Unconfigured zone rejected in quick_veto, cancel_quick_veto, set_weekly_timer
        with self.assertRaises(HomeAssistantError):
            asyncio.run(
                self.registered_services[SERVICE_QUICK_VETO](
                    make_call({"zone": 2, "temperature": 22.0}, None)
                )
            )
        with self.assertRaises(HomeAssistantError):
            asyncio.run(
                self.registered_services[SERVICE_CANCEL_QUICK_VETO](
                    make_call({"zone": 2}, None)
                )
            )
        with self.assertRaises(HomeAssistantError):
            asyncio.run(
                self.registered_services[SERVICE_SET_WEEKLY_TIMER](
                    make_call(
                        {
                            "circuit_type": "heating_z2",
                            "day": "Monday",
                            "action": "clear",
                        },
                        None,
                    )
                )
            )

    def test_optional_entry_id_targets_single_instance_without_breaking_default(
        self,
    ) -> None:
        """Verify optional entry_id routes all control/diagnostic services to the chosen instance."""
        from custom_components.arotherm_genia_ebusd.const import (
            SERVICE_CANCEL_HOLIDAY_MODE,
            SERVICE_CANCEL_QUICK_VETO,
            SERVICE_CANCEL_VENTILATION_BOOST,
            SERVICE_FORCE_DHW_BOOST,
            SERVICE_QUICK_VETO,
            SERVICE_SET_HOLIDAY_MODE,
            SERVICE_SET_LEGIONELLA_PROTECTION,
            SERVICE_SET_WEEKLY_TIMER,
            SERVICE_START_VENTILATION_BOOST,
        )

        def make_coord(prefix: str) -> MagicMock:
            c = MagicMock()
            c.is_ebus_operational = True
            c.mqtt_prefix = prefix
            c.outdoor_model = "GeniaAir Max ES 12"
            c.indoor_model = "Hydraulic Module"
            c.active_outdoor_circuit = "hmux0"
            c.active_controller_circuit = "bass3"
            c._state = {("bass3", "Z1OpMode"): {"value": "auto"}}
            c._device_versions = {}
            c._active_repair_issues = set()
            c.async_get_ebusd_info_lines = AsyncMock(return_value=None)
            c.has_zone = lambda z: z == 1
            c.heating_circuits = 1
            c.is_cooling_active = MagicMock(return_value=False)
            c.is_cooling_quick_veto_active = MagicMock(return_value=False)
            c.is_pending_cooling_veto_restore = MagicMock(return_value=False)
            c.timer_write_lock = asyncio.Lock()
            c.get_float = MagicMock(return_value=21.0)
            c.async_trigger_dhw_boost = AsyncMock()
            c.async_set_quick_veto = AsyncMock()
            c.async_cancel_quick_veto = AsyncMock()
            c.async_activate_holiday_mode = AsyncMock()
            c.async_cancel_holiday_mode = AsyncMock()
            c.async_activate_ventilation_boost = AsyncMock()
            c.async_cancel_ventilation_boost = AsyncMock()
            c.async_write_parameter = AsyncMock(return_value=True)
            c.async_set_optimistic_active_slots = MagicMock()
            return c

        c1 = make_coord("ebusd_house")
        c2 = make_coord("ebusd_guest")
        self.hass.data = {DOMAIN: {"entry_1": c1, "entry_2": c2}}
        _async_register_services(self.hass)

        def make_call(data: dict) -> MagicMock:
            c = MagicMock()
            c.data = data
            c.context = MagicMock(user_id=None)
            return c

        # Targeted calls with entry_id="entry_2" touch ONLY c2
        asyncio.run(
            self.registered_services[SERVICE_FORCE_DHW_BOOST](
                make_call({"entry_id": "entry_2"})
            )
        )
        c1.async_trigger_dhw_boost.assert_not_awaited()
        c2.async_trigger_dhw_boost.assert_awaited_once()

        asyncio.run(
            self.registered_services[SERVICE_QUICK_VETO](
                make_call({"temperature": 22.0, "entry_id": "entry_2"})
            )
        )
        c1.async_set_quick_veto.assert_not_awaited()
        c2.async_set_quick_veto.assert_awaited_once()

        asyncio.run(
            self.registered_services[SERVICE_CANCEL_QUICK_VETO](
                make_call({"entry_id": "entry_2"})
            )
        )
        c1.async_cancel_quick_veto.assert_not_awaited()
        c2.async_cancel_quick_veto.assert_awaited_once()

        asyncio.run(
            self.registered_services[SERVICE_SET_HOLIDAY_MODE](
                make_call({"temperature": 15.0, "entry_id": "entry_2"})
            )
        )
        c1.async_activate_holiday_mode.assert_not_awaited()
        c2.async_activate_holiday_mode.assert_awaited_once()

        asyncio.run(
            self.registered_services[SERVICE_CANCEL_HOLIDAY_MODE](
                make_call({"entry_id": "entry_2"})
            )
        )
        c1.async_cancel_holiday_mode.assert_not_awaited()
        c2.async_cancel_holiday_mode.assert_awaited_once()

        asyncio.run(
            self.registered_services[SERVICE_START_VENTILATION_BOOST](
                make_call({"entry_id": "entry_2"})
            )
        )
        c1.async_activate_ventilation_boost.assert_not_awaited()
        c2.async_activate_ventilation_boost.assert_awaited_once()

        asyncio.run(
            self.registered_services[SERVICE_CANCEL_VENTILATION_BOOST](
                make_call({"entry_id": "entry_2"})
            )
        )
        c1.async_cancel_ventilation_boost.assert_not_awaited()
        c2.async_cancel_ventilation_boost.assert_awaited_once()

        asyncio.run(
            self.registered_services[SERVICE_SET_LEGIONELLA_PROTECTION](
                make_call({"day": "off", "entry_id": "entry_2"})
            )
        )
        c1.async_write_parameter.assert_not_awaited()
        c2.async_write_parameter.assert_awaited_once_with(
            "bass3", "HwcLegionellaDay", "0"
        )

        c2.async_write_parameter.reset_mock()
        asyncio.run(
            self.registered_services[SERVICE_SET_WEEKLY_TIMER](
                make_call(
                    {
                        "circuit_type": "heating",
                        "day": "Monday",
                        "action": "clear",
                        "entry_id": "entry_2",
                    }
                )
            )
        )
        c1.async_write_parameter.assert_not_awaited()
        c2.async_write_parameter.assert_awaited_once()

        dump_res = asyncio.run(
            self.registered_services[SERVICE_DUMP_MQTT_VALUES](
                make_call({"entry_id": "entry_2"})
            )
        )
        self.assertEqual(dump_res["mqtt_prefix"], "ebusd_guest")

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.mqtt.async_subscribe",
                new_callable=AsyncMock,
                return_value=MagicMock(),
            ) as mock_sub,
            patch("asyncio.sleep", new_callable=AsyncMock),
        ):
            rec_res = asyncio.run(
                self.registered_services[SERVICE_RECORD_TOPIC_CHANGES](
                    make_call({"duration": 5, "entry_id": "entry_2"})
                )
            )
        self.assertEqual(rec_res["mqtt_prefixes"], "ebusd_guest")
        mock_sub.assert_awaited_once()

        # Unknown entry_id raises HomeAssistantError without touching any instance
        with self.assertRaises(HomeAssistantError):
            asyncio.run(
                self.registered_services[SERVICE_FORCE_DHW_BOOST](
                    make_call({"entry_id": "missing_entry"})
                )
            )

        # Single-instance default (omitting entry_id) routes automatically to that instance
        c1.async_trigger_dhw_boost.reset_mock()
        self.hass.data = {DOMAIN: {"entry_1": c1}}
        asyncio.run(self.registered_services[SERVICE_FORCE_DHW_BOOST](make_call({})))
        c1.async_trigger_dhw_boost.assert_awaited_once()

    def test_diagnostics_and_anonymize_redact_vrc700_pii_and_serial_values(
        self,
    ) -> None:
        """Diagnostics, dump_mqtt_values, and record_topic_changes redact installer PII, PINs, and serial values."""
        from custom_components.arotherm_genia_ebusd.diagnostics import (
            TO_REDACT,
            async_get_config_entry_diagnostics,
        )

        for key in (
            "installer1",
            "installer2",
            "phonenumber1",
            "phonenumber2",
            "keycodeforconfigmenu",
        ):
            self.assertIn(key, TO_REDACT)

        entry = MagicMock()
        entry.entry_id = "pii_diag_entry"
        entry.version = 1
        entry.domain = DOMAIN
        entry.title = "Vaillant VRC 700"
        entry.data = {"mqtt_prefix": "ebusd"}
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._state[("700", "Installer1")] = {"value": "Hans Mueller"}
        coord._state[("700", "Installer2")] = {"value": "Heizung GmbH"}
        coord._state[("700", "PhoneNumber1")] = {"value": "+49 170 1234567"}
        coord._state[("700", "PhoneNumber2")] = {"value": "089-998877"}
        coord._state[("700", "KeyCodeforConfigMenu")] = {"value": 1234}
        coord._state[("700", "RawDeviceInfo")] = {
            "value": "21210400100253050001000012N3",
            "note": "unit 002018484600000000001234 online",
            "status": "heating",
        }
        self.hass.data = {DOMAIN: {entry.entry_id: coord}}

        # 1. Diagnostics redacts PII keys AND serial values under generic keys
        diag = asyncio.run(async_get_config_entry_diagnostics(self.hass, entry))
        bus_700 = diag["bus_state"]["700"]
        for pii_msg in (
            "Installer1",
            "Installer2",
            "PhoneNumber1",
            "PhoneNumber2",
            "KeyCodeforConfigMenu",
        ):
            self.assertEqual(bus_700[pii_msg], "**REDACTED**", pii_msg)
        self.assertEqual(bus_700["RawDeviceInfo"]["value"], "**REDACTED**")
        self.assertNotIn("002018484600000000001234", bus_700["RawDeviceInfo"]["note"])
        self.assertEqual(bus_700["RawDeviceInfo"]["status"], "heating")

        # 2. dump_mqtt_values(anonymize=True) redacts PII strings AND integer PIN
        _async_register_services(self.hass)
        dump_handler = self.registered_services[SERVICE_DUMP_MQTT_VALUES]
        dump_res = asyncio.run(dump_handler(MagicMock(data={"anonymize": True})))
        dumped_700 = dump_res["values"]["700"]
        for pii_msg in (
            "Installer1",
            "Installer2",
            "PhoneNumber1",
            "PhoneNumber2",
            "KeyCodeforConfigMenu",
        ):
            self.assertEqual(
                dumped_700[pii_msg]["value"], "**REDACTED**", f"dump {pii_msg}"
            )
        self.assertNotEqual(
            dumped_700["RawDeviceInfo"]["value"], "21210400100253050001000012N3"
        )
        self.assertEqual(dumped_700["RawDeviceInfo"]["status"], "heating")

        # 3. record_topic_changes(anonymize=True) redacts nested MQTT payloads by topic name
        captured_cb: list[Any] = []

        async def _fake_sub(_h: Any, _topic: str, cb: Any, **_kw: Any) -> MagicMock:
            captured_cb.append(cb)
            cb(
                MagicMock(
                    topic="ebusd/700/Installer1",
                    payload=json.dumps({"0": {"value": "Hans Mueller"}}),
                    retain=False,
                    qos=0,
                )
            )
            cb(
                MagicMock(
                    topic="ebusd/700/KeyCodeforConfigMenu",
                    payload=json.dumps({"0": {"value": 1234}}),
                    retain=False,
                    qos=0,
                )
            )
            return MagicMock()

        rec_handler = self.registered_services[SERVICE_RECORD_TOPIC_CHANGES]
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.mqtt.async_subscribe",
                side_effect=_fake_sub,
            ),
            patch("asyncio.sleep", new_callable=AsyncMock),
        ):
            rec_res = asyncio.run(
                rec_handler(MagicMock(data={"duration": 5, "anonymize": True}))
            )
        self.assertEqual(
            rec_res["records"][0]["payload"], {"0": {"value": "**REDACTED**"}}
        )
        self.assertEqual(
            rec_res["records"][1]["payload"], {"0": {"value": "**REDACTED**"}}
        )


if __name__ == "__main__":
    unittest.main()
