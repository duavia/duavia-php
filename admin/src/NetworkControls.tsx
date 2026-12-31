import {useEffect,useState} from 'react'
import {BadgeCheck,Building2,Check,Copy,Orbit,Plus,RadioTower,Route,Waypoints} from 'lucide-react'
import {CheckBox,Dialog,Save,Select,useAction,useLoad} from './controls'
import {Editor} from './Editor'
import {useLocale} from './language'
import {Actions,Company,NetworkConnection,Policy,Status,useNetwork} from './networkModel'

export function CompanyName({item}:{item:Company}){
  const {t}=useLocale()
  return <span className="dn-company">
    <span className="dn-avatar"><Building2/></span>
    <span><strong>{item.name||item.id}</strong>
      {item.verified&&<BadgeCheck className="dn-check" aria-label={t('dn.verified')}/>}
      <small>{item.domain||item.id}</small></span>
  </span>
}

export function State({value}:{value:string}){
  const {t}=useLocale()
  const color=['direct','relay','online'].includes(value)?'active':
    ['pending','waiting','review','connecting'].includes(value)?'pending':value==='rejected'?'failed':'offline'
  return <span className="status" data-state={color}>{t('dn.'+value)}</span>
}

export function Routes({value,set}:{value:Policy,set:(value:Policy)=>void}){
  const {t}=useLocale()
  const choices=[['direct',Route],['automatic',Waypoints],['relay',RadioTower]] as const
  return <fieldset className="dn-routes">
    <legend>{t('dn.route')}</legend>
    {choices.map(([key,Icon])=><label key={key} data-selected={value===key}>
      <input type="radio" name="policy" checked={key===value} value={key} onChange={()=>set(key)}/>
      <Icon/><span>{t('dn.policy.'+key)}</span>
    </label>)}
  </fieldset>
}

export function useConnection(initial=''){
  const [id,select]=useState(initial)
  const [edit,show]=useState<'connections'|'permissions'>()
  const close=()=>show(undefined)
  const editor=edit&&<Editor view={edit} row={edit==='connections'?{channel:'network',networkOnly:true}:{}}
    connection={id} close={close} saved={key=>{if(key)select(key);close()}}/>
  return {id,select,editor,add:()=>show('connections'),grant:()=>show('permissions')}
}

export function ConnectionChoice({id,select,add,unavailable}:{
  id:string,select:(id:string)=>void,add:()=>void,unavailable:string[]
}){
  const {t}=useLocale()
  const {data,state}=useLoad<{connections:(NetworkConnection&{channel:string,status:string})[]}>('catalog')
  const rows=data?.connections.filter(c=>c.channel==='network'&&c.status==='active'&&!unavailable.includes(c.connection_id))??[]
  const eligible=rows.some(c=>id===c.connection_id),first=rows.length===1?rows[0].connection_id:''
  useEffect(()=>{
    if(data&&!eligible&&id!==first)select(first)
  },[first,data,eligible,id,select])
  return <div className="dn-choice">
    {state||(rows.length>0&&<Select name={t('dn.localConnection')} value={id} change={select}
      values={rows.map(c=>[c.connection_id,c.connection_key])}/>)}
    <button type="button" className={rows.length?'icon':''} aria-label={t('dn.newConnection')}
      title={t('dn.newConnection')} onClick={add}><Plus/>{!rows.length&&t('dn.newConnection')}</button>
  </div>
}

function DNS({id,domain}:{id:string,domain:string}){
  const {t}=useLocale()
  const [copied,mark]=useState('')
  const {execute,alert}=useAction()
  const txt='duavia-network='+id
  return <div className="dn-dns">
    <strong>{t('dn.verify')}</strong>
    {['_duavia.'+domain,txt].map(value=><div key={value} className="row">
      <code>{value}</code>
      <button type="button" className="icon plain" title={t('copy')} aria-label={t('copy')+' '+value}
        onClick={()=>execute(async()=>{await navigator.clipboard.writeText(value);mark(value)})}>
        {copied===value?<Check className="success"/>:<Copy/>}
      </button>
    </div>)}
    {alert}
  </div>
}

export function Settings({data,close,saved}:Actions&{data:Status}){
  const {t}=useLocale()
  const {execute,busy,alert}=useAction()
  const request=useNetwork()
  const [listed,show]=useState(data.listed),[domain,set]=useState(data.domain)
  const [coordinator,configure]=useState(data.coordinator)
  const [remove,forget]=useState(false)
  const keep=data.tokenSet&&coordinator===data.coordinator
  return <Dialog doc="coordinator" title={t('dn.settings')} close={()=>{if(!busy)close()}}>
    <form className="form dn" inert={busy} onSubmit={event=>{
      event.preventDefault()
      const fields=new FormData(event.currentTarget)
      const name=String(fields.get('name')).trim(),token=String(fields.get('token')||'').trim()
      execute(async()=>{
        if(new TextEncoder().encode(name).length>100)throw Error('dn.nameLength')
        saved(await request('settings',{name,domain:domain.trim(),listed,
          coordinator:coordinator.trim(),...(keep&&remove?{token:''}:token?{token}:{})}))
      })
    }}>
      {data.id&&<div className="dn-key"><Orbit/><code>{data.id}</code></div>}
      <label>{t('dn.organization')}<input name="name" required maxLength={100} pattern=".*\S.*" defaultValue={data.name}/></label>
      <label>{t('dn.domain')}{!listed&&' · '+t('optional')}<input name="domain" inputMode="url" required={listed} spellCheck={false}
        maxLength={245} value={domain} onChange={e=>set(e.target.value)}/></label>
      <CheckBox name={t('dn.listed')} value={listed} onChange={show}/>
      {listed&&domain.trim()&&data.id&&(data.verified&&data.domain===domain?
        <span className="success pair"><BadgeCheck/>{t('dn.verified')}</span>:<DNS domain={domain.trim()} id={data.id}/>)}
      <label>{t('dn.coordinator')}<input name="coordinator" type="url" spellCheck={false} required pattern="wss://.+"
        value={coordinator} onChange={e=>{configure(e.target.value);forget(false)}}/></label>
      <label>{t('dn.token')} · {t('optional')}<input type="password" autoComplete="new-password" name="token" maxLength={1024} disabled={keep&&remove}
        placeholder={keep?t('dn.keepToken'):''}/></label>
      {keep&&<CheckBox name={t('dn.removeToken')} value={remove} onChange={forget}/>}
      {alert}<Save busy={busy}/>
    </form>
  </Dialog>
}
