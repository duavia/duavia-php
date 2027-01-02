import {ReactNode,useState} from "react"
import {ShieldCheck,Check,Copy,ArrowRight,ArrowLeft,Fingerprint,KeyRound,LoaderCircle} from "lucide-react"
import {create,get} from "@github/webauthn-json"
import {Languages,useLocale} from "./language"
import {client} from "./api"
import {Documentation,type DocKey} from './Documentation'
import {useInstallationError} from './InstallationError'
import "./entry.css"

export function Logo({word=true}:{word?:boolean}){
  return <span className="brand" aria-label="Duavia">
    <svg aria-hidden viewBox="0 0 42 38" fill="none" stroke="currentColor" strokeWidth="5.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 4h16a15 15 0 0 1 0 30H4l6-6"/>
      <path d="M4 22h17a3 3 0 0 0 0-6H4l6-6" transform="translate(0 -1)" opacity=".8"/>
    </svg>
    {word&&<b>Duavia</b>}
  </span>
}

function Signal(){
  const {t}=useLocale()
  return <svg className="signal" viewBox="0 0 520 254" aria-hidden>
    <defs>
      <linearGradient id="glass" x2="1" y2="1"><stop stopColor="#406ede"/><stop offset="1" stopColor="#182e70"/></linearGradient>
      <linearGradient id="chip" x2=".3" y2="1"><stop stopColor="#628fff"/><stop offset="1" stopColor="#1243f9"/></linearGradient>
      <linearGradient id="line" x2="1" y2="0"><stop stopColor="#4ac0ff"/><stop offset="1" stopColor="#bdcfff"/></linearGradient>
      <g id="layer"><path d="M-54 0 0 27 54 0v9L0 36-54 9Z" fill="#112e87" stroke="#688ce2"/>
        <path d="M-54 0 0-27 54 0 0 27Z" fill="url(#glass)" stroke="#aacaff"/></g>
    </defs>
    {[90,430].map((x,i)=><g key={x} transform={'translate('+x+' 117)'}>
      {[24,12,0,-12].map(y=><use key={y} href="#layer" y={y}/>)}
      <path d="M-16 -12h32m-22-5 10 10" stroke="#acd7ff" strokeWidth="3" strokeLinecap="round"/>
      <text y="98" textAnchor="middle" fill="#d2e0ff" fontSize="14">{t(i?'external':'monolith')}</text>
    </g>)}
    <g fill="none" stroke="url(#line)" strokeWidth="2">
      <path d="M131 93c38-19 41-25 79-6M310 87c38-19 40-13 79 6M131 147c38 19 41 25 79 6M310 153c38 19 40 13 79-6"/>
      <path className="pulse" d="M131 93c38-19 41-25 79-6M310 87c38-19 40-13 79 6M389 147c-39 19-41 25-79 6M210 153c-38 19-41 13-79-6"
        stroke="#fff" strokeWidth="5" strokeLinecap="round" strokeDasharray="4 82"/>
    </g>
    <g transform="translate(260 119) scale(1.43)"><use href="#layer" y="12"/><use href="#layer" y="-1"/>
      <path d="M-54 -14 0-41 54-14 0 13Z" fill="url(#chip)" stroke="#baddff"/>
      <path d="M-17-15H15l-6-5M17-10H-15l6 5" fill="none" stroke="white" strokeWidth="3" strokeLinecap="round"/>
    </g>
    <text x="260" y="215" textAnchor="middle" fill="white" fontWeight="650" fontSize="14">Duavia IXL</text>
  </svg>
}

export function Entry({children,steps,doc='access'}:{children:ReactNode,steps?:ReactNode,doc?:DocKey}){
  const {t}=useLocale()
  return <main className="entry">
    <aside><Logo/><div><h1>{t('title')}<br/><em>{t('subtitle')}</em></h1><Signal/></div>
    <span className="pair"><ShieldCheck size={18}/>{t('local')} · MySQL</span></aside>
    <section><header><Logo/><Documentation doc={doc}/><Languages/></header><div className="entryBody">{steps}{children}</div></section>
  </main>
}

export function Secret({value,title,onClose}:{value:string,title:string,onClose?:()=>void}){
  const {t}=useLocale()
  const [copied,mark]=useState(false)
  return <div className="form"><KeyRound className="badgeIcon"/><h2>{t(title)}</h2>
    <output>{value}</output>
    <button className="secondary" onClick={()=>navigator.clipboard.writeText(value).then(()=>mark(true))}>
      {copied?<Check/>:<Copy/>}{t(copied?'copied':'copy')}</button>
    {onClose&&<button className="primary" onClick={onClose}>{t('next')}<ArrowRight/></button>}
  </div>
}

export function Login({onLogin}:{onLogin:()=>void}){
  const {t,error}=useLocale()
  const {alert,clear,report,invalid}=useInstallationError()
  const [enroll,toggle]=useState(false),[busy,wait]=useState(false)
  const [recovery,show]=useState(''),[issue,warn]=useState('')
  async function submit(data:FormData){
    wait(true);warn('');clear()
    try{
      const payload:Record<string,FormDataEntryValue>=enroll?Object.fromEntries(data):{}
      const {ticket,options}=await client()('start',payload)
      let credential
      try{credential=await (enroll?create:get)(JSON.parse(options))}
      catch(e){
        if(!enroll)throw e
        report(new Error('passkey'))
        return
      }
      const result=await client()('finish',{ticket,credential,key:payload.key})
      if(result.recovery) show(result.recovery)
      else onLogin()
    }catch(e){
      if(enroll)report(e)
      else warn(e instanceof DOMException?t('passkey'):error(e))
    }
    finally{wait(false)}
  }
  return <Entry doc={enroll||recovery?'access':'login'}>{recovery?<Secret title="recovery" value={recovery} onClose={onLogin}/>:
    <form className="form" onInvalid={enroll?invalid:undefined} onInput={clear} onSubmit={e=>{e.preventDefault();submit(new FormData(e.currentTarget))}}>
      <Fingerprint className="badgeIcon"/><h1>{t(enroll?'enroll':'adminCenter')}</h1>
      {enroll&&<>
        <label>{t('login')}<input autoFocus required name="login" data-help="setup-passkey" autoComplete="username" pattern="[a-zA-Z0-9._@+\-]{1,128}"/></label>
        <label>{t('key')}<input required type="password" autoComplete="off" name="key" data-help="setup-enrollment"/></label>
      </>}
      {enroll?alert:issue&&<p role="alert">{issue}</p>}
      <button disabled={busy} className="primary">{busy?<LoaderCircle className="spin"/>:null}{t(enroll?'enroll':'signin')}<ArrowRight/></button>
      <button disabled={busy} type="button" className="plain" onClick={()=>{toggle(!enroll);warn('');clear()}}>
        {enroll&&<ArrowLeft/>}{t(enroll?'back':'restore')}</button>
    </form>}</Entry>
}
