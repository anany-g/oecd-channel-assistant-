from __future__ import annotations

import io
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

REQUIRED_COLUMNS = [
    "PROJECT_TITLE", "LONG_DESCRIPTION", "Donor", "Recipient",
    "Macro_region", "WB_Incomegroup", "MODALITY", "sector_description",
    "subsector_description", "Region", "FINANCETYPE_NAME", "OBS_VALUE",
    "TIME_PERIOD", "CHANNEL_NAME",
]


OUTPUT_COLUMNS = ["Standardized_Channel", "Predicted_Channel"]
DETAIL_COLUMNS = [
    "Standardization_Status", "Standardization_Match_Score", "Confidence",
    "Top_Alternatives", "Review_Flag", "Suggested_Action",
]


def model_parts(model_path: Path) -> list[Path]:
    model_path = Path(model_path)
    return sorted(model_path.parent.glob(model_path.name + ".part*"))


def load_bundle(model_path: Path, config_path: Path) -> dict[str, Any]:
    model_path = Path(model_path)
    if model_path.exists():
        model = joblib.load(model_path)
    else:
        # The model may be stored as ordered chunks (channel_model.joblib.part01, ...)
        # so each file stays under GitHub's 25 MB browser-upload limit.
        parts = model_parts(model_path)
        if not parts:
            raise FileNotFoundError(f"No model file or model parts found at {model_path}")
        model = joblib.load(io.BytesIO(b"".join(part.read_bytes() for part in parts)))
    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)
    if not hasattr(model, "predict_proba"):
        raise ValueError("The saved model must expose predict_proba().")
    if "classes" not in config or not config["classes"]:
        raise ValueError("model_config.json must contain the model's ordered class labels in `classes`.")
    model_classes = [str(x) for x in model.classes_]
    configured_classes = [str(x) for x in config["classes"]]
    if model_classes != configured_classes:
        raise ValueError("The class list in model_config.json does not match model.classes_. Regenerate the config from the final saved model.")
    return {"model": model, "config": config}


def validate_dataframe(df: pd.DataFrame, config: dict | None = None) -> list[str]:
    # CHANNEL_NAME is essential to distinguish already-labelled rows from blanks.
    # Other model fields are allowed to be absent and are supplied as missing values.
    required = (config or {}).get("required_columns", ["CHANNEL_NAME"])
    return [c for c in required if c not in df.columns]


def missing_model_columns(df: pd.DataFrame, config: dict) -> list[str]:
    features = config.get("model_features", {})
    expected = [features.get("title_column", "PROJECT_TITLE"),
                features.get("description_column", "LONG_DESCRIPTION")]
    expected += features.get("numeric", ["log_amount", "TIME_PERIOD"])
    expected = ["OBS_VALUE" if c == "log_amount" else c for c in expected]
    expected += features.get("categorical", [
        "Donor", "Recipient", "Macro_region", "WB_Incomegroup", "MODALITY",
        "sector_description", "subsector_description", "Region", "FINANCETYPE_NAME"
    ])
    return sorted(set(c for c in expected if c not in df.columns))


def _is_missing(value: Any) -> bool:
    if pd.isna(value):
        return True
    return str(value).strip() == ""


def _normalize(value: Any) -> str:
    if _is_missing(value):
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold().strip()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _load_aliases(path: Path | None) -> pd.DataFrame:
    if path is None or not path.exists():
        return pd.DataFrame(columns=["reported_value", "canonical_channel"])
    aliases = pd.read_csv(path, dtype=str).fillna("")
    expected = {"reported_value", "canonical_channel"}
    if not expected.issubset(aliases.columns):
        raise ValueError("channel_aliases.csv must have reported_value and canonical_channel columns.")
    aliases["_normalized"] = aliases["reported_value"].map(_normalize)
    return aliases


