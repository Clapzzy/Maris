"""Expose the production HTTP adapter over pipes to Playwright; no server."""

import base64
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts.serve_web import WebApp

app = WebApp(sys.argv[1])
for line in sys.stdin:
    request = json.loads(line)
    status, content_type, body = app.get(request["path"])
    print(json.dumps({"id": request["id"], "status": status, "contentType": content_type,
                      "body": base64.b64encode(body).decode()}), flush=True)
