# -*- coding: utf-8 -*-
"""后端间数据迁移：在 SQLite 与 MySQL 之间建表并拷贝全部业务数据。

设计：源库用当前运行的 ``DatabaseManager``（后端无关，写 SQLite 风格 SQL 即可）；
目标库用一个「新建的 dialect 实例」配上最小执行器 ``_TargetExecutor``，从而与
``DatabaseManager`` 单例解耦——迁移期间同时操作「当前库（源）」与「目标库」。

**目标库的旧数据留到最后一刻才动**：先拷进暂存表（SQLite 是暂存文件），逐表校验通过后再一次性换上。
中途断网 / 进程被关 / 某张表建不出来，目标库都还是原来那份——它往往就是唯一的备份。

供两处复用：数据库管理页的迁移与同步库、命令行 tools/clone_mysql_to_test.py。
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import contextmanager
from typing import Any, Dict, List

log = logging.getLogger(__name__)

BATCH = 500

#: 目标 MySQL 库里的暂存表 / 换下来的旧表前缀。正常结束时两种都不会留下
STAGE_PREFIX = "__new_"
RETIRED_PREFIX = "__old_"


def is_leftover_table(name: str) -> bool:
    """上次迁移中断留下的暂存表 / 旧表。"""
    return str(name).startswith((STAGE_PREFIX, RETIRED_PREFIX))


def _sanitize_datetime_value(v):
    """净化 DATETIME 列值：把 SQLite 老数据里残留的字面量 'CURRENT_TIMESTAMP'、空串等
    非法值转为 None（由目标库列默认/NULL 接管），避免 MySQL 严格模式报 1292。
    合法时间字符串（含数字）原样保留。"""
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        if not s or not any(ch.isdigit() for ch in s):
            return None
    return v


class _TargetExecutor:
    """最小执行器：给定一个 dialect，提供其 DDL/内省/写入所需的 execute_* 与 get_connection，
    独立于 DatabaseManager 单例（用于操作迁移「目标库」）。"""

    def __init__(self, dialect):
        self.dialect = dialect

    @contextmanager
    def get_connection(self):
        conn = self.dialect.connect()
        try:
            yield conn
        finally:
            conn.close()

    def execute_query(self, sql: str, params: tuple = ()) -> List[tuple]:
        with self.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(sql, params)
            return cur.fetchall()

    def execute_update(self, sql: str, params: tuple = ()) -> int:
        with self.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            return cur.rowcount

    def execute_many(self, sql: str, params_list: List[tuple]) -> int:
        with self.get_connection() as conn:
            cur = conn.cursor()
            cur.executemany(sql, params_list)
            conn.commit()
            return cur.rowcount

    # DDL / 内省委托给 dialect
    def table_exists(self, table: str) -> bool:
        return self.dialect.table_exists(self, table)

    def get_table_columns(self, table: str) -> List[Dict[str, Any]]:
        return self.dialect.get_table_columns(self, table)

    def create_table(self, table, columns, indexes=None) -> bool:
        return self.dialect.create_table(self, table, columns, indexes)


def _model_columns(model) -> List[Dict[str, Any]]:
    return [
        {
            'name': fname,
            'type': fdef['type'],
            'primary_key': fdef.get('primary_key', False),
            'autoincrement': fdef.get('autoincrement', False),
            'not_null': fdef.get('not_null', False),
            'unique': fdef.get('unique', False),
            'default': fdef.get('default'),
            'max_length': fdef.get('max_length'),
            'mysql_type': fdef.get('mysql_type'),
        }
        for fname, fdef in model.get_fields().items()
    ]


class _SnapshotSource:
    """源库的一致快照：整次拷贝在同一个只读事务里读，期间源库的写入不影响结果（也不被阻塞）。
    否则先拷的表是改前、后拷的表是改后，拿来恢复时各表对不上。"""

    def __init__(self, dialect):
        self.dialect = dialect
        self._conn = None

    def __enter__(self) -> "_SnapshotSource":
        self._conn = self.dialect.connect()
        if self.dialect.name == "mysql":
            cur = self._conn.raw.cursor()
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        else:
            self._conn.isolation_level = None
            self._conn.execute("BEGIN")
        return self

    def __exit__(self, *_exc) -> None:
        try:
            self._conn.rollback()
        except Exception:  # noqa: BLE001 只读事务，回滚失败无所谓
            pass
        self._conn.close()

    def execute_query(self, sql: str, params: tuple = ()) -> List[tuple]:
        cur = self._conn.cursor()
        cur.execute(sql, params)
        return cur.fetchall()

    def table_exists(self, table: str) -> bool:
        return self.dialect.table_exists(self, table)

    def get_table_columns(self, table: str) -> List[Dict[str, Any]]:
        return self.dialect.get_table_columns(self, table)


def build_target_schema(target: _TargetExecutor, models, prefix: str = "") -> None:
    """按模型定义在目标库建出全部表。建不出来就抛错（方言只打印并返回 False）。"""
    for model in models:
        table = prefix + model.get_table_name()
        if not target.create_table(table, _model_columns(model), model.get_indexes()):
            raise RuntimeError(f"目标库建表 {model.get_table_name()} 失败，详见后端日志")


def copy_all_data(source_db, target: _TargetExecutor, models, prefix: str = "") -> List[Dict[str, Any]]:
    """把源库各表数据拷入目标库里名字带 ``prefix`` 的空表（仅拷两侧都存在的列）。返回逐表统计。"""
    summary: List[Dict[str, Any]] = []
    for model in models:
        table = model.get_table_name()
        staged = prefix + table
        if not source_db.table_exists(table):
            summary.append({"table": table, "src": 0, "dst": 0, "status": "源无此表"})
            continue
        tgt_cols = {c["name"] for c in target.get_table_columns(staged)}
        src_cols = [c["name"] for c in source_db.get_table_columns(table)]
        cols = [c for c in src_cols if c in tgt_cols]
        if not cols:
            summary.append({"table": table, "src": 0, "dst": 0, "status": "无公共列"})
            continue

        col_sql = ", ".join(f"[{c}]" for c in cols)
        ph = ", ".join(["?"] * len(cols))
        insert_sql = f"INSERT INTO [{staged}] ({col_sql}) VALUES ({ph})"

        # DATETIME 列下标：拷贝时净化非法时间值（如残留的 'CURRENT_TIMESTAMP'）
        fdefs = model.get_fields()
        dt_idx = [
            i for i, c in enumerate(cols)
            if 'DATE' in str(fdefs.get(c, {}).get('type', '')).upper()
            or 'TIME' in str(fdefs.get(c, {}).get('type', '')).upper()
        ]

        rows = source_db.execute_query(f"SELECT {col_sql} FROM [{table}]")
        for i in range(0, len(rows), BATCH):
            chunk = rows[i:i + BATCH]
            if dt_idx:
                params = []
                for r in chunk:
                    row = list(r)
                    for j in dt_idx:
                        row[j] = _sanitize_datetime_value(row[j])
                    params.append(tuple(row))
            else:
                params = [tuple(r) for r in chunk]
            target.execute_many(insert_sql, params)

        src_count = source_db.execute_query(f"SELECT COUNT(*) FROM [{table}]")[0][0]
        dst_count = target.execute_query(f"SELECT COUNT(*) FROM [{staged}]")[0][0]
        summary.append({
            "table": table, "src": int(src_count), "dst": int(dst_count),
            "status": "OK" if src_count == dst_count else "行数不一致",
        })
    return summary


def _neutralize_tasks(target: _TargetExecutor, prefix: str = "") -> None:
    """副本里还没跑完的任务一律落成「已取消」。

    任务队列是对真实煤炉 / 雅虎账号的操作指令，拷走之后源库会照常把它们执行完；副本以后被切成
    当前库时，worker 会再执行一遍（重复出品 / 重复发货）。出品的预扣减不释放：拿不准有没有挂上，
    交给完整的在售同步或 TTL。
    """
    target.execute_update(
        f"UPDATE [{prefix}task_queue] SET [status] = 'canceled', [active_dedup_key] = NULL, "
        "[finished_at] = ?, [error] = ? WHERE [status] IN ('pending', 'running')",
        (int(time.time()), "复制数据库时仍未完成，副本中不再执行"),
    )
    target.execute_update(
        f"UPDATE [{prefix}todo_items] SET [ship_qr_state] = 'failed' WHERE [ship_qr_state] = 'shipping'"
    )


def _fill(source_db, target: _TargetExecutor, models, prefix: str = "") -> List[Dict[str, Any]]:
    """建表 + 拷贝 + 校验，写进带 ``prefix`` 的空表。"""
    build_target_schema(target, models, prefix)
    with _SnapshotSource(source_db.dialect) as src:
        summary = copy_all_data(src, target, models, prefix)
    if all(s["status"] == "源无此表" for s in summary):
        raise RuntimeError("源库里没有任何本系统的表，已取消")
    _neutralize_tasks(target, prefix)
    return summary


def _drop_leftovers(target: _TargetExecutor) -> None:
    for t in target.dialect.get_all_tables(target):
        if is_leftover_table(t):
            target.dialect.drop_table(target, t)


def _migrate_mysql(source_db, dialect, models) -> List[Dict[str, Any]]:
    target = _TargetExecutor(dialect)
    dialect.setup()
    _drop_leftovers(target)
    try:
        summary = _fill(source_db, target, models, STAGE_PREFIX)
        if not _bad(summary):
            existing = set(dialect.get_all_tables(target))
            moves = []
            for model in models:
                t = model.get_table_name()
                if t in existing:
                    moves.append(f"`{t}` TO `{RETIRED_PREFIX}{t}`")
                moves.append(f"`{STAGE_PREFIX}{t}` TO `{t}`")
            # 一条 RENAME 改全部表：MySQL 8 保证要么全换、要么全不换
            target.execute_update("RENAME TABLE " + ", ".join(moves))
    finally:
        try:
            _drop_leftovers(target)
        except Exception:  # noqa: BLE001 清不掉只占空间，下次开头会再清
            log.warning("[migrate] 清理暂存表失败", exc_info=True)
    return summary


def _remove_sqlite(path: str) -> None:
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(path + suffix):
            os.remove(path + suffix)


def _migrate_sqlite(source_db, dialect, models) -> List[Dict[str, Any]]:
    from .dialects.sqlite import SqliteDialect

    final, staged, retired = dialect.db_path, dialect.db_path + ".new", dialect.db_path + ".old"
    _remove_sqlite(staged)
    try:
        tmp = SqliteDialect(staged)
        tmp.setup()
        target = _TargetExecutor(tmp)
        summary = _fill(source_db, target, models)
        if _bad(summary):
            return summary
        with target.get_connection() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        _remove_sqlite(retired)
        # 连同 -wal 一起挪开：留下旧 -wal 会被当成新文件的日志
        for suffix in ("-wal", "-shm", ""):
            if os.path.exists(final + suffix):
                os.replace(final + suffix, retired + suffix)
        try:
            os.replace(staged, final)
        except OSError:
            for suffix in ("", "-wal", "-shm"):
                if os.path.exists(retired + suffix):
                    os.replace(retired + suffix, final + suffix)
            raise
        _remove_sqlite(retired)
        return summary
    finally:
        try:
            _remove_sqlite(staged)
        except OSError:
            log.warning("[migrate] 清理暂存文件失败：%s", staged)


def _bad(summary: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [s for s in summary if s["status"] in ("行数不一致", "无公共列")]


def migrate(source_db, target_dialect, models) -> Dict[str, Any]:
    """把源库整库覆盖到目标库，返回 {ok, tables, mismatch}。

    ``ok`` 为 False 或抛异常时，目标库保持原样。
    """
    run = _migrate_sqlite if target_dialect.name == "sqlite" else _migrate_mysql
    summary = run(source_db, target_dialect, models)
    mismatch = _bad(summary)
    return {"ok": not mismatch, "tables": summary, "mismatch": mismatch}
