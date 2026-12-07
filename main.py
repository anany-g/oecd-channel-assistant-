from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd
import streamlit as st

from src.processor import (
    load_bundle,
    validate_dataframe,
    process_workbook,
    build_preview,
    missing_model_columns,
    model_parts,
    DETAIL_COLUMNS,
    REQUIRED_COLUMNS,
)

BASE_DIR = Path(__file__).parent
CONFIG_PATH = BASE_DIR / "artifacts" / "model_config.json"
MODEL_PATH = BASE_DIR / "artifacts" / "channel_model.joblib"
ALIASES_PATH = BASE_DIR / "artifacts" / "channel_aliases.csv"

st.set_page_config(page_title="OECD Channel Classification Assistant", page_icon="🧭", layout="wide")

st.markdown("""
<style>
    .block-container {max-width: 1200px; padding-top: 2rem;}
    .hero {padding: 1.35rem 1.5rem; border: 1px solid rgba(128,128,128,.25); border-radius: 14px; margin-bottom: 1rem;}
    .muted {color: #687386; font-size: .92rem;}
    div[data-testid="stMetric"] {background: rgba(128,128,128,.07); padding: 12px; border-radius: 10px;}
</style>
""", unsafe_allow_html=True)

st.title("OECD Channel Classification Assistant")
st.caption("A staff-facing tool to standardize reported channel names and review suggested classifications for missing values.")

with st.expander("What this tool does", expanded=False):
    st.markdown("""
    - Preserves the workbook's original data and existing channel labels.
    - Standardizes reporter-entered channel names only against an OECD-approved alias list.
    - Suggests a channel for rows with a missing `CHANNEL_NAME` using the approved model.
    - Uses a confidence cutoff to separate suggestions from items needing human review.
    - Adds a summary, review queue, and standardization change log to the downloaded workbook.

    **Important:** model confidence is a ranking score unless it has been calibrated and validated. A suggestion is not an official classification until reviewed/accepted under OECD procedures.
    """)

GUIDE_PATH = BASE_DIR / "USER_GUIDE.md"
if GUIDE_PATH.exists():
    with st.expander("User guide", expanded=False):
        st.markdown(GUIDE_PATH.read_text(encoding="utf-8"))

@st.cache_resource(show_spinner="Loading model bundle…")
def get_model(model_signature: tuple, config_mtime_ns: int):
    # File metadata is part of the cache key so replacing the model/config
    # causes Streamlit to load the new bundle on the next rerun.
    return load_bundle(MODEL_PATH, CONFIG_PATH)

