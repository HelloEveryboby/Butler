"""Butler App 启动入口收敛的回归护栏。"""

import pytest


def test_enhanced_app_is_compat_shim():
    pytest.importorskip("textual")
    import butler.butler_app as app
    import butler.butler_app_enhanced as legacy

    assert legacy.main is app.main
    assert legacy.Butler is app.Butler
    assert legacy.USBScreen is app.USBScreen
    assert legacy.CommandPanel is app.CommandPanel
