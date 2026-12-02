# Synthetic faults on 3D body points, and the 32-feature model (2026-11-28)

Dated record. Paths have since moved: `a2/models/augment.py` → `data_pipeline/synthetic.py`,
`a2/pipelines/` → `data_pipeline/`, `a2/data/` → `data/`. The deployed recipe is in the final report.

`a2/models/augment.py` now makes synthetic faults by moving each correct rep's 3D body
points (`--method landmarks`, `synth_v2`, the default) instead of editing angle signals
(`--method signals`, `synth_v1`). Moves are rigid, so bone lengths are kept:

- trunk lean: the upper body rotates forward about the hip midpoint, most at the deepest bend
- too shallow: both thighs rotate about the knees so the knee bend is a fraction of the original
- asymmetry: one thigh rotates so that knee bends less; the pelvis stays rigid

Every feature is then re-measured from the moved points: the gold form features and the
27 movement features. Reps whose tracking would stretch a bone by more than 5% are
skipped (7 of 678 training faults, all too-shallow, from glitchy Kinect frames).
Too-fast faults have no body-point version: they only change duration, which the form
model does not use; the pace rule covers speed.

Measured effect on the form features matches the signal version (median change from
the source rep): too shallow −28° knee range, −27° hip range; trunk lean +20°;
asymmetry +8° knee asymmetry.

## Results

Gold `gold-20261123T214551Z-376181c2` (with movement sidecar for the 32-feature runs),
UI-PRMD + KINECAL, references = first 3 correct reps, logistic. Synthetic rows are
held-out faults made the same way from test people.

| | 5f real (kinecal-v2) | 5f signal faults 0.3 | 5f body-point faults 0.3 | 32f real | 32f body-point 0.1 | 32f body-point 0.3 |
|---|---|---|---|---|---|---|
| UI-PRMD CV balanced accuracy | 0.912 | 0.886 | 0.886 | 0.853 | 0.897 | 0.895 |
| UI-PRMD CV caught / false alarms | 66/80, 0/56 | 66/80, 3/56 | 66/80, 3/56 | 65/80, 6/56 | 75/80, 8/56 | 76/80, 9/56 |
| UI-PRMD test caught / false alarms | 10/20, 0/14 | 12/20, 0/14 | 12/20, 0/14 | 12/20, 0/14 | 12/20, 1/14 | 13/20, 2/14 |
| KINECAL test false alarms | 5.2% | 8.6% | 8.6% | 6.9% | 15.5% | 19.0% |
| Fallers false alarms | 12.5% | 12.5% | 12.5% | 5.0% | 10.0% | 15.0% |
| Synthetic asymmetry caught / right joint | 33% / 26% | 62% / 72% | 61% / 77% | 33% / 10% | 69% / 10% | 78% / 3% |
| Synthetic shallow caught / right joint | 14% / 97% | 82% / 97% | 88% / 97% | 15% / 100% | 78% / 76% | 92% / 38% |
| Synthetic trunk lean caught / right joint | 91% / 91% | 95% / 90% | 96% / 90% | 45% / 75% | 83% / 88% | 90% / 89% |

The 32-feature models catch more real UI-PRMD mistakes but flag roughly 1 in 6 to
1 in 5 normal KINECAL reps, and their joint flags mostly name the wrong body part for
asymmetry and shallow faults, so they cannot drive corrections. The 5-feature model
with body-point faults matches the signal-fault model on real data and is slightly
better on synthetic shallow and asymmetry faults. The app default kept the
signal-fault kinecal-v3 at this point; the next section replaced it.

## Feet and arms (kinecal-v4)

Goal: notice feet set too wide or too narrow, and arms held very differently from the
person's reference reps, with the model rather than separate rules.

New measurements (`movement_v3`): each wrist's median position relative to its shoulder
in the trunk's frame (forward, up, outward; torso lengths). New model inputs
(`form_stance_arm` feature set, `data.py`): `stance_width_shift` = |stance width −
reference median| and `arm_position_shift` = the larger wrist distance from the
reference median position, each minus a tolerance for normal rep-to-rep variation
(0.3 hip widths, 0.35 torso lengths). KINECAL normal reps: stance shift 95th percentile
0.25 hip widths; arm shift 90th percentile 0.34 (fallers 0.84), because Kinect wrist
tracking with crossed arms is noisy.

New body-point faults (`synth_v3`): `stance_wide` (ankles 0.5-1.0 hip widths further
apart; each leg rotates about its hip around the forward axis, so knee bend, bone
lengths and the feet's planted position over the rep are kept), `stance_narrow` (40-70%
of the stance width removed, never below 0.35 hip widths, skipped when the feet are
already closer than 0.8 hip widths), `arm_position` (both arms rotate 60-120° about
the shoulders, forward or outward, alternating by copy). 1338 training faults from 113
source reps; 1368 held-out faults from test people.

| | 5f body-point (3 faults) | 5f + stance + arm, real only | 5f + stance + arm, 6 faults 0.3 (kinecal-v4) | 5f + stance + arm, 6 faults 0.5 | 5f + stance only, 5 faults 0.3 |
|---|---|---|---|---|---|
| UI-PRMD CV caught / false alarms | 66/80, 3/56 | 66/80, 0/56 | 66/80, 2/56 | 66/80, 3/56 | 66/80, 3/56 |
| UI-PRMD test caught / false alarms | 12/20, 0/14 | 11/20, 0/14 | 15/20, 0/14 | 15/20, 0/14 | 15/20, 0/14 |
| KINECAL CV / test false alarms | 10.5% / 8.6% | 1.8% / 3.4% | 10.5% / 8.6% | 10.5% / 13.8% | 7.0% / 8.6% |
| Fallers false alarms | 12.5% | 12.5% | 17.5% | 20.0% | 17.5% |
| Synthetic feet wider / narrower caught | 9% / 9% | 57% / 64% | 100% / 95% | 100% / 96% | 99% / 95% |
| Synthetic arms moved caught | 9% | 3% | 23% | 35% | 10% |
| Synthetic shallow / lean / asymmetry caught | 87% / 96% / 60% | 11% / 84% / 24% | 75% / 97% / 51% | 89% / 97% / 52% | 80% / 95% / 50% |
| Right top cause: stance / arms / asymmetry | - | 95% / 0% / 29% | 91-94% / 34% / 53% | 93-94% / 69% / 40% | 87-91% / 0% / 56% |

A first try without the tolerance (raw distances, arms rotated 45-90°) caught stance
faults equally well but flagged 15.5% of KINECAL test reps; the tolerance removed that.
kinecal-v4 is the app default: same KINECAL false alarms as kinecal-v3, three more real
UI-PRMD test mistakes caught, stance faults caught and named. Arm changes remain weak.

The old arm rule (`arm_checks.py`) used to skip scoring for reps whose hand use differed
from the references, and for every rep when the references disagreed; on the team's
camera logs it skipped all 21 scorable reps of one person (`reference_arm_mismatch`).
Its findings are now observations only and every rep is scored. Replaying the team's
camera logs (39 scorable reps), kinecal-v3 and kinecal-v4 flag the same number of reps;
kinecal-v4 names stance width as the top cause for 4 of them (35-238% wider than the
references). Whether those stances really changed is not verified.
