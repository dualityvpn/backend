import os
from ..base.base_connection_string import BaseConnectionString
from ..base.proj_path import _get_proj_root # noqa
from settings import Settings   # TODO REFACTOR


class MongoConnectionString(BaseConnectionString):

    """
    'default': {
        'dbms': 'mongodb',
        'host': '127.0.0.1',
        'port': 27020,
        'db': 'orders',
        'user': '',
        'password': '',
        'auth_source': 'orders',
    }

    ReplicaSet:

    'default_prod': {
        'dbms': 'mongodb',
        'host': [
            'host1',
            'host2'
        ],
        'port': [
            27017,
            27017
        ],
        'db': 'orders',
        'user': '',
        'password': '',
        'authSource': 'orders',
        'replicaSet': 'orders',
        'readPreference': 'primary'
    }
    """

    def __init__(
            self,
            dbms: str,
            host: str,
            db: str,
            user: str = None,
            password: str = None,
            auth_source: str = "admin",
            port: str = None,   # port is optional with mongodb+src
            *args, **kwargs
    ):
        super().__init__(dbms, host, port, db, user, password)
        self.auth_source = auth_source
        self.kwargs = kwargs

    def __to_string__(self) -> str:
        if self.user:
            user_password = '{}:{}@'.format(self.user, self.password)
        else:
            user_password = ''
        self.port = [self.port] if not isinstance(self.port, list) else self.port
        self.host = [self.host] if not isinstance(self.host, list) else self.host

        if len(self.port) != len(self.host):
            raise Exception("Unable to create mongo connection string, ports and host len must be exactly the same")

        _base = self.dbms
        _srv, _is_srv = "mongodb+srv", False
        if self.kwargs.get("protocol") == _srv:
            _base = _srv
            _is_srv = True

        hosts = []
        for idx, h in enumerate(self.host):
            if _is_srv:
                hosts.append(h)
                continue
            template = '{}:{}'
            hosts.append(template.format(h, self.port[idx]))

        connection_string = '{}://{}{}'.format(
            _base,
            user_password,
            ','.join(hosts)
        )

        if self.kwargs.get('tlsCAFile'):
            self.kwargs['tlsCAFile'] = os.path.abspath(
                os.path.join(Settings.PROJECT_ROOT, self.kwargs.get('tlsCAFile'))
            )

        options = '&'.join(["{}={}".format(key, value) for key, value in self.kwargs.items()])
        result_string = '{}/?{}'.format(connection_string, options)

        return result_string

    __str__ = __to_string__
