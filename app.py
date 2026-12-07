# -*- coding: utf-8 -*-
"""
个人待办事项管理系统 —— Flask 网页版
====================================

本文件是按 PTMS3.py（Tkinter 桌面版）**重新实现**的网页版本：
- 不导入、不修改 PTMS3.py，两者完全独立；
- 数据表结构、业务方法、页面字段、提示文案与桌面版保持一致；
- 只把界面层从 Tkinter 换成 Flask 路由 + Jinja2 模板，以便部署到免费服务器。

功能对照（与桌面版一致）：
  登录 / 注册 / 修改密码
  任务：新增、编辑、查看详情、标记完成、删除
  列表：状态筛选（全部/待完成/已完成/延期）、分类筛选、起止日期筛选、关键词搜索
  分类：新增、改名、删除（删除后该分类下任务置为无分类）
  统计：总任务数、已完成、待完成、延期任务
  到期提醒：未完成任务在「今天 / 明天」到期时弹窗 + 蜂鸣，每 60 秒检查一次

本地运行：  python app.py            → http://127.0.0.1:5000
生产运行：  gunicorn app:app --bind 0.0.0.0:$PORT
"""

import hashlib
import os
import secrets
import sqlite3
import time
from datetime import datetime
from functools import wraps

from flask import (Flask, flash, g, jsonify, make_response, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from push_service import get_keys

# ===================== 基础配置 =====================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.environ.get("PTMS_DB") or os.path.join(DATA_DIR, "todo_system.db")

# 桌面版运行在本地（东八区）。免费服务器多为 UTC，
# 设置 PTMS_TZ=Asia/Shanghai 可让「今天 / 明天」的判断与桌面版一致。
_tz = os.environ.get("PTMS_TZ")
if _tz and hasattr(time, "tzset"):
    os.environ["TZ"] = _tz
    time.tzset()

# 密码存储模式：hash = 加盐哈希（默认，公网部署更安全）；
# md5 = 与桌面版完全一致。两种模式都能校验已有的 MD5 旧密码。
PASSWORD_MODE = os.environ.get("PTMS_PASSWORD_MODE", "hash").strip().lower()


def load_secret_key():
    """优先用环境变量；否则在 data/ 下生成一次并复用，避免重启后登录态全部失效。"""
    key = os.environ.get("PTMS_SECRET_KEY")
    if key:
        return key
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        key_file = os.path.join(DATA_DIR, "secret_key")
        if os.path.exists(key_file):
            with open(key_file, "r", encoding="utf-8") as f:
                saved = f.read().strip()
            if saved:
                return saved
        key = secrets.token_hex(32)
        with open(key_file, "w", encoding="utf-8") as f:
            f.write(key)
        return key
    except OSError:
        # 目录不可写时退化为进程内随机值（重启后需要重新登录）
        return secrets.token_hex(32)


app = Flask(__name__)
app.config.update(
    SECRET_KEY=load_secret_key(),
    DATABASE=DB_PATH,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

# Web Push 的 VAPID 联系邮箱（推送服务要求填一个联系方式）
VAPID_SUB = os.environ.get("PTMS_VAPID_SUB", "mailto:admin@example.com")

STATUS_ALL = "全部"
CATEGORY_ALL = "全部分类"


# ===================== 数据层（与桌面版一致） =====================
class DBHelper:
    """SQLite 封装。Web 环境每个请求一个连接，由 Flask 的 g 统一关闭。"""

    def __init__(self, db_name=None):
        db_name = db_name or app.config["DATABASE"]
        folder = os.path.dirname(os.path.abspath(db_name))
        if folder:
            os.makedirs(folder, exist_ok=True)
        self.conn = sqlite3.connect(db_name, timeout=15)
        self.conn.row_factory = sqlite3.Row
        self.cursor = self.conn.cursor()
        self.cursor.execute("PRAGMA foreign_keys=ON")
        self.create_table()

    def create_table(self):
        # 用户表 增加创建时间
        self.cursor.execute(
            '''
            CREATE TABLE IF NOT EXISTS user (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                create_time TEXT
            )
            '''
        )
        # 分类表
        self.cursor.execute(
            '''
            CREATE TABLE IF NOT EXISTS category (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES user(id)
            )
            '''
        )
        # 任务表
        self.cursor.execute(
            '''
            CREATE TABLE IF NOT EXISTS task (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                content TEXT,
                priority INTEGER,
                deadline TEXT,
                category_id INTEGER,
                status INTEGER DEFAULT 0,
                FOREIGN KEY(user_id) REFERENCES user(id),
                FOREIGN KEY(category_id) REFERENCES category(id)
            )
            '''
        )
        # 手机推送订阅（一个用户可有多台设备）
        self.cursor.execute(
            '''
            CREATE TABLE IF NOT EXISTS push_subscription (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                endpoint TEXT UNIQUE NOT NULL,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL,
                ua TEXT,
                create_time TEXT,
                FOREIGN KEY(user_id) REFERENCES user(id)
            )
            '''
        )
        # 提醒发送记录，保证同一任务的同一天只推送一次
        self.cursor.execute(
            '''
            CREATE TABLE IF NOT EXISTS reminder_log (
                user_id INTEGER NOT NULL,
                task_id INTEGER NOT NULL,
                sent_date TEXT NOT NULL,
                PRIMARY KEY (user_id, task_id, sent_date)
            )
            '''
        )
        self.conn.commit()

    def close(self):
        self.conn.close()


def md5_pwd(pwd):
    """桌面版使用的 MD5（仅用于兼容旧数据）。"""
    return hashlib.md5(pwd.encode("utf-8")).hexdigest()


def hash_pwd(pwd):
    if PASSWORD_MODE == "md5":
        return md5_pwd(pwd)
    return generate_password_hash(pwd)


def verify_pwd(stored, pwd):
    """先按 MD5 校验（兼容桌面版建的老账号），再按加盐哈希校验。"""
    if not stored:
        return False
    if len(stored) == 32 and all(ch in "0123456789abcdef" for ch in stored.lower()):
        return md5_pwd(pwd) == stored
    try:
        return check_password_hash(stored, pwd)
    except ValueError:
        return False


class UserService:
    def __init__(self, db_helper):
        self.db = db_helper

    def register(self, username, password):
        try:
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.db.cursor.execute(
                "INSERT INTO user(username, password, create_time) VALUES (?, ?, ?)",
                (username, hash_pwd(password), now),
            )
            self.db.conn.commit()
            return True, "注册成功"
        except sqlite3.IntegrityError:
            return False, "用户名已存在"

    def login(self, username, password):
        self.db.cursor.execute(
            "SELECT id, password FROM user WHERE username=?", (username,)
        )
        row = self.db.cursor.fetchone()
        if row is None or not verify_pwd(row[1], password):
            return False, None, "用户名或密码错误"
        # 老 MD5 密码在登录成功后自动升级为加盐哈希
        if PASSWORD_MODE != "md5" and len(row[1]) == 32 and md5_pwd(password) == row[1]:
            self.db.cursor.execute(
                "UPDATE user SET password=? WHERE id=?", (hash_pwd(password), row[0])
            )
            self.db.conn.commit()
        return True, row[0], "登录成功"

    def change_pwd(self, uid, old_pwd, new_pwd):
        self.db.cursor.execute("SELECT password FROM user WHERE id=?", (uid,))
        row = self.db.cursor.fetchone()
        if row is None or not verify_pwd(row[0], old_pwd):
            return False, "原密码错误"
        self.db.cursor.execute(
            "UPDATE user SET password=? WHERE id=?", (hash_pwd(new_pwd), uid)
        )
        self.db.conn.commit()
        return True, "密码修改成功"


class CategoryService:
    def __init__(self, db_helper):
        self.db = db_helper

    def add_category(self, user_id, name):
        self.db.cursor.execute(
            "INSERT INTO category(user_id, name) VALUES (?, ?)", (user_id, name)
        )
        self.db.conn.commit()
        return True

    def get_all_category(self, user_id):
        self.db.cursor.execute(
            "SELECT id, name FROM category WHERE user_id=?", (user_id,)
        )
        return self.db.cursor.fetchall()

    def update_category(self, cid, new_name):
        self.db.cursor.execute(
            "UPDATE category SET name=? WHERE id=?", (new_name, cid)
        )
        self.db.conn.commit()
        return True

    def del_category(self, cid):
        # 删除分类，该分类下任务置为 category_id=null
        self.db.cursor.execute(
            "UPDATE task SET category_id=NULL WHERE category_id=?", (cid,)
        )
        self.db.cursor.execute("DELETE FROM category WHERE id=?", (cid,))
        self.db.conn.commit()
        return True


class TodoTaskService:
    def __init__(self, db_helper):
        self.db = db_helper

    def add_task(self, user_id, title, content, priority, deadline, category_id):
        self.db.cursor.execute(
            '''
            INSERT INTO task(user_id, title, content, priority, deadline, category_id)
            VALUES (?,?,?,?,?,?)
            ''',
            (user_id, title, content, priority, deadline, category_id),
        )
        self.db.conn.commit()
        return True

    def get_task_by_user(self, user_id):
        sql = '''
        SELECT t.id, t.title, t.content, t.priority, t.deadline, c.name, t.status
        FROM task t LEFT JOIN category c ON t.category_id = c.id
        WHERE t.user_id=?
        '''
        self.db.cursor.execute(sql, (user_id,))
        return self.db.cursor.fetchall()

    def get_one_task(self, tid):
        sql = '''
        SELECT t.id, t.title, t.content, t.priority, t.deadline, t.category_id, t.status
        FROM task t WHERE t.id=?
        '''
        self.db.cursor.execute(sql, (tid,))
        return self.db.cursor.fetchone()

    def update_task(self, tid, title, content, priority, deadline, category_id):
        self.db.cursor.execute(
            '''
            UPDATE task SET title=?, content=?, priority=?, deadline=?, category_id=? WHERE id=?
            ''',
            (title, content, priority, deadline, category_id, tid),
        )
        self.db.conn.commit()
        return True

    def update_task_status(self, tid, status):
        self.db.cursor.execute(
            "UPDATE task SET status=? WHERE id=?", (status, tid)
        )
        self.db.conn.commit()

    def delete_task(self, tid):
        self.db.cursor.execute("DELETE FROM task WHERE id=?", (tid,))
        self.db.conn.commit()

    def search_task(self, user_id, keyword):
        sql = '''
        SELECT t.id, t.title, t.content, t.priority, t.deadline, c.name, t.status
        FROM task t LEFT JOIN category c ON t.category_id = c.id
        WHERE t.user_id=? AND (t.title LIKE ? OR t.content LIKE ?)
        '''
        like_str = f"%{keyword}%"
        self.db.cursor.execute(sql, (user_id, like_str, like_str))
        return self.db.cursor.fetchall()

    def stat_task(self, user_id):
        # 统计：全部、已完成、待办、延期
        all_list = self.get_task_by_user(user_id)
        total = len(all_list)
        finish = 0
        pending = 0
        delay = 0
        now = datetime.now()
        for row in all_list:
            st = row[6]
            dl = row[4]
            if st == 1:
                finish += 1
            else:
                pending += 1
                if dl:
                    try:
                        d = datetime.strptime(dl, "%Y-%m-%d")
                        if d < now:
                            delay += 1
                    except (TypeError, ValueError):
                        pass
        return total, finish, pending, delay


# ===================== 通用工具 =====================
def get_db():
    if "db" not in g:
        g.db = DBHelper(app.config["DATABASE"])
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def parse_dt(text):
    """把 'yyyy-MM-dd' 解析成 datetime，失败返回 None（与原版一致的宽松处理）。"""
    if not text:
        return None
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def status_text(status, deadline):
    """状态列文案，判断规则与桌面版 load_task() 完全一致：
    已完成 → status=1；否则截止日期早于当前时刻 → 延期；其余 → 待完成。"""
    if status == 1:
        return "已完成"
    ddl = parse_dt(deadline)
    if ddl is not None and ddl < datetime.now():
        return "延期"
    return "待完成"


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if "uid" not in session:
            flash("请先登录", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapper


def task_belongs_to(db, tid, uid):
    row = db.cursor.execute(
        "SELECT 1 FROM task WHERE id=? AND user_id=?", (tid, uid)
    ).fetchone()
    return row is not None


def category_belongs_to(db, cid, uid):
    row = db.cursor.execute(
        "SELECT 1 FROM category WHERE id=? AND user_id=?", (cid, uid)
    ).fetchone()
    return row is not None


def find_category_id(db, uid, name):
    for cid, cname in CategoryService(db).get_all_category(uid):
        if cname == name:
            return cid
    return None


# ===================== 登录 / 注册 / 修改密码 =====================
@app.route("/")
def index():
    return redirect(url_for("tasks") if "uid" in session else url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if "uid" in session:
        return redirect(url_for("tasks"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        if not username or not password:
            flash("用户名密码不能为空！", "warning")
            return render_template("login.html", username=username)
        ok, uid, msg = UserService(get_db()).login(username, password)
        if ok:
            session.clear()
            session["uid"] = uid
            session["username"] = username
            flash(msg, "success")
            return redirect(url_for("tasks"))
        flash(msg, "danger")
        return render_template("login.html", username=username)
    return render_template("login.html", username="")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        if not username or not password:
            flash("用户名密码不能为空！", "warning")
            return render_template("register.html", username=username)
        ok, msg = UserService(get_db()).register(username, password)
        flash(msg, "success" if ok else "danger")
        if ok:
            return redirect(url_for("login"))
        return render_template("register.html", username=username)
    return render_template("register.html", username="")


@app.route("/change-password", methods=["GET", "POST"])
def change_password():
    """与桌面版「修改密码」窗口一致：输入用户名 + 原密码 + 新密码即可修改。"""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        old_pwd = request.form.get("old_password", "").strip()
        new_pwd = request.form.get("new_password", "").strip()
        if not username or not old_pwd or not new_pwd:
            flash("全部内容不能为空", "warning")
            return render_template("change_password.html", username=username)
        db = get_db()
        row = db.cursor.execute(
            "SELECT id FROM user WHERE username=?", (username,)
        ).fetchone()
        if row is None:
            flash("用户不存在", "danger")
            return render_template("change_password.html", username=username)
        ok, msg = UserService(db).change_pwd(row[0], old_pwd, new_pwd)
        flash(msg, "success" if ok else "danger")
        if ok:
            return redirect(url_for("tasks") if "uid" in session else url_for("login"))
        return render_template("change_password.html", username=username)
    return render_template(
        "change_password.html", username=session.get("username", "")
    )


@app.route("/logout")
def logout():
    session.clear()
    flash("已退出登录", "success")
    return redirect(url_for("login"))


# ===================== 任务列表 =====================
@app.route("/tasks")
@login_required
def tasks():
    db = get_db()
    uid = session["uid"]
    task_srv = TodoTaskService(db)
    cat_srv = CategoryService(db)

    keyword = request.args.get("q", "").strip()
    status_f = request.args.get("status", STATUS_ALL)
    cat_f = request.args.get("cat", CATEGORY_ALL)
    start_text = request.args.get("start", "").strip()
    end_text = request.args.get("end", "").strip()

    cats = cat_srv.get_all_category(uid)
    cat_names = [c[1] for c in cats]

    # 与桌面版一致：关键词搜索是独立模式，只按关键词查，不再叠加其他筛选
    if keyword:
        rows = task_srv.search_task(uid, keyword)
    else:
        rows = task_srv.get_task_by_user(uid)

    start_dt = parse_dt(start_text)
    end_dt = parse_dt(end_text)

    items = []
    for row in rows:
        tid, title, content, priority, deadline, catname, st = row
        st_text = status_text(st, deadline)

        if not keyword:
            # 分类筛选
            if cat_f != CATEGORY_ALL and catname != cat_f:
                continue
            # 状态筛选
            if status_f != STATUS_ALL and st_text != status_f:
                continue
            # 日期区间筛选
            ddl = parse_dt(deadline)
            if start_dt and ddl and ddl < start_dt:
                continue
            if end_dt and ddl and ddl > end_dt:
                continue

        items.append(
            {
                "id": tid,
                "title": title,
                "content": content or "",
                "priority": priority if priority is not None else "",
                "deadline": deadline or "",
                "category": catname or "",
                "done": st == 1,
                "status_text": st_text,
                "status_class": {"已完成": "done", "延期": "delay"}.get(st_text, "pending"),
            }
        )

    return render_template(
        "tasks.html",
        items=items,
        cats=cat_names,
        keyword=keyword,
        filters={"status": status_f, "cat": cat_f, "start": start_text, "end": end_text},
    )


@app.route("/tasks/new", methods=["GET", "POST"])
@login_required
def task_add():
    db = get_db()
    uid = session["uid"]
    cat_names = [c[1] for c in CategoryService(db).get_all_category(uid)]

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()
        priority = request.form.get("priority", "").strip()
        deadline = request.form.get("deadline", "").strip()
        cat_name = request.form.get("category", "").strip()

        if not title:
            flash("标题必填", "warning")
            return render_template(
                "task_form.html",
                mode="add",
                task={"title": title, "content": content, "priority": priority,
                      "deadline": deadline, "category": cat_name},
                cats=cat_names,
            )

        cid = find_category_id(db, uid, cat_name)
        TodoTaskService(db).add_task(uid, title, content, priority, deadline, cid)
        flash("任务添加完毕", "success")
        return redirect(url_for("tasks"))

    empty = {"title": "", "content": "", "priority": "", "deadline": "", "category": ""}
    return render_template("task_form.html", mode="add", task=empty, cats=cat_names)


@app.route("/tasks/<int:tid>/edit", methods=["GET", "POST"])
@login_required
def task_edit(tid):
    db = get_db()
    uid = session["uid"]
    cat_rows = CategoryService(db).get_all_category(uid)
    cat_names = [c[1] for c in cat_rows]

    row = db.cursor.execute(
        '''
        SELECT t.id, t.title, t.content, t.priority, t.deadline, t.category_id, t.status, c.name
        FROM task t LEFT JOIN category c ON t.category_id = c.id
        WHERE t.id=? AND t.user_id=?
        ''',
        (tid, uid),
    ).fetchone()
    if row is None:
        flash("任务不存在", "danger")
        return redirect(url_for("tasks"))

    current = {
        "title": row[1],
        "content": row[2] or "",
        "priority": row[3] if row[3] is not None else "",
        "deadline": row[4] or "",
        "category": row[7] or "",
    }

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()
        priority = request.form.get("priority", "").strip()
        deadline = request.form.get("deadline", "").strip()
        cat_name = request.form.get("category", "").strip()

        if not title:
            flash("标题必填", "warning")
            return render_template(
                "task_form.html", mode="edit", tid=tid,
                task={"title": title, "content": content, "priority": priority,
                      "deadline": deadline, "category": cat_name},
                cats=cat_names,
            )

        cid = find_category_id(db, uid, cat_name)
        TodoTaskService(db).update_task(tid, title, content, priority, deadline, cid)
        flash("任务修改完毕", "success")
        return redirect(url_for("tasks"))

    return render_template("task_form.html", mode="edit", tid=tid, task=current, cats=cat_names)


@app.route("/tasks/<int:tid>")
@login_required
def task_detail(tid):
    db = get_db()
    row = db.cursor.execute(
        '''
        SELECT t.id, t.title, t.content, t.priority, t.deadline, t.status, c.name
        FROM task t LEFT JOIN category c ON t.category_id = c.id
        WHERE t.id=? AND t.user_id=?
        ''',
        (tid, session["uid"]),
    ).fetchone()
    if row is None:
        flash("任务不存在", "danger")
        return redirect(url_for("tasks"))

    st_text = status_text(row[5], row[4])
    task = {
        "id": row[0],
        "title": row[1],
        "content": row[2] or "",
        "priority": row[3] if row[3] is not None else "",
        "deadline": row[4] or "",
        "category": row[6] or "",
        "status_text": st_text,
        "status_class": {"已完成": "done", "延期": "delay"}.get(st_text, "pending"),
    }
    return render_template("task_detail.html", task=task)


@app.route("/tasks/<int:tid>/done", methods=["POST"])
@login_required
def task_done(tid):
    db = get_db()
    if not task_belongs_to(db, tid, session["uid"]):
        flash("任务不存在", "danger")
        return redirect(url_for("tasks"))
    TodoTaskService(db).update_task_status(tid, 1)
    flash("任务已标记为完成", "success")
    return redirect(url_for("tasks"))


@app.route("/tasks/<int:tid>/delete", methods=["POST"])
@login_required
def task_delete(tid):
    db = get_db()
    if not task_belongs_to(db, tid, session["uid"]):
        flash("任务不存在", "danger")
        return redirect(url_for("tasks"))
    TodoTaskService(db).delete_task(tid)
    flash("任务已删除", "success")
    return redirect(url_for("tasks"))


# ===================== 分类管理 =====================
@app.route("/categories", methods=["GET", "POST"])
@login_required
def categories():
    db = get_db()
    uid = session["uid"]
    cat_srv = CategoryService(db)

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("分类名称不能为空", "warning")
        else:
            cat_srv.add_category(uid, name)
            flash("新增分类成功", "success")
        return redirect(url_for("categories"))

    rows = db.cursor.execute(
        '''
        SELECT c.id, c.name,
               (SELECT COUNT(*) FROM task t WHERE t.category_id = c.id) AS cnt
        FROM category c WHERE c.user_id=? ORDER BY c.id
        ''',
        (uid,),
    ).fetchall()
    cats = [{"id": r[0], "name": r[1], "count": r[2]} for r in rows]
    return render_template("categories.html", cats=cats)


@app.route("/categories/<int:cid>/rename", methods=["POST"])
@login_required
def category_rename(cid):
    db = get_db()
    if not category_belongs_to(db, cid, session["uid"]):
        flash("分类不存在", "danger")
        return redirect(url_for("categories"))
    name = request.form.get("name", "").strip()
    if not name:
        flash("新名称不能为空", "warning")
    else:
        CategoryService(db).update_category(cid, name)
        flash("分类名称已修改", "success")
    return redirect(url_for("categories"))


@app.route("/categories/<int:cid>/delete", methods=["POST"])
@login_required
def category_delete(cid):
    db = get_db()
    if not category_belongs_to(db, cid, session["uid"]):
        flash("分类不存在", "danger")
        return redirect(url_for("categories"))
    CategoryService(db).del_category(cid)
    flash("分类已删除，下属任务置为无分类", "success")
    return redirect(url_for("categories"))


# ===================== 统计 =====================
@app.route("/stats")
@login_required
def stats():
    total, finish, pending, delay = TodoTaskService(get_db()).stat_task(session["uid"])
    return render_template(
        "stats.html",
        stats={"total": total, "finish": finish, "pending": pending, "delay": delay},
    )


# ===================== 到期提醒（供前端 60 秒轮询） =====================
@app.route("/api/reminders")
@login_required
def api_reminders():
    """与桌面版 check_remind() 规则一致：
    未完成、有截止日期、且截止日期距今 0~1 天（今天或明天）。"""
    now = datetime.now()
    result = []
    for row in TodoTaskService(get_db()).get_task_by_user(session["uid"]):
        tid, title, content, priority, deadline, catname, status = row
        if status == 1 or not deadline:
            continue
        ddl = parse_dt(deadline)
        if ddl is None:
            continue
        delta_day = (ddl.date() - now.date()).days
        if 0 <= delta_day <= 1:
            result.append(
                {
                    "id": tid,
                    "title": title,
                    "deadline": deadline,
                    "day": "今天" if delta_day == 0 else "明天",
                }
            )
    return jsonify({"tasks": result})


# ===================== PWA / 手机端 =====================
@app.route("/manifest.webmanifest")
def manifest():
    resp = make_response(app.send_static_file("manifest.webmanifest"))
    resp.headers["Content-Type"] = "application/manifest+json"
    return resp


@app.route("/sw.js")
def service_worker():
    resp = make_response(app.send_static_file("sw.js"))
    resp.headers["Content-Type"] = "application/javascript; charset=utf-8"
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/api/health")
def health():
    return jsonify({"ok": True, "time": datetime.now().isoformat(timespec="seconds")})


# ===================== 手机推送订阅 =====================
@app.route("/api/push/public-key")
@login_required
def push_public_key():
    _, public = get_keys()
    return jsonify({"key": public})


@app.route("/api/push/subscribe", methods=["POST"])
@login_required
def push_subscribe():
    data = request.get_json(silent=True) or {}
    endpoint = (data.get("endpoint") or "").strip()
    keys = data.get("keys") or {}
    p256dh = (keys.get("p256dh") or "").strip()
    auth = (keys.get("auth") or "").strip()
    if not endpoint or not p256dh or not auth:
        return jsonify({"ok": False, "error": "订阅信息不完整"}), 400

    db = get_db()
    db.cursor.execute(
        '''
        INSERT INTO push_subscription(user_id, endpoint, p256dh, auth, ua, create_time)
        VALUES (?,?,?,?,?,?)
        ON CONFLICT(endpoint) DO UPDATE SET
            user_id=excluded.user_id,
            p256dh=excluded.p256dh,
            auth=excluded.auth,
            ua=excluded.ua
        ''',
        (
            session["uid"],
            endpoint,
            p256dh,
            auth,
            (request.headers.get("User-Agent") or "")[:200],
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        ),
    )
    db.conn.commit()
    return jsonify({"ok": True})


@app.route("/api/push/unsubscribe", methods=["POST"])
@login_required
def push_unsubscribe():
    data = request.get_json(silent=True) or {}
    endpoint = (data.get("endpoint") or "").strip()
    db = get_db()
    db.cursor.execute(
        "DELETE FROM push_subscription WHERE endpoint=? AND user_id=?",
        (endpoint, session["uid"]),
    )
    db.conn.commit()
    return jsonify({"ok": True})


@app.route("/api/push/test", methods=["POST"])
@login_required
def push_test():
    """在手机上点「发送测试提醒」，确认推送通道是否可用。"""
    from push_service import send

    db = get_db()
    subs = db.cursor.execute(
        "SELECT endpoint, p256dh, auth FROM push_subscription WHERE user_id=?",
        (session["uid"],),
    ).fetchall()
    if not subs:
        return jsonify({"ok": False, "error": "还没有订阅，请先在手机上点「开启到期闹钟」"}), 400

    payload = {
        "title": "测试提醒",
        "body": "如果你看到这条通知，说明手机到期闹钟已经打通 ✔",
        "task_id": 0,
        "url": "/tasks",
    }
    sent = 0
    errors = []
    for sub in subs:
        ok, reason = send(
            {"endpoint": sub[0], "p256dh": sub[1], "auth": sub[2]}, payload, VAPID_SUB
        )
        if ok:
            sent += 1
        else:
            errors.append(str(reason))
    return jsonify(
        {"ok": sent > 0, "sent": sent, "failed": len(subs) - sent, "errors": errors[:3]}
    )


# ===================== 启动初始化 =====================
def _init_database():
    """启动时先把表建好。

    后台闹钟线程在启动 10 秒后就会查库；如果这时还没有任何网页请求，
    DBHelper 还没被调用过，数据库里就没有 task 表，线程会一直报
    「no such table: task」。所以这里在启动阶段同步建表。
    """
    try:
        DBHelper(app.config["DATABASE"]).close()
    except Exception:  # noqa: BLE001
        import traceback

        traceback.print_exc()


_init_database()


# ===================== 后台到期闹钟线程 =====================
def _start_background_reminder():
    """gunicorn / python app.py 启动时拉起后台线程；测试环境用环境变量关掉。"""
    if os.environ.get("PTMS_ENABLE_SCHEDULER", "1") != "1":
        return
    try:
        from scheduler import start as start_reminder

        start_reminder(app.config["DATABASE"], VAPID_SUB)
    except Exception:  # noqa: BLE001
        import traceback

        traceback.print_exc()


_start_background_reminder()


if __name__ == "__main__":
    app.run(
        host=os.environ.get("PTMS_HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("PTMS_DEBUG") == "1",
    )
