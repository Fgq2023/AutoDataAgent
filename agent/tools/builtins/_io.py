"""Shared I/O helpers for builtin tools (subtopic C, internal)."""

from __future__ import annotations

from pathlib import Path
import re
from typing import TYPE_CHECKING, Any

import pandas as pd

from agent.tools.base import ArtifactSpec
from agent.tools.table_codec import TABLE_READER_VERSION, read_table, table_meta

if TYPE_CHECKING:  # pragma: no cover
    from agent.core.types import Artifact


def artifact_path(run_dir: str | Path, art: "Artifact") -> Path:
    """Absolute filesystem path of an artifact."""
    root = Path(run_dir).resolve()
    path = (root / art.path).resolve()
    path.relative_to(root)
    return path


def read_df(run_dir: str | Path, art: "Artifact") -> pd.DataFrame:
    return read_table(artifact_path(run_dir, art), art.meta)


def output_path(run_dir, name, suffix):
    if not isinstance(name, str) or (not re.fullmatch(r"[\w .-]+", name) or name in (".", "..")):
        raise ValueError("artifact name must be a safe single filename component")
    root = Path(run_dir).resolve()
    path = (root / "artifacts" / (name + suffix)).resolve()
    path.relative_to(root)
    return path


def df_meta(df: pd.DataFrame, **extra: Any) -> dict[str, Any]:
    meta = table_meta(df)
    meta.update(extra)
    return meta


def write_df_artifact(run_dir: str | Path, name: str, df: pd.DataFrame,
                      **extra: Any) -> ArtifactSpec:
    """Write a DataFrame as the run artifact ``artifacts/<name>.csv``."""
    rel = f"artifacts/{name}.csv"
    path = output_path(run_dir, name, ".csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    return ArtifactSpec(name=name, kind="dataframe", path=rel, meta=df_meta(df, **extra))
