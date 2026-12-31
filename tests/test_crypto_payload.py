import base64
import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

import pytest

from facturacao import crypto
from facturacao.payload import IssuedDocument, Software, build_document, build_register_request, signature_payload
from facturacao.tax import Line, calculate_document


@pytest.fixture(scope="module")
def keys():
    return {"issuer": crypto.generate_keypair(2048), "producer": crypto.generate_keypair(2048), "classic": crypto.generate_keypair(1024)}


def test_hash_tem_172_caracteres_e_cadeia_verifica(keys):
    priv, pub = keys["classic"]
    h1 = crypto.sign_hash(priv, "2026-12-16", "2026-12-16T10:00:00", "FT AGT2026/1", D("114000"))
    assert len(h1) == 172 and "\n" not in h1
    assert crypto.verify_hash(pub, h1, "2026-12-16", "2026-12-16T10:00:00", "FT AGT2026/1", D("114000"))
    h2 = crypto.sign_hash(priv, "2026-12-16", "2026-12-16T10:05:00", "FT AGT2026/2", D("50"), h1)
    assert crypto.verify_hash(pub, h2, "2026-12-16", "2026-12-16T10:05:00", "FT AGT2026/2", D("50"), h1)
    # alterar o total ou o hash anterior invalida a assinatura
    assert not crypto.verify_hash(pub, h2, "2026-12-16", "2026-12-16T10:05:00", "FT AGT2026/2", D("51"), h1)
    assert not crypto.verify_hash(pub, h2, "2026-12-16", "2026-12-16T10:05:00", "FT AGT2026/2", D("50"), "outro")


def test_mensagem_do_hash_como_no_exemplo_do_diploma():
    assert crypto.hash_message("2018-05-18", "2018-05-18T11:22:19", "FAC 001/18", "53") == "2018-05-18;2018-05-18T11:22:19;FAC 001/18;53.00;"


def test_hash_control_posicoes_1_11_21_31():
    s = "".join(chr(65 + i % 26) for i in range(40))
    assert crypto.hash_control(s) == s[0] + s[10] + s[20] + s[30]
    assert crypto.print_line(s, "0000").endswith("Processado por programa validado n.º 0000/AGT")


def test_jws_assina_e_verifica(keys):
    priv, pub = keys["issuer"]
    token = crypto.jws_sign(priv, {"a": 1, "nome": "Açúcar"})
    assert crypto.jws_verify(pub, token) == {"a": 1, "nome": "Açúcar"}
    h, b, s = token.split(".")
    assert crypto.jws_verify(pub, f"{h}.{b}x.{s}") is None
    assert crypto.jws_verify(keys["producer"][1], token) is None


def _doc(kind="FT", **kw):
    totals = calculate_document([Line("Arroz 25kg", D("10"), D("8500"), product_code="ARR1"),
                                 Line("Transporte", D("1"), D("15000"), is_service=True, product_code="TR1")])
    base = dict(document_no="FT AGT2026/1", document_type=kind, document_date="2026-12-16",
                system_entry_date="2026-12-16T10:00:00", tax_registration_number="5000000000",
                company_name="Empresa Teste, Lda", totals=totals)
    base.update(kw)
    return IssuedDocument(**base)


def test_documento_factura(keys):
    d = build_document(_doc(), keys["issuer"][0])
    assert d["documentTotals"] == {"taxPayable": 14000.0, "netTotal": 100000.0, "grossTotal": 114000.0}
    assert [l["lineNumber"] for l in d["lines"]] == [1, 2]
    l1 = d["lines"][0]
    assert l1["creditAmount"] == 85000.0 and "debitAmount" not in l1
    assert l1["taxes"][0] == {"taxType": "IVA", "taxCountryRegion": "AO", "taxPercentage": 14.0, "taxContribution": 11900.0, "taxCode": "NOR"}
    assert d["customerTaxID"] == "999999999" and d["customerCountry"] == "AO"
    # a assinatura cobre exactamente os campos do diploma
    payload = crypto.jws_verify(keys["issuer"][1], d["jwsDocumentSignature"])
    assert list(payload) == ["documentNo", "taxRegistrationNumber", "documentType", "documentDate", "customerTaxID", "customerCountry", "companyName", "documentTotals"]
    assert payload == json.loads(json.dumps(signature_payload(_doc())))


