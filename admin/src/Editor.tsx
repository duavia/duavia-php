import {Fragment,useState} from "react"
import {Edit3,Waypoints} from "lucide-react"
import {Secret} from "./Entry"
import {Dialog,Save,CheckBox,Select,useLoad,useWorkspace,useAction,display} from "./controls"
import {Row} from "./api"
import {useLocale} from "./language"
import {Board} from "./Drag"
import {RuleBuilder} from "./Rules"
import {Connection} from "./Connection"
import {RestMappings} from "./RestMappings"
import {Masks} from "./RestTransforms"
import {connectorDoc,type DocKey} from "./Documentation"

interface Item {view:string,row:Row,close:()=>void,saved:(id?:string)=>void}
const operations:Record<string,string>={access:'grant',scopes:'scope',
  permissions:'permission',credentials:'credential',identities:'identity'}

function editorDoc(view:string,row:Row,action=''):DocKey|undefined{
  if(action==='objectState'||action==='connectionState')return action
  if(action==='replay'||action==='abandon')return 'replay'
  if(view==='access')return action&&action!=='ungrant'?'access':'accessRoles'
  if(view==='permissions')return row.record_filter?'recordFilters':'permissions'
  if(view==='connections'){
    if(row.channel==='network')return 'invitation'
    if(row.channel==='cloudflare')return 'cloudflare'
    if(row.channel==='aws')return 'aws'
    return 'connections'
  }
  if(view==='credentials'&&action!=='revoke'){
    if(row.kind==='signature')return 'signature'
    if(row.kind==='bearer')return 'inboundCredential'
    if(row.kind==='outbound')return 'outboundCredential'
    return connectorDoc(row.kind)
  }
}

function Attempts({row}:{row:Row}){
  const {data,state}=useLoad<Row[]>('attempts',{delivery_id:row.delivery_id})
  const {t,lang}=useLocale()
  return state||<div>{data?.map(a=><div className="row line" key={a.attempt_no}>
    <span>{a.attempt_no} · {display('started_at',a.started_at,lang,t)}</span>
    <span>{a.http_status} {t(a.status)} {a.error_code}</span></div>)}</div>
}

export function Detail({view,row,close,saved,edit,open}:Item&{edit:boolean,open:()=>void}){
  const {t,lang}=useLocale()
  const {api,has,reload}=useWorkspace()
  const [action,choose]=useState(''),[secret,show]=useState('')
  const {execute,busy,alert,clear}=useAction()
  const active=row.status==='active'
  const state=view==='objects'?'objectState':'connectionState'
  const canMap=view==='connections'&&row.channel!=='network'&&has('Admin')
  if(canMap&&action==='rest')return <RestMappings connection={row} close={()=>choose('')}/>
  const doc=editorDoc(view,row,action)
  if(secret)return <Dialog doc="access" title={t('access')} close={saved}><Secret title="invite" value={secret} onClose={saved}/></Dialog>
  if(action)return <Dialog doc={doc} key={action} title={t(action===state?active?'pause':'resume':action)} close={()=>{if(!busy){clear();choose('')}}}>
    <form className="form" onSubmit={e=>{
      e.preventDefault()
      const payload={...row,active:!active,remove:action==='remove',reason:new FormData(e.currentTarget).get('reason')}
      execute(async()=>{
        const result=await api(action==='remove'?'permission':action,payload)
        if(result.secret){show(result.secret);return}
        if(view==='access')reload()
        saved()
      })
    }}>
      <code>{row.login||row.delivery_id||row.object_key||row.connection_key||row.credential_id}{action==='ungrant'?' · '+t(row.role):''}</code>
      {action==='abandon'&&<label>{t('reason')}<input name="reason" maxLength={200} required/></label>}
      {alert}<Save busy={busy} label="confirm"/>
    </form></Dialog>
  const commands:string[]=[]
  if(view==='objects'&&has('Operator',true)&&['active','paused'].includes(row.status))commands.push(state)
  if(view==='connections'&&edit)commands.push(state)
  if(view==='credentials'&&edit&&active)commands.push('revoke')
  if(view==='permissions'&&edit)commands.push('remove')
  if(view==='access'&&edit){
    if(active)commands.push('signout')
    if(row.status==='pending')commands.push('invite')
    else if(has("Admin",true))commands.push(active?'disable':'enable')
    commands.push('ungrant')
  }
  if(view==='deliveries'&&has('Operator')){
    if(['failed','blocked','accepted','abandoned','published'].includes(row.status))commands.push('replay')
    if(['failed','blocked','retry'].includes(row.status))commands.push('abandon')
  }
  return <Dialog doc={doc} title={t(view)} close={close} wide><div className="form">
    <dl className="detail">{Object.keys(row).filter(k=>k!=='differences').map(k=><Fragment key={k}><dt>{t(k)}</dt><dd>{display(k,row[k],lang,t,row)}</dd></Fragment>)}</dl>
    {row.differences&&<div className="grid2 diffs">{['before','after'].map(key=><div key={key}>
      <h3>{t(key)}</h3><pre>{JSON.stringify(JSON.parse(row.differences)[key],null,2)}</pre></div>)}</div>}
    {view==='deliveries'&&<Attempts row={row}/>}
    <div className="actions">{commands.map(k=><button key={k} onClick={()=>choose(k)}>{t(k===state?active?'pause':'resume':k)}</button>)}
      {canMap&&<button onClick={()=>choose('rest')}><Waypoints/>REST API</button>}
      {edit&&(['objects','connections','permissions'].includes(view)||view==='access'&&active)&&
        <button className="primary" onClick={open}><Edit3/>{t(view==='access'?'grant':'edit')}</button>}
    </div></div></Dialog>
}

