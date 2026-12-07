**What it does**

You upload an Excel file, and the tool fills in missing channel names where it can. It never changes a channel name that is already there.

**How to use it**

1. Upload your `.xlsx` file and pick the sheet with your records. The sheet needs a `CHANNEL_NAME` column.
2. Click **Process workbook**.
3. Download the new file.

**What you get back**

Your original sheet with two new columns on the right:

- **Standardized_Channel**: the official name for what the reporter typed, when there is a clear match.
- **Predicted_Channel**: the tool's suggestion for rows with no channel, filled in only when it is confident enough.

Rows shaded yellow need a person to decide. They are also listed on the **Review Queue** sheet, along with the tool's best guesses.

**Good to know**

- Every suggestion is a draft. Please check it before treating it as official.
- This is a test version. Its accuracy has not been measured yet.
- Anyone with the link can use this page, so only upload data you are allowed to share. Files are not kept after you close it.
