"""
Workflow: HTTP webhook server
Layer: W — triggers screen_all_deals / run_refinement in a background thread

Usage:
  python server.py

Set WEBHOOK_SECRET, GOOGLE_SHEET_ID, and all other credentials in .env.

Safety rules:
  - Fails closed: if WEBHOOK_SECRET is not configured, every request is rejected.
  - One job at a time: /run and /refine share a lock. A second click while a job runs gets 409.
    Shared (not per-endpoint) because a refinement pushes to GitHub, which redeploys Railway
    and would kill a screening run in progress.
"""

import hmac
import os
import threading
from flask import Flask, jsonify, request
from dotenv import load_dotenv

load_dotenv()

from workflows.screen_deals import screen_all_deals
from workflows.refine_prompts import run_refinement

app = Flask(__name__)

WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")
GOOGLE_SHEET_ID = os.environ.get("GOOGLE_SHEET_ID", "")

_job_lock = threading.Lock()
_current_job = {"name": ""}


def _check_request():
    """Return an error response tuple if the request must be rejected, else None."""
    if not WEBHOOK_SECRET:
        print("[server] Rejected request: WEBHOOK_SECRET is not configured")
        return jsonify({"error": "WEBHOOK_SECRET not configured on server"}), 500
    provided = request.headers.get("X-Webhook-Secret", "")
    # compare_digest: constant-time comparison, doesn't leak the secret through response timing
    if not hmac.compare_digest(provided.encode(), WEBHOOK_SECRET.encode()):
        return jsonify({"error": "Unauthorized"}), 401
    if not GOOGLE_SHEET_ID:
        return jsonify({"error": "GOOGLE_SHEET_ID not configured"}), 500
    return None


def _start_job(name: str, target):
    """Start target(GOOGLE_SHEET_ID) in a background thread unless another job is running."""
    if not _job_lock.acquire(blocking=False):
        return jsonify({"error": f"A '{_current_job['name']}' job is already running. Try again when it finishes."}), 409
    _current_job["name"] = name

    def runner():
        try:
            target(GOOGLE_SHEET_ID)
        except Exception as e:
            print(f"[server] Job '{name}' crashed: {e}")
        finally:
            _current_job["name"] = ""
            _job_lock.release()

    threading.Thread(target=runner, daemon=True).start()
    return jsonify({"status": f"{name.capitalize()} started"}), 202


@app.route("/run", methods=["POST"])
def run():
    return _check_request() or _start_job("screening", screen_all_deals)


@app.route("/refine", methods=["POST"])
def refine():
    return _check_request() or _start_job("refinement", run_refinement)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
