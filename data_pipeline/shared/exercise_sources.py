"""Source selections for the new exercise ingestion workflows (training is separate)."""

EXERCISE_SOURCES = {
    "single_leg_balance": {"source": "kinecal", "movement": "Unilateral-Stance-Eyes-Open", "kind": "trial"},
    "tandem_stance": {"source": "kinecal", "movement": "Tandem-Balance", "kind": "trial"},
    "semi_tandem_stance": {"source": "kinecal", "movement": "Semi-Tandem-Balance", "kind": "trial"},
    "standing_straight_leg_raise": {"source": "ui_prmd", "movement": "m06", "kind": "rep"},
    "shoulder_abduction": {"source": "ui_prmd", "movement": "m07", "kind": "rep"},
}

BRONZE_FILES = {"source.zip", "source.json"}
