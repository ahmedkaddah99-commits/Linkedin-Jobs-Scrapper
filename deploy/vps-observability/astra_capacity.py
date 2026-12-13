"""One bounded admission check shared by systemd and the lifecycle observer."""
import json
from pathlib import Path
import shutil
import time

GIB = 1 << 30
DATABASE = Path('/var/lib/runr/customer-candidate-db/backend.sqlite3')
FOOTPRINT = Path('/var/lib/runr/storage-policy/footprint.json')


def margins(free, allocated, receipt, now):
    if not 0 <= now - receipt['at'] < 10800:
        raise ValueError('storage inventory is missing or stale')
    if allocated <= 0 or free < 0:
        raise ValueError('invalid allocation')
    # Preserve the space required for the native compaction copy, WAL and
    # serving floor even if the catalog grows beyond the original baseline.
    result = {'reserve': free - max(48 * GIB, 2 * allocated + 10 * GIB),
              'catalog': 32 * GIB - allocated}
    for store, cap in [('objects',24),('collections',1),('exports',6)]:
        used = receipt['bytes'][store]
        if not isinstance(used,int) or used < 0:
            raise ValueError('invalid measured size')
        result[store] = cap * GIB - used
    return result


def read():
    return margins(shutil.disk_usage(DATABASE.parent).free, DATABASE.stat().st_size,
                   json.loads(FOOTPRINT.read_text()), time.time())


def main():
    try:
        remaining = read()
    except (OSError, ValueError, KeyError, TypeError):
        print('Collection held because storage inventory is unavailable')
        return 1
    print(json.dumps({'collection_margin_bytes': remaining}))
    return int(min(remaining.values()) <= 0)


if __name__ == '__main__':
    raise SystemExit(main())
