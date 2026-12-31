"""``load_data`` — load a CSV/Excel/JSON source into a dataframe artifact."""

from __future__ import annotations
from agent.tools.builtins._io import output_path

import json
from pathlib import Path
from typing import Any

import pandas as pd

from agent.core.types import RunContext
from agent.tools.base import ArtifactSpec, Tool, register
from agent.tools.table_codec import infer_object_table, read_csv_source


@register
class LoadDataTool(Tool):
    name = "load_data"
    description = (
        "Load a tabular data source (CSV / Excel / JSON file) into the run "
        "as a dataframe artifact that downstream steps can consume."
    )
    required_args = {"source": str}
    optional_args = {"text_columns": list}
    input_contract = {
        "source": "absolute path of the data file to load",
        "name": "logical artifact name for the loaded data (e.g. sales_raw)",
        "text_columns": "CSV only: column names to keep as literal text even when numeric-looking",
    }
    output_contract = {"kind": "dataframe", "columns": "same as the source"}
    artifact_args: list[str] = []
    semantic_rules = [{"name": "row_count_positive"}]

    def run(self, args: dict[str, Any], ctx: RunContext) -> list[ArtifactSpec]:
        source = str(args["source"])
        name = str(args.get("name") or Path(source).stem)
        suffix = Path(source).suffix.lower()

        if suffix != ".csv" and args.get("text_columns"):
            raise ValueError("text_columns applies only to CSV sources")
        if suffix == ".xlsx":
            df = infer_object_table(pd.read_excel(source, dtype=object, keep_default_na=False, na_values=[""]))
        elif suffix == ".json":
            records = json.loads(Path(source).read_text(encoding="utf-8-sig"))
            if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
                raise ValueError("tabular JSON must be an array of row objects")
            df = infer_object_table(pd.DataFrame(records, dtype=object))
        elif suffix == ".csv":
            df = read_csv_source(source, args.get("text_columns", []))
        else:
            raise ValueError(f"unsupported tabular source format: {suffix}")
        rel = f"artifacts/{name}.csv"
        out = output_path(ctx.run_dir, name, ".csv")
        out.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(out, index=False)

        from agent.tools.builtins._io import df_meta

        return [
            ArtifactSpec(
                name=name,
                kind="dataframe",
                path=rel,
                meta=df_meta(df, source=source, loaded_as=suffix.lstrip(".") or "csv"),
            )
        ]
