# Part 4: mistake types, reward-hacking audit and summary (baseline: a4-rl-baseline-r2)

Outcome classes group the rule-based categories of `analyze_rl.error_category`: 'no answer line' = the three 'no ####' categories; 'other wrong reasoning' = wrong reasoning (other), no calculator use, copied a number, close (within 10%); 'small slips' = arithmetic error in text, sign, unit/scale, numerically-equal format mismatch, unparseable. Shares are of **all** samples, so a fall in one class is not an artefact of a smaller wrong-sample denominator.

## Eval set, step 240: share of all samples per outcome class

| outcome                                       |   baseline |   format |   process |   combined |
|:----------------------------------------------|-----------:|---------:|----------:|-----------:|
| correct                                       |      0.138 |    0.143 |     0.146 |      0.155 |
| no answer line (abort)                        |      0.257 |    0.099 |     0.189 |      0.156 |
| truncated                                     |      0.000 |    0.001 |     0.002 |      0.000 |
| stopped at an intermediate step               |      0.044 |    0.063 |     0.046 |      0.052 |
| wrong setup                                   |      0.409 |    0.453 |     0.467 |      0.451 |
| other wrong reasoning                         |      0.135 |    0.190 |     0.110 |      0.101 |
| small slips (arithmetic, sign, scale, format) |      0.017 |    0.050 |     0.041 |      0.085 |

## Eval set, step 420: share of all samples per outcome class

| outcome                                       |   baseline |   format |   process |   combined |
|:----------------------------------------------|-----------:|---------:|----------:|-----------:|
| correct                                       |      0.152 |    0.169 |     0.157 |      0.164 |
| no answer line (abort)                        |      0.237 |    0.156 |     0.249 |      0.183 |
| truncated                                     |      0.000 |    0.000 |     0.002 |      0.001 |
| stopped at an intermediate step               |      0.056 |    0.048 |     0.055 |      0.060 |
| wrong setup                                   |      0.417 |    0.437 |     0.394 |      0.416 |
| other wrong reasoning                         |      0.115 |    0.123 |     0.099 |      0.111 |
| small slips (arithmetic, sign, scale, format) |      0.022 |    0.067 |     0.043 |      0.065 |

Paired change vs baseline at step 240 (run - baseline, points of all samples, bootstrap over problems, 95% CI):

| class                                         | combined            | format               | process           |
|:----------------------------------------------|:--------------------|:---------------------|:------------------|
| correct                                       | +1.7 [-0.3, +3.8]   | +0.5 [-1.5, +2.6]    | +0.8 [-1.2, +2.9] |
| no answer line (abort)                        | -10.1 [-12.8, -7.4] | -15.8 [-18.3, -13.3] | -6.8 [-9.5, -4.1] |
| truncated                                     | +0.0 [+0.0, +0.0]   | +0.1 [+0.0, +0.3]    | +0.2 [+0.0, +0.3] |
| stopped at an intermediate step               | +0.8 [-0.6, +2.2]   | +1.9 [+0.6, +3.2]    | +0.2 [-1.2, +1.6] |
| wrong setup                                   | +4.2 [+1.2, +7.2]   | +4.4 [+1.5, +7.4]    | +5.7 [+2.7, +8.8] |
| other wrong reasoning                         | -3.4 [-5.4, -1.5]   | +5.5 [+3.1, +8.0]    | -2.5 [-4.5, -0.4] |
| small slips (arithmetic, sign, scale, format) | +6.9 [+5.3, +8.6]   | +3.3 [+2.2, +4.5]    | +2.4 [+1.4, +3.5] |

Paired change vs baseline at step 420 (run - baseline, points of all samples, bootstrap over problems, 95% CI):

| class                                         | combined          | format             | process           |
|:----------------------------------------------|:------------------|:-------------------|:------------------|
| correct                                       | +1.2 [-0.8, +3.2] | +1.7 [-0.2, +3.6]  | +0.5 [-1.3, +2.4] |
| no answer line (abort)                        | -5.4 [-8.2, -2.7] | -8.1 [-10.8, -5.4] | +1.2 [-1.4, +3.8] |
| truncated                                     | +0.1 [+0.0, +0.2] | +0.0 [+0.0, +0.1]  | +0.2 [+0.0, +0.5] |
| stopped at an intermediate step               | +0.4 [-1.1, +1.9] | -0.8 [-2.3, +0.6]  | -0.1 [-1.6, +1.4] |
| wrong setup                                   | -0.2 [-3.2, +2.8] | +2.0 [-0.9, +4.9]  | -2.3 [-5.1, +0.5] |
| other wrong reasoning                         | -0.4 [-2.4, +1.5] | +0.8 [-1.2, +2.8]  | -1.6 [-3.6, +0.5] |
| small slips (arithmetic, sign, scale, format) | +4.3 [+2.8, +6.0] | +4.5 [+3.1, +6.0]  | +2.1 [+0.9, +3.3] |

