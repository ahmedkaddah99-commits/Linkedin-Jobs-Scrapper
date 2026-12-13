"""Refuse producer expiry unless the two dedicated stores have recent recovery proof."""
from pathlib import Path
import json
import time

for role in ('linkedin','employer'):
    path=Path('/var/lib/runr/storage-policy/backups')/role
    if not any(
        item.get('full_offhost_readback_verified') and item.get('sqlite_snapshot_consistent')
        and time.time()-7*86400<=item['created_at']<=item['verified_at']<=time.time()
        for item in (json.loads(p.read_text()) for p in path.glob('20*/offhost-verified.json'))
    ):
        raise RuntimeError(role+' recovery verification expired')
