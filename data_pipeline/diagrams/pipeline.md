# Data pipeline

How raw exercise recordings become a trained model that judges whether a sit-to-stand rep
was done correctly, and how the app's webcam sessions reach the same format. Dashed boxes
and arrows are planned and not built yet. Regenerate the SVG with `./render.sh`.

```mermaid
%%{init: {"flowchart": {"curve": "basis", "nodeSpacing": 30, "rankSpacing": 45, "wrappingWidth": 260}}}%%
flowchart TB
  subgraph S1["① Collect raw data · yt-dlp, manifest JSON"]
    direction LR
    clinical["<b>Clinical dataset</b><br/>UI-PRMD, Kinect depth sensor<br/>reps already split and labelled"]
    video["<b>Exercise videos</b><br/>older adults on YouTube<br/>+ reviewer notes: clip times,<br/>reps, labels, camera angle"]
  end

  subgraph S2["② Convert every source to one standard format · PyAV, MediaPipe, numpy"]
    direction LR
    sensor["<b>Sensor data</b><br/>map sensor joints to the<br/>MediaPipe body points"]
    pose["<b>Video</b><br/>run MediaPipe pose estimation,<br/>keep only the exerciser"]
    tracking["Pick the right person when<br/>several people are visible"]:::planned
    common["<b>Same rules for every source</b><br/>metres, centred on the hips,<br/>missing joints left empty"]
    gate1{"Quality check<br/>passes?"}
  end

  subgraph S3["③ Standard pose data · silver · PyArrow / Parquet"]
    direction LR
    rec[("<b>Recordings</b><br/>who, which exercise,<br/>camera angle")]
    frames[("<b>Pose frames</b><br/>body-point positions<br/>for every frame")]
    reps[("<b>Reps</b><br/>start, end,<br/>correct or not")]
  end

  subgraph S4["④ Turn each rep into training data · gold · numpy / scipy, Parquet"]
    direction LR
    marked{"Reps<br/>marked?"}
    autoseg["Find reps automatically<br/>from the knee angle"]:::planned
    measure["<b>Measure each rep</b><br/>knee and hip angles, trunk lean,<br/>speed, left–right symmetry"]
    personal["<b>Compare to the person</b><br/>vs. their own first 3 reps<br/><i>(training instead uses up to 3 other<br/>correct reps, same camera view first)</i>"]
    split["<b>Assign people</b><br/>training or test,<br/>never both"]
    gate2{"Quality check<br/>passes?"}
    goldout[("<b>Training tables</b><br/>rep measurements, personal<br/>baselines, train/test roles")]
  end

  subgraph S5["⑤ Train, evaluate, register, export · scikit-learn, LightGBM"]
    direction LR
    train["<b>Train and compare</b><br/>simple rules, logistic regression,<br/>LightGBM; leave one person out"]
    test["<b>Final test once</b><br/>on people never<br/>seen in training"]
    out[("<b>Predictions + report</b><br/>accuracy per person,<br/>why reps were flagged")]
    evalgate["<b>Eval gate</b> vs frozen baseline<br/>pass: CV balanced accuracy drop ≤ 0.02,<br/>no rise in senior false alarms"]
    registry[("<b>Registry</b><br/>model + card;<br/>candidate / registered / rejected")]
    export["<b>Export JSON</b><br/>for the app"]
  end

  subgraph S6["⑥ App sessions · React / Vite, MediaPipe Tasks in the browser, Python backend"]
    direction LR
    browser["<b>Browser pose estimation</b><br/>MediaPipe on the webcam"]
    post["<b>Landmarks-only upload</b><br/>video never leaves the device"]
    landing[("<b>Landing JSON</b><br/>one file per session,<br/>stored as received")]
    appsilver[("<b>Silver</b><br/>same three tables,<br/>no rep labels")]
    calib["<b>Calibration</b><br/>3 s standing still:<br/>camera tilt, framing, visibility"]
    appseg["<b>Find reps automatically</b><br/>from the knee angle"]
    appmeasure["<b>Same feature code</b><br/>as training gold"]
    appgold[("<b>Inference gold</b><br/>rep measurements, calibration,<br/>personal baselines")]
    score["Score each rep with<br/>the exported model"]:::planned
  end

  stop1(["Stop: nothing saved"]):::reject
  skip(["Dataset skipped,<br/>reason logged"]):::reject

  clinical --> sensor
  video --> pose
  pose -.-> tracking
  sensor --> common
  pose --> common
  common --> gate1
  gate1 -- yes --> S3
  gate1 -- no --> stop1

  S3 --> marked
  marked -- no --> skip
  frames -.-> autoseg -.-> measure
  marked -- yes --> measure
  measure --> personal --> split --> gate2
  gate2 -- yes --> goldout --> train
  train --> test --> out --> evalgate
  evalgate -- pass --> registry --> export

  browser --> post --> landing --> appsilver --> calib --> appseg --> appmeasure --> appgold
  appgold -.-> score
  export -.-> score
  score -. "feedback to the user" .-> browser
  appgold -. "physio relabelling" .-> goldout

  classDef default fill:#eef4fb,stroke:#4a78a8,color:#1b2b3a
  classDef planned fill:#f6f6f6,stroke:#999,stroke-dasharray:5 5,color:#666
  classDef reject fill:#fbeeee,stroke:#b55,color:#5a1d1d
  style S1 fill:#fafafa,stroke:#bbb,color:#333
  style S2 fill:#fafafa,stroke:#bbb,color:#333
  style S3 fill:#fff8e6,stroke:#d4a72c,color:#333
  style S4 fill:#fafafa,stroke:#bbb,color:#333
  style S5 fill:#eef8ee,stroke:#5a9a5a,color:#333
  style S6 fill:#f3eefb,stroke:#7a5aa8,color:#333
```

