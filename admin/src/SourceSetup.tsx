import {CheckBox,Select} from "./controls"
import {Row} from "./api"
import {useLocale} from "./language"

const drivers=[
  ['mysql-odbc','MySQL 4.x / 5.x · ODBC'],['mysql','MySQL 5.5.3 – 9.x'],['mariadb','MariaDB'],
  ['postgresql','PostgreSQL 12+'],['sqlite','SQLite'],['oracle','Oracle · TCPS'],['sqlserver','Microsoft SQL Server · ODBC']
]
const ports:Record<string,number>={mysql:3306,mariadb:3306,postgresql:5432,oracle:2484}

export function SourceSetup({source,change}:{source?:Row,change:(source?:Row)=>void}){
  const {t}=useLocale()
  const driver=source?.driver||'native'
  function choose(driver:string){
    if(driver==='native'){change();return}
    change({driver,writes:false,...(ports[driver]?{port:ports[driver]}:{})})
  }
  const set=(key:string,value:string|boolean)=>change({...source,[key]:value})
  const field=(key:string,label=key,type='text',required=true)=><label>{t(label)}
    <input required={required} autoComplete="off" spellCheck={false} type={type}
      data-help={driver==='sqlite'?'source-sqlite':key==='dsn'?'source-odbc':
        key==='user'||key==='password'?'source-login':'source-connection'}
      min={key==='port'?1:undefined} max={key==='port'?65535:undefined}
      maxLength={key==='dsn'?64:undefined} pattern={key==='dsn'?'[a-zA-Z0-9._\\-]+':undefined}
      value={source?.[key]??''} onChange={e=>set(key,e.target.value)}/>
  </label>
  const login=(required=true)=><div className="grid2">
    {field('user','login','text',required)}{field('password','password','password',required)}
  </div>
  return <div className="form">
    <Select name={t('sourceDriver')} values={[[ 'native',t('nativeSource') ],...drivers]} value={driver} change={choose}/>
    {source&&<>
      {driver==='sqlite'?field('database','sourceFile'):['mysql-odbc','sqlserver'].includes(driver)?field('dsn','sourceDsn'):<>
        <div className="grid2">{field('host')}{field('port','port','number')}</div>
        {field('database',driver==='oracle'?'serviceName':'database')}
        {login()}
        <details open={source.ca?true:undefined}>
          <summary>{t('sourceCa')} · {t('optional')}</summary>
          <textarea aria-label={t('sourceCa')} placeholder="PEM" autoComplete="off" spellCheck={false} rows={3}
            value={source.ca||''} onChange={e=>set('ca',e.target.value)}/>
        </details>
      </>}
      {driver==='sqlserver'&&<details open={source.user||source.password?true:undefined}>
        <summary>{t('login')} · {t('optional')}</summary>
        {login(!!(source.user||source.password))}
      </details>}
      <CheckBox name={t('sourceWrites')+' · CREATE TABLE ixl_receipts'} value={source.writes} onChange={v=>set('writes',v)}/>
    </>}
  </div>
}
