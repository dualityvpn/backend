import os
from typing import Optional
from ..base.base_connection_string import BaseConnectionString
from ..base.proj_path import _get_proj_root # noqa


class RedisConnectionString(BaseConnectionString):

    """
    'redis': {
        'dbms': 'redis',
        'host': '127.0.0.1',
        'port': 1111,
        'db': 2
    }
    """

    def __init__(
            self,
            dbms: str,
            host: str,
            port: int,
            db: str,
            user: str = None,
            password: str = None,
            *args, **kwargs
    ):
        super().__init__(dbms, host, port, db, user, password)
        self.kwargs = kwargs
        self.tlsCAFile = self.kwargs.get("tlsCAFile")
        self.is_tls = bool(self.tlsCAFile)
        self.use_ssl = kwargs.get('use_ssl', False)

    def absolute_cert_path(self) -> Optional[str]:
        if not self.tlsCAFile:
            return None
        if os.path.isabs(self.tlsCAFile):
            return self.tlsCAFile
        path = os.path.abspath(os.path.join(
            _get_proj_root(), self.tlsCAFile)
        )
        return str(path)