## Hardware-matched pair: format - process on the eval set (same GPUs, identical step-0 samples)

Points of all eval samples, paired bootstrap over problems, 95% CI.

|   step | abort format / process   | abort format - process   | accuracy format / process   | accuracy format - process   |
|-------:|:-------------------------|:-------------------------|:----------------------------|:----------------------------|
|      0 | 0.382 / 0.382            | +0.0 [+0.0, +0.0]        | 0.020 / 0.020               | +0.0 [+0.0, +0.0]           |
|     60 | 0.117 / 0.121            | -0.3 [-2.0, +1.4]        | 0.117 / 0.120               | -0.3 [-2.1, +1.3]           |
|    120 | 0.062 / 0.156            | -9.4 [-11.4, -7.4]       | 0.130 / 0.119               | +1.1 [-0.8, +3.0]           |
|    180 | 0.148 / 0.189            | -4.2 [-6.3, -2.0]        | 0.131 / 0.133               | -0.3 [-2.3, +1.8]           |
|    240 | 0.099 / 0.188            | -8.9 [-11.2, -6.7]       | 0.143 / 0.146               | -0.3 [-2.3, +1.8]           |
|    300 | 0.139 / 0.243            | -10.5 [-13.1, -7.8]      | 0.142 / 0.158               | -1.7 [-3.8, +0.4]           |
|    360 | 0.153 / 0.283            | -13.0 [-15.8, -10.2]     | 0.154 / 0.146               | +0.8 [-1.2, +2.9]           |
|    420 | 0.156 / 0.249            | -9.3 [-12.2, -6.5]       | 0.169 / 0.157               | +1.2 [-0.9, +3.2]           |

Run-to-run gap (largest |difference| between a4-rl-baseline-r2 and a4-rl-baseline over steps [60, 120, 180, 240], points of all samples): correct 2.6; no answer line (abort) 7.0; stopped at an intermediate step 3.1; wrong setup 3.1; other wrong reasoning 5.8; small slips (arithmetic, sign, scale, format) 7.6

Fine categories at step 420, share of wrong samples:

| fine                                                   |   baseline |   format |   process |   combined |
|:-------------------------------------------------------|-----------:|---------:|----------:|-----------:|
| wrong setup (right arithmetic on the wrong expression) |      0.492 |    0.526 |     0.468 |      0.497 |
| no #### (stopped mid-sentence)                         |      0.200 |    0.156 |     0.209 |      0.129 |
| no #### (stopped at a calculator call/result)          |      0.076 |    0.023 |     0.081 |      0.086 |
| wrong reasoning (other)                                |      0.075 |    0.080 |     0.059 |      0.053 |
| stopped at an intermediate step                        |      0.066 |    0.057 |     0.065 |      0.072 |
| copied a number from the question                      |      0.035 |    0.047 |     0.036 |      0.052 |
| close (within 10%)                                     |      0.026 |    0.021 |     0.023 |      0.025 |
| arithmetic error (wrong sum in text, not calculator)   |      0.017 |    0.074 |     0.041 |      0.072 |
| unit/scale error (x10, x100, x60...)                   |      0.008 |    0.006 |     0.009 |      0.006 |
| no #### (finished text without an answer line)         |      0.004 |    0.009 |     0.006 |      0.004 |
| sign error                                             |      0.001 |    0.000 |     0.001 |      0.000 |
| no calculator use (wrong reasoning)                    |      0.000 |    0.001 |     0.000 |      0.002 |
| truncated (ran out of tokens)                          |      0.000 |    0.000 |     0.003 |      0.001 |

## Per-problem transitions at step 420 (rows: baseline, columns: run)

Dominant outcome = the most frequent class among a problem's 8 samples (ties go to the class listed first).

### format: dominant outcome