## Stages in plain words

| Stage | What happens | Why |
|---|---|---|
| ① Collect | A clinical dataset (young adults, Kinect sensor, reps labelled correct or incorrect) and exercise videos of older adults, annotated by a reviewer | The clinical data has real mistakes to learn from; the videos show the people the app is for |
| ② Convert | Every source is turned into the same body-point format, units and orientation. A quality check rejects anything that doesn't fit | Later stages never need to know where data came from, so new datasets plug in without code changes |
| ③ Silver | Three tables: recordings, per-frame body positions, and rep boundaries with labels | One trusted, standard copy of all pose data |
| ④ Gold | Each rep becomes one row of measurements. Each is also compared with the person's own normal movement, and each person is assigned to training or test. Gold's baseline is the person's first 3 usable reps; training compares with up to 3 *other* correct reps of the same person, same camera view first | Models learn from rep-level measurements; keeping people out of both sides makes test results honest |
| ⑤ Models | Several models are compared on people left out one at a time, then tested once on held-out people. The chosen model must pass a gate against the frozen baseline before it is registered and exported as JSON for the app | Shows whether a more complex model is actually better than simple rules, and stops a worse model from reaching the app |
| ⑥ App sessions | The browser runs MediaPipe and uploads only body points. The backend stores each session as received, converts it to silver, checks the camera setup, finds reps automatically and measures them with the same code as training. Scoring with the exported model and physio relabelling are planned | The app's data ends up in the same format the model was trained on; relabelled app reps can later become training data |

## Tools by stage

| Stage | Technology |
|---|---|
| ① Collect | yt-dlp (YouTube download), JSON manifest of reviewer notes |
| ② Convert | PyAV (video decoding), MediaPipe Pose Landmarker, numpy (coordinate conversion) |
| ③ Silver | PyArrow, Parquet (zstd) |
| ④ Gold | numpy, scipy (smoothing, angles), PyArrow / Parquet |
| ⑤ Models | scikit-learn, LightGBM, joblib (saved models), JSON (export) |
| ⑥ App sessions | React + Vite, MediaPipe Tasks (`@mediapipe/tasks-vision`) in the browser, Python standard-library backend |

## Where each stage lives in the code

| Stage | Code |
|---|---|
| ① Collect | `data_pipeline/youtube.py`, `data/sample-raw-data/manifests/youtube.json` |
| ② Convert | `data_pipeline/clinical.py`, `data_pipeline/youtube_pose.py`, `data_pipeline/adapters/`, checks in `data_pipeline/shared/validation.py` |
| ③ Silver | `data/sample-clean-data/<dataset>/`; spec `data-schema.dbml` |
| ④ Gold | `data_pipeline/gold.py`, `data_pipeline/shared/features.py`, `splits.py`; spec `gold_schema.dbml`; training reference in `a2-final:a2/models/reference.py` |
| ⑤ Models | `a2-final:a2/models/train.py`, `eval.py`, `registry.py`, `export.py`; reports in `a2-final:a2/models/reports/`, models in `a2-final:a2/models/registry/` |
| ⑥ App sessions | `data_pipeline/demo/` (React app and backend), `data_pipeline/frontend.py`, `data_pipeline/adapters/frontend.py`, `data_pipeline/shared/calibration.py`, `data_pipeline/shared/segmentation.py`; outputs in `data/frontend/` |
