import io
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import date

import pytest
from openpyxl import load_workbook

from dogovor import export, registry
from dogovor.server import AppState, make_server
from helpers import amendment, contract, docx, rtf

TODAY = date(2026, 1, 10)
YEAR = "3.1. Договор действует до 31.12.2025."


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "договоры"
    docx(f / "Ромашка" / "Договор 15.docx", contract(YEAR))
    docx(f / "Ромашка" / "ДС 1.docx", amendment("1. Продлить срок действия договора до 20.01.2026.", num="1", date="20.12.2025"))
    docx(f / "Ромашка" / "ДС 2.docx", amendment("1. Продлить срок действия договора на 1 год.", num="2", date="05.01.2026"))
    docx(f / "Лютик.docx", contract(YEAR, num="16/2025", other="ОАО «Лютик»"))
    docx(f / "Клён.docx", contract("3.1. Договор действует до 31.12.2024. Договор считается продлённым на следующий календарный год, если ни одна из сторон не заявит о прекращении за 30 дней до окончания срока.", num="17", other="ЧУП «Клён»"))
    rtf(f / "Дуб.rtf", contract("3.1. Договор действует бессрочно.", num="18", other="ООО «Дуб»"))
    docx(f / "ДС чужое.docx", amendment("1. Продлить срок действия договора до 31.12.2027.", parent="№ 999 от 01.01.2020", other="ООО «Никто»"))
    docx(f / "=письмо.docx", ["Уважаемые коллеги!", "Направляем вам информацию о предстоящем мероприятии."])
    (f / "битый.docx").write_bytes(b"PK\x03\x04garbage")
    (f / "~$Договор 15.docx").write_bytes(b"lock")
    return f


def make(folder, **kw):
    return registry.build(*registry.scan(folder), today=TODAY, **kw)


def by(reg, part):
    return next(c for c in reg["contracts"] if part in c["counterparty"])


def test_registry(folder):
    reg = make(folder)
    r = by(reg, "Ромашка")
    assert (r["base_end"], r["end"], r["status"]) == ("2025-12-31", "2027-01-20", "active")
    assert [(a["number"], a["result_end"]) for a in r["amendments"]] == [("1", "2026-01-20"), ("2", "2027-01-20")]
    assert r["source"] == "Доп. соглашение № 2"
    assert (by(reg, "Лютик")["status"], by(reg, "Лютик")["days"]) == ("expired", -10)
    k = by(reg, "Клён")
    assert (k["end"], k["source"], k["prolongation"]["deadline"]) == ("2026-12-31", "Автопродление", "2026-12-01")
    assert by(reg, "Дуб")["status"] == "open"
    assert reg["own"] == "альфатур"
    assert [o["parent_number"] for o in reg["orphans"]] == ["999"]
    assert {u["file"] for u in reg["unread"]} == {"=письмо.docx", "битый.docx"}


def test_threshold_and_overrides(folder):
    ov = {"Лютик.docx": {"end": "2026-02-20", "note": "письмо"}, "Ромашка/ДС 2.docx": {"link": "none"}, "ДС чужое.docx": {"link": "Лютик.docx"}}
    reg = make(folder, threshold=60, overrides=ov)
    assert (by(reg, "Лютик")["status"], by(reg, "Лютик")["source"], by(reg, "Лютик")["note"]) == ("expiring", "Указано вручную", "письмо")
    assert len(by(reg, "Лютик")["amendments"]) == 1
    assert by(reg, "Ромашка")["end"] == "2026-01-20"
    assert [o["id"] for o in reg["orphans"]] == ["Ромашка/ДС 2.docx"]


def test_same_number_different_counterparty(tmp_path):
    docx(tmp_path / "a.docx", contract(YEAR, num="1", other="ООО «Ромашка»"))
    docx(tmp_path / "b.docx", contract(YEAR, num="1", other="ООО «Лютик»"))
    docx(tmp_path / "c.docx", amendment("1. Продлить срок действия договора до 31.12.2026.", parent="№ 1 от 15.01.2025", other="ООО «Лютик»"))
    reg = make(tmp_path)
    assert by(reg, "Лютик")["end"] == "2026-12-31" and by(reg, "Ромашка")["end"] == "2025-12-31"


def test_termination(tmp_path):
    docx(tmp_path / "a.docx", contract("3.1. Договор действует до 31.12.2026."))
    docx(tmp_path / "b.docx", amendment("1. Расторгнуть Договор с 30.11.2025.", title="СОГЛАШЕНИЕ О РАСТОРЖЕНИИ"))
    [c] = make(tmp_path)["contracts"]
    assert (c["status"], c["end"]) == ("terminated", "2025-11-30")


def test_unfilled_contract_links_by_parties(tmp_path):
    docx(tmp_path / "a.docx", contract(YEAR, num="_______", date="«___» _____________ 202__ г."))
    docx(tmp_path / "b.docx", amendment("1. Продлить срок действия договора до 31.12.2026."))
    [c] = make(tmp_path)["contracts"]
    assert c["end"] == "2026-12-31" and not c["amendments"][0]["sure"]


def test_embedded_amendment(tmp_path):
    docx(tmp_path / "a.docx", contract(YEAR) + amendment("1. Продлить срок действия договора до 31.12.2026."))
    [c] = make(tmp_path)["contracts"]
    assert c["end"] == "2026-12-31" and c["amendments"][0]["embedded"]


def test_exports(folder):
    reg = make(folder)
    wb = load_workbook(io.BytesIO(export.to_xlsx(reg)))
    assert wb.sheetnames == ["Реестр", "Доп. соглашения", "Не распознано"]
    assert wb["Реестр"].max_row == 5 and wb["Реестр"]["G2"].number_format == "DD.MM.YYYY"
    assert all(c.data_type != "f" for ws in wb for row in ws for c in row)
    reg["contracts"][0]["note"] = "</script><script>alert(1)"
    html = export.to_html(reg).decode()
    assert "</script><script>alert" not in html and "/*BOOT*/" not in html


def test_server(folder, tmp_path):
    state = AppState(tmp_path / "s.json")
    srv, token = make_server(state)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"

    def call(path, body=None, tok=token, host=None):
        h = {"X-Token": tok}
        if host:
            h["Host"] = host
        req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None, h)
        with urllib.request.urlopen(req) as r:
            return r.read()

    assert "Реестр договоров" in call("/").decode()
    for kw in ({"tok": "x"}, {"host": "evil.example"}):
        with pytest.raises(urllib.error.HTTPError) as e:
            call("/api/state", **kw)
        assert e.value.code == 403
    with pytest.raises(urllib.error.HTTPError) as e:
        call("/api/scan", {"folder": str(tmp_path / "нет")})
    assert e.value.code == 400
    call("/api/scan", {"folder": str(folder)})
    for _ in range(100):
        s = json.loads(call("/api/state"))
        if not s["progress"]["running"]:
            break
        time.sleep(0.05)
    assert len(s["registry"]["contracts"]) == 4
    call("/api/override", {"id": "Лютик.docx", "end": "2030-01-01"})
    assert call("/api/export.xlsx")[:2] == b"PK"
    srv.shutdown()
    again = AppState(tmp_path / "s.json")
    assert again.settings["overrides"][str(folder.resolve())]["Лютик.docx"]["end"] == "2030-01-01"
