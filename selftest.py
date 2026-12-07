# -*- coding: utf-8 -*-
"""对等性冒烟测试：验证网页版与桌面版 PTMS3.py 的行为一致。

运行:  python selftest.py
"""

import base64
import hashlib
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
TEST_DB = os.path.join(BASE, "data", "selftest.db")
if os.path.exists(TEST_DB):
    os.remove(TEST_DB)

os.environ["PTMS_DB"] = TEST_DB
os.environ["PTMS_SECRET_KEY"] = "selftest-secret"
os.environ["PTMS_ENABLE_SCHEDULER"] = "0"  # 测试时不要启动后台线程

sys.path.insert(0, BASE)
from app import app  # noqa: E402

app.config["TESTING"] = True

failures = []


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        failures.append(msg)


def text(resp):
    return resp.get_data(as_text=True)


def qs(**kwargs):
    return kwargs


client = app.test_client()

TODAY = date.today()
D_TODAY = TODAY.strftime("%Y-%m-%d")
D_TOMORROW = (TODAY + timedelta(days=1)).strftime("%Y-%m-%d")
D_YESTERDAY = (TODAY - timedelta(days=1)).strftime("%Y-%m-%d")

# ======================= 未登录 & 登录页 =======================
r = client.get("/tasks")
check(r.status_code == 302 and "/login" in r.headers["Location"], "未登录访问任务列表跳转登录")

r = client.get("/login")
check(r.status_code == 200 and "个人待办事项管理系统" in text(r), "登录页可访问")

r = client.get("/register")
check(r.status_code == 200 and "注册新账号" in text(r), "注册页可访问")

# ======================= 注册 / 登录 =======================
r = client.post("/register", data={"username": "张三", "password": "123456"}, follow_redirects=True)
check("注册成功" in text(r), "注册新用户")

r = client.post("/register", data={"username": "张三", "password": "123456"}, follow_redirects=True)
check("用户名已存在" in text(r), "重复用户名被拦截")

r = client.post("/register", data={"username": "", "password": ""}, follow_redirects=True)
check("用户名密码不能为空" in text(r), "空用户名/密码被拦截")

r = client.post("/login", data={"username": "张三", "password": "bad"}, follow_redirects=True)
check("用户名或密码错误" in text(r), "错误密码被拒绝")

r = client.post("/login", data={"username": "张三", "password": "123456"}, follow_redirects=True)
check("任务列表" in text(r), "登录成功进入任务列表")

# ======================= 分类 =======================
r = client.post("/categories", data={"name": "学习"}, follow_redirects=True)
check("新增分类成功" in text(r), "新增分类")

r = client.post("/categories", data={"name": "工作"}, follow_redirects=True)
check("工作" in text(r) and "学习" in text(r), "分类列表显示两个分类")

# ======================= 新增任务 =======================
def add_task(title, content, priority, deadline, category):
    return client.post(
        "/tasks/new",
        data={"title": title, "content": content, "priority": priority,
              "deadline": deadline, "category": category},
        follow_redirects=True,
    )


r = add_task("写课程设计报告", "第一章 需求分析", "3", D_TOMORROW, "学习")
check("任务添加完毕" in text(r) and "写课程设计报告" in text(r), "新增任务（明天到期）")

r = add_task("复习数据库", "B+ 树", "1", D_TODAY, "工作")
check("复习数据库" in text(r), "新增任务（今天到期）")

r = add_task("提交实验报告", "实验三", "2", D_YESTERDAY, "学习")
check("提交实验报告" in text(r), "新增任务（昨天到期）")

r = add_task("无分类任务", "", "", "", "")
check("无分类任务" in text(r), "新增任务（无分类、无截止时间）")

r = add_task("", "空标题", "", "", "")
check("标题必填" in text(r), "空标题被拦截（标题必填）")

# ======================= 列表与状态推导 =======================
r = client.get("/tasks")
body = text(r)
check(body.count("<tr>") >= 5, "列表显示 4 条任务")
check("待完成" in body and "延期" in body and "tag-done" not in body, "状态推导：待完成 + 延期")

