#!/usr/bin/env sh
set -eu

# Rebuild Chroma from committed chunks when the volume/collection is empty.
python - <<'PY'
from src.common.config import get_settings
from src.common.kb import knowledge_base_status
from src.ingestion.embed_index import main as embed_main

if knowledge_base_status(get_settings()) is not None:
    print("Knowledge base empty — embedding chunks into Chroma…")
    embed_main()
print("Knowledge base ready.")
PY

exec uvicorn src.api.app:app --host 0.0.0.0 --port "${PORT:-8000}"
