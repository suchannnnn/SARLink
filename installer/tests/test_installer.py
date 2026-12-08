"""Unit tests for the SARLink installer (no network, Docker or installs needed).

Run from the project root with any Python 3.8+ that has pytest, e.g. the backend venv:
    backend/.venv/bin/python -m pytest installer/tests -q        (Windows: backend\\.venv\\Scripts\\python)
"""
import os
import shutil
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "installer"))
sys.dont_write_bytecode = True

from sarlink_installer import project, secrets  # noqa: E402
from sarlink_installer.ui import UI, NeedsInput  # noqa: E402

# A line produced by the real `mosquitto_passwd -b passwd alice s3cret` (Mosquitto 2.0.18).
REAL_MOSQUITTO_LINE = ("alice:$7$101$7xo3rKjbbsSz8AFK$DKNK5laxGQ6/NfBOevIdU9vNVm2Ms11g1tXbW4rZbdrNbmRarUMRZd"
                       "MWeHDpFoCFYXSwpyptXmPv4x/Wavbi0A==")


@pytest.fixture
def tmp_project(tmp_path):
    """A copy of the parts of the repo the installer reads (examples, layout markers)."""
    dst = tmp_path / "my project with spaces" / "sarlink"
    for rel in ("backend/app/public.py", "deploy/docker-compose.yml", "backend/.env.example",
                "deploy/.env.example", "nodes/bots.env.example"):
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(os.path.join(ROOT, rel), dst / rel)
    return str(dst)


def make_ctx(root, dry_run=False, yes=True):
    paths = project.Paths(root)
    ui = UI(paths.logs, dry_run=dry_run, assume_yes=yes, name="test")
    plat = types.SimpleNamespace(os="linux", is_root=False)
    return project.Ctx(ui, plat, paths, types.SimpleNamespace())


# ---------------------------------------------------------------- mosquitto passwd
def test_verifies_a_real_mosquitto_passwd_line():
    user, encoded = REAL_MOSQUITTO_LINE.split(":", 1)
    assert secrets.verify_hash("s3cret", encoded)
    assert not secrets.verify_hash("wrong", encoded)


def test_hash_roundtrip_and_format():
    h = secrets.mosquitto_hash("pa ss-wörd")
    parts = h.split("$")
    assert parts[1] == "7" and parts[2] == "101"
    assert secrets.verify_hash("pa ss-wörd", h)


def test_passwd_has_the_same_users_as_make_passwd_sh(tmp_path):
    text = secrets.build_passwd("svc-pw-123", "bot-pw-456")
    users = [l.split(":")[0] for l in text.strip().splitlines()]
    assert users == ["fastapi-service"] + ["NODE-%02d" % i for i in range(3, 11)]
    f = tmp_path / "passwd"
    f.write_text(text)
    assert secrets.passwd_matches(str(f), "svc-pw-123", "bot-pw-456")
    assert not secrets.passwd_matches(str(f), "svc-pw-123", "other")


def test_placeholders_from_the_example_files_are_recognised():
    for v in ("root-change-me", "sarlink-change-me", "paste-a-long-random-string-here", "change-me-service",
              "change-me-bot", "100.x.y.z", None, ""):
        assert secrets.is_placeholder(v)
    assert not secrets.is_placeholder(secrets.token())


# ---------------------------------------------------------------- env files
def test_render_env_keeps_comments_and_replaces_only_given_keys(tmp_project):
    ex = os.path.join(tmp_project, "nodes", "bots.env.example")
    out = project.render_env(ex, {"MQTT_HOST": "sarlink-host", "BOT_PASSWORD": "abc123xyz"})
    assert "MQTT_HOST=sarlink-host" in out and "BOT_PASSWORD=abc123xyz" in out
    assert "# Broker address" in out                       # comments kept
    assert "SPEED_SCALE=3" in out and "# 1 = real walking speed" in out   # untouched key + inline comment
    assert out.count("MQTT_HOST=") == 1


