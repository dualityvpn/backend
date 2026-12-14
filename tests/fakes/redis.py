"""Redis in memory: the commands the code under test uses."""


class FakePipeline:
    """A MULTI/EXEC pipeline of FakeRedis: the queued commands run together on execute()."""

    def __init__(self, redis: "FakeRedis"):
        self.redis = redis
        self.commands: list = []

    def get(self, key):
        self.commands.append((self.redis.get, key))
        return self

    def delete(self, key):
        self.commands.append((self.redis.delete, key))
        return self

    async def execute(self) -> list:
        return [await command(key) for command, key in self.commands]


class FakeRedis:
    """The few Redis commands the webhook's bookkeeping uses."""

    def __init__(self):
        self.data: dict = {}
        self.broken = False

    def _check(self):
        if self.broken:
            raise ConnectionError("redis down")

    async def set(self, key, value, nx=False, ex=None):
        self._check()
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    async def eval(self, script, numkeys, *args):
        """The one script the code runs on this stand-in: delete a key if it holds a token."""
        self._check()
        key, token = args[0], args[1]
        if self.data.get(key) == token:
            del self.data[key]
            return 1
        return 0

    async def get(self, key):
        self._check()
        return self.data.get(key)

    def pipeline(self, transaction=True):
        return FakePipeline(self)

    async def delete(self, *keys):
        self._check()
        for key in keys:
            self.data.pop(key, None)

    async def incr(self, key):
        self._check()
        self.data[key] = int(self.data.get(key, 0)) + 1
        return self.data[key]

    async def expire(self, key, seconds):
        self._check()


class ExpiringRedis(FakeRedis):
    """Stores bytes as Redis does and records the expiry of each key; expire_all() is that time having passed."""

    def __init__(self):
        super().__init__()
        self.expiries: dict = {}

    async def set(self, key, value, nx=False, ex=None):
        self.expiries[key] = ex
        return await super().set(key, str(value).encode("utf-8"), nx=nx, ex=ex)

    def expire_all(self):
        self.data.clear()
