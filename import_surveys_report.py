import sys, os, json, re
import pandas as pd
from sqlalchemy import create_engine, text
from urllib.parse import quote_plus
from dateutil import parser as dateparser

# -------------------------
# DB connection via env vars
# -------------------------
DB_USER = os.environ.get("GUESTDB_USER")
DB_PASS = os.environ.get("GUESTDB_PASS")
DB_HOST = os.environ.get("GUESTDB_HOST", "localhost")
DB_PORT = os.environ.get("GUESTDB_PORT", "5432")
DB_NAME = os.environ.get("GUESTDB_NAME", "hoagland_guests")

if not DB_USER or not DB_PASS:
    raise ValueError("Missing GUESTDB_USER or GUESTDB_PASS env vars")

DB_URL = f"postgresql+psycopg2://{DB_USER}:{quote_plus(DB_PASS)}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
engine = create_engine(DB_URL)

# -------------------------
# Helpers
# -------------------------
def clean_text(v):
    if v is None or pd.isna(v):
        return None
    s = str(v).strip()
    if not s or s.lower() in ("nan", "none", "null"):
        return None
    return s

def normalize_reservation_no(v):
    v = clean_text(v)
    if not v:
        return None
    # normalize common formatting differences
    return v.strip().upper().replace("-", "").replace(" ", "")

def parse_date(v):
    v = clean_text(v)
    if not v:
        return None
    try:
        return dateparser.parse(v).date()
    except Exception:
        return None

def to_int(v):
    v = clean_text(v)
    if not v:
        return None
    try:
        return int(float(v))
    except Exception:
        return None

def to_float(v):
    v = clean_text(v)
    if not v:
        return None
    try:
        return float(v)
    except Exception:
        return None

def to_bool(v):
    v = clean_text(v)
    if v is None:
        return None
    vlow = v.lower()
    if vlow in ("yes", "y", "true", "1"):
        return True
    if vlow in ("no", "n", "false", "0"):
        return False
    return None

def norm_header(h):
    """Normalize headers for consistent lookup."""
    if h is None:
        return None
    h = str(h).strip()
    h = re.sub(r"\s+", " ", h)   # collapse whitespace
    h = h.replace("\ufeff", "") # remove BOM
    return h

def col_letters_to_index(letter):
    """Convert Excel-style column letters (A, BY, CM) to 0-based index."""
    letter = letter.upper()
    num = 0
    for c in letter:
        num = num * 26 + (ord(c) - ord('A') + 1)
    return num - 1

PROBLEM_RANGE_START = "BY"
PROBLEM_RANGE_END   = "CM"

def get_problem_columns(df):
    start_idx = col_letters_to_index(PROBLEM_RANGE_START)
    end_idx   = col_letters_to_index(PROBLEM_RANGE_END)
    return list(df.columns[start_idx:end_idx+1])

# -------------------------
# Exact Medallia headers you provided
# -------------------------
COL = {
    "survey_id": "Survey ID",
    "response_date": "Response Date",
    "property_name": "Property Name",
    "site_id": "Site ID",
    "guest_name": "Guest Name",
    "all_comments": "All survey comments concatenated",

    "email": "Email",
    "phone": "Phone",
    "address": "Address",
    "city": "City",
    "state": "State/Province",
    "zip": "Zip/Postal code",

    "checkin_date": "Checkin Date",
    "checkout_date": "Checkout Date",

    "rewards_member": "Rewards Member",
    "rewards_number": "Rewards Number",
    "rewards_level": "Rewards Level",

    "reservation_no": "Reservation Number",
    "reservation_date": "Reservation Date",

    "num_guests": "Number of Guest",
    "stay_nights": "Stay NIghts",     # Medallia header has this capitalization
    "trip_type": "Trip Type",
    "leisure_reason": "Best describes why you are traveling? (Leisure)",

    "nps": "NPS",
    "overall_satisfaction": "Overall Satisfaction",
    "checkin_score": "Check-in",
    "checkout_score": "Check-out",
    "breakfast_score": "Breakfast",
    "service_score": "Service",
    "property_appearance_score": "Property Appearance",
    "guestroom_score": "Guestroom",
    "cleanliness_score": "Cleanliness",
    "internet_score": "Internet",
    "valued_rewards_score": "How Valued Felt as Rewards Member",

    "problem_experienced": "Problem Experienced",

    "actual_rate_plan": "Actual Rate Plan",
    "mgmt_response_received_date": "Management Response Received Date",
    "total_problems_resolved": "Total Number of Problems Resolved",
    "total_problems_reported": "Total Number of Problems Reported",
}

