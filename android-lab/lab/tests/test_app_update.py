"""App update feed: platform pick, version compare, verified download and opener (console/app_update.py)."""
import hashlib
import json
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "console"))
import app_update  # noqa: E402

FEED = "https://feed/latest.json"
ASSET = "https://github.com/keyvanarasteh/os-lab/releases/download/app-v0.2.8/os-lab_0.2.8_linux_amd64.AppImage"


def feed(version="0.2.8", url=ASSET):
    return json.dumps({"version": version, "platforms": {app_update.platform_key(): {"url": url, "signature": "sig"}}}).encode()


@pytest.fixture
def store(monkeypatch, tmp_path):
    monkeypatch.setenv("OSLAB_APP_KIND", "appimage")
    # the asset names below are amd64; do not depend on the machine running the tests (arm64 Macs)
    monkeypatch.setattr(app_update, "_machine", lambda: "x86_64")
    payload = b"new-appimage"
    digest = hashlib.sha256(payload).hexdigest()
    served = {
        FEED: feed(),
        ASSET: payload,
        ASSET + ".sha256": f"{digest}  os-lab_0.2.8_linux_amd64.AppImage\n".encode(),
    }
    opened = []

    def fetch(url, limit):
        if url not in served:
            raise app_update.AppUpdateError("404 " + url)
        return served[url]

    def opener(path, kind):
        opened.append((path, kind))

    store = app_update.AppUpdateStore(version="0.2.7", feed_url=FEED, fetch=fetch, opener=opener,
                                      download_dir=str(tmp_path / "downloads"))
    return store, opened, payload, served


def test_version_compare_orders_prereleases_before_releases():
    assert app_update.version_tuple("0.2.7") < app_update.version_tuple("0.2.8")
    assert app_update.version_tuple("0.2.8-rc1") < app_update.version_tuple("0.2.8")
    assert app_update.version_tuple("v0.10.0") > app_update.version_tuple("0.9.9")


def test_check_reports_the_newer_release(store):
    store, _, _, _ = store
    state = store.check()
    assert state["installed"] == "0.2.7"
    assert state["latest"] == "0.2.8"
    assert state["updateAvailable"] is True
    assert state["asset"]["name"] == "os-lab_0.2.8_linux_amd64.AppImage"
    assert state["releaseUrl"].endswith("/app-v0.2.8")


def test_check_hides_the_card_when_current(store):
    store, _, _, served = store
    served[FEED] = feed(version="0.2.7")
    assert store.check()["updateAvailable"] is False


def test_install_downloads_verifies_and_opens(store, tmp_path):
    store, opened, payload, _ = store
    store.check()
    assert store.install()["installing"] is True
    for _ in range(100):
        state = store.state()
        if state["install"] and state["install"]["phase"] in ("done", "error"):
            break
        import time

        time.sleep(0.01)
    assert state["install"]["phase"] == "done", state["install"]
    assert opened and opened[0][1] == "appimage"
    assert open(opened[0][0], "rb").read() == payload
    assert os.access(opened[0][0], os.X_OK)


def test_install_refuses_a_bad_checksum(store, tmp_path):
    store, opened, _, served = store
    served[ASSET + ".sha256"] = f"{'0' * 64}  os-lab_0.2.8_linux_amd64.AppImage\n".encode()
    store.check()
    store.install()
    for _ in range(100):
        state = store.state()
        if state["install"] and state["install"]["phase"] in ("done", "error"):
            break
        import time

        time.sleep(0.01)
    assert state["install"]["phase"] == "error"
    assert "SHA-256" in state["install"]["error"]
    assert not opened


def test_check_refuses_a_foreign_url(monkeypatch, tmp_path):
    monkeypatch.setenv("OSLAB_APP_KIND", "appimage")
    served = {FEED: feed(url="https://evil.example/os-lab.AppImage")}

    def fetch(url, limit):
        return served[url]

    store = app_update.AppUpdateStore(version="0.2.7", feed_url=FEED, fetch=fetch,
                                      download_dir=str(tmp_path))
    with pytest.raises(app_update.AppUpdateError):
        store.check()


def test_unsupported_without_a_running_version(monkeypatch):
    monkeypatch.delenv("OSLAB_APP_VERSION", raising=False)
    store = app_update.AppUpdateStore(version="")
    assert store.supported() is False
    assert store.state()["updateAvailable"] is False


