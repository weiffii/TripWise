FROM ghcr.io/project-osrm/osrm-backend:v5.27.1 AS osrm
FROM node:22-bookworm-slim AS node
FROM python:3.13-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
    libboost-program-options1.74.0 libboost-filesystem1.74.0 \
    libboost-iostreams1.74.0 libboost-thread1.74.0 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=osrm /usr/local/bin/osrm-routed /usr/local/bin/
COPY --from=node /usr/local/bin/node /usr/local/bin/

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend backend
COPY ai_ds ai_ds
COPY config config
COPY data data
COPY frontend frontend
COPY deploy/vercel/gateway.py deploy/vercel/serve.sh deploy/vercel/

ENV TRIPWISE_DB_PATH=/state/tripwise.sqlite3
EXPOSE 8765
CMD ["bash", "deploy/vercel/serve.sh"]
