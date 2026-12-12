"""All-time saved-bytes counter storage."""
import json
import math
import os
import tempfile
import threading
from pathlib import Path

SAVINGS_FILE_NAME = "savings.json"

_LOCK = threading.Lock()
_GB = 1024 ** 3


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def format_gb(total_bytes):
    if isinstance(total_bytes, bool) \
            or not isinstance(total_bytes, (int, float)):
        return "0.0 GB"
    if isinstance(total_bytes, float) and not math.isfinite(total_bytes):
        return "0.0 GB"
    if total_bytes < 0:
        return "0.0 GB"
    return f"{total_bytes / _GB:,.1f} GB"


def _save_total(savings_path, total):
    target = Path(savings_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent),
                                    prefix=".savings-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "total_bytes": total}, f)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_total(savings_path):
    try:
        with open(savings_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    total = data.get("total_bytes")
    if not _is_int(total) or total < 0:
        return None
    return total


def _backfill_total(events_path):
    total = 0
    try:
        f = open(events_path, encoding="utf-8")
    except (OSError, TypeError, ValueError):
        return 0
    try:
        with f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict):
                    continue
                if record.get("event") != "KEPT_ENCODE":
                    continue
                if record.get("note"):
                    continue
                size_src = record.get("size_src")
                size_dst = record.get("size_dst")
                if not _is_int(size_src) or not _is_int(size_dst):
                    continue
                if size_src > size_dst:
                    total += size_src - size_dst
    except (OSError, TypeError, ValueError):
        return total
    return total


def _load_total(savings_path, events_path):
    total = _read_total(savings_path)
    if total is not None:
        return total
    total = _backfill_total(events_path)
    try:
        _save_total(savings_path, total)
    except (OSError, TypeError, ValueError):
        pass
    return total


def load_total(savings_path, events_path):
    with _LOCK:
        return _load_total(savings_path, events_path)


def add_saved(savings_path, events_path, orig_size, enc_size):
    try:
        with _LOCK:
            total = _load_total(savings_path, events_path)
            if not _is_int(orig_size) or not _is_int(enc_size):
                return total
            if orig_size <= enc_size:
                return total
            total += orig_size - enc_size
            try:
                _save_total(savings_path, total)
            except (OSError, TypeError, ValueError):
                pass
            return total
    except (OSError, TypeError, ValueError):
        return 0
