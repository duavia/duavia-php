import {useState} from 'react'
import {BookUser,ChevronRight,Clock3,FileUp,Handshake,Mail,MailPlus,Orbit,RefreshCw,
  Search,Settings2,ShieldOff} from 'lucide-react'
import {Header} from './controls'
import {useLocale} from './language'
import {Company,Status,Ticket,useStatus} from './networkModel'
import {CompanyName,Settings,State} from './NetworkControls'
import {CancelInvite,Partner} from './NetworkPartner'
import {Invite} from './NetworkInvitation'
import './network.css'

const tabs=[['partners',Handshake],['invites',Mail],['directory',BookUser]] as const
type Tab=typeof tabs[number][0]
type Popup={view:'settings'|'import'}|{view:'invite',recipient?:Company}|{view:'cancel',ticket:Ticket}|{view:'partner',id:string}

function NodeArt({online}:{online:boolean}){
  return <svg className="dn-art" viewBox="0 0 310 120" aria-hidden="true" data-online={online}>
    <g fill="none" strokeLinecap="round" strokeLinejoin="round">
      {[16,60,104].map(y=><g key={y}>
        <path d={'M26 '+y+' C105 '+y+' 80 60 155 60 S210 '+y+' 282 '+y}/>
        <path className="dn-flow" pathLength="100" d={'M26 '+y+' C105 '+y+' 80 60 155 60 S210 '+y+' 282 '+y}/>
        <circle cx="26" cy={y} r="5"/><circle cx="282" cy={y} r="5"/>
      </g>)}
      <circle cx="155" cy="60" r="32"/><circle cx="155" cy="60" r="23"/>
      <path d="M143 55h23l-6-6m7 16h-23l6 6" stroke="white" strokeWidth="3"/>
    </g>
  </svg>
}

export default function DuaviaNetwork(){
  const {t,lang}=useLocale()
  const {data,issue,changed,busy,live,refresh}=useStatus()
  const [tab,view]=useState<Tab>('partners'),[text,search]=useState('')
  const [dialog,show]=useState<Popup>()
  const close=()=>show(undefined)
  const saved=(next?:Status)=>{close();changed(next)}
  const controls={close,saved}
  const ready=!!data?.name&&!!data.coordinator
  const filter=text.trim().toLocaleLowerCase()
  const matches=(item:Company)=>[item.name,item.domain,item.id].some(v=>v?.toLocaleLowerCase().includes(filter))
  const peers=[...(data?.peers||[])].sort((a,b)=>a.name.localeCompare(b.name,lang)||a.id.localeCompare(b.id))
  const invites=[...(data?.invites||[])].sort((a,b)=>a.expires-b.expires)
  const directory=data?.directory||[]
  const active=peers.filter(p=>p.state==='direct'||p.state==='relay')
  const awaiting=peers.filter(p=>p.state==='pending'||p.state==='review')
  const selected=dialog?.view==='partner'&&peers.find(p=>p.id===dialog.id)
  const available=directory.filter(item=>item.id!==data?.id&&!peers.some(p=>p.id===item.id)&&!invites.some(i=>i.to===item.id))
  const list=tab==='partners'?[...awaiting,...peers.filter(p=>!awaiting.includes(p))]:available
  const results=list.filter(matches)
  const counts={partners:peers.length,invites:invites.length,directory:available.length}
  function select(next:Tab){
    view(next);search('')
    if(next==='directory')refresh(true)
  }
  return <div className="form dn">
    <Header title="Duavia Network">
      <button className="icon" aria-label={t('refresh')} disabled={busy} onClick={()=>refresh(tab==='directory')}>
        <RefreshCw className={busy?'spin':''}/>
      </button>
      {ready&&<>
        <button onClick={()=>show({view:'import'})}><FileUp/>{t('dn.import')}</button>
        <button className="primary" onClick={()=>show({view:'invite'})}><MailPlus/>{t('dn.invite')}</button>
      </>}
    </Header>
    {issue&&<p role="alert">{issue}</p>}
    {data&&<>
      <section className="dn-instance">
        <NodeArt online={data.online}/>
        <div className="dn-profile">
          {data.name?<CompanyName item={data}/>:<h2 className="pair"><Orbit/>{t('dn.setup')}</h2>}
          {ready&&<span className="pair">
            <State value={data.online?'online':'offline'}/>
            <small>{data.coordinator}</small>
          </span>}
        </div>
        <div className="dn-stat">
          {ready&&<span aria-live="polite">
            <strong>{active.length}<small> / {peers.length}</small></strong>{t('dn.connected')}
          </span>}
          <button onClick={()=>show({view:'settings'})}><Settings2/>{t(ready?'settings':'dn.setup')}</button>
        </div>
      </section>
      {ready&&<section className="panel dn-body">
        <div className="dn-tabs">
          {tabs.map(([key,Icon])=><button key={key} aria-pressed={tab===key} onClick={()=>select(key)}>
            <Icon/>{t('dn.'+key)}<b>{counts[key]}</b>
          </button>)}
          {live&&<span className="live">{t('live')}</span>}
        </div>
        {tab==='invites'?<>
          {!invites.length&&<p className="quiet">{t('dn.noInvites')}</p>}
          {invites.map(invite=><div key={invite.code} className="dn-ticket">
            <span className="dn-company"><span className="dn-avatar"><Mail/></span>
              <span><strong>{directory.find(d=>d.id===invite.to)?.name||invite.connection}</strong>
                <small className="pair"><Clock3 size={14}/>{t('expires_at')} {new Date(invite.expires*1000).toLocaleString(lang)}</small>
              </span>
            </span>
            <span className="muted">{t('dn.policy.'+invite.policy)}</span>
            <button type="button" onClick={()=>show({view:'cancel',ticket:invite})}><ShieldOff/>{t('dn.cancel')}</button>
          </div>)}
        </>:<>
          {(tab==='directory'||list.length>6||text)&&<label className="dn-search">
            <Search size={16}/><input type="search" aria-label={t('dn.search')} placeholder={t('dn.search')}
              value={text} onChange={e=>search(e.target.value)}/>
          </label>}
          {!results.length&&<p className="quiet">{t(text?'empty':tab==='partners'?'dn.noPartners':'dn.noResults')}</p>}
          {results.map(item=>{
            const peer=tab==='partners'?peers.find(p=>p.id===item.id):undefined
            return <button key={item.id} className="dn-person" onClick={()=>peer?
              show({view:'partner',id:peer.id}):show({view:'invite',recipient:item})}>
              <CompanyName item={item}/>
              {peer?<><span className="muted">{t('dn.policy.'+peer.policy)}</span>
                <State value={peer.state}/><ChevronRight/></>:<span className="pair"><MailPlus/>{t('dn.invite')}</span>}
            </button>
          })}
        </>}
      </section>}
      {dialog?.view==='settings'&&<Settings data={data} {...controls}/>}
      {(dialog?.view==='invite'||dialog?.view==='import')&&<Invite status={data} importing={dialog.view==='import'}
        recipient={dialog.view==='invite'?dialog.recipient:undefined} {...controls}/>}
      {dialog?.view==='cancel'&&<CancelInvite ticket={dialog.ticket} {...controls}/>}
      {selected&&<Partner key={selected.id} peer={selected} status={data} {...controls}/>}
    </>}
  </div>
}
