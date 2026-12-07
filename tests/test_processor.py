import pandas as pd
from src.processor import standardize_reported_value, _load_aliases


def test_exact_alias(tmp_path):
    path = tmp_path / "aliases.csv"
    pd.DataFrame({"reported_value": ["Private-Sector"], "canonical_channel": ["Private sector"]}).to_csv(path, index=False)
    aliases = _load_aliases(path)
    canonical, status, score = standardize_reported_value(" private sector ", aliases)
    assert canonical == "Private sector"
    assert status == "Exact approved match"
    assert score == 100


def test_unknown_alias_is_not_guessed(tmp_path):
    path = tmp_path / "aliases.csv"
    pd.DataFrame({"reported_value": ["Private sector"], "canonical_channel": ["Private sector"]}).to_csv(path, index=False)
    aliases = _load_aliases(path)
    canonical, status, score = standardize_reported_value("completely unrelated", aliases)
    assert canonical == ""
    assert status.startswith("Needs review")
