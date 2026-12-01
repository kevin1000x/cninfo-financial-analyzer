"""A live QA helper must never clean up an unrelated real account."""

from types import SimpleNamespace

import pytest

from scripts import smoke_workbench as smoke


def fixture_smoke(tmp_path):
    item = smoke.Smoke.__new__(smoke.Smoke)
    path = tmp_path / ".env.qa.json"
    path.write_text("{}")
    item.args = SimpleNamespace(accounts_file=path)
    item.supabase = "https://project.supabase.co"
    item.public_key = "public-test-key"
    item.admin = {"apikey": "server-test-key"}
    item.tokens = {"alice": "user-session"}
    item.state = {"created_by": smoke.MARKER, "fixture_id": "fixture-one", "accounts": {
        "alice": {"id": "qa-user", "email": "qa@example.invalid", "password": "test-only"},
    }}
    return item


def test_cleanup_refuses_an_unrelated_user_before_any_write(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    calls = []

    def request(method, url, **kwargs):
        calls.append(method)
        return SimpleNamespace(json=lambda: {"email": "qa@example.invalid", "app_metadata": {}})

    monkeypatch.setattr(smoke, "request", request)
    with pytest.raises(smoke.SmokeFailure, match="non-fixture"):
        item.cleanup()
    assert calls == ["GET"]
    assert item.args.accounts_file.exists()


def test_cleanup_globally_signs_out_before_deleting_only_tagged_user(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url))
        return SimpleNamespace(json=lambda: {
            "email": "qa@example.invalid",
            "app_metadata": {"qa_creator": smoke.MARKER, "qa_fixture": "fixture-one"},
        })

    monkeypatch.setattr(smoke, "request", request)
    monkeypatch.setattr(item, "sign_in", lambda *_: None)
    item.cleanup()
    assert [method for method, _ in calls] == ["GET", "POST", "DELETE"]
    assert calls[1][1].endswith("/logout?scope=global")
    assert calls[2][1].endswith("/admin/users/qa-user")
    assert not item.args.accounts_file.exists()


def test_existing_qa_passwords_are_reused_without_creating_new_users(monkeypatch, tmp_path):
    item = fixture_smoke(tmp_path)
    signed_in = []
    monkeypatch.setattr(item, "sign_in", signed_in.append)
    monkeypatch.setattr(smoke, "request", lambda *a, **kw: pytest.fail("unexpected user creation"))
    item.prepare_accounts()
    assert signed_in == ["alice"]
