"""Сканирование папки, привязка доп. соглашений к договорам, итоговые сроки."""
from __future__ import annotations

import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

from .analyze import AMENDMENT, CONTRACT, OTHER, Doc, analyze, party_key, resolve_term
from .dates import add_duration
from .extract import SUPPORTED, ExtractError, read_paragraphs

STATUSES = {
    "expiring": "Истекает",
    "expired": "Истёк",
    "active": "Действует",
    "future": "Не начался",
    "open": "Без даты окончания",
    "terminated": "Расторгнут",
    "unknown": "Срок не определён",
}


@dataclass
class Item:
    id: str       # относительный путь, для вшитых соглашений + «#N»
    path: Path
    doc: Doc


@dataclass
class Failure:
    id: str
    path: Path
    reason: str


def list_files(folder: Path) -> list[Path]:
    out = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith((".", "$")))
        for f in sorted(files):
            if not f.startswith(("~$", ".")) and Path(f).suffix.lower() in SUPPORTED:
                out.append(Path(root) / f)
    return out


def scan(folder: Path, progress: Callable[[int, int, str], None] = lambda *a: None
         ) -> tuple[list[Item], list[Failure]]:
    files = list_files(folder)
    items: list[Item] = []
    failures: list[Failure] = []

    def one(path: Path):
        rel = path.relative_to(folder).as_posix()
        try:
            docs = analyze(read_paragraphs(path), path.stem)
        except ExtractError as e:
            return rel, path, str(e)
        except PermissionError:
            return rel, path, "Нет доступа к файлу"
        except OSError as e:
            return rel, path, f"Файл не читается: {e.strerror or e}"
        except Exception as e:  # один битый файл не должен останавливать анализ папки
            return rel, path, f"Ошибка разбора: {type(e).__name__}"
        return rel, path, docs

    progress(0, len(files), "")
    with ThreadPoolExecutor(max_workers=4) as pool:
        for n, (rel, path, res) in enumerate(pool.map(one, files), 1):
            if isinstance(res, str):
                failures.append(Failure(rel, path, res))
            else:
                for k, d in enumerate(res):
                    items.append(Item(rel + (f"#{k}" if k else ""), path, d))
            progress(n, len(files), path.name)
    return items, failures


# ---------------------------------------------------------------- связывание

_LOOKALIKE = str.maketrans("ABCEHKMOPTXY", "АВСЕНКМОРТХУ")


def num_key(s: str) -> str:
    return re.sub(r"[^0-9A-ZА-Я/-]", "", s.upper().translate(_LOOKALIKE)).replace("Ё", "Е")


def link(contracts: list[Item], am: Item, manual: str | None) -> tuple[Item | None, bool]:
    """(договор, уверенно ли)."""
    if manual == "none":
        return None, True
    if manual:
        hit = next((c for c in contracts if c.id == manual), None)
        if hit:
            return hit, True
    if am.doc.embedded:
        base = am.id.rsplit("#", 1)[0]
        return next((c for c in contracts if c.id == base), None), True
    a, scored = am.doc, []
    a_parties = {party_key(p["name"]) for p in a.parties}
    for c in contracts:
        d, score = c.doc, 0
        if a.parent_number and d.number:
            score += 5 if num_key(a.parent_number) == num_key(d.number) else -6
        if a.parent_date and d.date:
            score += 3 if a.parent_date == d.date else -3
        common = a_parties & {party_key(p["name"]) for p in d.parties}
        if a_parties and d.parties:
            score += 3 if len(common) >= 2 else 0 if common else -3
        if am.path.parent == c.path.parent:
            score += 0.5
        scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    if not scored or scored[0][0] < 3:
        return None, True
    best = scored[0][0]
    if len(scored) > 1 and scored[1][0] == best:
        # Один и тот же договор двумя файлами (DOC + PDF) — берём первый
        x, y = scored[0][1].doc, scored[1][1].doc
        if not (x.number and num_key(x.number) == num_key(y.number) and x.date == y.date):
            return None, True
    return scored[0][1], best >= 5


# ---------------------------------------------------------------- реестр

