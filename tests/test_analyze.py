from datetime import date
from pathlib import Path

import pytest

from dogovor.analyze import AMENDMENT, CONTRACT, analyze, resolve_term
from dogovor.dates import find_dates
from dogovor.extract import read_paragraphs
from helpers import amendment, contract

ROOT = Path(__file__).parents[1]
D = date


@pytest.mark.parametrize("text,want", [
    ("«30» «12 » 202   5   г.", D(2025, 12, 30)),
    ("«30» « декабря » 202 5 года", D(2025, 12, 30)),
    ("31 декабря 2026 года", D(2026, 12, 31)),
    ("31.12.2026", D(2026, 12, 31)),
    ("01.02.26 г.", D(2026, 2, 1)),
    ("01.02.26", D(2026, 2, 1)),
    ("_05_ _мая_ 2025 г.", D(2025, 5, 5)),
    ("2026-03-04", D(2026, 3, 4)),
    ("до конца 2027 года", D(2027, 12, 31)),
])
def test_dates(text, want):
    assert [d for *_, d in find_dates(text)] == [want]


@pytest.mark.parametrize("text", ["«___» _____________ 202__ г.", "45.13.2025", "№ 193012864-26"])
def test_not_dates(text):
    assert find_dates(text) == []


@pytest.mark.parametrize("term,start,end", [
    ("3.1. Настоящий договор вступает в силу с момента подписания и действует по 31 декабря 2025 года включительно, а в части взаиморасчетов – до полного исполнения.", D(2025, 1, 15), D(2025, 12, 31)),
    ("3.1. Договор вступает в силу с «01» февраля 2025 г. и действует до «31» января 2026 г.", D(2025, 2, 1), D(2026, 1, 31)),
    ("3.1. Срок действия договора: с 01.03.2025 по 28.02.2026.", D(2025, 3, 1), D(2026, 2, 28)),
    ("3.1. Срок действия настоящего договора – с 01.03.2025 г. – 28.02.2026 г.", D(2025, 3, 1), D(2026, 2, 28)),
    ("3.1. Настоящий Договор заключен сроком на 1 (один) год и вступает в силу с даты подписания.", D(2025, 1, 15), D(2026, 1, 15)),
    ("3.1. Договор действует в течение 6 (шести) месяцев с момента подписания.", D(2025, 1, 15), D(2025, 7, 15)),
    ("3.1. Договор вступает в силу со дня подписания и действует три года.", D(2025, 1, 15), D(2028, 1, 15)),
    ("3.1. Договор заключен на 2025 год.", D(2025, 1, 15), D(2025, 12, 31)),
    ("Срок действия: до 31.12.2025", D(2025, 1, 15), D(2025, 12, 31)),
    ("3.1. Договор действует до конца 2025 года.", D(2025, 1, 15), D(2025, 12, 31)),
    ("3.1. Настоящий договор считается заключенным с даты подписания и действует до полного исполнения обязательств, но не позднее 30.06.2026.", D(2025, 1, 15), D(2026, 6, 30)),
])
def test_term(term, start, end):
    [d] = analyze(contract(term))
    s, e, _ = resolve_term(d.term, d.date)
    assert (s, e) == (start, end)


@pytest.mark.parametrize("term,kind", [
    ("3.1. Настоящий договор вступает в силу с момента подписания и действует бессрочно.", "indefinite"),
    ("3.1. Договор заключен на неопределенный срок.", "indefinite"),
    ("3.1. Договор вступает в силу с момента подписания и действует до полного исполнения Сторонами своих обязательств.", "open"),
    ("3.1. Договор вступает в силу с 01.01.2025 и действует до момента его расторжения.", "indefinite"),
    ("3.1. Стороны руководствуются законодательством.", "unknown"),
])
def test_term_kind(term, kind):
    assert analyze(contract(term))[0].term.kind == kind


def test_contract_fields():
    [d] = analyze(contract("3.1. Договор действует до 31.12.2025."))
    assert (d.kind, d.number, d.date, d.title) == (CONTRACT, "15/2025", D(2025, 1, 15), "Договор оказания услуг")
    assert [(p["name"], p["role"]) for p in d.parties] == [("ООО «Альфа Тур»", "Заказчик"), ("ООО «Ромашка»", "Исполнитель")]


def test_entrepreneur():
    [d] = analyze(contract("3.1. Договор действует до 31.12.2025.", other="Индивидуальный предприниматель Сидоров Пётр Ильич"))
    assert d.parties[1]["name"] == "ИП Сидоров Пётр Ильич"