def import_surveys(csv_path):
    df = pd.read_csv(csv_path, low_memory=False)

    # Normalize headers once
    df.columns = [norm_header(c) for c in df.columns]

    # Grab BY–CM columns as they exist (duplicates will be auto-renamed by pandas)
    problem_cols = get_problem_columns(df)

    inserted = 0
    unmatched = 0

    with engine.begin() as conn:
        for _, r in df.iterrows():
            r_dict = r.to_dict()

            # Core fields
            survey_id = clean_text(r.get(COL["survey_id"]))
            if not survey_id:
                # Without a stable external id, we can’t de-dupe reliably on reruns.
                continue

            response_date = parse_date(r.get(COL["response_date"]))
            property_name = clean_text(r.get(COL["property_name"]))
            site_id = clean_text(r.get(COL["site_id"]))
            guest_name = clean_text(r.get(COL["guest_name"]))
            all_comments = clean_text(r.get(COL["all_comments"]))

            email = clean_text(r.get(COL["email"]))
            phone = clean_text(r.get(COL["phone"]))
            address = clean_text(r.get(COL["address"]))
            city = clean_text(r.get(COL["city"]))
            state = clean_text(r.get(COL["state"]))
            zip_code = clean_text(r.get(COL["zip"]))

            checkin_date = parse_date(r.get(COL["checkin_date"]))
            checkout_date = parse_date(r.get(COL["checkout_date"]))

            rewards_member = to_bool(r.get(COL["rewards_member"]))
            rewards_number = clean_text(r.get(COL["rewards_number"]))
            rewards_level  = clean_text(r.get(COL["rewards_level"]))

            reservation_no = clean_text(r.get(COL["reservation_no"]))
            reservation_no = normalize_reservation_no(reservation_no)
            reservation_date = parse_date(r.get(COL["reservation_date"]))

            num_guests  = to_int(r.get(COL["num_guests"]))
            stay_nights = to_int(r.get(COL["stay_nights"]))

            trip_type = clean_text(r.get(COL["trip_type"]))
            leisure_reason = clean_text(r.get(COL["leisure_reason"]))

            nps_score = to_int(r.get(COL["nps"]))
            overall_satisfaction = to_float(r.get(COL["overall_satisfaction"]))

            checkin_score = to_float(r.get(COL["checkin_score"]))
            checkout_score = to_float(r.get(COL["checkout_score"]))
            breakfast_score = to_float(r.get(COL["breakfast_score"]))
            service_score = to_float(r.get(COL["service_score"]))
            property_appearance_score = to_float(r.get(COL["property_appearance_score"]))
            guestroom_score = to_float(r.get(COL["guestroom_score"]))
            cleanliness_score = to_float(r.get(COL["cleanliness_score"]))
            internet_score = to_float(r.get(COL["internet_score"]))
            valued_rewards_score = to_float(r.get(COL["valued_rewards_score"]))

            problem_experienced = to_bool(r.get(COL["problem_experienced"]))

            actual_rate_plan = clean_text(r.get(COL["actual_rate_plan"]))
            mgmt_response_date = parse_date(r.get(COL["mgmt_response_received_date"]))
            total_problems_resolved = to_int(r.get(COL["total_problems_resolved"]))
            total_problems_reported = to_int(r.get(COL["total_problems_reported"]))

            # If problem experienced = yes, capture BY–CM slice into JSONB
            problems_detail = None
            if problem_experienced is True:
                probs = {}
                for c in problem_cols:
                    v = clean_text(r.get(c))
                    if v is not None:
                        probs[c] = v
                problems_detail = probs if probs else None

            # convert pandas NaN/NaT to None so JSON is compliant
            r_dict_clean = {
                k: (None if pd.isna(v) else v)
                for k, v in r_dict.items()
            }

            raw_json = json.dumps(r_dict_clean, default=str, allow_nan=False)

            # Reservation key for matching stays:
            # Use Reservation Number when present; otherwise store as unmatched.
            # (Reconciliation can promote unmatched later once stays arrive.)

            # Find matching stay_id
            # Find matching stay_id
            stay_id = None
            if reservation_no:
                stay_id = conn.execute(
                    text("SELECT stay_id FROM stays WHERE reservation_no = :res"),
                    {"res": reservation_no}
                ).scalar()

            if stay_id:
                conn.execute(text("""
                    INSERT INTO guest_surveys(
                        stay_id, reservation_no, survey_source, survey_external_id,
                        survey_date, property_name, medallia_site_id, guest_name,
                        email, phone, address, city, state, zip,
                        checkin_date, checkout_date,
                        rewards_member, rewards_number, rewards_level,
                        num_guests, stay_nights, trip_type, leisure_reason,
                        nps_score, overall_satisfaction,
                        checkin_score, checkout_score, breakfast_score, service_score,
                        property_appearance_score, guestroom_score, cleanliness_score,
                        internet_score, valued_rewards_score,
                        problem_experienced, problems_detail,
                        actual_rate_plan, mgmt_response_received_date,
                        total_problems_resolved, total_problems_reported,
                        comments, raw_json
                    )
                    VALUES(
                        :stay_id, :reservation_no, 'Medallia', :survey_external_id,
                        :survey_date, :property_name, :medallia_site_id, :guest_name,
                        :email, :phone, :address, :city, :state, :zip,
                        :checkin_date, :checkout_date,
                        :rewards_member, :rewards_number, :rewards_level,
                        :num_guests, :stay_nights, :trip_type, :leisure_reason,
                        :nps_score, :overall_satisfaction,
                        :checkin_score, :checkout_score, :breakfast_score, :service_score,
                        :property_appearance_score, :guestroom_score, :cleanliness_score,
                        :internet_score, :valued_rewards_score,
                        :problem_experienced, CAST(:problems_detail AS jsonb),
                        :actual_rate_plan, :mgmt_response_received_date,
                        :total_problems_resolved, :total_problems_reported,
                        :comments, CAST(:raw_json AS jsonb)
                    )
                    ON CONFLICT DO NOTHING
                """), {
                    "stay_id": stay_id,
                    "reservation_no": reservation_no,
                    "survey_external_id": survey_id,   # Medallia unique id
                    "survey_date": response_date,
                    "property_name": property_name,
                    "medallia_site_id": site_id,
                    "guest_name": guest_name,
                    "email": email,
                    "phone": phone,
                    "address": address,
                    "city": city,
                    "state": state,
                    "zip": zip_code,
                    "checkin_date": checkin_date,
                    "checkout_date": checkout_date,
                    "rewards_member": rewards_member,
                    "rewards_number": rewards_number,
                    "rewards_level": rewards_level,
                    "num_guests": num_guests,
                    "stay_nights": stay_nights,
                    "trip_type": trip_type,
                    "leisure_reason": leisure_reason,
                    "nps_score": nps_score,
                    "overall_satisfaction": overall_satisfaction,
                    "checkin_score": checkin_score,
                    "checkout_score": checkout_score,
                    "breakfast_score": breakfast_score,
                    "service_score": service_score,
                    "property_appearance_score": property_appearance_score,
                    "guestroom_score": guestroom_score,
                    "cleanliness_score": cleanliness_score,
                    "internet_score": internet_score,
                    "valued_rewards_score": valued_rewards_score,
                    "problem_experienced": problem_experienced,
                    "problems_detail": json.dumps(problems_detail) if problems_detail else None,
                    "actual_rate_plan": actual_rate_plan,
                    "mgmt_response_received_date": mgmt_response_date,
                    "total_problems_resolved": total_problems_resolved,
                    "total_problems_reported": total_problems_reported,
                    "comments": all_comments,
                    "raw_json": raw_json
                })
                inserted += 1
            else:
                conn.execute(text("""
                    INSERT INTO guest_surveys_unmatched(
                        reservation_no, survey_source, survey_external_id, survey_date, raw_json
                    )
                    VALUES(
                        :reservation_no, 'Medallia', :survey_external_id, :survey_date,
                        CAST(:raw_json AS jsonb)
                    )
                    ON CONFLICT DO NOTHING
                """), {
                    "reservation_no": reservation_no,
                    "survey_external_id": survey_id,
                    "survey_date": response_date,
                    "raw_json": raw_json
                })
                unmatched += 1

    print(f"Medallia survey import complete. Inserted={inserted}, Unmatched={unmatched}")
    from reconcile_surveys import reconcile_surveys_to_stays
    rec = reconcile_surveys_to_stays(engine)
    print(f"Reconciliation complete. candidates={rec['candidates']}, upserted={rec['inserted_or_updated']}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python import_surveys_report.py path_to_medallia_export.csv")
        sys.exit(1)
    import_surveys(sys.argv[1])
