import {useMemo,useState} from 'react'
import {ArrowLeft,ChevronDown,KeyRound,LoaderCircle,ShieldCheck,Sparkles,Unplug} from 'lucide-react'
import type {Row} from './api'
import {Dialog,Select,useAction,useLoad,useWorkspace} from './controls'
import {Board} from './Drag'
import {useLocale} from './language'
import {maxTables,proposalDefinition,relatedTables,removeTable,rootChoices} from './proposal'
import {AiPreview} from './AiPreview'
import {PartnerFlow} from './PartnerFlow'

interface Props {
  tables:Row[]
  root:string
  references:Row[]
  close:()=>void
  finish:()=>void
  accept:(proposal:Row)=>void
}

export function AiAssistant(props:Props){
  const {data,state}=useLoad<{connected:boolean}>('aiSettings')
  const {t}=useLocale()
  if(!data)return <Dialog title={t('aiTitle')} close={props.close}>{state}</Dialog>
  return <Assistant {...props} initial={data.connected}/>
}

function Assistant({tables,root,references,close,finish,accept,initial}:Props&{initial:boolean}){
  const {api}=useWorkspace()
  const {lang,t}=useLocale()
  const {execute,busy,alert,clear}=useAction()
  const [connected,online]=useState(initial)
  const [screen,navigate]=useState(initial?'aiTitle':'aiKey')
  const [description,describe]=useState('')
  const [manual,setManual]=useState(false)
  const roots=useMemo(()=>rootChoices(tables),[tables])
  const [selected,choose]=useState<string[]>(()=>roots.includes(root)?[root]:[])
  const [suggestion,preview]=useState<Row>()
  const [partner,setPartner]=useState('')
  const step=(next:string)=>{clear();navigate(next)}
  const back=()=>step('aiTitle')
  const configure=(apiKey:string)=>execute(async()=>{
    const result=await api<{connected:boolean}>('aiSettings',{apiKey})
    if(result.connected!==Boolean(apiKey))throw new Error('ai-config')
    online(result.connected)
    if(result.connected)back()
    else close()
  })
  const trimmed=description.trim()
  const ready=manual?selected.length>0:trimmed.length>0
  const suggest=()=>execute(async()=>{
    const request={language:lang,description:trimmed,...(manual?{tables:selected}:{})}
    const {proposal}=await api('aiSuggest',request)
    const definition=proposalDefinition(proposal,tables,manual?selected:[])
    if(references.some(item=>item.key===definition.key))throw new Error('aiDuplicate')
    if(typeof proposal.partner!=='string')throw new Error('ai-response')
    setPartner(proposal.partner.trim())
    preview(definition)
    step('aiPreview')
  })
  const options=useMemo(()=>manual&&selected.length<maxTables?relatedTables(tables,selected):[],[manual,tables,selected])
  if(screen==='partnerCredentials'&&suggestion&&partner)return <PartnerFlow partner={partner} definition={suggestion}
    back={()=>step('aiPreview')} close={close} finish={finish}/>
  const wide=screen==='aiPreview'||screen==='aiTitle'
  return <Dialog wide={wide} key={screen} title={t(screen)} close={()=>{if(!busy)close()}}>
    {screen==='aiKey'&&<form className="form" autoComplete="off" onSubmit={e=>{
      e.preventDefault()
      const key=String(new FormData(e.currentTarget).get('apiKey')??'').trim()
      if(key)configure(key)
    }}>
      <label>{t('aiKeyLabel')}<input type="password" autoComplete="off" name="apiKey" maxLength={2048} required pattern="\S+" disabled={busy}/></label>
      {alert}
      <div className="actions">
        {connected&&<>
          <button type="button" disabled={busy} onClick={back}><ArrowLeft/>{t('back')}</button>
          <button type="button" disabled={busy} className="plain" onClick={()=>step('aiDisconnect')}><Unplug/>{t('aiDisconnect')}</button>
        </>}
        <button type="submit" className="primary" disabled={busy}>
          {busy?<LoaderCircle className="spin"/>:<KeyRound/>}{t(connected?'aiReplace':'aiConnect')}
        </button>
      </div>
    </form>}
    {screen==='aiDisconnect'&&<div className="form">
      <p>{t('aiForget')}</p>{alert}
      <div className="actions">
        <button type="button" disabled={busy} onClick={()=>step('aiKey')}><ArrowLeft/>{t('back')}</button>
        <button type="button" className="primary" disabled={busy} onClick={()=>configure('')}>
          {busy?<LoaderCircle className="spin"/>:<Unplug/>}{t('aiDisconnect')}
        </button>
      </div>
    </div>}
    {screen==='aiTitle'&&<div className="form aiPrompt" aria-busy={busy}>
      <div className="form aiSelection" inert={busy}>
        <label className="aiDescription">
          <span>{t('aiDescription')}{manual&&<small>{t('optional')}</small>}</span>
          <textarea value={description} required={!manual} maxLength={3000} rows={4} aria-describedby="ai-notice"
            placeholder={t('aiExample')} onChange={e=>{clear();describe(e.target.value)}}/>
        </label>
        <div>
          <button type="button" className="aiToggle" aria-controls="ai-tables" aria-expanded={manual}
            onClick={()=>{clear();setManual(!manual)}}><ChevronDown/>{t('aiManual')}</button>
          <div id="ai-tables">{manual&&<div className="form">
            {roots.length?<Select name={t('root')} values={roots} value={selected[0]}
              change={name=>{clear();choose([name])}}/>:<p className="muted">{t('aiNoRoot')}</p>}
            {(options.length>0||selected.length>1)&&<Board choices={options} zones={options.length?['@linked']:[]}
              key={selected[0]} label={v=>v==='@linked'?t('aiInclude'):v} selected={selected.slice(1)}
              from={t('aiRelated')} to={t('aiSelected')+' · '+(selected.length-1)+'/'+(maxTables-1)}
              send={name=>{clear();choose([...selected,name])}}
              remove={name=>{clear();choose(removeTable(tables,selected,name))}}/>}
          </div>}</div>
        </div>
      </div>
      <div className="aiNotice"><ShieldCheck size={21}/><p id="ai-notice">{t(manual?'aiPrivacy':'aiCatalogPrivacy')}</p></div>
      <div className="aiSubmit">
        {alert}
        <div className="actions">
          <button type="button" className="plain" disabled={busy} onClick={()=>step('aiKey')}><KeyRound/>{t('aiKey')}</button>
          <button type="button" className="primary" disabled={!ready||busy} onClick={suggest}>
            {busy?<LoaderCircle className="spin"/>:<Sparkles/>}{t(busy?'aiWaiting':'aiGenerate')}
          </button>
        </div>
      </div>
    </div>}
    {screen==='aiPreview'&&suggestion&&<AiPreview definition={suggestion} partner={partner} onBack={back}
      onAccept={()=>partner?step('partnerCredentials'):accept(suggestion)}/>}
  </Dialog>
}
