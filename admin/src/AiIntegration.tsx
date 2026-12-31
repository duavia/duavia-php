import {useEffect,useRef,useState} from 'react'
import {ArrowLeft,LoaderCircle,ShieldCheck,Sparkles} from 'lucide-react'
import type {Row} from './api'
import {Dialog,Select,useAction,useWorkspace} from './controls'
import {Secret} from './Entry'
import {useLocale} from './language'
import {MigrationInputs} from './MigrationDetails'
import {integrationObjects,type Integration} from './AiProposal'
import {AiReview} from './AiReview'

type Props={tables:Row[],selected:string[],references:Row[],provider:string,description:string,close:()=>void,back:()=>void,finish:()=>void}

async function documentation(file:File){
  if(!file?.size||file.size>262144||!/[.](json|ya?ml|md|txt)$/i.test(file.name))throw Error('ai-document')
  try{
    const text=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())
    if(!text.trim()||text.includes('\0'))throw Error()
    if(/\.json$/i.test(file.name))JSON.parse(text)
    return text
  }catch{throw Error('ai-document')}
}

export function AiIntegration({tables,selected,references,provider,description,close,back,finish}:Props){
  const {t,lang}=useLocale()
  const {api}=useWorkspace()
  const {execute,busy,alert,clear}=useAction()
  const [partner,name]=useState(''),[goal,describe]=useState(description),[access,restrict]=useState<'own'|'all'>('own')
  const [proposal,review]=useState<Integration>(),[plan,report]=useState<Row>(),[result,done]=useState<Row>()
  const [destination,setDestination]=useState('')
  const credentials=useRef<Row|undefined>(undefined)
  useEffect(()=>()=>{credentials.current=undefined},[])
  const outbound=proposal?.objects.some(obj=>obj.routes.some(route=>route.direction==='outbound'))
  const title=result?'partnerSuccess':plan?'aiResults':proposal?'aiReviewPlan':'aiIntegration'
  function previous(){
    if(busy)return
    clear()
    credentials.current=undefined
    if(plan)report(undefined)
    else if(proposal)review(undefined)
    else back()
  }
  function generate(file:File){
    execute(async()=>{
      const integration={partner:partner.trim(),access,documentation:await documentation(file)}
      const request={description:goal.trim(),language:lang,integration,...(selected.length?{tables:selected}:{})}
      const response=await api('aiSuggest',request)
      const objects=integrationObjects(response.integration?.objects,integration.partner,access,tables,references,selected)
      setDestination('')
      review({partner:integration.partner,access,objects})
    })
  }
  function simulate(login:Row){
    execute(async()=>{
      const response=await api('integrationPlan',{...proposal,...login,destination:outbound?destination:null})
      credentials.current=response.ticket?login:undefined
      report(response)
    })
  }
  function approve(token?:string){
    execute(async()=>{
      if(!plan?.ticket||!credentials.current)throw Error('partner-expired')
      const payload={...credentials.current,ticket:plan.ticket,confirmed:true,token}
      credentials.current=undefined
      try{done(await api('integrationApply',payload))}
      finally{report(undefined)}
    })
  }
  return <Dialog doc={result?'inboundCredential':proposal?'aiReview':'aiPlan'} wide key={title} title={t(title)} close={()=>{if(!busy)(result?finish:close)()}}>
    {result?<section className="partnerSuccess form">
      <div className="partnerContext"><ShieldCheck/><strong>{result.partner}</strong><code>{result.connection_id}</code></div>
      <code>{result.endpoint}/api/openapi.json</code>
      {result.objects.map((key:string)=><code key={key}>{key}</code>)}
      <Secret value={result.secret} title="partnerSecret" onClose={finish}/>
    </section>:proposal?<form className="form" autoComplete="off" onSubmit={e=>{
      e.preventDefault()
      if(busy)return
      const data=new FormData(e.currentTarget)
      if(plan)approve(outbound?String(data.get('token')):undefined)
      else simulate({user:data.get('user'),password:data.get('password')})
    }}>
      <div className="form" inert={busy}>
        <AiReview proposal={proposal} plan={plan} update={review}/>
        {plan?<>{!plan.ticket?<p role="alert">{t('ai-scenarios')}</p>:outbound&&
          <label>Bearer · {t('outbound')}<input type="password" autoComplete="off" name="token" required maxLength={2048}/></label>}</>:
          <>{outbound&&<label>{t('destination')}<input type="url" required pattern="https://.+" value={destination}
              onChange={e=>setDestination(e.target.value)} maxLength={2048}/></label>}
            <MigrationInputs/></>}
      </div>
      {alert}
      <div className="actions">
        <button type="button" disabled={busy} onClick={previous}><ArrowLeft/>{t('back')}</button>
        {(!plan||plan.ticket)&&<button type="submit" className="primary" disabled={busy}>
          {busy?<LoaderCircle className="spin"/>:<ShieldCheck/>}{t(plan?'aiApprove':'aiSimulate')}
        </button>}
      </div>
    </form>:<form className="form" onSubmit={e=>{
      e.preventDefault()
      if(!busy)generate(new FormData(e.currentTarget).get('file') as File)
    }}>
      <div className="form" inert={busy}>
        <div className="grid2">
          <label>{t('partnerLabel')}<input required maxLength={96} value={partner} onChange={e=>name(e.target.value)}/></label>
          <Select name={t('permissions')} value={access} change={v=>restrict(v as 'own'|'all')}
            values={[['own',t('partnerOwn')],['all',t('partnerAll')]]}/>
        </div>
        <label>{t('aiDocumentation')} · JSON, YAML, Markdown, TXT · 256 KiB
          <input type="file" required name="file" accept=".json,.yaml,.yml,.md,.txt"/></label>
        <label className="aiDescription">{t('aiGoal')}<textarea required rows={4} maxLength={3000}
          value={goal} onChange={e=>describe(e.target.value)}/></label>
        <div className="aiNotice"><ShieldCheck/><p>{provider} · {t('aiDocNotice')}</p></div>
      </div>
      {alert}
      <div className="actions">
        <button type="button" disabled={busy} onClick={previous}><ArrowLeft/>{t('back')}</button>
        <button type="submit" className="primary" disabled={busy||!goal.trim()||!partner.trim()}>
          {busy?<LoaderCircle className="spin"/>:<Sparkles/>}{t(busy?'aiWaiting':'aiDesign')}
        </button>
      </div>
    </form>}
  </Dialog>
}
