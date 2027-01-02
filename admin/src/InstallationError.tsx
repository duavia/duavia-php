import {useState,type FormEvent} from 'react'
import {ExternalLink} from 'lucide-react'
import {installationHelpPath,installationIssue,type InstallationIssue} from '../../locales/admin/installationHelp'
import {useLocale} from './language'

const solution={
  en:'View solution',ro:'Vezi soluția',de:'Lösung anzeigen',
  fr:'Voir la solution',es:'Ver solución',it:'Vedi soluzione'
}

const grantTables=new Set([
  'ixl_scopes','ixl_connection_networks','ixl_ip_limits','ixl_cdc_offsets','ixl_inbox','ixl_outbox',
  'ixl_initial_exports','ixl_rest_mappings','ixl_connector_ids','ixl_business_routes','ixl_business_reviews',
  'ixl_reconciliations','ixl_reconciliation_rows','ixl_source_cdc','ixl_write_context','ixl_identity_map',
  'ixl_causality','ixl_deliveries','ixl_source_rows'
])

type Problem={issue:InstallationIssue,reason?:unknown,validation?:string}

export function useInstallationError(initial?:string){
  const {lang,t,error}=useLocale()
  const [problem,set]=useState<Problem|undefined>(()=>initial?{issue:installationIssue(initial),reason:new Error(initial)}:undefined)
  const clear=()=>set(undefined)
  function report(reason:unknown){
    const code=reason instanceof DOMException?'passkey':reason instanceof Error?reason.message:''
    set({issue:installationIssue(code),reason})
  }
  function invalid(event:FormEvent<HTMLFormElement>){
    const field=event.target
    if(!(field instanceof HTMLInputElement||field instanceof HTMLTextAreaElement))return
    if(field!==event.currentTarget.querySelector(':invalid'))return
    const issue=field.dataset.help as InstallationIssue
    set({issue,validation:field.validationMessage})
  }
  function message(reason:unknown){
    if(reason instanceof DOMException)return t('passkey')
    const code=reason instanceof Error?reason.message:''
    if(code==='not-found')return t('setupUnavailable')
    if(!code.startsWith('grant-'))return error(reason)
    const [,table,...parts]=code.split('-')
    const privilege=parts.join('-')
    const grants=table==='*'?['CREATE','CREATE VIEW','SHOW VIEW','TRIGGER','DROP','REPLICATION CLIENT','REPLICATION SLAVE']:
      /^ixl_evt_[a-z][a-z0-9_]{0,37}$/.test(table)?['CREATE VIEW','SHOW VIEW','DROP']:
      grantTables.has(table)?['SELECT','INSERT','UPDATE','DELETE']:[]
    const known=grants.some(name=>name===privilege||name.toLowerCase()===privilege||name.toLowerCase().replace(' ','-')===privilege)
    return known?t('error')+' · '+code:t('error')
  }
  const alert=problem&&<p role="alert">
    {problem.validation||message(problem.reason)}
    <a className="solution" href={'https://duavia.eu'+installationHelpPath(lang,problem.issue)}
      target="_blank" rel="noopener noreferrer">{solution[lang]} <ExternalLink size={15} aria-hidden="true"/></a>
  </p>
  return {alert,clear,report,invalid}
}
