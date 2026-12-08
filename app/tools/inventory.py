from typing import Any, Optional
from sqlalchemy.orm import Session
from app.database.models import Vehicle


def search_inventory(
    db: Session,
    budget: Optional[float] = None,
    vehicle_type: Optional[str] = None,
    transmission: Optional[str] = None,
    fuel_type: Optional[str] = None,
    condition: Optional[str] = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Deterministic database query for in-stock dealership vehicles."""
    query = db.query(Vehicle).filter(Vehicle.in_stock.is_(True))

    if budget is not None and budget > 0:
        query = query.filter(Vehicle.price <= budget)
    if vehicle_type:
        query = query.filter(Vehicle.vehicle_type.ilike(vehicle_type.strip()))
    if transmission:
        query = query.filter(Vehicle.transmission.ilike(transmission.strip()))
    if fuel_type:
        query = query.filter(Vehicle.fuel_type.ilike(fuel_type.strip()))
    if condition:
        query = query.filter(Vehicle.condition.ilike(condition.strip()))

    vehicles = query.order_by(Vehicle.price.asc()).limit(limit).all()
    return [
        {
            "id": v.id,
            "make": v.make,
            "model": v.model,
            "variant": v.variant,
            "vehicle_type": v.vehicle_type,
            "transmission": v.transmission,
            "fuel_type": v.fuel_type,
            "condition": v.condition,
            "price": v.price,
            "year": v.year,
            "mileage_kmpl": v.mileage_kmpl,
            "in_stock": v.in_stock,
        }
        for v in vehicles
    ]
