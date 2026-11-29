"""Movement geometry, missing-signal safety, and expanded replay integration."""

from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from form_analysis.data import ROOT, FEATURES, prepare_references
from form_analysis.model import FormModel, fit_estimator
from form_analysis.joint_flags import flag_joints
from form_analysis.llm_feedback import collect_findings
from test_form_analysis import synthetic_rows
sys.path.insert(0,str(ROOT))
import numpy as np
from data_pipeline.shared.movement_features import FEATURES as EXTRA, VERSION, compute_movement_features
from data_pipeline.tests.gold_fixtures import pose
from data_pipeline.tests.frontend_fixtures import session_payload
from replay import replay
import joblib


def frames():
    result=[]
    for i in range(121):
        bend=90*(1+np.cos(np.pi*i/120))/2
        points=pose(bend,20*np.sin(np.pi*i/120))
        by_id={p['joint_id']:p for p in points}
        # Real distinct heel/toe points; left heel alone rises in the middle.
        for side,a,h,f in (("left",27,29,31),("right",28,30,32)):
            for j,z in ((h,.05),(f,-.15)):
                pt=dict(by_id[a],joint_id=j,z=by_id[a]['z']+z)
                if side=="left" and j==h:
                    pt['y']-=.06*np.sin(np.pi*i/120)
                points.append(pt)
        result.append({'frame_index':i,'timestamp_ms':i*33,'pose_detected':True,'world_landmarks':points})
    return result


class MovementTests(unittest.TestCase):
    def test_geometry_sides_and_event_times(self):
        rows=frames()
        out=compute_movement_features(rows,0,4000)
        self.assertGreater(out['standing_knee_deg'],170)
        self.assertGreater(out['left_knee_rom_deg'],80)
        self.assertGreater(out['left_heel_rise_norm'],.2)
        self.assertAlmostEqual(out['right_heel_rise_norm'],0,places=6)
        self.assertAlmostEqual(out['left_foot_angle_deg'],0,places=5)
        event=next(e for e in json.loads(out['movement_events_json']) if e['feature']=='left_heel_rise_norm')
        self.assertEqual(event['side'],'left')
        self.assertLess(abs(event['start_ms']-1980),100)
        self.assertTrue(all(0<=e['start_ms']<=e['end_ms']<=4000 for e in json.loads(out['movement_events_json'])))

    def test_occlusion_and_absent_feet_remain_null(self):
        rows=frames()
        for row in rows:
            row['world_landmarks']=[p for p in row['world_landmarks'] if p['joint_id'] not in (29,31)]
        for row in rows[30:50]:
            next(p for p in row['world_landmarks'] if p['joint_id']==25)['visibility']=0
        out=compute_movement_features(rows,0,4000)
        self.assertIsNone(out['left_knee_rom_deg'])
        self.assertIsNone(out['left_heel_rise_norm'])
        self.assertIsNotNone(out['right_knee_rom_deg'])

    def test_translation_invariance_and_bad_timestamps(self):
        rows=frames()
        expected=compute_movement_features(rows,0,4000)
        translated=deepcopy(rows)
        for i,row in enumerate(translated):
            for p in row['world_landmarks']:
                p['x']+=i*.01
                p['y']-=i*.02
                p['z']+=i*.03
        actual=compute_movement_features(translated,0,4000)
        for name in EXTRA:
            if expected[name] is not None:
                self.assertAlmostEqual(actual[name],expected[name],places=5,msg=name)
        rows[1]['timestamp_ms']=0
        with self.assertRaises(ValueError):
            compute_movement_features(rows,0,4000)

    def expanded_model(self,name='boosted_trees'):
        raw=synthetic_rows()
        for feature in EXTRA:
            raw[feature]=np.where(raw.label_correct,1.,4.)
        scored,_=prepare_references(raw)
        inputs=FEATURES+EXTRA
        return FormModel(name,fit_estimator(name,scored,490,features=inputs),input_features=inputs,model_input_version=VERSION)

    def test_expanded_tree_sensitivity_missing_contract_and_side_flags(self):
        model=self.expanded_model()
        raw=synthetic_rows().to_dict('records')[:4]
        rep=raw[-1]
        self.assertEqual(model.predict(rep,raw[:3])['status'],'insufficient_data')
        for row in raw:
            row.update({name:4. for name in EXTRA},movement_feature_version=VERSION)
        pred=model.predict(rep,raw[:3],joint_flag_threshold=0)
        self.assertEqual(pred['status'],'assessed')
        self.assertEqual(pred['joint_flagging_status'],'available')
        self.assertEqual(pred['attribution_method'],'single_feature_replacement')
        # Check actual replacement effect independently from its output wording.
        import pandas as pd
        from form_analysis.data import calibrated_rep
        row=calibrated_rep(rep,raw[:3])
        transformed=model.estimator[:-1].transform(pd.DataFrame([[row[f] for f in model.input_features]],columns=model.input_features))[0]
        for item in pred['evidence']:
            altered=transformed.copy();altered[model.input_features.index(item['feature'])]=0
            p=model.estimator.named_steps['classifier'].predict_proba([altered])[0,1]
            q=pred['probability_correct']
            self.assertAlmostEqual(item['contribution_to_correct_log_odds'],np.log(q/(1-q))-np.log(p/(1-p)))
        evidence=[{'feature':'left_heel_rise_norm','contribution_to_correct_log_odds':-2,'comparison':{
            'direction':'above_reference','observed_value':.3,'reference_value':.1,'signed_difference':.2,
            'absolute_difference':.2,'percent_difference':200.,'unit':'foot lengths','reference_kind':'calibration_median','description':'Measured heel-height change.'}}]
        flags=flag_joints(evidence,predicted_correct=False)
        self.assertEqual(flags['flagged_joint_ids'],[29,31])
        self.assertEqual(flags['flagged_joint_groups'][0]['side'],'left')
        self.assertEqual(len(collect_findings(flags)),1)

    def test_replay_rebuilds_sidecar_and_scores_after_three_references(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            path=root/'payload.json'
            path.write_text(json.dumps(session_payload(n_reps=5)),encoding='utf-8')
            model_path=root/'model.joblib'
            joblib.dump(self.expanded_model(),model_path)
            report=replay([path],root/'replay',model_path)
            self.assertEqual(report['rep_statuses']['calibration_reference'],3)
            self.assertGreater(report['rep_statuses'].get('assessed',0),0)
            result=json.loads((root/'replay/sess-0001.json').read_text())
            assessed=[r for r in result['reps'] if r['assessment']['status']=='assessed']
            self.assertTrue(assessed[0]['movement_events'])
            self.assertIn('left_knee_rom_deg',assessed[0]['assessment']['input_features'])
            self.assertNotIn('llm_feedback',assessed[0]['assessment'])
            exported=json.loads(next((root/'replay/inputs/sess-0001').glob('rep-*.json')).read_text())
            prediction=joblib.load(model_path).predict(exported['rep'],exported['calibration'])
            original=next(r['assessment'] for r in result['reps'] if r['rep_index']==exported['rep']['rep_index'])
            self.assertEqual(prediction['probability_correct'],original['probability_correct'])
            with self.assertRaises(ValueError):
                replay([path],root/'replay',model_path)


if __name__=='__main__':
    unittest.main()
