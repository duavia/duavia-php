import {useState,useEffect,useMemo,CSSProperties,useRef} from "react"
import {Activity,Box,Cable,Fingerprint,KeyRound,SlidersHorizontal,
  ShieldCheck,History,PanelLeft,FileCog,FolderKey,Inbox,Send,Unplug,ChevronRight,
  Webhook,Layers,LogOut,Menu,Scroll,Building,Settings2,X} from "lucide-react"
import {Context,Dialog,Reorder,Select,Workspace} from "./controls"
import {Logo} from "./Entry"
import {Lang,languages,useLocale} from "./language"
import {client,Row,Session} from "./api"
import {Dashboard,Settings} from "./Dashboard"
import {Records} from "./Records"
import "./console.css"

const screens={dashboard:Activity,objects:Box,connections:Cable,permissions:SlidersHorizontal,identities:Fingerprint,
  credentials:KeyRound,inbox:Inbox,outbox:Send,deliveries:Webhook,exports:Layers,CDC:Unplug,
  migrations:FileCog,access:FolderKey,scopes:Building,audit:History,settings:ShieldCheck}

type Shell={session:Session,reload:()=>void,logout:()=>void,initialData?:Row}
export function Console(props:Shell){
  const options=Array.from(new Set(props.session.roles.map(r=>r.scope_id)))
  const [scope,setScope]=useState(options.includes("default")?'default':options[0])
  return <Desktop key={scope} {...props} options={options} scope={scope} setScope={setScope}/>
}

function Desktop({session,logout,reload,scope,options,setScope,initialData}:Shell&{options:string[],scope:string,setScope:(key:string)=>void}){
  const controller=useMemo(()=>new AbortController(),[])
  const api=useMemo(()=>client(controller.signal,scope,session.csrf),[controller,scope,session.csrf])
  const {lang,t,change,error}=useLocale()
  const [view,setView]=useState('dashboard'),[filters,filter]=useState<Row>({})
  const [prefs,setPrefs]=useState<Row|undefined>(initialData?{}:undefined),[issue,warn]=useState('')
  const [mobile,showMenu]=useState(false),[preferences,showPreferences]=useState(false)
  const menu=useRef<HTMLDialogElement>(null)
  const main=useRef<HTMLElement>(null)
  useEffect(()=>{
    api('preferences').then(data=>{
      if(controller.signal.aborted)return
      setPrefs(data)
      if(data.menu?.language&&Object.hasOwn(languages,data.menu.language))change(data.menu.language)
    },e=>{if(!controller.signal.aborted)warn(error(e))})
    return ()=>controller.abort()
  },[api])
  useEffect(()=>{if(mobile)menu.current?.showModal();else menu.current?.close()},[mobile])
  const roles=session.roles.filter(r=>r.scope_id===scope).map(r=>r.role)
  const has=(role:string,global=false)=> (!global||scope==='default')&&(roles.includes("Admin")||roles.includes(role))
  const allowed=Object.keys(screens).filter(k=>!['credentials','access','scopes'].includes(k)||has("Admin",k==='scopes'))
  const nav=prefs?.menu??{}
  const order:string[]=[...new Set<string>([...(nav.order||[]),...allowed])].filter(k=>allowed.includes(k))
  function prefer(view:string,settings:Row){
    setPrefs(p=>({...p,[view]:settings}))
    api('prefer',{view,settings}).catch(e=>warn(error(e)))
  }
  const update=(patch:Row)=>prefer('menu',{...nav,...patch})
  const open=(screen:string,criteria:Row={})=>{
    setView(screen);filter(criteria);showMenu(false);main.current?.scrollTo(0,0);main.current?.focus()
  }
  const context:Workspace={api,scope,prefs:prefs||{},prefer,has,open,reload}
  const items=<nav aria-label={t('menu')}>{order.map(k=>{
    const Icon=screens[k as keyof typeof screens]
    return <button key={k} title={t(k)} aria-label={t(k)} aria-current={k===view?'page':undefined} onClick={()=>open(k)}>
      <Icon/><span>{t(k)}</span>{k===view&&<ChevronRight className="tail"/>}</button>
  })}</nav>
  const bottom=<footer><button className="plain" aria-label={t('preferences')} title={t('preferences')}
    onClick={()=>{showMenu(false);showPreferences(true)}}><Settings2/><span>{t('preferences')}</span></button>
    <button className="plain" title={t('logout')} aria-label={t('logout')} onClick={()=>api('logout').then(logout,e=>warn(error(e)))}>
      <LogOut/><span>{t('logout')}</span></button></footer>
  return <Context.Provider value={context}>
    <div className={'workspace'+(nav.collapsed?' compact':'')} style={{'--nav':(nav.width||244)+'px'} as CSSProperties}>
      <aside className="rail"><Logo word={!nav.collapsed}/>{items}{bottom}</aside>
      <div className="stage">
        <header className="bar row"><div className="pair">
          <button className="plain icon desktop" onClick={()=>update({collapsed:!nav.collapsed})} aria-label={t('collapse')}><PanelLeft/></button>
          <button className="plain icon mobile" onClick={()=>showMenu(true)} aria-label={t('menu')}><Menu/></button>
          <span className="desktop pair"><Scroll size={16}/>Admin Center<ChevronRight size={14}/></span>
          <div className="pair tenant"><Building size={16}/>
            <select aria-label={t('scope_id')} value={scope} onChange={e=>setScope(e.target.value)}>
              {options.map(s=><option key={s}>{s}</option>)}</select>
          </div></div>
          <div className="pair"><span className="desktop">{session.user}</span><b className="avatar">{session.user[0].toUpperCase()}</b></div>
        </header>
        <main tabIndex={-1} ref={main}>
          {issue&&<p role="alert">{issue}</p>}
          {prefs&&<div className="canvas" key={view}>
            {view==='dashboard'||view==='CDC'?<Dashboard cdc={view==='CDC'} initialData={initialData}/>:view==='settings'?<Settings/>:<Records view={view} initial={filters}/>}
          </div>}
        </main>
      </div>
      <dialog className="drawer" ref={menu} onCancel={()=>showMenu(false)}>
        <div className="row"><Logo/><button className="icon" aria-label={t('close')} onClick={()=>showMenu(false)}><X/></button></div>{items}{bottom}
      </dialog>
      {preferences&&<Dialog title={t('preferences')} close={()=>showPreferences(false)}>
        <div className="form"><Select name={t('language')} value={lang} values={Object.entries(languages)}
          change={code=>{change(code as Lang);update({language:code})}}/>
          <label className="desktop">{t('width')} · {nav.width||244}px
            <input type="range" min="208" max="350" value={nav.width||244} onChange={e=>setPrefs({...prefs,menu:{...nav,width:+e.target.value}})}
              onPointerUp={()=>update({width:nav.width})} onKeyUp={()=>update({width:nav.width})}/></label>
          <div className="desktop"><h3>{t('order')}</h3><Reorder items={order} change={list=>update({order:list})}/></div>
        </div></Dialog>}
    </div>
  </Context.Provider>
}
