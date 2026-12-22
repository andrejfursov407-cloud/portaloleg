from pathlib import Path

import pytest
from sqlalchemy import select

from app import create_app
from app.models import db, Section, User


@pytest.fixture()
def app(tmp_path: Path):
    database = tmp_path / "test.sqlite3"
    application = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
        "SECRET_KEY": "test-secret-not-for-production",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database}",
        "SESSION_COOKIE_SECURE": False,
    })
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


def create_user(app, *, username="worker", role="worker", section_code="UOM",
                password="12345678", must_change=False):
    with app.app_context():
        section = db.session.scalar(select(Section).where(Section.code == section_code))
        user = User(username=username, full_name="Тестовый сотрудник", role=role,
                    sections=[section], must_change_password=must_change)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        assert user.password_hash != password


def login(client, username, password="12345678"):
    return client.post("/login", data={"username": username, "password": password})


def test_public_registration_is_not_available(app):
    client = app.test_client()
    assert client.get("/register").status_code == 404
    assert client.get("/").status_code == 302


def test_first_login_requires_password_change(app):
    create_user(app, must_change=True)
    response = login(app.test_client(), "worker")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/change-password")


def test_employee_cannot_open_admin_user_management(app):
    create_user(app, role="worker", must_change=False)
    client = app.test_client()
    login(client, "worker")
    assert client.get("/users").status_code == 403


def test_leader_is_scoped_to_assigned_sections(app):
    create_user(app, username="leader", role="section_head", section_code="UOM", must_change=False)
    client = app.test_client()
    login(client, "leader")
    response = client.get("/plans")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Участок УОМ" in html
    assert "Линия охлаждения стана" not in html
    assert "Вентиляция и сантехника" not in html


def test_removed_modules_are_not_available(app):
    client = app.test_client()
    assert client.get("/schedule").status_code == 404
    assert client.get("/tasks").status_code == 404
    assert client.get("/people").status_code == 404
    assert client.post("/api/location").status_code == 404
    assert client.get("/api/locations").status_code == 404


def test_leader_can_open_employee_directory_without_location_tracking(app):
    create_user(app, username="leader", role="section_head", section_code="UOM", must_change=False)
    client = app.test_client()
    login(client, "leader")
    response = client.get("/employees")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Сотрудники участка" in html
    assert "GPS" not in html
