### What to upload

- One `.xlsx` workbook. Pick the worksheet that holds the transaction rows.
- The sheet must have a `CHANNEL_NAME` column. Rows where it is blank are the ones the tool works on.
- For good suggestions the sheet should also have: `PROJECT_TITLE`, `LONG_DESCRIPTION`, `Donor`, `Recipient`, `Macro_region`, `WB_Incomegroup`, `MODALITY`, `sector_description`, `subsector_description`, `Region`, `FINANCETYPE_NAME`, `OBS_VALUE`, `TIME_PERIOD`. Column order does not matter. Missing ones are treated as blank and the app tells you which.
- If the sheet has `CHANNEL_REPORTED_NAME`, the tool also tries to standardize what the reporter typed.

### What the tool does

1. Keeps every existing `CHANNEL_NAME`. It never overwrites one.
2. For blank rows with a reporter-typed name, it cleans the text (case, accents, punctuation, spaces) and matches it against the official channel list: exact match first, then a close-spelling match. Weak or ambiguous matches are flagged, not guessed.
3. For the remaining blank rows, the model suggests a channel with a confidence score. At or above the cutoff the suggestion is filled in. Below it the row is left blank and marked "Needs review".

### New columns in the downloaded workbook

Two columns are added to the right of your sheet:

| Column | Meaning |
|---|---|
| `Standardized_Channel` | Official channel name matched from the reporter-typed value, if any |
| `Predicted_Channel` | Model suggestion, filled only at or above the cutoff |

Rows that need a person to decide are shaded yellow. The workbook also gets three sheets: **Summary** (rows filled, rows flagged, cutoff used), **Review Queue** (every row needing a decision, with the confidence score, the model's top three guesses and the review flag), and **Standardization Log** (original value, standardized value, match score).

### What "Needs review" means

The model was not confident enough, or the reporter-typed name did not clearly match one official channel. A person should classify the row. The Review Queue sheet lists the model's top three guesses for each of these rows to speed that up.

### The confidence cutoff

A higher cutoff fills fewer rows but with fewer mistakes. A lower cutoff fills more rows with more mistakes. The default of 0.80 is provisional.

### Known limits

- The current model is a placeholder. Its accuracy at any cutoff has not been measured, and the confidence score has not been calibrated, so 0.80 does not mean "right 80% of the time".
- The model only knows the channels it saw in training (147). It cannot suggest any other channel.
- Suggestions are likely weaker for donors and project types that were rare in the training data.
- Every suggestion is a draft for staff to check, not an official classification.
- This app has no login. Anyone with the link can use it, so upload only data you are allowed to share. Files are not saved after the session ends.
- Use `.xlsx` only. Macros, pivot tables and some advanced formatting may not survive.
