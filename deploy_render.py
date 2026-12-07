# -*- coding: utf-8 -*-
"""一键部署到 Render（免费实例）。

做的事：
  1. 用 GitHub Token 创建仓库并推送本项目代码；
  2. 生成本次部署专用的 VAPID 密钥（保证手机订阅在重启后仍然有效）；
  3. 用 Render API Key 创建免费 Web Service，写入环境变量；
  4. 轮询部署状态，打印访问地址。

准备两个凭据（各约 1 分钟，免费）：
  GitHub Token : https://github.com/settings/tokens   → Generate new token (classic) → 勾选 repo
  Render API Key: https://dashboard.render.com/u/settings#api-keys → Create API Key

运行（PowerShell）：
  $env:GITHUB_TOKEN   = "ghp_xxxxxxxx"
  $env:RENDER_API_KEY = "rnd_xxxxxxxx"
  python deploy_render.py

可选环境变量：
  REPO_NAME           默认 ptms_1
  RENDER_SERVICE_NAME 默认 ptms-1
  RENDER_REGION       默认 singapore（可选 oregon / frankfurt / ohio）
  PTMS_VAPID_SUB      默认 mailto:<GitHub 用户名>@users.noreply.github.com

如果 Render API 返回 4xx（平台接口调整），脚本会保留已推送的仓库并提示
在 Render 控制台用「New + → Blueprint」导入，只需 3 次点击。
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

GH_API = "https://api.github.com"
RENDER_API = "https://api.render.com/v1"

REPO_NAME = os.environ.get("REPO_NAME", "ptms_1")
SERVICE_NAME = os.environ.get("RENDER_SERVICE_NAME", "ptms-1")
REGION = os.environ.get("RENDER_REGION", "singapore")

BUILD_CMD = "pip install -r requirements.txt"
START_CMD = "gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 60"


def log(msg):
    print("[deploy] " + msg, flush=True)


def http(url, method="GET", token=None, payload=None, timeout=40):
    """极简 HTTP 客户端，避免额外依赖。"""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", "ptms1-deploy-script")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, (json.loads(body) if body else None)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(body)
        except ValueError:
            parsed = body
        return exc.code, parsed
    except urllib.error.URLError as exc:
        return 0, str(exc.reason)


def sh(args, cwd=BASE_DIR):
    log("$ " + " ".join(args))
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.returncode != 0:
        print(result.stderr.strip())
        raise SystemExit("命令失败：" + " ".join(args))
    return result.stdout


# ---------------------------------------------------------------- GitHub
def ensure_repo(github_token):
    status, user = http(GH_API + "/user", token=github_token)
    if status != 200:
        raise SystemExit("GitHub Token 无效或网络不通：{} {}".format(status, user))
    login = user["login"]
    log("GitHub 用户：" + login)

    status, repo = http(
        GH_API + "/user/repos",
        method="POST",
        token=github_token,
        payload={
            "name": REPO_NAME,
            "private": False,
            "description": "个人待办事项管理系统 ptms_1（Flask + PWA + 到期闹钟）",
            "auto_init": False,
        },
    )
    if status == 201:
        log("已创建仓库：{}/{}".format(login, REPO_NAME))
    elif status == 422:
        log("仓库已存在，直接复用：{}/{}".format(login, REPO_NAME))
    else:
        raise SystemExit("创建仓库失败：{} {}".format(status, repo))

    remote = "https://x-access-token:{}@github.com/{}/{}.git".format(github_token, login, REPO_NAME)

    if not os.path.isdir(os.path.join(BASE_DIR, ".git")):
        sh(["git", "init"])
    sh(["git", "add", "-A"])
    sh(
        [
            "git",
            "-c",
            "user.name=ptms1-deploy",
            "-c",
            "user.email=deploy@example.com",
            "commit",
            "-m",
            "deploy: ptms_1 web + pwa + alarms",
        ]
    )
    sh(["git", "branch", "-M", "main"])
    # remote 允许不存在
    subprocess.run(["git", "remote", "remove", "origin"], cwd=BASE_DIR, capture_output=True, text=True)
    sh(["git", "remote", "add", "origin", remote])
    sh(["git", "push", "-f", "origin", "main"])
    log("代码已推送到 GitHub")
    return login


# ---------------------------------------------------------------- Render
def render_owner(render_key):
    status, data = http(RENDER_API + "/owners", token=render_key)
    if status != 200:
        raise SystemExit("Render API Key 无效或接口异常：{} {}".format(status, data))
    owners = data or []
    if not owners:
        raise SystemExit("Render 账号下没有可用的 owner")
    first = owners[0]
    owner = first.get("owner", first)
    log("Render owner：" + str(owner.get("name") or owner.get("id")))
    return owner["id"]


def create_service(render_key, owner_id, login, env_vars):
    payload = {
        "type": "web_service",
        "name": SERVICE_NAME,
        "ownerId": owner_id,
        "repo": "https://github.com/{}/{}".format(login, REPO_NAME),
        "branch": "main",
        "autoDeploy": "yes",
        "envVars": [{"key": k, "value": v} for k, v in env_vars.items()],
        "serviceDetails": {
            "env": "python",
            "region": REGION,
            "plan": "free",
            "envSpecificDetails": {
                "buildCommand": BUILD_CMD,
                "startCommand": START_CMD,
            },
            "healthCheckPath": "/api/health",
        },
    }
    status, data = http(RENDER_API + "/services", method="POST", token=render_key, payload=payload)
    if status not in (200, 201):
        log("创建服务失败：{} {}".format(status, data))
        log("仓库已经推送成功，可以手动部署：")
        log("  1) 打开 https://dashboard.render.com/")
        log("  2) New + → Blueprint → 选择刚才的仓库，Render 会读取 render.yaml 自动配置")
        log("  3) 在 Environment 里补上 PTMS_VAPID_PRIVATE_KEY / PTMS_VAPID_PUBLIC_KEY（运行 tools/gen_vapid.py 生成）")
        return None

    service = data.get("service", data)
    service_id = service.get("id")
    log("服务已创建：{}".format(service_id))
    return service_id


def wait_for_url(render_key, service_id, timeout=420):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, data = http(RENDER_API + "/services/" + service_id, token=render_key)
        if status == 200:
            service = data.get("service", data)
            details = service.get("serviceDetails") or {}
            url = details.get("url")
            state = service.get("suspended") and "suspended" or details.get("state") or ""
            if url:
                return url
            log("部署中…（{}）".format(state or "building"))
        time.sleep(15)
    return None


def main():
    github_token = os.environ.get("GITHUB_TOKEN", "").strip()
    render_key = os.environ.get("RENDER_API_KEY", "").strip()

    if not github_token:
        raise SystemExit("请先设置 GITHUB_TOKEN 环境变量")

    os.chdir(BASE_DIR)
    login = ensure_repo(github_token)

    if not render_key:
        log("没有设置 RENDER_API_KEY，已停在「代码已推送」这一步。")
        log("下一步：打开 https://dashboard.render.com/ → New + → Blueprint → 选择仓库 {}，再补 VAPID 环境变量。".format(REPO_NAME))
        return

    import secrets

    from push_service import _generate as gen_vapid  # noqa: E402

    private_pem, public_b64 = gen_vapid()
    env_vars = {
        "PTMS_SECRET_KEY": secrets.token_hex(32),
        "PTMS_TZ": "Asia/Shanghai",
        "PTMS_ENABLE_SCHEDULER": "1",
        "PTMS_VAPID_PRIVATE_KEY": private_pem.replace("\n", "\\n"),
        "PTMS_VAPID_PUBLIC_KEY": public_b64,
        "PTMS_VAPID_SUB": os.environ.get(
            "PTMS_VAPID_SUB", "mailto:{}@users.noreply.github.com".format(login)
        ),
        "PYTHON_VERSION": "3.12.6",
    }

    owner_id = render_owner(render_key)
    service_id = create_service(render_key, owner_id, login, env_vars)
    if not service_id:
        return

    log("等待部署完成（首次约 2–4 分钟，免费实例冷启动较慢）…")
    url = wait_for_url(render_key, service_id)
    if url:
        log("部署完成： " + url)
        log("手机打开该地址 → 登录 →「开启到期闹钟」→ 允许通知。")
    else:
        log("部署仍在进行，请到 Render 控制台查看：https://dashboard.render.com/")


if __name__ == "__main__":
    main()
