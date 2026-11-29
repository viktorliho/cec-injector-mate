import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from dbus_next import MessageType, Variant
from mate_decky import contract
from mate_decky.client import BROKER, NAME, BusError, Client, close_bus


def version():
    sha = "a" * 40
    return {k: Variant(sig, val) for k, sig, val in (
        ("product_version", "s", "0.1.0"), ("source_sha", "s", sha),
        ("build_identity", "s", "stable:0.1.0:" + sha), ("api_major", "u", 1),
        ("api_minor", "u", 1), ("configuration_schema", "u", 1),
        ("features", "as", sorted(contract.FEATURES)))}


class Contract(unittest.TestCase):
    def test_version(self):
        self.assertEqual(contract.version(version())["api"], "1.1")

    def test_incompatible(self):
        for key, wrong in (("api_major", Variant("u", 2)), ("api_minor", Variant("u", 0)),
                           ("configuration_schema", Variant("u", 0)), ("features", Variant("as", [])),
                           ("api_major", Variant("s", "1")), ("build_identity", Variant("s", ""))):
            with self.subTest(key=key), self.assertRaises(contract.Incompatible):
                contract.version(dict(version(), **{key: wrong}))
        with self.assertRaises(contract.Incompatible):
            contract.version({})

    def test_wake(self):
        for connected, known, supported, state_known, armed, expected in (
                (False, True, True, True, True, "Unknown"), (True, False, False, False, False, "Unknown"),
                (True, True, False, False, False, "Unsupported"), (True, True, True, False, False, "Unknown"),
                (True, True, True, True, False, "Not armed"), (True, True, True, True, True, "Armed")):
            data = {k: Variant("b", v) for k, v in zip(
                ("injector_connected", "wake_support_known", "wake_supported", "wake_state_known", "wake_armed"),
                (connected, known, supported, state_known, armed))}
            data.update(service_available=Variant("b", True), schema_version=Variant("u", 1), device_name=Variant("s", ""),
                        session_state=Variant("s", "connected" if connected else "disconnected"),
                        physical_address_available=Variant("b", False), logical_address_available=Variant("b", False))
            self.assertEqual(contract.status(data)["wake"], expected)
            self.assertIsNone(contract.status(data)["physical"])

    def test_rpc_surface(self):
        source = (Path(__file__).resolve().parents[1] / "main.py").read_text()
        methods = next(n for n in ast.parse(source).body if isinstance(n, ast.ClassDef)).body
        self.assertEqual({n.name for n in methods}, {"_main", "_unload", "get_snapshot", "refresh_status",
                                                     "get_version", "get_capabilities", "get_configuration", "read_settings",
                                                     "apply_settings", "request_action", "export_diagnostics"})


class Lifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_missing_and_stopped(self):
        client = Client(AsyncMock())
        for installed in (False, True):
            with patch("mate_decky.client.call", side_effect=BusError(BROKER+".Error.NameHasNoOwner")), \
                 patch.object(Path, "is_file", return_value=installed):
                await client.snapshot()
                self.assertEqual(client.state["state"], "stopped" if installed else "missing")

    async def test_legacy(self):
        client = Client(AsyncMock())
        for error in ("UnknownMethod", "AccessDenied"):
            with patch("mate_decky.client.call", side_effect=[
                    SimpleNamespace(signature="s", body=[":1.23"]), BusError(BROKER+".Error."+error)]):
                with self.assertRaises(contract.Incompatible):
                    await client.snapshot()

    async def test_owner_replacement(self):
        client = Client(AsyncMock())
        client.owner = ":1.4"
        client.fetch = asyncio.create_task(asyncio.sleep(20))
        client.signal(SimpleNamespace(message_type=MessageType.SIGNAL, sender=BROKER,
                                      path="/org/freedesktop/DBus", interface=BROKER,
                                      member="NameOwnerChanged", signature="sss", body=[NAME, ":1.4", ":1.5"]))
        await asyncio.gather(client.fetch, return_exceptions=True)
        self.assertTrue(client.fetch.cancelled())
        self.assertIsNone(client.owner)
        self.assertEqual(client.state["state"], "connecting")
        self.assertTrue(client.refresh.is_set())

    async def test_retry_limit(self):
        client = Client(AsyncMock())
        with patch.object(client, "connected", new_callable=AsyncMock, side_effect=OSError) as connect, \
             patch("mate_decky.client.asyncio.sleep", new_callable=AsyncMock):
            await client.run()
        self.assertEqual(connect.await_count, 3)
        self.assertEqual(client.state["state"], "bus_error")


class PrivateBus(unittest.IsolatedAsyncioTestCase):
    async def test_reload_and_new_owner(self):
        import os
        from dbus_next.aio import MessageBus
        address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
        factory = lambda: MessageBus(bus_address=address)
        client = Client(AsyncMock(), factory)
        async def wait(state):
            async def until():
                while client.state["state"] != state:
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(until(), 3)
        with patch.object(Path, "is_file", return_value=False):
            client.start()
            await wait("missing")
            server = await factory().connect()
            try:
                await server.request_name(NAME)
                await wait("incompatible")
                await server.release_name(NAME)
                await wait("missing")
                await server.request_name(NAME)
                await wait("incompatible")
                bus = client.bus
                await client.close()
                self.assertNotIn(client.signal, bus._user_message_handlers)
                self.assertIsNone(client.bus)
                self.assertEqual(bus._sock.fileno(), -1)
                self.assertIsNone(client.worker)
            finally:
                await client.close()
                await close_bus(server)

    async def test_compatible_service(self):
        import os
        from dbus_next import Message
        from dbus_next.aio import MessageBus
        from mate_decky.client import IFACE, PATH
        address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
        server = await MessageBus(bus_address=address).connect()
        reads = []
        values = {"service_available": Variant("b", True), "schema_version": Variant("u", 1), "injector_connected": Variant("b", False),
                  "session_state": Variant("s", "disconnected"), "device_name": Variant("s", ""),
                  "physical_address_available": Variant("b", False), "logical_address_available": Variant("b", False)}
        configuration = {k: Variant("b", True) for k in contract.POLICY}
        configuration.update(schema_version=Variant("u", 1), revision=Variant("t", 42),
                             remote_profile=Variant("s", "steamos-parity"))
        caps = {k: Variant("b", True) for k in ("configuration", "remote_input", "remote_wake", "tv_power_actions", "cec_monitor")}
        maps = {"GetVersionInfo": version(), "GetStatus": values, "GetCapabilities": caps,
                "GetConfiguration": configuration}

        def serve(message):
            if message.message_type == MessageType.METHOD_CALL and message.interface == IFACE:
                reads.append(message.member)
                self.assertEqual(message.destination, server.unique_name)
                return Message.new_method_return(message, "a{sv}", [maps[message.member]])
        server.add_message_handler(serve)
        await server.request_name(NAME)
        client = Client(AsyncMock(), lambda: MessageBus(bus_address=address))
        try:
            client.start()
            async def loaded(count):
                while client.state.get("state") != "ready" or client.sequence < count:
                    await asyncio.sleep(0.005)
            await asyncio.wait_for(loaded(1), 3)
            self.assertEqual(client.state["configuration"]["revision"], "42")
            self.assertEqual(reads, list(maps))
            values["device_name"] = Variant("s", "Second observation")
            await server.send(Message.new_signal(PATH, IFACE, "StatusChanged", "a{sv}", [values]))
            await asyncio.wait_for(loaded(2), 3)
            self.assertEqual(client.state["status"]["device"], "Second observation")
        finally:
            await client.close()
            await close_bus(server)