r = client.get("/tasks", query_string=qs(status="全部"))
check("写课程设计报告" in text(r), "状态筛选=全部")

r = client.get("/tasks", query_string=qs(status="待完成"))
body_pending = text(r)
check("写课程设计报告" in body_pending and "无分类任务" in body_pending, "状态筛选=待完成")
check("复习数据库" not in body_pending and "提交实验报告" not in body_pending, "待完成不包含延期任务")

r = client.get("/tasks", query_string=qs(status="延期"))
body_delay = text(r)
check("复习数据库" in body_delay, "今天到期的任务算「延期」（与桌面版 datetime 比较一致）")
check("提交实验报告" in body_delay, "昨天到期的任务算「延期」")

r = client.get("/tasks", query_string=qs(status="已完成"))
check("写课程设计报告" not in text(r), "状态筛选=已完成（此时为空）")

r = client.get("/tasks", query_string=qs(cat="学习"))
body_cat = text(r)
check("写课程设计报告" in body_cat and "提交实验报告" in body_cat, "分类筛选=学习")
check("复习数据库" not in body_cat and "无分类任务" not in body_cat, "分类筛选排除其他分类与无分类任务")

r = client.get("/tasks", query_string=qs(start=D_TODAY))
body_start = text(r)
check("写课程设计报告" in body_start and "复习数据库" in body_start, "起始日期筛选包含当天及以后")
check("提交实验报告" not in body_start, "起始日期筛选排除更早的任务")
check("无分类任务" in body_start, "无截止时间的任务不受日期筛选影响（与桌面版一致）")

r = client.get("/tasks", query_string=qs(end=D_YESTERDAY))
body_end = text(r)
check("提交实验报告" in body_end and "写课程设计报告" not in body_end, "截止日期筛选排除更晚的任务")

# ======================= 关键词搜索（独立模式） =======================
r = client.get("/tasks", query_string=qs(q="报告"))
body_q = text(r)
check("写课程设计报告" in body_q and "提交实验报告" in body_q and "复习数据库" not in body_q, "关键词搜索只返回匹配项")

r = client.get("/tasks", query_string=qs(q="报告", status="已完成"))
check("写课程设计报告" in text(r), "搜索模式不叠加状态筛选（与桌面版 search() 一致）")

# ======================= 详情 / 编辑 =======================
conn = sqlite3.connect(TEST_DB)
conn.row_factory = sqlite3.Row
tid = conn.execute("SELECT id FROM task WHERE title='写课程设计报告'").fetchone()["id"]
tid2 = conn.execute("SELECT id FROM task WHERE title='复习数据库'").fetchone()["id"]
tid3 = conn.execute("SELECT id FROM task WHERE title='提交实验报告'").fetchone()["id"]
conn.close()

r = client.get(f"/tasks/{tid}")
body_detail = text(r)
check("写课程设计报告" in body_detail and "第一章 需求分析" in body_detail, "任务详情页内容")
check("学习" in body_detail and ">3<" in body_detail.replace(" ", ""), "任务详情页优先级与分类")

r = client.post(
    f"/tasks/{tid}/edit",
    data={"title": "写课程设计报告（终稿）", "content": "补充测试", "priority": "2",
          "deadline": D_TOMORROW, "category": "学习"},
    follow_redirects=True,
)
check("任务修改完毕" in text(r) and "写课程设计报告（终稿）" in text(r), "编辑任务")

r = client.post(
    f"/tasks/{tid}/edit",
    data={"title": "", "content": "", "priority": "", "deadline": "", "category": ""},
    follow_redirects=True,
)
check("标题必填" in text(r), "编辑时空标题被拦截")

r = client.get("/tasks/999999")
check(r.status_code == 302, "访问不存在的任务被重定向")

# ======================= 标记完成 =======================
r = client.post(f"/tasks/{tid2}/done", follow_redirects=True)
check("任务已标记为完成" in text(r), "标记任务完成")

