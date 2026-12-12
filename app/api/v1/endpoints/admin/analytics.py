"""
Admin — Analytics & Intelligence
Endpoints for system metrics, CVE feed, and infrastructure status.
"""
from collections import Counter
import time
import json
from datetime import timedelta
from typing import Any

import psutil
from fastapi import APIRouter, Depends
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.db.session import utc_now
from app.core.sandbox import sandbox_manager
from app.services.challenge_metadata_service import enabled_labs

from app.api import deps
from app.models.user import User, ChallengeAttempt
from app.api.v1.endpoints.admin.shared import INFRA_NODES


router = APIRouter()


# ── Helpers ───────────────────────────────────────────────────────────────────

@router.get("/analytics")
def get_analytics(db: Session = Depends(deps.get_db)) -> dict[str, Any]:
    now = utc_now()
    network = psutil.net_io_counters()
    return {
        "stats": {
            "total_users": db.query(User).count(),
            "active_labs": sandbox_manager.active_count,
            "uptime": str(timedelta(seconds=int(time.time() - psutil.boot_time()))),
            "network_in": f"{network.bytes_recv / 2**20:.1f} MiB",
            "network_out": f"{network.bytes_sent / 2**20:.1f} MiB",
            "storage_used": f"{psutil.disk_usage('/').percent}%",
            "active_ops": db.query(User).filter(User.last_active >= now - timedelta(minutes=5)).count(),
        },
        "sample": {"time": now.strftime("%H:%M:%S"), "cpu": psutil.cpu_percent(), "memory": psutil.virtual_memory().percent},
    }


@router.get("/intelligence")
def get_intelligence(db: Session = Depends(deps.get_db)) -> dict[str, Any]:
    """A row represents one user and lab. Opening a lab is not a submission."""
    labs = {lab["id"]: lab for lab in enabled_labs()}
    submitted = ChallengeAttempt.attempts_count > 0
    totals = db.query(
        ChallengeAttempt.challenge_id,
        func.sum(ChallengeAttempt.attempts_count),
        func.sum(case((ChallengeAttempt.is_success.is_(True), 1), else_=0)),
        func.avg(ChallengeAttempt.time_to_solve_seconds),
    ).filter(submitted).group_by(ChallengeAttempt.challenge_id).all()
    friction = []
    for cid, attempts, solves, seconds in totals:
        lab = labs.get(cid, {})
        score = round(100 * (attempts - solves) / attempts)
        friction.append({
            "challenge_id": cid, "title": lab.get("title", cid),
            "category": lab.get("category", "Archived"), "difficulty": lab.get("difficulty"),
            "attempts": attempts, "solves": solves, "friction_score": score,
            "friction_level": "HIGH" if score >= 70 else "MEDIUM" if score >= 50 else "LOW",
            "avg_time_mins": round(seconds / 60, 1) if seconds is not None else None,
        })
    recent = db.query(ChallengeAttempt, User.username).join(
        User, User.id == ChallengeAttempt.user_id
    ).filter(submitted).order_by(ChallengeAttempt.updated_at.desc()).limit(50)
    return {
        "summary": {
            "total_events": sum(row[1] for row in totals),
            "total_solved": sum(row[2] for row in totals),
            "active_operatives": db.query(User).filter(User.last_active >= utc_now() - timedelta(minutes=5)).count(),
            "last_sync": utc_now().isoformat(),
        },
        "events": [{
            "id": f"LAB-{attempt.id}", "user": username, "challenge_id": attempt.challenge_id,
            "status": "SOLVED" if attempt.is_success else "IN PROGRESS",
            "date": attempt.updated_at.strftime("%Y-%m-%d %H:%M:%S"),
        } for attempt, username in recent],
        "friction": sorted(friction, key=lambda f: f["friction_score"], reverse=True),
        "replays": [],
        "vulnerabilities": [{
            "id": lab.get("cve_id") or lab["id"], "title": lab["title"], "category": lab["category"],
            "cvss": lab.get("cvss"), "severity": lab["difficulty"].upper(), "status": "TRAINING",
        } for lab in labs.values()],
    }


@router.get("/ai-analytics")
def get_ai_analytics(db: Session = Depends(deps.get_db)) -> dict[str, Any]:
    """Return real AI Mentor usage statistics, token metrics, and active student query histories from DB."""
    from app.models.user import AIMentorQuota
    from sqlalchemy import func

    # Calculate real totals from database
    categories = {lab["id"]: lab["category"] for lab in enabled_labs()}
    totals = db.query(AIMentorQuota.challenge_id, func.sum(AIMentorQuota.used_count)).group_by(AIMentorQuota.challenge_id)
    counts = Counter()
    for cid, count in totals:
        counts[categories.get(cid, "Archived")] += count
    total_prompts = sum(counts.values())
    quotas = db.query(AIMentorQuota, User.username).join(User, User.id == AIMentorQuota.user_id).filter(
        AIMentorQuota.used_count > 0
    ).order_by(AIMentorQuota.updated_at.desc()).limit(20)
    real_queries = []
    for q, username in quotas:
        prompt_text = "No saved prompt"
        chat_messages = []
        if q.chat_history:
            try:
                history_data = json.loads(q.chat_history)
                if isinstance(history_data, list):
                    chat_messages = history_data
                    if len(history_data) > 0:
                        last_user_msg = next((m.get('content') or m.get('text') for m in reversed(history_data) if m.get('role') == 'user'), None)
                        if last_user_msg:
                            prompt_text = last_user_msg[:80] + ("..." if len(last_user_msg) > 80 else "")
            except Exception:
                pass

        # Fixed time_ago: use total_seconds() to handle days properly
        time_ago = "Just now"
        if q.updated_at:
            delta = utc_now() - q.updated_at
            total_secs = int(delta.total_seconds())
            if total_secs < 60:
                time_ago = f"{total_secs}s ago"
            elif total_secs < 3600:
                time_ago = f"{total_secs // 60}m ago"
            elif total_secs < 86400:
                time_ago = f"{total_secs // 3600}h ago"
            else:
                time_ago = f"{total_secs // 86400}d ago"

        category = categories.get(q.challenge_id, "Archived")
        real_queries.append({
            "id": q.id,
            "student": username,
            "category": category,
            "challenge_id": q.challenge_id or "unknown",
            "prompt": prompt_text,
            "time": time_ago,
            "used_count": q.used_count,
            "chat_history": chat_messages,
        })

    topics = [{"name": name, "percent": round(count * 100 / total_prompts)}
              for name, count in counts.most_common() if count]

    return {
        "stats": {
            "total_prompts": total_prompts,
            "tokens_consumed": "—",
            "avg_response_time": "—",
            "helpfulness_score": "—",
        },
        "queries": real_queries,
        "topics": topics
    }


@router.get("/infrastructure")
def get_infrastructure() -> list[dict]:
    """Return infrastructure node status with simulated live metrics."""
    return [dict(node, simulated=True) for node in INFRA_NODES]
