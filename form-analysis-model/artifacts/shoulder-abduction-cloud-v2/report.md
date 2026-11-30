# shoulder_abduction form model

Logistic on 5 inputs, each the rep minus the median of the person's 3 reference reps. Synthetic weight 0.2. 18 people; test people: rehab24:3, rehab24:5, ui-prmd:s02, ui-prmd:s03. Gold run exercise-gold-shoulder-abduction-s3 (exercise_measurements_v4).

Coefficients (per standard deviation): height_drop_deg +3.29, elbow_bend_deg +0.93, arm_forward_deg +1.30, shoulder_hike_shift +0.98, side_lean_shift_deg +2.97

### Leave one person out (14 train_pool people)

- Real incorrect reps caught: 73/80
- Real correct reps flagged (false alarms): 4/76

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| arm_forward | 112 | 76 | 73 |
| elbow_bent | 112 | 55 | 49 |
| shrug | 112 | 25 | 20 |
| too_low | 112 | 109 | 109 |
| trunk_lean | 112 | 106 | 94 |

### Held-out test people (model fitted on train_pool)

- Real incorrect reps caught: 20/20
- Real correct reps flagged (false alarms): 4/20

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| arm_forward | 28 | 10 | 10 |
| elbow_bent | 28 | 20 | 20 |
| shrug | 28 | 7 | 3 |
| too_low | 28 | 28 | 28 |
| trunk_lean | 28 | 28 | 28 |