def standardize_reported_value(value: Any, aliases: pd.DataFrame, fuzzy_threshold: int = 96):
    """Return canonical value, status, match score. No match is guessed below threshold."""
    if _is_missing(value):
        return "", "No reporter value", None
    key = _normalize(value)
    if aliases.empty:
        return "", "Needs review: no approved alias list", None
    exact = aliases[aliases["_normalized"] == key]
    if len(exact) == 1:
        return exact.iloc[0]["canonical_channel"], "Exact approved match", 100
    if len(exact) > 1:
        choices = exact["canonical_channel"].drop_duplicates().tolist()
        if len(choices) == 1:
            return choices[0], "Exact approved match", 100
        return "", "Ambiguous exact match", 100

    try:
        from rapidfuzz import process, fuzz
    except ImportError:
        return "", "No exact match; fuzzy matching unavailable", None
    choices = aliases["_normalized"].drop_duplicates().tolist()
    matches = process.extract(key, choices, scorer=fuzz.ratio, limit=2)
    if not matches or matches[0][1] < fuzzy_threshold:
        return "", "Needs review: weak match", matches[0][1] if matches else None
    if len(matches) > 1 and matches[0][1] - matches[1][1] < 5:
        return "", "Needs review: ambiguous match", matches[0][1]
    matched = aliases[aliases["_normalized"] == matches[0][0]]["canonical_channel"].drop_duplicates().tolist()
    if len(matched) != 1:
        return "", "Needs review: ambiguous alias", matches[0][1]
    return matched[0], "Fuzzy approved match", matches[0][1]


