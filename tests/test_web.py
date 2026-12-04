"""Tests for the local web app: security checks, the job API, and the whole flow over HTTP."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from photos_toolkit_user import app as webapp
from photos_toolkit_user.app import create_app, default_port

H = {"X-Photos-Toolkit": "1"}


@pytest.fixture
def web():
    app = create_app(port=8765, extra_allowed_hosts={"testserver"})
    with TestClient(app) as client:
        yield client


@pytest.fixture
def library(make_library):
    return make_library(["original", "resized", "recompressed", "unrelated"])


def finish(web, job_id: str, timeout: float = 60) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        job = web.get(f"/api/jobs/{job_id}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def run(web, command: str, **args) -> dict:
    response = web.post("/api/run", json={"command": command, "args": args}, headers=H)
    assert response.status_code == 202, response.text
    return finish(web, response.json()["job_id"])


# ---------- the page ----------

def test_the_page_is_served_with_its_safety_features(web):
    response = web.get("/")
    assert response.status_code == 200 and "text/html" in response.headers["content-type"]
    html = response.text
    assert "Your original photos are never modified or deleted" in html
    assert 'id="dryrun" type="checkbox" checked' in html          # dry run is ON by default
    assert "Confirm and create albums" in html and 'id="confirmbtn" class="secondary" disabled' in html
    assert 'id="dist" type="range"' in html and 'id="mode"' in html and 'id="cmd"' in html
    assert "Content-Security-Policy" in response.headers
    assert "http://" not in html.replace("http://127", "") and "https://" not in html   # no outside resources
    for risky in (".innerHTML", ".outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert risky not in html, risky                              # names are never parsed as HTML


# ---------- security ----------

def test_foreign_hosts_origins_and_missing_header_are_refused(web):
    assert web.get("/api/status", headers={"Host": "evil.example"}).status_code == 403   # DNS rebinding
    assert web.get("/api/status", headers={"Origin": "http://evil.example"}).status_code == 403
    assert web.post("/api/run", json={"command": "status", "args": {}}).status_code == 403  # no header
    assert web.post("/api/run", json={"command": "status", "args": {}},
                    headers={**H, "Origin": "http://evil.example"}).status_code == 403
    assert web.get("/api/status").status_code == 200
    assert web.get("/api/status", headers={"Origin": "http://testserver"}).status_code == 200


def test_port_setting():
    assert default_port() == 8765


@pytest.mark.parametrize("value", ["abc", "80", "70000"])
def test_bad_port_settings_are_rejected(monkeypatch, value):
    monkeypatch.setenv("PHOTOS_TOOLKIT_WEB_PORT", value)
    with pytest.raises(ValueError, match="PHOTOS_TOOLKIT_WEB_PORT"):
        default_port()


def test_port_setting_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("PHOTOS_TOOLKIT_WEB_PORT", "9123")
    assert default_port() == 9123


def test_main_refuses_a_port_that_is_in_use(monkeypatch, capsys):
    monkeypatch.setattr(webapp, "_port_in_use", lambda port: True)
    assert webapp.main(["--no-browser", "--port", "9000"]) == 1
    assert "already in use" in capsys.readouterr().err
    assert webapp.main(["--port", "80"]) == 2


# ---------- API basics ----------

def test_info_lists_discovered_commands(web):
    info = web.get("/api/info").json()
    assert info["server"] == "photos-toolkit"
    assert {"scan", "find", "create-albums", "report"} <= {c["name"] for c in info["commands"]}
    assert info["unavailable"] == [] and info["other_tools"] == []


def test_bad_requests_get_clear_errors(web):
    r = web.post("/api/run", json={"command": "bogus", "args": {}}, headers=H)
    assert r.status_code == 400 and "Unknown command" in r.json()["error"]
    r = web.post("/api/run", json={"command": "scan", "args": {}}, headers=H)
    assert r.status_code == 400 and "needs: folder" in r.json()["error"]
    r = web.post("/api/command", json={"line": "find --mode wrong"}, headers=H)
    assert r.status_code == 400 and "invalid choice" in r.json()["error"]
    assert web.get("/api/jobs/nope").status_code == 404
    assert web.get("/api/groups/999/preview").status_code == 400
    assert web.get("/report/latest").status_code == 404


def test_a_failing_job_reports_the_servers_message(web, tmp_path):
    job = run(web, "scan", folder=str(tmp_path / "missing"))
    assert job["status"] == "error" and "missing" in job["error"]


# ---------- the whole flow ----------

def test_scan_find_browse_and_preview(web, library):
    job = run(web, "scan", folder=str(library))
    assert job["status"] == "done" and job["data"]["scanned"] == 4 and job["done"] == job["total"] == 4
    assert "Read as a plain folder" in job["text"]
    status = web.get("/api/status").json()
    assert status["total_photos"] == 4

    found = run(web, "find", mode="auto", method="phash", max_distance=8, include_album_copies=False, max_groups=1)
    assert found["data"]["groups_total"] == 1 and found["data"]["fallback_used"] is True

    page = web.get("/api/groups?offset=0&limit=10").json()
    assert page["groups_total"] == 1
    group = page["groups"][0]
    assert sum(m["is_keeper"] for m in group["members"]) == 1
    assert web.get("/api/groups?offset=5&limit=10").json()["groups"] == []

    preview = web.get(f"/api/groups/{group['group_id']}/preview?thumbnail_size=96").json()
    assert all(m["thumbnail"].startswith("data:image/jpeg;base64,") for m in preview["members"])


def test_thumbnails_are_not_stored_in_job_results(web, library):
    run(web, "scan", folder=str(library))
    run(web, "find", mode="similar")
    job = run(web, "preview", group_id=1)
    assert job["status"] == "done" and "base64" not in str(job["data"]) and "thumbnail ok" in job["text"]


def test_command_box_runs_commands_and_shows_text(web, library):
    r = web.post("/api/command", json={"line": f'scan "{library}" --limit 2'}, headers=H)
    job = finish(web, r.json()["job_id"])
    assert job["status"] == "done" and job["data"]["scanned"] == 2
    r = web.post("/api/command", json={"line": "tools"}, headers=H)
    assert "library_scan_folder" in finish(web, r.json()["job_id"])["text"]


def test_albums_are_a_dry_run_until_confirmed_and_go_where_you_choose(web, library, tmp_path):
    run(web, "scan", folder=str(library))
    run(web, "find", mode="similar")
    out = tmp_path / "my albums"
    plan = run(web, "create-albums", output_dir=str(out))
    assert plan["data"]["dry_run"] is True and "PLAN (nothing created yet)" in plan["text"] and not out.exists()
    made = run(web, "create-albums", output_dir=str(out), yes=True, link_mode="copy")
    assert made["data"]["dry_run"] is False and made["data"]["files_created"] == 3
    assert len(list(out.glob("Similar *"))) == 1
    inside = run(web, "create-albums", output_dir=str(library / "albums"))
    assert inside["status"] == "error" and "inside a photo folder" in inside["error"]
    bad = run(web, "create-albums", output_dir="relative/dir")
    assert bad["status"] == "error" and "full path" in bad["error"]


def test_report_export_and_download(web, library, tmp_path):
    run(web, "scan", folder=str(library))
    run(web, "find", mode="similar")
    folder = tmp_path / "reports here"
    job = run(web, "report", format="html", output_dir=str(folder))
    assert job["status"] == "done" and list(folder.glob("*.html"))
    page = web.get("/report/latest")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "KEEP" in page.text and "sandbox" in page.headers["content-security-policy"]
    run(web, "report", format="csv", output_dir=str(folder))
    csv_page = web.get("/report/latest")
    assert "text/csv" in csv_page.headers["content-type"] and csv_page.text.startswith("\ufeffgroup_id")