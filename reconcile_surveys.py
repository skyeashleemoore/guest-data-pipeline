from sqlalchemy import text
import json

def reconcile_surveys_to_stays(engine) -> dict:
    """
    Promote rows from guest_surveys_unmatched -> guest_surveys when a matching stay exists.

    Matching rule: guest_surveys_unmatched.reservation_no == stays.reservation_no
    Safe to run repeatedly (idempotent) assuming unique index on (survey_source, survey_external_id).
    """
    stats = {
        "candidates": 0,
        "inserted_or_updated": 0,
        "marked_matched": 0,
    }

    with engine.begin() as conn:
        # 1) Find candidate unmatched rows that have a reservation_no and are not yet marked matched
        # (matched_at will exist after the migration above)
        candidates = conn.execute(text("""
            SELECT
                u.unmatched_id,
                u.reservation_no,
                u.survey_source,
                u.survey_external_id,
                u.survey_date,
                u.raw_json,
                s.stay_id
            FROM guest_surveys_unmatched u
            JOIN stays s
              ON s.reservation_no = u.reservation_no
            WHERE u.reservation_no IS NOT NULL
              AND u.matched_at IS NULL
        """)).fetchall()

        stats["candidates"] = len(candidates)
        if not candidates:
            return stats

        # 2) Upsert into guest_surveys
        for row in candidates:
            conn.execute(text("""
                INSERT INTO guest_surveys (
                    stay_id, reservation_no, survey_source, survey_external_id,
                    survey_date, raw_json
                )
                VALUES (
                    :stay_id, :reservation_no, :survey_source, :survey_external_id,
                    :survey_date, CAST(:raw_json AS jsonb)
                )
                ON CONFLICT (survey_source, survey_external_id)
                WHERE survey_external_id IS NOT NULL
                DO UPDATE SET
                    stay_id = EXCLUDED.stay_id,
                    reservation_no = EXCLUDED.reservation_no,
                    survey_date = COALESCE(EXCLUDED.survey_date, guest_surveys.survey_date),
                    raw_json = EXCLUDED.raw_json
            """), {
                "stay_id": row.stay_id,
                "reservation_no": row.reservation_no,
                "survey_source": row.survey_source,
                "survey_external_id": row.survey_external_id,
                "survey_date": row.survey_date,
                "raw_json": json.dumps(row.raw_json) if row.raw_json is not None else None,
            })
            stats["inserted_or_updated"] += 1

        # 3) Mark unmatched rows as matched (keep them for audit/history)
        conn.execute(text("""
            UPDATE guest_surveys_unmatched u
            SET matched_stay_id = s.stay_id,
                matched_at = NOW(),
                match_method = 'reservation_no_exact',
                match_confidence = 1.000
            FROM stays s
            WHERE s.reservation_no = u.reservation_no
              AND u.reservation_no IS NOT NULL
              AND u.matched_at IS NULL
        """))

        # rows affected:
        stats["marked_matched"] = conn.execute(text("SELECT COUNT(*) FROM guest_surveys_unmatched WHERE matched_at IS NOT NULL")).scalar()

    return stats
