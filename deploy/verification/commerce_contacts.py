from urllib.parse import quote, urlencode

from commerce_api import API, check
from duavia.connectors import remote_id


class Contact(API):
    def __init__(self, name, suffix):
        super().__init__(name)
        self.marker = 'DV' + suffix.upper()
        self.updated = 'OK' + suffix.upper()
        self.create = {'label': self.marker, 'basis': '', 'authority': ''}
        if name == 'sap':
            self.create.update(basis=self.cfg['grouping'], authority=self.cfg['authorization'])
        elif name != 'salesforce':
            self.marker = 'duavia-' + suffix + '@example.com'
            self.create['label'] = self.marker
            if name == 'hubspot':
                self.create['basis'] = 'Not applicable'
        self.fields, update = {
            'salesforce': ({'label': 'LastName'}, 'FirstName'),
            'shopify': ({'label': 'email'}, 'firstName'),
            'hubspot': ({'label': 'properties.email', 'basis': 'properties.hs_legal_basis'}, 'properties.firstname'),
            'woocommerce': ({'label': 'email'}, 'first_name'),
            'sap': ({'label': 'OrganizationBPName1', 'basis': 'BusinessPartnerGrouping',
                     'authority': 'AuthorizationGroup'}, 'SearchTerm1'),
        }[name]
        self.update_fields = {'label': update}

    def graphql(self, query, **variables):
        result = self.call(self.path, 'POST', dict(query=query, variables=variables))
        check(not result.get('errors') and result.get('data'), 'Shopify GraphQL request failed')
        return result['data']['result']

    def search(self):
        if self.name == 'salesforce':
            query = "SELECT Id FROM Contact WHERE LastName = '" + self.marker + "' LIMIT 10"
            path = self.path.partition('/sobjects/')[0] + '/query?' + urlencode({'q': query})
            records = self.call(path)['records']
            ids = [row['Id'] for row in records]
        elif self.name == 'shopify':
            row = self.graphql('''query($email:String!){
                result:customerByIdentifier(identifier:{emailAddress:$email}){id}
            }''', email=self.marker)
            ids = [row['id']] if row else []
        elif self.name == 'hubspot':
            path = self.path + '/' + quote(self.marker, safe='') + '?idProperty=email'
            row = self.call(path, expected=(200, 404))
            ids = [row['id']] if row else []
        elif self.name == 'woocommerce':
            rows = self.call(self.path + '?' + urlencode({'email': self.marker}))
            ids = [str(row['id']) for row in rows if row['email'] == self.marker]
        else:
            query = urlencode({'$filter': "OrganizationBPName1 eq '" + self.marker + "'",
                               '$select': 'BusinessPartner', '$top': 10}, quote_via=quote)
            ids = [row['BusinessPartner'] for row in self.call(self.path + '?' + query)['d']['results']]
        return [remote_id(self.name, rid) for rid in ids]

    def resource(self, rid):
        value = remote_id(self.name, rid)
        if self.name == 'sap':
            return self.path + "(BusinessPartner='" + value + "')"
        return self.path + '/' + value

    def read(self, rid):
        if self.name == 'shopify':
            row = self.graphql('''query($id:ID!){
                result:customer(id:$id){id firstName defaultEmailAddress{emailAddress}}
            }''', id='gid://shopify/Customer/' + rid)
        else:
            path = self.resource(rid)
            if self.name == 'hubspot':
                path += '?properties=email,firstname,hs_legal_basis'
            if self.name == 'salesforce':
                path += '?fields=Id,LastName,FirstName'
            row = self.call(path, expected=(200, 404))
        if row is None:
            return None
        if self.name == 'salesforce':
            value, marker, updated = row['Id'], row['LastName'], row.get('FirstName')
        elif self.name == 'woocommerce':
            value, marker, updated = str(row['id']), row['email'], row.get('first_name')
        elif self.name == 'shopify':
            value = remote_id(self.name, row['id'])
            marker, updated = row['defaultEmailAddress']['emailAddress'], row.get('firstName')
        elif self.name == 'hubspot':
            data = row['properties']
            value, marker, updated = row['id'], data['email'], data.get('firstname')
        else:
            data = row['d']
            value, marker, updated = data['BusinessPartner'], data['OrganizationBPName1'], data.get('SearchTerm1')
        check(value == rid and marker == self.marker, self.name + ' remote identity mismatch')
        return updated, row

    def verify(self, rid, changed):
        record = self.read(rid)
        if record is None:
            return False
        value, row = record
        if self.name == 'hubspot':
            if row['archived'] or row['properties'].get('hs_legal_basis') != self.create['basis']:
                return False
        if self.name == 'sap':
            data = row['d']
            if data['BusinessPartnerCategory'] != '2' or data['BusinessPartnerGrouping'] != self.create['basis']:
                return False
            if data['AuthorizationGroup'] != self.create['authority']:
                return False
        return (value == self.updated) == changed

    def delete(self, rid):
        if self.name == 'shopify':
            gid = 'gid://shopify/Customer/' + rid
            result = self.graphql('''mutation($id:ID!){
                result:customerDelete(input:{id:$id}){deletedCustomerId userErrors{field message}}
            }''', id=gid)
            check(not result['userErrors'] and result['deletedCustomerId'] == gid, 'Shopify delete failed')
        elif self.name == 'woocommerce':
            result = self.call(self.resource(rid) + '?force=true', 'DELETE')
            check(str(result['id']) == rid, 'WooCommerce delete failed')
        elif self.name == 'sap':
            path = self.cfg['delete_path'].replace('{id}', remote_id(self.name, rid))
            self.call(path, 'DELETE', expected=(200, 204))
        else:
            self.call(self.resource(rid), 'DELETE', expected=(204,))

    def removed(self, rid):
        if self.read(rid) is not None:
            return False
        if self.name == 'hubspot':
            archived = self.call(self.resource(rid) + '?archived=true')
            return archived['id'] == rid and archived['archived'] is True
        return True
