"""Faaliyet kaydı: her çalışmada hangi ajanın ne yaptığını adım adım kaydeder.

Kayıtlar data/runs/ altına JSON olarak yazılır ve repoya commit edilir:
  data/runs/index.json      son çalışmaların özeti (panel buradan okur)
  data/runs/<run_id>.json   bir çalışmanın tüm adımları ve olayları

Kullanım:
    with activity.run("daily", "Günlük yayın"):
        with activity.step("writer", "Yazı yazıldı", article="...") as s:
            ...
            s["kelime"] = 1450

Kayıt yazılamazsa ajanlar durmaz; faaliyet kaydı yardımcıdır, hattı asla bozmaz.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import re
import logging
import os
import time
from pathlib import Path
from typing import Any, Iterator

from . import core

MAX_RUNS = 300          # index'te ve diskte tutulan çalışma sayısı
MAX_EVENTS = 800        # tek çalışmada tutulan olay sayısı

AGENTS = {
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
    "pipeline": "Genel Yayın Yönetmeni",
    "owner": "Gökhan (sahip)",
    "router": "Talimat Yönlendirici",
    "analytics": "Analitik ve Gelir",
    "distributor": "Sosyal Medya / Dağıtım",
}


_KEY_PARAM = re.compile(r"((?:api_?)?key|token|password|secret)=[^&\s'\"]+", re.I)


def _secrets() -> list[str]:
    return [v for k, v in os.environ.items()
            if v and len(v) >= 8 and re.search(r"(KEY|TOKEN|SECRET|PASSWORD)$", k)]


def redact(obj: Any) -> Any:
    """Kayda girmeden önce API anahtarlarını ve parolaları siler (kayıtlar herkese açık)."""
    if isinstance(obj, str):
        for sec in _secrets():
            obj = obj.replace(sec, "***")
        return _KEY_PARAM.sub(lambda m: m.group(1) + "=***", obj)
    if isinstance(obj, dict):
        return {k: redact(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def runs_dir() -> Path:
    return core.DATA / "runs"


def github_run_url() -> str:
    server, repo, rid = (os.environ.get(k, "") for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"))
    return f"{server}/{repo}/actions/runs/{rid}" if server and repo and rid else ""


class Run:
    def __init__(self, kind: str, title: str):
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
        self.data: dict[str, Any] = {
            "id": f"{stamp}-{kind}", "kind": kind, "title": title,
            "status": "running", "started_at": now(), "finished_at": "",
            "github_url": github_run_url(), "summary": {}, "error": "",
            "steps": [], "events": [],
        }
        self.agent = "pipeline"   # o an çalışan ajan; log satırları buna yazılır
        self._t0 = time.time()

    # ------------------------------------------------------------- kayıt
    def event(self, message: str, level: str = "info", agent: str | None = None) -> None:
        ev = self.data["events"]
        if len(ev) >= MAX_EVENTS:
            return
        ev.append({"t": now(), "agent": agent or self.agent, "level": level, "msg": str(message)[:500]})

    def save(self) -> None:
        try:
            d = runs_dir()
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{self.data['id']}.json").write_text(
                json.dumps(redact(self.data), ensure_ascii=False, indent=1), encoding="utf-8")
            self._update_index(d)
        except OSError as e:  # kayıt hatası hattı durdurmaz
            logging.getLogger("ajan").debug("faaliyet kaydı yazılamadı: %s", e)

    def _update_index(self, d: Path) -> None:
        path = d / "index.json"
        try:
            index = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        except json.JSONDecodeError:
            index = []
        row = {k: self.data[k] for k in ("id", "kind", "title", "status", "started_at", "finished_at",
                                         "github_url", "summary", "error")}
        row["duration_s"] = round(time.time() - self._t0)
        row["steps"] = len(self.data["steps"])
        row["failed_steps"] = sum(1 for s in self.data["steps"] if s["status"] == "error")
        row["messages"] = len(self.data.get("messages", []))
        row["agents"] = sorted({s["agent"] for s in self.data["steps"]})
        index = [r for r in index if r.get("id") != row["id"]]
        index.insert(0, row)
        index.sort(key=lambda r: r.get("started_at", ""), reverse=True)
        for old in index[MAX_RUNS:]:
            with contextlib.suppress(OSError):
                (d / f"{old['id']}.json").unlink()
        path.write_text(json.dumps(redact(index[:MAX_RUNS]), ensure_ascii=False, indent=1), encoding="utf-8")


_current: Run | None = None


class _LogHandler(logging.Handler):
    """Ajanların mevcut log satırlarını da çalışmanın olaylarına ekler."""

    def emit(self, record: logging.LogRecord) -> None:
        if _current is None:
            return
        level = {logging.WARNING: "warning", logging.ERROR: "error", logging.CRITICAL: "error"}.get(
            record.levelno, "info")
        with contextlib.suppress(Exception):
            _current.event(record.getMessage(), level)


_handler = _LogHandler(level=logging.INFO)


def current() -> Run | None:
    return _current


@contextlib.contextmanager
def run(kind: str, title: str) -> Iterator[Run]:
    """Bir çalışmayı (komut) baştan sona kaydeder."""
    global _current
    r = Run(kind, title)
    prev, _current = _current, r
    logger = logging.getLogger("ajan")
    logger.addHandler(_handler)
    if logger.level == logging.NOTSET or logger.level > logging.INFO:
        logger.setLevel(logging.INFO)
    r.event(f"Çalışma başladı: {title}", agent="pipeline")
    r.save()
    try:
        yield r
        r.data["status"] = "warning" if any(s["status"] == "error" for s in r.data["steps"]) else "success"
    except SystemExit as e:
        # Bilinçli durdurma (örn. "önce niş seçilmeli") hata değil, atlama sayılır
        r.data["status"], r.data["error"] = ("skipped", str(e.code)) if e.code not in (0, None) else ("success", "")
        raise
    except BaseException as e:
        r.data["status"], r.data["error"] = "error", f"{type(e).__name__}: {e}"[:1000]
        r.event(r.data["error"], "error")
        raise
    finally:
        r.data["finished_at"] = now()
        r.event("Çalışma bitti", agent="pipeline")
        r.save()
        logger.removeHandler(_handler)
        _current = prev


@contextlib.contextmanager
def step(agent: str, action: str, **details: Any) -> Iterator[dict]:
    """Bir ajanın tek bir işini kaydeder. Dönen sözlüğe sonuç bilgisi eklenebilir."""
    r = _current
    info: dict[str, Any] = dict(details)
    if r is None:  # kayıt yoksa (testler, elle çağrı) sadece çalıştır
        yield info
        return
    prev_agent, r.agent = r.agent, agent
    s = {"agent": agent, "agent_name": AGENTS.get(agent, agent), "action": action,
         "status": "running", "started_at": now(), "finished_at": "", "duration_s": 0, "details": info}
    r.data["steps"].append(s)
    r.save()
    t0 = time.time()
    try:
        yield info
        s["status"] = info.pop("_status", "success")
    except BaseException as e:
        s["status"] = "error"
        info["hata"] = f"{type(e).__name__}: {e}"[:500]
        raise
    finally:
        s["finished_at"], s["duration_s"] = now(), round(time.time() - t0, 1)
        s["details"] = {k: _short(v) for k, v in info.items()}
        r.agent = prev_agent
        r.save()


def message(from_agent: str, to_agent: str, text: str, **extra: Any) -> None:
    """Ajanlar arası (veya sahibi "owner" ile) bir mesajı çalışmanın kaydına ekler."""
    r = _current
    if r is None:
        return
    msg = {"t": now(), "from": from_agent, "to": to_agent, "body": str(text)[:2000]}
    msg.update({k: _short(v) for k, v in extra.items()})
    r.data.setdefault("messages", []).append(msg)
    r.event(f"→ {AGENTS.get(to_agent, to_agent)}: {str(text)[:300]}", agent=from_agent)
    r.save()


def summary(**values: Any) -> None:
    if _current is not None:
        _current.data["summary"].update(values)


def _short(v: Any) -> Any:
    if isinstance(v, str):
        return v[:600]
    if isinstance(v, (list, tuple)):
        return [_short(x) for x in list(v)[:20]]
    if isinstance(v, dict):
        return {str(k): _short(x) for k, x in list(v.items())[:20]}
    return v
