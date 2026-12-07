# -*- coding: utf-8 -*-
"""WSGI 入口（PythonAnywhere / gunicorn 等使用）。

注意：必须在导入 app 之前设置时区，免费服务器默认是 UTC，
否则「今天 / 明天」的到期提醒会和桌面版（东八区）差 8 小时。
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

os.environ.setdefault("PTMS_TZ", "Asia/Shanghai")

from app import app as application  # noqa: E402
