"""Read the two bundled catalogs once. Untranslated entries retain the English text."""
import json
from pathlib import Path

from app.services.lab_translation import LABS, kev_overview

_ROOT = Path(__file__).resolve().parents[1] / "locales"
_EN = json.loads((_ROOT / "en.json").read_text(encoding="utf-8"))
_KA = json.loads((_ROOT / "ka.json").read_text(encoding="utf-8"))
_KA["client"] = {**_EN["client"], **_KA["client"]}
_KA["labs"] = LABS
_KA["lab_titles"] = {name: {"title": copy["title"]} for name, copy in LABS.items()}  # the pages are open to anybody
CATALOGS = {"en": _EN, "ka": {**_EN, **_KA}}

_INFRA = json.loads((_ROOT / "infrasec.ka.json").read_text(encoding="utf-8"))


def georgian_situation_report(lab: dict, item: dict) -> str:
    """Only use a KEV translation for the exact source revision it describes."""
    scenario = _KA["labs"][lab["file_context"]]
    track = lab["track_group"]
    track_name = _KA["client"]["categories"][track]
    target = " ".join(dict.fromkeys(filter(None, (lab["target_vendor"], lab["target_product"]))))
    if item.get("_is_fallback"):
        overview, source, abuse = track_name, _INFRA["training"], ""
        target = track_name
    else:
        description = str(item.get("shortDescription") or "").strip()
        name = str(item.get("vulnerabilityName") or "").strip()
        target = target or name or _INFRA["system"]
        overview = kev_overview(item)
        if not overview:
            original = description or name
            overview = f'{_INFRA["original"]}\n{original}' if original else _INFRA["unknown"]
        source = _INFRA["source"].format(cve_id=lab["cve_id"])
        known = str(item.get("knownRansomwareCampaignUse")).lower() == "known"
        abuse = "\n\n" + _INFRA["ransomware" if known else "exploited"]

    themes = _INFRA["themes"]
    return _INFRA["report"].format(
        overview=overview, source=source, target=target, abuse=abuse, track=track_name,
        issue=themes[lab["attack_theme"]], group=themes[lab["threat_group"]],
        objective=scenario["briefing"], approach=_INFRA["approaches"][track], task=scenario["task"],
    )
