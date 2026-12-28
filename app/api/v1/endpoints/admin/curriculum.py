"""Manage the same catalogs used by the arena and progress service."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import ReportLanguage
from app.api.v1.endpoints.infrasec import live_labs
from app.services.lab_translation import localized_labs
from app.services.arena.infra_rules import RULES, gradeable
from app.services.arena.types import MAX_CODE_LENGTH
from app.services.challenge_metadata_service import CATALOGS, local_labs

router = APIRouter()
_write_lock = Lock()


class LabToggleRequest(BaseModel):
    enabled: bool


class LabUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, str_min_length=1)
    title: str
    category: str
    cvss: float = Field(ge=0, le=10)


class LabCreateRequest(LabUpdateRequest):
    id: str = Field(pattern=r"^(ID|IAC|NET|CONT|K8S|ARCH|SLS|CICD)_[0-9]{1,8}$")
    cwe: str
    difficulty: Literal["Easy", "Medium", "Hard", "Critical"] = "Medium"
    skill: Literal["exploitation", "defense", "analysis", "cloud_security"]
    file_context: str
    starter: str = Field(max_length=MAX_CODE_LENGTH)
    task: str
    description: str
    briefing: str = ""
    hint: str = ""


def _save(path: Path, labs: list[dict]) -> None:
    path = path.resolve()  # a link in the container, where this package is read-only
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        try:
            json.dump(labs, tmp, indent=4, ensure_ascii=False)
            tmp.write("\n")
            tmp.flush()
            Path(tmp.name).replace(path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def _change(lab_id: str, changes: dict | None) -> None:
    with _write_lock:
        for track, path in CATALOGS.items():
            labs = local_labs(track)
            for index, lab in enumerate(labs):
                if lab["id"] == lab_id:
                    if changes is None:
                        del labs[index]
                    else:
                        labs[index] = {**lab, **changes}
                    _save(path, labs)
                    return
    raise HTTPException(404, "Editable lab not found")


@router.get("/curriculum")
def get_curriculum(
    category: str = "", search: str = "", disabled_only: bool = False,
    language: ReportLanguage = "en",
):
    labs = localized_labs(local_labs(), language) + live_labs(language)
    return [lab for lab in labs
            if (not disabled_only or lab.get("disabled"))
            and (not category or lab["category"].casefold() == category.casefold())
            and any(search.casefold() in lab.get(key, "").casefold() for key in ("title", "id", "cwe"))]


@router.post("/curriculum")
def create_lab(req: LabCreateRequest):
    if not gradeable(req.id, req.starter):
        checks = ", ".join(rule.name for rule in RULES[req.id.split("_", 1)[0]])
        raise HTTPException(422, f"The starter needs a weakness the checks recognise: {checks}.")
    with _write_lock:
        labs = local_labs("infra")
        if any(lab["id"] == req.id for lab in labs):
            raise HTTPException(409, "Lab ID already exists")
        new_lab = req.model_dump(exclude={"starter"})
        new_lab.update(
            level=max((lab["level"] for lab in labs), default=0) + 1,
            briefing=req.briefing or req.description,
            vulnCode=[{"n": n, "t": line, "vuln": False} for n, line in enumerate(req.starter.splitlines(), 1)],
        )
        _save(CATALOGS["infra"], labs + [new_lab])
    return {"status": "success", "lab": new_lab}


@router.post("/curriculum/{lab_id}/toggle")
def toggle_lab(lab_id: str, req: LabToggleRequest):
    _change(lab_id, {"disabled": not req.enabled})
    return {"status": "success", "lab_id": lab_id, "enabled": req.enabled}


@router.put("/curriculum/{lab_id}")
def update_lab(lab_id: str, req: LabUpdateRequest):
    _change(lab_id, req.model_dump())
    return {"status": "success", "message": "Lab updated"}


@router.delete("/curriculum/{lab_id}")
def delete_lab(lab_id: str):
    _change(lab_id, None)
    return {"status": "success", "message": "Lab deleted"}
