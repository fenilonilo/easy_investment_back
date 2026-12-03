"""PUT/GET/DELETE /user/me/avatar: valida tipo pelo conteúdo, limite de 2 MB, remove."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import user_router
from core.security import get_current_user
from infrastructure.database import get_db
from models.user import User
import datetime
import uuid

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


class Db:
    def add(self, _): pass
    def commit(self): pass
    def refresh(self, _): pass


def make():
    user = User(id=uuid.uuid4(), name="T", email="t@example.com", password_hash="x",
                birth_date=datetime.date(2001, 1, 1), investor_profile="CONSERVATIVE", is_active=True)
    app = FastAPI()
    app.include_router(user_router.router)
    app.dependency_overrides[get_db] = lambda: Db()
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app), user


def test_ciclo_upload_get_delete():
    c, user = make()
    assert c.get("/user/me/avatar").status_code == 404
    r = c.put("/user/me/avatar", files={"file": ("x.bin", PNG, "application/octet-stream")})
    assert r.status_code == 200 and r.json()["has_avatar"] is True and user.avatar_mime == "image/png"
    g = c.get("/user/me/avatar")
    assert g.status_code == 200 and g.content == PNG and g.headers["content-type"] == "image/png"
    assert c.delete("/user/me/avatar").status_code == 204 and user.avatar is None
    assert c.get("/user/me/avatar").status_code == 404


def test_rejeita_nao_imagem_e_grande():
    c, user = make()
    assert c.put("/user/me/avatar", files={"file": ("a.png", b"<svg/>", "image/png")}).status_code == 415
    big = PNG + b"0" * (2 * 1024 * 1024)
    assert c.put("/user/me/avatar", files={"file": ("a.png", big, "image/png")}).status_code == 413
    assert user.avatar_mime is None
