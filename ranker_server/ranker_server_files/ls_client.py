import logging

from label_studio_sdk import LabelStudio

from ranker_server_files.config import LABEL_STUDIO_API_KEY, LABEL_STUDIO_URL

logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)


class LabelStudioClient:
    _instance = None
    _user_cache = {}

    @classmethod
    def instance(cls):
        if cls._instance is None:
            cls._instance = LabelStudio(
                base_url=LABEL_STUDIO_URL,
                api_key=LABEL_STUDIO_API_KEY,
            )
        return cls._instance

    def resolve_user(self, user_id):
        if user_id in self._user_cache:
            return self._user_cache[user_id]
        user = self.instance().users.get(id=user_id)
        name = (
            user.username
            or f"{user.first_name} {user.last_name}".strip()
            or user.email
            or str(user_id)
        )
        self._user_cache[user_id] = name
        return name

    @staticmethod
    def extract_project_id(data):
        proj = data.get("project", {})
        if isinstance(proj, dict):
            return proj.get("id")
        if isinstance(proj, (str, int)):
            proj_str = str(proj)
            if "." in proj_str:
                return proj_str.split(".")[0]
            return proj_str
        return None


label_studio = LabelStudioClient()
