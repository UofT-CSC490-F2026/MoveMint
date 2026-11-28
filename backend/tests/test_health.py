import json

from backend.app.config import LOCAL_DATABASE_URL, Settings
from backend.app.main import handler


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert response.headers["content-type"] == "application/json"


def test_unknown_path_matches_demo(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json() == {"error": "unknown path /api/nope"}
    assert client.post("/api/health").json() == {"error": "unknown path /api/health"}


def test_database_url_from_environment():
    assert Settings.from_env({"DATABASE_URL": "postgresql+psycopg://u:p@db/x"}).database_url == \
        "postgresql+psycopg://u:p@db/x"
    assert Settings.from_env({}).database_url == LOCAL_DATABASE_URL
    assert Settings.from_env({"FRONTEND_CONFIG": "none"}).frontend_config is None


def test_mangum_handler_serves_health():
    """The module-level Lambda handler answers an API Gateway HTTP API (v2) event."""
    event = {
        "version": "2.0", "routeKey": "$default", "rawPath": "/api/health", "rawQueryString": "",
        "headers": {"host": "example.com"}, "isBase64Encoded": False,
        "requestContext": {"http": {"method": "GET", "path": "/api/health", "protocol": "HTTP/1.1",
                                    "sourceIp": "127.0.0.1", "userAgent": "pytest"},
                           "stage": "$default", "requestId": "test", "accountId": "123"},
    }
    result = handler(event, None)
    assert result["statusCode"] == 200
    assert json.loads(result["body"]) == {"ok": True}