def test_prolongation():
    [d] = analyze(contract("3.1. Договор действует до 31.12.2025. Если ни одна из сторон не позднее чем за 30 дней до окончания срока действия не заявит о расторжении, договор автоматически продлевается на следующий календарный год."))
    assert d.term.end == D(2025, 12, 31)
    assert d.prolongation.notice == (30, "d") and d.prolongation.period == (12, "m")
    [d] = analyze(contract("3.1. Договор действует до 31.12.2025 и не подлежит автоматической пролонгации."))
    assert d.prolongation is None


@pytest.mark.parametrize("body,end", [
    ("1. Продлить срок действия Договора № 15/2025 от 15.01.2025 до 31.12.2026.", D(2026, 12, 31)),
    ("1. Продлить действие договора по «31» декабря 2026 года включительно.", D(2026, 12, 31)),
    ("1. В пункте 3.1 слова «31 декабря 2025 года» заменить словами «31 декабря 2026 года».", D(2026, 12, 31)),
    ("1. Пролонгировать договор на 2026 год.", D(2026, 12, 31)),
    ("1. Установить срок действия договора по 31.12.2026.", D(2026, 12, 31)),
    (["1. Пункт 3.1 договора изложить в следующей редакции:", "«3.1. Настоящий договор вступает в силу с момента подписания и действует по 31.12.2026.»",
      "2. Настоящее соглашение вступает в силу с момента подписания."], D(2026, 12, 31)),
])
def test_amendment_extends(body, end):
    [d] = analyze(amendment(body))
    assert (d.kind, d.number, d.date, d.parent_number, d.parent_date) == (AMENDMENT, "1", D(2025, 12, 20), "15/2025", D(2025, 1, 15))
    assert d.new_end.end == end


def test_amendment_own_term_is_not_contract_term():
    [d] = analyze(amendment(["1. Увеличить стоимость услуг на 5%.", "2. Настоящее дополнительное соглашение вступает в силу с 01.01.2026 и действует до 31.03.2026."]))
    assert d.new_end is None
    assert (d.own_term.start, d.own_term.end) == (D(2026, 1, 1), D(2026, 3, 31))
    [d] = analyze(amendment(["1. Изменить реквизиты.", "2. Соглашение вступает в силу с момента подписания и действует до окончания срока действия Договора."]))
    assert d.new_end is None and d.follows_contract


def test_amendment_duration_and_termination():
    [d] = analyze(amendment("1. Продлить срок действия договора на 1 (один) год."))
    assert d.new_end.duration == (12, "m")
    [d] = analyze(amendment("1. Расторгнуть Договор № 15/2025 от 15.01.2025 с 31 октября 2025 г.", title="СОГЛАШЕНИЕ О РАСТОРЖЕНИИ"))
    assert d.kind == AMENDMENT and d.terminated == D(2025, 10, 31) and d.number == "1"


def test_one_line_amendment_title():
    ps = amendment("1. Продлить срок действия договора до 31.12.2026.")
    ps[:3] = ["Дополнительное соглашение № 2 от 10.01.2026 г. к договору поручения № 7-П от 01.02.2025 г."]
    [d] = analyze(ps)
    assert (d.number, d.date, d.parent_number, d.parent_date) == ("2", D(2026, 1, 10), "7-П", D(2025, 2, 1))


def _real(pattern):
    f = next(iter(ROOT.glob(pattern)), None)
    if not f:
        pytest.skip("образец договора убран из репозитория")
    return analyze(read_paragraphs(f), f.stem)


def test_real_docx():
    [d] = _real("*Ростинг*.docx")
    assert (d.number, d.date) == ("193012864-26", D(2025, 12, 30))
    assert (d.term.start, d.term.end) == (D(2025, 12, 30), D(2026, 12, 31))  # не 31.12.2027 из приложения № 3
    assert [p["name"] for p in d.parties] == ["ООО «РОСТИНГ»", "ООО «Сивью Трэвел»"]


def test_real_doc():
    [d] = _real("*вояж*.doc")
    assert (d.number, d.date, d.term.end) == ("", None, D(2025, 12, 31))
    assert "Дата документа не заполнена" in d.warnings and "Номер не заполнен" in d.warnings
    assert [p["name"] for p in d.parties] == ["ООО «Тайм Вояж»", "ООО «Сивью Трэвел»"]


def test_date_glued_to_preamble():
    ps = contract("3.1. Договор действует до 31.12.2025.")
    ps[1:3] = [ps[1] + " " + ps[2]]
    assert analyze(ps)[0].date == D(2025, 1, 15)


def test_certificate_date_is_not_contract_date():
    ps = contract("3.1. Договор действует до 31.12.2025.", date="«___» ________ 202__ г.")
    ps[2] = "ИП Сидоров Пётр Ильич, свидетельство от 01.02.2010, именуемый в дальнейшем Исполнитель, и ООО «Альфа», именуемое в дальнейшем Заказчик"
    assert analyze(ps)[0].date is None
