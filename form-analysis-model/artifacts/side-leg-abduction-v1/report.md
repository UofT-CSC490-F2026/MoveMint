# side_leg_raise form model

Logistic on 5 inputs, each the rep minus the median of the person's 3 reference reps. Synthetic weight 0.2. 9 people; test people: rehab24:1, rehab24:4, rehab24:6, rehab24:8.

Coefficients (per standard deviation): leg_height_drop_deg -0.41, knee_bend_deg +0.24, leg_forward_shift_deg -0.27, hip_hike_shift -0.10, leg_side_lean_shift_deg +1.20

### Leave one person out (all people)

- Real incorrect reps caught: 67/83
- Real correct reps flagged (false alarms): 22/82

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| hip_hike | 156 | 53 | 6 |
| knee_bent | 159 | 54 | 14 |
| leg_forward | 116 | 31 | 0 |
| too_low | 133 | 25 | 6 |
| trunk_lean | 158 | 122 | 113 |

### Held-out test people (model fitted on train_pool)

- Real incorrect reps caught: 31/38
- Real correct reps flagged (false alarms): 11/33

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| hip_hike | 64 | 24 | 0 |
| knee_bent | 62 | 29 | 3 |
| leg_forward | 59 | 14 | 1 |
| too_low | 58 | 13 | 3 |
| trunk_lean | 66 | 57 | 51 |

### Interpretation limits

The unconstrained classifier fitted negative coefficients for leg_height_drop_deg, leg_forward_shift_deg, hip_hike_shift. These inputs therefore do not follow their intended fault direction in the fitted decision rule. Cause names are experimental; the synthetic cause counts above measure their limitations. Real data has binary labels only.
