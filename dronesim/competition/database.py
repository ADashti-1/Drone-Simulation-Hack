"""SQLite persistence for users, sessions, teams, drone fleets, settings, results, and audit logs."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_SESSION_TTL_S = 7 * 24 * 3600
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


class HackathonDatabase:
    """Thread-safe SQLite database persisting competition state across restarts."""

    def __init__(self, db_path: str = "data/hackathon.db", session_ttl_s: float = DEFAULT_SESSION_TTL_S) -> None:
        self.db_path = db_path
        self.session_ttl_s = float(session_ttl_s)
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000")
        try:
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    role TEXT NOT NULL DEFAULT 'participant',
                    password_hash TEXT NOT NULL,
                    team_id TEXT,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
                CREATE TABLE IF NOT EXISTS teams (
                    team_id TEXT PRIMARY KEY,
                    name TEXT UNIQUE NOT NULL,
                    invite_code TEXT UNIQUE NOT NULL,
                    owner_user_id TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    ready_for_final INTEGER NOT NULL DEFAULT 0,
                    submitted_at REAL,
                    submitted_by TEXT,
                    submission_locked INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS team_drones (
                    team_id TEXT NOT NULL,
                    drone_id TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    code_text TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (team_id, drone_id)
                );
                CREATE TABLE IF NOT EXISTS competition_settings (
                    competition_id TEXT PRIMARY KEY,
                    settings_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS competition_results (
                    run_id TEXT PRIMARY KEY,
                    competition_id TEXT NOT NULL,
                    team_id TEXT NOT NULL,
                    team_name TEXT NOT NULL,
                    user_id TEXT,
                    username TEXT,
                    track TEXT NOT NULL,
                    is_final_arena INTEGER NOT NULL DEFAULT 0,
                    score REAL NOT NULL,
                    rank_metric REAL NOT NULL,
                    hoops_completed INTEGER NOT NULL DEFAULT 0,
                    hoops_total INTEGER NOT NULL DEFAULT 0,
                    objects_discovered INTEGER NOT NULL DEFAULT 0,
                    objects_picked_up INTEGER NOT NULL DEFAULT 0,
                    objects_delivered INTEGER NOT NULL DEFAULT 0,
                    objects_total INTEGER NOT NULL DEFAULT 0,
                    collisions INTEGER NOT NULL DEFAULT 0,
                    crashes INTEGER NOT NULL DEFAULT 0,
                    completion_time_s REAL,
                    duration_s REAL NOT NULL,
                    energy_wh REAL NOT NULL DEFAULT 0.0,
                    completed INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    actor TEXT NOT NULL,
                    team_id TEXT,
                    action TEXT NOT NULL,
                    detail TEXT NOT NULL
                );
                """
            )
            # Idempotent migration for existing databases created before final submission columns
            team_cols = {row["name"] for row in conn.execute("PRAGMA table_info(teams)").fetchall()}
            migrations = (
                ("ready_for_final", "INTEGER NOT NULL DEFAULT 0"),
                ("submitted_at", "REAL"),
                ("submitted_by", "TEXT"),
                ("submission_locked", "INTEGER NOT NULL DEFAULT 0"),
            )
            for col_name, col_def in migrations:
                if col_name not in team_cols:
                    conn.execute(f"ALTER TABLE teams ADD COLUMN {col_name} {col_def}")
            conn.commit()

    @staticmethod
    def _hash_pw(password: str) -> str:
        salt = secrets.token_bytes(16)
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            dklen=_SCRYPT_DKLEN,
        )
        return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${dk.hex()}"

    @staticmethod
    def _legacy_sha256_hash(password: str) -> str:
        return hashlib.sha256(f"dronesim_salt_v1:{password}".encode("utf-8")).hexdigest()

    @classmethod
    def _verify_pw(cls, password: str, stored_hash: str) -> Tuple[bool, bool]:
        """Verify password against stored hash. Returns (is_valid, needs_rehash)."""
        if stored_hash.startswith("scrypt$"):
            parts = stored_hash.split("$")
            if len(parts) != 6:
                return False, False
            try:
                n = int(parts[1])
                r = int(parts[2])
                p = int(parts[3])
                salt = bytes.fromhex(parts[4])
                expected = bytes.fromhex(parts[5])
            except ValueError:
                return False, False
            dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected))
            return hmac.compare_digest(dk, expected), False

        # Legacy static-salt SHA-256 compatibility with transparent upgrade on login
        legacy = cls._legacy_sha256_hash(password)
        return hmac.compare_digest(legacy, stored_hash), True

    # --- Users & Sessions ---
    def ensure_default_host(
        self,
        username: str = "host",
        password: str = "host123",
        update_password: bool = False,
    ) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            if row:
                if update_password:
                    conn.execute(
                        "UPDATE users SET password_hash = ?, role = 'host' WHERE user_id = ?",
                        (self._hash_pw(password), row["user_id"]),
                    )
                    conn.commit()
                return {
                    "user_id": row["user_id"],
                    "username": row["username"],
                    "role": "host",
                    "team_id": row["team_id"],
                }
            uid = "user_host_admin"
            conn.execute(
                "INSERT INTO users (user_id, username, role, password_hash, team_id, created_at) VALUES (?, ?, 'host', ?, NULL, ?)",
                (uid, username, self._hash_pw(password), time.time()),
            )
            conn.commit()
            return {"user_id": uid, "username": username, "role": "host", "team_id": None}

    def create_user(self, username: str, password: str, role: str = "participant") -> Dict[str, Any]:
        username = username.strip()
        if len(username) < 2 or len(username) > 32:
            raise ValueError("Username must be between 2 and 32 characters.")
        if role not in ("participant", "host"):
            role = "participant"
        uid = f"usr_{secrets.token_hex(6)}"
        with self._lock, self._connect() as conn:
            try:
                conn.execute(
                    "INSERT INTO users (user_id, username, role, password_hash, team_id, created_at) VALUES (?, ?, ?, ?, NULL, ?)",
                    (uid, username, role, self._hash_pw(password), time.time()),
                )
                conn.commit()
            except sqlite3.IntegrityError:
                raise ValueError(f"Username '{username}' is already taken.")
        return {"user_id": uid, "username": username, "role": role, "team_id": None}

    def create_session(self, user_id: str) -> str:
        token = secrets.token_hex(24)
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
                (token, user_id, time.time()),
            )
            conn.commit()
        return token

    def authenticate(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT user_id, username, role, team_id, password_hash FROM users WHERE username = ?",
                (username.strip(),),
            ).fetchone()
            if not row:
                return None
            ok, needs_rehash = self._verify_pw(password, row["password_hash"])
            if not ok:
                return None
            if needs_rehash:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE user_id = ?",
                    (self._hash_pw(password), row["user_id"]),
                )
            token = secrets.token_hex(24)
            conn.execute(
                "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
                (token, row["user_id"], time.time()),
            )
            conn.commit()
            return {
                "token": token,
                "user_id": row["user_id"],
                "username": row["username"],
                "role": row["role"],
                "team_id": row["team_id"],
            }

    def get_user_by_token(self, token: str) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT u.user_id, u.username, u.role, u.team_id, s.created_at AS session_created_at
                FROM sessions s JOIN users u ON s.user_id = u.user_id
                WHERE s.token = ?
                """,
                (token,),
            ).fetchone()
            if not row:
                return None
            if self.session_ttl_s > 0 and (time.time() - float(row["session_created_at"])) > self.session_ttl_s:
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                conn.commit()
                return None
            return {
                "user_id": row["user_id"],
                "username": row["username"],
                "role": row["role"],
                "team_id": row["team_id"],
            }

    def delete_session(self, token: str) -> bool:
        if not token:
            return False
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
            return cur.rowcount > 0

    def prune_expired_sessions(self) -> int:
        if self.session_ttl_s <= 0:
            return 0
        cutoff = time.time() - self.session_ttl_s
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE created_at < ?", (cutoff,))
            conn.commit()
            return cur.rowcount

    def list_users(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT user_id, username, role, team_id, created_at FROM users ORDER BY created_at ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Teams ---
    def count_teams(self) -> int:
        with self._lock, self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0])

    def team_exists(self, team_id: str) -> bool:
        if not team_id:
            return False
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT 1 FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            return row is not None

    def create_team(self, name: str, owner_user_id: str, max_teams: Optional[int] = None) -> Dict[str, Any]:
        name = name.strip()
        if not name or len(name) > 48:
            raise ValueError("Team name must be between 1 and 48 characters.")
        tid = f"team_{secrets.token_hex(5)}"
        invite = secrets.token_hex(3).upper()
        with self._lock, self._connect() as conn:
            if max_teams is not None:
                existing_count = int(conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0])
                if existing_count >= max_teams:
                    raise ValueError(f"Maximum team limit reached ({max_teams} teams).")
            try:
                conn.execute(
                    "INSERT INTO teams (team_id, name, invite_code, owner_user_id, created_at) VALUES (?, ?, ?, ?, ?)",
                    (tid, name, invite, owner_user_id, time.time()),
                )
            except sqlite3.IntegrityError:
                raise ValueError(f"Team name '{name}' already exists.")
            conn.execute("UPDATE users SET team_id = ? WHERE user_id = ?", (tid, owner_user_id))
            conn.commit()
        team = self.get_team(tid)
        assert team is not None
        return team

    def join_team(self, user_id: str, invite_code: str, max_team_size: int = 5) -> Dict[str, Any]:
        code = invite_code.strip().upper()
        with self._lock, self._connect() as conn:
            team = conn.execute("SELECT * FROM teams WHERE invite_code = ?", (code,)).fetchone()
            if not team:
                raise ValueError("Invalid team invite code.")
            members = conn.execute("SELECT COUNT(*) as c FROM users WHERE team_id = ?", (team["team_id"],)).fetchone()["c"]
            already_member = conn.execute(
                "SELECT 1 FROM users WHERE user_id = ? AND team_id = ?", (user_id, team["team_id"])
            ).fetchone()
            if not already_member and members >= max_team_size:
                raise ValueError(f"Team is full (max {max_team_size} members).")
            conn.execute("UPDATE users SET team_id = ? WHERE user_id = ?", (team["team_id"], user_id))
            conn.commit()
        joined = self.get_team(team["team_id"])
        assert joined is not None
        return joined

    def leave_team(self, user_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE users SET team_id = NULL WHERE user_id = ?", (user_id,))
            conn.commit()

    @staticmethod
    def _normalize_team_dict(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["ready_for_final"] = bool(d.get("ready_for_final", 0))
        d["submission_locked"] = bool(d.get("submission_locked", 0))
        d["submitted_at"] = float(d["submitted_at"]) if d.get("submitted_at") is not None else None
        d["submitted_by"] = str(d["submitted_by"]) if d.get("submitted_by") else None
        return d

    def get_team(self, team_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            t = conn.execute("SELECT * FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            if not t:
                return None
            members = conn.execute(
                "SELECT user_id, username, role FROM users WHERE team_id = ?", (team_id,)
            ).fetchall()
            out = self._normalize_team_dict(t)
            out["members"] = [dict(m) for m in members]
            return out

    def list_teams(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM teams ORDER BY created_at ASC").fetchall()
            result = []
            for r in rows:
                d = self._normalize_team_dict(r)
                members = conn.execute(
                    "SELECT user_id, username, role FROM users WHERE team_id = ?", (r["team_id"],)
                ).fetchall()
                d["members"] = [dict(m) for m in members]
                result.append(d)
            return result

    def set_team_submission(
        self,
        team_id: str,
        ready_for_final: bool,
        submission_locked: bool,
        actor: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT submitted_at, submitted_by FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            if not existing:
                return None
            if ready_for_final:
                sub_at = time.time()
                sub_by = actor or existing["submitted_by"]
            else:
                sub_at = None
                sub_by = None
            conn.execute(
                """
                UPDATE teams
                SET ready_for_final = ?, submitted_at = ?, submitted_by = ?, submission_locked = ?
                WHERE team_id = ?
                """,
                (1 if ready_for_final else 0, sub_at, sub_by, 1 if submission_locked else 0, team_id),
            )
            conn.commit()
        return self.get_team(team_id)

    # --- Team Drones & Code ---
    def save_team_drone(self, team_id: str, drone_id: str, config_dict: Dict[str, Any], code_text: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO team_drones (team_id, drone_id, config_json, code_text, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(team_id, drone_id) DO UPDATE SET
                    config_json = excluded.config_json,
                    code_text = excluded.code_text,
                    updated_at = excluded.updated_at
                """,
                (team_id, drone_id, json.dumps(config_dict), code_text, time.time()),
            )
            conn.commit()

    def update_all_team_drones_code(self, team_id: str, code_text: str) -> List[str]:
        now = time.time()
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT drone_id FROM team_drones WHERE team_id = ? ORDER BY drone_id ASC", (team_id,)
            ).fetchall()
            ids = [str(r["drone_id"]) for r in rows]
            if ids:
                conn.execute(
                    "UPDATE team_drones SET code_text = ?, updated_at = ? WHERE team_id = ?",
                    (code_text, now, team_id),
                )
                conn.commit()
            return ids

    def delete_team_drone(self, team_id: str, drone_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM team_drones WHERE team_id = ? AND drone_id = ?", (team_id, drone_id))
            conn.commit()
            return cur.rowcount > 0

    def get_team_drones(self, team_id: str) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT drone_id, config_json, code_text, updated_at FROM team_drones WHERE team_id = ? ORDER BY drone_id ASC",
                (team_id,),
            ).fetchall()
            return [
                {
                    "drone_id": r["drone_id"],
                    "config": json.loads(r["config_json"]),
                    "code": r["code_text"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]

    # --- Competition Settings ---
    def save_competition_settings(self, comp_id: str, settings_dict: Dict[str, Any]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO competition_settings (competition_id, settings_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(competition_id) DO UPDATE SET
                    settings_json = excluded.settings_json,
                    updated_at = excluded.updated_at
                """,
                (comp_id, json.dumps(settings_dict), time.time()),
            )
            conn.commit()

    def load_competition_settings(self, comp_id: str = "comp_default") -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT settings_json FROM competition_settings WHERE competition_id = ?", (comp_id,)
            ).fetchone()
            return json.loads(row["settings_json"]) if row else None

    # --- Results & Leaderboard ---
    def record_result(self, entry: Dict[str, Any]) -> str:
        run_id = entry.get("run_id") or f"run_{secrets.token_hex(6)}"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO competition_results (
                    run_id, competition_id, team_id, team_name, user_id, username,
                    track, is_final_arena, score, rank_metric,
                    hoops_completed, hoops_total, objects_discovered, objects_picked_up,
                    objects_delivered, objects_total, collisions, crashes,
                    completion_time_s, duration_s, energy_wh, completed, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    entry.get("competition_id", "comp_default"),
                    entry["team_id"],
                    entry.get("team_name", entry["team_id"]),
                    entry.get("user_id"),
                    entry.get("username"),
                    entry["track"],
                    1 if entry.get("is_final_arena") else 0,
                    float(entry.get("score", 0.0)),
                    float(entry.get("rank_metric", entry.get("score", 0.0))),
                    int(entry.get("hoops_completed", 0)),
                    int(entry.get("hoops_total", 0)),
                    int(entry.get("objects_discovered", 0)),
                    int(entry.get("objects_picked_up", 0)),
                    int(entry.get("objects_delivered", 0)),
                    int(entry.get("objects_total", 0)),
                    int(entry.get("collisions", 0)),
                    int(entry.get("crashes", 0)),
                    entry.get("completion_time_s"),
                    float(entry.get("duration_s", 120.0)),
                    float(entry.get("energy_wh", 0.0)),
                    1 if entry.get("completed") else 0,
                    time.time(),
                ),
            )
            conn.commit()
        return run_id

    def get_leaderboard(
        self,
        track: Optional[str] = None,
        mode: str = "team",  # "team", "individual", "overall"
        final_only: bool = False,
    ) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            clauses = []
            params: List[Any] = []
            if track in ("track_a", "track_b"):
                clauses.append("track = ?")
                params.append(track)
            if final_only:
                clauses.append("is_final_arena = 1")
            where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
            rows = conn.execute(
                f"SELECT * FROM competition_results {where} ORDER BY rank_metric DESC, completion_time_s ASC, created_at ASC",
                params,
            ).fetchall()
            raw = [dict(r) for r in rows]

        if mode == "individual":
            best: Dict[str, Dict[str, Any]] = {}
            for r in raw:
                key = r.get("username") or r["team_name"]
                if key not in best or r["rank_metric"] > best[key]["rank_metric"]:
                    best[key] = r
            ranked = sorted(best.values(), key=lambda x: (-x["rank_metric"], x["completion_time_s"] or 9999.0))
        elif mode == "overall":
            per_team: Dict[str, Dict[str, Any]] = {}
            best_track: Dict[tuple, Dict[str, Any]] = {}
            for r in raw:
                tk = (r["team_id"], r["track"])
                if tk not in best_track or r["rank_metric"] > best_track[tk]["rank_metric"]:
                    best_track[tk] = r
            for (tid, _trk), r in best_track.items():
                if tid not in per_team:
                    per_team[tid] = dict(r)
                    per_team[tid]["track"] = "overall"
                else:
                    per_team[tid]["score"] = round(per_team[tid]["score"] + r["score"], 2)
                    per_team[tid]["rank_metric"] = round(per_team[tid]["rank_metric"] + r["rank_metric"], 2)
                    per_team[tid]["hoops_completed"] += r["hoops_completed"]
                    per_team[tid]["objects_delivered"] += r["objects_delivered"]
                    per_team[tid]["collisions"] += r["collisions"]
                    per_team[tid]["energy_wh"] = round(per_team[tid]["energy_wh"] + r["energy_wh"], 4)
            ranked = sorted(per_team.values(), key=lambda x: -x["rank_metric"])
        else:
            best_t: Dict[str, Dict[str, Any]] = {}
            for r in raw:
                tid = r["team_id"]
                if tid not in best_t or r["rank_metric"] > best_t[tid]["rank_metric"]:
                    best_t[tid] = r
            ranked = sorted(best_t.values(), key=lambda x: (-x["rank_metric"], x["completion_time_s"] or 9999.0))

        for idx, item in enumerate(ranked):
            item["rank"] = idx + 1
            item["energy_efficiency"] = round(max(0.0, 100.0 - item["energy_wh"] * 4.5), 1)
        return ranked

    def clear_results(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM competition_results")
            conn.commit()

    def add_audit_log(self, actor: str, action: str, detail: str, team_id: Optional[str] = None) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO audit_logs (timestamp, actor, team_id, action, detail) VALUES (?, ?, ?, ?, ?)",
                (time.time(), actor, team_id, action, detail),
            )
            conn.commit()

    def get_audit_logs(self, limit: int = 80) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]
