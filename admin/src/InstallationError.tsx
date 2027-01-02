import {useState,type FormEvent} from 'react'
import {ExternalLink} from 'lucide-react'
import {installationHelpPath,installationIssue,type InstallationIssue} from '../../locales/admin/installationHelp'
import {useLocale} from './language'

const solution={
  en:'View solution',ro:'Vezi soluția',de:'Lösung anzeigen',
  fr:'Voir la solution',es:'Ver solución',it:'Vedi soluzione'
}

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
  const alert=problem&&<p role="alert">
    {problem.validation||(problem.reason instanceof DOMException?t('passkey'):
      problem.reason instanceof Error&&problem.reason.message==='not-found'?t('setupUnavailable'):error(problem.reason))}
    <a className="solution" href={'https://duavia.eu'+installationHelpPath(lang,problem.issue)}
      target="_blank" rel="noopener noreferrer">{solution[lang]} <ExternalLink size={15} aria-hidden="true"/></a>
  </p>
  return {alert,clear,report,invalid}
}
