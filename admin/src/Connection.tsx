import {useEffect,useRef,useState} from "react"
import {ArrowLeft,ArrowRight,Check,Cloud,Network,Globe2,Layers3,RadioTower,ShieldCheck,Orbit} from "lucide-react"
import {Row} from "./api"
import {CheckBox,Dialog,Select,useAction,useWorkspace} from "./controls"
import {useLocale} from "./language"
import "./connection.css"

type Props={row:Row,options:{regions:string[],configured:string[]},saved:(id?:string)=>void,close:()=>void}
const modes=[['https','HTTPS',Globe2],['sns','Amazon SNS',RadioTower],['sqs','Amazon SQS',Layers3],
  ['combined','SNS → SQS',Network],['cloudflare','Cloudflare Queues',Cloud],['network','Duavia Network',Orbit]] as const

function defaults(row:Row,options:Props['options']){
  const topic=row.topic_arn?.split(':')
  const path=row.channel==='aws'?(row.queue_url||row.inbound_queue_url)?.split('/'):undefined
  return {
    auth:options.configured.includes(row.connection_id)?'keep':'iam',
    region:topic?.[3]||path?.[2].split('.')[1]||'',account:topic?.[4]||path?.[3]||'',
    topic:topic?.[5]||'',input:path&&row.inbound_queue_url?.split('/').pop(),
    output:path&&row.queue_url?.split('/').pop(),snsErrors:row.sns_dlq?.split('/').pop()||'',
    sqsErrors:row.sqs_dlq?.split('/').pop()||''
  }
}

