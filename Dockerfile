# Railway / production API image — facts-only RAG over committed Groww corpus.
FROM python:3.12-slim

WORKDIR /app

# Do not bake PORT into the image — Railway sets $PORT (often 8080) to match public networking.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-runtime.txt .
RUN pip install -r requirements-runtime.txt

COPY config.yaml .
COPY prompts/ prompts/
COPY src/ src/
COPY data/structured/ data/structured/
COPY data/processed/ data/processed/
COPY data/vectorstore/.gitkeep data/vectorstore/.gitkeep
COPY scripts/railway_start.sh scripts/railway_start.sh

RUN chmod +x scripts/railway_start.sh \
    && mkdir -p data/raw data/vectorstore

EXPOSE 8080
CMD ["./scripts/railway_start.sh"]
