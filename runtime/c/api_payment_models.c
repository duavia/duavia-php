#include "api.h"

static J tag(const char *name,J children){return O("name",txt(name),"children",children);}
static J scalar(const char *name,const char *value){return O("name",txt(name),"value",txt(value));}
static J optional(J element,const char *name){put(element,"when",txt(name));return element;}
static J attr(J element,const char *key,const char *value){put(element,"attrs",O(key,txt(value)));return element;}
static J account(const char *name,const char *field){return tag(name,A(tag("Id",A(scalar("IBAN",field)))));}
static J agent(const char *name,const char *field){return tag(name,A(tag("FinInstnId",A(scalar("BICFI",field)))));}

static J pain(void){
    J header=tag("GrpHdr",A(scalar("MsgId","$messageId"),scalar("CreDtTm","$createdAt"),scalar("NbOfTxs","1"),
        scalar("CtrlSum","$amount"),tag("InitgPty",A(scalar("Nm","$initiator")))));
    J transfer=tag("CdtTrfTxInf",A(
        tag("PmtId",A(optional(scalar("InstrId","$instructionId"),"instructionId"),scalar("EndToEndId","$endToEndId"))),
        tag("Amt",A(attr(scalar("InstdAmt","$amount"),"Ccy","$currency"))),
        optional(agent("CdtrAgt","$creditorBic"),"creditorBic"),
        tag("Cdtr",A(scalar("Nm","$creditorName"))),account("CdtrAcct","$creditorIban"),
        optional(tag("RmtInf",A(scalar("Ustrd","$remittance"))),"remittance")));
    J payment=tag("PmtInf",A(scalar("PmtInfId","$paymentId"),scalar("PmtMtd","TRF"),scalar("NbOfTxs","1"),
        scalar("CtrlSum","$amount"),tag("PmtTpInf",A(tag("SvcLvl",A(scalar("Cd","SEPA"))))),
        tag("ReqdExctnDt",A(scalar("Dt","$executionDate"))),tag("Dbtr",A(scalar("Nm","$debtorName"))),
        account("DbtrAcct","$debtorIban"),agent("DbtrAgt","$debtorBic"),scalar("ChrgBr","SLEV"),transfer));
    J model=tag("Document",A(tag("CstmrCdtTrfInitn",A(header,payment))));
    J need=apiWords("messageId createdAt initiator paymentId executionDate debtorName debtorIban debtorBic endToEndId currency amount creditorName creditorIban");
    return O("label",txt("ISO 20022 · pain.001.001.09 · EUR"),"standard",txt("isodoc"),"required",need,
        "fields",apiUnion(need,apiWords("instructionId creditorBic remittance")),"model",model,
        "spaces",O("",txt("urn:iso:std:iso:20022:tech:xsd:pain.001.001.09")),"scales",O("amount",integer(2)));
}

#define UBL "urn:oasis:names:specification:ubl:schema:xsd:"
#define group(name,...) tag("cac:" name,A(__VA_ARGS__))
#define basic(name,value) scalar("cbc:" name,value)

static J amount(const char *name,const char *field){
    return attr(scalar(fmt("cbc:%s",name),field),"currencyID","$currency");
}

static J scheme(void){return group("TaxScheme",basic("ID","VAT"));}
static J category(const char *name){
    return tag(fmt("cac:%s",name),A(basic("ID","S"),basic("Percent","$vatRate"),scheme()));
}

static J party(const char *side,const char *name){
    J address=group("PostalAddress",
        optional(basic("StreetName",fmt("$%sStreet",side)),fmt("%sStreet",side)),
        optional(basic("CityName",fmt("$%sCity",side)),fmt("%sCity",side)),
        optional(basic("PostalZone",fmt("$%sPostcode",side)),fmt("%sPostcode",side)),
        group("Country",basic("IdentificationCode",fmt("$%sCountry",side))));
    J vat=group("PartyTaxScheme",basic("CompanyID",fmt("$%sVatId",side)),scheme());
    if(eq(side,"buyer"))optional(vat,"buyerVatId");
    J endpoint=attr(basic("EndpointID",fmt("$%sEndpoint",side)),"schemeID",fmt("$%sScheme",side));
    J legal=group("PartyLegalEntity",basic("RegistrationName",fmt("$%sName",side)));
    return tag(fmt("cac:%s",name),A(group("Party",endpoint,address,vat,legal)));
}

static J peppol(void){
    J tax=group("TaxTotal",amount("TaxAmount","$vatAmount"),group("TaxSubtotal",amount("TaxableAmount","$netAmount"),
        amount("TaxAmount","$vatAmount"),category("TaxCategory")));
    J total=group("LegalMonetaryTotal",amount("LineExtensionAmount","$netAmount"),amount("TaxExclusiveAmount","$netAmount"),
        amount("TaxInclusiveAmount","$payableAmount"),amount("PayableAmount","$payableAmount"));
    J line=group("InvoiceLine",basic("ID","$lineId"),attr(basic("InvoicedQuantity","$quantity"),"unitCode","$unitCode"),
        amount("LineExtensionAmount","$netAmount"),group("Item",basic("Name","$itemName"),category("ClassifiedTaxCategory")),
        group("Price",amount("PriceAmount","$unitPrice")));
    J invoice=tag("Invoice",A(basic("CustomizationID","urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0"),
        basic("ProfileID","urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"),basic("ID","$invoiceId"),basic("IssueDate","$issueDate"),
        basic("DueDate","$dueDate"),basic("InvoiceTypeCode","380"),basic("DocumentCurrencyCode","$currency"),
        basic("BuyerReference","$buyerReference"),party("seller","AccountingSupplierParty"),party("buyer","AccountingCustomerParty"),tax,total,line));
    J need=apiWords("invoiceId issueDate dueDate currency buyerReference sellerEndpoint sellerScheme sellerName sellerCountry sellerVatId buyerEndpoint buyerScheme buyerName buyerCountry lineId itemName quantity unitCode unitPrice vatRate");
    J optionalKeys=apiWords("sellerStreet sellerCity sellerPostcode buyerStreet buyerCity buyerPostcode buyerVatId netAmount vatAmount payableAmount");
    J spaces=O("",txt(UBL "Invoice-2"),"cac",txt(UBL "CommonAggregateComponents-2"),"cbc",txt(UBL "CommonBasicComponents-2"));
    J scales=O("quantity",integer(6),"unitPrice",integer(6),"vatRate",integer(4),"netAmount",integer(2),"vatAmount",integer(2),"payableAmount",integer(2));
    return O("label",txt("Peppol BIS Billing 3 · UBL Invoice 380"),"standard",txt("peppoldoc"),"required",need,
        "fields",apiUnion(need,optionalKeys),"model",invoice,"spaces",spaces,"scales",scales);
}

J apiPaymentModels(void){return O("pain001",pain(),"peppol",peppol());}
