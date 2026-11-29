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
