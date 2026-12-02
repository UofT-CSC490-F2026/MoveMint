"""The silver and exercise-gold DBML specs list the same columns, in order, as the Arrow schemas written.

Gold (gold_schema.dbml) is checked in test_gold_features.py; the app tables in backend/tests/test_schema_dbml.py.
"""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from data_pipeline.exercise_gold import FEATURE_SCHEMA, FLOATS, TRIAL_SCHEMA
from data_pipeline.shared.config import PROJECT_ROOT
from data_pipeline.shared.schema import POSE_FRAME_SCHEMA, RECORDING_SCHEMA, REP_ANNOTATION_SCHEMA


def dbml_columns(file, table):
    text = (PROJECT_ROOT / "data_pipeline/diagrams" / file).read_text(encoding="utf-8")
    body = text.split(f"Table {table} {{", 1)[1].split("\n}", 1)[0]
    columns = []
    for line in body.splitlines():
        line = line.strip()
        if line.startswith(("indexes", "Note")):
            break  # columns come before the index and note blocks
        if line and not line.startswith("//") and line.split()[0].isidentifier() and len(line.split()) > 1:
            columns.append(line.split()[0])
    return columns


class DbmlMatchesSchemaTests(unittest.TestCase):
    def test_silver(self):
        for table, schema in (("Recording", RECORDING_SCHEMA), ("PoseFrame", POSE_FRAME_SCHEMA),
                              ("RepAnnotation", REP_ANNOTATION_SCHEMA)):
            self.assertEqual(schema.names, dbml_columns("data-schema.dbml", table), table)

    def test_exercise_gold(self):
        movement = dbml_columns("exercise_gold_schema.dbml", "GoldMovementFeatures")
        self.assertEqual(FEATURE_SCHEMA.names, movement)
        # GoldBalanceTrial abbreviates the shared measurements to a comment naming GoldMovementFeatures' span.
        shared = movement[movement.index("left_shoulder_min_deg"):movement.index("median_shank_length_m") + 1]
        self.assertEqual(list(FLOATS), shared)
        trial = [name for name in TRIAL_SCHEMA.names if name not in FLOATS]
        self.assertEqual(trial, dbml_columns("exercise_gold_schema.dbml", "GoldBalanceTrial"))


if __name__ == "__main__":
    unittest.main()
