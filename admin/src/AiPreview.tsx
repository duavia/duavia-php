import {ArrowLeft,ArrowRight,Box,Building2,Database,KeyRound,Link2,LockKeyhole,PenLine} from 'lucide-react'
import type {Row} from './api'
import type {Ownership} from './proposal'
import {useLocale} from './language'
import './ai.css'
import './partner.css'

interface PreviewProps {
  definition:Row
  partner:string
  ownership:Ownership
  onBack:()=>void
  onAccept:()=>void
}

export function AiPreview({definition:d,partner,ownership,onBack,onAccept}:PreviewProps){
  const {t}=useLocale()
  return <section className="aiPreview form" aria-label={t('aiPreview')}>
    <div className="aiObject">
      <span className="aiIcon"><Box size={25}/></span>
      <div><h2>{d.label}</h2><code>{d.key}</code></div>
      <span className="aiRead"><LockKeyhole size={14}/>{t('aiReadOnly')}</span>
    </div>
    {partner&&<div className="partnerContext">
      <Building2/><span>{t('partnerLabel')}</span><strong>{partner}</strong>
      {ownership.mode==='own'?<><span>{t('partnerOwn')}</span><code>{ownership.source}</code></>:<span>{t('partnerAll')}</span>}
    </div>}
    <div className="aiSchema">
      <div className="aiOrigin">
        <span><Database/>{t('root')}<code>{d.root}</code></span>
        <span><KeyRound/>{t('localKey')}<code>{d.identity.localKey.join(', ')}</code></span>
      </div>
      {d.relations.map((r:Row)=><div className="aiJoin" key={r.table}>
        <Link2 aria-label={t('relations')}/>
        <div>{r.on.map(([from,to]:string[])=><div key={from}>
          <code>{from}</code><ArrowRight/><code>{to}</code>
        </div>)}</div>
      </div>)}
    </div>
    <div className="aiMap">
      <div className="aiLine aiHead"><span>{t('source')}</span><span/><span>{t('externalKey')}</span><span>{t('type')}</span></div>
      <ul>{d.fields.filter((field:Row)=>!field.internal).map((field:Row)=>{
        const [table,column]=field.source.split('.')
        return <li key={field.key} className="aiLine">
          <code><span>{table}.</span>{column}</code>
          <ArrowRight size={16}/>
          <strong>{field.key}</strong>
          <span className="aiType">{t('aiType.'+field.type)}</span>
        </li>
      })}</ul>
    </div>
    {!partner&&<p className="aiCaption">{t('aiReview')}</p>}
    <div className="actions">
      <button type="button" onClick={onBack}><ArrowLeft/>{t('back')}</button>
      <button type="button" className="primary" onClick={onAccept}>
        {partner?<>{t('next')}<ArrowRight/></>:<><PenLine/>{t('aiAccept')}</>}
      </button>
    </div>
  </section>
}
