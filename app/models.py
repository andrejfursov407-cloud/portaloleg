from __future__ import annotations
from datetime import datetime, timezone
from decimal import Decimal
from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import UniqueConstraint, CheckConstraint
from werkzeug.security import generate_password_hash, check_password_hash


db = SQLAlchemy()

user_sections = db.Table(
    "user_sections",
    db.Column("user_id", db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    db.Column("section_id", db.Integer, db.ForeignKey("sections.id", ondelete="CASCADE"), primary_key=True),
)


class Section(db.Model):
    __tablename__ = "sections"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(140), nullable=False, unique=True)
    code = db.Column(db.String(30), nullable=False, unique=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False, unique=True, index=True)
    full_name = db.Column(db.String(160), nullable=False)
    role = db.Column(db.String(30), nullable=False, default="worker")
    password_hash = db.Column(db.String(255), nullable=False)
    must_change_password = db.Column(db.Boolean, nullable=False, default=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    failed_logins = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime, nullable=True)
    last_login_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    sections = db.relationship("Section", secondary=user_sections, lazy="selectin", backref="users")

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password, method="scrypt")

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_leader(self) -> bool:
        return self.role in {"section_head", "planner", "foreman", "admin"}

    @property
    def section_ids(self) -> set[int]:
        return {s.id for s in self.sections}


class Document(db.Model):
    __tablename__ = "documents"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(220), nullable=False)
    description = db.Column(db.Text, nullable=True)
    category = db.Column(db.String(80), nullable=False, default="Инструкция")
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id", ondelete="SET NULL"), nullable=True)
    original_filename = db.Column(db.String(255), nullable=False)
    stored_filename = db.Column(db.String(255), nullable=False, unique=True)
    uploaded_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    section = db.relationship("Section")
    uploaded_by = db.relationship("User")


class SitePlan(db.Model):
    __tablename__ = "site_plans"
    id = db.Column(db.Integer, primary_key=True)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id", ondelete="CASCADE"), nullable=False)
    # Each section can have a physical layout and a separate process schematic.
    plan_type = db.Column(db.String(20), nullable=False, default="plan")
    title = db.Column(db.String(180), nullable=False)
    stored_filename = db.Column(db.String(255), nullable=False)
    uploaded_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    section = db.relationship("Section")
    uploaded_by = db.relationship("User")
    __table_args__ = (UniqueConstraint("section_id", "plan_type", name="uq_site_plan_section_type"),)


class Equipment(db.Model):
    __tablename__ = "equipment"
    id = db.Column(db.Integer, primary_key=True)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(220), nullable=False)
    code = db.Column(db.String(80), nullable=False)
    category = db.Column(db.String(100), nullable=False, default="Оборудование")
    location_text = db.Column(db.String(255), nullable=False)
    details = db.Column(db.Text, nullable=True)
    technical_data = db.Column(db.Text, nullable=True)
    valve_info = db.Column(db.Text, nullable=True)
    repair_materials = db.Column(db.Text, nullable=True)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    plan_x = db.Column(db.Float, nullable=True)
    plan_y = db.Column(db.Float, nullable=True)
    schematic_x = db.Column(db.Float, nullable=True)
    schematic_y = db.Column(db.Float, nullable=True)
    photo_filename = db.Column(db.String(255), nullable=True)
    manual_filename = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(40), nullable=False, default="В работе")
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    section = db.relationship("Section")
    created_by = db.relationship("User")
    __table_args__ = (UniqueConstraint("section_id", "code", name="uq_equipment_section_code"),)


class Material(db.Model):
    __tablename__ = "materials"
    id = db.Column(db.Integer, primary_key=True)
    sku = db.Column(db.String(80), nullable=False, unique=True)
    name = db.Column(db.String(220), nullable=False)
    category = db.Column(db.String(100), nullable=True)
    unit = db.Column(db.String(30), nullable=False, default="шт.")
    min_stock = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class Warehouse(db.Model):
    __tablename__ = "warehouses"
    id = db.Column(db.Integer, primary_key=True)
    section_id = db.Column(db.Integer, db.ForeignKey("sections.id", ondelete="CASCADE"), nullable=False, unique=True)
    name = db.Column(db.String(160), nullable=False)
    section = db.relationship("Section")


class StockMovement(db.Model):
    __tablename__ = "stock_movements"
    id = db.Column(db.Integer, primary_key=True)
    material_id = db.Column(db.Integer, db.ForeignKey("materials.id", ondelete="RESTRICT"), nullable=False, index=True)
    warehouse_id = db.Column(db.Integer, db.ForeignKey("warehouses.id", ondelete="RESTRICT"), nullable=False, index=True)
    movement_type = db.Column(db.String(30), nullable=False)
    quantity = db.Column(db.Numeric(14, 3), nullable=False)
    direction = db.Column(db.Integer, nullable=False)
    target_warehouse_id = db.Column(db.Integer, db.ForeignKey("warehouses.id"), nullable=True)
    recipient = db.Column(db.String(160), nullable=True)
    notes = db.Column(db.String(500), nullable=True)
    transfer_ref = db.Column(db.String(64), nullable=True)
    performed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True)
    material = db.relationship("Material")
    warehouse = db.relationship("Warehouse", foreign_keys=[warehouse_id])
    target_warehouse = db.relationship("Warehouse", foreign_keys=[target_warehouse_id])
    performed_by = db.relationship("User")
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_stock_qty_positive"), CheckConstraint("direction IN (-1, 1)", name="ck_stock_direction"))
