"""在收集测试前启用进度库隔离，子进程继承这项检查。"""

import os


def pytest_configure(config):
    previous = os.environ.get("LS_TEST_MODE")
    os.environ["LS_TEST_MODE"] = "1"

    def restore_environment():
        if previous is None:
            os.environ.pop("LS_TEST_MODE", None)
        else:
            os.environ["LS_TEST_MODE"] = previous

    config.add_cleanup(restore_environment)
