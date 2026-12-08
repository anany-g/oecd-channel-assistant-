# Channel Classification Assistant

> To publish, see `DEPLOY.md`. Staff instructions are in `USER_GUIDE.md`. The model ships as `artifacts/channel_model.joblib.part01-08`, which the app joins at load. `artifacts/channel_aliases.csv` currently holds the 147 channel names the placeholder model knows, each mapped to itself; replace it with the full OECD-approved list when available.

A Streamlit prototype for standardizing reporter-entered channel values and suggesting classifications for missing `CHANNEL_NAME` values.

## Important project decisions

- The current notebook's target is `CHANNEL_NAME`. The 11/13 model notebook describes an **extended** pipeline using TF-IDF text plus structured fields: `Donor`, `Recipient`, `Macro_region`, `WB_Incomegroup`, `MODALITY`, `sector_description`, `subsector_description`, `Region`, `FINANCETYPE_NAME`, `log_amount`, and `TIME_PERIOD`.
- `log_amount` is calculated as `log1p(max(OBS_VALUE, 0))`.
- `CHANNEL_CODE` and `CHANNEL_REPORTED_NAME` must not be model predictors because they can leak the target. `CHANNEL_REPORTED_NAME` is used only by the separate approved-alias standardization workflow.
- The notebook materials mention 157 observed `CHANNEL_NAME` labels, while a separate project note lists seven broader channel groupings. Do not substitute one taxonomy for the other. The final model's `classes_` and an OECD-approved taxonomy/alias file must determine the actual values used.
- The example cutoff of 0.80 is a placeholder, not a validated recommendation. Replace it with a threshold selected using validation data. If probabilities are not calibrated, call the displayed number a model confidence score, not a literal probability of correctness.

## 1. Install and run locally

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
streamlit run main.py
```

## 2. Add the approved model bundle

Put these files in `artifacts/`:

- `channel_model.joblib`: a fitted scikit-learn Pipeline exposing `predict_proba()`.
- `model_config.json`: copy `model_config.example.json`, then replace the class list with the exact `model.classes_` order and set the approved feature mapping, model version, training date, and validation-selected threshold.
- `channel_aliases.csv`: an OECD-reviewed two-column mapping: `reported_value,canonical_channel`. Do not populate this with guessed aliases.

The model must accept a DataFrame with these feature columns in this order: `text`, `log_amount`, `TIME_PERIOD`, `Donor`, `Recipient`, `Macro_region`, `WB_Incomegroup`, `MODALITY`, `sector_description`, `subsector_description`, `Region`, `FINANCETYPE_NAME` (unless the model config is changed to match the actual saved pipeline).

### Export from the final training notebook

After the final approved extended pipeline has been fitted on the intended training data (for example, your final `tuned_extended` variable), run:

```python
import json
import joblib
from pathlib import Path

Path("artifacts").mkdir(exist_ok=True)
joblib.dump(tuned_extended, "artifacts/channel_model.joblib")

config = {
    "model_version": "channel-model-v1",
    "trained_on": "YYYY-MM-DD",
    "target_column": "CHANNEL_NAME",
    "reported_name_column": "CHANNEL_REPORTED_NAME",
    "default_threshold": 0.80,  # replace after validation; do not assume 0.80 is correct
    "threshold_status": "PROVISIONAL_NOT_VALIDATED",
    "required_columns": ["CHANNEL_NAME"],
    "model_features": {
        "text": "text",
        "title_column": "PROJECT_TITLE",
        "description_column": "LONG_DESCRIPTION",
        "numeric": ["log_amount", "TIME_PERIOD"],
        "categorical": [
            "Donor", "Recipient", "Macro_region", "WB_Incomegroup", "MODALITY",
            "sector_description", "subsector_description", "Region", "FINANCETYPE_NAME"
        ]
    },
    "classes": [str(x) for x in tuned_extended.classes_]
}
with open("artifacts/model_config.json", "w", encoding="utf-8") as f:
    json.dump(config, f, indent=2)
