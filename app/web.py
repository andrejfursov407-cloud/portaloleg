from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse

import click
from flask import (Flask, abort, flash, jsonify, redirect, render_template, request,
                   send_from_directory, url_for)
from flask_login import (LoginManager, current_user, login_required, login_user,
                         logout_user)
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import func, inspect, or_, select, text
from sqlalchemy.exc import IntegrityError

from .models import (db, Section, User, Document, SitePlan, Equipment,
                     Material, Warehouse, StockMovement)

login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.login_message = "Войдите в систему для продолжения."
login_manager.login_message_category = "warning"
csrf = CSRFProtect()

ROLE_LABELS = {
    "admin": "Администратор",
    "section_head": "Начальник участка",
    "planner": "Планировщик",
    "foreman": "Мастер участка",
    "worker": "Ремонтный персонал",
}
SECTION_SEEDS = [
    ("Участок УОМ", "UOM"),
    ("Линия охлаждения стана", "COOLING"),
    ("Вентиляция и сантехника", "VENT"),
]
ALLOWED_UPLOADS = {"pdf", "png", "jpg", "jpeg", "webp", "doc", "docx", "xls", "xlsx", "odt", "ods", "txt", "csv"}
IMAGE_UPLOADS = {"png", "jpg", "jpeg", "webp"}


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)
    upload_folder = Path(app.instance_path) / "uploads"
    upload_folder.mkdir(parents=True, exist_ok=True)

    database_url = os.getenv("DATABASE_URL", "sqlite:///" + str(Path(app.instance_path) / "dev.sqlite3"))
    app.config.update(
        SECRET_KEY=os.getenv("SECRET_KEY", "dev-only-change-this-secret"),
        SQLALCHEMY_DATABASE_URI=database_url,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        MAX_CONTENT_LENGTH=25 * 1024 * 1024,
        UPLOAD_FOLDER=str(upload_folder),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "false").lower() == "true",
        SESSION_COOKIE_SAMESITE="Lax",
        REMEMBER_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "false").lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=10),
        PREFERRED_URL_SCHEME="https" if os.getenv("COOKIE_SECURE", "false").lower() == "true" else "http",
        APP_TIMEZONE=os.getenv("APP_TIMEZONE", "Europe/Moscow"),
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    from .security import register
    register(app)

    @app.before_request
    def require_password_change():
        if current_user.is_authenticated and current_user.must_change_password:
            allowed = {"change_password", "logout", "static", "health", "two_factor"}
            if request.endpoint not in allowed:
                return redirect(url_for("change_password"))

    @app.context_processor
    def inject_globals():
        return {"role_labels": ROLE_LABELS, "app_name": "ЭнергоСлужба СТАН2000"}

    def allowed_section_ids():
        if current_user.role == "admin":
            return {s.id for s in db.session.scalars(select(Section)).all()}
        return current_user.section_ids

    def can_manage_section(section_id: int) -> bool:
        return current_user.is_authenticated and (current_user.role == "admin" or section_id in current_user.section_ids)

    def leader_required(fn):
        @wraps(fn)
        @login_required
        def wrapper(*args, **kwargs):
            if not current_user.is_leader:
                abort(403)
            return fn(*args, **kwargs)
        return wrapper

    def admin_required(fn):
        @wraps(fn)
        @login_required
        def wrapper(*args, **kwargs):
            if current_user.role != "admin":
                abort(403)
            return fn(*args, **kwargs)
        return wrapper

    def upload_file(file_storage, *, images_only=False):
        if not file_storage or not file_storage.filename:
            return None
        # Keep a readable Unicode display name; the physical storage name is random.
        original = str(file_storage.filename).replace("\\", "/").rsplit("/", 1)[-1].strip()[:255]
        if not original or "." not in original:
            raise ValueError("У файла должно быть корректное расширение.")
        ext = original.rsplit(".", 1)[1].lower()
        allowed = IMAGE_UPLOADS if images_only else ALLOWED_UPLOADS
        if ext not in allowed:
            raise ValueError("Недопустимый формат файла.")
        stored = f"{uuid.uuid4().hex}.{ext}"
        file_storage.save(str(Path(app.config["UPLOAD_FOLDER"]) / stored))
        return stored, original

    def section_list_for_user():
        if current_user.role == "admin":
            return db.session.scalars(select(Section).order_by(Section.name)).all()
        return sorted(current_user.sections, key=lambda x: x.name)

    def scoped_user_query(section_ids):
        q = select(User).where(User.is_active.is_(True)).order_by(User.full_name)
        if current_user.role != "admin":
            q = q.join(User.sections).where(Section.id.in_(section_ids)).distinct()
        return db.session.scalars(q).all()

    @app.get("/sw.js")
    def service_worker():
        response = send_from_directory(app.static_folder, "sw.js")
        response.headers["Service-Worker-Allowed"] = "/"
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/health")
    def health():
        return jsonify(status="ok", application="energosluzhba-stan2000")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            user = db.session.scalar(select(User).where(func.lower(User.username) == username.lower()))
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            if user and user.locked_until and user.locked_until > now:
                flash("Слишком много попыток. Попробуйте позже.", "danger")
            elif user and user.is_active and user.check_password(password):
                user.failed_logins = 0
                user.locked_until = None
                user.last_login_at = now
                db.session.commit()
                login_user(user, remember=False, fresh=True)
                next_url = request.args.get("next", "")
                if user.must_change_password:
                    return redirect(url_for("change_password"))
                # Reject protocol-relative and absolute destinations to prevent open redirects.
                safe_next = next_url.startswith("/") and not next_url.startswith("//") and "\\" not in next_url and not urlparse(next_url).netloc
                return redirect(next_url if safe_next else url_for("dashboard"))
            else:
                if user:
                    user.failed_logins += 1
                    if user.failed_logins >= 5:
                        user.locked_until = now + timedelta(minutes=15)
                        user.failed_logins = 0
                    db.session.commit()
                flash("Неверный логин или пароль.", "danger")
        return render_template("login.html")

    @app.post("/logout")
    @login_required
    def logout():
        logout_user()
        flash("Вы вышли из системы.", "info")
        return redirect(url_for("login"))

    @app.route("/change-password", methods=["GET", "POST"])
    @login_required
    def change_password():
        if request.method == "POST":
            current_password = request.form.get("current_password", "")
            new_password = request.form.get("new_password", "")
            confirm = request.form.get("confirm_password", "")
            if not current_user.check_password(current_password):
                flash("Текущий пароль указан неверно.", "danger")
            elif len(new_password) < 10:
                flash("Новый пароль должен содержать не менее 10 символов.", "danger")
            elif new_password != confirm:
                flash("Новые пароли не совпадают.", "danger")
            else:
                current_user.set_password(new_password)
                current_user.must_change_password = False
                db.session.commit()
                flash("Пароль успешно изменён.", "success")
                return redirect(url_for("dashboard"))
        return render_template("change_password.html")

    @app.get("/")
    @login_required
    def dashboard():
        section_ids = allowed_section_ids()
        sections = section_list_for_user()
        equipment_query = select(Equipment)
        docs_query = select(Document)
        if current_user.role != "admin":
            equipment_query = equipment_query.where(Equipment.section_id.in_(section_ids))
            docs_query = docs_query.where(or_(Document.section_id.in_(section_ids), Document.section_id.is_(None)))
            workers = scoped_user_query(section_ids)
        else:
            workers = db.session.scalars(select(User).where(User.is_active.is_(True))).all()
        equipment_count = db.session.scalar(select(func.count()).select_from(equipment_query.subquery())) or 0
        docs_count = db.session.scalar(select(func.count()).select_from(docs_query.subquery())) or 0
        recent_docs = db.session.scalars(docs_query.order_by(Document.created_at.desc()).limit(5)).all()
        return render_template("dashboard.html", sections=sections, equipment_count=equipment_count,
                               docs_count=docs_count,
                               recent_docs=recent_docs, worker_count=len(workers))

    @app.route("/documents", methods=["GET", "POST"])
    @login_required
    def documents():
        sections = section_list_for_user()
        if request.method == "POST":
            if not current_user.is_leader:
                abort(403)
            title = request.form.get("title", "").strip()
            section_id_raw = request.form.get("section_id", "")
            category = request.form.get("category", "Инструкция").strip() or "Инструкция"
            if not title:
                flash("Укажите название документа.", "danger")
            else:
                try:
                    saved = upload_file(request.files.get("file"))
                    if not saved:
                        raise ValueError("Выберите файл для загрузки.")
                    section_id = int(section_id_raw) if section_id_raw else None
                    # Документ без участка виден всем, поэтому его добавляет только администратор.
                    if current_user.role != "admin" and (section_id is None or not can_manage_section(section_id)):
                        abort(403)
                    stored, original = saved
                    doc = Document(title=title, description=request.form.get("description", "").strip(),
                                   category=category, section_id=section_id, original_filename=original,
                                   stored_filename=stored, uploaded_by_id=current_user.id)
                    db.session.add(doc)
                    db.session.commit()
                    flash("Документ добавлен.", "success")
                    return redirect(url_for("documents"))
                except ValueError as exc:
                    flash(str(exc), "danger")
        q = select(Document).order_by(Document.created_at.desc())
        if current_user.role != "admin":
            q = q.where(or_(Document.section_id.in_(current_user.section_ids), Document.section_id.is_(None)))
        docs = db.session.scalars(q).all()
        return render_template("documents.html", documents=docs, sections=sections)

    @app.get("/documents/<int:document_id>/download")
    @login_required
    def download_document(document_id):
        doc = db.session.get(Document, document_id)
        if not doc:
            abort(404)
        if doc.section_id is not None and not can_manage_section(doc.section_id) and current_user.role != "worker":
            abort(403)
        if doc.section_id is not None and current_user.role == "worker" and doc.section_id not in current_user.section_ids:
            abort(403)
        return send_from_directory(app.config["UPLOAD_FOLDER"], doc.stored_filename,
                                   as_attachment=True, download_name=doc.original_filename)

    @app.route("/equipment", methods=["GET", "POST"])
    @login_required
    def equipment():
        sections = section_list_for_user()
        if request.method == "POST":
            if not current_user.is_leader:
                abort(403)
            try:
                section_id = int(request.form.get("section_id", ""))
                if not can_manage_section(section_id):
                    abort(403)
                lat = request.form.get("latitude", "").strip()
                lon = request.form.get("longitude", "").strip()
                px = request.form.get("plan_x", "").strip()
                py = request.form.get("plan_y", "").strip()
                sx = request.form.get("schematic_x", "").strip()
                sy = request.form.get("schematic_y", "").strip()
                photo = upload_file(request.files.get("photo"), images_only=True)
                manual = upload_file(request.files.get("manual"))
                item = Equipment(
                    section_id=section_id, title=request.form.get("title", "").strip(),
                    code=request.form.get("code", "").strip(),
                    category=request.form.get("category", "Оборудование").strip() or "Оборудование",
                    location_text=request.form.get("location_text", "").strip(),
                    details=request.form.get("details", "").strip(),
                    technical_data=request.form.get("technical_data", "").strip(),
                    valve_info=request.form.get("valve_info", "").strip(),
                    repair_materials=request.form.get("repair_materials", "").strip(),
                    latitude=float(lat) if lat else None, longitude=float(lon) if lon else None,
                    plan_x=float(px) if px else None, plan_y=float(py) if py else None,
                    schematic_x=float(sx) if sx else None, schematic_y=float(sy) if sy else None,
                    photo_filename=photo[0] if photo else None,
                    manual_filename=manual[0] if manual else None,
                    created_by_id=current_user.id)
                if not item.title or not item.code or not item.location_text:
                    raise ValueError("Заполните название, код и местоположение оборудования.")
                if item.latitude is not None and not (-90 <= item.latitude <= 90):
                    raise ValueError("Широта должна быть от -90 до 90.")
                if item.longitude is not None and not (-180 <= item.longitude <= 180):
                    raise ValueError("Долгота должна быть от -180 до 180.")
                if (item.latitude is None) != (item.longitude is None):
                    raise ValueError("Для географической карты укажите и широту, и долготу.")
                if (item.plan_x is None) != (item.plan_y is None):
                    raise ValueError("Для плана объекта укажите обе координаты X и Y.")
                if (item.schematic_x is None) != (item.schematic_y is None):
                    raise ValueError("Для технологической схемы укажите обе координаты X и Y.")
                if any(v is not None and not (0 <= v <= 100) for v in (item.plan_x, item.plan_y, item.schematic_x, item.schematic_y)):
                    raise ValueError("Координаты на плане и схеме должны быть в диапазоне от 0 до 100%.")
                db.session.add(item)
                db.session.commit()
                flash("Оборудование добавлено.", "success")
                return redirect(url_for("equipment"))
            except IntegrityError:
                db.session.rollback()
                flash("Такой код оборудования уже существует на выбранном участке.", "danger")
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "danger")
        q = select(Equipment).order_by(Equipment.section_id, Equipment.code)
        if current_user.role != "admin":
            q = q.where(Equipment.section_id.in_(current_user.section_ids))
        items = db.session.scalars(q).all()
        return render_template("equipment.html", equipment=items, sections=sections)

    @app.get("/equipment/<int:item_id>")
    @login_required
    def equipment_detail(item_id):
        item = db.session.get(Equipment, item_id)
        if not item:
            abort(404)
        if current_user.role != "admin" and item.section_id not in current_user.section_ids:
            abort(403)
        return render_template("equipment_detail.html", item=item)

    @app.route("/equipment/<int:item_id>/edit", methods=["GET", "POST"])
    @login_required
    def equipment_edit(item_id):
        item = db.session.get(Equipment, item_id)
        if not item:
            abort(404)
        if not current_user.is_leader or not can_manage_section(item.section_id):
            abort(403)
        sections = section_list_for_user()
        if request.method == "POST":
            old_photo = item.photo_filename
            old_manual = item.manual_filename
            try:
                section_id = int(request.form.get("section_id", ""))
                if not can_manage_section(section_id):
                    abort(403)
                lat = request.form.get("latitude", "").strip()
                lon = request.form.get("longitude", "").strip()
                px = request.form.get("plan_x", "").strip()
                py = request.form.get("plan_y", "").strip()
                sx = request.form.get("schematic_x", "").strip()
                sy = request.form.get("schematic_y", "").strip()
                item.section_id = section_id
                item.title = request.form.get("title", "").strip()
                item.code = request.form.get("code", "").strip()
                item.category = request.form.get("category", "Оборудование").strip() or "Оборудование"
                item.location_text = request.form.get("location_text", "").strip()
                item.details = request.form.get("details", "").strip()
                item.technical_data = request.form.get("technical_data", "").strip()
                item.valve_info = request.form.get("valve_info", "").strip()
                item.repair_materials = request.form.get("repair_materials", "").strip()
                item.latitude = float(lat) if lat else None
                item.longitude = float(lon) if lon else None
                item.plan_x = float(px) if px else None
                item.plan_y = float(py) if py else None
                item.schematic_x = float(sx) if sx else None
                item.schematic_y = float(sy) if sy else None
                item.status = request.form.get("status", "В работе")
                if item.status not in {"В работе", "На ремонте", "Остановлено", "В резерве"}:
                    raise ValueError("Выберите допустимый статус оборудования.")
                if not item.title or not item.code or not item.location_text:
                    raise ValueError("Заполните название, код и местоположение оборудования.")
                if item.latitude is not None and not (-90 <= item.latitude <= 90):
                    raise ValueError("Широта должна быть от -90 до 90.")
                if item.longitude is not None and not (-180 <= item.longitude <= 180):
                    raise ValueError("Долгота должна быть от -180 до 180.")
                if (item.latitude is None) != (item.longitude is None):
                    raise ValueError("Для географической карты укажите и широту, и долготу.")
                if (item.plan_x is None) != (item.plan_y is None):
                    raise ValueError("Для плана объекта укажите обе координаты X и Y.")
                if (item.schematic_x is None) != (item.schematic_y is None):
                    raise ValueError("Для технологической схемы укажите обе координаты X и Y.")
                if any(v is not None and not (0 <= v <= 100) for v in (item.plan_x, item.plan_y, item.schematic_x, item.schematic_y)):
                    raise ValueError("Координаты на плане и схеме должны быть в диапазоне от 0 до 100%.")
                photo = upload_file(request.files.get("photo"), images_only=True)
                manual = upload_file(request.files.get("manual"))
                if photo:
                    item.photo_filename = photo[0]
                if manual:
                    item.manual_filename = manual[0]
                db.session.commit()
                for old_name, new_name in ((old_photo, item.photo_filename), (old_manual, item.manual_filename)):
                    if old_name and old_name != new_name:
                        old_path = Path(app.config["UPLOAD_FOLDER"]) / old_name
                        if old_path.exists():
                            old_path.unlink()
                flash("Карточка оборудования обновлена.", "success")
                return redirect(url_for("equipment_detail", item_id=item.id))
            except IntegrityError:
                db.session.rollback()
                flash("Такой код уже используется на выбранном участке.", "danger")
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "danger")
        return render_template("equipment_edit.html", item=item, sections=sections)

    @app.route("/plans", methods=["GET", "POST"])
    @login_required
    def plans():
        sections = section_list_for_user()
        allowed_types = {"plan", "schematic"}
        if request.method == "POST":
            if not current_user.is_leader:
                abort(403)
            try:
                section_id = int(request.form.get("section_id", ""))
                plan_type = request.form.get("plan_type", "plan")
                if plan_type not in allowed_types or not can_manage_section(section_id):
                    abort(403)
                saved = upload_file(request.files.get("plan"), images_only=True)
                if not saved:
                    raise ValueError("Выберите изображение плана в PNG, JPG или WebP.")
                stored, _original = saved
                existing = db.session.scalar(select(SitePlan).where(
                    SitePlan.section_id == section_id, SitePlan.plan_type == plan_type))
                if existing:
                    old_path = Path(app.config["UPLOAD_FOLDER"]) / existing.stored_filename
                    if old_path.exists():
                        old_path.unlink()
                    existing.title = request.form.get("title", "План участка").strip() or "План участка"
                    existing.stored_filename = stored
                    existing.uploaded_by_id = current_user.id
                else:
                    db.session.add(SitePlan(section_id=section_id, plan_type=plan_type,
                                            title=request.form.get("title", "План участка").strip() or "План участка",
                                            stored_filename=stored, uploaded_by_id=current_user.id))
                db.session.commit()
                flash("Схема участка сохранена.", "success")
                return redirect(url_for("plans", section=section_id, type=plan_type))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "danger")
        selected_section = request.args.get("section", type=int)
        if not selected_section and sections:
            selected_section = sections[0].id
        if selected_section and selected_section not in allowed_section_ids():
            abort(403)
        selected_type = request.args.get("type", "plan")
        if selected_type not in allowed_types:
            selected_type = "plan"
        plan = db.session.scalar(select(SitePlan).where(
            SitePlan.section_id == selected_section, SitePlan.plan_type == selected_type)) if selected_section else None
        items = db.session.scalars(select(Equipment).where(Equipment.section_id == selected_section).order_by(Equipment.code)).all() if selected_section else []
        return render_template("plans.html", sections=sections, selected_section=selected_section,
                               selected_type=selected_type, plan=plan, equipment=items)

    @app.get("/employees")
    @login_required
    def employees():
        if not current_user.is_leader:
            abort(403)
        section_ids = allowed_section_ids()
        users = scoped_user_query(section_ids)
        return render_template("employees.html", users=users)

    @app.get("/users")
    @admin_required
    def users():
        rows = db.session.scalars(select(User).order_by(User.created_at.desc())).all()
        sections = db.session.scalars(select(Section).order_by(Section.name)).all()
        return render_template("users.html", users=rows, sections=sections)

    @app.route("/users/create", methods=["POST"])
    @admin_required
    def create_user():
        username = request.form.get("username", "").strip()
        full_name = request.form.get("full_name", "").strip()
        personnel_number = request.form.get("personnel_number", "").strip()
        role = request.form.get("role", "worker")
        section_ids = {int(x) for x in request.form.getlist("section_ids") if x.isdigit()}
        if role not in ROLE_LABELS or role == "admin":
            flash("Для нового сотрудника выберите роль, отличную от администратора.", "danger")
        elif not username or not full_name or not personnel_number:
            flash("Заполните логин, ФИО и табельный номер.", "danger")
        elif db.session.scalar(select(User).where(func.lower(User.username) == username.lower())):
            flash("Такой логин уже существует.", "danger")
        elif not section_ids:
            flash("Назначьте сотруднику хотя бы один участок.", "danger")
        else:
            sections = db.session.scalars(select(Section).where(Section.id.in_(section_ids))).all()
            user = User(username=username, full_name=full_name, role=role, must_change_password=True, sections=sections)
            user.set_password(personnel_number)
            db.session.add(user)
            db.session.commit()
            flash(f"Учётная запись {username} создана. Первоначальный пароль — табельный номер. Передайте его сотруднику лично.", "success")
        return redirect(url_for("users"))

    @app.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
    @admin_required
    def edit_user(user_id):
        user = db.session.get(User, user_id)
        if not user:
            abort(404)
        sections = db.session.scalars(select(Section).order_by(Section.name)).all()
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            full_name = request.form.get("full_name", "").strip()
            requested_role = request.form.get("role", user.role)
            section_ids = {int(x) for x in request.form.getlist("section_ids") if x.isdigit()}
            if not username or not full_name:
                flash("Укажите логин и ФИО сотрудника.", "danger")
            elif db.session.scalar(select(User).where(func.lower(User.username) == username.lower(), User.id != user.id)):
                flash("Такой логин уже занят.", "danger")
            elif user.role != "admin" and requested_role not in {"section_head", "planner", "foreman", "worker"}:
                flash("Недопустимая роль сотрудника.", "danger")
            elif user.role != "admin" and not section_ids:
                flash("Назначьте сотруднику хотя бы один участок.", "danger")
            else:
                user.username = username
                user.full_name = full_name
                if user.role != "admin":
                    user.role = requested_role
                    user.sections = db.session.scalars(select(Section).where(Section.id.in_(section_ids))).all()
                db.session.commit()
                flash("Учётная запись обновлена.", "success")
                return redirect(url_for("users"))
        return render_template("user_edit.html", user=user, sections=sections)

    @app.post("/users/<int:user_id>/toggle")
    @admin_required
    def toggle_user(user_id):
        user = db.session.get(User, user_id)
        if not user or user.id == current_user.id:
            abort(404)
        user.is_active = not user.is_active
        db.session.commit()
        flash("Статус учётной записи изменён.", "success")
        return redirect(url_for("users"))

    @app.post("/users/<int:user_id>/reset-password")
    @admin_required
    def reset_user_password(user_id):
        user = db.session.get(User, user_id)
        if not user:
            abort(404)
        new_password = request.form.get("new_password", "")
        if len(new_password) < 6:
            flash("Временный пароль должен содержать не менее 6 символов.", "danger")
        else:
            user.set_password(new_password)
            user.must_change_password = True
            user.failed_logins = 0
            user.locked_until = None
            db.session.commit()
            flash("Временный пароль установлен. При следующем входе сотрудник должен его изменить.", "success")
        return redirect(url_for("users"))

    @app.get("/uploads/<path:filename>")
    @login_required
    def private_upload(filename):
        # Every uploaded object is checked against the caller's section scope.
        doc = db.session.scalar(select(Document).where(Document.stored_filename == filename))
        equipment_item = db.session.scalar(select(Equipment).where(
            or_(Equipment.photo_filename == filename, Equipment.manual_filename == filename)))
        plan = db.session.scalar(select(SitePlan).where(SitePlan.stored_filename == filename))
        section_id = None
        if doc:
            section_id = doc.section_id
        elif equipment_item:
            section_id = equipment_item.section_id
        elif plan:
            section_id = plan.section_id
        else:
            abort(404)
        if section_id is not None and current_user.role != "admin" and section_id not in current_user.section_ids:
            abort(403)
        return send_from_directory(app.config["UPLOAD_FOLDER"], filename)

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("error.html", code=403, message="У вас нет доступа к этому разделу."), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", code=404, message="Запрошенная страница не найдена."), 404

    def remove_retired_module_schema():
        """Permanently remove tables and the user consent field for retired GPS/schedule/task modules."""
        inspector = inspect(db.engine)
        existing_tables = set(inspector.get_table_names())
        with db.engine.begin() as connection:
            cascade = " CASCADE" if db.engine.dialect.name == "postgresql" else ""
            for table_name in ("location_pings", "shift_schedules", "repair_tasks"):
                if table_name in existing_tables:
                    connection.execute(text(f'DROP TABLE IF EXISTS "{table_name}"{cascade}'))
            if "users" in existing_tables:
                user_columns = {column["name"] for column in inspector.get_columns("users")}
                if "location_consent" in user_columns and db.engine.dialect.name in {"postgresql", "sqlite"}:
                    connection.execute(text('ALTER TABLE users DROP COLUMN location_consent'))

    @app.cli.command("purge-retired-modules")
    def purge_retired_modules_command():
        """Permanently delete legacy GPS, repair task and shift schedule data after confirmation."""
        if not click.confirm("Удалить старые данные GPS, ремонтных заданий и графиков смен без возможности восстановления? Сначала сделайте резервную копию."):
            click.echo("Отменено. Старые данные сохранены.")
            return
        remove_retired_module_schema()
        click.echo("Старые таблицы GPS, ремонтных заданий и графиков смен удалены.")

    @app.cli.command("init-db")
    def init_db_command():
        """Create database tables and seed the three production sections/warehouses."""
        db.create_all()
        for name, code in SECTION_SEEDS:
            section = db.session.scalar(select(Section).where(Section.code == code))
            if not section:
                section = Section(name=name, code=code)
                db.session.add(section)
                db.session.flush()
            warehouse = db.session.scalar(select(Warehouse).where(Warehouse.section_id == section.id))
            if not warehouse:
                db.session.add(Warehouse(section_id=section.id, name=f"Склад — {section.name}"))
        db.session.commit()
        click.echo("База данных готова. Созданы три участка и отдельные склады.")

    @app.cli.command("create-admin")
    def create_admin_command():
        """Interactively create the first administrator."""
        existing = db.session.scalar(select(User).where(User.role == "admin"))
        if existing and not click.confirm("Администратор уже существует. Создать ещё одну учётную запись администратора?"):
            click.echo("Отменено.")
            return
        username = click.prompt("Логин администратора", default="admin")
        full_name = click.prompt("Имя администратора", default="Администратор")
        password = click.prompt("Пароль администратора", hide_input=True, confirmation_prompt=True)
        if len(password) < 12:
            raise click.ClickException("Пароль администратора должен содержать не менее 12 символов.")
        if db.session.scalar(select(User).where(func.lower(User.username) == username.lower())):
            raise click.ClickException("Такой логин уже существует.")
        user = User(username=username, full_name=full_name, role="admin", must_change_password=False, sections=[])
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        click.echo("Администратор создан.")

    with app.app_context():
        # Ensure the current schema exists. Legacy data tables are left untouched unless
        # an administrator explicitly runs the purge-retired-modules command.
        db.create_all()
        for name, code in SECTION_SEEDS:
            section = db.session.scalar(select(Section).where(Section.code == code))
            if not section:
                section = Section(name=name, code=code)
                db.session.add(section)
                db.session.flush()
            warehouse = db.session.scalar(select(Warehouse).where(Warehouse.section_id == section.id))
            if not warehouse:
                db.session.add(Warehouse(section_id=section.id, name=f"Склад — {section.name}"))
        db.session.commit()

    return app
