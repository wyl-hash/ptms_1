# ptms_1 · 个人待办事项管理系统（网页版 + 手机 App + 到期闹钟）

把 `PTMS3.py`（Tkinter 桌面版）的功能原样搬到浏览器，并做成：

- **电脑上**：浏览器直接打开就能用；
- **手机上**：安装到桌面（PWA），像 App 一样全屏运行；
- **到期闹钟**：任务今天 / 明天到期时，即使 App 已关闭，手机通知栏也会弹出提醒并震动响铃；
- **免费服务器**：一套代码可部署到 Render 免费实例（脚本可自动完成）。

> 原 `PTMS3.py` 一行未改，也没有被导入；本项目是独立重写。

---

## 一、与桌面版的功能对照

| 桌面版功能 | 网页版实现 |
|---|---|
| 登录（用户名 + 密码） | `POST /login`，错误提示「用户名或密码错误」 |
| 注册 | `POST /register`，重复用户名提示「用户名已存在」 |
| 修改密码（用户名 + 原密码 + 新密码，不需要先登录） | `POST /change-password` |
| 新增任务（标题必填，描述/优先级/截止时间/分类可选） | `/tasks/new` |
| 编辑任务 / 查看详情 | `/tasks/<id>/edit`、`/tasks/<id>` |
| 标记完成 / 删除任务 | `POST /tasks/<id>/done`、`/delete` |
| 状态筛选（全部/待完成/已完成/延期） | `GET /tasks?status=` |
| 分类筛选 / 起止日期筛选 | `GET /tasks?cat=&start=&end=` |
| 关键词搜索（独立模式，不叠加筛选） | `GET /tasks?q=` |
| 分类新增 / 改名 / 删除（任务置为无分类） | `/categories` |
| 统计「====任务统计数据====」四项 | `/stats` |
| 到期提醒（今天 / 明天，弹窗 + 蜂鸣） | 应用内弹窗 + 800Hz 蜂鸣，**另加手机推送闹钟** |

状态判定与桌面版逐字一致：已完成 → `status=1`；否则 `deadline < now` 记为「延期」（所以**当天到期也算延期**）；其余「待完成」。

### 和桌面版的差异（6 处，均不影响功能）

| # | 差异 | 说明 |
|---|---|---|
| 1 | 删除前有确认框 | 网页误点成本高 |
| 2 | 同一任务同一天只提醒一次 | 桌面版每 60 秒重复弹窗，实际不可用 |
| 3 | 密码默认加盐哈希 | 公网安全；`PTMS_PASSWORD_MODE=md5` 可切回与桌面版一致；老 MD5 账号可直接登录并自动升级 |
| 4 | 截止时间用日期控件 | 存储格式仍是 `yyyy-MM-dd` |
| 5 | 每行按钮代替「选中行 + 底部按钮」 | 网页没有行选中语义，操作集合相同 |
| 6 | 新增手机推送闹钟 | 桌面版只有本机弹窗；这是移动端新增能力 |

---

## 二、手机闹钟是怎么实现的

```
手机浏览器打开网址
   → 点「📲 安装到手机桌面」（PWA，全屏无地址栏）
   → 点「⏰ 开启到期闹钟」并允许通知
        ↓
   手机把推送订阅（endpoint + 密钥）存到服务器
        ↓
服务器后台线程每 60 秒扫描任务（scheduler.py）
   未完成 + 今天/明天到期 + 当天没推过
        ↓
   Web Push（pywebpush + VAPID 签名）→ 手机通知栏
   标题「任务到期提醒」，内容含任务名和截止日期，带震动
```

- 应用**打开**时：除了系统通知，还会弹出和桌面版一样的提醒框 + 蜂鸣；
- 应用**关闭**时：靠推送，只要服务器在线就能收到；
- 每天 08:00–22:00 之间推送（避免半夜吵人，可用 `PTMS_PUSH_START_HOUR` / `PTMS_PUSH_END_HOUR` 调整）。

---

## 三、本地运行

### 方式一：双击（最简单）

1. 双击 **`安装依赖.bat`**（只需第一次，自动 `pip install -r requirements.txt`）；
2. 双击 **`启动.bat`**，浏览器打开 <http://127.0.0.1:5000>。

### 方式二：PyCharm

1. `File → Open` 选择 `ptms_1` 目录；
2. `Settings → Project → Python Interpreter` 选一个 Python 3.10+ 环境（建议新建 venv）；
3. 在 PyCharm 的 Terminal 里执行 `pip install -r requirements.txt`；
4. 右键 `app.py` → **Run 'app'**。

### 方式三：命令行

```powershell
cd ptms_1
python -m pip install -r requirements.txt
python app.py
```

首次启动会自动创建 `data\todo_system.db`（建表）、`data\vapid_private.pem`（推送密钥）。

> 本地用 `http://127.0.0.1` 时浏览器允许通知和 Service Worker（属于安全上下文）。
> 局域网 IP（http://192.168.x.x）不行，手机测试请直接部署到免费服务器（HTTPS）。

---

## 四、部署到免费服务器

### 方式 A：一键脚本（推荐，需要两个免费 Token）

1. GitHub Token：<https://github.com/settings/tokens> → Generate new token (classic) → 勾选 `repo`；
2. Render API Key：<https://dashboard.render.com/u/settings#api-keys> → Create API Key；
3. 运行：

```powershell
cd ptms_1
$env:GITHUB_TOKEN   = "ghp_你的token"
$env:RENDER_API_KEY = "rnd_你的key"
python deploy_render.py
```

脚本会自动：建 GitHub 仓库 → 推送代码 → 生成 VAPID 密钥 → 创建 Render 免费 Web Service → 写入环境变量 → 打印访问地址（首次约 2–4 分钟）。

