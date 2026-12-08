from typing import Any, Optional
from sqlalchemy.orm import Session
from app.database.models import TestDriveSlot


def check_test_drive_slots(
    db: Session,
    dealership_id: int = 101,
    date: Optional[str] = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Query available test drive slots from the dealership database."""
    query = db.query(TestDriveSlot).filter(
        TestDriveSlot.dealership_id == dealership_id,
        TestDriveSlot.is_booked.is_(False),
        TestDriveSlot.booking_status == "available",
    )
    if date:
        query = query.filter(TestDriveSlot.date == date)

    slots = query.order_by(TestDriveSlot.date.asc(), TestDriveSlot.id.asc()).limit(limit).all()
    return [
        {
            "id": s.id,
            "dealership_id": s.dealership_id,
            "date": s.date,
            "time_slot": s.time_slot,
            "booking_status": s.booking_status,
        }
        for s in slots
    ]


def request_test_drive_booking(
    db: Session,
    slot_id: int,
    customer_id: str,
    vehicle_id: Optional[int] = None,
) -> dict[str, Any]:
    """Create a pending test-drive booking that requires human advisor approval before confirmation."""
    slot = db.query(TestDriveSlot).filter(TestDriveSlot.id == slot_id).first()
    if not slot:
        raise ValueError(f"Test drive slot {slot_id} not found")
    if slot.booking_status != "available" or slot.is_booked:
        raise ValueError(f"Test drive slot {slot_id} is no longer available")

    slot.booking_status = "pending_approval"
    slot.customer_id = customer_id
    slot.vehicle_id = vehicle_id
    db.commit()
    db.refresh(slot)

    return {
        "slot_id": slot.id,
        "date": slot.date,
        "time_slot": slot.time_slot,
        "booking_status": slot.booking_status,
        "customer_id": slot.customer_id,
        "vehicle_id": slot.vehicle_id,
    }


def approve_test_drive_booking(db: Session, slot_id: int) -> dict[str, Any]:
    """Human advisor approves a pending test-drive booking."""
    slot = db.query(TestDriveSlot).filter(TestDriveSlot.id == slot_id).first()
    if not slot:
        raise ValueError(f"Test drive slot {slot_id} not found")
    slot.booking_status = "confirmed"
    slot.is_booked = True
    db.commit()
    db.refresh(slot)
    return {
        "slot_id": slot.id,
        "date": slot.date,
        "time_slot": slot.time_slot,
        "booking_status": slot.booking_status,
        "customer_id": slot.customer_id,
        "vehicle_id": slot.vehicle_id,
    }
