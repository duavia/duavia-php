import re
from datetime import datetime
from decimal import Decimal

from .profile_xml import Document, calendar_day, tag
from .shape import require

NAMESPACE = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
REQUIRED = ("messageId", "createdAt", "initiator", "paymentId", "executionDate", "debtorName",
            "debtorIban", "debtorBic", "endToEndId", "currency", "amount", "creditorName", "creditorIban")
FIELDS = REQUIRED + ("instructionId", "creditorBic", "remittance")
NUMERIC_BBAN = {"AT": 16, "BE": 12, "CZ": 20, "DE": 18, "DK": 14, "EE": 16, "ES": 20, "FI": 14,
                "HR": 17, "HU": 24, "IS": 22, "LT": 16, "NO": 11, "PL": 24, "PT": 21, "SE": 20,
                "SI": 15, "SK": 20}
BBAN = {
    **{key: "[0-9]{%d}" % size for key, size in NUMERIC_BBAN.items()},
    "BG": "[A-Z]{4}[0-9]{6}[A-Z0-9]{8}", "CY": "[0-9]{8}[A-Z0-9]{16}",
    "FR": "[0-9]{10}[A-Z0-9]{11}[0-9]{2}", "GR": "[0-9]{7}[A-Z0-9]{16}",
    "IE": "[A-Z]{4}[0-9]{14}", "IT": "[A-Z][0-9]{10}[A-Z0-9]{12}",
    "LI": "[0-9]{5}[A-Z0-9]{12}", "LU": "[0-9]{3}[A-Z0-9]{13}",
    "LV": "[A-Z]{4}[A-Z0-9]{13}", "MT": "[A-Z]{4}[0-9]{5}[A-Z0-9]{18}",
    "NL": "[A-Z]{4}[0-9]{10}", "RO": "[A-Z]{4}[A-Z0-9]{16}",
}


def account(name, field):
    return tag(name, tag("Id", tag("IBAN", "$" + field)))


def agent(name, field, optional=False):
    return tag(name, tag("FinInstnId", tag("BICFI", "$" + field)), when=field if optional else None)


HEADER = tag("GrpHdr",
             tag("MsgId", "$messageId"), tag("CreDtTm", "$createdAt"),
             tag("NbOfTxs", "1"), tag("CtrlSum", "$amount"),
             tag("InitgPty", tag("Nm", "$initiator")))
TRANSFER = tag("CdtTrfTxInf",
               tag("PmtId", tag("InstrId", "$instructionId", when="instructionId"), tag("EndToEndId", "$endToEndId")),
               tag("Amt", tag("InstdAmt", "$amount", Ccy="$currency")),
               agent("CdtrAgt", "creditorBic", optional=True),
               tag("Cdtr", tag("Nm", "$creditorName")),
               account("CdtrAcct", "creditorIban"),
               tag("RmtInf", tag("Ustrd", "$remittance"), when="remittance"))
PAYMENT = tag("PmtInf",
              tag("PmtInfId", "$paymentId"), tag("PmtMtd", "TRF"),
              tag("NbOfTxs", "1"), tag("CtrlSum", "$amount"),
              tag("PmtTpInf", tag("SvcLvl", tag("Cd", "SEPA"))),
              tag("ReqdExctnDt", tag("Dt", "$executionDate")),
              tag("Dbtr", tag("Nm", "$debtorName")),
              account("DbtrAcct", "debtorIban"), agent("DbtrAgt", "debtorBic"),
              tag("ChrgBr", "SLEV"), TRANSFER)
DOCUMENT = Document(tag("Document", tag("CstmrCdtTrfInitn", HEADER, PAYMENT)), {"": NAMESPACE}, {"amount": 2})


def iban(value):
    country = value[:2]
    require(country in BBAN and re.fullmatch("[0-9]{2}" + BBAN[country], value[2:]), "profile-iban")
    require(2 <= int(value[2:4]) <= 98, "profile-iban")
    digits = "".join(str(ord(c) - 55) if c.isalpha() else c for c in value[4:] + value[:4])
    require(int(digits) % 97 == 1, "profile-iban")


def checked(data):
    values = DOCUMENT.prepare(data, FIELDS, REQUIRED)
    require(values["currency"] == "EUR" and Decimal("0.01") <= Decimal(values["amount"]) <= Decimal("999999999.99"),
            "profile-transfer-amount")
    timestamp = values["createdAt"]
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?"
                         r"(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))", timestamp), "profile-datetime")
    created = datetime.fromisoformat(timestamp)
    require(calendar_day(values["executionDate"]) >= created.date(), "profile-date")
    for key in ("messageId", "paymentId", "instructionId", "endToEndId"):
        if key in values:
            value = values[key]
            require(len(value) <= 35 and not value.startswith("/") and not value.endswith("/") and "//" not in value,
                    "profile-payment-id")
    for key in ("initiator", "debtorName", "creditorName"):
        require(len(values[key]) <= 70, "profile-party")
    require(len(values.get("remittance", "")) <= 140, "profile-remittance")
    for key in ("debtorBic", "creditorBic"):
        if key in values:
            require(re.fullmatch("[A-Z0-9]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?", values[key]), "profile-bic")
    iban(values["debtorIban"])
    iban(values["creditorIban"])
    return values


def encode(data):
    return DOCUMENT.write(checked(data))


def decode(raw):
    return checked(DOCUMENT.read(raw))


PROFILES = {"pain001": dict(label="ISO 20022 · pain.001.001.09 · EUR", media="application/xml", model=DOCUMENT,
                            fields=FIELDS, required=REQUIRED, encode=encode, decode=decode)}
