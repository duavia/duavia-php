def contact(label, path, fields, required, update="PATCH", auth="Bearer"):
    return dict(label=label, fields=fields.split(), auth=auth, operations={
        "create": dict(method="POST", path=path, required=required.split()),
        "update": dict(method=update, path=path + "/{id}", required=[]),
    })


CATALOG = {
    "salesforce": contact("Salesforce · Contact", "/services/data/v64.0/sobjects/Contact",
                          "FirstName LastName Email Phone MobilePhone Title Department MailingStreet MailingCity "
                          "MailingState MailingPostalCode MailingCountry Description", "LastName"),
    "hubspot": contact("HubSpot · Contacts", "/crm/objects/2026-09/contacts",
                       "properties.firstname properties.lastname properties.email properties.company properties.phone "
                       "properties.mobilephone properties.jobtitle properties.address properties.city properties.country "
                       "properties.zip properties.website properties.hs_legal_basis", "properties.email"),
    "woocommerce": contact("WooCommerce · Customers", "/wp-json/wc/v3/customers",
                            "email first_name last_name billing.first_name billing.last_name billing.address_1 "
                            "billing.address_2 billing.company billing.phone billing.city billing.state billing.postcode "
                            "billing.country shipping.address_1 shipping.city shipping.country", "email", "PUT", "Basic"),
    "shopify": contact("Shopify · Customer", "/admin/api/2026-10/graphql.json",
                       "firstName lastName email phone locale note tags taxExempt", "email", "POST", "X-Shopify-Access-Token"),
    "sap": contact("SAP S/4HANA · Business Partner", "/sap/opu/odata/sap/API_BUSINESS_PARTNER/A_BusinessPartner",
                   "OrganizationBPName1 OrganizationBPName2 OrganizationBPName3 OrganizationBPName4 "
                   "SearchTerm1 SearchTerm2 BusinessPartnerIDByExtSystem BusinessPartnerGrouping AuthorizationGroup",
                   "OrganizationBPName1"),
}
CATALOG["shopify"]["operations"]["update"]["path"] = CATALOG["shopify"]["operations"]["create"]["path"]


def settings(key, operation):
    return CATALOG[key]["operations"][operation]
