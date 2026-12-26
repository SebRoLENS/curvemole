from __future__ import annotations

from curvemole.gui.external import host_environment


def test_host_environment_removes_appimage_and_bundled_library_paths() -> None:
    environment = host_environment(
        {
            "PATH": "/usr/bin",
            "LD_LIBRARY_PATH": "/tmp/.mount_CurveMole/usr/lib/curvemole/_internal",
            "LD_LIBRARY_PATH_ORIG": "/usr/local/lib",
            "QT_PLUGIN_PATH": "/tmp/.mount_CurveMole/qt/plugins",
            "APPIMAGE": "/tmp/CurveMole.AppImage",
        }
    )

    assert environment["LD_LIBRARY_PATH"] == "/usr/local/lib"
    assert "LD_LIBRARY_PATH_ORIG" not in environment
    assert "QT_PLUGIN_PATH" not in environment
    assert "APPIMAGE" not in environment


def test_host_environment_removes_library_path_without_original() -> None:
    environment = host_environment({"PATH": "/usr/bin", "LD_LIBRARY_PATH": "/bundled"})
    assert "LD_LIBRARY_PATH" not in environment


def test_packaged_application_opens_links_with_a_clean_environment(monkeypatch) -> None:
    from PySide6.QtCore import QUrl

    from curvemole.gui import external

    host, qt = [], []
    monkeypatch.setattr(external, "open_with_host_application", lambda target: host.append(target) or True)
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", lambda url: qt.append(url.toString()) or True)
    monkeypatch.delenv("APPIMAGE", raising=False)
    assert external.open_url("https://example.org/a b")
    assert (host, qt) == ([], ["https://example.org/a b"])
    monkeypatch.setenv("APPIMAGE", "/tmp/CurveMole.AppImage")
    assert external.open_url(QUrl("https://example.org/a%20b"))
    assert host == ["https://example.org/a%20b"] and len(qt) == 1


def test_every_dialog_link_uses_the_shared_opener() -> None:
    from pathlib import Path

    gui = Path(__file__).resolve().parents[1] / "src" / "curvemole" / "gui"
    offenders = [path.name for path in gui.rglob("*.py") if path.name not in {"external.py", "main_window.py"}
                 and ("QDesktopServices" in (text := path.read_text(encoding="utf-8"))
                      or "setOpenExternalLinks(True)" in text)]
    assert offenders == []
