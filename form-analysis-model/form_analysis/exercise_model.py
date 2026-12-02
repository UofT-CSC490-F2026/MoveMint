"""Separate per-exercise form models for shoulder and side-leg abduction.

Same recipe as the sit-to-stand default: each rep is compared with the person's 3
reference reps (the median of each measurement), and a logistic model on those
person-relative values says whether the rep differs in a way that matters. Real labelled
reps train it, plus synthetic faults (data_pipeline/synthetic_arm) at a fixed share of the
incorrect-class weight. The reported cause is the fault whose input pushed the score up most.

Each recipe lists the exercise gold feature sets (feature_set_version) its input columns
mean the same thing in; the model records the one it was trained on. Reps without a
label are never training or test data. Nothing here imports the sit-to-stand FormModel.
"""

from dataclasses import dataclass, field
import math

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

REFERENCE_REPS = 3

# Per exercise: (input name, gold column, sign). input = sign * (rep - reference median), so a
# larger input always means "further from the references in the faulty direction".
RECIPES = {
    "side_leg_raise": {
        "inputs": (
            ("leg_height_drop_deg", "leg_peak_abduction_deg", -1.0),
            ("knee_bend_deg", "leg_knee_min_deg", -1.0),
            ("leg_forward_shift_deg", "leg_forward_deg", 1.0),
            ("hip_hike_shift", "leg_hip_hike_norm", 1.0),
            ("leg_side_lean_shift_deg", "leg_trunk_side_lean_deg", 1.0),
        ),
        "causes": {"leg_height_drop_deg": "too_low", "knee_bend_deg": "knee_bent",
                   "leg_forward_shift_deg": "leg_forward", "hip_hike_shift": "hip_hike",
                   "leg_side_lean_shift_deg": "trunk_lean"},
        "synthetic_weight": 0.2,
        "C": 1.0,
        "gold_versions": ("exercise_measurements_v4",),  # leg columns arrived in v4
    },
    "shoulder_abduction": {
        "inputs": (
            ("height_drop_deg", "arm_peak_elevation_deg", -1.0),
            ("elbow_bend_deg", "arm_elbow_min_deg", -1.0),
            ("arm_forward_deg", "arm_plane_deg", 1.0),
            ("shoulder_hike_shift", "arm_shoulder_hike_norm", 1.0),
            ("side_lean_shift_deg", "arm_trunk_side_lean_deg", 1.0),
        ),
        # which input names each fault; the app turns the cause into one cue
        "causes": {
            "height_drop_deg": "too_low", "elbow_bend_deg": "elbow_bent", "arm_forward_deg": "arm_forward",
            "shoulder_hike_shift": "shrug", "side_lean_shift_deg": "trunk_lean",
        },
        # 0.2: on UI-PRMD m07 leave-one-person-out, 0.3 raised real false alarms from 1/70 to 7/70.
        # That CV included the test people; re-check on train_pool-only CV at the next retrain.
        "synthetic_weight": 0.2,
        "C": 1.0,
        # arm columns arrived in v2 and are unchanged since
        "gold_versions": ("exercise_measurements_v2", "exercise_measurements_v3", "exercise_measurements_v4"),
        # REHAB24 Ex1 "incorrect" reps are too high or too low and its correct reps vary about +-15 deg in
        # height, so its incorrect label can't teach these inputs: keep only its correct reps (references,
        # correct training reps) and leave out its incorrect and synthetic reps.
        "correct_only_sources": ("rehab24",),
        # Raising higher than the references is fine, not "extra correct": unclipped, a high raise
        # (negative height_drop, coef ~3.3 per sd) outweighed a bent elbow and passed the rep.
        "floor_zero_inputs": ("height_drop_deg",),
        # heuristic checks that can fail a rep the model passed, at a stricter score than the cue
        # threshold (0.35). Real-only training learns no elbow weight (UI-PRMD faults are mostly height
        # and lean); 0.5 is ~15 deg more bend than the references and cued 0/70 UI-PRMD correct reps.
        "heuristic_overrides": {"elbow_bent": 0.5},
    },
}


def check_gold_version(exercise_id, feature_set_version):
    """Refuse gold whose feature set this recipe's input columns were not written for."""
    accepted = RECIPES[exercise_id]["gold_versions"]
    if feature_set_version not in accepted:
        raise ValueError(f"{exercise_id} trains on exercise gold {', '.join(accepted)}; "
                         f"this gold is {feature_set_version}")
    return feature_set_version


def input_names(exercise_id):
    return tuple(name for name, _, _ in RECIPES[exercise_id]["inputs"])


def reference_medians(references, exercise_id):
    """Median of each gold measurement over the reference reps."""
    columns = [column for _, column, _ in RECIPES[exercise_id]["inputs"]]
    frame = pd.DataFrame(list(references))
    if len(frame) < REFERENCE_REPS or frame[columns].isna().any().any():
        raise ValueError(f"need {REFERENCE_REPS} reference reps with every measurement")
    return {column: float(frame[column].median()) for column in columns}