export function Connection({row,options,close,saved}:Props){
  const {t}=useLocale()
  const {api,has}=useWorkspace()
  const {alert,busy,execute,clear}=useAction()
  const [values,set]=useState<Row>({...row,destination:row.channel==='network'?'':row.destination,relay:!!row.relay})
  const [restricted,restrict]=useState(!!row.allowed_ips?.length)
  const [ipGuide,showIpGuide]=useState(false)
  const [addresses,setAddresses]=useState<string>(()=>row.allowed_ips?.join('\n')??'')
  const [aws,update]=useState<Row>(()=>defaults(row,options))
  const existing=row.channel==='cloudflare'
  const [mode,choose]=useState<string>(row.channel==='aws'?row.topic_arn?row.queue_url?'combined':'sns':'sqs':row.channel||'https')
  const cf=mode==='cloudflare',network=mode==='network'
  const blocked=network&&!!row.allowed_ips?.length
  const [queues,configure]=useState<Row>(()=>{
    const input=existing&&row.inbound_queue_url?.split('/').at(-1)
    const output=existing&&row.queue_url?.split('/').at(-1)
    return {account:existing&&(row.queue_url||row.inbound_queue_url)?.split('/').at(-3),
      input,output,inbound:!!input,outbound:!!output,destination:existing&&row.destination}
  })
  const [step,go]=useState(0)
  const [advanced,expand]=useState(false)
  const form=useRef<HTMLFormElement>(null)
  const assign=(key:string,value:string)=>update(prev=>({...prev,[key]:value}))
  const cloud=mode!=='https'&&!network,sns=mode==='sns'||mode==='combined',sqs=mode==='sqs'||mode==='combined'
  const [inbound,receive]=useState(!!aws.input),[outbound,send]=useState(!!aws.output)
  const output=mode==='combined'||mode==='sqs'&&outbound
  const allowed=cf?queues.inbound||queues.outbound:mode!=='sqs'||inbound||outbound
  const stages=cf?['channel','queues']:cloud?['channel','awsResources','awsIdentity']:['channel']
  const last=step===stages.length-1
  const configured=options.configured.includes(row.connection_id)
  useEffect(()=>{form.current?.closest('dialog')?.scrollTo(0,0)},[step])
  const text=(key:string,required=true,queueDestination=cf&&key==='destination')=><label>{t(key)}{!required?' · '+t('optional'):''}
    <input required={required} type={key==='connection_key'?'text':'url'} value={(queueDestination?queues:values)[key]||''}
      maxLength={key==='connection_key'?96:2048} pattern={key==='connection_key'?'.*\\S.*':'https://.+'}
      onInvalid={e=>{const panel=e.currentTarget.closest('details');if(panel)panel.open=true}}
      onChange={e=>queueDestination?configure({...queues,[key]:e.target.value}):set({...values,[key]:e.target.value})}/></label>
  const identifier=(key:string)=><label>{t('cf.'+key)}
    <input required pattern="[A-Fa-f0-9]{32}" title={t('cf.hex')} autoComplete="off" spellCheck={false}
      value={queues[key]||''} onChange={e=>configure({...queues,[key]:e.target.value})}/></label>
  const field=(key:string,required=true,secret=false)=><label>{t(key)}{!required?' · '+t('optional'):''}
    <input required={required} type={secret?'password':'text'} autoComplete="off" spellCheck={false}
      inputMode={key==='account'?'numeric':'text'} maxLength={key==='account'?12:key==='topic'?256:secret?8192:80}
      pattern={key==='account'?'[0-9]{12}':secret?undefined:'[A-Za-z0-9_\\-]+'}
      value={aws[key]||''} onChange={e=>assign(key,e.target.value)}/></label>
  const doc=network?'invitation':last&&ipGuide?'addresses':!step&&advanced?'advanced':cf?'cloudflare':
    step===2?'awsIdentity':step===1?'awsResources':cloud?'aws':'transport'
  return <Dialog doc={doc} wide title={t('connections')+' · '+t(row.connection_id?'edit':'new')} close={()=>{if(!busy)close()}}>
    <form className="form" ref={form} inert={busy} onFocus={e=>showIpGuide(!!e.target.closest('[data-ips]'))} onSubmit={e=>{
      e.preventDefault()
      if(busy||blocked||step===1&&!allowed)return
      if(!last){go(step+1);return}
      const token=cf?new FormData(e.currentTarget).get('cfToken'):null
      execute(async()=>{
        if(network){
          const result=await api('connection',{connection_id:row.connection_id,connection_key:values.connection_key,channel:mode})
          saved(result.connection_id)
          return
        }
        const allowed_ips=restricted?[...new Set(addresses.split(/[\s,]+/).filter(Boolean))]:[]
        if(restricted&&!allowed_ips.length)throw Error('invalid-allowed-ips')
        const shared={connection_id:row.connection_id,connection_key:values.connection_key,callback:values.callback,relay:values.relay,allowed_ips}
        if(cf){
          const input=queues.inbound?queues.input:null,output=queues.outbound?queues.output:null
          if(input&&output&&input.toLowerCase()===output.toLowerCase())throw Error('duplicate-queue')
          await api('connection',{...shared,channel:mode,destination:output?queues.destination||null:null,
            cloudflare:{account:queues.account,input,output,...(token?{token}:{})}})
          saved()
          return
        }
        const identity=aws.auth==='keys'?{accessKeyId:aws.accessKeyId,secretAccessKey:aws.secretAccessKey,sessionToken:aws.sessionToken}:{}
        const route={mode,auth:aws.auth,account:aws.account,region:aws.region,...identity,
          topic:sns?aws.topic:null,input:sqs&&inbound?aws.input:null,output:output?aws.output:null,
          snsErrors:sns?aws.snsErrors:null,sqsErrors:output?aws.sqsErrors:null}
        await api('connection',{...shared,channel:cloud?'aws':'https',
          destination:mode==='sns'?null:values.destination,aws:cloud?route:undefined})
        saved()
      })
    }}>
      {cloud&&<div className="awsSteps">{stages.map((s,i)=><span key={s} aria-current={i===step?'step':undefined}>
        <b>{i<step?<Check size={14}/>:i+1}</b>{t(s)}</span>)}</div>}
      {step===0&&<>
        {text('connection_key')}
        {row.networkOnly?<strong className="pair"><Orbit/>Duavia Network</strong>:
        <div className="transports">{modes.filter(([k])=>k!=='network'||has('Admin',true)).map(([key,label,Icon])=>
          <button type="button" aria-pressed={mode===key} key={key} onClick={()=>{clear();expand(false);choose(key)}}>
            <Icon/>{label}</button>)}</div>}
        {blocked&&<p role="alert">{t('network-ip')}</p>}
        {mode==='https'&&text('destination',false)}
        {!network&&<details open={advanced} onToggle={e=>expand(e.currentTarget.open)}><summary>{t('advanced')}</summary><div className="form">
          {text('callback',false)}
          <CheckBox name={t('relay')} value={values.relay} onChange={relay=>set({...values,relay})}/>
        </div></details>}
      </>}
      {step===1&&cf&&<>
        <section className="awsBox form">
          <h3 className="pair"><Cloud/>{t('cloudflare')}</h3>
          <div className="grid2">{identifier('account')}
            <label>{t('cf.token')}<input type="password" name="cfToken" required={!existing} maxLength={2048}
              placeholder={existing?t('cf.keep'):undefined} spellCheck={false} autoComplete="off"/></label>
          </div>
          <div className="grid2">{['outbound','inbound'].map(direction=><div key={direction}>
            <CheckBox name={t(direction)} value={queues[direction]} onChange={checked=>configure({...queues,[direction]:checked})}/>
            {queues[direction]&&identifier(direction==='outbound'?'output':'input')}
          </div>)}</div>
        </section>
        {queues.outbound&&text('destination',false)}
      </>}
      {step===1&&!cf&&<>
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
      {last&&!network&&<div data-ips="">
        <CheckBox name={t('restrictApiIp')} value={restricted} onChange={value=>{clear();restrict(value)}}/>
        {restricted&&<label>{t('allowed_ips')}
          <textarea required rows={3} name="allowed_ips" autoComplete="off" autoCapitalize="off" spellCheck={false}
            placeholder={t('ipFormats')} value={addresses} onChange={e=>{clear();setAddresses(e.target.value)}}/>
        </label>}
      </div>}
      {alert}
      <div className="actions">
        {step>0&&<button type="button" disabled={busy} onClick={()=>{clear();go(step-1)}}><ArrowLeft/>{t('back')}</button>}
        <button className="primary" disabled={busy||blocked||step===1&&!allowed}>
          {t(busy?'waiting':last?cloud?'connectAws':'save':'next')}{last?<Check/>:<ArrowRight/>}</button>
      </div>
    </form>
  </Dialog>
}
