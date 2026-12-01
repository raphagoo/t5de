# -*- coding: utf-8 -*-
"""Keep the IMVU client's caches inside a size and age budget, evicting the LRU entries.

The classic client never evicts its asset caches, so `HttpCache` grows without bound (this
machine reached 12.8 GB / 203k files, and derived textures started failing to build - the
visible symptom is avatars losing clothing). Clearing everything by hand works but costs a
full re-download, so this prunes instead:

* **TTL** - files that have not been *used* for `ttlDays` are removed first (0 disables it);
* **cap** - if the total is still above `maxBytes`, the least-recently-used files are
  removed until it fits;
* **grace** - files used in the last `minAgeMinutes` are never removed, so an asset that is
  being downloaded or read right now cannot be deleted underneath the client.

Recency comes from the last-access time, not the write time. That distinction is the whole
point: a product worn every day was *written* once, months ago, so an mtime-ordered cap
evicted exactly the things the client keeps asking for (worn clothing, the body/skin chain)
while it kept one-off thumbnails that were written last week and never read again. IMVU
touches a cache file whenever it is used, so access time is the honest "last used" and
write time is only a lower bound: `max(atime, mtime)` is used, which degrades to the old
mtime ordering on a volume where last-access updates are disabled.

NTFS delays last-access updates by up to an hour, so a file used "just now" may still carry
an atime up to ~1 h old. That is harmless for the 30-day TTL but is the reason the grace
window is worth keeping well above one hour if the cap is tight.

Only the two pure asset caches are touched (`HttpCache`, `PixmapCache`). Configuration,
pickles, wallets, logs and the product databases are deliberately left alone.

Usage:

    python cache_policy.py --status
    python cache_policy.py --apply                 # 3 GB / 30 days, grace 30 min
    python cache_policy.py --apply --max-gb 5 --ttl-days 60
    python cache_policy.py --apply --dry-run
"""
import json
import os
import sys
import time

try:
    long
except NameError:      # Python 3: only the test harness runs there
    long = int

DEFAULTS = {
    'maxBytes': 3 * 1024 * 1024 * 1024,   # 3 GiB
    'ttlDays': 30,
    'minAgeMinutes': 30,
}


def user_dir():
    return os.path.join(os.environ.get('APPDATA', ''), 'IMVU')


def config_path():
    return os.path.join(user_dir(), 't5de_cache_policy.json')


def targets(base=None):
    root = base or user_dir()
    return [
        ('HttpCache', os.path.join(root, 'HttpCache'), 'dir'),
        ('PixmapCache', os.path.join(root, 'PixmapCache'), 'dir'),
    ]


def load_config(path=None, base=None):
    """Defaults, overridden by the json file if it exists and parses."""
    config = dict(DEFAULTS)
    path = path or config_path()
    try:
        with open(path, 'rb') as handle:
            stored = json.load(handle)
        if isinstance(stored, dict):
            for key in DEFAULTS:
                value = stored.get(key)
                if isinstance(value, (int, long)) and value >= 0:
                    config[key] = int(value)
    except (IOError, OSError):
        pass
    except ValueError:
        pass
    return config


def save_config(config, path=None):
    path = path or config_path()
    payload = dict(DEFAULTS)
    payload.update(dict((k, int(v)) for k, v in config.items() if k in DEFAULTS))
    try:
        # text mode on purpose: json.dump writes str, which a binary handle rejects on py3
        handle = open(path, 'w')
    except (IOError, OSError):
        return False
    try:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write('\n')
    finally:
        handle.close()
    return True


def last_used(st_atime, st_mtime):
    """When the entry was last used: access time, floored by write time.

    A file cannot be "used" before it was written, so an atime older than the mtime means
    the volume is not maintaining access times (or the clock moved) - the mtime is then the
    best available answer and the ordering degrades to the plain oldest-file-first policy.
    """
    atime = st_atime or 0
    if atime < st_mtime:
        return st_mtime, False
    return atime, atime > st_mtime


def collect(entries, now=None):
    """(path, size, lastUsed, usedAccessTime) for every file under the given cache entries."""
    found = []
    for _label, path, kind in entries:
        if kind == 'file':
            if os.path.isfile(path):
                try:
                    info = os.stat(path)
                except OSError:
                    continue
                used, live = last_used(info.st_atime, info.st_mtime)
                found.append((path, info.st_size, used, live))
            continue
        if not os.path.isdir(path):
            continue
        for root, _dirs, names in os.walk(path):
            for name in names:
                full = os.path.join(root, name)
                try:
                    info = os.stat(full)
                except OSError:
                    continue
                used, live = last_used(info.st_atime, info.st_mtime)
                found.append((full, info.st_size, used, live))
    return found


def _last_used_of(item):
    return item[2]


def _used_access_time_of(item):
    return item[3] if len(item) > 3 else False


