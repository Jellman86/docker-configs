# The page and its small server use the Python standard library only, so there is
# nothing to install. Rolling base tag: the container holds no data.
FROM python:3.14-alpine

LABEL org.opencontainers.image.title="Roblox games dashboard" \
      org.opencontainers.image.source="https://github.com/Jellman86/docker-configs"

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY server.py games.json ./
COPY static ./static

USER 1000:1000
EXPOSE 8080
CMD ["python", "server.py"]
