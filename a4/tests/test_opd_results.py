import json
from pathlib import Path
import tempfile
import unittest

from a4.part5.opd_results import summarize, latex


class ReportTests(unittest.TestCase):
    def fixture(self, root, selected=0, tested=0):
        for name in ('guidance','anchored'):
            folder = root/('pair-'+name)
            folder.mkdir()
            result = dict(best_step=selected, best_accuracy=.3, initial_accuracy=.3, final_accuracy=.2,
                          final_step=20,updates=20,teacher_accuracy=.1,early_stopped=False,world_size=2,
                          generated_tokens=100,teacher_generated_tokens=10)
            (folder/'result.json').write_text(json.dumps(result))
            (folder/'status.json').write_text(json.dumps(dict(status='completed',started_unix=0,ended_unix=3600)))
            (folder/'selected_test_results.json').write_text(json.dumps(dict(models=[dict(tag=folder.name,step=tested,correct=366)])))
            (folder/'metrics.jsonl').write_text(json.dumps({'train/teacher_correct_fraction':.1,
                                                          'train/student_positions':100,'train/aligned_positions':8})+'\n')

    def test_zero_checkpoint_is_reported_as_selection_not_training_gain(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.fixture(root)
            rows = summarize('pair',root)
            text = latex(rows)
            self.assertIn('Both variants selected the untouched SFT checkpoint', text)
            self.assertIn('27.75',text)
            self.assertEqual(rows[0]['training_h100_hours'],2)
            self.assertEqual(rows[0]['gated_alignment_coverage'],.08)

    def test_mismatched_test_checkpoint_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.fixture(root,selected=5,tested=20)
            with self.assertRaises(ValueError):
                summarize('pair',root)

    def test_missing_results_are_not_presented_as_measurements(self):
        with tempfile.TemporaryDirectory() as directory:
            text = latex(summarize('pair',Path(directory)))
            self.assertIn('pending',text)
            self.assertIn('no completed training result',text)


if __name__ == '__main__':
    unittest.main()