### 方式 B：手动（3 步）

1. 把本项目推到 GitHub（或 Gitee 镜像）；
2. Render → **New + → Blueprint** → 选仓库（会自动读取 `render.yaml`）；
3. 生成 VAPID 密钥并填进环境变量：

```powershell
python tools\gen_vapid.py
```

把输出的 `PTMS_VAPID_PRIVATE_KEY` / `PTMS_VAPID_PUBLIC_KEY` 填到 Render 的 Environment 页，保存后等待重新部署。

详细步骤、保活设置、排错见 **[部署说明.md](部署说明.md)**。

---

## 五、手机上安装 + 开启闹钟

### Android（Chrome / Edge）

1. 用 **Chrome** 打开部署好的网址（不要在微信里打开）；
2. 点页面上的「📲 安装到手机桌面」，或浏览器菜单 →「安装应用 / 添加到主屏幕」；
3. 从桌面图标打开，点「⏰ 开启到期闹钟」→ 允许通知；
4. 点「🔔 发送测试提醒」验证：通知栏应立刻出现一条「测试提醒」。

### iPhone（iOS 16.4 及以上）

1. 用 **Safari** 打开网址；
2. 分享按钮 →「添加到主屏幕」；
3. **从主屏幕图标打开**（必须），点「⏰ 开启到期闹钟」→ 允许；
4. 同样用「发送测试提醒」验证。

> iOS 16.4 以下、或没添加到主屏幕，都不支持 Web 推送，只能应用内弹窗。

### 打包成 APK（可选）

本项目是标准 PWA，可以直接生成安卓安装包，不需要装 Android Studio：

1. 打开 <https://www.pwabuilder.com/>；
2. 输入你的部署网址 → Start → 选择 Android → 生成；
3. 下载签名好的 APK / AAB，传到手机安装。

> 生成的 APK 本质是「用 WebView 打开你的网址」，数据仍在服务器，闹钟仍走 Web Push。

---

## 六、数据存在哪里，会不会丢

- 数据库：`data/todo_system.db`（SQLite），可用环境变量 `PTMS_DB` 指定路径；
- **Render 免费实例休眠会清空本地文件**（官方限制）：15 分钟没有访问就休眠，下次唤醒时磁盘恢复初始状态；
- 解决：给服务加一个免费保活监控（每 5 分钟访问一次 `/api/health`），让它不休眠，数据就能长期保留；具体步骤见 [部署说明.md](部署说明.md) 的「保活」一节；
- 想要「永不丢数据」且不想保活：用 PythonAnywhere（磁盘持久），但它的免费版出站白名单会挡住 Web Push，手机闹钟只剩「应用打开时弹窗」。

---

## 七、目录结构

```
ptms_1\
├─ app.py                  Flask：路由 + 数据层 + 推送接口 + PWA 入口
├─ push_service.py         VAPID 密钥管理 + Web Push 发送
├─ scheduler.py            后台线程：每 60 秒检查到期任务并推送
├─ templates\              9 个页面（登录/注册/改密/任务/分类/统计…）
├─ static\
│  ├─ style.css            莫兰迪奶杏配色（#F2E9E1）
│  ├─ app.js               Service Worker 注册、安装、通知授权、应用内弹窗
│  ├─ sw.js                离线缓存 + 接收推送 + 点击通知打开应用
│  ├─ manifest.webmanifest PWA 清单（可安装、图标、快捷方式）
│  └─ icons\               192/512/maskable/apple 图标
├─ data\                   SQLite + VAPID 密钥（不进 Git）
├─ tools\
│  ├─ make_icons.py        纯标准库生成 PNG 图标
│  └─ gen_vapid.py         生成 VAPID 密钥（手动部署用）
├─ deploy_render.py        一键部署脚本（GitHub + Render API）
├─ requirements.txt        Flask / gunicorn / pywebpush
├─ Procfile / render.yaml / Dockerfile / wsgi.py
├─ selftest.py             73 项自测
└─ 部署说明.md
```

---

## 八、自测

```powershell
python selftest.py
```

覆盖：登录/注册/改密、任务增删改查、三种筛选、搜索、状态推导、统计、分类级联、越权隔离、MD5 兼容、PWA 清单/Service Worker/图标、推送订阅、后台闹钟发送与去重。

---

## 九、常见问题

**Q：手机上点「安装」没反应？**
用系统浏览器（Chrome / Edge / Safari）打开，不要在微信、QQ 内置浏览器里操作；iOS 必须用 Safari 且通过「添加到主屏幕」，不支持在 Safari 页面内直接装。

**Q：通知没有声音 / 只震动？**
Android 的通知渠道音量与「勿扰模式」由系统控制；首次收到后可在系统设置里把该站点的通知设为「重要/响铃」。

**Q：部署后 15 分钟不访问，数据没了？**
Render 免费实例休眠会清盘，按「保活」设置一个免费监控即可；或换 PythonAnywhere（但推送不可用）。

**Q：能完全不用服务器、纯离线吗？**
PWA 的界面可以离线缓存，但任务数据在服务器上，且关闭应用后的闹钟必须依赖服务器推送，所以需要服务器。

**Q：运行时出现 `no such table: task`？**
这是早期版本的启动顺序问题（后台闹钟线程先于建表执行），当前版本已修复：
启动时会先建表（`_init_database()`），后台线程也会先检查表是否存在。确认运行的是最新代码后重启即可。

**Q：桌面版的数据能迁过来吗？**
把 `todo_system.db` 放进 `data\` 即可，老 MD5 账号能直接登录并自动升级。
