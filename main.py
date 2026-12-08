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
    worksheet_view,
    REQUIRED_COLUMNS,
)

BASE_DIR = Path(__file__).parent
CONFIG_PATH = BASE_DIR / "artifacts" / "model_config.json"
MODEL_PATH = BASE_DIR / "artifacts" / "channel_model.joblib"
ALIASES_PATH = BASE_DIR / "artifacts" / "channel_aliases.csv"

st.set_page_config(page_title="Channel Classification Assistant", page_icon="🧭", layout="wide")

st.markdown("""
<style>
    .block-container {max-width: 1200px; padding-top: 2rem;}
    div[data-testid="stMetric"] {background: rgba(128,128,128,.07); padding: 12px; border-radius: 10px;}
    .st-key-about_tool details {border: 1px solid #3b82f6; background: rgba(59,130,246,.12);}
    .st-key-about_tool summary, .st-key-about_tool summary p, .st-key-about_tool summary svg {color: #3b82f6; fill: #3b82f6;}
</style>
""", unsafe_allow_html=True)

st.title("Channel Classification Assistant")

GUIDE_PATH = BASE_DIR / "USER_GUIDE.md"
if GUIDE_PATH.exists():
    with st.expander("How to use this tool", expanded=False):
        st.markdown(GUIDE_PATH.read_text(encoding="utf-8"))

with st.container(key="about_tool"):
    with st.expander("About this tool", expanded=False):
        st.markdown("This tool was created by a team of UC Berkeley students for the OECD.")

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

st.header("Step 1: Upload your workbook", anchor=False)
st.caption("Upload an .xlsx file. Your file is processed in this session and is not retained by this app after the session ends.")
upload = st.file_uploader("Upload your workbook", type=["xlsx"], label_visibility="collapsed")

