FROM ghcr.io/home-assistant/base-python:3.15-alpine3.24

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3 \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /app

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY epaper_server ./epaper_server
RUN uv sync --frozen --no-dev --no-editable

# S6 overlay starts CMD with a minimal environment; with-contenv adds the
# container's variables, including SUPERVISOR_TOKEN.
CMD ["/command/with-contenv", "/opt/venv/bin/epaper-server"]
