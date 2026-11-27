"""FittedModel: one fitted model of the ladder, with its input columns and decision threshold.

Kept in its own module so a pickled model (registry ``model.joblib``) loads the same way
whichever entry point saved it.
"""


class FittedModel:
    def __init__(self, name, columns, estimator, threshold):
        self.name, self.columns, self.estimator, self.threshold = name, columns, estimator, threshold

    def predict_proba_correct(self, frame):
        X = frame[list(self.columns)].astype(float)
        if self.name in ("rules_v1", "person_distance"):
            return self.estimator.predict_proba_correct(X)
        return self.estimator.predict_proba(X)[:, 1]

    def explanation(self):
        if self.name == "rules_v1":
            return {"rules": self.estimator.rules}
        if self.name == "person_distance":
            return {"person_distance": self.estimator.explanation()}
        if self.name == "logreg":
            pipeline = self.estimator
            kept = pipeline.named_steps["impute"].get_feature_names_out(list(self.columns))
            coef = pipeline.named_steps["model"].coef_[0]
            return {"standardized_coefficients": dict(zip(map(str, kept), map(float, coef)))}
        return {"gain_importance": dict(zip(self.columns, map(float, self.estimator.booster_.feature_importance("gain"))))}
