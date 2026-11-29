# shoulder_abduction form model

Logistic on 5 inputs, each the rep minus the median of the person's 3 reference reps. Synthetic weight 0.2. 10 people; test people: ui-prmd:s01, ui-prmd:s02, ui-prmd:s10.

Coefficients (per standard deviation): height_drop_deg +3.83, elbow_bend_deg +2.02, arm_forward_deg +1.65, shoulder_hike_shift +1.47, side_lean_shift_deg +3.11

### Leave one person out (all people)

- Real incorrect reps caught: 93/100
- Real correct reps flagged (false alarms): 1/70

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| arm_forward | 140 | 88 | 87 |
| elbow_bent | 140 | 106 | 99 |
| shrug | 140 | 25 | 19 |
| too_low | 140 | 138 | 138 |
| trunk_lean | 140 | 135 | 131 |

### Held-out test people (model fitted on train_pool)

- Real incorrect reps caught: 27/30
- Real correct reps flagged (false alarms): 1/21

| Synthetic fault | Reps | Caught | Right cause |
|---|---|---|---|
| arm_forward | 42 | 24 | 24 |
| elbow_bent | 42 | 36 | 33 |
| shrug | 42 | 14 | 12 |
| too_low | 42 | 40 | 40 |
| trunk_lean | 42 | 42 | 42 |
