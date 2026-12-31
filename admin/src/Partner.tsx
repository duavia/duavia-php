import type {ReactNode} from 'react'
import {ArrowLeft,ArrowRight,Box,Building2,Check,Database,FileCode2,KeyRound,LoaderCircle,LockKeyhole,ShieldCheck} from 'lucide-react'
import type {Row} from './api'
import {Secret} from './Entry'
import {useLocale} from './language'
import {MigrationInputs,PlanDetails} from './MigrationDetails'
import './partner.css'

type Review={busy?:boolean,alert?:ReactNode,onBack:()=>void}
type Setup=Review&{partner:string,definition:Row,onPrepare:(user:string,password:string)=>void}
type Plan=Review&{plan:Row,onApprove:()=>void}

export function PartnerCredentials({partner,definition,busy,alert,onBack,onPrepare}:Setup){
  const {t}=useLocale()
  return <form className="form partnerCredentials" aria-busy={busy} autoComplete="off" onSubmit={event=>{
    event.preventDefault()
    if(busy)return
    const values=new FormData(event.currentTarget)
    event.currentTarget.reset()
    onPrepare(String(values.get('user')),String(values.get('password')))
  }}>
    <div className="partnerContext"><Database/><code>{definition.key}</code><ArrowRight/><strong>{partner}</strong></div>
    <p className="muted">{t('partnerPrepareInfo')}</p>
    <div className="form" inert={busy}><MigrationInputs/></div>
    {alert}
    <div className="actions">
      <button type="button" disabled={busy} onClick={onBack}><ArrowLeft/>{t('back')}</button>
      <button className="primary" type="submit" disabled={busy}>
        {busy?<LoaderCircle className="spin"/>:<FileCode2/>}{t('partnerPrepare')}
      </button>
    </div>
  </form>
}

function Endpoint({value}:{value:string}){
  return <div className="partnerEndpoint"><strong>GET</strong><code>{value}</code></div>
}

export function PartnerPlan({plan,busy,alert,onBack,onApprove}:Plan){
  const {t}=useLocale()
  const {ownership}=plan
  return <section className="partnerPlan form" aria-label={t('partnerPlan')} aria-busy={busy}>
    <div className="partnerRoute">
      <div><Box/><div><small>{t('partnerObject')}</small><strong>{plan.object_key}</strong></div></div>
      <ArrowRight className="partnerArrow" aria-hidden/>
      <div><Building2/><div><small>{t('partnerConnection')}</small><strong>{plan.partner}</strong></div></div>
    </div>
    <div className="partnerGrant">
      <div className="partnerTerms">
        <span><LockKeyhole/>{t('aiReadOnly')}</span>
        <span><KeyRound/>Bearer · {t('inbound')}</span>
      </div>
      <h3>{t(ownership.mode==='own'?'partnerOwn':'partnerAll')}</h3>
      {ownership.mode==='own'&&<div className="partnerContext partnerFilter">
        {ownership.lookup&&<><code>{ownership.lookup} = {JSON.stringify(plan.partner)}</code><ArrowRight/></>}
        <code>{ownership.source} = {ownership.value}</code>
      </div>}
      <div className="partnerFields">{plan.fields.map((field:string)=><code key={field}>{field}</code>)}</div>
      <Endpoint value={plan.endpoint}/>
    </div>
    <details className="partnerDDL">
      <summary>{t('plan')} · {plan.ddl.length}</summary>
      <PlanDetails plan={plan}/>
    </details>
    {alert}
    <div className="actions">
      <button type="button" disabled={busy} onClick={onBack}><ArrowLeft/>{t('back')}</button>
      <button type="button" className="primary" disabled={busy} onClick={onApprove}>
        {busy?<LoaderCircle className="spin"/>:<ShieldCheck/>}{t('partnerApprove')}
      </button>
    </div>
  </section>
}

export function PartnerSuccess({result,close}:{result:Row,close:()=>void}){
  const {t}=useLocale()
  return <section className="partnerSuccess form" aria-label={t('partnerSuccess')}>
    <div className="partnerContext"><Check/><strong>{result.partner}</strong><span>·</span><code>{result.object_key}</code></div>
    <Endpoint value={result.endpoint}/>
    <div className="partnerSecret"><Secret value={result.secret} title="partnerSecret"/></div>
    <div className="partnerIds">
      <span>{t('credential_id')}<code>{result.credential_id}</code></span>
      <span>{t('connection_id')}<code>{result.connection_id}</code></span>
    </div>
    <div className="actions"><button type="button" className="primary" onClick={close}>{t('close')}</button></div>
  </section>
}
