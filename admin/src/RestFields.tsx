import {useRef,useState} from 'react'
import {ClipboardPaste,FileCode2,Workflow} from 'lucide-react'
import {Board} from './Drag'
import {useLocale} from './language'
import {Mapping,Profile,formats,extractFields,xmlName} from './rest'

type Props={
  m:Mapping
  patch:(update:Partial<Mapping>)=>void
  keys:string[]
  required:string[]
  sources:string[]
  load:(paths:string[])=>void
  profile?:Profile
  mandatory:string[]
  assigned:Set<string>
  transform:()=>void
}

export function RestFields({m,patch,keys,required,sources,load,profile,mandatory,assigned,transform}:Props){
  const {t}=useLocale()
  const input=useRef<HTMLTextAreaElement>(null)
  const [paste,toggle]=useState(false),[invalid,warn]=useState(false)
  const xml=m.format==='xml'
  const ixl=m.format==='ixl'
  const format=profile?.label||formats[m.format]
  const choices=ixl?keys:profile?[...new Set([...mandatory,...profile.fields])]:sources.length?sources:keys
  const palette=ixl?keys.filter(k=>k!=='id'):profile?choices.filter(k=>!assigned.has(k)):choices
  const label=(path:string)=>path+(mandatory.includes(path)?' *':'')
  function extract(){
    if(!input.current)return
    try{
      const data=extractFields(input.current.value,xml)
      input.current.value=''
      load(data.paths)
      if(xml)patch({root:data.root})
      warn(false);toggle(false)
    }catch{warn(true)}
  }
  function assign(key:string,path:string,move=false){
    if(ixl&&(key==='id'||path==='id'))return
    if(profile?.document&&path&&(key==='id')!==(path==='documentId'))return
    const fields=Object.fromEntries(Object.entries(m.fields).filter(([k,v])=>keys.includes(k)&&k!==key&&(!move||v!==path)))
    if(ixl&&path&&m.fields[key]){
      const previous=keys.find(k=>m.fields[k]===path)
      if(previous)fields[previous]=m.fields[key]
    }
    patch({fields:path?{...fields,[key]:path}:fields})
  }
  const manual=(key:string,drop:()=>void,picked:string)=>{
    const value=Object.hasOwn(m.fields,key)?m.fields[key]:''
    const fixed=ixl&&key==='id'
    const title=key+(required.includes(key)||fixed?' *':'')
    if(fixed)return <label>{title}<select disabled value={value}><option value="id">id</option></select></label>
    if(picked)return <button className="drop" type="button" onClick={drop}>{title}</button>
    if(profile)return <label>{title}<select required={required.includes(key)} value={value}
      onChange={e=>assign(key,e.target.value,true)}>
      <option value="">·</option>
      {choices.map(path=><option key={path} value={path}
        disabled={ixl?path==='id':profile?.document?(key==='id')!==(path==='documentId'):value!==path&&assigned.has(path)}>{label(path)}</option>)}
    </select></label>
    return <label>{title}<input type="text" autoComplete="off" spellCheck={false} required={required.includes(key)}
        maxLength={512} placeholder={t('externalPath')} value={value}
        onChange={e=>assign(key,e.target.value)}/></label>
  }
  return <div className="restFields form" data-direction={m.direction}>
    <div className="row">
      <strong>{m.object_key} · {t(m.operation)} · {format}</strong>
      {m.format==='json'&&Object.keys(m.fields).some(k=>k!=='id')&&
        <button type="button" onClick={transform}><Workflow/>{t('transforms')} · {Object.keys(m.transforms||{}).length}</button>}
      {!!mandatory.length&&<span className="profileCount">* {t('required')} · {mandatory.filter(k=>assigned.has(k)).length}/{mandatory.length}</span>}
      {!profile&&m.format!=='msgpack'&&<button type="button" aria-expanded={paste}
        onClick={()=>{toggle(!paste);warn(false)}}><ClipboardPaste/>{t('pasteDocument')} {format}</button>}
    </div>
    {paste&&<div className="form restSample">
      <label>{t('localDocument')}<textarea autoFocus autoComplete="off" spellCheck={false} ref={input} rows={5}/></label>
      {invalid&&<p role="alert">{t('invalidDocument')}</p>}
      <button type="button" onClick={extract}><FileCode2/>{t('readKeys')}</button>
    </div>}
    {xml&&<label>{t('xmlRoot')}<input required maxLength={96} pattern={xmlName} autoComplete="off"
      value={m.root} onChange={e=>patch({root:e.target.value})}/></label>}
    <Board choices={palette} zones={keys}
      from={profile?t('externalFields'):sources.length?format:t('matchingNames')}
      to={'Duavia · '+t('fields')} label={label} send={(path,key)=>assign(key,path,true)} targetField={manual}/>
  </div>
}
