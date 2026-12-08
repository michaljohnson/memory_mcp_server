"""The memory store: one SQLite file, two tables.

objects: where an object was seen (name, position, frame, time). A position is
    a hint that ages: odometry drifts and objects get moved.
fixes:   what the recovery agent tried for a failed skill, and whether the
    re-run worked.

Robot-agnostic: names, frames and tool names are plain strings.
"""

import json
import re
import sqlite3
import threading
import time
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS objects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    key TEXT NOT NULL,
    x REAL NOT NULL, y REAL NOT NULL, z REAL NOT NULL,
    frame TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    t REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS objects_key ON objects (key, t);
CREATE TABLE IF NOT EXISTS fixes (
    id INTEGER PRIMARY KEY,
    skill TEXT NOT NULL,
    failure TEXT NOT NULL,
    tools TEXT NOT NULL,
    outcome TEXT NOT NULL,
    diagnosis TEXT NOT NULL DEFAULT '',
    t REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS fixes_key ON fixes (skill, failure, t);
"""

OUTCOMES = ("success", "failure", "none")


def key(name: str) -> str:
    """Normalised object name: lower case, single spaces, no punctuation."""
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", name.lower()).split())


def tool_name(call: str) -> str:
    """'spin({"degrees": 30})' -> 'spin'."""
    return call.split("(", 1)[0].strip()


class Store:
    def __init__(self, path: str | Path, clock=time.time):
        self.path = str(path)
        self.clock = clock
        # FastMCP runs sync tools in worker threads: one connection, used under a lock.
        self.lock = threading.Lock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(_SCHEMA)

    def _reset(self) -> dict:
        """Empty both tables (between experiment conditions)."""
        n_obj = self.db.execute("DELETE FROM objects").rowcount
        n_fix = self.db.execute("DELETE FROM fixes").rowcount
        self.db.commit()
        return {"objects_deleted": n_obj, "fixes_deleted": n_fix}

    # --- where things are ---

    def _remember_object(self, name: str, x: float, y: float, z: float = 0.0, frame: str = "odom",
                        source: str = "") -> dict:
        k = key(name)
        if not k:
            raise ValueError("empty object name")
        self.db.execute("INSERT INTO objects (name, key, x, y, z, frame, source, t) VALUES (?,?,?,?,?,?,?,?)",
                        (name, k, float(x), float(y), float(z), frame, source, self.clock()))
        self.db.commit()
        return {"stored": name, "key": k}

    def _recall_object(self, name: str, limit: int = 3) -> dict:
        """Latest position per remembered name that matches ``name``, best match first.

        Exact name first; else names that contain it or are contained in it
        ("cube" finds "green cube"); else names sharing a word.
        """
        k = key(name)
        if not k:
            return {"query": name, "found": False, "matches": []}
        now = self.clock()
        # The newest row per name (highest id, so two rows with the same time give one match).
        rows = self.db.execute(
            "SELECT o.*, c.n FROM objects o JOIN (SELECT key, MAX(id) AS id, COUNT(*) AS n FROM objects GROUP BY key) c "
            "ON o.id = c.id").fetchall()
        words = set(k.split())

        def rank(r) -> int:
            other = set(r["key"].split())
            if r["key"] == k:
                return 0
            if words <= other or other <= words:  # whole words: "cube" finds "green cube", "cup" not "cupboard"
                return 1
            if words & other:
                return 2
            return 3

        hits = sorted((r for r in rows if rank(r) < 3), key=lambda r: (rank(r), -r["t"]))[:limit]
        return {"query": name, "found": bool(hits), "matches": [{
            "name": r["name"], "x": round(r["x"], 3), "y": round(r["y"], 3), "z": round(r["z"], 3),
            "frame": r["frame"], "source": r["source"], "age_s": round(now - r["t"], 1), "times_seen": r["n"],
            "match": ("exact", "partial", "shared word")[rank(r)]} for r in hits]}

    # --- what fixed what ---

    def _remember_fix(self, skill: str, failure: str, tools: list[str], outcome: str, diagnosis: str = "") -> dict:
        if outcome not in OUTCOMES:
            raise ValueError(f"outcome must be one of {OUTCOMES}")
        self.db.execute("INSERT INTO fixes (skill, failure, tools, outcome, diagnosis, t) VALUES (?,?,?,?,?,?)",
                        (skill, failure, json.dumps(list(tools)), outcome, diagnosis, self.clock()))
        self.db.commit()
        return {"stored": f"{skill}/{failure}", "outcome": outcome}

    def _recall_fixes(self, skill: str, failure: str, recent: int = 3) -> dict:
        """Past recoveries of this failure: per tool sequence how often a re-run then worked."""
        rows = self.db.execute("SELECT * FROM fixes WHERE skill = ? AND failure = ? ORDER BY t DESC",
                               (skill, failure)).fetchall()
        by_seq: dict[tuple, dict] = {}
        for r in rows:
            seq = tuple(tool_name(c) for c in json.loads(r["tools"]))
            s = by_seq.setdefault(seq, {"tools": list(seq), "tried": 0, "rerun_success": 0})
            s["tried"] += 1
            s["rerun_success"] += r["outcome"] == "success"
        for s in by_seq.values():
            s["rerun_rate"] = round(s["rerun_success"] / s["tried"], 2)
        now = self.clock()
        return {
            "skill": skill, "failure": failure, "attempts": len(rows),
            # Best success rate first; among equal rates, the more often tried.
            "by_tools": sorted(by_seq.values(), key=lambda s: (-s["rerun_rate"], -s["tried"])),
            "recent": [{"tools": json.loads(r["tools"]), "outcome": r["outcome"], "diagnosis": r["diagnosis"],
                        "age_s": round(now - r["t"], 1)} for r in rows[:recent]],
        }

    def reset(self) -> dict:
        with self.lock:
            return self._reset()

    def remember_object(self, *a, **kw) -> dict:
        with self.lock:
            return self._remember_object(*a, **kw)

    def recall_object(self, *a, **kw) -> dict:
        with self.lock:
            return self._recall_object(*a, **kw)

    def remember_fix(self, *a, **kw) -> dict:
        with self.lock:
            return self._remember_fix(*a, **kw)

    def recall_fixes(self, *a, **kw) -> dict:
        with self.lock:
            return self._recall_fixes(*a, **kw)
