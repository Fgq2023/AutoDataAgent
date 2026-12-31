"""CSV wire format for artifacts. Also copied into isolated pandas jobs."""
from __future__ import annotations

import csv
import re

import pandas as pd


TABLE_READER_VERSION = "csv-v2/pandas-" + pd.__version__
_PADDED_INTEGER = re.compile(r"[+-]?0[0-9]+")
_INTEGER = re.compile(r"[+-]?[0-9]+")
# pandas 3.1 made round-trip precision the default and deprecated the option.
_PRECISION = ({"float_precision": "round_trip"}
              if tuple(map(int, pd.__version__.split(".")[:2])) < (3, 1) else {})


def read_csv_source(path, text_columns=()):
    """CSV sources have no type tags. Protect padded integers before inference.

    Blank source fields are missing. Other spellings, including NA, are literal.
    For other ambiguous identifiers, callers can explicitly declare text columns.
    """
    text = set(text_columns)
    with open(path, "r", encoding="utf-8-sig", newline="") as stream:
        records = csv.reader(stream)
        columns = next((row for row in records if row), [])
        if not columns or len(set(columns)) != len(columns):
            raise ValueError("CSV requires unique column names")
        if not text <= set(columns):
            raise ValueError(f"unknown text_columns: {sorted(text - set(columns))}")
        integer = set(columns) - text
        missing = set()
        for row in records:
            if not row:
                continue
            if len(row) > len(columns):
                raise ValueError(f"CSV line {records.line_num} has more fields than columns")
            missing.update(columns[len(row):])
            for name, value in zip(columns, row):
                if not value:
                    missing.add(name)
                elif _PADDED_INTEGER.fullmatch(value.strip()):
                    text.add(name)
                elif name in integer and not _INTEGER.fullmatch(value.strip()):
                    integer.discard(name)
    # With missing cells pandas otherwise goes through float64, merging adjacent
    # integer identifiers beyond 2**53 before a tool ever sees them.
    dtypes = {c: "Int64" for c in integer & missing}
    dtypes.update({c: object for c in text})
    return pd.read_csv(path, dtype=dtypes, keep_default_na=False,
                       na_values=[""], low_memory=False, **_PRECISION)


def infer_object_table(df):
    """Infer types only after protecting nullable integers from float coercion."""
    for col, series in df.items():
        if series.isna().any() and pd.api.types.infer_dtype(series, skipna=True) == "integer":
            df[col] = series.astype("Int64")
    return df.infer_objects()


def table_meta(df):
    columns = [{"name": str(c), "dtype": str(t)} for c, t in df.dtypes.items()]
    if len({c["name"] for c in columns}) != len(columns):
        raise ValueError("duplicate table columns")
    strings = []
    nulls = {}
    for key, series in df.items():
        categorical_text = (isinstance(series.dtype, pd.CategoricalDtype)
                            and pd.api.types.infer_dtype(series.cat.categories) in ("string", "empty"))
        if str(series.dtype) in ("object", "str", "string") or categorical_text:
            if series.dtype == object and pd.api.types.infer_dtype(series, skipna=True) in (
                    "mixed", "mixed-integer", "mixed-integer-float"):
                raise ValueError(f"ambiguous mixed types in {key!r}; cast the column explicitly")
            strings.append(str(key))
            nulls[str(key)] = series.isna().to_numpy().nonzero()[0].tolist()
    return {"columns": columns, "n_rows": int(len(df)),
            "string_columns": strings, "null_cells": nulls}


def read_table(path, meta):
    """Restore text literally, using only the recorded mask for SQL NULLs."""
    types = {col["name"]: col["dtype"] for col in meta.get("columns", [])}
    strings = set(meta.get("string_columns", []))
    # Older sandbox outputs recorded strings and masks but omitted the schema.
    names = types or (pd.read_csv(path, nrows=0).columns if strings else [])
    # A CSV does not encode a category vocabulary. Read its labels as strings.
    dtypes = {c: "object" if types.get(c) == "category" else types.get(c, "object")
              for c in strings}
    for name, tag in types.items():
        if tag in ("bool", "boolean", "float32", "float64", "Float32", "Float64") or (
                re.fullmatch(r"(?:u?int|U?Int)(?:8|16|32|64)", tag)):
            dtypes[name] = tag
    na_values = {c: [""] for c in names if c not in strings} if strings else [""]
    df = pd.read_csv(path, dtype=dtypes, keep_default_na=False, na_values=na_values,
                     low_memory=False, **_PRECISION)
    if not strings <= set(df.columns):
        raise ValueError("missing declared string column")
    masks = meta.get("null_cells", {})
    if set(masks) - strings:
        raise ValueError("null mask refers to a non-text column")
    for column, rows in masks.items():
        if not rows:
            continue
        if any(type(i) is not int or not 0 <= i < len(df) for i in rows):
            raise ValueError("null mask row out of bounds")
        if not df.loc[rows, column].eq("").fillna(False).all():
            raise ValueError("null mask would erase a nonempty cell")
        df.loc[rows, column] = None
    return df
