import io

from sqlalchemy import select

from app.models import db, Section, User, Equipment, Document
from test_access import app, create_user, login  # noqa: F401


def test_other_section_is_hidden(app):
    create_user(app, username="uom")
    create_user(app, username="boss", role="section_head" , section_code="UOM")
    create_user(app, username="cool", section_code="COOLING")
    folder = app.config["UPLOAD_FOLDER"]
    with app.app_context():
        section = db.session.scalar(select(Section).where(Section.code == "COOLING"))
        author = db.session.scalar(select(User).where(User.username == "cool"))
        item = Equipment(section_id=section.id, title="Секретный насос", code="C-1", location_text="x",
                         manual_filename="test-isolation-manual.pdf", created_by_id=author.id)
        doc = Document(title="Секретная инструкция", category="x", section_id=section.id,
                       original_filename="a.pdf", stored_filename="test-isolation-doc.pdf", uploaded_by_id=author.id)
        db.session.add_all([item, doc])
        db.session.commit()
        item_id, doc_id, section_id = item.id, doc.id, section.id
    for name in ("uom", "boss"):
        client = app.test_client()
        login(client, name)
        for page in ("/", "/equipment", "/documents", "/plans"):
            body = client.get(page).get_data(as_text=True)
            assert "Секретн" not in body, (name, page)
        for url in (f"/equipment/{item_id}", f"/equipment/{item_id}/edit", f"/documents/{doc_id}/download",
                    "/uploads/test-isolation-manual.pdf", "/uploads/test-isolation-doc.pdf",
                    f"/plans?section={section_id}"):
            assert client.get(url).status_code == 403, (name, url)
    response = client.post("/documents", data={"title": "Всем", "section_id": "",
                                               "file": (io.BytesIO(b"x"), "a.pdf")})
    assert response.status_code == 403
