"""Settings from environment variables, so the same code runs locally and on Lambda."""

from dataclasses import dataclass
import os
from pathlib import Path

from data_pipeline.shared.config import LOCAL_CONFIG

# Matches backend/docker-compose.yml. Lambda gets the real value from its environment.
LOCAL_DATABASE_URL = "postgresql+psycopg://movemint:movemint@localhost:5432/movemint"
DEV_KEYS_DIR = Path(__file__).resolve().parents[1] / ".dev-keys"
AUTH_MODES = ("cognito", "dev")
NOTIFY_MODES = ("off", "log", "aws")
SWITCH = {"on": True, "off": False}
SPEECH_MODES = ("off", "aws")
SPEECH_ENGINES = ("neural", "generative", "standard")


@dataclass(frozen=True)
class Settings:
    database_url: str
    # .env file with FRONTEND_LANDING_URI / FRONTEND_SILVER_URI / FRONTEND_GOLD_URI.
    # Those variables can also be set directly in the environment, which wins over the file.
    frontend_config: Path | None
    # "cognito": verify real Cognito access tokens. "dev": verify tokens from the local stand-in
    # (python -m backend.app.dev_auth). Defaults to cognito so a deploy can never accept dev tokens.
    auth_mode: str = "cognito"
    cognito_region: str | None = None
    cognito_user_pool_id: str | None = None
    cognito_app_client_id: str | None = None
    # Cognito's public signing keys, bundled with the app so Lambda in the VPC needn't fetch them.
    # Unset: fetched once from Cognito's .well-known/jwks.json URL and cached.
    cognito_jwks_file: Path | None = None
    dev_keys_dir: Path = DEV_KEYS_DIR
    # When set, every request must carry this value in the X-Origin-Secret header. CloudFront adds it,
    # so a public Lambda function URL only answers requests that came through CloudFront.
    origin_secret: str | None = None
    # "I feel unwell" alerts (notify.py): off = recorded only, log = written to the log (dev),
    # aws = SES email from notify_from_email and SNS texts. Off by default, so nothing is sent by accident.
    notify_mode: str = "off"
    notify_from_email: str | None = None
    # Texts (SNS SMS) to emergency contacts and for reminders. Off by default: everything goes by email.
    notify_sms: bool = False
    # Demo only: send mail for name+tag@x to name@x, so test accounts reuse SES-verified inboxes.
    email_strip_plus: bool = False
    # The app's public address (https://..., no trailing slash), for the link in emailed invites.
    # Unset: http://localhost:5173 (the Vite dev server), except that NOTIFY_MODE=aws refuses to send.
    app_url: str | None = None
    # The coaching voice (speech.py): off = the frontend uses the browser's voice, aws = Amazon Polly.
    speech_mode: str = "off"
    speech_voice: str = "Joanna"
    speech_engine: str = "neural"
    # Where clips are kept once made: a folder, or s3://bucket/prefix. Unset: made every time.
    speech_cache_uri: str | None = None
    # Trusted local artifact only; never supplied by a browser.
    form_model_path: Path | None = None

    @classmethod
    def from_env(cls, environ=None):
        env = os.environ if environ is None else environ
        config = env.get("FRONTEND_CONFIG")
        if config is None:
            frontend_config = LOCAL_CONFIG
        elif config.strip().lower() in ("", "none"):
            frontend_config = None  # environment variables only (e.g. on Lambda)
        else:
            frontend_config = Path(config)
        auth_mode = env.get("AUTH_MODE", "cognito").strip().lower()
        if auth_mode not in AUTH_MODES:
            raise ValueError(f"AUTH_MODE must be one of {AUTH_MODES}, not {auth_mode!r}")
        notify_mode = env.get("NOTIFY_MODE", "off").strip().lower()
        if notify_mode not in NOTIFY_MODES:
            raise ValueError(f"NOTIFY_MODE must be one of {NOTIFY_MODES}, not {notify_mode!r}")
        notify_sms = env.get("NOTIFY_SMS", "off").strip().lower()
        if notify_sms not in SWITCH:
            raise ValueError(f"NOTIFY_SMS must be on or off, not {notify_sms!r}")
        speech_mode = env.get("SPEECH_MODE", "off").strip().lower()
        if speech_mode not in SPEECH_MODES:
            raise ValueError(f"SPEECH_MODE must be one of {SPEECH_MODES}, not {speech_mode!r}")
        speech_engine = env.get("SPEECH_ENGINE", "neural").strip().lower()
        if speech_engine not in SPEECH_ENGINES:
            raise ValueError(f"SPEECH_ENGINE must be one of {SPEECH_ENGINES}, not {speech_engine!r}")
        jwks_file = env.get("COGNITO_JWKS_FILE")
        return cls(
            database_url=env.get("DATABASE_URL", LOCAL_DATABASE_URL),
            frontend_config=frontend_config,
            auth_mode=auth_mode,
            cognito_region=env.get("COGNITO_REGION"),
            cognito_user_pool_id=env.get("COGNITO_USER_POOL_ID"),
            cognito_app_client_id=env.get("COGNITO_APP_CLIENT_ID"),
            cognito_jwks_file=Path(jwks_file) if jwks_file else None,
            dev_keys_dir=Path(env["DEV_KEYS_DIR"]) if env.get("DEV_KEYS_DIR") else DEV_KEYS_DIR,
            origin_secret=env.get("ORIGIN_SECRET") or None,
            notify_mode=notify_mode,
            notify_from_email=env.get("NOTIFY_FROM_EMAIL") or None,
            notify_sms=SWITCH[notify_sms],
            email_strip_plus=(env.get("EMAIL_STRIP_PLUS") or "").strip().lower() == "true",
            app_url=(env.get("APP_URL") or "").strip().rstrip("/") or None,
            speech_mode=speech_mode,
            speech_voice=(env.get("SPEECH_VOICE") or "").strip() or "Joanna",
            speech_engine=speech_engine,
            speech_cache_uri=(env.get("SPEECH_CACHE_URI") or "").strip() or None,
            form_model_path=Path(env["FORM_MODEL_PATH"]) if env.get("FORM_MODEL_PATH") else None,
        )
