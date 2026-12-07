# -*- coding: utf-8 -*-
"""生成一对 VAPID 密钥，用于手动部署时填到平台环境变量里。

用法：python tools/gen_vapid.py
输出：
  PTMS_VAPID_PRIVATE_KEY=-----BEGIN PRIVATE KEY-----\n...
  PTMS_VAPID_PUBLIC_KEY=BA...
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from push_service import _generate  # noqa: E402


def main():
    private_pem, public_b64 = _generate()
    print("把下面两行配置到服务器环境变量（Render: Environment / PythonAnywhere: WSGI 文件）：")
    print()
    print("PTMS_VAPID_PRIVATE_KEY=" + private_pem.replace("\n", "\\n"))
    print("PTMS_VAPID_PUBLIC_KEY=" + public_b64)


if __name__ == "__main__":
    main()
