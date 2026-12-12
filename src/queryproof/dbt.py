"""Read a compiled SQL model from a bounded dbt manifest artifact."""

import hashlib
import json
from pathlib import Path

from .witness import _unique_members

_MANIFEST_V12 = "https://schemas.getdbt.com/dbt/manifest/v12.json"
_MANIFEST_MAX_BYTES = 32 * 1024 * 1024


def _read_compiled_model(path: Path, model_id: str) -> tuple[str, str]:
    parts = model_id.split(".", 2)
    if len(parts) != 3 or parts[0] != "model" or not all(parts):
        raise ValueError("use a full dbt model unique ID such as model.project.orders")

    with path.open("rb") as stream:
        data = stream.read(_MANIFEST_MAX_BYTES + 1)
    if len(data) > _MANIFEST_MAX_BYTES:
        raise ValueError("dbt manifest exceeds the 32 MiB input limit")
    try:
        manifest = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_members)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("malformed UTF-8 dbt manifest JSON") from error
    if not isinstance(manifest, dict):
        raise ValueError("expected a dbt manifest object")
    metadata = manifest.get("metadata")
    if not isinstance(metadata, dict) or metadata.get("dbt_schema_version") != _MANIFEST_V12:
        raise ValueError("expected a dbt manifest with schema version v12")
    nodes = manifest.get("nodes")
    if not isinstance(nodes, dict):
        raise ValueError("dbt manifest is missing its nodes object")
    node = nodes.get(model_id)
    if not isinstance(node, dict):
        raise ValueError(f"model {model_id!r} is absent from dbt manifest nodes")
    if node.get("resource_type") != "model" or node.get("unique_id") != model_id:
        raise ValueError(f"dbt node {model_id!r} has inconsistent model identity")
    if node.get("language", "sql") != "sql":
        raise ValueError(f"dbt model {model_id!r} must use SQL")
    code = node.get("compiled_code")
    if node.get("compiled") is not True or not isinstance(code, str) or not code.strip():
        raise ValueError(f"dbt model {model_id!r} has no compiled SQL; run dbt compile --select")
    return code, hashlib.sha256(data).hexdigest()
