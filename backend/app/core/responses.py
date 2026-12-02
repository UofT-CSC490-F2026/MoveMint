"""The API's JSON: written like the demo server (indent=2, default=str), so dates and paths look the same."""

import json

from fastapi.responses import Response


def dumps(content):
    return json.dumps(content, indent=2, default=str)


class DemoJSONResponse(Response):
    """Every response's class (create_app's default_response_class)."""

    media_type = "application/json"

    def render(self, content):
        return dumps(content).encode("utf-8")
