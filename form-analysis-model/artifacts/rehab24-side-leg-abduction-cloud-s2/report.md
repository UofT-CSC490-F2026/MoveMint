# side_leg_raise form model

Logistic on 5 inputs, each the rep minus the median of the person's 3 reference reps. Synthetic weight 0.2. 9 people; test people: rehab24:3, rehab24:5. Gold run exercise-gold-rehab24-s2 (exercise_measurements_v4).

Coefficients (per standard deviation): leg_height_drop_deg -0.80, knee_bend_deg +0.27, leg_forward_shift_deg +0.23, hip_hike_shift -0.21, leg_side_lean_shift_deg +1.11

### Leave one person out (7 train_pool people)

- Real incorrect reps caught: 46/58
- Real correct reps flagged (false alarms): 17/67

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| hip_hike | 126 | 34 | 0 |
| knee_bent | 129 | 44 | 13 |
| leg_forward | 93 | 23 | 1 |
| too_low | 103 | 20 | 6 |
| trunk_lean | 130 | 98 | 87 |

### Held-out test people (model fitted on train_pool)

- Real incorrect reps caught: 21/25
- Real correct reps flagged (false alarms): 2/15

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| hip_hike | 30 | 4 | 0 |
| knee_bent | 30 | 9 | 7 |
| leg_forward | 23 | 4 | 1 |
| too_low | 30 | 2 | 0 |
| trunk_lean | 28 | 23 | 21 |

### Interpretation limits

The unconstrained classifier fitted negative coefficients for leg_height_drop_deg, hip_hike_shift. These inputs therefore do not follow their intended fault direction in the fitted decision rule. Cause names are experimental; the synthetic cause counts above measure their limitations. Real data has binary labels only.
