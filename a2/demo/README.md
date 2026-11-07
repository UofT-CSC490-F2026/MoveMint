# Capture demo (React + Python backend)

A demo of the app's capture path: the browser runs MediaPipe pose (`@mediapipe/tasks-vision` 1.1.1,
same release as the Python `mediapipe==1.1.1`), posts landmarks only (no video), and the backend runs
the frontend pipeline (`a2/pipelines/frontend.py`): land → silver → inference gold.

```powershell
python -m a2.demo.server                 # backend on http://127.0.0.1:8490
cd a2/demo/frontend && npm install && npm run dev   # app on http://localhost:5173 (proxies /api)
```

Open http://localhost:5173 in Chrome or Edge, then:
1. **Start camera**. The model loads from Google's CDN, so the first load needs internet.
2. **Start session**. A 5 s countdown starts. Stand facing the camera with your whole body in view.
3. Stand still for the 3 s **calibration**.
4. Do the sit-to-stands. Sit fully down and stand fully up each time.
5. Press **Stop & upload**.

The results panel shows each stage: silver frame counts, calibration status and tilt, and the
auto-segmented reps with their features and baseline ratios. It also shows a rough live rep count
from the browser for comparison.

Outputs go to the `FRONTEND_*` locations in `a2/envs/.env.configs.local` (`a2/data/frontend/`, Git-ignored).
Each response is also saved to `a2/data/frontend/debug/<session_id>.json`. **Download last payload**
saves the exact JSON that was posted, so a session can be replayed with
`python -m a2.pipelines.frontend run <file>`.

The backend uses the standard library only, so it needs no extra dependencies. Each upload reprocesses
all landed sessions for that participant ID, so their baseline is always their first 3 usable reps
across sessions. The response describes only the new session.
