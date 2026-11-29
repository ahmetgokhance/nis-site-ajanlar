"""Terminal görünümü: python run.py durum [N | çalışma-id]

Not: GitHub Actions'ın kayıtları görmek için önce `git pull` yapın.
"""
from __future__ import annotations

import json
import sys

from . import activity

ICON = {"success": "✅", "warning": "⚠️ ", "error": "❌", "running": "⏳", "skipped": "⏭️ "}
STATUS_TR = {"success": "başarılı", "warning": "uyarılı", "error": "hata", "running": "çalışıyor",
             "skipped": "atlandı"}


def _load_index() -> list[dict]:
    path = activity.runs_dir() / "index.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def _fmt_time(iso: str) -> str:
    return iso.replace("T", " ")[:16] if iso else "-"


def _fmt_dur(s: float) -> str:
    s = int(s or 0)
    return f"{s // 60} dk {s % 60} sn" if s >= 60 else f"{s} sn"


def show_list(n: int) -> None:
    index = _load_index()
    if not index:
        print("Henüz kayıtlı çalışma yok.")
        return
    print(f"Son {min(n, len(index))} çalışma (saatler UTC):\n")
    for r in index[:n]:
        summ = ", ".join(f"{k}: {v}" for k, v in r.get("summary", {}).items())
        print(f"{ICON.get(r['status'], '?')} {_fmt_time(r['started_at'])}  {r['title']:<24} "
              f"{STATUS_TR.get(r['status'], r['status']):<10} {_fmt_dur(r.get('duration_s', 0)):>10}  "
              f"{r.get('steps', 0)} adım")
        if summ:
            print(f"     {summ}")
        if r.get("error"):
            print(f"     hata: {r['error']}")
        print(f"     id: {r['id']}")
    print("\nAyrıntı için: python run.py durum <id>")


def show_run(run_id: str) -> None:
    path = activity.runs_dir() / f"{run_id}.json"
    if not path.exists():
        print(f"Bulunamadı: {run_id}")
        return
    r = json.loads(path.read_text(encoding="utf-8"))
    print(f"{ICON.get(r['status'], '?')} {r['title']} ({STATUS_TR.get(r['status'], r['status'])})")
    print(f"   başladı {_fmt_time(r['started_at'])}, bitti {_fmt_time(r['finished_at'])}")
    if r.get("github_url"):
        print(f"   GitHub kaydı: {r['github_url']}")
    print()
    for i, s in enumerate(r["steps"], 1):
        print(f"{i:>3}. {ICON.get(s['status'], '?')} [{s['agent_name']}] {s['action']}  ({_fmt_dur(s['duration_s'])})")
        for k, v in s.get("details", {}).items():
            if isinstance(v, list):
                v = "; ".join(map(str, v))
            print(f"        {k}: {v}")
    problems = [e for e in r["events"] if e["level"] != "info"]
    if problems:
        print("\nUyarı ve hatalar:")
        for e in problems:
            print(f"   {ICON.get('error' if e['level'] == 'error' else 'warning')} {_fmt_time(e['t'])} "
                  f"[{activity.AGENTS.get(e['agent'], e['agent'])}] {e['msg']}")


def main(args: list[str]) -> None:
    if args and not args[0].isdigit():
        show_run(args[0])
    else:
        show_list(int(args[0]) if args else 10)


if __name__ == "__main__":
    main(sys.argv[1:])
