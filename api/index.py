import os
from flask import Flask, request, jsonify
from ndr_rescue.server import App, load_env
from ndr_rescue.tms_client import TMSClient

load_env()

app = Flask(__name__)
BASE = "https://d2fx6o52qv8n2b.cloudfront.net"

# Vercel function instances are reused while warm, so this cache is fine
# for a single eval run. Do not rely on it across cold starts.
_app = None

def get_app():
    global _app
    if _app is None:
        _app = App(lambda key: TMSClient(BASE, key))
        _app.client(os.environ["TMS_API_KEY"])
    return _app

@app.post("/api/<path:endpoint>")
def route(endpoint):
    body = request.get_json(force=True, silent=True) or {}
    try:
        result = get_app().route("/api/" + endpoint, body)
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": f"{type(e).__name__}: {str(e)[:120]}"}), 502

@app.get("/console")
def console():
    # Vercel can serve static HTML from the function, but auth must be
    # handled in the Flask route or via Vercel middleware.
    return "Console requires auth middleware", 401