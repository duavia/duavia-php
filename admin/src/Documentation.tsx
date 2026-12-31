import {BookOpen} from 'lucide-react'
import {documentationLabel,documentationPaths} from '../../locales/admin/documentation'
import {sectionSlug} from '../../locales/admin/documentationSections'
import {useLocale} from './language'

const targets={
  dashboard:['enterprise','dashboard'],objects:['logic','objects'],connections:['connectors','mapping'],
  objectSource:['example','s0'],objectIdentity:['logic','identity'],relations:['logic','relations'],
  fields:['logic','fields'],operations:['logic','operations'],objectPlan:['enterprise','object-plan'],
  objectState:['enterprise','object-state'],connectionState:['enterprise','connection-state'],
  permissions:['enterprise','permissions'],recordFilters:['enterprise','filters'],identities:['logic','aliases'],credentials:['enterprise','credentials'],
  signature:['api','s6'],inboundCredential:['api','s0'],outboundCredential:['connectors','outbound-token'],
  network:['network','setup'],invitation:['network','invitation'],routes:['network','routes'],
  coordinator:['network','coordinator'],networkReview:['network','review'],
  networkRevoke:['network','revoke'],networkSimulation:['network','simulation'],
  networkDelivery:['network','delivery'],businessLogic:['logic','writes'],review:['logic','approval'],
  sql:['logic','sql'],procedure:['logic','procedure'],internalRest:['logic','rest'],plugin:['logic','plugin'],
  simulation:['logic','simulation'],impact:['logic','impact'],reconciliation:['logic','reconciliation'],
  nativeCdc:['databases','cdc'],CDC:['enterprise','cdc-monitor'],inbox:['enterprise','inbox'],outbox:['enterprise','outbox'],
  postgresql:['databases','postgresql'],oracle:['databases','oracle'],sqlserver:['databases','sqlserver'],
  mysql:['databases','mysql-source'],sqlite:['databases','sqlite'],
  pause:['operator','s1'],reconcileCdc:['operator','s6'],replay:['enterprise','retry'],
  deliveries:['enterprise','deliveries'],exports:['databases','initial-export'],migrations:['operator','s3'],
  access:['enterprise','admin-access'],accessRoles:['enterprise','scopes'],login:['enterprise','enrollment'],
  scopes:['enterprise','scopes'],audit:['enterprise','log'],listFilters:['enterprise','list-filters'],columns:['enterprise','columns'],
  settings:['enterprise','settings-limits'],preferences:['enterprise','preferences'],
  ai:['ai','how'],aiProvider:['ai','provider'],aiPreview:['ai','preview'],aiSelection:['ai','selection'],
  aiPlan:['ai','partner-api'],aiReview:['ai','api-review'],partnerPlan:['ai','partner-plan'],
  rest:['api','s7'],transforms:['logic','transformations'],marketplace:['connectors','catalog'],sap:['connectors','sap'],
  restProfiles:['api','s8'],restInbound:['api','s9'],restOutbound:['api','s10'],
  salesforce:['connectors','salesforce'],hubspot:['connectors','hubspot'],
  shopify:['connectors','shopify'],woocommerce:['connectors','woocommerce'],
  transport:['connectors','transport'],aws:['connectors','aws'],awsResources:['connectors','aws-resources'],
  awsIdentity:['connectors','aws-identity'],advanced:['connectors','advanced'],addresses:['enterprise','addresses'],
  cloudflare:['api','s11'],masking:['enterprise','masking'],
  bootstrap:['install','s6'],domains:['enterprise','domains'],duaviaDatabase:['databases','storage'],
  accounts:['install','s7'],dataSource:['install','s8'],plan:['install','s9'],enrollment:['install','s10']
} as const satisfies Record<string,readonly [keyof typeof documentationPaths.en,string]>
export type DocKey=keyof typeof targets

export function connectorDoc(name:string):DocKey{
  return name==='salesforce'||name==='hubspot'||name==='shopify'||name==='woocommerce'||name==='sap'?name:'marketplace'
}

export function sourceDoc(driver:string):DocKey{
  if(driver==='postgresql'||driver==='sqlserver'||driver==='oracle'||driver==='sqlite')return driver
  if(driver==='mysql'||driver==='mysql-odbc'||driver==='mariadb')return 'mysql'
  return 'dataSource'
}

export function Documentation({doc}:{doc:DocKey}){
  const {lang}=useLocale()
  const [page,section]=targets[doc]
  const slug=documentationPaths[lang][page]
  const url='https://duavia.eu/'+lang+'/'+slug+'/'+sectionSlug(lang,page,section)+'/'
  const label=documentationLabel[lang]
  return <a className="documentation" href={url} target="_blank" rel="noopener noreferrer" title={label} aria-label={label}>
    <BookOpen size={18} aria-hidden="true"/><span>{label}</span>
  </a>
}
