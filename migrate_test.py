# -*- coding: utf-8 -*-
"""验证：直接沿用桌面版已有的 todo_system.db 能否正常登录、看到数据、密码自动升级。"""

import os
import shutil
import sqlite3
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
SRC = r"D:\Users\Desktop\SoftwareEngineering_practice\second\todo_system\todo_system.db"
DST = os.path.join(BASE, "data", "migrate_test.db")

if not os.path.exists(SRC):
    print("没有找到桌面版数据库：", SRC)
    print("如果只是验证功能，直接运行 python selftest.py 即可，本脚本可以忽略。")
    raise SystemExit(0)

if os.path.exists(DST):
    os.remove(DST)
shutil.copyfile(SRC, DST)  # 只复制，绝不改动原库

os.environ["PTMS_DB"] = DST
os.environ["PTMS_SECRET_KEY"] = "migrate-test"

sys.path.insert(0, BASE)
from app import app  # noqa: E402

app.config["TESTING"] = True
client = app.test_client()


def text(resp):
    return resp.get_data(as_text=True)


r = client.post("/login", data={"username": "王远莲", "password": "123456"}, follow_redirects=True)
print("MD5 老账号登录:", "任务列表" in text(r))

r = client.get("/tasks")
body = text(r)
print("任务列表可读:", "任务列表" in body)
print("含已有任务:", any(t in body for t in ("任务", "测试")) or "暂无任务" in body)

r = client.get("/stats")
print("统计页:", "====任务统计数据====" in text(r))

conn = sqlite3.connect(DST)
users = conn.execute("SELECT username, length(password) FROM user ORDER BY id").fetchall()
print("用户密码长度:", users)
cats = conn.execute("SELECT id, name FROM category").fetchall()
tasks = conn.execute("SELECT id, title, deadline, status FROM task").fetchall()
print("分类:", cats)
print("任务:", tasks)
conn.close()

os.remove(DST)
