# shoulder_abduction form model

Logistic on 5 inputs, each the rep minus the median of the person's 3 reference reps. Synthetic weight 0.2. 18 people; test people: rehab24:3, rehab24:5, ui-prmd:s02, ui-prmd:s03. Gold run exercise-gold-shoulder-abduction-s3 (exercise_measurements_v4).

Coefficients (per standard deviation): height_drop_deg +1.35, elbow_bend_deg +0.41, arm_forward_deg +0.66, shoulder_hike_shift +0.39, side_lean_shift_deg +0.99

### Leave one person out (14 train_pool people)

- Real incorrect reps caught: 79/110
- Real correct reps flagged (false alarms): 14/76

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| arm_forward | 126 | 114 | 112 |
| elbow_bent | 126 | 98 | 86 |
| shrug | 126 | 57 | 38 |
| too_low | 126 | 118 | 117 |
| trunk_lean | 126 | 117 | 98 |

### Held-out test people (model fitted on train_pool)

- Real incorrect reps caught: 24/31
- Real correct reps flagged (false alarms): 7/20

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| arm_forward | 32 | 25 | 24 |
| elbow_bent | 32 | 31 | 30 |
| shrug | 32 | 16 | 8 |
| too_low | 32 | 32 | 32 |
| trunk_lean | 32 | 31 | 30 |
