import {useEffect,useRef,useState} from "react"
import {ArrowLeft,ArrowRight,Check,Cloud,Globe2,Layers3,RadioTower,ShieldCheck} from "lucide-react"
import {Row} from "./api"
import {CheckBox,Dialog,Select,useAction,useWorkspace} from "./controls"
import {useLocale} from "./language"
import "./connection.css"

type Props={row:Row,options:{regions:string[],configured:string[]},saved:()=>void,close:()=>void}
const modes=[['https','HTTPS',Globe2],['sns','Amazon SNS',RadioTower],['sqs','Amazon SQS',Layers3],['combined','SNS → SQS',Cloud]] as const

function defaults(row:Row,options:Props['options']){
  const topic=row.topic_arn?.split(':')
  const path=(row.queue_url||row.inbound_queue_url)?.split('/')
  const mode=topic?row.queue_url?'combined':'sns':row.channel==='aws'?'sqs':'https'
  return {
    mode,auth:options.configured.includes(row.connection_id)?'keep':'iam',
    region:topic?.[3]||path?.[2].split('.')[1]||'',account:topic?.[4]||path?.[3]||'',
    topic:topic?.[5]||'',input:row.inbound_queue_url?.split('/').pop()||'',
    output:row.queue_url?.split('/').pop()||'',snsErrors:row.sns_dlq?.split('/').pop()||'',
    sqsErrors:row.sqs_dlq?.split('/').pop()||''
  }
}

export function Connection({row,options,close,saved}:Props){
  const {t}=useLocale()
  const {api}=useWorkspace()
  const {alert,busy,execute}=useAction()
  const [values,set]=useState<Row>({...row,relay:!!row.relay})
  const [aws,update]=useState<Row>(()=>defaults(row,options))
  const [step,go]=useState(0)
  const form=useRef<HTMLFormElement>(null)
  const assign=(key:string,value:string)=>update(prev=>({...prev,[key]:value}))
  const mode=aws.mode,cloud=mode!=='https',sns=mode==='sns'||mode==='combined',sqs=mode==='sqs'||mode==='combined'
  const [inbound,receive]=useState(!!aws.input),[outbound,send]=useState(!!aws.output)
  const output=mode==='combined'||mode==='sqs'&&outbound
  const allowed=mode!=='sqs'||inbound||outbound
  const stages=cloud?['channel','awsResources','awsIdentity']:['channel']
  const last=step===stages.length-1
  const configured=options.configured.includes(row.connection_id)
  useEffect(()=>{form.current?.closest('dialog')?.scrollTo(0,0)},[step])
  const text=(key:string,required=true)=><label>{t(key)}{!required?' · '+t('optional'):''}
    <input required={required} type={key==='connection_key'?'text':'url'} value={values[key]||''}
      maxLength={key==='connection_key'?96:2048} pattern={key==='connection_key'?'.*\\S.*':'https://.+'}
      onInvalid={e=>{const panel=e.currentTarget.closest('details');if(panel)panel.open=true}}
      onChange={e=>set({...values,[key]:e.target.value})}/></label>
  const field=(key:string,required=true,secret=false)=><label>{t(key)}{!required?' · '+t('optional'):''}
    <input required={required} type={secret?'password':'text'} autoComplete="off" spellCheck={false}
      inputMode={key==='account'?'numeric':'text'} maxLength={key==='account'?12:key==='topic'?256:secret?8192:80}
      pattern={key==='account'?'[0-9]{12}':secret?undefined:'[A-Za-z0-9_\\-]+'}
      value={aws[key]||''} onChange={e=>assign(key,e.target.value)}/></label>
  return <Dialog wide title={t('connections')+' · '+t(row.connection_id?'edit':'new')} close={()=>{if(!busy)close()}}>
    <form className="form" ref={form} onSubmit={e=>{
      e.preventDefault()
      if(!last){go(step+1);return}
      execute(async()=>{
        const identity=aws.auth==='keys'?{accessKeyId:aws.accessKeyId,secretAccessKey:aws.secretAccessKey,sessionToken:aws.sessionToken}:{}
        const route={mode,auth:aws.auth,account:aws.account,region:aws.region,...identity,
          topic:sns?aws.topic:null,input:sqs&&inbound?aws.input:null,output:output?aws.output:null,
          snsErrors:sns?aws.snsErrors:null,sqsErrors:output?aws.sqsErrors:null}
        await api('connection',{connection_id:row.connection_id,connection_key:values.connection_key,channel:cloud?'aws':'https',
          destination:mode==='sns'?null:values.destination,callback:values.callback,relay:values.relay,aws:cloud?route:undefined})
        saved()
      })
    }}>
      {cloud&&<div className="awsSteps">{stages.map((s,i)=><span key={s} aria-current={i===step?'step':undefined}>
        <b>{i<step?<Check size={14}/>:i+1}</b>{t(s)}</span>)}</div>}
      {step===0&&<>
        {text('connection_key')}
        <div className="transports">{modes.map(([key,label,Icon])=>
          <button type="button" aria-pressed={mode===key} key={key} onClick={()=>assign('mode',key)}>
            <Icon/>{label}</button>)}</div>
        {!cloud&&text('destination',false)}
        <details><summary>{t('advanced')}</summary><div className="form">
          {text('callback',false)}
          <CheckBox name={t('relay')} value={values.relay} onChange={relay=>set({...values,relay})}/>
        </div></details>
      </>}
      {step===1&&<>
        <div className="grid2"><Select name={t('region')} values={options.regions} value={aws.region} change={v=>assign('region',v)}/>
          {field('account')}</div>
        {sns&&<section className="awsBox form"><h3 className="pair"><RadioTower/>Amazon SNS</h3>
          <div className="grid2">{field('topic')}{field('snsErrors',mode==='combined')}</div></section>}
        {sqs&&<section className="awsBox form"><h3 className="pair"><Layers3/>Amazon SQS</h3>
          <div className="pair">
            <CheckBox name={t('outbound')} value={output} onChange={send} disabled={mode==='combined'}/>
            <CheckBox name={t('inbound')} value={inbound} onChange={receive}/>
          </div>
          {output&&<div className="grid2">{field('output')}{field('sqsErrors')}</div>}
          {inbound&&field('input')}
        </section>}
        {sqs&&text('destination',output)}
      </>}
      {step===2&&<>
        <div className="awsSummary"><ShieldCheck/><strong>{values.connection_key}</strong>
          <span>{aws.account} · {aws.region}</span></div>
        <Select name={t('awsIdentity')} value={aws.auth}
          values={[...(configured?[['keep',t('keep')]]:[]),['iam',t('iam')],['keys',t('awsKeys')]]}
          change={v=>assign('auth',v)}/>
        {aws.auth==='keys'&&<>{field('accessKeyId',true,true)}{field('secretAccessKey',true,true)}{field('sessionToken',false,true)}</>}
      </>}
      {alert}
      <div className="actions">
        {step>0&&<button type="button" disabled={busy} onClick={()=>go(step-1)}><ArrowLeft/>{t('back')}</button>}
        <button className="primary" disabled={busy||step===1&&!allowed}>
          {t(busy?'waiting':last?cloud?'connectAws':'save':'next')}{last?<Check/>:<ArrowRight/>}</button>
      </div>
    </form>
  </Dialog>
}
