"""One owned system bus connection, one snapshot worker and one notification slot."""
import asyncio
import os
from contextlib import suppress
from pathlib import Path

from dbus_next import BusType, Message, MessageFlag, MessageType
from dbus_next.aio import MessageBus
from dbus_next.errors import AuthError
from . import contract

BROKER = "org.freedesktop.DBus"
DRIVER = "/org/freedesktop/DBus"
NAME = "org.cecinjector.Mate"
PATH = "/org/cecinjector/Mate"
IFACE = NAME + "1"
ACTION_TIMEOUT = 10
RULES = (
    f"type='signal',sender='{BROKER}',path='{DRIVER}',interface='{BROKER}',member='NameOwnerChanged',arg0='{NAME}'",
    *(f"type='signal',sender='{NAME}',path='{PATH}',interface='{IFACE}',member='{member}'"
      for member in ("StatusChanged", "ConfigurationChanged", "ActionCompleted")),
)


class BusError(Exception):
    pass


async def call(bus, destination, path, interface, member, signature="", body=None):
    reply = await asyncio.wait_for(bus.call(Message(
        destination=destination, path=path, interface=interface, member=member,
        signature=signature, body=body or [], flags=MessageFlag.NO_AUTOSTART)), 3)
    if reply.message_type == MessageType.ERROR:
        raise BusError(reply.error_name)
    if reply.sender != destination:
        raise BusError("Unexpected reply owner")
    return reply


async def close_bus(bus):
    # dbus-next 0.2.3 disconnect() shuts down the socket but leaves its Python
    # file objects open. Finish reader cleanup before releasing the descriptors.
    bus.disconnect()
    try:
        if bus.unique_name:
            await asyncio.wait_for(bus.wait_for_disconnect(), 1)
    except (OSError, EOFError, asyncio.TimeoutError):
        pass
    finally:
        if not bus._disconnected:
            bus._finalize()
        bus._stream.close()
        bus._sock.close()


