import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from dbus_next import Message, MessageType, Variant
from dbus_next.aio import MessageBus
from mate_decky import contract
from mate_decky.client import BROKER, Client, IFACE, NAME, PATH, close_bus
from mate_decky.diagnostics import export
from test_backend import version


class Controls(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.factory = lambda: MessageBus(bus_address=os.environ["DBUS_SESSION_BUS_ADDRESS"])
        self.server = await self.factory().connect()
        self.rev = 2**53 + 17
        self.values = {k: Variant("b", False) for k in contract.POLICY}
        self.values["remote_profile"] = Variant("s", "steamos-parity")
        self.mode = "success"
        self.actions = []
        self.writes = 0
        self.called = asyncio.Event()
        self.version = version()
        self.server.add_message_handler(self.serve)
        await self.server.request_name(NAME)
        self.client = Client(AsyncMock(), self.factory)
        self.client.start()
        await self.wait_state("ready")
        self.context = self.client.context

    async def wait_state(self, state):
        async def wait():
            while self.client.state["state"] != state:
                await asyncio.sleep(.003)
        await asyncio.wait_for(wait(), 2)

    async def asyncTearDown(self):
        await self.client.close()
        await close_bus(self.server)

    def complete(self, ident, action, result):
        body = {"schema_version": Variant("u", 1), "request_id": Variant("x", ident),
                "action": Variant("s", action), "result": Variant("s", result)}
        self.server.send(Message.new_signal(PATH, IFACE, "ActionCompleted", "a{sv}", [body]))

    def serve(self, m):
        if m.message_type != MessageType.METHOD_CALL or m.interface != IFACE:
            return
        self.assertEqual(m.destination, self.server.unique_name)
        if m.member == "GetVersionInfo":
            data = self.version
        elif m.member == "GetCapabilities":
            data = {k: Variant("b",True) for k in ("configuration","remote_input","remote_wake","tv_power_actions","cec_monitor")}
        elif m.member == "GetConfiguration":
            data = dict(self.values, schema_version=Variant("u",1),revision=Variant("t",self.rev))
        elif m.member == "GetStatus":
            data = dict(service_available=Variant("b",True), schema_version=Variant("u",1),
                        injector_connected=Variant("b",True), session_state=Variant("s","connected"),
                        device_name=Variant("s","fixture"), physical_address_available=Variant("b",False),
                        logical_address_available=Variant("b",False), wake_support_known=Variant("b",False))
        elif m.member in ("SetConfiguration","RequestAction") and self.mode == "denied":
            return Message.new_error(m,BROKER+".Error.AccessDenied","fixture")
        elif m.member == "SetConfiguration":
            base, values = m.body
            if base != self.rev:
                return Message.new_method_return(m,"sts",["rejected",self.rev,"conflict"])
            self.writes += 1
            self.values = values
            self.rev += 1
            return Message.new_method_return(m,"sts",["success",self.rev,"saved"])
        elif m.member == "RequestAction":
            name, = m.body
            self.actions.append(name)
            self.called.set()
            if self.mode == "rejected":
                return Message.new_error(m,BROKER+".Error.Failed","fixture")
            self.complete(999, name, "success")
            if self.mode == "success":
                self.complete(71, name, "success")
                self.complete(71, name, "rejected")
            return Message.new_method_return(m,"x",[71])
        else:
            self.fail(m.member)
        return Message.new_method_return(m,"a{sv}",[data])

    def draft(self):
        return {**{k: True for k in contract.POLICY}, "remote_profile":"steamos-parity"}

    async def test_concurrent_full_configuration(self):
        values = self.draft()
        base = str(self.rev)
        results = await asyncio.gather(*(self.client.apply(self.context, base, values) for _ in range(2)))
        self.assertEqual(sorted(r["result"] for r in results), ["conflict","success"])
        self.assertEqual(self.writes,1)
        self.assertEqual(results[0]["configuration"], dict(values, revision=str(int(base)+1)))

    async def test_invalid_input_never_sent(self):
        good = self.draft()
        for values in ({}, dict(good, unknown=True), dict(good, power_on_boot=1), dict(good, remote_profile="other")):
            self.assertEqual((await self.client.apply(self.context,str(self.rev),values))["result"],"invalid")
        for rev in (self.rev, "-1",str(2**64),"01"):
            self.assertEqual((await self.client.apply(self.context,rev,good))["result"],"invalid")
        self.assertEqual((await self.client.action(self.context,"raw"))["result"],"invalid")
        self.assertEqual(self.writes,0)
        self.assertEqual(self.actions,[])

    async def test_denied(self):
        self.mode = "denied"
        self.assertEqual((await self.client.apply(self.context,str(self.rev),self.draft()))["result"],"permission_denied")
        self.assertEqual((await self.client.action(self.context,"standby_tv"))["result"],"permission_denied")

    async def test_early_and_duplicate(self):
        for name in ("standby_tv","make_active_source","power_on_tv"):
            self.assertEqual((await self.client.action(self.context,name))["result"],"success")
        self.assertEqual(len(self.actions),3)

    async def test_rejected_and_timeout(self):
        self.mode = "rejected"
        self.assertEqual((await self.client.action(self.context,"power_on_tv"))["result"],"rejected")
        self.mode = "silent"
        with patch("mate_decky.client.ACTION_TIMEOUT", .05):
            self.assertEqual((await self.client.action(self.context,"power_on_tv"))["result"],"unknown")
        self.assertEqual(len(self.actions),2)

    async def test_owner_loss(self):
        self.mode = "silent"
        task = asyncio.create_task(self.client.action(self.context,"standby_tv"))
        await asyncio.wait_for(self.called.wait(),1)
        await self.server.release_name(NAME)
        self.assertEqual((await asyncio.wait_for(task,1))["result"],"unknown")
        self.assertEqual((await self.client.apply(self.context,str(self.rev),self.draft()))["result"],"unavailable")
        await self.server.request_name(NAME)
        await self.wait_state("ready")
        self.assertEqual((await self.client.action(self.context,"standby_tv"))["result"],"unavailable")
        self.assertEqual(len(self.actions),1)

    async def test_incompatible(self):
        self.version["configuration_schema"] = Variant("u",2)
        self.client.start()
        await self.wait_state("incompatible")
        self.assertEqual((await self.client.action(self.context,"standby_tv"))["result"],"unavailable")
        self.assertEqual(self.actions,[])

    async def test_unload_with_active_notification(self):
        entered = asyncio.Event()
        async def slow_emit(*args):
            entered.set()
            await asyncio.sleep(30)
        self.client.emit = slow_emit
        self.client.publish(self.client.state)
        await asyncio.wait_for(entered.wait(), 1)
        await asyncio.wait_for(self.client.close(), 1)
        self.client.start()
        self.assertIsNone(self.client.worker)
        self.assertIsNone(self.client.publisher)

    async def test_unload_pending(self):
        self.mode = "silent"
        task = asyncio.create_task(self.client.action(self.context,"make_active_source"))
        await asyncio.wait_for(self.called.wait(),1)
        await self.client.close()
        self.assertEqual((await asyncio.wait_for(task,1))["result"],"unknown")


class Diagnostics(unittest.TestCase):
    def test_fixed_scope(self):
        with tempfile.TemporaryDirectory() as home:
            docs = Path(home,"Documents")
            docs.mkdir()
            self.assertEqual(export(home, {"state":"ready","context":"secret","status":{"device":"PRIVATE","session":"connected"}})["result"],"success")
            path, = docs.iterdir()
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            text = path.read_text()
            self.assertEqual(export(home,{"state":"missing"})["result"],"exists")
            self.assertEqual(path.read_text(),text)
            self.assertNotIn("PRIVATE",text)
            self.assertNotIn("secret",text)
            self.assertEqual(json.loads(text)["status"]["session"],"connected")

    def test_redirected_documents(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as other:
            Path(home,"Documents").symlink_to(other)
            self.assertEqual(export(home,{"state":"missing"})["result"],"unavailable")
            self.assertFalse(list(Path(other).iterdir()))