def test_read_env_ignores_comments_and_inline_comments(tmp_path):
    f = tmp_path / "x.env"
    f.write_text("# c\nA=1\nB=two   # note\n\nC=x=y\n")
    assert project.read_env(str(f)) == {"A": "1", "B": "two", "C": "x=y"}


def test_write_file_detects_unchanged_content_despite_new_header(tmp_project):
    ctx = make_ctx(tmp_project)
    path = os.path.join(tmp_project, "deploy", ".env")
    ex = os.path.join(tmp_project, "deploy", ".env.example")
    assert project.write_file(ctx, path, project.render_env(ex, {"MYSQL_PASSWORD": "p1"}), "deploy/.env") == "created"
    assert project.write_file(ctx, path, project.render_env(ex, {"MYSQL_PASSWORD": "p1"}), "deploy/.env") == "unchanged"


def test_existing_files_are_kept_unless_the_user_agrees(tmp_project):
    ctx = make_ctx(tmp_project, yes=True)          # --yes answers the default
    path = os.path.join(tmp_project, "backend", ".env")
    with open(path, "w") as f:
        f.write("MINE=1\n")
    assert project.write_file(ctx, path, "NEW=1\n", "backend/.env", default_replace=False) == "kept"
    assert open(path).read() == "MINE=1\n"
    assert project.write_file(ctx, path, "NEW=1\n", "backend/.env", default_replace=True) == "replaced"
    assert open(path).read() == "NEW=1\n"
    assert any(n.startswith(".env.bak-") for n in os.listdir(os.path.dirname(path)))


def test_dry_run_writes_nothing(tmp_project):
    ctx = make_ctx(tmp_project, dry_run=True)
    path = os.path.join(tmp_project, "nodes", "bots.env")
    project.write_file(ctx, path, "X=1\n", "nodes/bots.env")
    secrets.append_section(ctx, "t", {"a": "secret-value-1"})
    project.save_state(ctx)
    assert not os.path.exists(path)
    assert not os.path.exists(ctx.paths.secrets_file)
    assert not os.path.exists(ctx.paths.state)


# ---------------------------------------------------------------- secrets never in logs
def test_registered_secrets_are_redacted_from_logs_and_screen(tmp_project, capsys):
    ctx = make_ctx(tmp_project)
    ctx.ui.add_secret("Sup3r-Secret-Value")
    ctx.ui.info("password is Sup3r-Secret-Value")
    ctx.ui.show_secret_block("keys", ["Sup3r-Secret-Value"])   # the ONE intentional display
    ctx.ui.close()
    out = capsys.readouterr().out
    log = open(ctx.ui.log_path, encoding="utf-8").read()
    assert "password is ****" in out
    assert "Sup3r-Secret-Value" in out          # shown once in the secret block (console only)
    assert "Sup3r-Secret-Value" not in log


def test_secrets_file_is_private_and_parsed_back(tmp_project):
    ctx = make_ctx(tmp_project)
    secrets.append_section(ctx, "host setup", {"broker_bot_password": "bot-pw-777"})
    secrets.append_section(ctx, "later", {"broker_bot_password": "bot-pw-888"})
    assert secrets.read_saved(ctx)["broker_bot_password"] == "bot-pw-888"     # newest wins
    if os.name != "nt":
        assert oct(os.stat(ctx.paths.secrets_file).st_mode & 0o777) == "0o600"


def test_unattended_mode_refuses_to_guess_required_input(tmp_project):
    ctx = make_ctx(tmp_project, yes=True)
    with pytest.raises(NeedsInput):
        ctx.ui.ask_text("Paste the broker bot password", secret=True)


# ---------------------------------------------------------------- project discovery
def test_find_root_from_a_nested_folder_with_spaces(tmp_project):
    nested = os.path.join(tmp_project, "installer", "deep folder")
    os.makedirs(nested)
    assert project.find_root([nested]) == tmp_project
