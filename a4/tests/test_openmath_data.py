import unittest
import hashlib
from pathlib import Path
import tempfile
from a4.part2.openmath_data import conversation, file_sha256, format_example, split_for_problem


class FormattingTests(unittest.TestCase):
    def row(self, **updates):
        return dict(problem="What is 2 + 2?", generated_solution="Adding gives 4.",
                    expected_answer="4", **updates)

    def test_format_and_chat_roles(self):
        row = format_example(self.row())
        self.assertEqual(row["answer"], "Adding gives 4.\n#### 4")
        chat = conversation(row)
        self.assertEqual([m["role"] for m in chat["messages"]], ["user", "assistant"])

    def test_existing_delimiter_uses_expected_answer(self):
        row = self.row()
        row["generated_solution"] = "Adding gives four.\n#### 5"
        self.assertEqual(format_example(row)["answer"], "Adding gives four.\n#### 4")

    def test_preserves_math_answer(self):
        row = self.row()
        row["expected_answer"] = r"\frac{1}{2}"
        self.assertTrue(format_example(row)["answer"].endswith(r"#### \frac{1}{2}"))

    def test_invalid_rows_rejected(self):
        for key, value in [("expected_answer", ""), ("expected_answer", None),
                           ("expected_answer", "4\n5"), ("generated_solution", "Step #### 4\nMore")]:
            row = self.row()
            row[key] = value
            with self.assertRaises(ValueError):
                format_example(row)

    def test_question_grouping(self):
        self.assertEqual(split_for_problem("  What IS  2 + 2?\n"), split_for_problem("what is 2 + 2?"))
        parts = [split_for_problem(f"Problem {i}") for i in range(1000)]
        self.assertIn("val", parts)
        self.assertGreater(parts.count("train"), 950)

    def test_file_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data"
            data = b"test data" * 200000
            path.write_bytes(data)
            self.assertEqual(file_sha256(path), hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    unittest.main()