def make_model_frame(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Build precisely the feature columns expected by the saved sklearn pipeline."""
    features = config.get("model_features", {})
    frame = pd.DataFrame(index=df.index)
    text_col = features.get("text", "text")
    title_col = features.get("title_column", "PROJECT_TITLE")
    description_col = features.get("description_column", "LONG_DESCRIPTION")
    title = df[title_col] if title_col in df.columns else pd.Series("", index=df.index)
    description = df[description_col] if description_col in df.columns else pd.Series("", index=df.index)
    frame[text_col] = (
        title.fillna("").astype(str) + " " + description.fillna("").astype(str)
    ).str.strip()

    numeric = features.get("numeric", ["log_amount", "TIME_PERIOD"])
    if "log_amount" in numeric:
        amount = pd.to_numeric(df.get("OBS_VALUE", pd.Series(index=df.index, dtype=float)), errors="coerce")
        frame["log_amount"] = np.log1p(amount.clip(lower=0))
    for col in numeric:
        if col != "log_amount":
            source = df[col] if col in df.columns else pd.Series(np.nan, index=df.index)
            frame[col] = pd.to_numeric(source, errors="coerce")

    categorical = features.get("categorical", [
        "Donor", "Recipient", "Macro_region", "WB_Incomegroup", "MODALITY",
        "sector_description", "subsector_description", "Region", "FINANCETYPE_NAME",
    ])
    for col in categorical:
        source = df[col] if col in df.columns else pd.Series(np.nan, index=df.index)
        frame[col] = source.where(source.notna(), np.nan)
    ordered = [text_col] + numeric + categorical
    return frame[ordered]


def _top_suggestions(probabilities: np.ndarray, classes: list[str], row: int, n: int = 3) -> str:
    order = np.argsort(probabilities[row])[::-1][:n]
    return " | ".join(f"{classes[i]} ({probabilities[row, i]:.0%})" for i in order)


def process_dataframe(
    df: pd.DataFrame,
    model,
    config: dict,
    aliases_path: Path | None,
    confidence_threshold: float,
    fuzzy_threshold: int = 96,
) -> dict[str, Any]:
    missing = validate_dataframe(df, config)
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(missing))

    out = df.copy()
    aliases = _load_aliases(aliases_path)
    reported_col = config.get("reported_name_column", "CHANNEL_REPORTED_NAME")
    std_values, std_status, std_scores = [], [], []
    if reported_col in out.columns:
        for value in out[reported_col].tolist():
            canonical, status, score = standardize_reported_value(value, aliases, fuzzy_threshold)
            std_values.append(canonical)
            std_status.append(status)
            std_scores.append(score)
    else:
        std_values = [""] * len(out)
        std_status = ["Reporter-name column not present"] * len(out)
        std_scores = [None] * len(out)

    out["Standardized_Channel"] = std_values
    out["Standardization_Status"] = std_status
    out["Standardization_Match_Score"] = std_scores
    out["Predicted_Channel"] = ""
    out["Confidence"] = np.nan
    out["Top_Alternatives"] = ""
    out["Review_Flag"] = ""
    out["Suggested_Action"] = ""

    channel_col = config.get("target_column", "CHANNEL_NAME")
    existing_mask = ~out[channel_col].map(_is_missing)
    missing_mask = ~existing_mask

    # A clean approved alias is more direct evidence than an ML prediction.
    standardized_mask = missing_mask & out["Standardized_Channel"].astype(str).str.strip().ne("")
    out.loc[standardized_mask, "Suggested_Action"] = "Use standardized reporter value; verify before acceptance"
    out.loc[standardized_mask, "Review_Flag"] = "Review standardized value"

    predict_mask = missing_mask & ~standardized_mask
    if predict_mask.any():
        model_frame = make_model_frame(out.loc[predict_mask], config)
        probabilities = model.predict_proba(model_frame)
        classes = [str(x) for x in model.classes_]
        max_idx = probabilities.argmax(axis=1)
        confidence = probabilities.max(axis=1)
        row_indices = out.index[predict_mask]
        for pos, idx in enumerate(row_indices):
            guess = classes[max_idx[pos]]
            score = float(confidence[pos])
            out.at[idx, "Confidence"] = score
            out.at[idx, "Top_Alternatives"] = _top_suggestions(probabilities, classes, pos, 3)
            if score >= confidence_threshold:
                out.at[idx, "Predicted_Channel"] = guess
                out.at[idx, "Review_Flag"] = "Suggested — verify"
                out.at[idx, "Suggested_Action"] = "Review and accept or edit suggestion"
            else:
                out.at[idx, "Review_Flag"] = "Needs review"
                out.at[idx, "Suggested_Action"] = "Human classification required"

    out.loc[existing_mask, "Review_Flag"] = "Existing label retained"
    out.loc[existing_mask, "Suggested_Action"] = "No change"

    # Include rows where reporter value was present but no safe standardization was possible.
    reporter_needs_review = out["Standardization_Status"].astype(str).str.startswith("Needs review") | out["Standardization_Status"].astype(str).str.startswith("Ambiguous")
    out.loc[reporter_needs_review & existing_mask, "Review_Flag"] = "Existing label retained; reporter value needs review"

    review_mask = out["Review_Flag"].astype(str).str.contains("Needs review|Review standardized", case=False, regex=True)
    review_queue = out.loc[review_mask].copy()
    log_mask = out["Standardization_Status"].isin(["Exact approved match", "Fuzzy approved match"]) | out["Standardization_Status"].astype(str).str.startswith("Needs review") | out["Standardization_Status"].astype(str).str.startswith("Ambiguous")
    log_cols = [c for c in [reported_col, "Standardized_Channel", "Standardization_Status", "Standardization_Match_Score"] if c in out.columns]
    change_log = out.loc[log_mask, log_cols].copy()

    metrics = {
        "total_rows": int(len(out)),
        "existing_labels": int(existing_mask.sum()),
        "missing_channel_rows": int(missing_mask.sum()),
        "standardized_values": int(standardized_mask.sum()),
        "auto_suggestions": int((out["Predicted_Channel"] != "").sum()),
        "needs_review": int(review_mask.sum()),
        "left_blank": int((missing_mask & ~standardized_mask & (out["Predicted_Channel"] == "")).sum()),
    }
    return {"output_df": out, "review_queue": review_queue, "change_log": change_log, "metrics": metrics}


def write_workbook(original_bytes: bytes, sheet_name: str, result: dict, cutoff: float,
                   target_column: str = "CHANNEL_NAME") -> bytes:
    """Append result columns while retaining the uploaded workbook's sheets and formatting."""
    wb = load_workbook(io.BytesIO(original_bytes))
    if sheet_name not in wb.sheetnames:
        raise ValueError(f"Worksheet {sheet_name!r} was not found in the workbook.")
    ws = wb[sheet_name]
    out = result["output_df"]
    headers = [cell.value for cell in ws[1]]
    # Only these two result columns are added to the worksheet, placed directly
    # to the right of the channel column (or at the end if it cannot be found).
    new_cols = [c for c in OUTPUT_COLUMNS if c not in headers]
    n_headers = len(headers)
    insert_at = (headers.index(target_column) + 2) if target_column in headers else n_headers + 1
    if new_cols and insert_at <= n_headers:
        # insert_cols moves cell values and styles but not column widths, so
        # carry the widths of the shifted columns across by hand.
        widths = {
            idx: ws.column_dimensions[get_column_letter(idx)].width
            for idx in range(insert_at, n_headers + 1)
            if get_column_letter(idx) in ws.column_dimensions
        }
        ws.insert_cols(insert_at, amount=len(new_cols))
        for idx in sorted(widths, reverse=True):
            ws.column_dimensions[get_column_letter(idx + len(new_cols))].width = widths[idx]
    headers = [cell.value for cell in ws[1]][: n_headers + (len(new_cols) if insert_at <= n_headers else 0)]
    positions = {c: insert_at + i for i, c in enumerate(new_cols)}
    for col in OUTPUT_COLUMNS:
        col_idx = positions.get(col) or (headers.index(col) + 1)
        cell = ws.cell(row=1, column=col_idx, value=col)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="24476B")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        for row_num, value in enumerate(out[col].tolist(), start=2):
            if pd.isna(value) or value == "":
                value = None
            elif isinstance(value, np.generic):
                value = value.item()
            ws.cell(row=row_num, column=col_idx, value=value)
        ws.column_dimensions[get_column_letter(col_idx)].width = 25

    # Highlight rows requiring a staff decision, without modifying original values.
    for row_num, flag in enumerate(out["Review_Flag"].astype(str).tolist(), start=2):
        if "Needs review" in flag or "Review standardized" in flag:
            for cell in ws[row_num]:
                if cell.fill.fill_type is None:
                    cell.fill = PatternFill("solid", fgColor="FFF2CC")

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    for name in ["Summary", "Review Queue", "Standardization Log"]:
        if name in wb.sheetnames:
            del wb[name]

    summary = wb.create_sheet("Summary")
    summary.append(["Channel Classification Assistant", ""])
    summary.append(["Confidence cutoff", cutoff])
    summary.append(["Total rows", result["metrics"]["total_rows"]])
    summary.append(["Existing channel labels retained", result["metrics"]["existing_labels"]])
    summary.append(["Rows with missing channel", result["metrics"]["missing_channel_rows"]])
    summary.append(["Standardized reporter values (suggestions)", result["metrics"]["standardized_values"]])
    summary.append(["Model suggestions above cutoff", result["metrics"]["auto_suggestions"]])
    summary.append([])
    summary.append(["Important", "Predictions and standardized values are suggestions, not confirmed official classifications. Review before acceptance."])
    summary.column_dimensions["A"].width = 42
    summary.column_dimensions["B"].width = 100
    summary["A1"].font = Font(bold=True, size=14, color="24476B")
    summary.cell(row=summary.max_row, column=2).alignment = Alignment(wrap_text=True, vertical="top")

    def add_df_sheet(name: str, frame: pd.DataFrame):
        sheet = wb.create_sheet(name)
        sheet.append(list(frame.columns))
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="24476B")
        for row in frame.itertuples(index=False, name=None):
            sheet.append([None if pd.isna(v) else (v.item() if isinstance(v, np.generic) else v) for v in row])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cells in sheet.columns:
            letter = get_column_letter(cells[0].column)
            max_len = min(max((len(str(c.value or "")) for c in cells[:200]), default=12) + 2, 55)
            sheet.column_dimensions[letter].width = max(14, max_len)
        return sheet

    add_df_sheet("Standardization Log", result["change_log"])

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()


def process_workbook(uploaded_bytes: bytes, sheet_name: str, model, config: dict,
                     aliases_path: Path | None, confidence_threshold: float,
                     fuzzy_threshold: int = 96) -> dict[str, Any]:
    df = pd.read_excel(io.BytesIO(uploaded_bytes), sheet_name=sheet_name)
    result = process_dataframe(df, model, config, aliases_path, confidence_threshold, fuzzy_threshold)
    result["workbook_bytes"] = write_workbook(
        uploaded_bytes, sheet_name, result, confidence_threshold,
        config.get("target_column", "CHANNEL_NAME"),
    )
    return result


def worksheet_view(output_df: pd.DataFrame, target_column: str = "CHANNEL_NAME") -> pd.DataFrame:
    """The processed sheet as it appears in the download: original columns with
    the two result columns directly after the channel column."""
    base = [c for c in output_df.columns if c not in OUTPUT_COLUMNS and c not in DETAIL_COLUMNS]
    at = base.index(target_column) + 1 if target_column in base else len(base)
    return output_df[base[:at] + OUTPUT_COLUMNS + base[at:]]


def build_preview(df: pd.DataFrame):
    return df.head(10)
