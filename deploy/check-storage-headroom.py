"""systemd ExecCondition: reserve disk for serving customer requests.

Exit 1 skips a background batch without failing its unit. Timers retry normally.
Never delete data or change any collection/publication scope.
"""
import argparse
import json
import shutil


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--path', default='/srv/runr')
    parser.add_argument('--minimum-free-bytes', type=int, default=8 * 1024**3)
    args = parser.parse_args()
    if args.minimum_free_bytes < 0:
        parser.error('minimum free bytes must be nonnegative')
    free = shutil.disk_usage(args.path).free
    allowed = free >= args.minimum_free_bytes
    print(json.dumps({'event': 'storage_headroom_check', 'path': args.path,
                      'free_bytes': free, 'minimum_free_bytes': args.minimum_free_bytes,
                      'background_batch_allowed': allowed}), flush=True)
    return 0 if allowed else 1


if __name__ == '__main__':
    raise SystemExit(main())
