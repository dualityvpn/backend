FROM python:3.11

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

COPY pyproject.toml uv.lock ./

# git for the duality-config dependency (uv resolves it from its public repository at sync time)
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
# docker/entrypoint.sh starts the app with `uv run --no-sync`: nothing is resolved or downloaded
# when a container starts.
RUN uv sync --frozen --no-dev --no-install-project

# The private payment providers, when the deploy has put them in providers/package (scripts/fetch.sh): installed
# into the same environment, with no dependencies of their own (they run on the service's). Without them every
# payment method of the catalogue is shown as unavailable (docs/PAYMENT_METHODS.md).
COPY providers /providers
RUN if [ -f /providers/package/pyproject.toml ]; then uv pip install --no-deps /providers/package; fi \
    && rm -rf /providers

ADD src /code/src
ADD docker/entrypoint.sh /code/entrypoint.sh
# config/ holds the product catalogue (config/catalog/) only when the deploy has put it there;
# the service reads it when DUALITY_CONFIG_CATALOG=/code/config/catalog (docker-compose.yml).
COPY config /code/config

RUN chmod -R 0777 /code/

RUN mkdir -p /code/var/log
RUN chmod -R 0755 /code/var/log

# VAULT_URL and VAULT_TOKEN are given to the container when it starts (docker-compose.yml), never
# at build time: a build argument stays readable in the image's layers.

ARG ENVIRONMENT=environment
ENV ENVIRONMENT=${ENVIRONMENT}

ENV PYTHONPATH="src"
# One image definition for the three processes: the service names its role at build time
# (docker-compose.yml), and docker/entrypoint.sh starts that process.
ARG APP_ROLE=web_app
ENV APP_ROLE=${APP_ROLE}

USER root
WORKDIR /code/
EXPOSE 5001
ENTRYPOINT ["/code/entrypoint.sh"]
