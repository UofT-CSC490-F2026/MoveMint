"""Render the measured 256-token comparison; never infer scores from 512-token runs."""
from math import comb, floor, log10


def mcnemar_exact(left_only, right_only):
    """Two-sided exact McNemar p: binomial test on the discordant pairs."""
    n, k = left_only + right_only, min(left_only, right_only)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def latex_sci(p):
    exponent = floor(log10(p))
    return f'{p / 10 ** exponent:.1f}\\times10^{{{exponent}}}'


def render(results):
    models = {}
    for evaluation in results['evaluations']:
        if (evaluation['questions'], evaluation['max_new_tokens'], evaluation['temperature'],
                evaluation['num_samples'], evaluation['feedback']) != (1319, 256, 0, 1, False):
            raise ValueError('Report requires complete, matching 256-token evaluations')
        model = evaluation['models'][0]
        models[model['label']] = model
    if set(models) != {'sft', 'rl', 'sdpo20', 'sdpo40'}:
        raise ValueError('Missing or unexpected models')
    counts = {label: model['correct'] for label, model in models.items()}
    if not counts['rl'] > counts['sft'] > max(counts['sdpo20'], counts['sdpo40']):
        raise ValueError('Outcomes changed: review the interpretation before updating the report')
    baseline = counts['sft']
    rows = []
    for label, name in [
        ('sft', 'Starting SFT, checkpoint 467'),
        ('rl', 'RL: correctness baseline, final checkpoint'),
        ('sdpo20', 'Successful-peer SDPO, batch 20'),
        ('sdpo40', 'Successful-peer SDPO, stopped batch 40'),
    ]:
        correct = counts[label]
        delta = '---' if label == 'sft' else f'${100 * (correct - baseline) / 1319:+.2f}$'
        rows.append(f'{name} & {correct} & {100 * correct / 1319:.2f}\\% & {delta}\\\\')
    template = r"""We re-evaluated the saved original-SFT, correctness-only RL and two
original-SFT SDPO checkpoints with one common evaluator on all 1,319 GSM8K
test questions. All four use greedy decoding, one attempt, a 256-new-token
limit, the same original tokenizer, prompt template and final-answer verifier,
and no feedback at evaluation. The evaluator uses the same archived source
for every checkpoint; source and tokenizer hashes were checked, and
per-question responses and correctness were saved. No training was repeated.
The final RL checkpoint is step 466, saved after 467 training batches.

In Table~\ref{tab:p5-rl-distillation}, the original-SFT block contains these
matched evaluations, with one shared starting-SFT score. The combined-data block retains its previously measured
256-token scores. Changes are relative to the corresponding 256-token SFT
baseline. The RL scores reported in Parts~3--4 used 512 new
tokens; those scores, including the shaped-reward runs, are not used in this
matched comparison. The shaped-reward checkpoints were not available in our
evaluation workspace for re-scoring.

\begin{table}[ht]
\centering\small
\begin{tabular}{lrrr}
\toprule
Model / training method & Correct & Accuracy & Change (pp)\\
\midrule
\multicolumn{4}{l}{\textbf{Original SFT initialization; matched 256-token re-evaluation}}\\
@@ROWS@@
\midrule
\multicolumn{4}{l}{\textbf{Combined-data SFT initialization; 256-token evaluation}}\\
Starting SFT, checkpoint 1,123 & 366 & 27.75\% & ---\\
Successful-peer SDPO, selected batch 20 & 365 & 27.67\% & $-0.08$\\
Successful-peer SDPO, stopped batch 200 & 260 & 19.71\% & $-8.04$\\
D32 guidance, selected batch 0 (SFT) & 366 & 27.75\% & $+0.00$\\
D32 guidance + anchor, selected batch 5 & 350 & 26.54\% & $-1.21$\\
\bottomrule
\end{tabular}
\caption{RL and distillation with a common 256-new-token generation limit.
Every row uses the full 1,319-question GSM8K test set and greedy decoding.
Percentage-point changes use unrounded counts. Combined data means original
SFT plus OpenMath and UltraChat. Matching the evaluation token limit does not
match training compute or the two SFT initializations.}
\label{tab:p5-rl-distillation}
\end{table}

\paragraph{Shared initialization: RL improved original SFT; SDPO degraded it.}
Both methods start directly from original SFT checkpoint 467, with no prior
RL on the distillation path. Under the common evaluator, original SFT scores
@@SFT@@/1,319 (@@SFTACC@@\%), correctness-only RL scores
@@RL@@/1,319 (@@RLACC@@\%), and stopped SDPO scores
@@SDPO@@/1,319 (@@SDPOACC@@\%). RL gains @@RLGAINCOUNT@@ correct answers
($+@@RLGAIN@@$ points), while SDPO loses @@SDPOLOSSCOUNT@@
($-@@SDPOLOSS@@$ points). RL exceeds stopped SDPO by @@GAP@@ points at the
same generation limit. In the paired outputs, RL alone solves @@RLONLY@@
questions, SDPO alone solves @@SDPOONLY@@, and both solve @@BOTH@@.
McNemar's exact test on the @@DISAGREE@@ questions where the two disagree gives
$p \approx @@MCNEMARP@@$. RL used 15.3 GPU-hours including evaluations
(Table~\ref{tab:p4-summary}), against 1.43 H100-hours for SDPO before its
early stop, so SDPO also received about a tenth of RL's compute.
Original-SFT SDPO's best observed validation checkpoint was its starting SFT
model; selecting that checkpoint retains the SFT score, @@RLGAIN@@ points
below RL, rather than producing a distillation gain.
This comparison removes the 512-versus-256-token evaluation confound;
it does not establish that the objective alone caused the difference.
The token limit barely matters for RL: its final checkpoint scores @@RL@@/1,319
here against 198/1,319 at 512 tokens in Part~3, consistent with RL having
shortened its answers to about 78 tokens (Section~\ref{sec:p3-format}).
For the earlier SFT evaluations, see footnote~\ref{fn:sft-evaluations}.

Part~3's error analysis suggests that RL initially improves answer-line
production and reduces truncation, followed by gains in correctness.
We have not applied the same error taxonomy to these distillation
responses, so formatting alone cannot be established as the explanation.

\paragraph{Different SFT initializations.}
The stronger combined-data initialization was chosen because peer SDPO needs
at least one correct solution among its 16 attempts to supply feedback for a
question. Original-SFT SDPO supplies the shared-initialization comparison
with RL. Combined SFT already scores 27.75\%; its selected SDPO checkpoint
scores 27.67\% and anchored D32 scores 26.54\%, both below their own SFT
baseline. Guidance-only selection returns the untouched SFT checkpoint.
These absolute scores do not show that distillation beats RL: no RL run
from combined SFT checkpoint 1,123 has been measured.

\paragraph{Scope of the conclusion and hypothesis.}
The matched evaluations favor correctness-based RL for improving original
SFT, while neither peer SDPO nor verified D32 guidance improves combined
SFT. Both pre-registered predictions are falsified: neither initialization
gains the predicted 1--5 points over its SFT model, and original-SFT SDPO
does not finish within two points of RL under matched decoding.
A matched combined-SFT RL comparison remains unmeasured. Training still
differs: RL uses 467 batches and top-$k$ 50 sampling, whereas distillation
uses full-policy sampling, conservative optimization and early stopping
(40 or 200 batches for peer SDPO, 20 for D32 pilots). Teacher quality and
cross-tokenizer approximation additionally affect D32 guidance. The runs
have one seed, different compute budgets and different checkpoint selection
rules; paired question counts do not measure training-seed variance.
The next training experiment would compare RL and distillation from the same
combined SFT checkpoint at matched training budgets. Re-scoring the
shaped-reward RL checkpoints with this evaluator would also extend the
matched comparison.
"""
    paired = results['paired']['rl_vs_sdpo40']
    values = {
        'ROWS': '\n'.join(rows), 'SFT': baseline, 'RL': counts['rl'], 'SDPO': counts['sdpo40'],
        'SFTACC': f'{100 * baseline / 1319:.2f}',
        'RLACC': f'{100 * counts["rl"] / 1319:.2f}',
        'SDPOACC': f'{100 * counts["sdpo40"] / 1319:.2f}',
        'RLGAINCOUNT': counts['rl'] - baseline,
        'RLGAIN': f'{100 * (counts["rl"] - baseline) / 1319:.2f}',
        'SDPOLOSSCOUNT': baseline - counts['sdpo40'],
        'SDPOLOSS': f'{100 * (baseline - counts["sdpo40"]) / 1319:.2f}',
        'GAP': f'{100 * (counts["rl"] - counts["sdpo40"]) / 1319:.2f}',
        'RLONLY': paired['left_only'], 'SDPOONLY': paired['right_only'], 'BOTH': paired['both_correct'],
        'DISAGREE': paired['left_only'] + paired['right_only'],
        'MCNEMARP': latex_sci(mcnemar_exact(paired['left_only'], paired['right_only'])),
    }
    for key, value in values.items():
        template = template.replace(f'@@{key}@@', str(value))
    if '@@' in template:
        raise ValueError('Unfilled report value')
    return template
