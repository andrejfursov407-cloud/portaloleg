import time

from app.models import db
from app.security import TwoFactor, totp
from test_access import app, create_user, login  # noqa: F401


def test_2fa(app):
    app.config["REQUIRE_2FA"] = True
    create_user(app, username="adm", role="admin")
    client = app.test_client()
    login(client, "adm")
    assert client.get("/admin").location.endswith("/2fa")
    assert client.get("/2fa").status_code == 200
    with app.app_context():
        secret = db.session.get(TwoFactor, 1).secret
    now = int(time.time()) // 30
    assert "резервные коды" in client.post("/2fa", data={"code": totp(secret, now)}).get_data(as_text=True)
    assert client.get("/admin").status_code == 200
    client.post("/logout")
    login(client, "adm")
    assert client.get("/").location.endswith("/2fa")
    client.post("/2fa", data={"code": totp(secret, now)})  # повтор кода не принимается
    assert client.get("/").status_code == 302
