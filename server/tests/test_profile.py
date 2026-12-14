"""SC-14. Профиль, пароль и сессии проверяются на PostgreSQL."""
import base64
import io

from PIL import Image

from conftest import ORIGIN, db_dump


def patch(api, body, path="", headers=ORIGIN):
    return api.c.patch("/api/v1/auth/me" + path, json=body, headers=headers)


def avatar(size=256, fmt="JPEG"):
    data = io.BytesIO()
    Image.new("RGB", (size, size), "green").save(data, format=fmt)
    return base64.b64encode(data.getvalue()).decode()


def test_profile_ownership_and_reset(client_factory, settings):
    api, other = client_factory(), client_factory()
    for path in ("", "/credentials"):
        assert patch(api, {}, path).status_code == 401
    me = api.register_login("profile@test.ru")
    assert me["display_name"] is None and me["avatar_jpeg_base64"] is None
    other.register_login("other@test.ru")
    photo = avatar()
    assert patch(api, {"avatar_jpeg_base64": photo}).status_code == 200
    r = patch(api, {"display_name": "  Повар 🎂  "}).json()
    assert r["display_name"] == "Повар 🎂" and r["avatar_jpeg_base64"] == photo
    assert "password_hash" not in r and other.get("/auth/me").json()["display_name"] is None
    assert patch(api, {"display_name": None}).json()["avatar_jpeg_base64"] == photo
    assert patch(api, {"avatar_jpeg_base64": None}).json()["display_name"] is None
    assert api.get("/auth/me").json()["avatar_jpeg_base64"] is None
    dump = db_dump(settings)
    assert "Повар" not in dump and photo not in dump


def test_invalid_profile_is_atomic(client_factory):
    api = client_factory()
    api.register_login("bad@test.ru")
    assert patch(api, {"display_name": "test"}, headers={"Origin": "https://other.test"}).status_code == 403
    for body in ({}, {"role": "admin"}, {"user_id": "other"}, {"email": "new@test.ru"},
                 {"display_name": "  "}, {"display_name": "a\nb"}, {"display_name": "я"*41}):
        assert patch(api, body).status_code == 400
    for bad in (42, "", "!!!", avatar(32), avatar(fmt="PNG"), avatar()[:-8], "A"*175000,
                base64.b64encode(b"fake\xff\xd9").decode()):
        assert patch(api, {"display_name": "test", "avatar_jpeg_base64": bad}).status_code == 400
    assert api.get("/auth/me").json()["display_name"] is None


def test_credentials_revoke_only_own_sessions_and_keep_history(client_factory, settings):
    api, second, other = client_factory(), client_factory(), client_factory()
    old = {"email": "me@test.ru", "password": "Secret123"}
    me = api.register_login(**old)
    other.register_login("other@test.ru")
    assert second.post("/auth/login", old).status_code == 200
    chat_id = api.post("/selections", {"products_text": "рис"}).json()["chat_id"]
    patch(api, {"display_name": "Повар"})
    body = {"current_password": old["password"], "email": " New@Test.RU ", "new_password": "NewSecret123"}
    for invalid in ({"current_password": "Secret123"}, dict(body, role="admin"), dict(body, new_password="x")):
        assert patch(api, invalid, "/credentials").status_code == 400
    assert patch(api, dict(body, current_password="wrong"), "/credentials").status_code == 403
    conflict = patch(api, dict(body, email="OTHER@test.ru"), "/credentials")
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "EMAIL_EXISTS"
    assert second.get("/auth/me").json()["email"] == old["email"]
    r = patch(api, body, "/credentials")
    assert r.status_code == 204 and not r.content and "Max-Age=0" in r.headers["set-cookie"]
    assert api.get("/auth/me").status_code == second.get("/auth/me").status_code == 401
    assert other.get("/auth/me").status_code == 200
    assert api.post("/auth/login", old).status_code == 401
    assert api.post("/auth/login", dict(old, email="new@test.ru")).status_code == 401
    new = api.post("/auth/login", {"email": "new@test.ru", "password": body["new_password"]}).json()
    assert new["user_id"] == me["user_id"] and new["display_name"] == "Повар"
    assert api.get("/chats/" + chat_id).status_code == 200
    assert "Secret123" not in db_dump(settings)


def test_admin_credentials_separately(client_factory, make_admin):
    api = client_factory()
    email, password = make_admin()
    for field, value in (("email", "newadmin@test.ru"), ("new_password", "NewPassword123")):
        assert api.post("/auth/login", {"email": email, "password": password}).json()["role"] == "admin"
        assert patch(api, {"current_password": password, field: value}, "/credentials").status_code == 204
        email = "newadmin@test.ru"
    assert api.post("/auth/login", {"email": email, "password": "NewPassword123"}).json()["role"] == "admin"


def test_credentials_rate_limit(client_factory):
    api = client_factory()
    api.register_login("rate@test.ru")
    for i in range(6):
        r = patch(api, {"current_password": "wrong", "email": "updated@test.ru"}, "/credentials")
        assert r.status_code == (403 if i < 5 else 429)
    assert int(r.headers["retry-after"]) > 0
    assert api.get("/auth/me").json()["email"] == "rate@test.ru"