if upload is not None:
    try:
        xl = pd.ExcelFile(upload)
        # Users upload a single-sheet workbook, so the first worksheet is used.
        sheet_name = xl.sheet_names[0]
        df = pd.read_excel(upload, sheet_name=sheet_name)
        st.write(f"**{len(df):,} rows** · **{len(df.columns):,} columns**")
        if len(xl.sheet_names) > 1:
            st.caption(f"This workbook has more than one sheet. Only the first sheet, {sheet_name}, is processed.")
        missing = validate_dataframe(df, bundle["config"] if bundle else None)
        if missing:
            st.error("This worksheet is missing required columns: " + ", ".join(missing))
            st.info("No data has been changed. Check the first sheet of the workbook or ask the project administrator to update the model input mapping.")
        else:
            optional_missing = missing_model_columns(df, bundle["config"]) if bundle else []
            st.success("The target column is present. The workbook is ready for processing.")
            if optional_missing:
                st.warning("Some model input columns are missing and will be treated as blank: " + ", ".join(optional_missing))
            with st.expander("Preview uploaded data", expanded=False):
                st.dataframe(df.head(8), use_container_width=True)

            st.header("Step 2: Choose review settings", anchor=False)
            st.caption("Choose how careful the tool should be when it fills in a missing channel.")
            default_cutoff = float(bundle["config"].get("default_threshold", 0.80)) if bundle else 0.80
            # Named settings map to confidence cutoffs. Override them with
            # "threshold_presets" in model_config.json once validated values exist.
            presets = (bundle["config"].get("threshold_presets") if bundle else None) or {
                "Cautious": 0.90, "Balanced": default_cutoff, "Fill more": 0.60,
            }
            preset_notes = {
                "Cautious": "Fills fewer rows, with the fewest mistakes",
                "Balanced": "A middle ground between filling more rows and making fewer mistakes",
                "Fill more": "Fills more rows, with more mistakes",
            }
            # The slider moves along the confidence cutoff in small steps. Each named
            # setting sits at its own cutoff, and positions in between are allowed.
            anchors = sorted(((round(float(v), 2), name) for name, v in presets.items()), reverse=True)
            hi, lo = anchors[0][0], anchors[-1][0]
            steps = {round(lo + 0.05 * i, 2) for i in range(int(round((hi - lo) / 0.05)) + 1)}
            levels = sorted(steps | {v for v, _ in anchors}, reverse=True)
            names = dict(anchors)

            def level_label(value: float) -> str:
                if value in names:
                    return names[value]
                above = [n for v, n in anchors if v > value][-1]
                below = [n for v, n in anchors if v < value][0]
                return f"Between {above} and {below}"

            balanced = next((v for v, n in anchors if n == "Balanced"), levels[len(levels) // 2])
            cutoff = st.select_slider(
                "How should the tool fill in missing channels?",
                options=levels,
                value=balanced,
                format_func=level_label,
                disabled=not model_ready,
            )
            setting = level_label(cutoff)
            note = preset_notes.get(setting, "moving toward Cautious fills fewer rows with fewer mistakes; moving toward Fill more fills more rows with more mistakes")
            st.caption(f"{setting}: {note[0].lower() + note[1:]}. Confidence cutoff: {cutoff:.2f}.")
            fuzzy_cutoff = st.slider("Minimum match score for standardizing a reporter-entered name", 80, 100, 96, 1, disabled=not ALIASES_PATH.exists())
            st.caption("Fuzzy matching is only applied against the OECD-approved alias file. Ambiguous or weak matches are sent to review.")

            st.header("Step 3: Process and review", anchor=False)
            st.caption("The app never replaces a non-empty CHANNEL_NAME value.")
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
                st.header("Step 4: Review results", anchor=False)
                st.caption("Review these results before using the workbook in an official reporting workflow.")
                m = result["metrics"]
                cols = st.columns(3)
                cols[0].metric("Rows with missing label", f"{m['missing_channel_rows']:,}")
                missing_rows = m["missing_channel_rows"]
                pct = lambda n: f"{n / missing_rows:.0%}" if missing_rows else "–"
                cols[1].metric("Rows filled by model", pct(m["auto_suggestions"]))
                cols[2].metric("Left blank for human review", pct(m["left_blank"]))
                st.caption(f"Percentages are out of the rows with a missing label. Setting used: {setting} · Total rows: {m['total_rows']:,} · Rows that already had a channel: {m['existing_labels']:,} · Reporter names matched to an official channel: {m['standardized_values']:,}")
                # Switching the view reruns the script; keep the preview open when it does.
                with st.expander("Preview processed worksheet", expanded=st.session_state.get("preview_open", False)):
                    target_col = bundle["config"].get("target_column", "CHANNEL_NAME")
                    view = st.radio(
                        "Columns to show",
                        ["Title, channel and prediction", "Full table"],
                        horizontal=True,
                        label_visibility="collapsed",
                        key="preview_view",
                        on_change=lambda: st.session_state.update(preview_open=True),
                    )
                    preview_df = worksheet_view(result["output_df"], target_col)
                    if view == "Title, channel and prediction":
                        title_col = bundle["config"].get("model_features", {}).get("title_column", "PROJECT_TITLE")
                        compact = [c for c in [title_col, target_col, "Predicted_Channel"] if c in preview_df.columns]
                        preview_df = preview_df[compact]
                    st.dataframe(preview_df.head(20), use_container_width=True, hide_index=True)
                    if len(preview_df) > 20:
                        st.caption(f"Showing the first 20 of {len(preview_df):,} rows.")
                st.download_button(
                    "Download processed Excel workbook",
                    data=result["workbook_bytes"],
                    file_name=st.session_state.get("processed_name", "oecd_classified.xlsx"),
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    type="primary",
                    use_container_width=True,
                )
                st.caption("The downloaded workbook contains the original sheets with two columns added next to CHANNEL_NAME (Standardized_Channel and Predicted_Channel), plus a Summary sheet and a Standardization Log. Rows that need a person to decide are shaded yellow.")
    except Exception as exc:
        st.error(f"We could not read this workbook: {exc}")

st.divider()
st.caption("Channel Classification Assistant · Internal prototype · Model and threshold must be approved before operational use")
