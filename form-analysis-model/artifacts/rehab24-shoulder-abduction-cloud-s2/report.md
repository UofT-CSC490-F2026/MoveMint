# shoulder_abduction form model

Logistic on 5 inputs, each the rep minus the median of the person's 3 reference reps. Synthetic weight 0.2. 8 people; test people: rehab24:3, rehab24:5. Gold run exercise-gold-rehab24-s2 (exercise_measurements_v4).

Coefficients (per standard deviation): height_drop_deg +0.17, elbow_bend_deg +1.61, arm_forward_deg +0.11, shoulder_hike_shift +0.92, side_lean_shift_deg -0.32

### Leave one person out (6 train_pool people)

- Real incorrect reps caught: 13/30
- Real correct reps flagged (false alarms): 8/20

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| arm_forward | 14 | 6 | 4 |
| elbow_bent | 14 | 12 | 12 |
| shrug | 14 | 8 | 6 |
| too_low | 14 | 6 | 4 |
| trunk_lean | 14 | 10 | 0 |

### Held-out test people (model fitted on train_pool)

- Real incorrect reps caught: 11/11
- Real correct reps flagged (false alarms): 5/6

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| arm_forward | 4 | 2 | 0 |
| elbow_bent | 4 | 4 | 4 |
| shrug | 4 | 4 | 2 |
| too_low | 4 | 2 | 0 |
| trunk_lean | 4 | 4 | 0 |

### Interpretation limits

The unconstrained classifier fitted negative coefficients for side_lean_shift_deg. These inputs therefore do not follow their intended fault direction in the fitted decision rule. Cause names are experimental; the synthetic cause counts above measure their limitations. Real data has binary labels only.
