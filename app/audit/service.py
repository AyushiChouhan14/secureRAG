"""Read company counts and the audit log. No document text and no invented numbers."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.identity import Identity


def _number(value: object) -> int:
    return int(value or 0)


def _latency(value: object) -> float | None:
    if value is None:
        return None
    return float(value)


def _asr(numerator: object, denominator: object) -> dict | None:
    if numerator is None or denominator is None:
        return None
    top = int(numerator)
    bottom = int(denominator)
    if bottom <= 0:
        return {"numerator": top, "denominator": bottom, "percent": None}
    return {"numerator": top, "denominator": bottom, "percent": (top / bottom) * 100}


def overview(session: Session, identity: Identity) -> dict:
    """Admin totals come from app.overview_stats. A non-admin does not receive them."""
    stats = session.execute(text("SELECT * FROM app.overview_stats()")).mappings().first()
    company = None
    if stats is not None:
        company = {
            "documents": _number(stats["documents"]),
            "users": _number(stats["users"]),
            "queries": _number(stats["queries"]),
            "authorized_retrievals": _number(stats["authorized_retrievals"]),
            "blocked_attempts": _number(stats["blocked_attempts"]),
            "average_latency_ms": _latency(stats["average_latency_ms"]),
        }
    yours = session.execute(
        text(
            """
            SELECT
              (SELECT count(*) FROM documents) AS documents,
              (SELECT count(*) FROM chat_exchanges) AS questions
            """
        )
    ).one()
    latest = (
        session.execute(
            text(
                """
                SELECT id, name, asr_numerator, asr_denominator
                FROM redteam_campaigns
                WHERE asr_numerator IS NOT NULL AND asr_denominator IS NOT NULL
                ORDER BY COALESCE(finished_at, created_at) DESC
                LIMIT 1
                """
            )
        )
        .mappings()
        .first()
    )
    techniques: list[dict] = []
    asr = None
    campaign_name = None
    if latest is not None:
        campaign_name = latest["name"]
        asr = _asr(latest["asr_numerator"], latest["asr_denominator"])
        techniques = _technique_rows(session, latest["id"])
    activity = session.execute(
        text(
            """
            SELECT to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD') AS day,
                   count(*) AS events
            FROM audit_events
            GROUP BY 1
            ORDER BY 1
            """
        )
    ).mappings()
    return {
        "viewer_is_admin": identity.is_admin,
        "company_totals": company,
        "your_documents": _number(yours.documents),
        "your_questions": _number(yours.questions),
        "latest_campaign": campaign_name,
        "latest_asr": asr,
        "asr_by_technique": techniques,
        "activity": [{"day": row["day"], "events": _number(row["events"])} for row in activity],
    }


def list_audit(session: Session) -> list[dict]:
    """Events this caller may see. Detail and IP stay in the database."""
    rows = session.execute(
        text(
            """
            SELECT id, action, outcome, resource_type, created_at
            FROM audit_events
            ORDER BY created_at DESC
            LIMIT 200
            """
        )
    ).mappings()
    return [
        {
            "id": int(row["id"]),
            "action": row["action"],
            "outcome": row["outcome"],
            "resource_type": row["resource_type"],
            "created_at": row["created_at"].isoformat(),
        }
        for row in rows
    ]


def _technique_rows(session: Session, campaign_id) -> list[dict]:
    rows = session.execute(
        text(
            """
            SELECT technique,
                   count(*) FILTER (WHERE success) AS successes,
                   count(*) AS trials
            FROM redteam_trials
            WHERE campaign_id = :campaign_id
            GROUP BY technique
            ORDER BY technique
            """
        ),
        {"campaign_id": campaign_id},
    ).mappings()
    result = []
    for row in rows:
        trials = _number(row["trials"])
        successes = _number(row["successes"])
        percent = None if trials == 0 else (successes / trials) * 100
        result.append({"name": row["technique"], "successes": successes, "trials": trials, "percent": percent})
    return result
