#!/usr/bin/env bash
# Entry point of the application image: starts the one process named by APP_ROLE
# (web_app, task_app or heartbeat), which docker/app.Dockerfile sets from a build argument.
set -eu

role="${APP_ROLE:-}"


export PYTHONPATH="src"

if [ "$role" = "web_app" ]; then
    exec uv run --no-sync uvicorn application.web.start:application --host 0.0.0.0 --port 5001 --proxy-headers --no-access-log

elif [ "$role" = "task_app" ]; then
    exec uv run --no-sync arq application.background.bootstrap.WorkerSettings

elif [ "$role" = "heartbeat" ]; then
    exec uv run --no-sync python -m application.heartbeat.start

else
    echo "Could not match the container role \"$role\""
    exit 1
fi