```

Make sure the final training DataFrame uses exactly the preprocessing in the saved pipeline. In particular, if the pipeline expects `text` and `log_amount`, the application builds those columns before inference.

### Confidence settings shown to users

The app shows a slider with three named settings rather than a bare number. `threshold_presets` in `model_config.json` assigns each name to a confidence cutoff (currently Cautious 0.90, Balanced 0.80, Fill more 0.60). The slider moves between the lowest and highest of these in steps of 0.05, so in-between positions are allowed. These values are provisional. Replace them with cutoffs chosen from the validation coverage/accuracy analysis.

### Spelling-match strictness

The match score needed to standardize a reporter-typed name is fixed at 96 out of 100 and is not shown to users. Add `"fuzzy_threshold"` to `model_config.json` to change it.

## 3. Standardization alias file

`channel_aliases.csv` is maintained separately from the ML model. Each row maps a reporter-entered spelling to an approved canonical `CHANNEL_NAME`. Exact matches are applied first. Fuzzy matches are accepted only when they meet the configured score and are sufficiently separated from the next-best match. Weak or ambiguous matches are left blank and flagged. OECD staff should approve the alias mapping before operational use.

## 4. Output workbook

The app requires CHANNEL_NAME to identify blank target rows. Missing predictor columns are supplied as missing values (and disclosed in the interface); prediction quality may be lower when inputs are absent. The app preserves the uploaded workbook's sheets and inserts these columns directly after `CHANNEL_NAME` on the first worksheet:

- `Standardized_Channel`
- `Predicted_Channel`

The confidence score, top alternatives and review flag are computed but not written to the workbook; rows needing a staff decision are shaded yellow. It also adds `Summary` and `Standardization Log` sheets. Existing `CHANNEL_NAME` values are never overwritten. A standardized reporter value is shown as a suggested standardized value and remains a review item rather than silently replacing the original target field.

## 5. Docker

```bash
docker build -t oecd-channel-assistant .
docker run --rm -p 8501:8501 oecd-channel-assistant
```

Open `http://localhost:8501`.

For a private deployment, use an OECD-approved container platform and private network/identity controls. Do not push real OECD data, model artifacts, aliases, or secrets to a public Git repository. If model files are too sensitive or large for the image, mount them from an approved private artifact store at runtime.

## 6. Before staff pilot

1. Confirm the target taxonomy: the notebook has 157 observed labels; another project note describes seven broader groupings. Confirm whether the model predicts detailed labels or broader groups.
2. Confirm the final model and exact feature schema against the notebook.
3. Select a threshold on validation data only. Report coverage and precision/accuracy among auto-suggested rows. Keep the held-out test set untouched for final evaluation.
4. Check probability calibration. Until calibrated, treat `Confidence` as a score, not a probability that the answer is correct.
5. Evaluate by donor, including donors absent from training, and inspect per-class precision/recall for rare channels.
6. Ask OECD staff to approve the alias dictionary, retention policy, user access, hosting location, and whether uploads may be processed by the proposed environment.
7. Run a dry run on a sample workbook supplied and approved by Tommaso.

## 7. Current prototype limitations

- Workbook processing currently targets one selected worksheet and preserves the workbook's existing sheets; complex Excel objects such as macros, external connections, pivot caches, and some advanced formatting may not survive a round trip. Use `.xlsx`, not `.xlsm`, for this prototype.
- The prototype does not persist uploaded files or provide authentication. Do not expose it publicly or use production data until identity, access control, logging, retention, and hosting are approved.
- The threshold slider is a staff-facing setting. For an operational release, consider locking it to the approved threshold and recording any override in the workbook.


## Use the November 13 Colab model as a temporary placeholder

The uploaded `Ananya_Gupta_OECD_notebook_with_placeholder_export.ipynb` includes an export cell at the end.

1. Open the notebook in Google Colab.
2. Run all cells from the top through **TRY 4** (the cell that creates `tuned_extended`).
3. Run the final cell, **Export a temporary model for the interface**.
4. Colab downloads `oecd_model_placeholder.zip`.
5. Unzip it. It contains:
   - `channel_model.joblib`
   - `model_config.json`
6. Copy both files into this project's `artifacts/` directory. The paths must be:
   - `artifacts/channel_model.joblib`
   - `artifacts/model_config.json`
7. Keep the example alias file as `artifacts/channel_aliases.csv` only after replacing its examples with an OECD-approved alias mapping. Until then, leave fuzzy standardization disabled or use an approved mapping.

### What this placeholder is (and is not)

This exports the notebook's current `tuned_extended` pipeline, which is fit on `train_frame` (the 80% training partition from the notebook's 80/20 split). `best_C` is selected using the notebook's 3-fold cross-validation procedure on an 8,000-row sample. It is useful for checking that the interface loads the right feature schema, runs `predict_proba`, and writes an Excel workbook.

It is **not** the final production model. It does not include the final threshold/coverage analysis, a calibration decision, or final approval. The app will display a visible placeholder warning when this model config is installed. Treat its scores and suggestions as experimental only.

### Replacing the placeholder later

When the final model is approved, export the final fitted sklearn pipeline to the same filename, `channel_model.joblib`, and regenerate `model_config.json` from that exact fitted model. Preserve the feature mapping expected by the app and write the exact ordered labels from `final_model.classes_` into `classes`. Replace both files together in `artifacts/`; the app's loader checks that the configured class order matches the saved model.

If the final model uses different preprocessing or feature columns, update `model_features` in `model_config.json` and the matching feature-frame construction in `src/processor.py` together. Do not replace only the `.joblib` file while leaving stale metadata.
