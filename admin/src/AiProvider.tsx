import {useState,type ReactNode} from 'react'
import {ArrowLeft,KeyRound,LoaderCircle,Unplug} from 'lucide-react'
import type {Row} from './api'
import {Select} from './controls'
import {useLocale} from './language'

export type Provider={connected:boolean,provider?:string,model?:string,origin?:string}
type Props={config:Provider,busy:boolean,alert:ReactNode,back:()=>void,disconnect:()=>void,save:(settings:Row)=>void}

export function AiProvider({config,busy,alert,back,disconnect,save}:Props){
  const {t}=useLocale()
  const [provider,choose]=useState(config.provider||'OpenAI')
  const local=provider!=='OpenAI'
  return <form className="form" autoComplete="off" onSubmit={e=>{
    e.preventDefault()
    if(!busy)save({provider,...Object.fromEntries(new FormData(e.currentTarget))})
  }}>
    <Select name={t('aiProvider')} values={['OpenAI','Ollama','vLLM']} value={provider} disabled={busy} change={choose}/>
    <div key={provider} className="form" inert={busy}>
      {local&&<>
        <label>{t('aiOrigin')}<input name="origin" type="url" required maxLength={268}
          defaultValue={provider===config.provider?config.origin:''}
          placeholder={provider==='Ollama'?'http://localhost:11434':'http://localhost:8000'}/></label>
        <label>{t('aiModel')}<input name="model" required maxLength={200} autoCapitalize="off" spellCheck={false}
          defaultValue={provider===config.provider?config.model:''}/></label>
      </>}
      <label>{t('aiKeyLabel')}{local&&' · '+t('optional')}<input type="password" autoComplete="off"
        name="apiKey" maxLength={2048} required={!local} pattern="\S+"/></label>
    </div>
    {alert}
    <div className="actions">
      {config.connected&&<>
        <button type="button" disabled={busy} onClick={back}><ArrowLeft/>{t('back')}</button>
        <button type="button" disabled={busy} className="plain" onClick={disconnect}><Unplug/>{t('aiDisconnect')}</button>
      </>}
      <button type="submit" className="primary" disabled={busy}>
        {busy?<LoaderCircle className="spin"/>:<KeyRound/>}{t(config.connected?'save':'aiConnect')}
      </button>
    </div>
  </form>
}
