import {useState,useRef} from "react"
import {ArrowRight,ArrowLeft,Check,ShieldCheck,Database,FileKey,Users,FileCode2,Cable} from "lucide-react"
import {Entry,Secret} from "./Entry"
import {SourceSetup} from "./SourceSetup"
import {sourceDoc} from "./Documentation"
import {useInstallationError} from "./InstallationError"
import {useLocale} from "./language"
import {client,Row} from "./api"

const steps=['bootstrap','domains','duaviaDatabase','accounts','dataSource','plan'] as const
const accounts=['install','runtime','dml','cdc']
const fieldHelp={
  token:'setup-token',adminOrigin:'setup-origins',apiOrigin:'setup-origins',
  certificate:'setup-cert-key',privateKey:'setup-cert-key',host:'mysql-connection',database:'mysql-connection',
  port:'cdc-server-id',serverId:'cdc-server-id',mysqlCa:'setup-ca',mysqlDsn:'source-odbc'
}
const fields=[
  ['token'],
  ['adminOrigin','apiOrigin','certificate','privateKey'],
  ['host','port','database','serverId','mysqlCa','mysqlDsn'],
  accounts.flatMap(a=>[a+'.user',a+'.password'])
]
const icons=[ShieldCheck,FileKey,Database,Users,Cable,FileCode2]

export function Setup(){
  const {lang,t}=useLocale()
  const blocked=document.body.hasAttribute('data-setup-blocked')
  const {alert,clear,report,invalid}=useInstallationError(blocked?'not-found':undefined)
  const [step,go]=useState(0),[busy,wait]=useState(false)
  const [ddl,plan]=useState<string[]>([]),[enrollment,complete]=useState('')
  const [source,configure]=useState<Row>()
  const values=useRef<Row>({port:'3306'})
  const read=(key:string)=>values.current[key]||''
  const Icon=icons[step]
  async function next(){
    clear()
    if(step<4) {go(step+1);return}
    const data:Row={language:lang}
    if(source){
      data.source={...source}
      if(source.port)data.source.port=Number(source.port)
      if(!source.ca)delete data.source.ca
    }
    for(const key of fields.flat()){
      const [group,param]=key.split('.')
      if(param)(data[group]??={})[param]=read(key)
      else data[key]=['serverId','port'].includes(key)?Number(read(key)):read(key)
    }
    if(!data.mysqlDsn)delete data.mysqlDsn
    wait(true)
    try{
      if(step===4){
        await client()('setup/doctor',data)
        plan((await client()('setup/plan',data)).ddl)
        go(5)
      }else{
        const result=await client()('setup/apply',data)
        values.current={adminOrigin:result.adminOrigin}
        configure(undefined)
        complete(result.enrollment)
      }
    }catch(e){report(e)}
    finally{wait(false)}
  }
  if(blocked)return <Entry doc="bootstrap"><div className="form"><h1>{t('setup')}</h1>{alert}</div></Entry>
  const doc=enrollment?'enrollment':step===4&&source?sourceDoc(source.driver):steps[step]
  return <Entry doc={doc} steps={!enrollment&&<div className="progress" aria-label={t('setup')}>
    {steps.map((s,i)=><i key={s} className={i<=step?'done':''} aria-current={i===step?'step':undefined}/>)}
  </div>}>
    {enrollment?<div className="form">
      <div className="pair success"><Check/>{t('ready')}</div>
      <Secret title="invite" value={enrollment}/>
      <a className="primary" href={read('adminOrigin')+'/admin'}>{t('adminCenter')} <ArrowRight/></a>
    </div>:<form className="form" key={step} inert={busy} onInvalid={invalid} onInput={clear} onSubmit={e=>{e.preventDefault();if(!busy)next()}}>
      <span className="eyebrow"><Icon size={18}/>{t('setup')} · 0{step+1} / 0{steps.length}</span><h1>{t(steps[step])}</h1>
      {step===1&&<p className="muted">{t('adminIntranet')}</p>}
      {step===5?<pre tabIndex={0}>{ddl.join(';\n\n')}</pre>:step===4?<SourceSetup source={source} change={configure}/>:<div className={step===3?'grid2':'form'}>
        {fields[step].map((key,i)=>{
          const [name,kind]=key.split('.')
          const secret=key==='token'||kind==='password'
          const type=secret?'password':key.endsWith('Origin')?'url':['port','serverId'].includes(key)?'number':'text'
          const props={'data-help':kind?'mysql-grants':fieldHelp[name as keyof typeof fieldHelp],
            required:!['mysqlCa','mysqlDsn'].includes(name),defaultValue:read(key),autoFocus:i===0,autoComplete:'off',spellCheck:false,
            onChange:(e:{target:{value:string}})=>{values.current[key]=e.target.value}}
          const label=['dml','cdc'].includes(name)?name.toUpperCase():name==='serverId'?'CDC Server ID':name==='mysqlDsn'?'MySQL ODBC DSN · '+t('optional'):t(name)
          return <label key={key}>{label}{kind?' · '+t(kind==='user'?'login':kind):''}
            {['certificate','privateKey','mysqlCa'].includes(name)?<textarea {...props} placeholder="PEM" rows={3}/>:
              <input {...props} type={type} min={1} max={key==='port'?65535:4294967295}
                pattern={key==='mysqlDsn'?'[a-zA-Z0-9._\\-]{1,64}':type==='url'?'https://[^\\/?#@]+':undefined} placeholder={type==='url'?'https://':undefined}/>}
          </label>
        })}
      </div>}
      {alert}
      <div className="actions">{step>0&&<button type="button" disabled={busy} onClick={()=>{go(step-1);clear()}}><ArrowLeft/>{t('back')}</button>}
        <button className="primary" disabled={busy}>{t(busy?'waiting':step===5?'apply':step===4?'inspect':'next')}<ArrowRight/></button></div>
    </form>}
  </Entry>
}