r = client.get("/tasks", query_string=qs(status="已完成"))
check("复习数据库" in text(r), "标记后出现在「已完成」筛选里")

# ======================= 统计（与 stat_task 一致） =======================
r = client.get("/stats")
body_stats = text(r)
check("====任务统计数据====" in body_stats, "统计页标题")
check("总任务数：4" in body_stats, "统计：总任务数 4")
check("已完成：1" in body_stats, "统计：已完成 1")
check("待完成：3" in body_stats, "统计：待完成 3")
check("延期任务：1" in body_stats, "统计：延期 1（仅未完成且过期的任务）")

# ======================= 到期提醒接口 =======================
r = client.get("/api/reminders")
data = r.get_json()
ids = [t["id"] for t in data["tasks"]]
check(tid in ids, "提醒包含明天到期的任务")
check(tid3 not in ids, "提醒不包含已过期任务")
check(tid2 not in ids, "提醒不包含已完成任务")
check(len(ids) == 1, "提醒数量正确")

# ======================= 分类改名 / 删除 =======================
conn = sqlite3.connect(TEST_DB)
cid = conn.execute("SELECT id FROM category WHERE name='工作'").fetchone()[0]
conn.close()

r = client.post(f"/categories/{cid}/rename", data={"name": "工作(旧)"}, follow_redirects=True)
check("分类名称已修改" in text(r), "分类改名")

r = client.post(f"/categories/{cid}/delete", follow_redirects=True)
check("分类已删除，下属任务置为无分类" in text(r), "删除分类")

conn = sqlite3.connect(TEST_DB)
cat_of_t2 = conn.execute("SELECT category_id FROM task WHERE id=?", (tid2,)).fetchone()[0]
conn.close()
check(cat_of_t2 is None, "删除分类后任务变为无分类")

# ======================= 删除任务 =======================
r = client.post(f"/tasks/{tid3}/delete", follow_redirects=True)
check("任务已删除" in text(r), "删除任务")
r = client.get("/tasks")
check("提交实验报告" not in text(r), "删除后列表不再显示")

# ======================= 越权隔离 =======================
other = app.test_client()
other.post("/register", data={"username": "李四", "password": "123456"})
other.post("/login", data={"username": "李四", "password": "123456"})

r = other.post(f"/tasks/{tid}/delete", follow_redirects=True)
check("任务不存在" in text(r), "不能删除别人的任务")
r = other.get("/tasks")
check("写课程设计报告" not in text(r), "别人的任务不出现在自己的列表里")
r = other.get(f"/tasks/{tid}")
check(r.status_code == 302, "不能查看别人的任务详情")

conn = sqlite3.connect(TEST_DB)
alive = conn.execute("SELECT COUNT(*) FROM task WHERE id=?", (tid,)).fetchone()[0]
conn.close()
check(alive == 1, "越权删除未生效")

# ======================= 修改密码 =======================
r = client.post(
    "/change-password",
    data={"username": "张三", "old_password": "wrong", "new_password": "newpass"},
    follow_redirects=True,
)
check("原密码错误" in text(r), "修改密码：原密码错误")

r = client.post(
    "/change-password",
    data={"username": "不存在", "old_password": "123456", "new_password": "newpass"},
    follow_redirects=True,
)
check("用户不存在" in text(r), "修改密码：用户不存在")

r = client.post(
    "/change-password",
    data={"username": "张三", "old_password": "123456", "new_password": "newpass"},
    follow_redirects=True,
)
check("密码修改成功" in text(r), "修改密码成功")

client2 = app.test_client()
r = client2.post("/login", data={"username": "张三", "password": "newpass"}, follow_redirects=True)
check("任务列表" in text(r), "新密码可以登录")

# ======================= 密码存储 / MD5 兼容 =======================
conn = sqlite3.connect(TEST_DB)
stored = conn.execute("SELECT password FROM user WHERE username='张三'").fetchone()[0]
check(len(stored) > 32, "新密码存储为加盐哈希（非 32 位 MD5）")