bundle = None
MODEL_FILES = [MODEL_PATH] if MODEL_PATH.exists() else model_parts(MODEL_PATH)
model_ready = bool(MODEL_FILES) and CONFIG_PATH.exists()
if model_ready:
    try:
        bundle = get_model(
            tuple((f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in MODEL_FILES),
            CONFIG_PATH.stat().st_mtime_ns,
        )
        if bundle["config"].get("model_status") == "PLACEHOLDER_NOT_FINAL":
            st.warning(
                "PLACEHOLDER MODEL: This is the current notebook model for interface testing only. "
                "Predictions and confidence scores are not approved for operational OECD use."
            )
    except Exception as exc:
        model_ready = False
        st.error(f"The model bundle could not be loaded: {exc}")
else:
    st.warning("The application shell is ready, but the trained model bundle has not been installed. Add `channel_model.joblib` and `model_config.json` to `artifacts/` before using prediction.")

st.markdown("<div class='hero'><strong>Step 1 · Upload your workbook</strong><div class='muted'>Upload an .xlsx file. Your file is processed in this session and is not retained by this app after the session ends.</div></div>", unsafe_allow_html=True)
upload = st.file_uploader("Choose an OECD Excel workbook", type=["xlsx"], help="The workbook should contain the model input fields and CHANNEL_NAME. Column order does not matter.")

if upload is not None:
    try:
        xl = pd.ExcelFile(upload)
        sheet_name = st.selectbox("Select the worksheet containing transaction records", xl.sheet_names)
        df = pd.read_excel(upload, sheet_name=sheet_name)
        st.write(f"**{len(df):,} rows** · **{len(df.columns):,} columns** · Worksheet: **{sheet_name}**")
        missing = validate_dataframe(df, bundle["config"] if bundle else None)
        if missing:
            st.error("This worksheet is missing required columns: " + ", ".join(missing))
            st.info("No data has been changed. Check the selected worksheet or ask the project administrator to update the model input mapping.")
        else:
            optional_missing = missing_model_columns(df, bundle["config"]) if bundle else []
            st.success("The target column is present. The workbook is ready for processing.")
            if optional_missing:
                st.warning("Some model input columns are missing and will be treated as blank: " + ", ".join(optional_missing))
            with st.expander("Preview uploaded data", expanded=False):
                st.dataframe(df.head(8), use_container_width=True)

            st.markdown("<div class='hero'><strong>Step 2 · Choose review settings</strong><div class='muted'>The cutoff controls which model suggestions are filled automatically. Lower cutoffs increase coverage but may reduce precision.</div></div>", unsafe_allow_html=True)
            default_cutoff = float(bundle["config"].get("default_threshold", 0.80)) if bundle else 0.80
            cutoff = st.slider("Minimum confidence for an automatic suggestion", min_value=0.30, max_value=0.99, value=min(max(default_cutoff, 0.30), 0.99), step=0.01, format="%.2f", disabled=not model_ready)
            st.caption(f"Current cutoff: {cutoff:.0%}. Do not treat this as an approved operating threshold until it has been selected using validation data and signed off by the project owner.")
            fuzzy_cutoff = st.slider("Minimum match score for standardizing a reporter-entered name", 80, 100, 96, 1, disabled=not ALIASES_PATH.exists())
            st.caption("Fuzzy matching is only applied against the OECD-approved alias file. Ambiguous or weak matches are sent to review.")

            st.markdown("<div class='hero'><strong>Step 3 · Process and review</strong><div class='muted'>The app never replaces a non-empty CHANNEL_NAME value.</div></div>", unsafe_allow_html=True)
            # Tie displayed results to this exact upload, worksheet, and settings.
            # This prevents an old workbook's results from appearing after inputs change.
            result_key = hashlib.sha256(
                upload.getvalue()
                + sheet_name.encode("utf-8")
                + f"{cutoff:.4f}:{fuzzy_cutoff}".encode("utf-8")
            ).hexdigest()
            run = st.button("Process workbook", type="primary", disabled=not model_ready, use_container_width=True)
            if run:
                with st.spinner("Standardizing values and generating channel suggestions…"):
                    try:
                        result = process_workbook(
                            uploaded_bytes=upload.getvalue(),
                            sheet_name=sheet_name,
                            model=bundle["model"],
                            config=bundle["config"],
                            aliases_path=ALIASES_PATH,
                            confidence_threshold=cutoff,
                            fuzzy_threshold=fuzzy_cutoff,
                        )
                        st.session_state["processed_result"] = result
                        st.session_state["processed_key"] = result_key
                        st.session_state["processed_name"] = upload.name.rsplit(".", 1)[0] + "_classified.xlsx"
                    except Exception as exc:
                        st.error(f"Could not process this workbook: {exc}")

            result = (
                st.session_state.get("processed_result")
                if st.session_state.get("processed_key") == result_key
                else None
            )
            if result is not None:
                st.markdown("<div class='hero'><strong>Step 4 · Review results</strong><div class='muted'>Review these results before using the workbook in an official reporting workflow.</div></div>", unsafe_allow_html=True)
                m = result["metrics"]
                cols = st.columns(4)
                cols[0].metric("Total rows", f"{m['total_rows']:,}")
                cols[1].metric("Existing labels kept", f"{m['existing_labels']:,}")
                cols[2].metric("Auto-suggestions", f"{m['auto_suggestions']:,}")
                cols[3].metric("Needs review", f"{m['needs_review']:,}")
                st.caption(f"Cutoff used: {cutoff:.0%} · Rows with missing channel: {m['missing_channel_rows']:,} · Standardized reporter values: {m['standardized_values']:,}")
                st.subheader("Review queue")
                queue = result["review_queue"]
                if len(queue):
                    st.dataframe(queue.head(250), use_container_width=True, hide_index=True)
                    st.caption(f"Showing up to 250 of {len(queue):,} rows requiring review. The complete queue is included in the workbook.")
                else:
                    st.success("No rows were flagged for review by the current rules.")
                with st.expander("Preview processed worksheet", expanded=False):
                    st.dataframe(result["output_df"].drop(columns=DETAIL_COLUMNS, errors="ignore").head(20), use_container_width=True, hide_index=True)
                st.download_button(
                    "Download processed Excel workbook",
                    data=result["workbook_bytes"],
                    file_name=st.session_state.get("processed_name", "oecd_classified.xlsx"),
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    type="primary",
                    use_container_width=True,
                )
                st.caption("The downloaded workbook contains the original sheets with two added columns (Standardized_Channel and Predicted_Channel), plus a Summary sheet, a Review Queue, and a Standardization Log.")
    except Exception as exc:
        st.error(f"We could not read this workbook: {exc}")

st.divider()
st.caption("OECD Channel Classification Assistant · Internal prototype · Model and threshold must be approved before operational use")
