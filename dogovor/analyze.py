"""Разбор одного документа: вид, номер, дата, стороны, срок действия."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .dates import DURATION, add_duration, duration_of, find_dates, has_blank_date, parse_duration

CONTRACT, AMENDMENT, OTHER = "contract", "amendment", "other"


@dataclass
class Term:
    # date — конкретная дата, duration — «в течение N», open — до исполнения
    # обязательств, indefinite — бессрочно, unknown — не найден
    kind: str = "unknown"
    start: date | None = None
    end: date | None = None
    duration: tuple[int, str] | None = None
    quote: str = ""


@dataclass
class Prolongation:
    period: tuple[int, str] | None = None   # None — на тот же срок
    once: bool = False
    indefinite: bool = False
    notice: tuple[int, str] | None = None
    quote: str = ""


@dataclass
class Doc:
    kind: str = OTHER
    title: str = ""
    number: str = ""
    date: date | None = None
    parties: list[dict] = field(default_factory=list)
    term: Term = field(default_factory=Term)
    prolongation: Prolongation | None = None
    warnings: list[str] = field(default_factory=list)
    # только для дополнительных соглашений
    parent_number: str = ""
    parent_date: date | None = None
    new_end: Term | None = None        # новый срок договора
    terminated: date | None = None
    terminates: bool = False
    own_term: Term = field(default_factory=Term)
    follows_contract: bool = False
    embedded: bool = False


# ---------------------------------------------------------------- вид документа

_AM_TITLE = re.compile(
    r"^\W*(?:приложение\W+)?(?:доп(?:олнительн\w*|\.)\s*соглашени\w+"
    r"|соглашени\w+\s*(?:№\s*\S+\s*)?(?:о|об|от)\s+.{0,80}?(?:продлени|пролонгаци|изменени|расторжени|прекращени|дополнени)"
    r"|соглашени\w+\s*(?:№\s*\S+\s*)?(?:от\s.{4,30})?\s*к\s+(?:\w+\s+){0,2}(?:договор|контракт))", re.I)
_CT_TITLE = re.compile(r"^\W*(?:(?:[А-ЯЁ][а-яё]+(?:ый|ой|ий)|[А-ЯЁ]+(?:ЫЙ|ОЙ|ИЙ))\s+){0,3}(?:договор|контракт)\b(?!\w)", re.I)
_NUM = r"(?P<num>(?!от\b)[0-9A-Za-zА-Яа-яЁё][\w./\\-]*(?:\s*[/\\-]\s*(?!от\b)[\w./\\-]+)*)"
_NO = r"(?:№|\bN[оo°º]?\.?(?=\s*\d))\s*"


def _clean_num(s: str) -> str:
    s = re.sub(r"\s+", "", s).strip("._-/\\")
    s = s.replace("_", "")
    return "" if re.fullmatch(r"б/?н|от|г", s, re.I) else s


def _header(paras: list[str]) -> list[str]:
    """Абзацы до преамбулы («…именуемое в дальнейшем…»)."""
    for i, p in enumerate(paras[:15]):
        if re.search(r"именуем|в дальнейшем|далее\s*[-–—]", p, re.I):
            # В PDF город и дата часто склеены с преамбулой: берём текст до названия
            # стороны, чтобы не принять дату свидетельства ИП за дату договора.
            starts = [m.start() for m in (_ORG.search(p), _IP.search(p)) if m]
            lead = p[:min(starts)] if starts else ""
            return paras[:i] + ([lead[:300]] if lead.strip() else [])
    return paras[:8]


def _classify(paras: list[str], filename: str) -> tuple[str, int]:
    for i, p in enumerate(paras[:12]):
        if len(p) > 400 and i:
            break
        if _AM_TITLE.match(p):
            return AMENDMENT, i
        if _CT_TITLE.match(p):
            # «Договор поручения» сразу под «Дополнительным соглашением» сюда не дойдёт
            return CONTRACT, i
    if re.search(r"доп[\s._-]*согл|(?:^|[\s_])д\.?с\.?(?:[\s_№\d]|$)", filename, re.I):
        return AMENDMENT, 0
    if re.search(r"договор|контракт", filename, re.I) and any(
            re.search(r"предмет\s+(?:договор|контракт)", p, re.I) for p in paras[:60]):
        return CONTRACT, 0
    return OTHER, 0


# ---------------------------------------------------------------- стороны

_FORMS = [
    (r"общество\s+с\s+ограниченной\s+ответственностью", "ООО"),
    (r"общество\s+с\s+дополнительной\s+ответственностью", "ОДО"),
    (r"(?:открытое|публичное)\s+акционерное\s+общество", "ОАО"),
    (r"закрытое\s+акционерное\s+общество", "ЗАО"),
    (r"частное\s+(?:торгов\w+\s+|производственн\w+\s+|туристическ\w+\s+)?унитарное\s+(?:\w+\s+){0,2}предприятие", "ЧУП"),
    (r"(?:республиканское\s+|коммунальное\s+)?унитарное\s+(?:\w+\s+){0,2}предприятие", "УП"),
    (r"акционерное\s+общество", "АО"),
    (r"ООО|ОДО|ОАО|ЗАО|ПАО|ЧТУП|ЧУП|РУП|КУП|УП|СООО|ИООО|АО|СП", None),
]
_FORM_RE = "|".join(f"(?P<f{i}>\\b(?:{p})\\b)" for i, (p, _) in enumerate(_FORMS))
_ORG = re.compile(rf"(?:{_FORM_RE})\s*[«\"“„'](?P<name>.{{2,100}}?)[»\"”'](?!\w)", re.I)
_IP = re.compile(r"(?:(?i:индивидуальн\w+\s+предпринимател\w+)|\bИП)\s+"
                 r"(?P<name>[А-ЯЁ][\w-]+(?:\s+[А-ЯЁ][\w-]*\.?){1,2}(?:\s*[А-ЯЁ]\.)?)")
_ROLE = re.compile(
    r"именуем\S*(?:\s*\([^)]{1,12}\))?\s*,?\s*(?:(?:в\s+)?(?:дальнейшем|далее)\s*(?:по\s+тексту\s*)?)"
    r"\s*[-–—]?\s*[«\"“]?\s*(?P<role>[А-ЯЁа-яё][А-Яа-яёЁ-]{3,30})"
    r"|\(\s*(?:в\s+дальнейшем|далее)\s*[-–—:]?\s*[«\"“]?\s*(?P<role2>[А-ЯЁ][а-яё-]{3,30})")


def _orgs(text: str) -> list[str]:
    found = []
    for m in _ORG.finditer(text):
        i = next(i for i in range(len(_FORMS)) if m[f"f{i}"])
        form = _FORMS[i][1] or m[f"f{i}"].upper()
        name = m["name"].strip()
        if name.count("«") > name.count("»"):
            name += "»"
        found.append((m.start(), f"{form} «{name}»"))
    for m in _IP.finditer(text):
        found.append((m.start(), "ИП " + m["name"].strip(" .,") ))
    return [n for _, n in sorted(found)]


def party_key(name: str) -> str:
    """Ключ для сравнения сторон без учёта формы, кавычек и регистра."""
    low = name.lower().replace("ё", "е")
    if low.startswith("ип "):
        words = re.findall(r"[а-яa-z]+", low[3:])
        return "ип " + words[0] + "".join(w[0] for w in words[1:3]) if words else low
    m = re.search(r"«(.+)»", low)
    return re.sub(r"[^а-яa-z0-9]", "", m[1] if m else low)


def _parties(paras: list[str]) -> list[dict]:
    text = " ".join(paras[:25])[:5000]
    out, pos = [], 0
    for m in _ROLE.finditer(text):
        role = m["role"] or m["role2"]
        if role.lower().startswith(("договор", "сторон", "соглашен", "контракт", "закон", "вместе")):
            continue
        seg = text[pos:m.start()]
        pos = m.end()
        cut = list(re.finditer(r"с\s+(?:одной|другой)\s+стороны\W*(?:и\s+)?", seg))
        if cut:
            seg = seg[cut[-1].end():]
        orgs = _orgs(seg)
        if orgs:
            name = orgs[-1] if (out and not cut) else orgs[0]
        else:
            name = re.sub(r"^\W*(?:и\s+)?", "", seg).split(",")[0].strip()[-80:]
            if not re.search(r"[А-ЯЁ]\w+", name) or "_" in name:
                continue
        out.append({"name": name, "role": role[:1].upper() + role[1:].lower()})
        if len(out) == 4:
            break
    if len(out) < 2:
        seen = {party_key(p["name"]) for p in out}
        for n in _orgs(text):
            if party_key(n) not in seen and len(out) < 2:
                seen.add(party_key(n))
                out.append({"name": n, "role": ""})
    return out


# ---------------------------------------------------------------- срок действия

_BEFORE_END = re.compile(r"(?:\bпо|\bдо|не\s+позднее|включительно\s+до)\s*(?:\d{1,2}[:.]\d\d\s*(?:час\w*|ч\.?)?\s*)?[\s«\"“„]*$", re.I)
_BEFORE_START = re.compile(r"(?:\bс|\bсо|начиная\s+с)\s*[\s«\"“„]*$", re.I)
_DUR_LEAD = re.compile(r"(?:в\s+течени[еи]|сроком(?:\s+действия)?(?:\s+на)?|на\s+срок|срок\w*\s+(?:в|на)|"
                       r"\bна|[-–—:]|составляет|действует|действителен)\s*$", re.I)
_ON_YEAR = re.compile(r"\bна\s+(20\d\d)\s+(?:календарный\s+)?год\b", re.I)
_INDEF = re.compile(r"до\s+(?:момента\s+|даты\s+)?(?:его\s+)?расторжения|бессрочн|неопредел[её]нн\w+\s+срок|без\s+ограничени\w+\s+срока", re.I)
_UNTIL_DONE = re.compile(r"до\s+(?:момента\s+)?(?:полного|надлежащего|окончательного)?\s*(?:и\s+надлежащего\s+)?"
                         r"(?:исполнени|выполнени|завершени)", re.I)

_SUBJ = re.compile(
    r"\b(?:договор|контракт)\b(?:\s*№\s*\S+)?[^;]{0,170}?(?:вступа\w+\s+в\s+(?:законную\s+)?силу|действует|"
    r"действителен|заключ[её]н\w*\s+(?:сроком|на)\b|имеет\s+силу)", re.I)
_SPAN = re.compile(
    r"\bсрок\w*\s+(?:действия|окончания\s+действия)\s+(?:(?:настоящего|данного|указанного)\s+)?"
    r"(?:договора|контракта)\b[^;]{0,120}?"
    r"(?=[:–—]|\s-\s|\s(?:с|со|до|по|на|в\s+течение|составляет|установ\w+|продл\w+|определ\w+)\b)", re.I)
_SPAN_BAD = re.compile(r"(?:прекращени\w+|истечени\w+|окончани\w+|всего|течение|после|период\w*|в\s+пределах)\s+$", re.I)
_LEAD = re.compile(r"^\W*[\d.]*\W*(?:срок\s+действия\s*[:–—-]|(?:вступает\s+в\s+силу|действует)\b)", re.I)
_BAD = re.compile(r"конфиденциал|доверенност|персональн|гаранти|заверени|обязательство,|лиценз|\bвиз[аыу]\b", re.I)
_AUTO = re.compile(r"пролонг|продл[еёи]", re.I)


def parse_term(window: str) -> Term:
    """Срок из фрагмента, начинающегося с упоминания договора."""
    t = Term()
    prev = None
    for s, e, d in find_dates(window):
        before = window[:s]
        if _BEFORE_END.search(before):
            t.end = d
        elif t.end is None and prev and re.fullmatch(r"\s*(?:г\w*\.?)?\s*[-–—]\s*", window[prev:s]):
            t.end = d
        elif t.start is None and (_BEFORE_START.search(before) or re.search(r"в\s+силу\s*[«\"]*$", before)):
            t.start = d
        prev = e
        if t.end:
            break
    year = _ON_YEAR.search(window)
    if not t.end and year:
        t.end = date(int(year[1]), 12, 31)
    dur = None
    for m in DURATION.finditer(window):
        if _DUR_LEAD.search(window[:m.start()]):
            dur = duration_of(m)
            break
    # «…, а в части расчётов — до полного исполнения» не отменяет даты
    if t.end:
        t.kind = "date"
    elif dur and not _AUTO.search(window[:window.find(m[0])]):
        t.kind, t.duration = "duration", dur
    elif _INDEF.search(window):
        t.kind = "indefinite"
    elif _UNTIL_DONE.search(window):
        t.kind = "open"
    return t


def _quote(p: str, limit: int = 420) -> str:
    return p if len(p) <= limit else p[:limit].rsplit(" ", 1)[0] + " …"


def _is_annex_heading(p: str) -> bool:
    return bool(re.match(r"^\W*приложение\s*(?:№\s*\d+|\d+|№)?\s*(?:$|к\s|\()", p, re.I)) and len(p) < 250


def find_term(paras: list[str]) -> Term:
    best, best_score = Term(), 0
    for i, p in enumerate(paras):
        if i > 5 and _is_annex_heading(p):
            break  # в приложениях свои сроки и формы договоров с туристами
        text = p
        heading = i and re.search(r"срок\w*\s+(?:\S+\s+){0,3}действия|срок\s+договора|вступлени\w+\s+в\s+силу", paras[i - 1], re.I) \
            and len(paras[i - 1]) < 120
        cands = [(m.start(), 5) for m in _SUBJ.finditer(text)]
        cands += [(m.start(), 5) for m in _SPAN.finditer(text) if not _SPAN_BAD.search(text[:m.start()])]
        if _LEAD.match(text) or heading:
            cands.append((0, 3))
        for pos, score in cands:
            window = text[pos:pos + 700]
            t = parse_term(window)
            if t.kind == "unknown":
                continue
            score += {"date": 3, "duration": 2, "indefinite": 2, "open": 0}[t.kind]
            score += 2 if heading else 0
            score += 1 if re.search(r"настоящий\s+$", text[max(0, pos - 12):pos], re.I) else 0
            score -= 5 if _BAD.search(text[max(0, pos - 80):pos + 160]) else 0
            if score > best_score:
                t.quote = _quote(text[max(0, pos - 40):] if pos > 300 else text)
                best, best_score = t, score
    return best


def find_prolongation(paras: list[str]) -> Prolongation | None:
    for i, p in enumerate(paras):
        if i > 5 and _is_annex_heading(p):
            return None
        for m in _AUTO.finditer(p):
            ctx = p[max(0, m.start() - 350):m.end() + 350]
            near = p[max(0, m.start() - 60):m.end() + 60]
            if re.search(r"не\s+(?:подлежит|допускается|пролонг|продл|предусмотр)", near, re.I):
                continue
            if not re.search(r"договор|контракт|срок\w*\s+действия", ctx, re.I):
                continue
            if not re.search(r"автоматическ|тот\s+же\s+(?:срок|период)|на\s+(?:каждый\s+)?(?:следующ|последующ|очередн|аналогичн)"
                             r"|ни\s+одна\s+из\s+сторон|если\s+(?:\S+\s+){0,3}сторон\w*\s+не\s+(?:заяв|уведом|извест|изъяв)"
                             r"|ежегодно|считается\s+(?:продл|пролонг)", ctx, re.I):
                continue
            after = p[m.start():m.start() + 300]
            pr = Prolongation(quote=_quote(p[max(0, m.start() - 350):] if m.start() > 400 else p))
            pr.once = bool(re.search(r"однократно|один\s+раз|не\s+более\s+(?:одного|1)", ctx, re.I))
            pr.indefinite = bool(re.search(r"на\s+неопредел", after, re.I))
            for d in DURATION.finditer(after):
                lead = after[:d.start()].rstrip() + " "
                if re.search(r"\bна\s+(?:срок\s+(?:в\s+)?)?(?:(?:кажд\w+|следующ\w+|последующ\w+|очередн\w+|ещ[её])\s+)*$", lead, re.I):
                    pr.period = duration_of(d)
                    break
            n = re.search(r"(?:не\s+(?:позднее|менее|позже)|за)\s*(?:,?\s*чем\s*)?(?:за\s*)?(.{0,60}?)\s*до\s+(?:\S+\s+){0,2}?"
                          r"(?:окончани|истечени|прекращени|даты|дня|срока|конца)", ctx, re.I)
            if n:
                pr.notice = parse_duration(n[1])
            return pr
    return None


# ---------------------------------------------------------------- доп. соглашение

def _amendment_effect(doc: Doc, body: list[str], title: str) -> None:
    text_all = " ".join(body)
    if re.search(r"о\s+(?:досрочном\s+)?(?:расторжени|прекращени)", title, re.I):
        doc.terminates = True
    for p in body:
        m = re.search(r"расторгнуть\s+(?:\S+\s+){0,3}?договор|договор\w*[^.;]{0,120}?(?:считать|считается|признать|признаётся)?\s*(?:\S+\s+){0,3}?"
                      r"(?:расторгнут\w*|прекрати\w+\s+(?:сво[её]\s+)?действ|прекратившим|расторгается)|"
                      r"прекратить\s+действие\s+(?:\S+\s+){0,2}?договор", p, re.I)
        if m and not re.search(r"вправе|может\s+быть|в\s+случае|имеет\s+право", p[:m.end() + 40], re.I):
            doc.terminates = True
            for s, _, d in find_dates(p[m.start():]):
                if not re.search(r"\bот\s*[«\"]*$", p[m.start():][:s], re.I):
                    doc.terminated = d
                    break
            doc.new_end = Term("date", end=doc.terminated, quote=_quote(p))
            break
    if doc.terminates:
        return

    # 1. «слова „31 декабря 2025“ заменить словами „31 декабря 2026“»
    for p in body:
        m = re.search(r"замен", p, re.I)
        ds = find_dates(p)
        if m and re.search(r"слов|цифр|дат[ауы]|срок", p, re.I):
            tail = [d for s, _, d in ds if s > m.start()]
            head = [d for s, _, d in ds if s < m.start()]
            if tail and head and tail[0] != head[-1]:
                doc.new_end = Term("date", end=tail[0], quote=_quote(p))
                break
    # 2. «продлить срок действия договора до … / на 1 год»
    if not doc.new_end:
        for p in body:
            m = re.search(r"продл[еёи]\w*|пролонгир\w+", p, re.I)
            if not m or re.search(r"ни\s+одна\s+из\s+сторон|автоматическ", p, re.I):
                continue
            if not re.search(r"договор|контракт|срок\w*\s+действия", p[max(0, m.start() - 200):m.end() + 250], re.I):
                continue
            t = parse_term(p[m.start():m.start() + 500])
            if t.kind in ("date", "indefinite"):
                t.quote = _quote(p)
                doc.new_end = t
                break
            dm = next((d for d in DURATION.finditer(p, m.start())
                       if re.search(r"\b(?:на|сроком)\s+(?:срок\s+)?(?:ещ[её]\s+)?$", p[:d.start()].rstrip() + " ", re.I)), None)
            if dm:
                doc.new_end = Term("duration", duration=duration_of(dm), quote=_quote(p))
                break
    # 3. новая редакция пункта: «Настоящий договор … действует по …»
    if not doc.new_end:
        t = find_term(body)
        if t.kind != "unknown":
            doc.new_end = t

    # Срок самого соглашения
    m = None
    for p in body:
        m = re.search(r"соглашени\w*(?:(?!договор\w*\s+(?:вступа|действ)|контракт)[^;]){0,170}?(?:вступа\w+\s+в\s+силу|действует|распространяет)", p, re.I)
        if m:
            t = parse_term(p[m.start():m.start() + 500])
            t.quote = _quote(p)
            doc.own_term = t
            doc.follows_contract = bool(re.search(
                r"до\s+(?:окончани|истечени|прекращени)\w*\s+(?:срока\s+)?(?:действия\s+)?(?:\S+\s+){0,2}?договор"
                r"|(?:в\s+течение|на)\s+(?:всего\s+)?срока?\s+действия\s+(?:\S+\s+)?договор", p, re.I))
            break
    if doc.own_term.kind == "unknown" and re.search(r"неотъемлемой\s+частью", text_all, re.I):
        doc.follows_contract = True
    doc.prolongation = find_prolongation(body)


def _parent_ref(doc: Doc, text: str) -> tuple[int, int] | None:
    m = re.search(rf"(?:к|изменени\w+\s+в|расторгнуть|действия|продл\w+)\s+(?:(?!соглаш)[\w().-]+\s+){{0,4}}?(?:договор|контракт)\w*[^№.;]{{0,120}}?{_NO}{_NUM}?", text, re.I)
    if m and m["num"]:
        doc.parent_number = _clean_num(m["num"])
    else:
        m = re.search(r"\bк\s+(?:\w+\s+){0,3}?(?:договор|контракт)\w*[^№;]{0,80}?(?=\s(?:№\s*)?(?:б/?н\s*)?от\s)", text, re.I) or m
        if not m:
            return None
    tail = text[m.end():m.end() + 70]
    for s, e, d in find_dates(tail):
        if re.search(r"\bот\s*[«\"]*\s*$", tail[:s], re.I) or s < 3:
            doc.parent_date = d
            return m.start(), m.end() + e
    return m.span()


# ---------------------------------------------------------------- вход

def analyze(paras: list[str], filename: str = "") -> list[Doc]:
    """Основной документ и доп. соглашения, вшитые в тот же файл."""
    kind, idx = _classify(paras, filename)
    if kind == CONTRACT:
        cuts = [i for i, p in enumerate(paras) if i > idx + 10 and len(p) < 200
                and re.match(r"^\W*(?:доп(?:олнительное|\.)\s*соглашение)\s*(?:$|№|к\s)", p, re.I)]
        ends = cuts + [len(paras)]
        docs = [_one(paras[:ends[0]], CONTRACT, idx, filename)]
        for a, b in zip(cuts, ends[1:]):
            am = _one(paras[a:b], AMENDMENT, 0, "")
            am.embedded = True
            if am.date or am.new_end or am.terminated:  # пустая форма соглашения — не соглашение
                docs.append(am)
        return docs
    return [_one(paras, kind, idx, filename)]


def _one(paras: list[str], kind: str, idx: int, filename: str) -> Doc:
    doc = Doc(kind=kind)
    head = _header(paras[idx:])
    htext = " ".join(head)
    title = paras[idx]
    doc.title = _title(title, kind)
    if kind == OTHER:
        doc.title = _quote(title, 120)
        return doc
    doc.parties = _parties(paras[idx:])
    if kind == CONTRACT:
        m = re.search(rf"(?:договор|контракт)\w*[^№]{{0,200}}?{_NO}\s*{_NUM}", htext, re.I) \
            or re.search(rf"{_NO}{_NUM}", htext)
        doc.number = _clean_num(m["num"]) if m else ""
        ds = find_dates(htext)
        doc.date = ds[0][2] if ds else None
        doc.term = find_term(paras[idx:])
        doc.prolongation = find_prolongation(paras[idx:])
    else:
        m = re.search(rf"соглашени\w*(?:\s+об?\s+(?:(?!к\b)[\w]+\s+){{1,6}}?)?\s*{_NO}{_NUM}", htext, re.I)
        doc.number = _clean_num(m["num"]) if m else ""
        lead = " ".join(paras[idx:idx + 14])[:3000]
        span = _parent_ref(doc, lead)
        # Дата соглашения — первая в шапке, кроме даты договора
        for s, e, d in find_dates(htext):
            if not (span and span[0] <= s < span[1]):
                doc.date = d
                break
        body = paras[idx + 1:] if len(title) < 400 else paras[idx:]
        _amendment_effect(doc, body, " ".join(head[:4]))
    if not doc.date:
        doc.warnings.append("Дата документа не заполнена" if has_blank_date(htext) else "Дата документа не найдена")
    if not doc.number:
        doc.warnings.append("Номер не заполнен" if re.search(r"№\s*_", htext) else "Номер не найден")
    return doc


def _title(p: str, kind: str) -> str:
    if kind == AMENDMENT:
        return "Дополнительное соглашение"
    t = re.split(r"\s*(?:№|\bот\s|\bг\.\s|именуем)", p, maxsplit=1)[0].strip(" «»\"_,.")
    t = t[:90] or "Договор"
    return t[:1].upper() + t[1:].lower() if t.isupper() else t


def resolve_term(term: Term, signed: date | None) -> tuple[date | None, date | None, bool]:
    """(начало, окончание, рассчитано ли окончание от даты)."""
    start = term.start or signed
    if term.kind == "duration" and start:
        return start, add_duration(start, term.duration), True
    return start, term.end, False
