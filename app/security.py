"""Двухфакторная аутентификация (TOTP, RFC 6238) и админ-панель."""
import base64, hashlib, hmac, secrets, struct, time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import segno
from flask import abort, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, logout_user, user_logged_in, user_logged_out
from sqlalchemy import select

from .models import db, User


class TwoFactor(db.Model):
    user_id = db.Column(db.Integer, primary_key=True)
    secret = db.Column(db.String(64), nullable=False)
    enabled = db.Column(db.Boolean, default=False, nullable=False)
    last_step = db.Column(db.Integer, default=0, nullable=False)
    failures = db.Column(db.Integer, default=0, nullable=False)
    recovery = db.Column(db.Text, default="", nullable=False)


class Setting(db.Model):
    key = db.Column(db.String(40), primary_key=True)
    value = db.Column(db.String(500), nullable=False)


def get_setting(key, default=""):
    row = db.session.get(Setting, key)
    return row.value if row else default


def require_2fa():
    default = current_app.config.get("REQUIRE_2FA", not current_app.testing)
    return get_setting("require_2fa", "1" if default else "0") == "1"


def totp(secret, step):
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    pos = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[pos:pos + 4])[0] & 0x7fffffff) % 1000000:06d}"


def digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


def check_code(row, code):
    code = code.replace(" ", "").replace("-", "").lower()
    now = int(time.time()) // 30
    for step in (now - 1, now, now + 1):
        if step > row.last_step and hmac.compare_digest(totp(row.secret, step).encode(), code.encode()):
            row.last_step = step
            return True
    codes = row.recovery.split()
    if digest(code) in codes:  # резервный код одноразовый
        codes.remove(digest(code))
        row.recovery = " ".join(codes)
        return True
    return False


def register(app):
    def forget(*_args, **_kwargs):
        session.pop("2fa_ok", None)

    user_logged_in.connect(forget, app, weak=False)
    user_logged_out.connect(forget, app, weak=False)

    @app.before_request
    def enforce_2fa():
        if not current_user.is_authenticated or request.endpoint in {"static", "logout", "health"}:
            return None
        row = db.session.get(TwoFactor, current_user.id)
        if row and row.enabled:
            if session.get("2fa_ok") != current_user.id and request.endpoint != "two_factor":
                return redirect(url_for("two_factor"))
        elif require_2fa() and not current_user.must_change_password and request.endpoint != "two_factor":
            return redirect(url_for("two_factor"))
        return None

    # Подтверждение кода не должно перебиваться требованием сменить пароль
    @app.route("/2fa", methods=["GET", "POST"])
    @login_required
    def two_factor():
        row = db.session.get(TwoFactor, current_user.id)
        if not row:
            row = TwoFactor(user_id=current_user.id, enabled=False, last_step=0, failures=0, recovery="",
                            secret=base64.b32encode(secrets.token_bytes(20)).decode())
            db.session.add(row)
            db.session.commit()
        verified = session.get("2fa_ok") == current_user.id
        if request.method == "POST":
            if check_code(row, request.form.get("code", "")):
                row.failures = 0
                codes = None
                if not row.enabled:
                    row.enabled = True
                    codes = [secrets.token_hex(5) for _ in range(8)]
                    row.recovery = " ".join(map(digest, codes))
                db.session.commit()
                session["2fa_ok"] = current_user.id
                if codes:
                    return render_template("two_factor.html", codes=codes)
                return redirect(url_for("dashboard"))
            row.failures += 1
            if row.failures >= int(get_setting("max_attempts", "5")):
                row.failures = 0
                current_user.locked_until = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(
                    minutes=int(get_setting("lock_minutes", "15")))
                db.session.commit()
                logout_user()
                flash("Слишком много неверных кодов. Вход временно заблокирован.", "danger")
                return redirect(url_for("login"))
            db.session.commit()
            flash("Неверный код. Проверьте время на телефоне.", "danger")
        qr = None
        if not row.enabled:
            uri = f"otpauth://totp/{quote('СТАН2000:' + current_user.username)}?secret={row.secret}&issuer={quote('СТАН2000')}"
            qr = segno.make(uri).svg_inline(scale=5, light="#fff")
        return render_template("two_factor.html", row=row, qr=qr, verified=verified)

    @app.route("/admin", methods=["GET", "POST"])
    @login_required
    def admin_panel():
        if current_user.role != "admin":
            abort(403)
        if request.method == "POST":
            reset = request.form.get("reset", type=int)
            if reset:
                TwoFactor.query.filter_by(user_id=reset).delete()
                flash("2FA сброшена. Пользователь настроит её при следующем входе.", "success")
            else:
                values = {"require_2fa": "1" if request.form.get("require_2fa") else "0",
                          "announcement": request.form.get("announcement", "").strip()[:500]}
                for key, low, high, default in (("max_attempts", 3, 10, 5), ("lock_minutes", 1, 1440, 15)):
                    number = request.form.get(key, default, type=int)
                    values[key] = str(min(high, max(low, number)))
                for key, value in values.items():
                    db.session.merge(Setting(key=key, value=value))
                flash("Настройки сохранены.", "success")
            db.session.commit()
            return redirect(url_for("admin_panel"))
        protected = {r.user_id for r in TwoFactor.query.filter_by(enabled=True)}
        return render_template("admin.html", users=db.session.scalars(select(User).order_by(User.full_name)).all(),
                               protected=protected, require=require_2fa(), get=get_setting)

    @app.cli.command("reset-2fa")
    @__import__("click").argument("username")
    def reset_2fa(username):
        """Сбросить 2FA, если администратор потерял телефон и резервные коды."""
        user = db.session.scalar(select(User).where(User.username == username))
        if user:
            TwoFactor.query.filter_by(user_id=user.id).delete()
            db.session.commit()
        print("2FA сброшена" if user else "Пользователь не найден")

    app.context_processor(lambda: {"announcement": get_setting("announcement")
                                   if session.get("_user_id") else ""})
