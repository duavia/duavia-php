import {useRef,useState} from 'react'
import {ClipboardPaste,FileCode2} from 'lucide-react'
import {Board} from './Drag'
import {useLocale} from './language'
import {Mapping,formats,extractFields,xmlName} from './rest'

type Props={
  m:Mapping
  patch:(update:Partial<Mapping>)=>void
  keys:string[]
  required:string[]
  sources:string[]
  load:(paths:string[])=>void
}

export function RestFields({m,patch,keys,required,sources,load}:Props){
  const {t}=useLocale()
  const input=useRef<HTMLTextAreaElement>(null)
  const [paste,toggle]=useState(false),[invalid,warn]=useState(false)
  const xml=m.format==='xml'
  const format=formats[m.format]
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
    const fields=Object.fromEntries(Object.entries(m.fields).filter(([k,v])=>keys.includes(k)&&k!==key&&(!move||v!==path)))
    patch({fields:path?{...fields,[key]:path}:fields})
  }
  const manual=(key:string,drop:()=>void,picked:string)=>{
    const value=Object.hasOwn(m.fields,key)?m.fields[key]:''
    const title=key+(required.includes(key)?' *':'')
    return picked?<button className="drop" type="button" onClick={drop}>{title}</button>:
      <label>{title}<input type="text" autoComplete="off" spellCheck={false} required={required.includes(key)}
        maxLength={512} placeholder={t('externalPath')} value={value}
        onChange={e=>assign(key,e.target.value)}/></label>
  }
  return <div className="restFields form" data-direction={m.direction}>
    <div className="row">
      <strong>{m.object_key} · {t(m.operation)} · {format}</strong>
      {m.format!=='msgpack'&&<button type="button" aria-expanded={paste}
        onClick={()=>{toggle(!paste);warn(false)}}><ClipboardPaste/>{t('pasteDocument')} {format}</button>}
    </div>
    {paste&&<div className="form restSample">
      <label>{t('localDocument')}<textarea autoFocus autoComplete="off" spellCheck={false} ref={input} rows={5}/></label>
      {invalid&&<p role="alert">{t('invalidDocument')}</p>}
      <button type="button" onClick={extract}><FileCode2/>{t('readKeys')}</button>
    </div>}
    {xml&&<label>{t('xmlRoot')}<input required maxLength={96} pattern={xmlName} autoComplete="off"
      value={m.root} onChange={e=>patch({root:e.target.value})}/></label>}
    <Board choices={sources.length?sources:keys} zones={keys} from={sources.length?format:t('matchingNames')}
      to={'Duavia · '+t('fields')} label={k=>k} send={(path,key)=>assign(key,path,true)} targetField={manual}/>
  </div>
}