def test_install_reports_download_progress(store, tmp_path, monkeypatch):
    store, opened, payload, served = store
    seen = []

    def download(url, limit, progress=None):
        data = served[url]
        progress(len(data) // 2, len(data))
        seen.append(store.state()["install"]["received"])
        progress(len(data), len(data))
        return data

    store.download = download
    store.check()
    first = store.install()
    assert first["installing"] is True and first["install"]["received"] == 0
    for _ in range(200):
        state = store.state()
        if state["install"]["phase"] in ("done", "error"):
            break
        import time

        time.sleep(0.01)
    assert state["install"]["phase"] == "done"
    assert seen == [len(payload) // 2]
    assert state["install"]["received"] == state["install"]["total"] == len(payload)
    assert state["install"]["openedAt"]


def test_busy_work_lists_running_lab_and_cleanup_jobs():
    lab = [{"id": "a", "label": "Start Android", "lab": "android", "state": "running"},
           {"id": "b", "label": "Old", "state": "done"}]
    cleanup = [{"id": "c", "kind": "clean", "state": "running", "progress": {"itemsDone": 1, "itemsTotal": 4}},
               {"id": "d", "kind": "scan", "state": "failed", "progress": {}}]
    busy = app_update.busy_work(lab, cleanup)
    assert [item["id"] for item in busy] == ["a", "c"]
    assert busy[1]["progress"] == 0.25
    assert app_update.busy_work([], []) == []


def test_a_mac_disk_image_is_mounted_opened_and_reported(monkeypatch):
    import plistlib
    import subprocess

    calls = []
    plist = plistlib.dumps({"system-entities": [{"dev-entry": "/dev/disk9"}, {"mount-point": "/Volumes/os-lab"}]})

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=plist)

    monkeypatch.setattr(app_update.sys, "platform", "darwin")
    monkeypatch.setattr(app_update.subprocess, "run", run)
    assert app_update.default_opener("/tmp/os-lab.dmg", "dmg") == "/Volumes/os-lab"
    assert calls == [["hdiutil", "attach", "-plist", "/tmp/os-lab.dmg"], ["open", "/Volumes/os-lab"]]


def test_an_image_that_will_not_mount_is_still_opened(monkeypatch):
    import subprocess

    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        if argv[0] == "hdiutil":
            raise subprocess.CalledProcessError(1, argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(app_update.sys, "platform", "darwin")
    monkeypatch.setattr(app_update.subprocess, "run", run)
    assert app_update.default_opener("/tmp/os-lab.dmg", "dmg") == "/tmp/os-lab.dmg"
    assert calls[-1] == ["open", "/tmp/os-lab.dmg"]


def installers(folder, *versions):
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / f"os-lab_{version}_linux_amd64.AppImage" for version in versions]
    for path in paths:
        path.write_bytes(b"x")
    return paths


def test_startup_removes_only_installers_the_running_version_has_passed(store, tmp_path, monkeypatch):
    store = store[0]
    folder = tmp_path / "downloads"
    running, *_ = installers(folder, "0.2.5", "0.2.6", "0.2.7", "0.2.8")
    (folder / "notes.dmg").write_bytes(b"mine")
    monkeypatch.setenv("APPIMAGE", str(running))
    assert sorted(store.prune_installers()) == [f"os-lab_0.2.{n}_linux_amd64.AppImage" for n in (6, 7)]
    assert sorted(item.name for item in folder.iterdir()) == [
        "notes.dmg", "os-lab_0.2.5_linux_amd64.AppImage", "os-lab_0.2.8_linux_amd64.AppImage"]


def test_a_verified_download_replaces_the_other_installers(store, tmp_path, monkeypatch):
    store = store[0]
    monkeypatch.delenv("APPIMAGE", raising=False)
    folder = tmp_path / "downloads"
    installers(folder, "0.2.6", "0.2.9")
    store.check()
    store.install()
    for _ in range(100):
        if (store.state()["install"] or {}).get("phase") in ("done", "error"):
            break
        import time

        time.sleep(0.01)
    assert [item.name for item in folder.iterdir()] == ["os-lab_0.2.8_linux_amd64.AppImage"]


def test_nothing_is_removed_when_the_running_version_is_unknown(tmp_path):
    folder = tmp_path / "downloads"
    installers(folder, "0.1.0")
    assert app_update.AppUpdateStore(version="", download_dir=str(folder)).prune_installers() == []
    assert len(list(folder.iterdir())) == 1
