"""Uplift tiers and targeting results by payer, as SQL summary tables over held-out patients.

Payer codes follow the UCI data dictionary: MC is Medicare and MD is Medicaid. Every other code is
grouped as Other, and a missing code ('?') is reported as Missing, not dropped.
"""
import sqlite3

import pandas as pd

from src.decision_layer import THRESHOLDS

PAYER_SQL = """
CASE payer_code WHEN 'MC' THEN 'Medicare' WHEN 'MD' THEN 'Medicaid'
     WHEN 'Missing' THEN 'Missing' ELSE 'Other' END
"""

TIER_SQL = f"""
CASE WHEN uplift > {THRESHOLDS['auto_enroll']} THEN 'AUTO_ENROLL'
     WHEN uplift > {THRESHOLDS['review']} THEN 'REVIEW' ELSE 'STANDARD' END
"""

TIERS_BY_PAYER = f"""
SELECT {PAYER_SQL} AS payer,
       COUNT(*) AS encounters,
       AVG(CASE WHEN {TIER_SQL} = 'AUTO_ENROLL' THEN 1.0 ELSE 0 END) AS share_auto_enroll,
       AVG(CASE WHEN {TIER_SQL} = 'REVIEW' THEN 1.0 ELSE 0 END) AS share_review,
       AVG(uplift) AS mean_predicted_uplift,
       AVG(treated) AS share_home_health,
       AVG(CASE WHEN treated = 1 THEN readmitted END) AS readmit_rate_home_health,
       AVG(CASE WHEN treated = 0 THEN readmitted END) AS readmit_rate_home
FROM scored
GROUP BY payer
ORDER BY encounters DESC
"""

# Within each payer: did patients ranked into the top tiers look different, treated vs not?
TARGETING_BY_PAYER_TIER = f"""
SELECT {PAYER_SQL} AS payer,
       {TIER_SQL} AS tier,
       COUNT(*) AS encounters,
       SUM(treated) AS home_health,
       AVG(CASE WHEN treated = 1 THEN readmitted END) AS readmit_rate_home_health,
       AVG(CASE WHEN treated = 0 THEN readmitted END) AS readmit_rate_home
FROM scored
GROUP BY payer, tier
ORDER BY payer, tier
"""


def payer_tables(scored: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """scored: one row per held-out encounter with payer_code, uplift, treated (0/1), readmitted (0/1)."""
    with sqlite3.connect(":memory:") as con:
        scored[["payer_code", "uplift", "treated", "readmitted"]].to_sql("scored", con, index=False)
        return {"tiers_by_payer": pd.read_sql(TIERS_BY_PAYER, con),
                "targeting_by_payer_tier": pd.read_sql(TARGETING_BY_PAYER_TIER, con)}
