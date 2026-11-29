"""Ajanlar arası mesaj panosu.

Her ajan diğerine buradan yazar; izleme paneli de buradan okur.
Kayıt: {id, t, from, to, body, reply_to, status (open/done), run_id}
"from"/"to" ajan anahtarlarıdır; Gökhan için "owner".
"""
from __future__ import annotations

import datetime as dt
import json
import os
import uuid

from . import activity, core

AGENTS = {
    "owner": "Gökhan (sahip)",
    "router": "Talimat Yönlendirici",
    "strategy": "Strateji Direktörü",
    "niche_researcher": "Niş Araştırmacı",
    "market_researcher": "Pazar Araştırmacı",
    "topic_scout": "Konu Kaşifi",
    "site_setup": "Site Kurulum ve Tasarım",
    "keyword_analyst": "Anahtar Kelime Analisti",
    "source_researcher": "Kaynak Araştırmacı",
    "writer": "Yazar",
    "native_editor": "Ana Dil Editörü",
    "editor": "Editör / Kalite Kontrol",
    "compliance": "Uyum Denetçisi",
    "image_designer": "Görsel Tasarımcı",
    "seo": "SEO Uzmanı",
    "publisher": "Yayıncı",
    "ad_placement": "Reklam Yerleşim",
}


def _path():
    return core.DATA / "messages.json"


def _load() -> list[dict]:
    p = _path()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def _save(msgs: list[dict]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(activity.redact(msgs[-2000:]), ensure_ascii=False, indent=1), encoding="utf-8")


def send(from_agent: str, to: str, body: str, reply_to: str | None = None, status: str = "open") -> dict:
    msg = {"id": uuid.uuid4().hex[:12], "t": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "from": from_agent, "to": to, "body": body, "reply_to": reply_to, "status": status,
           "run_id": os.environ.get("GITHUB_RUN_ID", "")}
    msgs = _load()
    msgs.append(msg)
    _save(msgs)
    core.log.info("MESAJ %s -> %s: %s", from_agent, to, body[:200])
    try:  # izleme paneli modülü varsa çalışma olaylarına da düşsün
        from . import activity  # type: ignore
        if hasattr(activity, "message"):
            activity.message(from_agent, to, body)
    except Exception:
        pass
    return msg


def reply(to_msg: dict, from_agent: str, body: str) -> dict:
    mark_done(to_msg["id"])
    return send(from_agent, to_msg["from"], body, reply_to=to_msg["id"], status="done")


def mark_done(msg_id: str) -> None:
    msgs = _load()
    for m in msgs:
        if m["id"] == msg_id:
            m["status"] = "done"
    _save(msgs)


def inbox(agent: str, status: str = "open") -> list[dict]:
    return [m for m in _load() if m["to"] == agent and (status is None or m["status"] == status)]


# ------------------------------------------------- kalıcı talimatlar

def _notes_path():
    return core.DATA / "agent_notes.json"


def add_note(agent: str, note: str) -> None:
    p = _notes_path()
    notes = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    notes.setdefault(agent, [])
    if note not in notes[agent]:
        notes[agent].append(note)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(notes, ensure_ascii=False, indent=1), encoding="utf-8")


def notes_for(agent: str) -> str:
    """Ajanın her çalışmada uyması gereken sahip talimatları (prompt'a eklenir)."""
    p = _notes_path()
    if not p.exists():
        return ""
    items = json.loads(p.read_text(encoding="utf-8")).get(agent, [])
    return ("\nInstrucciones permanentes del propietario (obligatorias):\n" + "\n".join(f"- {n}" for n in items)) if items else ""
