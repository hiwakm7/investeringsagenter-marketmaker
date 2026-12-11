"""Meddelandebuss: agenterna rapporterar till varandra via en tabell i databasen.

Det gör att varje agent kan köras separat (även i olika processer) och att allt
som skickats finns kvar som en spårbar logg.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .storage import Storage, utcnow

# Ämnen (topics) som används i systemet
DATA_UPDATE = "data.update"          # 02 -> alla
ANALYSIS = "analysis.report"         # 03 -> 00, 01
SIGNALS = "signal.proposal"          # 05 -> 01, 00
RISK_REVIEW = "risk.review"          # 01 -> 00
OPS_HEALTH = "ops.health"            # 04 -> 00
OPS_ERROR = "ops.error"              # alla -> 04
REPORT = "report.published"          # 00 -> alla


@dataclass
class Message:
    id: int
    ts: str
    sender: str
    recipient: str
    topic: str
    severity: str
    payload: dict


class MessageBus:
    def __init__(self, store: Storage):
        self.store = store

    def publish(self, sender: str, recipient: str, topic: str, payload: dict,
                severity: str = "info") -> int:
        with self.store.conn() as c:
            cur = c.execute(
                "INSERT INTO messages (ts, sender, recipient, topic, severity, payload) "
                "VALUES (?,?,?,?,?,?)",
                (utcnow(), sender, recipient, topic, severity,
                 json.dumps(payload, ensure_ascii=False, default=_json_default)))
            return cur.lastrowid

    def latest(self, topic: str, sender: str | None = None) -> Message | None:
        q = "SELECT * FROM messages WHERE topic=?"
        params: list[Any] = [topic]
        if sender:
            q += " AND sender=?"
            params.append(sender)
        q += " ORDER BY id DESC LIMIT 1"
        with self.store.conn() as c:
            row = c.execute(q, params).fetchone()
        return _row(row) if row else None

    def inbox(self, recipient: str, topic: str | None = None, mark: bool = True,
              limit: int = 200) -> list[Message]:
        """Olästa meddelanden till en mottagare ('*' = broadcast räknas också)."""
        q = "SELECT * FROM messages WHERE consumed=0 AND (recipient=? OR recipient='*')"
        params: list[Any] = [recipient]
        if topic:
            q += " AND topic=?"
            params.append(topic)
        q += " ORDER BY id LIMIT ?"
        params.append(limit)
        with self.store.conn() as c:
            rows = c.execute(q, params).fetchall()
            if mark and rows:
                c.executemany("UPDATE messages SET consumed=1 WHERE id=?", [(r[0],) for r in rows])
        return [_row(r) for r in rows]

    def recent(self, topic: str | None = None, severity: str | None = None,
               since: str | None = None, limit: int = 100) -> list[Message]:
        q = "SELECT * FROM messages WHERE 1=1"
        params: list[Any] = []
        if topic:
            q += " AND topic=?"; params.append(topic)
        if severity:
            q += " AND severity=?"; params.append(severity)
        if since:
            q += " AND ts>=?"; params.append(since)
        q += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self.store.conn() as c:
            return [_row(r) for r in c.execute(q, params).fetchall()]

    def prune(self, older_than_iso: str, topics: list[str] | None = None) -> int:
        q, p = "DELETE FROM messages WHERE ts < ?", [older_than_iso]
        if topics:
            q += f" AND topic IN ({','.join('?' * len(topics))})"
            p += topics
        with self.store.conn() as c:
            return c.execute(q, p).rowcount

    def count(self, topic: str, since: str | None = None) -> int:
        q, p = "SELECT COUNT(*) FROM messages WHERE topic=?", [topic]
        if since:
            q += " AND ts>=?"; p.append(since)
        with self.store.conn() as c:
            return c.execute(q, p).fetchone()[0]


def _row(r) -> Message:
    return Message(id=r[0], ts=r[1], sender=r[2], recipient=r[3], topic=r[4],
                   severity=r[5], payload=json.loads(r[6]))


def _json_default(o):
    import numpy as np
    import pandas as pd
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, (pd.Timestamp,)):
        return o.isoformat()
    return str(o)
