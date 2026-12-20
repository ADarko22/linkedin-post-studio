from __future__ import annotations

import socket

from linkedin_post_studio.ui.gui.app import (
    _can_dev_reload,
    resolve_gui_port,
    should_open_browser,
    should_use_native_window,
)


def _allocate_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_resolve_gui_port_env_override_validation_and_busy_fallback() -> None:
    free_port = _allocate_free_port()

    # Preferred port is returned when available
    assert resolve_gui_port(free_port, environ={}) == free_port

    # Valid LIPS_PORT overrides preferred_port
    assert (
        resolve_gui_port(preferred_port=9999, environ={"LIPS_PORT": str(free_port)})
        == free_port
    )

    # Blank or invalid LIPS_PORT falls back cleanly to preferred_port
    for raw in ("", "   ", "not-a-port", "0", "70000"):
        assert (
            resolve_gui_port(preferred_port=free_port, environ={"LIPS_PORT": raw})
            == free_port
        )

    # Occupied port falls back to a different available localhost port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        busy_port = int(occupied.getsockname()[1])

        resolved = resolve_gui_port(preferred_port=busy_port, environ={})
        assert resolved != busy_port
        assert 1 <= resolved <= 65535
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", resolved))


def test_should_open_browser_defaults_true_and_respects_opt_out() -> None:
    assert should_open_browser(environ={}) is True
    assert should_open_browser(environ={"LIPS_NO_BROWSER": "0"}) is True
    assert should_open_browser(environ={"LIPS_NO_BROWSER": "1"}) is False


def test_can_dev_reload_allows_main_modules_only() -> None:
    assert _can_dev_reload("__main__") is True
    assert _can_dev_reload("__mp_main__") is True
    assert _can_dev_reload("linkedin_post_studio.ui.gui.app") is False


def test_should_use_native_window_defaults_true_and_respects_fallbacks() -> None:
    assert should_use_native_window(environ={}, pywebview_available=True) is True
    assert should_use_native_window(environ={}, pywebview_available=False) is False
    assert (
        should_use_native_window(
            environ={"LIPS_BROWSER": "1"}, pywebview_available=True
        )
        is False
    )
    assert (
        should_use_native_window(
            environ={"LIPS_NO_BROWSER": "1"}, pywebview_available=True
        )
        is False
    )
    assert (
        should_use_native_window(environ={}, reload=True, pywebview_available=True)
        is False
    )