def relative_inputs(rep, medians, exercise_id, floor_zero=None):
    """The model's inputs for one rep (dict of gold measurements) against reference medians.

    Inputs named in floor_zero (default: the recipe's floor_zero_inputs) are clipped at 0, so only
    the faulty direction counts.
    """
    floor_zero = RECIPES[exercise_id].get("floor_zero_inputs", ()) if floor_zero is None else floor_zero
    values = {}
    for name, column, sign in RECIPES[exercise_id]["inputs"]:
        value = rep.get(column)
        if value is None or not math.isfinite(value):
            values[name] = None
            continue
        values[name] = sign * (value - medians[column])
        if name in floor_zero:
            values[name] = max(values[name], 0.0)
    return values


def split_references(rows):
    """(references, others) per person: references are each person's first REFERENCE_REPS correct reps.

    Stands in for the supervised setup session in which a person records good reps.
    """
    frame = rows.sort_values(["participant_id", "recording_id", "rep_index"], na_position="first")
    real = frame[frame.label_source.fillna("dataset") != "synthetic"]
    references = (real[(real.label_correct == True) & real.is_usable]  # noqa: E712
                  .groupby("participant_id", group_keys=False).head(REFERENCE_REPS))
    return references, frame.drop(index=references.index, errors="ignore")


def build_table(rows, exercise_id, floor_zero=None):
    """Relative inputs for every labelled, non-reference usable rep (real and synthetic) that has references.

    An unlabelled rep is left out: a null label is unknown, not incorrect. So are the incorrect and
    synthetic reps of a recipe's correct_only_sources. floor_zero (default: the recipe's) is passed
    to relative_inputs, so an older model can be scored with the clipping it was trained with.
    """
    rows = rows[(rows.exercise_id == exercise_id) & rows.is_usable & rows.label_correct.notna()].copy()
    correct_only = RECIPES[exercise_id].get("correct_only_sources", ())
    if correct_only and "source_dataset" in rows:
        rows = rows[~(rows.source_dataset.isin(correct_only) & (rows.label_correct == False))]  # noqa: E712
    references, others = split_references(rows)
    names = input_names(exercise_id)
    out = []
    for person, refs in references.groupby("participant_id"):
        if len(refs) < REFERENCE_REPS:
            continue
        medians = reference_medians(refs.to_dict("records"), exercise_id)
        for rep in others[others.participant_id == person].to_dict("records"):
            values = relative_inputs(rep, medians, exercise_id, floor_zero=floor_zero)
            if any(values[n] is None for n in names):
                continue
            out.append({"participant_id": person, "recording_id": rep["recording_id"], "rep_index": rep.get("rep_index"),
                        "label_correct": bool(rep["label_correct"]),
                        "synthetic": rep.get("label_source") == "synthetic",
                        "synthetic_fault": rep.get("synthetic_fault"), **values})
    return pd.DataFrame(out)


def sample_weights(table, synthetic_weight):
    """Balanced real classes; synthetic reps get `synthetic_weight` of the incorrect-class weight."""
    real = ~table.synthetic
    n_correct = int((real & table.label_correct).sum())
    n_incorrect = int((real & ~table.label_correct).sum())
    n_synthetic = int(table.synthetic.sum())
    if n_correct == 0 or n_incorrect == 0:
        raise ValueError("training needs real correct and incorrect reps")
    weights = np.where(table.label_correct, 0.5 / n_correct, 0.5 / n_incorrect)
    if n_synthetic:
        real_incorrect_total = 0.5
        share = synthetic_weight / (1 - synthetic_weight)
        weights = np.where(table.synthetic, share * real_incorrect_total / n_synthetic, weights)
    return weights * len(table)


@dataclass
class ExerciseFormModel:
    exercise_id: str
    inputs: tuple
    pipeline: Pipeline
    threshold: float = 0.5
    input_version: str = None  # the exercise gold feature_set_version it was trained on
    recipe: dict = field(default_factory=dict)

    def contributions(self, values):
        scaler, logistic = self.pipeline.named_steps["scale"], self.pipeline.named_steps["logistic"]
        x = (np.array([values[n] for n in self.inputs], dtype=float) - scaler.mean_) / scaler.scale_
        return dict(zip(self.inputs, x * logistic.coef_[0]))

    def predict(self, rep, references):
        """{'incorrect', 'probability', 'cause', 'inputs'} for one rep given 3+ reference reps."""
        # an artifact applies the clipping it was trained with (older ones have none)
        values = relative_inputs(rep, reference_medians(references, self.exercise_id), self.exercise_id,
                                 floor_zero=tuple(self.recipe.get("floor_zero_inputs", ())))
        if any(values[n] is None for n in self.inputs):
            return {"incorrect": None, "probability": None, "cause": None, "inputs": values}
        x = pd.DataFrame([values])[list(self.inputs)]
        probability = float(self.pipeline.predict_proba(x)[0, 1])
        incorrect = probability >= self.threshold
        cause = None
        if incorrect:
            top, push = max(self.contributions(values).items(), key=lambda item: item[1])
            cause = RECIPES[self.exercise_id]["causes"][top] if push > 0 else None
        return {"incorrect": incorrect, "probability": probability, "cause": cause, "inputs": values}