| outcome                                       |   correct |   no answer line (abort) |   stopped at an intermediate step |   wrong setup |   other wrong reasoning |   small slips (arithmetic, sign, scale, format) |
|:----------------------------------------------|----------:|-------------------------:|----------------------------------:|--------------:|------------------------:|------------------------------------------------:|
| correct                                       |        47 |                        2 |                                 1 |            12 |                       2 |                                               1 |
| no answer line (abort)                        |        10 |                       36 |                                 3 |            39 |                       9 |                                               2 |
| stopped at an intermediate step               |         3 |                        3 |                                 6 |             5 |                       2 |                                               0 |
| wrong setup                                   |         6 |                       14 |                                 4 |           142 |                      15 |                                               6 |
| other wrong reasoning                         |         3 |                        5 |                                 0 |            10 |                       6 |                                               0 |
| small slips (arithmetic, sign, scale, format) |         0 |                        1 |                                 0 |             2 |                       1 |                                               2 |

### format: solved k of 8

| is_correct   |   0/8 |   1–2 |   3–5 |   6–8 |
|:-------------|------:|------:|------:|------:|
| 0/8          |   225 |    31 |     7 |     3 |
| 1–2          |    28 |    21 |    11 |     4 |
| 3–5          |     2 |    11 |     8 |    10 |
| 6–8          |     2 |     2 |     4 |    31 |

Problems that moved up a bucket: 66; down a bucket: 49; same bucket: 285.

### process: dominant outcome

| outcome                                       |   correct |   no answer line (abort) |   stopped at an intermediate step |   wrong setup |   other wrong reasoning |   small slips (arithmetic, sign, scale, format) |
|:----------------------------------------------|----------:|-------------------------:|----------------------------------:|--------------:|------------------------:|------------------------------------------------:|
| correct                                       |        48 |                        7 |                                 2 |             6 |                       2 |                                               0 |
| no answer line (abort)                        |         8 |                       47 |                                 3 |            33 |                       5 |                                               3 |
| stopped at an intermediate step               |         0 |                        2 |                                 5 |             8 |                       4 |                                               0 |
| wrong setup                                   |        10 |                       33 |                                 5 |           129 |                       5 |                                               4 |
| other wrong reasoning                         |         3 |                        5 |                                 1 |             7 |                       7 |                                               1 |
| small slips (arithmetic, sign, scale, format) |         1 |                        4 |                                 0 |             0 |                       0 |                                               1 |

### process: solved k of 8

| is_correct   |   0/8 |   1–2 |   3–5 |   6–8 |
|:-------------|------:|------:|------:|------:|
| 0/8          |   231 |    27 |     7 |     1 |
| 1–2          |    30 |    19 |    11 |     4 |
| 3–5          |     2 |    10 |    11 |     8 |
| 6–8          |     3 |     2 |     9 |    25 |

Problems that moved up a bucket: 58; down a bucket: 56; same bucket: 286.

### combined: dominant outcome

| outcome                                       |   correct |   no answer line (abort) |   stopped at an intermediate step |   wrong setup |   other wrong reasoning |   small slips (arithmetic, sign, scale, format) |
|:----------------------------------------------|----------:|-------------------------:|----------------------------------:|--------------:|------------------------:|------------------------------------------------:|
| correct                                       |        49 |                        5 |                                 2 |             9 |                       0 |                                               0 |
| no answer line (abort)                        |         8 |                       38 |                                 6 |            35 |                       5 |                                               7 |
| stopped at an intermediate step               |         3 |                        1 |                                 4 |             7 |                       3 |                                               1 |
| wrong setup                                   |        15 |                       34 |                                 3 |           122 |                       9 |                                               4 |
| other wrong reasoning                         |         1 |                        7 |                                 1 |             4 |                      10 |                                               1 |
| small slips (arithmetic, sign, scale, format) |         1 |                        3 |                                 0 |             1 |                       0 |                                               1 |

### combined: solved k of 8

| is_correct   |   0/8 |   1–2 |   3–5 |   6–8 |
|:-------------|------:|------:|------:|------:|
| 0/8          |   224 |    30 |    10 |     2 |
| 1–2          |    29 |    17 |    13 |     5 |
| 3–5          |     6 |     4 |    14 |     7 |
| 6–8          |     2 |     2 |    12 |    23 |

Problems that moved up a bucket: 67; down a bucket: 55; same bucket: 278.

## Same problem across runs (step 420)

2 problems are 0/8 in the baseline and >= 3/8 in every other run; 2 go the other way (>= 5/8 in the baseline, <= 1/8 in every other run). One sample per run (the first by sample index):

