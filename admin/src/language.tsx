import {useContext,createContext} from "react"
import {auth} from "../../locales/admin/auth"
import {consoleLabels} from "../../locales/admin/consoleLabels"
import {terms} from "../../locales/admin/terms"
import {designer} from "../../locales/admin/designer"
import {rules} from "../../locales/admin/rules"
import {aws} from "../../locales/admin/aws"
import {cloudflare} from "../../locales/admin/cloudflare"
import {rest} from "../../locales/admin/rest"
import {ai} from "../../locales/admin/ai"
import {partner} from "../../locales/admin/partner"
import {exchange} from "../../locales/admin/exchange"
import {businessLabels} from "./businessLabels"
import {networkLabels} from "../../locales/admin/network"
export const languages = {en:'English',ro:'Română',de:'Deutsch',fr:'Français',es:'Español',it:'Italiano'}
export type Lang = keyof typeof languages
const labels: Record<string,string[]>={...auth,...consoleLabels,...terms,...designer,...rules,...aws,...cloudflare,...rest,...ai,...partner,...exchange,
  ...businessLabels,...networkLabels,
  simulation:['Integration simulator','Simulator de integrare','Integrationssimulator','Simulateur d’intégration','Simulador de integración','Simulatore di integrazione'],
  impact:['Schema impact','Impactul schemei','Schemafolgen','Impact du schéma','Impacto del esquema','Impatto dello schema'],
  reconciliation:['Data reconciliation','Reconciliere date','Datenabgleich','Rapprochement des données','Conciliación de datos','Riconciliazione dati'],
  nativeCdc:['Native CDC','CDC nativ','Native CDC','CDC natif','CDC nativo','CDC nativo'],
  sns_dlq:aws.snsErrors,sqs_dlq:aws.sqsErrors}
export const initialLanguage=():Lang=>{
  const code=localStorage.getItem('duavia.language')||navigator.language.split('-')[0]
  return Object.hasOwn(languages,code)? code as Lang:'en'
}
export const Language=createContext({lang:'en' as Lang,change:(lang:Lang)=>{}})
export const useLocale=()=>{
  const {lang,change}=useContext(Language)
  const i=Object.keys(languages).indexOf(lang)
  const t=(key:string)=>labels[key]?.[i]??key
  const error=(reason:unknown)=>{
    const code=reason instanceof Error?reason.message:''
    return labels[code]?t(code):t('error')+(code && /^[a-zA-Z0-9._:-]{1,120}$/.test(code)?' · '+code:'')
  }
  return {lang,change,t,error}
}

export function Languages(){
  const {lang,change,t}=useLocale()
  return <select className="lang" aria-label={t('language')} value={lang} onChange={e=>change(e.target.value as Lang)}>
    {Object.entries(languages).map(([code,name])=><option key={code} value={code}>{name}</option>)}
  </select>
}
