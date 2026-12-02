// Settings shared by playwright.config.js and the tests: ports, the fake user pool, the e2e database.
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

export const E2E_DIR = fileURLToPath(new URL(".", import.meta.url));
export const REPO_ROOT = fileURLToPath(new URL("../../", import.meta.url));
export const KEYS_DIR = `${E2E_DIR}.keys`;

export const API_PORT = 8010;
export const APP_PORT = 5180;
export const APP_URL = `http://localhost:${APP_PORT}`;

export const REGION = "us-east-2";
export const USER_POOL_ID = "us-east-2_e2e";
export const CLIENT_ID = "e2e-client";
export const ISSUER = `https://cognito-idp.${REGION}.amazonaws.com/${USER_POOL_ID}`;

const venv = `${REPO_ROOT}.venv/bin/python`;
export const PYTHON = process.env.E2E_PYTHON || (existsSync(venv) ? venv : "python3");

/** The backend's environment: real Cognito checks against our keys, alerts to the log, its own database. */
export const BACKEND_ENV = {
  DATABASE_URL: process.env.E2E_DATABASE_URL || "postgresql+psycopg://movemint:movemint@localhost:5432/movemint_e2e",
  AUTH_MODE: "cognito",
  COGNITO_REGION: REGION,
  COGNITO_USER_POOL_ID: USER_POOL_ID,
  COGNITO_APP_CLIENT_ID: CLIENT_ID,
  COGNITO_JWKS_FILE: `${KEYS_DIR}/jwks.json`,
  NOTIFY_MODE: "log",
  APP_URL,
  FRONTEND_CONFIG: "none",
  FRONTEND_LANDING_URI: `${E2E_DIR}.data/landing`,
  FRONTEND_SILVER_URI: `${E2E_DIR}.data/silver`,
  FRONTEND_GOLD_URI: `${E2E_DIR}.data/gold`,
};
