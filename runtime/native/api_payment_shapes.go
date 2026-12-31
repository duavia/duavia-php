package main

import (
	"strings"
)

type apiElement struct {
	name, value, when string
	attrs             map[string]string
	children          []*apiElement
}

func apiTag(name string, children ...*apiElement) *apiElement {
	return &apiElement{name: name, children: children}
}
func apiScalar(name, value string) *apiElement { return &apiElement{name: name, value: value} }
func (e *apiElement) attr(key, value string) *apiElement {
	e.attrs = map[string]string{key: value}
	return e
}
func (e *apiElement) optional(field string) *apiElement { e.when = field; return e }
func (e *apiElement) qualified(spaces map[string]string) (string, string, string) {
	prefix, local, ok := strings.Cut(e.name, ":")
	if !ok {
		prefix, local = "", e.name
	}
	return prefix, local, spaces[prefix]
}

func (e *apiElement) shape(spaces map[string]string) M {
	prefix, local, namespace := e.qualified(spaces)
	xml := M{"name": local, "namespace": namespace}
	if prefix != "" {
		xml["prefix"] = prefix
	}
	describe := func(value string) M {
		if strings.HasPrefix(value, "$") {
			return M{"type": "string", "x-field": value[1:]}
		}
		return M{"const": value}
	}
	model := describe(e.value)
	if len(e.children) > 0 {
		children := M{}
		needed := []string{}
		for _, child := range e.children {
			children[child.name] = child.shape(spaces)
			if child.when == "" {
				needed = append(needed, child.name)
			}
		}
		model = apiObject(children, needed...)
	} else if e.attrs != nil {
		attrs := M{}
		for k, v := range e.attrs {
			attrs[k] = describe(v)
		}
		model["x-xml-attributes"] = attrs
	}
	model["xml"] = xml
	return model
}

type apiPayment struct {
	label, standard    string
	required, optional []string
	spaces             map[string]string
	scales             map[string]int
	root               *apiElement
}

var apiPayments = map[string]apiPayment{"pain001": apiPainModel(), "peppol": apiPeppolModel()}

func apiPainModel() apiPayment {
	tag, leaf := apiTag, apiScalar
	account := func(name, k string) *apiElement { return tag(name, tag("Id", leaf("IBAN", "$"+k))) }
	agent := func(name, k string) *apiElement { return tag(name, tag("FinInstnId", leaf("BICFI", "$"+k))) }
	header := tag("GrpHdr", leaf("MsgId", "$messageId"), leaf("CreDtTm", "$createdAt"), leaf("NbOfTxs", "1"),
		leaf("CtrlSum", "$amount"), tag("InitgPty", leaf("Nm", "$initiator")))
	transfer := tag("CdtTrfTxInf",
		tag("PmtId", leaf("InstrId", "$instructionId").optional("instructionId"), leaf("EndToEndId", "$endToEndId")),
		tag("Amt", leaf("InstdAmt", "$amount").attr("Ccy", "$currency")),
		agent("CdtrAgt", "creditorBic").optional("creditorBic"),
		tag("Cdtr", leaf("Nm", "$creditorName")), account("CdtrAcct", "creditorIban"),
		tag("RmtInf", leaf("Ustrd", "$remittance")).optional("remittance"))
	payment := tag("PmtInf", leaf("PmtInfId", "$paymentId"), leaf("PmtMtd", "TRF"), leaf("NbOfTxs", "1"),
		leaf("CtrlSum", "$amount"), tag("PmtTpInf", tag("SvcLvl", leaf("Cd", "SEPA"))),
		tag("ReqdExctnDt", leaf("Dt", "$executionDate")), tag("Dbtr", leaf("Nm", "$debtorName")),
		account("DbtrAcct", "debtorIban"), agent("DbtrAgt", "debtorBic"), leaf("ChrgBr", "SLEV"), transfer)
	return apiPayment{
		label: "ISO 20022 · pain.001.001.09 · EUR", standard: "isodoc",
		required: strings.Fields("messageId createdAt initiator paymentId executionDate debtorName debtorIban debtorBic endToEndId currency amount creditorName creditorIban"),
		optional: strings.Fields("instructionId creditorBic remittance"),
		spaces:   map[string]string{"": "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"},
		scales:   map[string]int{"amount": 2}, root: tag("Document", tag("CstmrCdtTrfInitn", header, payment)),
	}
}