def own_party(contracts: list[Item], chosen: str = "") -> str:
    """Ключ «нашей» организации: выбранной или той, что есть почти во всех договорах."""
    cnt = Counter(k for c in contracts for k in {party_key(p["name"]) for p in c.doc.parties})
    if chosen in cnt:
        return chosen
    top = cnt.most_common(2)
    if not top or top[0][1] < 2 or (len(top) > 1 and top[1][1] == top[0][1]):
        return ""
    return top[0][0]


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _status(end: date | None, start: date | None, kind: str, terminated: bool, today: date, threshold: int) -> str:
    if terminated and (end is None or end <= today):
        return "terminated"
    if end and end < today:
        return "expired"
    if start and start > today:
        return "future"
    if end:
        return "expiring" if (end - today).days <= threshold else "active"
    return "open" if kind in ("open", "indefinite") else "unknown"


def _am_dict(it: Item) -> dict:
    d = it.doc
    s, e, _ = resolve_term(d.own_term, d.date)
    return {
        "id": it.id, "file": it.path.name, "number": d.number, "date": _iso(d.date),
        "own_start": _iso(s), "own_end": _iso(e), "follows": d.follows_contract, "embedded": d.embedded,
        "effect": "", "result_end": None,
        "quote": (d.new_end.quote if d.new_end and d.new_end.quote else d.own_term.quote),
        "warnings": list(d.warnings), "parent_number": d.parent_number, "parent_date": _iso(d.parent_date),
        "parties": d.parties, "sure": True,
    }


def build(items: list[Item], failures: list[Failure], *, today: date | None = None,
          threshold: int = 30, own: str = "", overrides: dict | None = None) -> dict:
    today = today or date.today()
    overrides = overrides or {}
    contracts = [i for i in items if i.doc.kind == CONTRACT]
    amendments = [i for i in items if i.doc.kind == AMENDMENT]
    own_key = own_party(contracts, own)

    linked: dict[str, list[tuple[Item, bool]]] = {c.id: [] for c in contracts}
    orphans = []
    for a in amendments:
        c, sure = link(contracts, a, overrides.get(a.id, {}).get("link"))
        if c:
            linked[c.id].append((a, sure))
        else:
            orphans.append(a)

    rows = [_row(c, linked[c.id], own_key, today, threshold, overrides.get(c.id, {})) for c in contracts]

    seen: dict[tuple, dict] = {}
    for r in rows:
        if r["number"]:
            key = (num_key(r["number"]), r["date"], tuple(sorted(party_key(p["name"]) for p in r["parties"])))
            if key in seen:
                r["warnings"].append(f"Похоже на копию договора из файла «{seen[key]['file']}»")
            else:
                seen[key] = r

    far = "9999"
    rows.sort(key=lambda r: (r["end"] or far, r["counterparty"]))
    unread = [{"id": f.id, "file": f.path.name, "reason": f.reason} for f in failures]
    unread += [{"id": i.id, "file": i.path.name, "reason": "Не похоже на договор или доп. соглашение"}
               for i in items if i.doc.kind == OTHER]
    names: dict[str, str] = {}
    for c in contracts:
        for p in c.doc.parties:
            names.setdefault(party_key(p["name"]), p["name"])
    return {
        "today": today.isoformat(), "threshold": threshold, "own": own_key,
        "parties": [{"key": k, "name": n} for k, n in sorted(names.items(), key=lambda kv: kv[1].lower())],
        "statuses": STATUSES, "contracts": rows,
        "orphans": [_am_dict(a) for a in sorted(orphans, key=lambda a: a.id)], "unread": unread,
    }


