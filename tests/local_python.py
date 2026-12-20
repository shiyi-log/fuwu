"""使用本机 Python 运行离线 SSH 测试替身。"""

import os
import sys
from subprocess import Popen


def start_local_python(args: list[str], *, env: dict[str, str], **options) -> Popen[bytes]:
    # Linux CI 的解释器可能依赖此路径加载 libpython。只给替身补齐它，
    # 保留调用方传入的 SSH 环境，便于断言真实 SSH 的隔离设置。
    child_env = env.copy()
    if library_path := os.environ.get("LD_LIBRARY_PATH"):
        child_env["LD_LIBRARY_PATH"] = library_path
    # 测试会替换 subprocess.Popen，使用模块加载时保存的真实入口。
    return Popen([sys.executable, "-I", *args], env=child_env, **options)