def plan(files, config, now=None):
    """Return (ttl_deletes, lru_deletes, stats) without touching the disk.

    `ttl_deletes` are the files unused for longer than the TTL, `lru_deletes` the extra
    least-recently-used ones needed to get under the cap, and `stats` describes the
    starting point so the caller can log it.

    Entries are `(path, size, lastUsed)` or `(path, size, lastUsed, usedAccessTime)`;
    the fourth element only feeds the `metric`/`accessTimeFiles` report.
    """
    now = time.time() if now is None else now
    max_bytes = int(config.get('maxBytes') or 0)
    ttl_seconds = int(config.get('ttlDays') or 0) * 86400
    ttl_cutoff = now - ttl_seconds
    grace_cutoff = now - int(config.get('minAgeMinutes') or 0) * 60

    deletable = [item for item in files if _last_used_of(item) <= grace_cutoff]
    protected = len(files) - len(deletable)
    access_time_files = len([item for item in files if _used_access_time_of(item)])

    ttl_deletes = []
    if ttl_seconds:
        ttl_deletes = [item for item in deletable if _last_used_of(item) < ttl_cutoff]
    ttl_paths = set(item[0] for item in ttl_deletes)

    total = sum(item[1] for item in files)
    remaining = total - sum(item[1] for item in ttl_deletes)
    lru_deletes = []
    if max_bytes and remaining > max_bytes:
        for item in sorted((f for f in deletable if f[0] not in ttl_paths),
                           key=lambda f: (_last_used_of(f), f[0])):
            if remaining <= max_bytes:
                break
            lru_deletes.append(item)
            remaining -= item[1]

    stats = {
        'files': len(files),
        'protected': protected,
        'totalBytes': total,
        'ttlFiles': len(ttl_deletes),
        'capFiles': len(lru_deletes),
        'lruFiles': len(lru_deletes),
        'freedBytes': total - remaining,
        'remainingBytes': remaining,
        'maxBytes': max_bytes,
        'accessTimeFiles': access_time_files,
        'metric': 'last-access' if access_time_files else 'mtime',
    }
    return (ttl_deletes, lru_deletes, stats)


def apply_plan(ttl_deletes, lru_deletes):
    """Delete the planned files; returns (freed_bytes, failed_paths)."""
    freed = 0
    failed = []
    removed = set()
    for item in list(ttl_deletes) + list(lru_deletes):
        path, size = item[0], item[1]
        if path in removed:
            continue
        try:
            os.remove(path)
        except OSError:
            failed.append(path)
            continue
        removed.add(path)
        freed += size
    return freed, failed


def prune(config=None, base=None, dry_run=False):
    config = config or load_config()
    entries = targets(base)
    files = collect(entries)
    ttl_deletes, lru_deletes, stats = plan(files, config)
    if dry_run:
        stats['dryRun'] = True
        return stats
    freed, failed = apply_plan(ttl_deletes, lru_deletes)
    stats['freedBytes'] = freed
    stats['remainingBytes'] = stats['totalBytes'] - freed
    stats['failed'] = len(failed)
    stats['dryRun'] = False
    return stats


def human(size):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if abs(size) < 1024 or unit == 'GB':
            return '%.1f %s' % (size, unit)
        size /= 1024.0


def describe(stats):
    return ('%(files)d files, %(totalBytes)s -> %(remainingBytes)s '
            '(ttl %(ttlFiles)d, lru %(capFiles)d, grace-protected %(protected)d, '
            'cap %(maxBytes)s, by %(metric)s)' % dict(
                stats,
                totalBytes=human(stats['totalBytes']),
                remainingBytes=human(stats['remainingBytes']),
                maxBytes=human(stats['maxBytes']),
                metric=stats.get('metric', 'mtime')))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    config = load_config()
    apply = '--apply' in argv
    dry_run = '--dry-run' in argv or not apply
    for index, arg in enumerate(argv):
        if arg == '--max-gb' and index + 1 < len(argv):
            config['maxBytes'] = int(float(argv[index + 1]) * 1024 * 1024 * 1024)
        elif arg == '--ttl-days' and index + 1 < len(argv):
            config['ttlDays'] = int(argv[index + 1])
        elif arg == '--grace-minutes' and index + 1 < len(argv):
            config['minAgeMinutes'] = int(argv[index + 1])
        elif arg == '--config' and index + 1 < len(argv):
            config.update(load_config(argv[index + 1]))
    if apply and '--max-gb' not in argv and '--ttl-days' not in argv:
        save_config(config)   # materialise the defaults so they can be edited by hand
    stats = prune(config, dry_run=dry_run)
    print('%s: %s' % ('would prune' if dry_run else 'pruned', describe(stats)))
    if stats.get('failed'):
        print('%d file(s) could not be removed' % stats['failed'])
    print('config: %s' % config_path())
    return 0


if __name__ == '__main__':
    sys.exit(main())
