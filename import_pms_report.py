import re
import json
import os, sys
import pandas as pd
from sqlalchemy import create_engine, text
from rapidfuzz.distance import Levenshtein
from dateutil import parser as dateparser
from urllib.parse import quote_plus
print("RUNNING SCRIPT:", os.path.abspath(__file__))
print("PYTHON EXE:", sys.executable)

# ---------------------------
# CONFIG
# ---------------------------
DB_USER = os.environ.get("GUESTDB_USER")
DB_PASS = os.environ.get("GUESTDB_PASS")
DB_HOST = os.environ.get("GUESTDB_HOST", "localhost")
DB_PORT = os.environ.get("GUESTDB_PORT", "5432")
DB_NAME = os.environ.get("GUESTDB_NAME", "hoagland_guests")

if not DB_USER or not DB_PASS:
    raise ValueError("Missing GUESTDB_USER or GUESTDB_PASS environment variables.")

DB_URL = (
    f"postgresql+psycopg2://{DB_USER}:{quote_plus(DB_PASS)}@"
    f"{DB_HOST}:{DB_PORT}/{DB_NAME}"
)

OTA_PROXY_PATTERNS = [
    # Booking.com (any subdomain: messaging.booking.com, guest.booking.com, etc.)
    r"@([a-z0-9-]+\.)*booking\.com$",

    # Expedia proxy addresses
    r"@m\.expediapartnercentral\.com$",
    r"@expedia\.com$",

    # Other intermediaries
    r"@hotelbeds\.com$",
    r"@priceline\.com$",
    r"@hotwire\.com$",
]


engine = create_engine(DB_URL)

# ---------------------------
# NORMALIZATION HELPERS
# ---------------------------
def is_ota_proxy(email: str) -> bool:
    if not email:
        return False
    e = email.strip().lower()
    return any(re.search(pat, e) for pat in OTA_PROXY_PATTERNS)

def norm_email(email: str):
    if not email or pd.isna(email):
        return None
    e = str(email).strip().lower()
    if is_ota_proxy(e):
        return None
    return e or None

def norm_phone(phone: str):
    if not phone or pd.isna(phone):
        return None
    digits = re.sub(r"\D", "", str(phone))
    return digits or None

def norm_name(name: str):
    if not name or pd.isna(name):
        return None, None, None, None
    raw = str(name).strip()
    cleaned = re.sub(r"[^\w\s,']", " ", raw).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    lower_norm = cleaned.lower()

    # Parse "LAST, FIRST" if comma present
    first, last = None, None
    if "," in cleaned:
        parts = [p.strip() for p in cleaned.split(",") if p.strip()]
        if len(parts) >= 2:
            last, first = parts[0], parts[1]
    else:
        parts = cleaned.split(" ")
        if len(parts) >= 2:
            first, last = parts[0], parts[-1]
        elif len(parts) == 1:
            first = parts[0]

    return raw, lower_norm, first, last

def parse_date(val):
    if val is None or pd.isna(val):
        return None

    s = str(val).strip()

    # common non-date junk seen in PMS reports
    if s == "" or s.lower() in {
        "arrival_date", "depart_date",
        "report_criteria_layout", "report criteria layout"
    }:
        return None

    try:
        return dateparser.parse(s, fuzzy=True).date()
    except Exception:
        return None


def to_decimal(val):
    if val is None or pd.isna(val) or str(val).strip() == "":
        return None
    try:
        return float(val)
    except:
        return None

