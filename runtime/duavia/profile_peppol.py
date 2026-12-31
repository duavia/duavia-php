import re
from decimal import Decimal, ROUND_HALF_UP, localcontext

from .profile_xml import Document, calendar_day, tag
from .shape import require

NAMESPACES = {
    "": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
CUSTOMIZATION = "urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0"
PROCESS = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"
COUNTRIES = set("AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split())
REQUIRED = ("invoiceId", "issueDate", "dueDate", "currency", "buyerReference",
            "sellerEndpoint", "sellerScheme", "sellerName", "sellerCountry", "sellerVatId",
            "buyerEndpoint", "buyerScheme", "buyerName", "buyerCountry",
            "lineId", "itemName", "quantity", "unitCode", "unitPrice", "vatRate")
FIELDS = REQUIRED + ("sellerStreet", "sellerCity", "sellerPostcode", "buyerStreet", "buyerCity", "buyerPostcode",
                     "buyerVatId", "netAmount", "vatAmount", "payableAmount")
SCALES = dict(quantity=6, unitPrice=6, vatRate=4, netAmount=2, vatAmount=2, payableAmount=2)
CENT = Decimal("0.01")


def basic(name, text, **kwargs):
    return tag("cbc:" + name, text, **kwargs)


def group(name, *parts, **kwargs):
    return tag("cac:" + name, *parts, **kwargs)


def amount(name, field):
    return basic(name, "$" + field, currencyID="$currency")


TAX_SCHEME = group("TaxScheme", basic("ID", "VAT"))


def party(side, name):
    key = "$" + side
    address = group("PostalAddress",
                    basic("StreetName", key + "Street", when=side + "Street"),
                    basic("CityName", key + "City", when=side + "City"),
                    basic("PostalZone", key + "Postcode", when=side + "Postcode"),
                    group("Country", basic("IdentificationCode", key + "Country")))
    tax = group("PartyTaxScheme", basic("CompanyID", key + "VatId"), TAX_SCHEME,
                when="buyerVatId" if side == "buyer" else None)
    return group(name, group("Party", basic("EndpointID", key + "Endpoint", schemeID=key + "Scheme"),
                             address, tax, group("PartyLegalEntity", basic("RegistrationName", key + "Name"))))


def category(name):
    return group(name, basic("ID", "S"), basic("Percent", "$vatRate"), TAX_SCHEME)


TAX = group("TaxTotal", amount("TaxAmount", "vatAmount"),
            group("TaxSubtotal", amount("TaxableAmount", "netAmount"), amount("TaxAmount", "vatAmount"),
                  category("TaxCategory")))
TOTAL = group("LegalMonetaryTotal", amount("LineExtensionAmount", "netAmount"),
              amount("TaxExclusiveAmount", "netAmount"), amount("TaxInclusiveAmount", "payableAmount"),
              amount("PayableAmount", "payableAmount"))
LINE = group("InvoiceLine", basic("ID", "$lineId"),
             basic("InvoicedQuantity", "$quantity", unitCode="$unitCode"), amount("LineExtensionAmount", "netAmount"),
             group("Item", basic("Name", "$itemName"), category("ClassifiedTaxCategory")),
             group("Price", amount("PriceAmount", "unitPrice")))
INVOICE = tag("Invoice", basic("CustomizationID", CUSTOMIZATION), basic("ProfileID", PROCESS),
              basic("ID", "$invoiceId"), basic("IssueDate", "$issueDate"), basic("DueDate", "$dueDate"),
              basic("InvoiceTypeCode", "380"), basic("DocumentCurrencyCode", "$currency"),
              basic("BuyerReference", "$buyerReference"),
              party("seller", "AccountingSupplierParty"), party("buyer", "AccountingCustomerParty"), TAX, TOTAL, LINE)
DOCUMENT = Document(INVOICE, NAMESPACES, SCALES)


def check_party(values, side):
    scheme, endpoint = values[side + "Scheme"], values[side + "Endpoint"]
    country = values[side + "Country"]
    require(country in COUNTRIES, "profile-country")
    if scheme == "0088":
        require(re.fullmatch("[0-9]{13}", endpoint), "profile-gln")
        total = sum(int(char) * (3 if i % 2 else 1) for i, char in enumerate(endpoint))
        require(total % 10 == 0, "profile-gln")
    else:
        require(scheme == "9947" and country == "RO" and re.fullmatch("RO[0-9]{2,10}", endpoint), "profile-endpoint")
    vat = values.get(side + "VatId")
    if vat is not None:
        require(re.fullmatch("[A-Z]{2}[A-Z0-9]{2,14}", vat) and vat[:2] in (COUNTRIES - {"GR"}) | {"EL"},
                "profile-vat-id")
        if vat.startswith("RO"):
            require(re.fullmatch("RO[0-9]{2,10}", vat), "profile-vat-id")


def totals(values):
    quantity, price, rate = (Decimal(values[k]) for k in ("quantity", "unitPrice", "vatRate"))
    require(quantity > 0 and price > 0 and 0 < rate <= 100, "profile-line")
    with localcontext() as context:
        context.prec = 64
        net = (quantity * price).quantize(CENT, rounding=ROUND_HALF_UP)
        vat = (net * rate / 100).quantize(CENT, rounding=ROUND_HALF_UP)
        require(net > 0 and net + vat < 10**18, "profile-amount")
        for field, value in (("netAmount", net), ("vatAmount", vat), ("payableAmount", net + vat)):
            require(field not in values or Decimal(values[field]) == value, "profile-total")
            values[field] = format(value, ".2f")


def checked(data):
    values = DOCUMENT.prepare(data, FIELDS, REQUIRED)
    require(calendar_day(values["issueDate"]) <= calendar_day(values["dueDate"]), "profile-date")
    require(values["currency"] in ("EUR", "RON"), "profile-currency")
    require(values["unitCode"] in ("C62", "HUR", "KGM", "DAY"), "profile-unit")
    check_party(values, "seller")
    check_party(values, "buyer")
    totals(values)
    return values


def encode(data):
    return DOCUMENT.write(checked(data))


def decode(raw):
    return checked(DOCUMENT.read(raw))


PROFILES = {"peppol": dict(label="Peppol BIS Billing 3 · UBL Invoice 380", media="application/xml", model=DOCUMENT,
                           fields=FIELDS, required=REQUIRED, encode=encode, decode=decode)}