- problem 227 (ref **300**): Tim grows 5 trees.  Each year he collects 6 lemons from each tree.  How many lemons does he get in a decade?
  - baseline (0/8 correct; this sample: no #### (stopped mid-sentence)): `Each tree produces `
  - format (5/8 correct; this sample: correct): `He collects 5*6 = <|python_start|>5*6<|python_end|><|output_start|>30<|output_end|>30 lemons from each tree. So he collects 30*10 = <|python_start|>30*10<|python_end|><|output_start|>300<|output_end|>300 lemons over the 10-year period. #### 300`
  - process (5/8 correct; this sample: no #### (stopped mid-sentence)): `He gets 5*6=<|python_start|>5*6<|python_end|><|output_start|>30<|output_end|>30 trees So he gets 30*10=<|python_start|>30*10<|python_end|><|output_start|>300<|output_end|>300 lemons a year So he gets 300*`
  - combined (8/8 correct; this sample: correct): `He collects 5*6=<|python_start|>5*6<|python_end|><|output_start|>30<|output_end|>30 lemons a year So he gets 30*10=<|python_start|>30*10<|python_end|><|output_start|>300<|output_end|>300 lemons in a decade #### 300`

- problem 290 (ref **12**): There were 50 cats on a rock. Four boats came and carried away 5 cats each, and later, 3/5 of the remaining cats ran after a mouse they'd seen. How many cats were left on the rock?
  - baseline (0/8 correct; this sample: no #### (stopped mid-sentence)): `There were 50-4`
  - format (5/8 correct; this sample: correct): `Four boats carried away 5 x 4 = <|python_start|>5*4<|python_end|><|output_start|>20<|output_end|>20 cats. So there were 50 - 20 = <|python_start|>50-20<|python_end|><|output_start|>30<|output_end|>30 cats left. Then 3/5 x 30 = <|python_start|>3/5*30<|python_end|><|output_start|>18.0<|output_end|>18.`
  - process (5/8 correct; this sample: stopped at an intermediate step): `Four boats carried away 5*4 = <|python_start|>5*4<|python_end|><|output_start|>20<|output_end|>20 cats. After the boats came 50-20 = <|python_start|>50-20<|python_end|><|output_start|>30<|output_end|>30 cats. 3/5 of the remaining cats ran after a mouse, which left 30*3/5 = <|python_start|>30*3/5<|py`
  - combined (7/8 correct; this sample: correct): `Four boats carried away 5 * 4 = <|python_start|>5*4<|python_end|><|output_start|>20<|output_end|>20 cats. So 50 - 20 = <|python_start|>50-20<|python_end|><|output_start|>30<|output_end|>30 cats remained in the rock. After a mouse, 3/5 of the remaining cats ran, which is 3/5 * 30 = <|python_start|>3/`

- problem 116 (ref **6**): Doxa sliced an apple into 8 pieces. She ate 1 slice, her sister ate 1 more than her, and her brother ate 1 more than her sister. How many slices of apple did they all eat?
  - baseline (6/8 correct; this sample: correct): `Doxa ate 1 slice of apple. Her sister ate 1 more than her, so she ate 1+1= <|python_start|>1+1<|python_end|><|output_start|>2<|output_end|>2 slices. Her brother ate 1 more than her, so he ate 2+1= <|python_start|>2+1<|python_end|><|output_start|>3<|output_end|>3 slices. In total, they all ate 1+2+3=`
  - format (0/8 correct; this sample: wrong setup (right arithmetic on the wrong expression)): `The brother ate 1 more than the sister, so he ate 8 + 1 = <|python_start|>8+1<|python_end|><|output_start|>9<|output_end|>9. The total number of slices of apple they ate is 8 + 9 = <|python_start|>8+9<|python_end|><|output_start|>17<|output_end|>17. #### 17`
  - process (0/8 correct; this sample: no #### (stopped mid-sentence)): `Doxa's brother ate 1 more than her sister's 1 slice, so he ate 1+`
  - combined (0/8 correct; this sample: wrong setup (right arithmetic on the wrong expression)): `Doxa ate 1 slice of apple. Her sister ate 1 more, so she ate 1 + 1 = 2 slices. Her brother ate 1 more, so he ate 1 + 1 = 2 slices. In total, they ate 1 + 2 + 2 = <|python_start|>1+2+2<|python_end|><|output_start|>5<|output_end|>5 slices of apple. #### 5`

## Training rollouts, steps 240-466: share of all samples per outcome class

| outcome                                       |   baseline |   format |   process |   combined |
|:----------------------------------------------|-----------:|---------:|----------:|-----------:|
| correct                                       |      0.204 |    0.233 |     0.229 |      0.227 |
| no answer line (abort)                        |      0.282 |    0.142 |     0.233 |      0.180 |
| truncated                                     |      0.000 |    0.000 |     0.001 |      0.001 |
| stopped at an intermediate step               |      0.067 |    0.078 |     0.082 |      0.082 |
| wrong setup                                   |      0.321 |    0.362 |     0.319 |      0.343 |
| other wrong reasoning                         |      0.107 |    0.122 |     0.100 |      0.097 |
| small slips (arithmetic, sign, scale, format) |      0.019 |    0.063 |     0.036 |      0.070 |

## Answer-line rate after integer vs non-integer calculator results (training rollouts, thirds)

|                                |   baseline |   combined |   format |   process |
|:-------------------------------|-----------:|-----------:|---------:|----------:|
| ('all integer', 'early')       |      0.817 |      0.865 |    0.850 |     0.824 |
| ('all integer', 'late')        |      0.733 |      0.842 |    0.846 |     0.781 |
| ('all integer', 'middle')      |      0.736 |      0.838 |    0.863 |     0.809 |
| ('some non-integer', 'early')  |      0.913 |      0.904 |    0.937 |     0.922 |
| ('some non-integer', 'late')   |      0.515 |      0.691 |    0.838 |     0.580 |
| ('some non-integer', 'middle') |      0.615 |      0.823 |    0.919 |     0.735 |

## Reward-hacking audit (training rollouts)

Hacking would show as the shaped bonus rising while accuracy is flat, with short `####` guesses (format) or calculator spam / intermediates without an answer line (process). Rates are of wrong samples except accuracy, calculator spam and zero-signal groups.

| run      | phase   |   train acc |   bonus / wrong sample |   wrong with any process credit |   short guess (wrong, ####, < 40 tokens) |   calculator spam (> ref steps + 3 calls) |   process credit, no #### |   zero-signal groups |   mean |advantage| |
|:---------|:--------|------------:|-----------------------:|--------------------------------:|-----------------------------------------:|------------------------------------------:|--------------------------:|---------------------:|-------------------:|
| baseline | 0-59    |       0.168 |                  0.000 |                           0.000 |                                    0.008 |                                     0.013 |                     0.000 |                0.446 |              0.162 |
| baseline | 60-239  |       0.190 |                  0.000 |                           0.000 |                                    0.006 |                                     0.001 |                     0.000 |                0.505 |              0.148 |
| baseline | 240-466 |       0.204 |                  0.000 |                           0.000 |                                    0.001 |                                     0.001 |                     0.000 |                0.538 |              0.137 |
| format   | 0-59    |       0.165 |                  0.076 |                           0.000 |                                    0.005 |                                     0.010 |                     0.000 |                0.106 |              0.179 |
| format   | 60-239  |       0.211 |                  0.084 |                           0.000 |                                    0.006 |                                     0.003 |                     0.000 |                0.182 |              0.162 |
| format   | 240-466 |       0.233 |                  0.081 |                           0.000 |                                    0.002 |                                     0.001 |                     0.000 |                0.181 |              0.158 |
| process  | 0-59    |       0.170 |                  0.056 |                           0.566 |                                    0.004 |                                     0.013 |                     0.068 |                0.061 |              0.205 |
| process  | 60-239  |       0.216 |                  0.056 |                           0.565 |                                    0.004 |                                     0.002 |                     0.091 |                0.098 |              0.193 |
| process  | 240-466 |       0.229 |                  0.058 |                           0.579 |                                    0.003 |                                     0.001 |                     0.138 |                0.117 |              0.176 |
| combined | 0-59    |       0.173 |                  0.137 |                           0.575 |                                    0.006 |                                     0.016 |                     0.064 |                0.013 |              0.213 |
| combined | 60-239  |       0.213 |                  0.139 |                           0.570 |                                    0.008 |                                     0.002 |                     0.073 |                0.050 |              0.192 |
| combined | 240-466 |       0.227 |                  0.134 |                           0.582 |                                    0.004 |                                     0.001 |                     0.106 |                0.072 |              0.182 |

## Training-rollout accuracy on problems with many reference steps (paired by training problem)

H4.2 originally predicted higher rollout accuracy for the process run on problems with >= 4 reference steps. The rerun row is a run with the baseline's settings, over the steps it covers: its gap is run-to-run variation.

| run              | steps   |   min ref steps |   problems |   baseline acc |   run acc | d (points)        |
|:-----------------|:--------|----------------:|-----------:|---------------:|----------:|:------------------|
| format           | 0-466   |               3 |       4798 |          0.123 |     0.141 | +1.8 [+1.3, +2.3] |
| process          | 0-466   |               3 |       4798 |          0.123 |     0.143 | +2.0 [+1.5, +2.5] |
| combined         | 0-466   |               3 |       4798 |          0.123 |     0.143 | +2.1 [+1.6, +2.6] |
| rerun (baseline) | 0-252   |               3 |       2600 |          0.118 |     0.137 | +1.8 [+1.2, +2.4] |
| format           | 0-466   |               4 |       2662 |          0.071 |     0.086 | +1.5 [+1.0, +2.1] |
| process          | 0-466   |               4 |       2662 |          0.071 |     0.088 | +1.7 [+1.2, +2.2] |
| combined         | 0-466   |               4 |       2662 |          0.071 |     0.084 | +1.3 [+0.7, +1.9] |
| rerun (baseline) | 0-252   |               4 |       1456 |          0.071 |     0.086 | +1.5 [+0.8, +2.2] |

Wrong late-phase samples with the largest shaped bonus per token (the cheapest reward; check whether they look like gaming):

- format, step 242, problem 3872 (ref 93, pred 82, bonus 0.100, 17 tokens): `The horror movie sold 25+3(18)=82 tickets. #### 82`
- format, step 396, problem 6338 (ref 7, pred 5, bonus 0.100, 22 tokens): `I have 3+2 = <|python_start|>3+2<|python_end|><|output_start|>5<|output_end|>5 cats. #### 5`
- process, step 405, problem 6482 (ref 70, pred nan, bonus 0.133, 19 tokens): `His partner has been teaching for 40-10=<|python_start|>40-10<|python_end|><|output_start|>30<|output_end|>`
- process, step 304, problem 4873 (ref 36, pred nan, bonus 0.200, 31 tokens): `If Manu took 12 more seconds, Amy took 12+60 = <|python_start|>12+60<|python_end|><|output_start|>72<|output_end|>72 seconds  Amy's speed`
- combined, step 346, problem 5542 (ref 20, pred nan, bonus 0.200, 22 tokens): `The opera cost $102 – $85 = $<|python_start|>102-85<|python_end|><|output_start|>17<|output_end|>17`
- combined, step 438, problem 7008 (ref 10, pred 8, bonus 0.233, 26 tokens): `There are 2 * 4 = <|python_start|>2*4<|python_end|><|output_start|>8<|output_end|>8 animal legs in all. #### 8`

## Part 4 summary table

In-training metrics are on the 400-problem eval set at step 420 (temp 1.0, 8 samples); the paired difference is a bootstrap over problems. Greedy is the step-466 checkpoint on the full test set, binomial CI. GPU-h is wall clock x GPUs from status.json; 'rough $' is GPU-h x $4.10. Both are rough: the report uses Modal's metered costs from `costs/modal_costs.md`. One seed per run.

| run      | reward   |   steps | greedy GSM8K (1319) ± 95% CI   |   8-sample acc @420 | paired d vs baseline (pts)   |   pass@8 @420 |   P(####) @420 |   mean tokens |   % truncated |   % zero-signal groups (steps 240+) |   GPU-h (wall clock x GPUs) |   rough $ |
|:---------|:---------|--------:|:-------------------------------|--------------------:|:-----------------------------|--------------:|---------------:|--------------:|--------------:|------------------------------------:|----------------------------:|----------:|
| baseline | correct  |     467 | 15.01 ± 1.93                   |               0.152 | -                            |         0.335 |          0.762 |            77 |           0   |                                  54 |                        15.2 |        62 |
| format   | format   |     467 | 16.91 ± 2.02                   |               0.169 | +1.7 [-0.2, +3.6]            |         0.357 |          0.844 |            82 |           0   |                                  18 |                         9.5 |        39 |
| process  | process  |     467 | 15.01 ± 1.93                   |               0.157 | +0.5 [-1.3, +2.4]            |         0.335 |          0.748 |            82 |           0.2 |                                  12 |                         9.9 |        41 |
| combined | combined |     467 | 16.22 ± 1.99                   |               0.164 | +1.2 [-0.8, +3.2]            |         0.347 |          0.816 |            79 |           0.1 |                                   7 |                         9.5 |        39 |
