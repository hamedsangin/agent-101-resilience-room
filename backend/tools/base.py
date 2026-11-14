from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import httpx
from pydantic import BaseModel

from backend.config import ROOT_DIR

logger = logging.getLogger(__name__)

BOLZANO_LAT = 46.4983
BOLZANO_LON = 11.3548

SNAPSHOT_DIR = ROOT_DIR / "data" / "snapshot"
SAMPLES_DIR = ROOT_DIR / "data" / "samples"


class ToolResult(BaseModel):
    sub_department_id: str
    source: str
    summary: str
    value: dict[str, Any]
    fetched_at: str
    is_snapshot: bool = False


def is_snapshot_mode() -> bool:
    """Check if snapshot / offline mode is forced via environment."""
    return os.getenv("SNAPSHOT", "0").lower() in ("1", "true", "yes") or os.getenv(
        "OFFLINE_MODE", "0"
    ).lower() in ("1", "true", "yes")


def save_snapshot(filename: str, data: Any) -> None:
    """Persist fetched data as a snapshot file for offline fallback."""
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    target = SNAPSHOT_DIR / filename
    try:
        with open(target, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.warning(f"Failed to save snapshot {filename}: {e}")


def load_snapshot(filename: str) -> Any | None:
    """Load cached snapshot data from data/snapshot or data/samples."""
    for directory in (SNAPSHOT_DIR, SAMPLES_DIR):
        target = directory / filename
        if target.exists():
            try:
                with open(target, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"Error loading snapshot {target}: {e}")
    return None


def fetch_with_fallback(
    url: str,
    snapshot_filename: str,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> tuple[dict[str, Any], bool]:
    """
    Fetch JSON from an external URL with automatic snapshot fallback.
    Returns (data, is_snapshot).
    """
    if is_snapshot_mode():
        cached = load_snapshot(snapshot_filename)
        if cached is not None:
            return cached, True

    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(url, params=params, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            # Save successful live reading to snapshot directory
            save_snapshot(snapshot_filename, data)
            return data, False
    except Exception as exc:
        logger.warning(f"Live request to {url} failed: {exc}. Attempting snapshot fallback.")
        cached = load_snapshot(snapshot_filename)
        if cached is not None:
            return cached, True
        raise RuntimeError(f"Live fetch failed ({exc}) and no snapshot found for {snapshot_filename}") from exc


def write_evidence(
    conn,
    question_id: str,
    evidence_id: str,
    result: ToolResult,
) -> None:
    """Write a ToolResult into the SQLite evidence table."""
    conn.execute(
        """
        INSERT OR REPLACE INTO evidence (
            question_id, id, sub_department_id, source, fetched_at,
            value, summary, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            question_id,
            evidence_id,
            result.sub_department_id,
            result.source,
            result.fetched_at,
            json.dumps(result.value, ensure_ascii=False),
            result.summary,
            "pending",
        ),
    )
    conn.commit()
