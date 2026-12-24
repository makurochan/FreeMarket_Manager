# -*- coding: utf-8 -*-
"""整库覆盖（同步库 / 数据迁移）前对目标库的护栏。

``migrate.migrate`` 会先 DROP 目标库的全部表再从源库复制，所以有两种目标绝不能放行：

1. **目标就是当前库**：边读边删，结果整库清空。不能只比较 host 字符串——
   ``127.0.0.1`` / ``localhost`` / 本机 LAN IP 指向同一台服务器，字符串却不同。
   所以连上目标服务器取 ``@@server_uuid``，与当前库的比较，再比库名（不分大小写）。
2. **用测试库的数据覆盖非测试库**：当前是 MySQL 测试库（``freemarket_test`` 等）时，
   目标库名不在测试白名单里就拒绝——那多半就是正式库。

当前是 SQLite 时第 2 条不生效：默认后端就是 SQLite，打包版的正式数据也可能在那里。

「当前库」一律指**进程实际连着的库**，不是 ``system.db`` 里的设置：点了「切换数据库」到重启之间
两者不一致，按设置判断会把正在用的库认成别的库，迁移时先删后读把它清空。
"""
import os
from typing import Any, Dict, Optional

from . import db_settings


class UnsafeTargetError(ValueError):
    """目标库不允许被整库覆盖。"""


def _server_uuid(host: str, port: int, user: str, password: str) -> str:
    import pymysql

    conn = pymysql.connect(
        host=host, port=int(port), user=user, password=password,
        charset="utf8mb4", connect_timeout=8, autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT @@server_uuid")
            return str(cur.fetchone()[0])
    finally:
        conn.close()


def _running():
    from .database import DatabaseManager

    return DatabaseManager()


def assert_settings_applied() -> None:
    """设置里选的库与实际连着的库不一致（切换后还没重启）时，拒绝一切整库操作。"""
    d = _running().dialect
    same = db_settings.get_active_backend() == d.name
    if same and d.name == "mysql":
        cfg = db_settings.get_mysql_config()
        same = (str(cfg["host"]), int(cfg["port"]), str(cfg["database"])) == (
            str(d.host), int(d.port), str(d.database))
    if not same:
        raise UnsafeTargetError("已选择切换数据库但还没重启生效，请先重启后端再操作")


def running_identity() -> str:
    """当前连着的是哪个库：``mysql:<server_uuid>:<库名>`` / ``sqlite:<文件>``。"""
    db = _running()
    if db.dialect.name != "mysql":
        return "sqlite:" + os.path.normcase(os.path.abspath(db.dialect.db_path))
    try:
        server = db.execute_query("SELECT @@server_uuid")[0][0]
    except Exception as e:  # noqa: BLE001
        if not e.args or e.args[0] != 1193:  # 1193 = 没有这个变量（非 MySQL 官方版）；其它错误照抛
            raise
        server = f"{db.dialect.host}:{db.dialect.port}"
    return f"mysql:{server}:{str(db.dialect.database).strip().lower()}"


def is_running_on_mysql_test_db() -> bool:
    d = _running().dialect
    return d.name == "mysql" and str(d.database).strip().lower() in db_settings.test_db_names()


def _active_identity() -> Optional[Dict[str, str]]:
    d = _running().dialect
    if d.name != "mysql":
        return None
    return {
        "uuid": _server_uuid(d.host, d.port, d.user, d.password),
        "database": str(d.database or "").strip().lower(),
    }


def assert_safe_overwrite_target(target: Dict[str, Any]) -> None:
    """``target`` 需含 host / port / user / password / database。不安全时抛 ``UnsafeTargetError``。"""
    assert_settings_applied()
    target_db = str(target.get("database") or "").strip().lower()
    active = _active_identity()
    if active is None:
        return
    try:
        target_uuid = _server_uuid(target["host"], target["port"], target["user"], target["password"])
    except Exception as e:  # noqa: BLE001
        raise UnsafeTargetError(f"连不上目标服务器，无法确认它不是当前库：{e}") from e
    if target_uuid == active["uuid"] and target_db == active["database"]:
        raise UnsafeTargetError("目标就是当前正在使用的库")
    if is_running_on_mysql_test_db() and target_db not in db_settings.test_db_names():
        raise UnsafeTargetError(
            f"当前是测试库，不能用它的数据覆盖非测试库 `{target_db}`"
        )
