from datetime import datetime
from sqlalchemy import Column, Integer, String, Float, DateTime
from .database import Base


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, index=True)
    password_hash = Column(String)
    role = Column(String, default="operator")  # admin / operator
    created_at = Column(DateTime, default=datetime.utcnow)


class Batch(Base):
    __tablename__ = "batches"
    id = Column(Integer, primary_key=True)
    batch_code = Column(String, unique=True, index=True)
    species = Column(String)
    weight_kg = Column(Float)
    location = Column(String, default="Room-1")
    arrived_at = Column(DateTime, default=datetime.utcnow)
    freshness_label = Column(String, nullable=True)
    freshness_confidence = Column(Float, nullable=True)


class Reading(Base):
    __tablename__ = "readings"
    id = Column(Integer, primary_key=True)
    room = Column(String, index=True)
    temperature = Column(Float)
    humidity = Column(Float)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


class Alert(Base):
    __tablename__ = "alerts"
    id = Column(Integer, primary_key=True)
    room = Column(String)
    level = Column(String)  # warning / critical
    message = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
