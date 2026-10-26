
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import relationship

from src.core.database import Base
from src.core.timezones import utc_now


class Clinic(Base):
    __tablename__ = "clinics"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    address = Column(String(500), nullable=True)
    phone = Column(String(50), nullable=True)
    email = Column(String(255), nullable=True)
    nif = Column(String(30), nullable=True)
    billing_store_external_id = Column(String(100), nullable=True)
    logo_data_uri = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now)

    users = relationship("User", back_populates="clinic")
    owners = relationship("Owner", back_populates="clinic")
    pets = relationship("Pet", back_populates="clinic")
    appointments = relationship("Appointment", back_populates="clinic")
    treatments = relationship("Treatment", back_populates="clinic")
    invoices = relationship("Invoice", back_populates="clinic")
    invoice_lines = relationship("InvoiceLine", back_populates="clinic")
    service_types = relationship("ServiceType", back_populates="clinic")
    waiting_room_entries = relationship("WaitingRoomEntry", back_populates="clinic")
    exam_systems = relationship("ClinicalExamSystem", back_populates="clinic")
    exam_findings = relationship("ClinicalExamFinding", back_populates="clinic")
    exam_observations = relationship("ClinicalExamObservation", back_populates="clinic")