def test_nota_de_credito_usa_debito_e_referencia(keys):
    with pytest.raises(ValueError):
        build_document(_doc("NC", document_no="NC AGT2026/1"), keys["issuer"][0])
    d = build_document(_doc("NC", document_no="NC AGT2026/1", reference_no="FT AGT2026/1", reference_reason="Devolução"), keys["issuer"][0])
    l = d["lines"][0]
    assert "debitAmount" in l and "creditAmount" not in l
    assert l["referenceInfo"] == {"reference": "FT AGT2026/1", "reason": "Devolução"}


def test_isencao_leva_codigo_e_taxa_zero(keys):
    totals = calculate_document([Line("Isento", D("1"), D("100"), tax_percentage=D("0"), tax_exemption_code="M00")])
    d = build_document(_doc(totals=totals), keys["issuer"][0])
    assert d["lines"][0]["taxes"][0]["taxCode"] == "ISE" and d["lines"][0]["taxes"][0]["taxExemptionCode"] == "M00"


def test_retencao_so_aparece_quando_existe(keys):
    assert "withholdingTaxList" not in build_document(_doc(), keys["issuer"][0])
    totals = calculate_document([Line("Serviço", D("2"), D("100000"), is_service=True)], withholding_rate=D("6.5"))
    d = build_document(_doc(totals=totals, withholding_description="6,5%"), keys["issuer"][0])
    assert d["withholdingTaxList"] == [{"withholdingTaxType": "II", "withholdingTaxDescription": "6,5%", "withholdingTaxAmount": 13000.0}]


def test_recibo_sem_linhas_com_paymentReceipt(keys):
    from facturacao.tax import Totals
    t = Totals([], D("100000.00"), D("14000.00"), D("114000.00"), D("0.00"), D("114000.00"))
    with pytest.raises(ValueError):
        build_document(_doc("RC", document_no="RC AGT2026/1", totals=t), keys["issuer"][0])
    d = build_document(_doc("RC", document_no="RC AGT2026/1", totals=t,
                            sources=[{"originating_no": "FT AGT2026/1", "document_date": "2026-12-16", "net": D("100000")}]),
                       keys["issuer"][0])
    assert "lines" not in d
    assert d["paymentReceipt"]["sourceDocuments"] == [{"lineNo": 1, "sourceDocumentID": {"originatingON": "FT AGT2026/1", "documentDate": "2026-12-16"}, "creditAmount": 100000.0}]
    assert d["documentTotals"]["grossTotal"] == 114000.0


def test_pedido_registarFactura(keys):
    docs = [build_document(_doc(), keys["issuer"][0])]
    sw = Software("MeuFact", "1.0.0", "FE/000/AGT/2026")
    now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone(timedelta(hours=1)))
    req = build_register_request("5000000000", docs, sw, keys["producer"][0], now)
    assert req["schemaVersion"] == "1.0" and req["numberOfEntries"] == 1
    assert uuid.UUID(req["submissionGUID"]).version == 4
    assert req["submissionTimeStamp"] == "2026-12-16T10:00:00+01:00"
    detail = crypto.jws_verify(keys["producer"][1], req["softwareInfo"]["jwsSoftwareSignature"])
    assert detail == req["softwareInfo"]["softwareInfoDetail"]
    json.dumps(req)    # tem de ser serializável


def test_limite_de_30_documentos(keys):
    d = build_document(_doc(), keys["issuer"][0])
    sw = Software("MeuFact", "1.0.0", "FE/000/AGT/2026")
    build_register_request("5000000000", [d] * 30, sw, keys["producer"][0])
    for n in (0, 31):
        with pytest.raises(ValueError):
            build_register_request("5000000000", [d] * n, sw, keys["producer"][0])