export function Editor({view,row,close,saved,connection}:Item&{connection?:string}){
  const {t}=useLocale()
  const {api,reload}=useWorkspace()
  const {data,state}=useLoad('catalog')
  const {busy,alert,execute}=useAction()
  const [values,set]=useState<Row>({direction:'inbound',kind:'bearer',connection_id:connection,...row,
    role:'',record_filter:row.record_filter?JSON.parse(row.record_filter):null,fields:row.fields?JSON.parse(row.fields):[],
    ...(view==='permissions'?{masks:row.masks?JSON.parse(row.masks):{}}:{})})
  const [masking,editMasks]=useState(false)
  const [secret,reveal]=useState<Row>()
  const existing=Object.keys(row).length>0
  const assign=(key:string,value:any)=>set(v=>({...v,[key]:value}))
  const field=(key:string,type='text',required=true)=><label key={key}>{t(key)}
    <input required={required} type={type} autoComplete="off" value={values[key]??''} onChange={e=>assign(key,e.target.value)}/></label>
  const select=(key:string,items:(string|string[])[],fixed=false)=><Select name={t(key)} values={items.map(item=>
    Array.isArray(item)?item:[item,t(item)])} disabled={existing&&fixed||key==='operation'&&!def} value={values[key]} change={v=>{
      if(['direction','object_key'].includes(key))set(p=>({...p,[key]:v,operation:'',fields:[],record_filter:null,masks:{}}))
      else if(key==='operation')set(p=>({...p,operation:v,fields:[],masks:{}}))
      else if(key==='kind')set(p=>({...p,kind:v,credential_id:'',material:'',consumer:'',import:false}))
      else assign(key,v)
    }}/>
  const check=(key:string)=><CheckBox name={t(key)} value={values[key]} onChange={v=>assign(key,v)}/>
  const obj=data?.objects.find((item:Row)=>item.object_key===values.object_key)
  const def=obj?JSON.parse(obj.definition):null
  const source=values.direction==='outbound'?'read':values.operation
  const available:string[]=def?.operations?.[source]?.fields||[]
  const fields=values.operation==='export'?available.filter(key=>def.operations.read?.fields?.includes(key)&&def.operations.export?.fields?.includes(key)):available
  const publishing=['create','update','delete','export'].filter(op=>op!=='export'||def?.operations?.export)
  const keys:string[]=def?.identity?.localKey.filter((key:string)=>key!==def.identity.tenant?.column)||[]
  if(masking)return <Masks fields={values.fields} masks={values.masks} close={()=>editMasks(false)}
    save={masks=>{assign('masks',masks);editMasks(false)}}/>
  const doc=editorDoc(view,values)
  if(view==='connections')return data?<Connection row={row} options={data.aws} close={close} saved={saved}/>:
    <Dialog doc={doc} title={t('connections')} close={close}>{state}</Dialog>
  if(secret)return <Dialog doc={view==='access'?'access':doc} title={t(view)} close={saved}>
    {secret.credential_id&&<code>{secret.credential_id}</code>}
    <Secret value={secret.secret} title={view==='access'?'invite':'secret'} onClose={saved}/></Dialog>
  return <Dialog doc={doc} title={t(view)+' · '+t(existing?'edit':'new')} close={()=>{if(!busy)close()}} wide={['access','permissions'].includes(view)}>
    {state||<form className="form" onSubmit={e=>{
      e.preventDefault()
      execute(async()=>{
        const payload={...values}
        if(view==='access'&&!values.role)throw Error('invalid')
        if(view==='permissions'&&values.operation==='export'&&!values.fields.includes('id'))throw Error('fields-denied')
        if(view==='permissions'&&values.operation==='read'&&!values.fields.length)throw Error('fields-denied')
        if(view==='permissions')payload.masks=Object.fromEntries(Object.entries(values.masks).filter(([k])=>values.fields.includes(k)))
        if(view==='identities')payload.identity_key=keys.map(k=>values['key.'+k])
        if(!values.import&&values.kind==='signature'){delete payload.credential_id;delete payload.material}
        const result=await api(operations[view],payload)
        if(result.secret){reveal(result);return}
        if(view==='scopes'||view==='access')reload()
        saved()
      })
    }}>
      {view==='scopes'&&<>{field('scope_key')}{field('tenant_id')}</>}
      {view==='access'&&<>{existing?<strong>{row.login}</strong>:field('login')}
        <Board choices={['Admin','Designer','Operator','Auditor'].filter(r=>r!==row.role)} zones={['@user']} from={t('roles')} to={t('grant')}
          label={v=>v==='@user'?values.login||t('login'):t(v)} selected={values.role?[values.role]:[]}
          remove={()=>assign('role','')} send={role=>assign('role',role)}/></>}
      {['credentials','identities','permissions'].includes(view)&&select('connection_id',
        data?.connections.filter((c:Row)=>view!=='credentials'||c.channel!=='network').map((c:Row)=>[c.connection_id,c.connection_key]),true)}
      {view==='credentials'&&<>
        {select('kind',[['bearer','Bearer · '+t('inbound')],['signature',t('signature')],['outbound','Bearer · '+t('outbound')],
          ...Object.entries<string>(data?.connectors||{})])}
        {values.kind==='signature'&&check('import')}
        {values.kind==='signature'&&values.import&&field('credential_id')}
        {values.kind==='woocommerce'&&field('consumer','password')}
        {(values.kind==='outbound'||values.kind==='signature'&&values.import||data?.connectors?.[values.kind])&&field('material','password')}
      </>}
      {['permissions','identities'].includes(view)&&select('object_key',data?.objects.map((o:Row)=>[o.object_key,o.object_key]),true)}
      {view==='identities'&&<>{keys.map(k=><label key={k}>{k}<input required onChange={e=>assign('key.'+k,e.target.value)}/></label>)}
        {field('external_id')}</>}
      {view==='permissions'&&<>
        {select('direction',['inbound','outbound'],true)}
        {select('operation',values.direction==='outbound'?publishing:Object.keys(def?.operations||{}),true)}
        {values.operation&&fields.length>0&&<Board key={values.operation} choices={fields} zones={['@operation']} from={t('fields')} to={t('operation')}
          label={key=>key==='@operation'?t(values.operation):key} selected={values.fields}
          send={key=>assign('fields',[...values.fields,key])} remove={key=>assign('fields',values.fields.filter((f:string)=>f!==key))}/>}
        {values.operation==='read'&&values.fields.some((k:string)=>k!=='id')&&
          <button type="button" onClick={()=>editMasks(true)}>{t('masks')} · {Object.keys(values.masks).filter(k=>values.fields.includes(k)).length}</button>}
        {def&&values.operation&&<RuleBuilder rule={values.record_filter} fields={def.fields} change={rule=>assign('record_filter',rule)}/>}
      </>}
      {alert}<Save busy={busy}/>
    </form>}
  </Dialog>
}
