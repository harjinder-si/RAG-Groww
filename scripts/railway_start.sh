#!/usr/bin/env sh
set -eu

# Railway public networking proxies to $PORT (often 8080). Do not hardcode 8000.
PORT="${PORT:-8080}"

# Start the API first so /health responds while Chroma builds (first boot is slow).
uvicorn src.api.app:app --host 0.0.0.0 --port "${PORT}" &
UVICORN_PID=$!

# Rebuild Chroma from committed chunks when the volume/collection is empty.
set +e
python - <<'PY'
from src.common.config import get_settings
from src.common.kb import knowledge_base_status
from src.ingestion.embed_index import main as embed_main

if knowledge_base_status(get_settings()) is not None:
    print("Knowledge base empty — embedding chunks into Chroma…")
    embed_main()
    print("Knowledge base ready.")
else:
    print("Knowledge base already ready.")
PY
EMBED_STATUS=$?
set -e

if [ "${EMBED_STATUS}" -ne 0 ]; then
  echo "Corpus embed failed (exit ${EMBED_STATUS})"
  kill "${UVICORN_PID}" 2>/dev/null || true
  exit "${EMBED_STATUS}"
fi

wait "${UVICORN_PID}"
