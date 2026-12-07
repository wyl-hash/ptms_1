# -*- coding: utf-8 -*-
"""后台到期闹钟：每 60 秒扫一次任务，到窗口就给已订阅的手机推送通知。

与桌面版 check_remind() 的规则保持一致：
  未完成 + 有截止日期 + 距今 0~1 天（今天或明天）。
额外限制：只在 08:00–22:00 之间推送（避免半夜吵人，可用环境变量调整），
每个「用户 + 任务 + 日期」每天最多推一次（reminder_log 表去重）。
"""

import os
import sqlite3
import threading
import time
import traceback
from datetime import datetime

PUSH_START_HOUR = int(os.environ.get("PTMS_PUSH_START_HOUR", "8"))
PUSH_END_HOUR = int(os.environ.get("PTMS_PUSH_END_HOUR", "22"))

_started_lock = threading.Lock()
_started = False


def start(db_path, vapid_sub):
    """启动后台线程（同一进程只启动一次）。"""
    global _started
    with _started_lock:
        if _started:
            return False
        _started = True
    thread = threading.Thread(
        target=_loop, args=(db_path, vapid_sub), name="ptms-reminder", daemon=True
    )
    thread.start()
    return True


def _loop(db_path, vapid_sub):
    time.sleep(10)  # 等服务启动完成
    while True:
        try:
            run_once(db_path, vapid_sub)
        except sqlite3.Error as exc:
            print("[reminder] 数据库暂不可用，稍后重试：", exc)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(60)


def _already_sent(conn, user_id, task_id, day):
    row = conn.execute(
        "SELECT 1 FROM reminder_log WHERE user_id=? AND task_id=? AND sent_date=?",
        (user_id, task_id, day),
    ).fetchone()
    return row is not None


def _subscriptions(conn, user_id):
    return conn.execute(
        "SELECT id, endpoint, p256dh, auth FROM push_subscription WHERE user_id=?",
        (user_id,),
    ).fetchall()


def _has_tables(conn):
    """数据库还没建表时（第一次启动、还没人访问过）直接跳过，避免刷屏报错。"""
    row = conn.execute(
        "SELECT COUNT(*) FROM sqlite_master "
        "WHERE type='table' AND name IN ('task', 'push_subscription', 'reminder_log')"
    ).fetchone()
    return row[0] == 3


def run_once(db_path, vapid_sub, now=None):
    """执行一轮检查，返回成功推送的条数（测试可直接调用）。"""
    from push_service import send

    now = now or datetime.now()
    if not (PUSH_START_HOUR <= now.hour < PUSH_END_HOUR):
        return 0

    today = now.date().isoformat()
    sent = 0
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        if not _has_tables(conn):
            return 0
        rows = conn.execute(
            """
            SELECT t.id AS task_id, t.user_id, t.title, t.deadline
            FROM task t
            WHERE t.status != 1
              AND t.deadline IS NOT NULL
              AND length(t.deadline) = 10
            """
        ).fetchall()

        for row in rows:
            try:
                due = datetime.strptime(row["deadline"], "%Y-%m-%d").date()
            except (TypeError, ValueError):
                continue
            delta = (due - now.date()).days
            if not (0 <= delta <= 1):
                continue
            if _already_sent(conn, row["user_id"], row["task_id"], today):
                continue

            subs = _subscriptions(conn, row["user_id"])
            if not subs:
                continue

            label = "今天" if delta == 0 else "明天"
            payload = {
                "title": "任务到期提醒",
                "body": "【到期提醒】任务：{}\n截止日期：{}（{}到期）".format(
                    row["title"], row["deadline"], label
                ),
                "task_id": row["task_id"],
                "url": "/tasks",
            }

            ok_any = False
            for sub in subs:
                ok, reason = send(
                    {"endpoint": sub["endpoint"], "p256dh": sub["p256dh"], "auth": sub["auth"]},
                    payload,
                    vapid_sub,
                )
                if ok:
                    ok_any = True
                    sent += 1
                elif reason in (404, 410):
                    # 订阅已失效（用户卸载/清数据），直接删掉
                    conn.execute("DELETE FROM push_subscription WHERE id=?", (sub["id"],))
                    conn.commit()

            if ok_any:
                conn.execute(
                    "INSERT OR IGNORE INTO reminder_log(user_id, task_id, sent_date) VALUES (?,?,?)",
                    (row["user_id"], row["task_id"], today),
                )
                conn.commit()
    finally:
        conn.close()
    return sent
