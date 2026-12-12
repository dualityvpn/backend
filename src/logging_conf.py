import os

import sentry_sdk.integrations.logging

from settings import Settings


def clear_handlers(logging_dict, sentry_dsn, logstash_settings):
    is_logstash_configured = all([bool(x) for x in logstash_settings.values()])

    availability = {
        'sentry': bool(sentry_dsn),
        'logstash_audit': is_logstash_configured,
        'logstash_requests': is_logstash_configured,
        'logstash': is_logstash_configured,
    }

    handlers = logging_dict.get('handlers', {})

    # handlers clear
    for key in availability:
        if key in handlers and not availability[key]:
            del logging_dict['handlers'][key]

    # root clear
    root_handlers = logging_dict['root'].get('handlers', [])
    for key in availability:
        if key in root_handlers and not availability[key]:
            logging_dict['root']['handlers'].remove(key)

    # loggers clear
    loggers = logging_dict.get('loggers', {})
    for name, sets in loggers.items():
        handlers = sets.get('handlers', [])
        for key in availability:
            if key in handlers and not availability[key]:
                logging_dict['loggers'][name]['handlers'].remove(key)

    return logging_dict


def get_logging_config():
    # The file handlers below need their folder: the images create it, a plain checkout does not.
    os.makedirs(os.path.join(Settings.PROJECT_ROOT, "var/log"), exist_ok=True)
    logging_settings = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "simple": {"format": "%(levelname)-8s %(name)-1s [%(asctime)s] %(message)s"},
            "detailed": {
                "format": "%(levelname)-8s %(name)-1s [%(asctime)s] %(filename)s: %(funcName)s:%(lineno)d | %(message)s"
            },
            "console": {
                "format": ("[%(levelname)s][%(asctime)s] %(name)s %(filename)s:" "%(funcName)s:%(lineno)d | %(message)s") # noqa
            },
            # "logstash_requests": {
            #     "()": "logstash_async.formatter.LogstashFormatter",
            #     "message_type": Settings.LOGSTASH.get("http_requests"),
            #     "fqdn": False,  # Fully qualified domain name. Default value: false.
            #     "extra_prefix": "",  #
            #     "tags": [Settings.SERVICE_NAME, Settings.ENVIRONMENT],
            # },
            # "logstash": {
            #     "()": "logstash_async.formatter.LogstashFormatter",
            #     "message_type": Settings.LOGSTASH.get("http_requests"),
            #     "fqdn": False,  # Fully qualified domain name. Default value: false.
            #     "extra_prefix": "additional_data",
            #     "tags": [Settings.SERVICE_NAME, Settings.ENVIRONMENT],
            # },
        },
        "handlers": {
            "console": {
                "level": "DEBUG" if Settings.DEBUG else "INFO",
                "class": "logging.StreamHandler",
                "formatter": "console",
            },
            "errors_file": {
                "level": "ERROR",
                "class": "logging.handlers.RotatingFileHandler",
                "formatter": "detailed",
                "filename": os.path.join(Settings.PROJECT_ROOT, "var/log/errors.log"),
                "maxBytes": 52428800,
                "backupCount": 1,
            },
            "audit_file": {
                "level": "INFO",
                "class": "logging.handlers.RotatingFileHandler",
                "formatter": "detailed",
                "filename": os.path.join(Settings.PROJECT_ROOT, "var/log/audit.log"),
                "maxBytes": 52428800,
                "backupCount": 1,
            },
            "sentry": {
                "level": "ERROR",
                "class": "sentry_sdk.integrations.logging.EventHandler"
            },
            # "logstash": {
            #     "level": "DEBUG" if Settings.DEBUG else "INFO",
            #     "class": "logstash_async.handler.AsynchronousLogstashHandler",
            #     "transport": "logstash_async.transport.TcpTransport",
            #     "host": Settings.LOGSTASH.get("host"),
            #     "port": Settings.LOGSTASH.get("port"),
            #     "database_path": "",
            #     "formatter": "logstash",
            # },
            # "logstash_audit": {
            #     "level": "DEBUG" if Settings.DEBUG else "INFO",
            #     "class": "logstash_async.handler.AsynchronousLogstashHandler",
            #     "transport": "logstash_async.transport.TcpTransport",
            #     "host": Settings.LOGSTASH.get("host"),
            #     "port": Settings.LOGSTASH.get("port"),
            #     "database_path": "",
            #     "formatter": "logstash_requests",
            # },
            # "logstash_requests": {
            #     "level": "DEBUG" if Settings.DEBUG else "INFO",
            #     "class": "logstash_async.handler.AsynchronousLogstashHandler",
            #     "transport": "logstash_async.transport.TcpTransport",
            #     "host": Settings.LOGSTASH.get("host"),
            #     "port": Settings.LOGSTASH.get("port"),
            #     "database_path": "",
            #     "formatter": "logstash",
            # },

        },
        "root": {
            "level": "DEBUG" if Settings.DEBUG else "WARNING",
            "handlers": ["console", "errors_file", "sentry"]
        },
        "loggers": {
            "": {
                "level": "DEBUG" if Settings.DEBUG else "INFO",
                "handlers": ["console", "errors_file", "sentry"],
                "propagate": False,
            },
            "elasticapm.transport": {
                "level": "DEBUG" if Settings.DEBUG else "INFO",
                "handlers": ["console", "errors_file"],
                "propagate": False,
            },
            "use_case": {
                "handlers": ["console", "sentry"],
                "level": "DEBUG" if Settings.DEBUG else "INFO",
                "propagate": False,
            },
            "vpn_server": {
                "handlers": ["console", "sentry"],
                "level": "DEBUG" if Settings.DEBUG else "INFO",
                "propagate": False,
            },
            "audit": {
                "level": "DEBUG" if Settings.DEBUG else "INFO",
                "handlers": ["console"],
                "propagate": False
            },
            # Noisy loggers - only console handler, no sentry
            "TrafficHeartbeat": {
                "handlers": ["console"],
                "level": "DEBUG" if Settings.DEBUG else "WARNING",
                "propagate": False
            },
            "httpx": {
                "handlers": ["console"],
                "level": "DEBUG" if Settings.DEBUG else "WARNING",
                "propagate": False
            },
            "sdk.utils": {
                "handlers": ["console", "errors_file"],
                "level": "DEBUG" if Settings.DEBUG else "INFO",
                "propagate": False
            },
        },
    }
    return clear_handlers(logging_settings, Settings.SENTRY_DSN, Settings.LOGSTASH)
