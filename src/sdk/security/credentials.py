import httpx
from pydantic import BaseModel


class BasicAuthCredentials(BaseModel):
    """A user name and password for HTTP basic auth, as a deployment's settings hold them.

    The code ships none: an unset pair is empty, and ``is_set`` tells the caller so.
    """

    username: str = ""
    password: str = ""

    @property
    def is_set(self) -> bool:
        return bool(self.username.strip()) and bool(self.password.strip())

    def auth(self) -> httpx.BasicAuth:
        return httpx.BasicAuth(self.username, self.password)
