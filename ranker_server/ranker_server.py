import logging
import os

from flask import Flask, jsonify, request

from ranker_server_files.config import (
    LABEL_STUDIO_API_KEY, LABEL_STUDIO_URL, RANKER_PORT, RANKER_PROJECTS_DIR,
)
from ranker_server_files.handlers import (
    handle_export, handle_predict, handle_push, handle_setup, handle_webhook,
)
from ranker_server_files.ls_client import LabelStudioClient
from ranker_server_files.project import InvalidProjectName

app = Flask(__name__)


@app.errorhandler(InvalidProjectName)
def invalid_project_name(error):
    return jsonify({"error": str(error)}), 400


@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "UP"})


@app.route('/setup', methods=['POST'])
def setup_default():
    return handle_setup("Default")


@app.route('/webhook', methods=['POST'])
def webhook_default():
    return handle_webhook("Default")


@app.route('/push', methods=['POST'])
def push_default():
    return handle_push("Default")


@app.route('/<project_name>/setup', methods=['POST'])
def setup_named(project_name):
    return handle_setup(project_name)


@app.route('/<project_name>/webhook', methods=['POST'])
def webhook_named(project_name):
    return handle_webhook(project_name)


@app.route('/<project_name>/push', methods=['POST'])
def push_named(project_name):
    return handle_push(project_name)


@app.route('/<int:project_id>/export', methods=['POST'])
def export_project(project_id):
    return handle_export(project_id)


@app.route('/predict', methods=['POST'])
def predict_default():
    return handle_predict("Default")


@app.route('/<project_name>/predict', methods=['POST'])
def predict_named(project_name):
    return handle_predict(project_name)


@app.route('/debug/<int:project_id>', methods=['GET'])
def debug_project(project_id):
    ls_client = LabelStudioClient()
    results = {
        "config": {
            "project_id": project_id,
            "label_studio_url": LABEL_STUDIO_URL,
            "api_key_prefix": LABEL_STUDIO_API_KEY[:20] + "..." if LABEL_STUDIO_API_KEY else "NOT SET",
            "ranker_projects_dir": RANKER_PROJECTS_DIR,
        },
        "steps": [],
    }

    def step(name, func):
        try:
            result = func()
            results["steps"].append({"name": name, "ok": True, "result": str(result)[:300] if result else None})
        except Exception as e:
            results["steps"].append({"name": name, "ok": False, "error": str(e)[:500]})

    step("initialize SDK client", lambda: ls_client.instance())
    step("fetch existing tasks", lambda: len(list(ls_client.instance().tasks.list(project=project_id))))
    step("upload dummy task", lambda: ls_client.instance().tasks.create(
        project=project_id,
        data={"dummy_key": "dummy_value", "source": "ranker_debug"},
    ))
    step("fetch tasks after upload", lambda: len(list(ls_client.instance().tasks.list(project=project_id))))

    return jsonify(results)


# ---------- startup ----------

def startup():
    app.logger.setLevel(logging.INFO)
    os.makedirs(RANKER_PROJECTS_DIR, exist_ok=True)

    for entry in os.listdir(RANKER_PROJECTS_DIR):
        proj_dir = os.path.join(RANKER_PROJECTS_DIR, entry)
        if os.path.isdir(proj_dir):
            has_config = os.path.exists(os.path.join(proj_dir, "config.json"))
            has_import = os.path.exists(os.path.join(proj_dir, "import.json"))
            if has_config or has_import:
                app.logger.info(f"Found project: {entry}")

    app.logger.info(f"Server ready on port {RANKER_PORT}.")
    app.logger.info(f"Projects directory: {RANKER_PROJECTS_DIR}")


if __name__ == '__main__':
    startup()
    app.run(host='0.0.0.0', port=RANKER_PORT, debug=False)
