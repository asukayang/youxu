"""Bounded, redacted JSONL diagnostics that remain available without PostgreSQL."""

import contextvars
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sys
import threading
import traceback
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

VERSION = "0.1.1"
_context = contextvars.ContextVar("diagnostic_context", default=None)
_guard = threading.RLock()
_logger = logging.getLogger("youxu.diagnostics")
_logger.propagate = False
_logger.setLevel(logging.INFO)
_directory = None
_storage_error = None
_secret = re.compile(r"(?i)\bsk-[a-z0-9_-]{8,}|\bbearer\s+[^\s\"']+|(?:(?:postgres(?:ql)?|https?)://)[^\s/@:]+:[^\s/@]+@|(?:api[_-]?key|password|token|authorization|cookie)\s*[:=]\s*[^\s,;]+")
_private_keys = re.compile(r"(?i)^(?:api[_-]?key|authorization|cookie|password|(?:access[_-]?|refresh[_-]?)?token|secret|encrypted|prompt|messages|reasoning|reasoning_content|content|body|input|sql|params|description)$")


def clean(value, depth=0):
    if depth > 5:
        return "[truncated]"
    if isinstance(value, dict):
        return {str(k)[:80]: "[redacted]" if _private_keys.match(str(k)) else clean(v, depth+1)
                for k, v in list(value.items())[:40]}
    if isinstance(value, (list, tuple)):
        return [clean(v, depth+1) for v in value[:30]]
    if isinstance(value, str):
        return _secret.sub("[redacted]", value)[:5000]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return type(value).__name__


@contextmanager
def bind(**fields):
    token = _context.set({**(_context.get() or {}), **fields})
    try:
        yield
    finally:
        _context.reset(token)


def set_owner(owner):
    context = _context.get()
    if context is not None:
        context["owner"] = owner


def current():
    return dict(_context.get() or {})


def exception_info(exc):
    # Never format exception values: SQLAlchemy/HTTP errors can embed input or credentials.
    frames = [{"file": f.filename.replace("\\", "/"), "line": f.lineno, "function": f.name}
              for f in traceback.extract_tb(exc.__traceback__)[-30:]]
    chain = []
    cause, seen = exc, set()
    while cause is not None and id(cause) not in seen and len(chain) < 5:
        seen.add(id(cause))
        chain.append({"type": type(cause).__module__ + "." + type(cause).__name__,
                      "errno": getattr(cause, "errno", None), "sqlstate": getattr(cause, "sqlstate", None)})
        cause = cause.__cause__ or cause.__context__
    return {"type": type(exc).__module__ + "." + type(exc).__name__, "frames": frames, "causes": chain}


def configure():
    global _directory, _storage_error
    directory = Path(os.getenv("LOG_DIR", str(Path(__file__).resolve().parents[1] / "logs")))
    with _guard:
        if _directory == directory and _logger.handlers:
            return
        for handler in _logger.handlers[:]:
            _logger.removeHandler(handler)
            handler.close()
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(logging.Formatter("%(message)s"))
        _logger.addHandler(console)
        _directory, _storage_error = directory, None
        service = re.sub(r"[^a-zA-Z0-9_-]", "", os.getenv("LOG_SERVICE", "api"))[:30] or "api"
        try:
            directory.mkdir(parents=True, exist_ok=True)
            for suffix, level, size in [("events", logging.INFO, 5*1024*1024), ("errors", logging.ERROR, 2*1024*1024)]:
                handler = RotatingFileHandler(directory / f"{service}-{os.getpid()}-{suffix}.jsonl",
                                              maxBytes=size, backupCount=3, encoding="utf-8")
                handler.setLevel(level)
                if suffix == "events":
                    handler.addFilter(lambda r: r.levelno < logging.ERROR)
                handler.setFormatter(logging.Formatter("%(message)s"))
                _logger.addHandler(handler)
            # Remove only expired diagnostic files from this module's own directory.
            stamp = datetime.now(timezone.utc).timestamp()
            for file in directory.glob("*.jsonl*"):
                days = 30 if "-errors.jsonl" in file.name else 7
                if file.is_file() and stamp-file.stat().st_mtime > days*86400:
                    if not file.name.startswith(f"{service}-{os.getpid()}-"):
                        file.unlink(missing_ok=True)
        except OSError as exc:
            _storage_error = type(exc).__name__


def emit(event, *, level="INFO", module="api", exc=None, **fields):
    try:
        configure()
        context = dict(_context.get() or {})
        context.update(fields)
        entry = {
            "id": uuid.uuid4().hex, "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": level, "module": module, "event": event, "version": VERSION,
            "owner": context.pop("owner", None), "trace_id": context.pop("trace_id", None),
            "http_request_id": context.pop("http_request_id", None), "fields": clean(context),
        }
        if exc is not None:
            entry["fields"]["exception"] = clean(exception_info(exc))
        _logger.log(getattr(logging, level, logging.INFO), json.dumps(entry, ensure_ascii=False))
        return entry["id"]
    except Exception:
        # Diagnostics must never change the outcome of the business transaction.
        return None


def read(owner, *, trace_id=None, level=None, module=None, since=None, limit=100, order="desc"):
    configure()
    earliest = since or datetime.now(timezone.utc)-timedelta(days=30 if trace_id else 7)
    entries = []
    scanned = 0
    partial = False
    # Bound both disk work and response size. A trace filter is an exact match.
    try:
        all_files = sorted(_directory.glob("*.jsonl*"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return {"items":[],"truncated":False,"storage_available":False,"storage_error":"unreadable_directory"}
    files = all_files[:32]
    partial = len(all_files)>32
    for path in files:
        try:
            with path.open("rb") as file:
                size = file.seek(0, 2)
                amount = min(size, 6*1024*1024, 32*1024*1024-scanned)
                if amount <= 0:
                    break
                file.seek(size-amount)
                raw = file.read(amount)
                scanned += amount
            lines = raw.splitlines()
            if size > amount:
                partial = True
                lines = lines[1:]
            for line in lines:
                try:
                    entry = json.loads(line)
                    stamp = datetime.fromisoformat(entry["timestamp"])
                    visible = entry.get("owner") == owner or (
                        entry.get("owner") is None and entry.get("event") in ("service.started", "service.failed", "worker.failed", "database.failed"))
                    if not visible or stamp < earliest:
                        continue
                    if stamp < datetime.now(timezone.utc)-timedelta(days=30 if entry["level"] == "ERROR" else 7):
                        continue
                    if trace_id and trace_id not in (entry.get("trace_id"), entry.get("http_request_id")):
                        continue
                    if level and entry.get("level") != level:
                        continue
                    if module and entry.get("module") != module:
                        continue
                    entry.pop("owner", None)
                    entries.append(entry)
                except (ValueError, KeyError, TypeError):
                    continue
        except OSError:
            continue
    entries.sort(key=lambda e: (e["timestamp"], e["id"]), reverse=order == "desc")
    return {"items": entries[:limit], "truncated": len(entries) > limit or partial or scanned >= 32*1024*1024,
            "storage_available": _storage_error is None, "storage_error": _storage_error}
