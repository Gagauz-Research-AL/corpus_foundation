import logging
import os
import shutil

from flask import Flask, jsonify, request

from ranker_server_files.services import (
    handle_setup, handle_predict, handle_webhook,
    handle_train, handle_push,
    LabelStudioClient, RANKER_PROJECTS_DIR, LABEL_STUDIO_URL, LABEL_STUDIO_API_KEY,
)

app = Flask(__name__)
RANKER_PORT = int(os.environ.get("RANKER_PORT", "9090"))


@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "UP"})


@app.route('/<project_name>/health', methods=['GET'])
def health_named(project_name):
    return jsonify({"status": "UP"})


@app.route('/setup', methods=['POST'])
def setup_default():
    return handle_setup("Default")


@app.route('/predict', methods=['POST'])
def predict_default():
    return handle_predict("Default")


@app.route('/webhook', methods=['POST'])
def webhook_default():
    return handle_webhook("Default")


@app.route('/train', methods=['POST'])
def train_default():
    return handle_train("Default")


@app.route('/push', methods=['POST'])
def push_default():
    return handle_push("Default")


@app.route('/<project_name>/setup', methods=['POST'])
def setup_named(project_name):
    return handle_setup(project_name)


@app.route('/<project_name>/predict', methods=['POST'])
def predict_named(project_name):
    return handle_predict(project_name)


@app.route('/<project_name>/webhook', methods=['POST'])
def webhook_named(project_name):
    return handle_webhook(project_name)


@app.route('/<project_name>/train', methods=['POST'])
def train_named(project_name):
    return handle_train(project_name)


@app.route('/<project_name>/push', methods=['POST'])
def push_named(project_name):
    return handle_push(project_name)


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

    # Seed default input if volume mount hides the baked-in file
    default_input = os.path.join(RANKER_PROJECTS_DIR, "Default", "input")
    os.makedirs(default_input, exist_ok=True)
    if not any(f.endswith('.json') for f in os.listdir(default_input)):
        baked = "/workspace/default_project_data/Default/input/001_deromanised.json"
        if os.path.exists(baked):
            shutil.copy(baked, os.path.join(default_input, "001_deromanised.json"))
            app.logger.info("Seeded Default project with baked-in input file")

    for entry in os.listdir(RANKER_PROJECTS_DIR):
        proj_dir = os.path.join(RANKER_PROJECTS_DIR, entry)
        if os.path.isdir(proj_dir):
            input_dir = os.path.join(proj_dir, "input")
            has_config = os.path.exists(os.path.join(proj_dir, "config.json"))
            has_input = os.path.isdir(input_dir) and any(f.endswith('.json') for f in os.listdir(input_dir))
            if has_config or has_input:
                app.logger.info(f"Found project: {entry}")

    app.logger.info(f"Server ready on port {RANKER_PORT}.")
    app.logger.info(f"Projects directory: {RANKER_PROJECTS_DIR}")


if __name__ == '__main__':
    startup()
    app.run(host='0.0.0.0', port=RANKER_PORT, debug=False)
