# Offline checks of report claims (eval step 420, 400 problems x 8 samples unless stated)

## 1d. Is 'wrong setup' a residual class?

Share of wrong-setup samples whose answer equals the model's *last* calculator result:

| run | wrong-setup samples | answer = last calculator result |
|:--|--:|--:|
| baseline | 1336 | 0.992 |
| format | 1399 | 0.996 |
| process | 1262 | 0.996 |
| combined | 1330 | 0.994 |
| baseline, all training rollouts | 40359 | 0.993 |

Wrong setup split by process F1 with the reference's intermediates, as a share of ALL samples (paired difference vs baseline in points, 95% CI):

| bin | baseline | format | process | combined |
|:--|--:|--:|--:|--:|
| off path (F1 = 0) | 0.217 | 0.231 (+1.3 [-1.2, +3.9]) | 0.198 (-1.9 [-4.3, +0.5]) | 0.217 (-0.1 [-2.5, +2.4]) |
| partly on path (0 < F1 < 0.5) | 0.134 | 0.140 (+0.6 [-1.3, +2.6]) | 0.142 (+0.8 [-1.1, +2.6]) | 0.141 (+0.7 [-1.4, +2.7]) |
| on path (F1 >= 0.5) | 0.066 | 0.066 (+0.0 [-1.4, +1.4]) | 0.054 (-1.2 [-2.6, +0.2]) | 0.058 (-0.8 [-2.4, +0.8]) |

Baseline training rollouts, wrong setup by F1 bin (share of wrong-setup rollouts): off path (F1 = 0): 0.446, partly on path (0 < F1 < 0.5): 0.351, on path (F1 >= 0.5): 0.203

## 1e-i. Process F1 of wrong samples

| run | wrong samples | mean F1 | F1 > 0 | F1 >= 0.5 | F1 >= 0.5, with answer line | F1 >= 0.5, abort |
|:--|--:|--:|--:|--:|--:|--:|
| baseline | 2713 | 0.212 | 0.461 | 0.189 | 0.140 | 0.049 |
| format | 2660 | 0.215 | 0.483 | 0.180 | 0.142 | 0.038 |
| process | 2697 | 0.219 | 0.487 | 0.188 | 0.135 | 0.053 |
| combined | 2674 | 0.213 | 0.482 | 0.180 | 0.145 | 0.034 |

## 1e-ii. Small slips: rule order and where they occur

| run | slips (current order) | slips (wrong setup checked first) | calculator calls / sample | slips per 100 calls | slips on baseline-abort problems | slips elsewhere |
|:--|--:|--:|--:|--:|--:|--:|
| baseline | 0.022 | 0.011 | 2.33 | 0.94 | 0.014 | 0.024 |
| format | 0.067 | 0.043 | 2.59 | 2.57 | 0.080 | 0.063 |
| process | 0.043 | 0.029 | 2.39 | 1.78 | 0.053 | 0.040 |
| combined | 0.065 | 0.034 | 2.49 | 2.62 | 0.105 | 0.055 |

Baseline-abort problems: 80 of 400 (baseline aborts on >= 4 of 8 samples at step 420).
- format slips vs baseline, wrong-setup-first order: +3.3 [+2.2, +4.4]
- process slips vs baseline, wrong-setup-first order: +1.9 [+1.0, +2.8]
- combined slips vs baseline, wrong-setup-first order: +2.3 [+1.3, +3.3]

Fine slip labels at step 420 (share of all samples):

| label | baseline | format | process | combined |
|:--|--:|--:|--:|--:|
| arithmetic error (wrong sum in text, not calculator) | 0.015 | 0.062 | 0.034 | 0.060 |
| sign error | 0.001 | 0.000 | 0.001 | 0.000 |
| unit/scale error (x10, x100, x60...) | 0.007 | 0.005 | 0.007 | 0.005 |

## 1c. Noise: within-run vs between-run SE of 8-sample accuracy

- within run (baseline step 300 vs 420): diff +0.8 [-0.6, +2.2], SE 0.72 points, MDE (2.8 SE) 2.0
- format vs baseline at 420: diff +1.7 [-0.2, +3.6], SE 0.98 points, MDE 2.7
- process vs baseline at 420: diff +0.5 [-1.3, +2.4], SE 0.96 points, MDE 2.7
- combined vs baseline at 420: diff +1.2 [-0.8, +3.2], SE 1.01 points, MDE 2.8

## Part 3. Sharpening vs expansion (baseline eval)

- Problems 0/8 at step 0 and solved at least once at step 420: 100; share with a step-0 sample (no answer line) whose text contains the reference number: 0.320
- Control, problems 0/8 at both steps: 253; same share: 0.111
  (reference numbers that also appear in the question are excluded)
