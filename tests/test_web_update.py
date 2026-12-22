import io
import time
import zipfile

from app.models import db
from app.security import TwoFactor, totp
from test_access import app, create_user, login  # noqa: F401


def test_upload_update(app, tmp_path):
    app.config["UPDATE_DIR"] = tmp_path
    (tmp_path / "agent").touch()
    create_user(app, username="adm", role="admin")
    client = app.test_client()
    login(client, "adm")
    client.get("/2fa")
    with app.app_context():
        secret = db.session.get(TwoFactor, 1).secret
    now = int(time.time()) // 30
    client.post("/2fa", data={"code": totp(secret, now - 1)})
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as z:
        z.writestr("update.json", '{"product":"energosluzhba-stan2000","version":"9.0.0"}')
    data = b"#!/bin/bash\nexit 0\n__ARCHIVE__\n" + package.getvalue()

    def send(code):
        client.post("/admin/update", data={"code": code, "package": (io.BytesIO(data), "u.sh")})

    send("000000x")
    assert not (tmp_path / "pending.zip").exists()
    send(totp(secret, now))
    assert (tmp_path / "pending.zip").read_bytes() == package.getvalue()
