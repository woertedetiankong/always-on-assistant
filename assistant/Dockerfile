# The assistant in one image. It polls Telegram, so it needs no open port and no public address.
#
#   docker build -t always-on-assistant .
#   docker build -t always-on-assistant --build-arg EXTRAS="--extra openai" .   # for a model from another vendor
#
# No secret is copied in: .dockerignore lets only bot.py, pyproject.toml and uv.lock through.
# Settings arrive when the container starts (see compose.yaml).
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.2 /uv /bin/uv

WORKDIR /app
ARG EXTRAS=""
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache $EXTRAS

COPY bot.py ./

# Not root: a bug in the bot, or in a library, cannot change the image's own files.
# /data is the one folder it may write: the conversations (episode 3b). Mount a volume there to keep them.
RUN useradd --uid 10001 --no-create-home assistant && mkdir /data && chown assistant /data
USER assistant

ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYDANTIC_AI_NO_BANNER=1 \
    ASSISTANT_DB=/data/assistant.db
CMD ["python", "bot.py"]
