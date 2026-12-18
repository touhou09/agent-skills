"""Private, local metadata ledger. No live orchestration imports or writes."""
import contextlib
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
import stat
from collections import Counter


VERSION = 1
MAX_RECORD = 16 * 1024 * 1024
ANCHOR_BYTES = 128


class MeasurementError(Exception):
    """A fixed diagnostic, safe to print without source paths or record content."""


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def private_file(path, create=False):
    path = Path(path).expanduser().absolute()
    if create:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = path.parent.stat()
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid()
            or directory.st_mode & 0o077):
        raise MeasurementError("ledger directory must be owner-only")
    path = path.parent.resolve() / path.name
    if create:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = Path(str(path) + suffix)
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            if not suffix:
                raise MeasurementError("ledger does not exist") from None
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise MeasurementError("ledger files must be regular owner-only files")
    return path


class Ledger:
    def __init__(self, path, projects=None):
        # A ledger is bound to one exact opt-in scope. Report opens read-only.
        path = private_file(path, create=projects is not None)
        uri = path.as_uri() + ("?mode=ro" if projects is None else "?mode=rw")
        self.db = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        try:
            if projects is not None:
                self.initialize(projects)
            if self.db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
                raise MeasurementError("unsupported ledger schema")
            self.secret = self.db.execute("SELECT value FROM settings WHERE key='secret'").fetchone()[0]
        except BaseException:
            self.db.close()
            raise

    def initialize(self, projects):
        with self.transaction():
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                    raise MeasurementError("database is not a measurement ledger")
                self.db.execute("CREATE TABLE settings(key TEXT PRIMARY KEY, value BLOB NOT NULL)")
                self.db.execute("""CREATE TABLE observations(
                    kind TEXT NOT NULL, identity TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    fields TEXT NOT NULL, PRIMARY KEY(kind, identity, fingerprint))""")
                self.db.execute("""CREATE TABLE cursors(
                    identity TEXT PRIMARY KEY, incarnation TEXT NOT NULL, offset INTEGER NOT NULL,
                    head TEXT NOT NULL, tail TEXT NOT NULL, state TEXT NOT NULL, stats TEXT NOT NULL)""")
                self.db.execute("""CREATE TABLE sources(
                    family TEXT NOT NULL, identity TEXT NOT NULL, status TEXT NOT NULL,
                    PRIMARY KEY(family, identity))""")
                self.db.execute("INSERT INTO settings VALUES('secret', ?)", (secrets.token_bytes(32),))
                self.db.execute(f"PRAGMA user_version={VERSION}")
            elif version != VERSION:
                raise MeasurementError("unsupported ledger schema")
            self.secret = self.db.execute("SELECT value FROM settings WHERE key='secret'").fetchone()[0]
            scope = self.key("scope", *sorted(map(str, projects)))
            old = self.db.execute("SELECT value FROM settings WHERE key='scope'").fetchone()
            if old is None:
                self.db.execute("INSERT INTO settings VALUES('scope', ?)", (scope,))
            elif old[0] != scope:
                raise MeasurementError("ledger is bound to a different project scope")
        # WAL permits an aggregate reader during incremental ingestion. Sidecars
        # inherit the private database's permissions.
        self.db.execute("PRAGMA journal_mode=WAL")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    @contextlib.contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def key(self, namespace, *parts):
        return self.digest(encode([namespace, *parts]).encode("utf-8"))

    def digest(self, data):
        return hmac.new(self.secret, data, hashlib.sha256).hexdigest()

    def put(self, kind, identity, **fields):
        # Only adapters' projected, typed metadata reaches this method.
        if identity is None:
            return
        payload = encode({k: v for k, v in fields.items() if v is not None})
        self.db.execute("INSERT OR IGNORE INTO observations VALUES(?,?,?,?)",
                        (kind, identity, self.digest(payload.encode("utf-8")), payload))

    def groups(self, kind):
        """Distinct observations, grouped by the stable native identity."""
        from itertools import groupby
        rows = self.db.execute("SELECT identity, fields FROM observations WHERE kind=? ORDER BY identity", (kind,))
        for identity, observations in groupby(rows, key=lambda row: row[0]):
            yield identity, [json.loads(row[1]) for row in observations]

    def source_status(self, family, path, **status):
        with self.transaction():
            self.db.execute("INSERT OR REPLACE INTO sources VALUES(?,?,?)",
                            (family, self.key("source", family, str(path)), encode(status)))