def clean_nans(obj):
    """Recursively convert pandas/float NaN to None so JSONB accepts it."""
    if isinstance(obj, dict):
        return {k: clean_nans(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [clean_nans(v) for v in obj]
    # pandas uses numpy.nan / NaT; pd.isna catches them all
    if pd.isna(obj):
        return None
    return obj

def to_int(val):
    if val is None or pd.isna(val):
        return None
    s = str(val).strip()
    if s == "":
        return None
    try:
        # handles "1", "1.0", etc.
        return int(float(s))
    except Exception:
        return None

def clean_text(v):
    if v is None or pd.isna(v):
        return None
    s = str(v).strip()
    if not s or s.lower() in ("nan", "none", "null"):
        return None
    return s


# ---------------------------
# MATCHING
# ---------------------------
def find_existing_guest(conn, email, phone, loyalty_number):
    # Priority 1: email
    if email:
        row = conn.execute(
            text("SELECT guest_id FROM guests WHERE LOWER(email)=:e LIMIT 1"),
            {"e": email.lower()}
        ).fetchone()
        if row:
            return row[0]

    # Priority 2: phone
    if phone:
        row = conn.execute(
            text("SELECT guest_id FROM guests WHERE phone=:p LIMIT 1"),
            {"p": phone}
        ).fetchone()
        if row:
            return row[0]

    # Priority 3: loyalty number
    if loyalty_number:
        row = conn.execute(
            text("SELECT guest_id FROM guests WHERE loyalty_number=:l LIMIT 1"),
            {"l": loyalty_number}
        ).fetchone()
        if row:
            return row[0]

    return None

def upsert_guest(conn, guest):
    existing_id = find_existing_guest(
        conn,
        guest["email"], guest["phone"], guest["loyalty_number"]
    )

    if existing_id:
        # Only fill blanks; don't overwrite with empties
        conn.execute(text("""
            UPDATE guests SET
              full_name_raw = COALESCE(full_name_raw, :full_name_raw),
              full_name_norm = COALESCE(full_name_norm, :full_name_norm),
              first_name = COALESCE(first_name, :first_name),
              last_name = COALESCE(last_name, :last_name),
              email = COALESCE(email, :email),
              phone = COALESCE(phone, :phone),
              addr1 = COALESCE(addr1, :addr1),
              addr2 = COALESCE(addr2, :addr2),
              city = COALESCE(city, :city),
              state = COALESCE(state, :state),
              postal_code = COALESCE(postal_code, :postal_code),
              country = COALESCE(country, :country),
              business_name = COALESCE(business_name, :business_name),
              loyalty_number = COALESCE(loyalty_number, :loyalty_number),
              loyalty_program = COALESCE(loyalty_program, :loyalty_program),
              loyalty_level_code = COALESCE(loyalty_level_code, :loyalty_level_code),
              loyalty_level_name = COALESCE(loyalty_level_name, :loyalty_level_name),
              updated_at = NOW(),
              is_blacklisted = (is_blacklisted OR :is_blacklisted)

            WHERE guest_id = :guest_id
        """), {**guest, "guest_id": existing_id})
        return existing_id

    # Insert new guest
    row = conn.execute(text("""
        INSERT INTO guests (
          full_name_raw, full_name_norm, first_name, last_name,
          email, phone, addr1, addr2, city, state, postal_code, country,
          business_name, loyalty_number, loyalty_program,
          loyalty_level_code, loyalty_level_name, is_blacklisted
        )
        VALUES (
          :full_name_raw, :full_name_norm, :first_name, :last_name,
          :email, :phone, :addr1, :addr2, :city, :state, :postal_code, :country,
          :business_name, :loyalty_number, :loyalty_program,
          :loyalty_level_code, :loyalty_level_name, :is_blacklisted
        )
        RETURNING guest_id
    """), guest).fetchone()

    return row[0]

def upsert_property(conn, prop):
    row = conn.execute(text("""
        SELECT property_id FROM properties WHERE pms_hotel_id=:hid
    """), {"hid": prop["pms_hotel_id"]}).fetchone()
    if row:
        return row[0]

    row = conn.execute(text("""
        INSERT INTO properties(pms_hotel_id, chain_name, chain_id, hotel_long_name)
        VALUES(:pms_hotel_id, :chain_name, :chain_id, :hotel_long_name)
        RETURNING property_id
    """), prop).fetchone()
    return row[0]

def insert_stay(conn, stay):
    conn.execute(text("""
        INSERT INTO stays(
            guest_id, property_id, arrival_date, depart_date,
            status, rooms_qty, booking_channel, avg_rate, total_rate,
            crs_confirm_no, pms_confirm_code, purpose_of_stay,
            reservation_no
        )
        VALUES(
            :guest_id, :property_id, :arrival_date, :depart_date,
            :status, :rooms_qty, :booking_channel, :avg_rate, :total_rate,
            :crs_confirm_no, :pms_confirm_code, :purpose_of_stay,
            :reservation_no
        )
        ON CONFLICT DO NOTHING
    """), stay)


def refresh_stay_counts(conn):
    conn.execute(text("""
        UPDATE guests g SET stay_count = sub.cnt
        FROM (
          SELECT guest_id, COUNT(*) cnt
          FROM stays
          GROUP BY guest_id
        ) sub
        WHERE g.guest_id = sub.guest_id
    """))

# ---------------------------
# MAIN IMPORT
# ---------------------------
def import_csv(csv_path):
    df = pd.read_csv(csv_path, dtype=str, low_memory=False)

    # Remove PMS "criteria/header" rows that aren't real reservations
    bad_markers = {"report_criteria_layout", "arrival_date", "depart_date", ""}
    df = df[~df["Arrival_Date"].str.strip().str.lower().isin(bad_markers)]
    df = df[~df["Depart_Date"].str.strip().str.lower().isin(bad_markers)]

    with engine.begin() as conn:
        for _, r in df.iterrows():
            row_dict = clean_nans(r.to_dict())

            conn.execute(text("""
                INSERT INTO pms_raw_arrivals_departures(raw_json)
                VALUES (CAST(:raw_json AS jsonb))
            """), {"raw_json": json.dumps(row_dict, default=str, allow_nan=False)})

            # 2) property
            prop = {
                "pms_hotel_id": str(r.get("Hotel_ID", "")).strip(),
                "chain_name": str(r.get("Chain_NM", "")).strip() or None,
                "chain_id": str(r.get("Chain_ID", "")).strip() or None,
                "hotel_long_name": str(r.get("Hotel_Long_Nm", "")).strip() or None
            }
            property_id = upsert_property(conn, prop)

            # 3) guest
            email = norm_email(r.get("Cust_Email")) or norm_email(r.get("Email"))
            phone = norm_phone(r.get("Cust_Phone")) or norm_phone(r.get("Phone"))
            full_raw, full_norm, first, last = norm_name(r.get("Guest_Nm"))

            raw_email = clean_text(r.get("Cust_Email")) or clean_text(r.get("Email"))
            is_intermediary = bool(raw_email) and is_ota_proxy(raw_email)

            guest = {
                "full_name_raw": full_raw,
                "full_name_norm": full_norm,
                "first_name": first,
                "last_name": last,
                "email": email,
                "phone": phone,
                "addr1": str(r.get("Cust_Address1","")).strip() or None,
                "addr2": " ".join([
                    str(r.get("Cust_Address2","")).strip(),
                    str(r.get("Cust_Address3","")).strip()
                ]).strip() or None,
                "is_blacklisted": is_intermediary,
                "city": str(r.get("Cust_City","")).strip() or None,
                "state": str(r.get("Cust_State","")).strip() or None,
                "postal_code": str(r.get("Cust_zip","")).strip() or None,
                "country": str(r.get("Cust_Country","")).strip() or None,
                "business_name": (
                    str(r.get("Cust_Business","")).strip()
                    or str(r.get("DBA_Name","")).strip()
                    or None
                ),
                "loyalty_number": str(r.get("Loyalty_Number","")).strip() or None,
                "loyalty_program": str(r.get("Loyalty_Program","")).strip() or None,
                "loyalty_level_code": str(r.get("Loyalty_Level_Code","")).strip() or None,
                "loyalty_level_name": str(r.get("Loyalty_Level_Name","")).strip() or None,
            }
            guest_id = upsert_guest(conn, guest)

            arrival = parse_date(r.get("Arrival_Date"))
            depart = parse_date(r.get("Depart_Date"))

            # Skip summary/footer/criteria rows (not real reservations)
            if arrival is None or depart is None:
                continue

            # 4) stay
            avg_rate = to_decimal(r.get("Avg_Rate_Onshore")) or to_decimal(r.get("Avg_Rate_Offshore"))
            total_rate = to_decimal(r.get("Rez_Rate_Total_Onshore")) or to_decimal(r.get("Rez_Rate_Total_Offshore"))

            pms_confirm_code = clean_text(r.get("PMS_Confirmation_Code"))
            crs_confirm_no = clean_text(r.get("CRS_Confirm_No"))
            reservation_no = pms_confirm_code or crs_confirm_no

            stay = {
                "guest_id": guest_id,
                "property_id": property_id,
                "arrival_date": arrival,
                "depart_date": depart,
                "status": str(r.get("Status", "")).strip() or None,
                "rooms_qty": to_int(r.get("Rooms_Qty")),
                "booking_channel": str(r.get("Channel_Cd", "")).strip() or None,
                "avg_rate": avg_rate,
                "total_rate": total_rate,
                "crs_confirm_no": crs_confirm_no,
                "pms_confirm_code": pms_confirm_code,
                "purpose_of_stay": str(r.get("Purpose_Of_Stay", "")).strip() or None,
                "reservation_no": reservation_no,
            }
            insert_stay(conn, stay)

        refresh_stay_counts(conn)

if __name__ == "__main__":
    import sys
    import_csv(sys.argv[1])
    from reconcile_surveys import reconcile_surveys_to_stays
    rec = reconcile_surveys_to_stays(engine)
    print(f"Reconciliation complete. candidates={rec['candidates']}, upserted={rec['inserted_or_updated']}")
    print("Import complete.")