conn.execute(
    "INSERT INTO user(username, password, create_time) VALUES (?,?,?)",
    ("老用户", hashlib.md5(b"123456").hexdigest(), "2024-01-01 00:00:00"),
)
conn.commit()
conn.close()

client3 = app.test_client()
r = client3.post("/login", data={"username": "老用户", "password": "123456"}, follow_redirects=True)
check("任务列表" in text(r), "兼容桌面版 MD5 老密码登录")

conn = sqlite3.connect(TEST_DB)
upgraded = conn.execute("SELECT password FROM user WHERE username='老用户'").fetchone()[0]
conn.close()
check(len(upgraded) > 32, "MD5 老密码登录后自动升级为加盐哈希")

# ======================= PWA / 手机安装 =======================
r = client.get("/manifest.webmanifest")
manifest_text = r.get_data(as_text=True)
check(r.status_code == 200 and "个人待办事项管理系统" in manifest_text, "manifest 可访问")
check('"display": "standalone"' in manifest_text, "manifest 是 standalone 应用（可安装）")

r = client.get("/sw.js")
sw_text = r.get_data(as_text=True)
check(r.status_code == 200 and '"push"' in sw_text, "Service Worker 可访问且含 push 处理")
check(r.headers.get("Service-Worker-Allowed") == "/", "Service Worker 作用域为根路径")

r = client.get("/static/icons/icon-192.png")
check(r.status_code == 200 and len(r.data) > 500, "PWA 图标存在")

r = client.get("/tasks")
body = text(r)
check('rel="manifest"' in body and "apple-touch-icon" in body, "页面包含 PWA 声明")

# ======================= 推送订阅 =======================
r = client.get("/api/push/public-key")
key = (r.get_json() or {}).get("key", "")
raw_key = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
check(len(raw_key) == 65 and raw_key[0] == 4, "VAPID 公钥可获取且格式正确")

r = client.post(
    "/api/push/subscribe",
    json={
        "endpoint": "https://example.com/push/selftest-endpoint",
        "keys": {"p256dh": "B" * 87, "auth": "a" * 22},
    },
)
check(r.status_code == 200 and (r.get_json() or {}).get("ok"), "保存手机推送订阅")

conn = sqlite3.connect(TEST_DB)
sub_count = conn.execute("SELECT COUNT(*) FROM push_subscription").fetchone()[0]
conn.close()
check(sub_count == 1, "订阅已写入数据库")

anon = app.test_client()
r = anon.post("/api/push/subscribe", json={"endpoint": "x", "keys": {}})
check(r.status_code == 302, "未登录不能提交推送订阅")

# ======================= 后台到期闹钟 =======================
import push_service  # noqa: E402
import scheduler as sched_mod  # noqa: E402

pushed = []


def fake_send(subscription, payload, vapid_sub):
    pushed.append(payload)
    return True, None


real_send = push_service.send
push_service.send = fake_send
try:
    night = datetime.now().replace(hour=3, minute=0, second=0, microsecond=0)
    check(sched_mod.run_once(TEST_DB, "mailto:t@example.com", now=night) == 0, "深夜不推送")

    day = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
    first = sched_mod.run_once(TEST_DB, "mailto:t@example.com", now=day)
    check(first >= 1 and pushed, "后台闹钟推送了到期任务")
    check("写课程设计报告（终稿）" in pushed[0]["body"], "推送内容包含任务标题与截止日期")

    second = sched_mod.run_once(TEST_DB, "mailto:t@example.com", now=day)
    check(second == 0, "同一天同一任务不重复推送")
finally:
    push_service.send = real_send

# ======================= 退出 =======================
r = client.get("/logout", follow_redirects=True)
check("已退出登录" in text(r), "退出登录")

if os.path.exists(TEST_DB):
    os.remove(TEST_DB)

print()
if failures:
    print(f"共 {len(failures)} 项未通过：")
    for item in failures:
        print("  -", item)
    sys.exit(1)
print("全部通过 ✔")
