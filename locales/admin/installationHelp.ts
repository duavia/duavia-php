import {documentationPaths} from './documentation'
import installationErrors from './installationErrors.json'

export {installationErrors}

const sections={
  en:'troubleshooting',ro:'erori-frecvente',de:'fehlerbehebung',
  fr:'depannage',es:'errores-frecuentes',it:'errori-frequenti'
}

export function installationHelpPath(lang:keyof typeof documentationPaths,id?:string){
  return '/'+lang+'/'+documentationPaths[lang].install+'/'+sections[lang]+'/'+(id?id+'/':'')
}

export type InstallationIssue=keyof typeof installationErrors

const byCode=new Map<string,InstallationIssue>()
const prefixes=new Map<string,InstallationIssue>()
for(const id of Object.keys(installationErrors) as InstallationIssue[]){
  for(const code of installationErrors[id]){
    if(code.endsWith('-'))prefixes.set(code,id)
    else byCode.set(code,id)
  }
}

export function installationIssue(code:string):InstallationIssue{
  const match=byCode.get(code)
  if(match)return match
  for(const [prefix,id] of prefixes)if(code.startsWith(prefix))return id
  return /^4\d\d$/.test(code)?'setup-request':'setup-offline'
}
