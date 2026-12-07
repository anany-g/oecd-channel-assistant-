# Publish this app (about 10 minutes, browser only)

1. Go to https://github.com/new, name the repository (e.g. `oecd-channel-assistant`), choose **Public**, click **Create repository**.
2. On the new repository page click **uploading an existing file**.
3. Unzip this package, open the `oecd_channel_assistant` folder, select everything inside it, and drag it into the GitHub page. Wait for all files to finish (the eight `channel_model.joblib.partNN` files take a minute), then click **Commit changes**.
   Check that `main.py` and `requirements.txt` sit at the top level of the repository and that `artifacts/` and `src/` are folders.
4. Go to https://share.streamlit.io, sign in with GitHub, click **Create app**, choose the GitHub option, pick the repository, branch `main`, main file path `main.py`. Open **Advanced settings** and set Python to **3.12** (the default 3.14 cannot install the pinned packages, and Python cannot be changed after deploying), then **Deploy**.
5. After a few minutes you get a public `https://....streamlit.app` link.

## Replacing the placeholder model later

Either drop a single `artifacts/channel_model.joblib` in (it takes priority over the parts; needs git or GitHub Desktop because it is over 25 MB), or re-split it:

```python
from pathlib import Path
data = Path("channel_model.joblib").read_bytes()
n = 8 * 1024 * 1024
for i in range(0, len(data), n):
    Path(f"artifacts/channel_model.joblib.part{i//n+1:02d}").write_bytes(data[i:i+n])
```

Delete the old parts first, and replace `artifacts/model_config.json` and `artifacts/channel_aliases.csv` at the same time. Keep `scikit-learn` in `requirements.txt` equal to the version the model was trained with (currently 1.6.1).
