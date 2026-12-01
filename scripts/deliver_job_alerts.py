"""Bounded timer entry point. No provider configuration means no email is sent."""
import json
import os
from pathlib import Path

from backend.application.job_alerts import AlertStore, deliver_due, delivery_available
from backend.bootstrap import create_backend


def main():
    application = create_backend(Path(os.environ['RUNR_DATA_DIR']),storage_backend='sqlite',initialize_schema=False)
    store = AlertStore()
    if not delivery_available():
        store.backup(application.object_storage)
        print(json.dumps({'state':'sender_not_configured','backup':'verified'}))
        return
    result = deliver_due(application,store)
    store.backup(application.object_storage)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
