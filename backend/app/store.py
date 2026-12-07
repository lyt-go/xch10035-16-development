"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_ROWS

# 业务模块表；联合补查单这类流程单据放 documents 表，避免改变
# /api/overview 的 20 个业务模块口径。
MODULES_TABLE = "modules"
DOCUMENTS_TABLE = "documents"


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS documents (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def transaction(self, *, modules=(), documents=()):
        """一个写事务覆盖多个表/模块，读到的是同一份快照，避免嵌套写锁。

        modules/documents 里点到的集合会由本事务负责回写；未点到的模块仍然
        通过同一连接按需读取。
        """
        targets = [(MODULES_TABLE, name) for name in modules]
        targets += [(DOCUMENTS_TABLE, name) for name in documents]
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records = {
                target: self._read_table(db, target[0], target[1])
                for target in targets
            }
            token = self.active.set((db, records))
            try:
                yield records
                for (table, name), values in records.items():
                    db.execute(
                        "INSERT INTO {} (name, records) VALUES (?,?) "
                        "ON CONFLICT(name) DO UPDATE SET records=excluded.records".format(
                            table
                        ),
                        (name, json.dumps(values, ensure_ascii=False)),
                    )
            finally:
                self.active.reset(token)

    @contextmanager
    def edit(self, module):
        with self.transaction(modules=(module,)):
            yield

    @staticmethod
    def _read_table(db, table, name):
        row = db.execute(
            "SELECT records FROM {} WHERE name=?".format(table), (name,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def _current(self, table, name):
        active = self.active.get()
        if active:
            db, records = active
            key = (table, name)
            if key in records:
                return records[key]
            return self._read_table(db, table, name)
        with closing(self.connect()) as db:
            return self._read_table(db, table, name)

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        return self._current(MODULES_TABLE, module)

    def documents(self, name):
        """流程单据集合（联合补查单等），与业务模块分开存放。"""
        return self._current(DOCUMENTS_TABLE, name)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def find_document(self, name, entry_id):
        return next(
            (row for row in self.documents(name) if row.get("id") == entry_id), None
        )

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
