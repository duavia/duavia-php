import {lazy,Suspense,useState,useEffect,useMemo,CSSProperties,useRef} from "react"
import {Activity,Box,Cable,Fingerprint,KeyRound,SlidersHorizontal,
  ShieldCheck,History,PanelLeft,FileCog,FolderKey,Inbox,Send,Unplug,ChevronRight,
  Webhook,Layers,LogOut,Menu,Scroll,Building,Settings2,X,LoaderCircle,RefreshCw,
  Workflow,FlaskConical,Network,GitCompareArrows,DatabaseZap,Orbit} from "lucide-react"
import {Context,Dialog,Reorder,Select,Workspace} from "./controls"
import {Logo} from "./Entry"
import {Documentation,type DocKey} from "./Documentation"
import {Lang,languages,useLocale} from "./language"
import {client,Row,Session} from "./api"
import {Dashboard,Settings} from "./Dashboard"
import {Records} from "./Records"
import BusinessLogic from "./BusinessLogic"
import Simulation from "./Simulation"
import SchemaImpact from "./SchemaImpact"
import Reconciliation from "./Reconciliation"
import NativeCdc from "./NativeCdc"
import "./console.css"

const DuaviaNetwork=lazy(()=>import('./Network'))
const tools={network:Orbit,businessLogic:Workflow,simulation:FlaskConical,impact:Network,reconciliation:GitCompareArrows,nativeCdc:DatabaseZap}
const screens={dashboard:Activity,objects:Box,connections:Cable,permissions:SlidersHorizontal,identities:Fingerprint,
  ...tools,
  credentials:KeyRound,inbox:Inbox,outbox:Send,deliveries:Webhook,exports:Layers,CDC:Unplug,
  migrations:FileCog,access:FolderKey,scopes:Building,audit:History,settings:ShieldCheck}

type Shell={session:Session,reload:()=>void,logout:()=>void,initialData?:Row}
export function Console(props:Shell){
  const options=Array.from(new Set(props.session.roles.map(r=>r.scope_id)))
  const [selected,setScope]=useState('default')
  const scope=options.includes(selected)?selected:options[0]
  return <Desktop key={scope} {...props} options={options} scope={scope} setScope={setScope}/>
}

