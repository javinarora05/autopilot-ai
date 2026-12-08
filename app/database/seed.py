from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from app.database.models import Vehicle, TestDriveSlot

SAMPLE_VEHICLES = [
    {"make": "Tata", "model": "Nexon", "variant": "Creative+ AMT", "vehicle_type": "SUV", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 985000, "year": 2026, "mileage_kmpl": 17.4, "in_stock": True},
    {"make": "Maruti Suzuki", "model": "Brezza", "variant": "VXi AT", "vehicle_type": "SUV", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 995000, "year": 2026, "mileage_kmpl": 19.8, "in_stock": True},
    {"make": "Hyundai", "model": "Venue", "variant": "S(O) DCT", "vehicle_type": "SUV", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 1090000, "year": 2026, "mileage_kmpl": 18.1, "in_stock": True},
    {"make": "Mahindra", "model": "XUV 3XO", "variant": "MX3 Pro AT", "vehicle_type": "SUV", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 975000, "year": 2026, "mileage_kmpl": 18.2, "in_stock": True},
    {"make": "Tata", "model": "Punch", "variant": "Accomplished AMT", "vehicle_type": "SUV", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 845000, "year": 2026, "mileage_kmpl": 18.8, "in_stock": True},
    {"make": "Kia", "model": "Sonet", "variant": "HTK+ iMT", "vehicle_type": "SUV", "transmission": "manual", "fuel_type": "petrol", "condition": "new", "price": 960000, "year": 2026, "mileage_kmpl": 18.4, "in_stock": True},
    {"make": "Hyundai", "model": "Creta", "variant": "SX IVT", "vehicle_type": "SUV", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 1590000, "year": 2026, "mileage_kmpl": 17.7, "in_stock": True},
    {"make": "Mahindra", "model": "Scorpio-N", "variant": "Z6 AT", "vehicle_type": "SUV", "transmission": "automatic", "fuel_type": "diesel", "condition": "new", "price": 1840000, "year": 2026, "mileage_kmpl": 15.4, "in_stock": True},
    {"make": "Tata", "model": "Nexon EV", "variant": "Fearless MR", "vehicle_type": "SUV", "transmission": "automatic", "fuel_type": "ev", "condition": "new", "price": 1449000, "year": 2026, "mileage_kmpl": None, "in_stock": True},
    {"make": "Maruti Suzuki", "model": "Fronx", "variant": "Delta+ AGS", "vehicle_type": "SUV", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 890000, "year": 2026, "mileage_kmpl": 20.0, "in_stock": True},
    {"make": "Hyundai", "model": "Creta", "variant": "SX(O) AT", "vehicle_type": "SUV", "transmission": "automatic", "fuel_type": "diesel", "condition": "pre-owned", "price": 960000, "year": 2023, "mileage_kmpl": 18.5, "in_stock": True},
    {"make": "Kia", "model": "Seltos", "variant": "HTX IVT", "vehicle_type": "SUV", "transmission": "automatic", "fuel_type": "petrol", "condition": "pre-owned", "price": 990000, "year": 2023, "mileage_kmpl": 17.0, "in_stock": True},
    {"make": "Maruti Suzuki", "model": "Swift", "variant": "VXi AMT", "vehicle_type": "Hatchback", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 765000, "year": 2026, "mileage_kmpl": 25.7, "in_stock": True},
    {"make": "Hyundai", "model": "i20", "variant": "Sportz IVT", "vehicle_type": "Hatchback", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 935000, "year": 2026, "mileage_kmpl": 20.2, "in_stock": True},
    {"make": "Tata", "model": "Altroz", "variant": "XZ+ DCA", "vehicle_type": "Hatchback", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 910000, "year": 2026, "mileage_kmpl": 19.3, "in_stock": True},
    {"make": "Maruti Suzuki", "model": "Baleno", "variant": "Zeta CNG", "vehicle_type": "Hatchback", "transmission": "manual", "fuel_type": "cng", "condition": "new", "price": 845000, "year": 2026, "mileage_kmpl": 30.6, "in_stock": True},
    {"make": "Tata", "model": "Tiago EV", "variant": "XT LR", "vehicle_type": "Hatchback", "transmission": "automatic", "fuel_type": "ev", "condition": "new", "price": 899000, "year": 2026, "mileage_kmpl": None, "in_stock": True},
    {"make": "Maruti Suzuki", "model": "Dzire", "variant": "ZXi+ AMT", "vehicle_type": "Sedan", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 965000, "year": 2026, "mileage_kmpl": 25.7, "in_stock": True},
    {"make": "Honda", "model": "Amaze", "variant": "VX CVT", "vehicle_type": "Sedan", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 945000, "year": 2026, "mileage_kmpl": 19.4, "in_stock": True},
    {"make": "Honda", "model": "City", "variant": "V CVT", "vehicle_type": "Sedan", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 1390000, "year": 2026, "mileage_kmpl": 18.4, "in_stock": True},
    {"make": "Hyundai", "model": "Verna", "variant": "SX IVT", "vehicle_type": "Sedan", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 1440000, "year": 2026, "mileage_kmpl": 19.6, "in_stock": True},
    {"make": "Volkswagen", "model": "Virtus", "variant": "Highline AT", "vehicle_type": "Sedan", "transmission": "automatic", "fuel_type": "petrol", "condition": "pre-owned", "price": 980000, "year": 2023, "mileage_kmpl": 18.1, "in_stock": True},
    {"make": "Maruti Suzuki", "model": "Ertiga", "variant": "ZXi AT", "vehicle_type": "MPV", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 1280000, "year": 2026, "mileage_kmpl": 20.3, "in_stock": True},
    {"make": "Kia", "model": "Carens", "variant": "Prestige Plus iMT", "vehicle_type": "MPV", "transmission": "manual", "fuel_type": "diesel", "condition": "new", "price": 1350000, "year": 2026, "mileage_kmpl": 21.3, "in_stock": True},
    {"make": "Toyota", "model": "Innova Hycross", "variant": "VX Hybrid", "vehicle_type": "MPV", "transmission": "automatic", "fuel_type": "petrol", "condition": "new", "price": 2650000, "year": 2026, "mileage_kmpl": 23.2, "in_stock": False},
]


def seed_database(db: Session) -> None:
    if db.query(Vehicle).count() == 0:
        for item in SAMPLE_VEHICLES:
            db.add(Vehicle(**item))
        db.commit()

    if db.query(TestDriveSlot).count() == 0:
        today = datetime.now(timezone.utc).date()
        slots = ["10:30 AM", "12:00 PM", "02:30 PM", "04:00 PM", "05:30 PM"]
        for day_offset in range(0, 7):
            slot_date = (today + timedelta(days=day_offset)).isoformat()
            for slot in slots:
                db.add(
                    TestDriveSlot(
                        dealership_id=101,
                        date=slot_date,
                        time_slot=slot,
                        is_booked=False,
                    )
                )
        db.commit()
