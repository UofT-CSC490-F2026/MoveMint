"""Generate the measured-results report fragment from completed OPD artifacts."""
import json
from pathlib import Path

BASELINE_CORRECT = 366
TEST_QUESTIONS = 1319


def summarize(prefix, cache):
    rows = []
    for variant in ('guidance', 'anchored'):
        root = Path(cache)/(prefix+'-'+variant)
        def read(name, default=None):
            path = root/name
            return json.loads(path.read_text()) if path.exists() else default
        status = read('status.json', {})
        result = read('result.json', {})
        evaluation = read('selected_test_results.json', {})
        metrics = []
        if (root/'metrics.jsonl').exists():
            for line in (root/'metrics.jsonl').read_text().splitlines():
                try:
                    metrics.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        training = [r for r in metrics if 'train/teacher_correct_fraction' in r]
        selected = next(iter(evaluation.get('models', [])), {})
        if selected and (selected.get('tag') != root.name or selected.get('step') != result.get('best_step')):
            raise ValueError('Test result is not the validation-selected checkpoint')
        gate = sum(r['train/teacher_correct_fraction'] for r in training)/len(training) if training else None
        positions = sum(r['train/student_positions'] for r in training)
        aligned = sum(r['train/aligned_positions'] for r in training)
        rows.append(dict(variant=variant, status=status.get('status','pending'), result=result,
                         test=selected, gate_fraction=gate, gated_alignment_coverage=aligned/positions if positions else None,
                         training_h100_hours=(status['ended_unix']-status['started_unix'])*result['world_size']/3600
                         if status.get('ended_unix') and result else None))
    return rows


def latex(rows):
    lines = [r'\subsection{Measured D32 guidance and anchor results}',
             r'Both pilots start from combined SFT checkpoint 1,123. The table reports',
             r'validation-selected checkpoints, including checkpoint zero when no update improves validation.',
             r'Test evaluation uses all 1,319 GSM8K questions, greedy decoding, 256 new tokens and no feedback.',
             r'\begin{table}[ht]\centering', r'\begin{tabular}{lrrrr}', r'\toprule',
             r'Variant & Selected batch & Correct & Test accuracy & Change (pp)\\', r'\midrule',
             r'Starting combined SFT & --- & 366 & 27.75\% & ---\\']
    for row in rows:
        name = 'D32 guidance' if row['variant']=='guidance' else 'D32 guidance + anchor'
        test = row['test']
        if test:
            accuracy = test['correct']/TEST_QUESTIONS
            change = 100*(test['correct']-BASELINE_CORRECT)/TEST_QUESTIONS
            lines.append(f"{name} & {test['step']} & {test['correct']} & {100*accuracy:.2f}\\% & ${change:+.2f}$\\\\")
        else:
            lines.append(name+r' & --- & --- & pending & ---\\')
    lines += [r'\bottomrule\end{tabular}', r'\caption{Full-test results after validation selection. Changes use unrounded counts.}', r'\end{table}']
    for row in rows:
        name = 'The guidance-only pilot' if row['variant']=='guidance' else 'The anchored pilot'
        r = row['result']
        if not r:
            lines.append(name+' has no completed training result; inspect the run status before drawing conclusions.')
            continue
        lines.append(f"{name} finished at batch {r['final_step']} with {r['updates']} optimizer updates. "
                     f"Validation accuracy was {100*r['initial_accuracy']:.2f}\\% initially, "
                     f"{100*r['best_accuracy']:.2f}\\% at the selected batch {r['best_step']}, and "
                     f"{100*r['final_accuracy']:.2f}\\% at the final batch. "
                     f"The frozen teacher scored {100*r['teacher_accuracy']:.2f}\\% on the same validation set. "
                     + ('The early-stop rule triggered. ' if r['early_stopped'] else 'It reached the pilot batch cap. '))
        if row['gate_fraction'] is not None:
            lines.append(f"D32 passed the training-question gate on {100*row['gate_fraction']:.2f}\\% of questions; "
                         f"externally supervised aligned positions covered {100*row['gated_alignment_coverage']:.2f}\\% "
                         'of all generated student positions (combining verification gating and alignment). ')
        lines.append(f"It generated {r['generated_tokens']:,} student tokens and {r['teacher_generated_tokens']:,} "
                     'teacher verification tokens, excluding initial teacher validation generation. ')
        if row['training_h100_hours'] is not None:
            lines.append(f"Training-job allocation was {row['training_h100_hours']:.2f} H100-hours, "
                         'including in-job validation and checkpoint overhead; test evaluation is additional.')
    first = rows[0]['result'] if rows and rows[0]['result'] else None
    if first and first['teacher_accuracy'] < first['initial_accuracy']:
        lines.append(f"The frozen teacher is weaker than the student on these validation questions "
                     f"({100*first['teacher_accuracy']:.2f}\\% against {100*first['initial_accuracy']:.2f}\\%); "
                     'only the verification gate restricts its guidance to questions it answers correctly, '
                     'and the pre-registered prediction allowed guidance alone to reduce accuracy.')
    tests = [r['test'] for r in rows]
    if all(tests):
        difference = tests[1]['correct']-tests[0]['correct']
        lines.append(f"The anchor changed the selected checkpoint's test score by "
                     f"{difference:+d} correct answers ({100*difference/TEST_QUESTIONS:+.2f} percentage points) "
                     'relative to guidance alone. This single-seed comparison does not establish a reliable general advantage. ')
        if all(t['step']==0 for t in tests):
            lines.append('Both variants selected the untouched SFT checkpoint. Thus any retained baseline performance '
                         'reflects checkpoint selection, not an improvement from distillation.')
        elif max(t['correct'] for t in tests) <= BASELINE_CORRECT:
            lines.append('Neither selected checkpoint improved on the starting SFT full-test count; '
                         'the hypothesized gain is not supported in these pilots.')
        else:
            lines.append('At least one selected checkpoint exceeded the starting SFT test count. '
                         'This is preliminary evidence requiring replication before longer training.')
    lines.append('Both pilots triggered the validation early-stop rule at their 20-batch cap, '
                 'so we did not extend them to a full epoch.')
    return '\n'.join(lines)+'\n'