function Desktop({session,logout,reload,scope,options,setScope,initialData}:Shell&{options:string[],scope:string,setScope:(key:string)=>void}){
  const controller=useMemo(()=>new AbortController(),[scope,session.csrf])
  const api=useMemo(()=>client(controller.signal,scope,session.csrf),[controller,scope,session.csrf])
  const {lang,t,change,error}=useLocale()
  const [screen,setView]=useState('dashboard'),[filters,filter]=useState<Row>({})
  const [doc,guide]=useState<DocKey>()
  const [revision,navigate]=useState(0),[attempt,retry]=useState(0)
  const [prefs,setPrefs]=useState<Row|undefined>(initialData?{}:undefined),[issue,warn]=useState('')
  const [mobile,showMenu]=useState(false),[preferences,showPreferences]=useState(false)
  const menu=useRef<HTMLDialogElement>(null)
  const main=useRef<HTMLElement>(null)
  const writes=useRef(Promise.resolve())
  const [saving,indicate]=useState(false),[leaving,leave]=useState(false)
  useEffect(()=>()=>controller.abort(),[controller])
  useEffect(()=>{
    warn('')
    api('preferences').then(data=>{
      if(controller.signal.aborted)return
      setPrefs(data)
      if(data.menu?.language&&Object.hasOwn(languages,data.menu.language))change(data.menu.language)
    },e=>{if(!controller.signal.aborted)warn(error(e))})
  },[api,attempt])
  function closeMenu(){menu.current?.close();showMenu(false)}
  useEffect(()=>{
    if(!mobile)return
    menu.current?.showModal()
    const phone=matchMedia('(max-width:1020px)')
    phone.addEventListener('change',closeMenu)
    return ()=>phone.removeEventListener('change',closeMenu)
  },[mobile])
  const roles=session.roles.filter(r=>r.scope_id===scope).map(r=>r.role)
  const has=(role:string,global=false)=> (!global||scope==='default')&&(roles.includes("Admin")||roles.includes(role))
  const allowed=Object.keys(screens).filter(k=>!Object.hasOwn(tools,k)&&!['credentials','access','scopes'].includes(k)
    ||has("Admin",['scopes','impact','nativeCdc','network'].includes(k)))
  const view=allowed.includes(screen)?screen as keyof typeof screens:'dashboard'
  const nav=prefs?.menu??{}
  const order:string[]=[...new Set<string>([...(nav.order||[]),...allowed])].filter(k=>allowed.includes(k))
  function prefer(view:string,settings:Row){
    if(leaving)return
    warn('');indicate(true)
    setPrefs(p=>({...p,[view]:settings}))
    const pending=writes.current.then(async()=>{await api('prefer',{view,settings})})
      .catch(e=>{if(!controller.signal.aborted)warn(error(e))})
    writes.current=pending
    pending.then(()=>{if(writes.current===pending)indicate(false)})
  }
  const update=(patch:Row)=>prefer('menu',{...nav,...patch})
  const open=(screen:string,criteria:Row={})=>{
    if(!allowed.includes(screen)||leaving)return
    closeMenu()
    if(screen!==view||screen!=='settings')navigate(i=>i+1)
    setView(screen);filter(criteria);main.current?.scrollTo(0,0);main.current?.focus()
  }
  async function signOut(){
    closeMenu();leave(true);warn('');main.current?.scrollTo(0,0)
    try{await writes.current;await api('logout');logout()}
    catch(e){leave(false);warn(error(e))}
  }
  const context:Workspace={api,scope,view,guide,prefs:prefs||{},prefer,has,open,reload}
  const items=<nav aria-label={t('menu')}>{order.map(k=>{
    const Icon=screens[k as keyof typeof screens]
    return <button key={k} title={t(k)} aria-label={t(k)} aria-current={k===view?'page':undefined} onClick={()=>open(k)}>
      <Icon/><span>{t(k)}</span>{k===view&&<ChevronRight className="tail"/>}</button>
  })}</nav>
  const bottom=<footer><button className="plain" aria-label={t('preferences')} title={t('preferences')}
    disabled={!prefs||leaving} onClick={()=>{closeMenu();showPreferences(true)}}><Settings2/><span>{t('preferences')}</span></button>
    <button className="plain" title={t('logout')} aria-label={t('logout')} disabled={leaving} onClick={signOut}>
      {leaving?<LoaderCircle className="spin"/>:<LogOut/>}<span>{t('logout')}</span></button></footer>
  return <Context.Provider value={context}>
    <div className={'workspace'+(nav.collapsed?' compact':'')} style={{'--nav':(nav.width||244)+'px'} as CSSProperties}>
      <aside className="rail"><Logo word={!nav.collapsed}/>{items}{bottom}</aside>
      <div className="stage">
        <header className="bar row"><div className="pair">
          <button className="plain icon desktop" disabled={!prefs||leaving} onClick={()=>update({collapsed:!nav.collapsed})} aria-label={t('collapse')}><PanelLeft/></button>
          <button className="plain icon mobile" aria-controls="drawer" aria-expanded={mobile} onClick={()=>showMenu(true)} aria-label={t('menu')}><Menu/></button>
          <span className="desktop pair"><Scroll size={16}/>{t('adminCenter')}<ChevronRight size={14}/></span>
          <div className="pair tenant"><Building size={16}/>
            <select aria-label={t('scope_id')} disabled={leaving||saving} value={scope} onChange={e=>setScope(e.target.value)}>
              {options.map(s=><option key={s}>{s}</option>)}</select>
          </div></div>
          <div className="pair"><Documentation doc={doc??view}/><span className="desktop">{session.user}</span><b className="avatar">{session.user[0].toUpperCase()}</b></div>
        </header>
        <main tabIndex={-1} ref={main}>
          {issue&&!preferences&&<p role="alert">{issue}</p>}
          {!prefs&&issue&&<button onClick={()=>retry(i=>i+1)}><RefreshCw/>{t('refresh')}</button>}
          {(!prefs&&!issue||leaving)&&<LoaderCircle className="spin"/>}
          {prefs&&!leaving&&<div className="canvas" key={revision}>
            {view==='dashboard'||view==='CDC'?<Dashboard cdc={view==='CDC'} initialData={initialData}/>:
              view==='settings'?<Settings/>:view==='network'?<Suspense fallback={<LoaderCircle className="spin"/>}><DuaviaNetwork/></Suspense>:view==='businessLogic'?<BusinessLogic/>:
              view==='simulation'?<Simulation initial={filters}/>:view==='impact'?<SchemaImpact initial={filters}/>:
              view==='reconciliation'?<Reconciliation/>:view==='nativeCdc'?<NativeCdc/>:<Records view={view} initial={filters}/>}
          </div>}
        </main>
      </div>
      <dialog className="drawer" id="drawer" aria-label={t('menu')} ref={menu} onCancel={closeMenu}>
        <div className="row"><Logo/><button className="icon" aria-label={t('close')} onClick={closeMenu}><X/></button></div>{items}{bottom}
      </dialog>
      {preferences&&<Dialog doc="preferences" title={t('preferences')} close={()=>showPreferences(false)}>
        <div className="form" aria-busy={saving}>{issue&&<p role="alert">{issue}</p>}
          <Select name={t('language')} value={lang} values={Object.entries(languages)}
          change={code=>{change(code as Lang);update({language:code})}}/>
          <label className="desktop">{t('width')} · {nav.width||244}px
            <input type="range" min="208" max="350" value={nav.width||244} onChange={e=>setPrefs({...prefs,menu:{...nav,width:+e.target.value}})}
              onPointerUp={e=>update({width:+e.currentTarget.value})} onKeyUp={e=>update({width:+e.currentTarget.value})}/></label>
          <div><h3>{t('order')}</h3><Reorder items={order} change={list=>update({order:list})}/></div>
        </div></Dialog>}
    </div>
  </Context.Provider>
}
