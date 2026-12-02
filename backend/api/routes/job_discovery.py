from collections import OrderedDict
from threading import Lock
import time

from backend.api.routes.registry import RouteRegistry
from backend.application.job_discovery import interpret_search
from backend.config.plans import has_runr_pro_access
from backend.profiles.job_cv_customization import GenerationUnavailable

_recent = OrderedDict()
_lock = Lock()


def register_routes(registry: RouteRegistry):
    registry.exact('POST',('job-discovery','interpret'),interpret,auth_required=True,name='job_discovery.interpret')


def interpret(context):
    user, _ = context.require_identity()
    if not has_runr_pro_access(context.application.get_user_plan_id(user.user_id)):
        context.send_error(403,'runr_pro_required','AI search interpretation is included in Runr Sprint. You can use All Filters with any plan.'); return
    payload = context.read_json_body()
    prompt = payload.get('prompt') if isinstance(payload,dict) else None
    if not isinstance(prompt,str) or not 3 <= len(prompt.strip()) <= 2000:
        context.send_error(422,'invalid_search','Describe your ideal role in 3 to 2,000 characters.'); return
    with _lock:
        now = time.monotonic()
        if now - _recent.get(user.user_id,-60) < 30:
            context.send_error(429,'search_rate_limit','Please wait a moment before interpreting another search.'); return
        _recent[user.user_id] = now
        _recent.move_to_end(user.user_id)
        while len(_recent) > 500: _recent.popitem(last=False)
    try: context.send_json(interpret_search(prompt))
    except (GenerationUnavailable,ValueError,TypeError,KeyError):
        context.send_error(503,'search_unavailable','Search interpretation could not finish. Retry or choose criteria in All Filters.')
