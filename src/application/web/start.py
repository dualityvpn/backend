import asyncio

import uvicorn
from settings import Settings
from application.web import prepare

application = prepare.get_application()


def run():
    config = uvicorn.Config(
        app=application,
        host=Settings.HOST,
        port=Settings.PORT,
        access_log=False,  # Using custom middleware for real IP logging
    )
    server = uvicorn.Server(config)
    server.run()


if __name__ == "__main__":
    run()
