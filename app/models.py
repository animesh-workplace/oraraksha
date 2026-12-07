from datetime import datetime

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class User(db.Model):
    __tablename__ = "user"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(200))
    email = db.Column(db.String(200), nullable=False)
    verified = db.Column(db.Boolean, default=False)
    verification_code = db.Column(db.String(16))
    verification_expiry = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    projects = db.relationship("Project", backref="user", cascade="all, delete-orphan")


class Admin(db.Model):
    """Legacy, unused."""
    __tablename__ = "admin"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(200))
    email = db.Column(db.String(200), nullable=False)
    verified = db.Column(db.Boolean, default=False)
    verification_code = db.Column(db.String(16))
    verification_expiry = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Project(db.Model):
    __tablename__ = "project"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200))
    analysis_mode = db.Column(db.String(50))  # somatic_paired|somatic_tumoronly|germline
    total_samples = db.Column(db.Integer, nullable=False)
    bed_file = db.Column(db.String(400))
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(50), default="created")
    stage = db.Column(db.String(50))
    directory = db.Column(db.String(600))
    error_message = db.Column(db.Text)
    samples = db.relationship("Sample", backref="project", cascade="all, delete-orphan")


class Sample(db.Model):
    __tablename__ = "sample"
    id = db.Column(db.Integer, primary_key=True)
    sample_name = db.Column(db.String(200))
    files = db.Column(db.Text)
    is_tumor = db.Column(db.Boolean)
    paired_with = db.Column(db.String(200))
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
