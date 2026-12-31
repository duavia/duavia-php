import {BookOpen} from 'lucide-react'
import {documentationLabel,documentationPaths} from '../../locales/admin/documentation'
import {useLocale} from './language'

const targets={
  dashboard:['enterprise','dashboard'],objects:['example','s0'],connections:['connectors','mapping'],
  permissions:['enterprise','permissions'],identities:['home','identities'],credentials:['enterprise','credentials'],
  network:['network','setup'],invitation:['network','invitation'],routes:['network','routes'],
  networkDelivery:['network','delivery'],businessLogic:['logic','writes'],review:['logic','approval'],
  simulation:['logic','simulation'],impact:['logic','impact'],reconciliation:['logic','reconciliation'],
  nativeCdc:['databases','cdc'],CDC:['databases','storage'],inbox:['how','s2'],outbox:['how','s1'],
  deliveries:['enterprise','audit'],exports:['how','s3'],migrations:['operator','s3'],
  access:['enterprise','enrollment'],scopes:['enterprise','scopes'],audit:['enterprise','log'],
  settings:['enterprise','settings'],preferences:['enterprise','preferences'],
  ai:['ai','how'],aiPlan:['ai','partner-api'],partnerPlan:['ai','partner-plan'],
  rest:['api','s7'],transforms:['logic','transformations'],marketplace:['connectors','catalog'],sap:['connectors','sap'],
  transport:['connectors','transport'],cloudflare:['api','s11'],masking:['enterprise','masking'],
  bootstrap:['install','s6'],domains:['enterprise','access'],duaviaDatabase:['databases','storage'],
  accounts:['install','s7'],dataSource:['databases','sources'],plan:['install','s9'],enrollment:['install','s10']
} as const satisfies Record<string,readonly [keyof typeof documentationPaths.en,string]>
export type DocKey=keyof typeof targets

export function Documentation({doc}:{doc:DocKey}){
  const {lang}=useLocale()
  const [page,section]=targets[doc]
  const slug=documentationPaths[lang][page]
  const url='https://duavia.eu/'+lang+'/'+(slug?slug+'/':'')+'#'+section
  const label=documentationLabel[lang]
  return <a className="documentation" href={url} target="_blank" rel="noopener noreferrer" title={label} aria-label={label}>
    <BookOpen size={18} aria-hidden="true"/><span>{label}</span>
  </a>
}
