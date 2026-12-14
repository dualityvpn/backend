"""
What the tests of the Adapty profile calls and of the account scripts share: a fake
Adapty behind the real AdaptyClient, and the slice of the Mongo `users` collection
the account loop reads.
"""
import httpx

from adapters.adapty.client import AdaptyClient


class FakeAdapty:
    """Fake transport: records requests, answers from a per-test function."""

    def __init__(self, respond=None):
        self.requests: list[httpx.Request] = []
        self.respond = respond or (lambda request: httpx.Response(200, json={"data": {
            "profile_id": "p", "customer_user_id": request.headers["adapty-customer-user-id"], "access_levels": [],
        }}))

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.respond(request)

    def client(self) -> AdaptyClient:
        client = AdaptyClient(secret_key="secret_test_key", environment="production")
        client._http_client = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        return client

    @property
    def user_ids(self) -> list[str]:
        return [r.headers["adapty-customer-user-id"] for r in self.requests]


class FakeUsers:
    """The slice of a Mongo collection the account loop reads."""

    def __init__(self, docs):
        self.docs = docs
        self.queries = []

    def find(self, query, projection=None):
        self.queries.append(query)
        after = (query.get("uuid") or {}).get("$gt")
        self._rows = [
            {"uuid": d["uuid"]} for d in self.docs
            if d.get("is_active") is True and (after is None or d["uuid"] > after)
        ]
        return self

    def sort(self, field, direction):
        self._rows.sort(key=lambda d: d[field])
        return self

    def __aiter__(self):
        async def rows():
            for row in self._rows:
                yield row
        return rows()

    def __getattr__(self, name):
        raise AssertionError(f"the account loop must not call users.{name}")
