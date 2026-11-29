import os
import decky
from mate_decky.client import Client


class Plugin:
    async def _main(self):
        if os.geteuid() == 0:
            raise RuntimeError("CEC Injector Mate requires an unprivileged Decky worker.")
        self.client = Client(decky.emit)
        self.client.start()

    async def _unload(self):
        if getattr(self, "client", None):
            await self.client.close()

    async def get_snapshot(self):
        return self.client.state if hasattr(self, "client") else {"state": "connecting"}

    async def refresh_status(self):
        if hasattr(self, "client"):
            self.client.start()
        return await self.get_snapshot()

    async def get_version(self):
        return (await self.get_snapshot()).get("version")

    async def get_capabilities(self):
        return (await self.get_snapshot()).get("capabilities")

    async def get_configuration(self):
        return (await self.get_snapshot()).get("configuration")

    async def read_settings(self, context):
        return await self.client.configuration(context)

    async def apply_settings(self, context, revision, values):
        return await self.client.apply(context, revision, values)

    async def request_action(self, context, action):
        return await self.client.action(context, action)

    async def export_diagnostics(self):
        from mate_decky.diagnostics import export
        return export(decky.DECKY_USER_HOME, self.client.state)