def _row(c: Item, ams: list[tuple[Item, bool]], own_key: str, today: date, threshold: int, ov: dict) -> dict:
    d = c.doc
    warnings = list(d.warnings)
    start, base_end, calc = resolve_term(d.term, d.date)
    end, kind, source, quote = base_end, d.term.kind, "Договор", d.term.quote
    if kind == "duration":
        kind = "date" if end else "unknown"
        warnings.append("Окончание рассчитано от даты начала — сверьте с договором" if end
                        else "Срок задан периодом, но дата начала неизвестна")
    elif kind == "unknown":
        warnings.append("Пункт о сроке действия не найден")
    terminated = False
    prolong = d.prolongation

    out_ams = []
    far = date.max
    order = sorted(ams, key=lambda x: (x[0].doc.date or far, _numeric(x[0].doc.number), x[0].id))
    for a, sure in order:
        ad = a.doc
        row = _am_dict(a)
        row["sure"] = sure
        if not sure:
            row["warnings"].append("Привязано к договору предположительно")
        name = f"доп. соглашение № {ad.number}" if ad.number else "доп. соглашение"
        if ad.terminates:
            terminated = True
            end, kind = ad.terminated or ad.date or end, "date"
            row["effect"], row["result_end"] = "Расторжение", _iso(end)
            source, quote = name.capitalize(), row["quote"] or quote
        elif ad.new_end:
            t = ad.new_end
            new = t.end
            if t.kind == "duration":
                # «продлить на 1 год» — от прежнего окончания
                new = add_duration(end, t.duration, keep_month_end=True) if end else None
                row["warnings"].append("Срок рассчитан от прежней даты окончания" if new
                                       else "Продление на период, но прежний срок неизвестен")
            if t.kind in ("indefinite", "open"):
                end, kind = None, t.kind
                row["effect"] = "Бессрочно" if t.kind == "indefinite" else "До исполнения обязательств"
                source, quote = name.capitalize(), t.quote
            elif new:
                row["effect"] = "Срок не изменён" if new == end else "Продление" if not end or new > end else "Сокращение срока"
                if new != end:
                    source, quote = name.capitalize(), t.quote
                end, kind = new, "date"
                row["result_end"] = _iso(new)
                terminated = False
        else:
            row["effect"] = "Срок не меняет"
        if ad.prolongation:
            prolong = ad.prolongation
        out_ams.append(row)
    if any(not r["date"] for r in out_ams) and len(out_ams) > 1:
        warnings.append("У части доп. соглашений нет даты — порядок может быть неверным")

    auto = None
    if prolong and not terminated and not ov.get("end"):
        auto = {"quote": prolong.quote, "rolled": 0, "deadline": None}
        fixed_end = end
        if end and prolong.indefinite:
            if end < today:
                end, kind = None, "indefinite"
                auto["rolled"] = 1
        elif end:
            period = prolong.period or _same_period(start, base_end)
            while end < today and period and period[0] > 0 and not (prolong.once and auto["rolled"]):
                auto["rolled"] += 1
                n = (period[0] * auto["rolled"], period[1])
                end = add_duration(fixed_end, n, keep_month_end=True)
        if end and prolong.notice:
            auto["deadline"] = _iso(add_duration(end, prolong.notice, -1))
        if auto["rolled"]:
            source = "Автопродление"
            warnings.append(f"Срок {fixed_end:%d.%m.%Y} прошёл, учтено автопродление — проверьте, не было ли отказа")
    elif prolong:
        auto = {"quote": prolong.quote, "rolled": 0, "deadline": None}

    auto_end = end
    if ov.get("end"):
        end, kind, source, terminated = date.fromisoformat(ov["end"]), "date", "Указано вручную", False
    if start and end and end < start and not terminated:
        warnings.append("Окончание раньше начала — проверьте даты")

    others = [p for p in d.parties if party_key(p["name"]) != own_key]
    status = _status(end, start, kind, terminated, today, threshold)
    return {
        "id": c.id, "file": c.path.name, "title": d.title, "number": d.number, "date": _iso(d.date),
        "parties": d.parties,
        "counterparty": " / ".join(p["name"] for p in others) or (d.parties[0]["name"] if d.parties else "Стороны не определены"),
        "start": _iso(start), "base_end": _iso(base_end), "end": _iso(end), "auto_end": _iso(auto_end),
        "kind": kind, "status": status, "days": (end - today).days if end else None,
        "source": source, "quote": quote, "base_quote": d.term.quote, "prolongation": auto,
        "amendments": out_ams, "warnings": warnings,
        "manual": bool(ov.get("end")), "note": ov.get("note", ""),
    }


def _numeric(s: str) -> int:
    m = re.match(r"\d+", s)
    return int(m[0]) if m else 0


def _same_period(start: date | None, end: date | None) -> tuple[int, str]:
    if start and end and end > start:
        return max(1, round((end - start).days / 30.44)), "m"
    return 12, "m"