def consensus(observations):
    """A missing value is unknown; disagreeing known values remain ambiguous."""
    values = {}
    for row in observations:
        for key, value in row.items():
            if value is not None:
                values.setdefault(key, {})[encode(value)] = value
    merged = {key: next(iter(options.values())) for key, options in values.items() if len(options) == 1}
    # Repeated blocks of a single response can have different record timestamps.
    if "at" in values:
        merged["at"] = min(values["at"].values())
    merged["conflicts"] = sorted(key for key, options in values.items() if len(options) > 1 and key != "at")
    return merged


class Budget:
    def __init__(self, files, bytes_):
        self.files = files
        self.bytes = bytes_
        self.read_files = 0
        self.read_bytes = 0

    def read(self, stream, limit):
        raw = stream.readline(min(limit, self.bytes - self.read_bytes))
        self.read_bytes += len(raw)
        return raw

    @property
    def exhausted(self):
        return self.read_files >= self.files or self.read_bytes >= self.bytes


def anchors(ledger, stream, offset):
    stream.seek(0)
    head = ledger.digest(stream.read(min(offset, ANCHOR_BYTES)))
    stream.seek(max(0, offset - ANCHOR_BYTES))
    tail = ledger.digest(stream.read(min(offset, ANCHOR_BYTES)))
    return head, tail


def read_file(ledger, path, source, binding, budget, parse, replay=False):
    """Consume complete records only; observations and cursor commit together.

    File identity plus two keyed byte anchors detect replacement and common
    truncate/regrowth. Stable response IDs also deduplicate full replays.
    """
    path = path.resolve(strict=True)
    key = ledger.key("cursor", source, str(path), binding)
    # Do not block on a replaced FIFO or follow a last-component symlink.
    with ledger.transaction(), os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise MeasurementError("source is not a regular file")
        incarnation = ledger.key("file", info.st_dev, info.st_ino)
        previous = ledger.db.execute("SELECT * FROM cursors WHERE identity=?", (key,)).fetchone()
        offset, state, stats = 0, {}, Counter()
        if previous and not replay and previous["incarnation"] == incarnation and info.st_size >= previous["offset"]:
            if anchors(ledger, stream, previous["offset"]) == (previous["head"], previous["tail"]):
                offset = previous["offset"]
                state = json.loads(previous["state"])
                stats.update(json.loads(previous["stats"]))
        if info.st_size == offset or budget.exhausted:
            return dict(stats), info.st_size > offset
        budget.read_files += 1
        stream.seek(0)
        head_bytes = stream.read(min(offset, ANCHOR_BYTES))
        stream.seek(max(0, offset - ANCHOR_BYTES))
        tail_bytes = stream.read(min(offset, ANCHOR_BYTES))
        stream.seek(offset)
        while budget.read_bytes < budget.bytes and offset < info.st_size:
            # Bound the per-record allocation. Oversized lines are discarded
            # only once their terminating newline is seen within the budget.
            raw = budget.read(stream, MAX_RECORD + 1)
            if not raw:
                break
            oversized = len(raw) > MAX_RECORD
            complete = raw.endswith(b"\n")
            line_head, line_tail = raw[:ANCHOR_BYTES], raw[-ANCHOR_BYTES:]
            while oversized and not complete and budget.read_bytes < budget.bytes:
                part = budget.read(stream, MAX_RECORD)
                if not part:
                    break
                line_tail = (line_tail + part[-ANCHOR_BYTES:])[-ANCHOR_BYTES:]
                complete = part.endswith(b"\n")
            if not complete:
                break
            head_bytes = (head_bytes + line_head)[:ANCHOR_BYTES]
            tail_bytes = (tail_bytes + line_tail)[-ANCHOR_BYTES:]
            offset = stream.tell()
            if oversized:
                stats["oversized_records"] += 1
                continue
            try:
                row = json.loads(raw)
            except (ValueError, UnicodeError, RecursionError):
                stats["invalid_records"] += 1
                continue
            if not isinstance(row, dict):
                stats["invalid_records"] += 1
                continue
            parse(row, state, stats)
        head, tail = ledger.digest(head_bytes), ledger.digest(tail_bytes)
        if os.fstat(stream.fileno()).st_size < offset or anchors(ledger, stream, offset) != (head, tail):
            raise MeasurementError("source changed while collecting; retry collection")
        ledger.db.execute("INSERT OR REPLACE INTO cursors VALUES(?,?,?,?,?,?,?)",
                          (key, incarnation, offset, head, tail, encode(state), encode(dict(stats))))
        return dict(stats), os.fstat(stream.fileno()).st_size > offset
