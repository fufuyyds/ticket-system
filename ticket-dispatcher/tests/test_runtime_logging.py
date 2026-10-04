import logging

import main  # noqa: F401 - 导入即应用生产日志级别


def test_http_client_does_not_log_signed_request_urls_at_info():
    assert logging.getLogger("httpx").level >= logging.WARNING
    assert logging.getLogger("httpcore").level >= logging.WARNING
