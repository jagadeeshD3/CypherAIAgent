"""
Flask API server — bridges the frontend UI with the LangChain agent.

Endpoints:
  POST /api/generate   — upload JSON, run agent, return Cypher script
  GET  /api/download   — download the last generated script as a .cypher file
  GET  /               — serves the frontend HTML
"""

import os
import json
import logging
from flask import Flask, request, jsonify, send_file, send_from_directory
from flask_cors import CORS
import io

from agent import run_agent

# Use absolute path so Flask finds frontend/ no matter where you run from
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")

app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path="")
CORS(app)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# In-memory store for the last generated script (single user session)
_state = {
    "last_script": None,
    "last_warnings": [],
    "last_validation": None,
}

# ── Routes ──────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/api/generate", methods=["POST"])
def generate():
    """
    Accepts multipart/form-data with a JSON file field named 'schema'.
    Runs the agent and returns the Cypher script as JSON.
    """
    if "schema" not in request.files:
        return jsonify({"error": "No file uploaded. Use field name 'schema'."}), 400

    file = request.files["schema"]
    if not file.filename.endswith(".json"):
        return jsonify({"error": "Only .json files are supported."}), 400

    try:
        raw_content = file.read().decode("utf-8")
        schema_data = json.loads(raw_content)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        return jsonify({"error": f"Invalid JSON file: {str(e)}"}), 400

    log.info(f"Received schema file: {file.filename}")

    # Stream progress via simple log (for production you'd use SSE or websockets)
    progress_messages = []

    def capture_progress(msg):
        progress_messages.append(msg)
        log.info(f"[AGENT PROGRESS] {msg}")

    try:
        result = run_agent(schema_data, progress_callback=capture_progress)
    except Exception as e:
        log.exception("Agent failed")
        return jsonify({"error": f"Agent error: {str(e)}"}), 500

    # Store for download
    _state["last_script"] = result["cypher_script"]
    _state["last_warnings"] = result["warnings"]
    _state["last_validation"] = result["validation_passed"]

    return jsonify({
        "cypher_script": result["cypher_script"],
        "warnings": result["warnings"],
        "validation_passed": result["validation_passed"],
        "validation_errors": result.get("validation_errors", []),
        "progress": progress_messages,
        "steps": result["steps"],
        "stats": result.get("stats", {}),
    })


@app.route("/api/download", methods=["GET"])
def download():
    """Returns the last generated Cypher script as a downloadable file."""
    if not _state["last_script"]:
        return jsonify({"error": "No script generated yet."}), 404

    script_bytes = _state["last_script"].encode("utf-8")
    buf = io.BytesIO(script_bytes)
    buf.seek(0)

    return send_file(
        buf,
        as_attachment=True,
        download_name="neo4j_schema.cypher",
        mimetype="text/plain",
    )


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    log.info(f"Starting server on http://localhost:{port}")
    app.run(debug=True, port=port)