class Client:
    def __init__(self, emit, factory=None):
        self.emit = emit
        self.factory = factory or (lambda: MessageBus(bus_type=BusType.SYSTEM))
        self.state = {"state": "connecting"}
        self.bus = self.worker = self.publisher = self.fetch = None
        self.changed = asyncio.Event()
        self.refresh = asyncio.Event()
        self.owner = None
        self.stopping = False
        self.sequence = 0
        self.context = None
        self.pending = None
        self.action_state = {"result": "idle"}

    def publish(self, state):
        self.sequence += 1
        self.state = dict(state, sequence=self.sequence, action=self.action_state)
        self.changed.set()

    async def notify(self):
        while not self.stopping:
            await self.changed.wait()
            if self.stopping:
                return
            self.changed.clear()
            with suppress(Exception):
                await asyncio.wait_for(self.emit("mate_status", self.state), 2)

    def signal(self, m):
        if m.message_type != MessageType.SIGNAL:
            return
        if (m.sender, m.path, m.interface, m.member, m.signature) == (
                BROKER, DRIVER, BROKER, "NameOwnerChanged", "sss") and m.body[0] == NAME:
            self.invalidate()
            self.publish({"state": "connecting"})
            if self.fetch:
                self.fetch.cancel()
            self.refresh.set()
        elif (self.pending and m.sender == self.owner and m.path == PATH and m.interface == IFACE
              and m.member == "ActionCompleted" and m.signature == "a{sv}"):
            data = m.body[0]
            try:
                if (contract.field(data, "schema_version", "u") != 1 or
                        contract.field(data, "action", "s") != self.pending["name"]):
                    return
                ident = contract.field(data, "request_id", "x")
                result = contract.field(data, "result", "s")
            except contract.Incompatible:
                return
            pending = self.pending
            if pending["id"] == ident and not pending["done"].done():
                pending["done"].set_result(result)
            elif pending["id"] is None and len(pending["early"]) < 16:
                pending["early"].setdefault(ident, result)
        elif (self.owner and m.sender == self.owner and m.path == PATH and
              m.interface == IFACE and m.member in ("StatusChanged", "ConfigurationChanged")):
            self.refresh.set()

    async def snapshot(self):
        try:
            reply = await call(self.bus, BROKER, DRIVER, BROKER, "GetNameOwner", "s", [NAME])
        except BusError as e:
            if str(e) != BROKER + ".Error.NameHasNoOwner":
                raise
            installed = Path("/opt/cec-injector-mate/current/bin/cec-injector-mate").is_file()
            self.publish({"state": "stopped" if installed else "missing"})
            return
        if reply.signature != "s" or not reply.body[0].startswith(":"):
            raise contract.Incompatible("Invalid service owner.")
        owner = reply.body[0]
        if owner != self.owner:
            self.invalidate()
            self.owner = owner
            self.context = os.urandom(16).hex()
        state = {"state": "ready", "context": self.context}
        for method, key, decode in (("GetVersionInfo", "version", contract.version),
                                    ("GetStatus", "status", contract.status),
                                    ("GetCapabilities", "capabilities", contract.capabilities),
                                    ("GetConfiguration", "configuration", contract.config)):
            try:
                reply = await call(self.bus, owner, PATH, IFACE, method)
            except BusError as e:
                if method == "GetVersionInfo" and str(e) == BROKER + ".Error.UnknownMethod":
                    raise contract.Incompatible("Legacy Mate service has no version handshake.") from e
                if method == "GetVersionInfo" and str(e) == BROKER + ".Error.AccessDenied":
                    raise contract.Incompatible("Cannot negotiate with Mate. Check for a legacy installation or bus policy.") from e
                raise
            if reply.signature != "a{sv}":
                raise contract.Incompatible("Unexpected reply type for " + method)
            state[key] = decode(reply.body[0])
        self.publish(state)

    def invalidate(self):
        self.owner = self.context = None
        if self.pending and not self.pending["done"].done():
            self.pending["done"].set_result("unknown")

    def compatible(self, context):
        return (not self.stopping and self.bus is not None and self.owner and context and self.context == context
                and self.state.get("context") == context and self.state["state"] == "ready")

    async def mutation_ready(self, context):
        if not self.compatible(context):
            return False
        owner = self.owner
        try:
            current = await call(self.bus, BROKER, DRIVER, BROKER, "GetNameOwner", "s", [NAME])
            if current.signature != "s" or current.body != [owner] or not self.compatible(context):
                return False
            version = await call(self.bus, owner, PATH, IFACE, "GetVersionInfo")
            if version.signature != "a{sv}":
                return False
            contract.version(version.body[0])
            return self.compatible(context)
        except (OSError, EOFError, BusError, asyncio.TimeoutError, contract.Incompatible):
            self.refresh.set()
            return False

    async def configuration(self, context):
        if not self.compatible(context):
            return {"result": "unavailable"}
        try:
            reply = await call(self.bus, self.owner, PATH, IFACE, "GetConfiguration")
            if reply.signature != "a{sv}" or not self.compatible(context):
                return {"result": "unavailable"}
            data = contract.config(reply.body[0])
            if data["remote_profile"] != "steamos-parity":
                return {"result": "incompatible"}
            return {"result": "success", "configuration": data}
        except (OSError, EOFError, BusError, asyncio.TimeoutError, contract.Incompatible):
            return {"result": "unavailable"}

    async def apply(self, context, revision, values):
        try:
            base, data = contract.writable(revision, values)
        except ValueError:
            return {"result": "invalid"}
        if not await self.mutation_ready(context):
            return {"result": "unavailable"}
        try:
            reply = await call(self.bus, self.owner, PATH, IFACE, "SetConfiguration", "ta{sv}", [base, data])
            if not self.compatible(context) or reply.signature != "sts":
                return {"result": "unknown"}
            result, actual, _ = reply.body
            if result == "rejected" and actual != base:
                result = "conflict"
            self.refresh.set()
            latest = await self.configuration(context)
            return {"result": result, "configuration": latest.get("configuration")}
        except BusError as error:
            return {"result": "permission_denied" if str(error) == BROKER + ".Error.AccessDenied" else "unknown"}
        except (OSError, EOFError, asyncio.TimeoutError):
            return {"result": "unknown"}

    async def action(self, context, name):
        if name not in ("power_on_tv", "standby_tv", "make_active_source"):
            return {"result": "invalid"}
        if not await self.mutation_ready(context) or not self.state["status"]["connected"]:
            return {"result": "unavailable"}
        if self.pending:
            return {"result": "busy"}
        pending = self.pending = {"name": name, "id": None, "early": {},
                                  "done": asyncio.get_running_loop().create_future()}
        self.action_state = {"name": name, "result": "pending"}
        self.publish(self.state)
        result = "unknown"
        try:
            reply = await call(self.bus, self.owner, PATH, IFACE, "RequestAction", "s", [name])
            if self.compatible(context) and reply.signature == "x" and reply.body[0] > 0:
                ident = pending["id"] = reply.body[0]
                if ident in pending["early"] and not pending["done"].done():
                    pending["done"].set_result(pending["early"][ident])
                result = await asyncio.wait_for(pending["done"], ACTION_TIMEOUT)
                if result == "timeout":
                    result = "unknown"
        except BusError as error:
            if str(error) == BROKER + ".Error.AccessDenied":
                result = "permission_denied"
            elif str(error) == BROKER + ".Error.Failed":
                result = "rejected"
        except (OSError, EOFError, asyncio.TimeoutError):
            pass
        finally:
            self.pending = None
            self.action_state = {"name": name, "result": result}
            self.publish(self.state)
        return self.action_state

    async def connected(self):
        bus = self.bus = self.factory()
        await asyncio.wait_for(bus.connect(), 4)
        bus.add_message_handler(self.signal)
        for rule in RULES:
            await call(bus, BROKER, DRIVER, BROKER, "AddMatch", "s", [rule])
        self.refresh.set()
        disconnected = asyncio.shield(bus._disconnect_future)
        try:
            while not self.stopping and not disconnected.done():
                wake = asyncio.create_task(self.refresh.wait())
                try:
                    await asyncio.wait((wake, disconnected), return_when=asyncio.FIRST_COMPLETED)
                finally:
                    wake.cancel()
                    await asyncio.gather(wake, return_exceptions=True)
                if self.stopping or disconnected.done():
                    break
                self.refresh.clear()
                self.fetch = asyncio.create_task(self.snapshot())
                try:
                    await asyncio.shield(self.fetch)
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling() or not self.fetch.cancelled():
                        raise
                except contract.Incompatible as e:
                    self.publish({"state": "incompatible", "reason": str(e), "observed_product": e.product})
                finally:
                    self.fetch.cancel()
                    await asyncio.gather(self.fetch, return_exceptions=True)
                    self.fetch = None
        finally:
            disconnected.cancel()
            await asyncio.gather(disconnected, return_exceptions=True)

    async def run(self):
        for delay in (0, 1, 3):
            if self.stopping:
                return
            if delay:
                await asyncio.sleep(delay)
            try:
                await self.connected()
            except (OSError, EOFError, BusError, AuthError, asyncio.TimeoutError, ValueError):
                pass
            finally:
                self.invalidate()
                if self.bus:
                    self.bus.remove_message_handler(self.signal)
                    await close_bus(self.bus)
                    self.bus = None
            if not self.stopping:
                self.publish({"state": "bus_error"})

    def start(self):
        if self.stopping:
            return
        if not self.publisher:
            self.publisher = asyncio.create_task(self.notify())
        if not self.worker or self.worker.done():
            self.worker = asyncio.create_task(self.run())
        else:
            self.refresh.set()

    async def close(self):
        self.stopping = True
        self.refresh.set()
        self.changed.set()
        self.invalidate()
        tasks = [t for t in (self.worker, self.publisher) if t]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.worker = self.publisher = None