def fit(table, exercise_id, *, input_version, synthetic_weight=None, seed=490):
    recipe = RECIPES[exercise_id]
    check_gold_version(exercise_id, input_version)
    weight = recipe["synthetic_weight"] if synthetic_weight is None else synthetic_weight
    names = input_names(exercise_id)
    pipeline = Pipeline([("scale", StandardScaler()),
                         ("logistic", LogisticRegression(C=recipe["C"], max_iter=2000, random_state=seed))])
    pipeline.fit(table[list(names)], ~table.label_correct, logistic__sample_weight=sample_weights(table, weight))
    return ExerciseFormModel(exercise_id, names, pipeline, input_version=input_version,
                             recipe={"synthetic_weight": weight, "C": recipe["C"], "reference_reps": REFERENCE_REPS,
                                     "floor_zero_inputs": list(recipe.get("floor_zero_inputs", ()))})


def cause_of(model, row):
    top, push = max(model.contributions(row).items(), key=lambda item: item[1])
    return RECIPES[model.exercise_id]["causes"][top] if push > 0 else None


def evaluate(model, table):
    """Counts on real reps and on synthetic reps (caught, right cause)."""
    if table.empty:
        return {}
    names = list(model.inputs)
    scores = model.pipeline.predict_proba(table[names])[:, 1]
    flagged = scores >= model.threshold
    real, synth = ~table.synthetic.values, table.synthetic.values
    correct, incorrect = real & table.label_correct.values, real & ~table.label_correct.values
    out = {"real_correct": int(correct.sum()), "false_alarms": int((flagged & correct).sum()),
           "real_incorrect": int(incorrect.sum()), "caught": int((flagged & incorrect).sum())}
    by_fault = {}
    for fault in sorted(table.synthetic_fault[synth].dropna().unique()):
        mask = synth & (table.synthetic_fault.values == fault)
        caught = mask & flagged
        right = sum(cause_of(model, row) == fault for row in table[caught].to_dict("records"))
        by_fault[fault] = {"n": int(mask.sum()), "caught": int(caught.sum()), "right_cause": int(right)}
    out["synthetic"] = by_fault
    return out


def add_counts(total, part):
    for key, value in part.items():
        if isinstance(value, dict):
            add_counts(total.setdefault(key, {}), value)
        else:
            total[key] = total.get(key, 0) + value
    return total


def partition_table(table, splits, exercise_id):
    """Require a complete, exercise-scoped frozen split before any fitting or CV."""
    from data_pipeline.exercise_gold import SPLIT_VERSION

    required = {"exercise_id", "participant_id", "split_role", "split_version", "cv_fold"}
    if not required <= set(splits):
        raise ValueError("Rebuild exercise gold with seeded splits and CV folds before training")
    selected = splits[splits.exercise_id == exercise_id].copy()
    if selected.empty or selected.participant_id.duplicated().any():
        raise ValueError("Missing or duplicate exercise participant splits")
    if set(selected.split_version) != {SPLIT_VERSION} or not set(selected.split_role) <= {"train_pool", "test"}:
        raise ValueError("Unsupported exercise split version or role")
    pool = selected[selected.split_role == "train_pool"]
    held = selected[selected.split_role == "test"]
    if (pool.cv_fold.isna().any() or pool.cv_fold.duplicated().any() or
            any(v < 0 or int(v) != v for v in pool.cv_fold) or held.cv_fold.notna().any()):
        raise ValueError("Train-pool participants need unique nonnegative CV folds; test participants have none")
    if not set(table.participant_id) <= set(selected.participant_id):
        raise ValueError("Every training participant must have an explicit exercise split")
    train = table[table.participant_id.isin(pool.participant_id)].copy()
    test = table[table.participant_id.isin(held.participant_id)].copy()
    if train.participant_id.nunique() < 2 or test.empty:
        raise ValueError("Training requires at least two train-pool participants and a nonempty held-out test set")
    train["cv_fold"] = train.participant_id.map(pool.set_index("participant_id").cv_fold).astype(int)
    return train, test


def leave_one_person_out(table, exercise_id, **kwargs):
    """Fit without each real person (and the synthetic reps made from them); score that person."""
    total, rows = {}, []
    for person in sorted(table.participant_id.unique()):
        held = table.participant_id == person
        model = fit(table[~held], exercise_id, **kwargs)
        counts = evaluate(model, table[held])
        fold = {"cv_fold": int(table.loc[held, "cv_fold"].iloc[0])} if "cv_fold" in table else {}
        rows.append({"participant_id": person, **fold, **{k: v for k, v in counts.items() if k != "synthetic"}})
        add_counts(total, counts)
    return total, pd.DataFrame(rows)
