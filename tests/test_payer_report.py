import pandas as pd
import pytest

from src.payer_report import payer_tables


def test_payer_tables_group_codes_and_tiers():
    scored = pd.DataFrame({
        "payer_code": ["MC", "MC", "MD", "BC", "Missing", "HM"],
        "uplift": [0.20, 0.01, 0.10, -0.02, 0.16, 0.06],
        "treated": [1, 0, 1, 0, 1, 0],
        "readmitted": [1, 0, 0, 1, 0, 0],
    })
    t = payer_tables(scored)["tiers_by_payer"].set_index("payer")
    assert t.loc["Medicare", "encounters"] == 2 and t.loc["Other", "encounters"] == 2
    assert t.loc["Medicare", "share_auto_enroll"] == pytest.approx(0.5)
    assert t.loc["Other", "share_review"] == pytest.approx(0.5)  # HM at 0.06
    assert t.loc["Missing", "share_auto_enroll"] == 1.0
    assert t.loc["Medicare", "readmit_rate_home_health"] == 1.0 and t.loc["Medicare", "readmit_rate_home"] == 0.0
    tiers = payer_tables(scored)["targeting_by_payer_tier"]
    assert tiers["encounters"].sum() == len(scored)
    assert set(tiers["tier"]) == {"AUTO_ENROLL", "REVIEW", "STANDARD"}