func apiPeppolModel() apiPayment {
	const ns = "urn:oasis:names:specification:ubl:schema:xsd:"
	basic := func(name, value string) *apiElement { return apiScalar("cbc:"+name, value) }
	group := func(name string, items ...*apiElement) *apiElement { return apiTag("cac:"+name, items...) }
	amount := func(name, k string) *apiElement { return basic(name, "$"+k).attr("currencyID", "$currency") }
	scheme := group("TaxScheme", basic("ID", "VAT"))
	party := func(side, name string) *apiElement {
		prefix := "$" + side
		address := group("PostalAddress",
			basic("StreetName", prefix+"Street").optional(side+"Street"),
			basic("CityName", prefix+"City").optional(side+"City"),
			basic("PostalZone", prefix+"Postcode").optional(side+"Postcode"),
			group("Country", basic("IdentificationCode", prefix+"Country")))
		vat := group("PartyTaxScheme", basic("CompanyID", prefix+"VatId"), scheme)
		if side == "buyer" {
			vat.optional("buyerVatId")
		}
		return group(name, group("Party", basic("EndpointID", prefix+"Endpoint").attr("schemeID", prefix+"Scheme"),
			address, vat, group("PartyLegalEntity", basic("RegistrationName", prefix+"Name"))))
	}
	category := func(name string) *apiElement {
		return group(name, basic("ID", "S"), basic("Percent", "$vatRate"), scheme)
	}
	tax := group("TaxTotal", amount("TaxAmount", "vatAmount"), group("TaxSubtotal", amount("TaxableAmount", "netAmount"),
		amount("TaxAmount", "vatAmount"), category("TaxCategory")))
	total := group("LegalMonetaryTotal", amount("LineExtensionAmount", "netAmount"), amount("TaxExclusiveAmount", "netAmount"),
		amount("TaxInclusiveAmount", "payableAmount"), amount("PayableAmount", "payableAmount"))
	line := group("InvoiceLine", basic("ID", "$lineId"), basic("InvoicedQuantity", "$quantity").attr("unitCode", "$unitCode"),
		amount("LineExtensionAmount", "netAmount"), group("Item", basic("Name", "$itemName"), category("ClassifiedTaxCategory")),
		group("Price", amount("PriceAmount", "unitPrice")))
	invoice := apiTag("Invoice", basic("CustomizationID", "urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0"),
		basic("ProfileID", "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"),
		basic("ID", "$invoiceId"), basic("IssueDate", "$issueDate"), basic("DueDate", "$dueDate"),
		basic("InvoiceTypeCode", "380"), basic("DocumentCurrencyCode", "$currency"), basic("BuyerReference", "$buyerReference"),
		party("seller", "AccountingSupplierParty"), party("buyer", "AccountingCustomerParty"), tax, total, line)
	return apiPayment{
		label: "Peppol BIS Billing 3 · UBL Invoice 380", standard: "peppoldoc",
		required: strings.Fields("invoiceId issueDate dueDate currency buyerReference sellerEndpoint sellerScheme sellerName sellerCountry sellerVatId buyerEndpoint buyerScheme buyerName buyerCountry lineId itemName quantity unitCode unitPrice vatRate"),
		optional: strings.Fields("sellerStreet sellerCity sellerPostcode buyerStreet buyerCity buyerPostcode buyerVatId netAmount vatAmount payableAmount"),
		spaces:   map[string]string{"": ns + "Invoice-2", "cac": ns + "CommonAggregateComponents-2", "cbc": ns + "CommonBasicComponents-2"},
		scales:   map[string]int{"quantity": 6, "unitPrice": 6, "vatRate": 4, "netAmount": 2, "vatAmount": 2, "payableAmount": 2}, root: invoice,
	}
}
