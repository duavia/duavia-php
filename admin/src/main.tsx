import {useEffect,useState} from "react"
import {createRoot} from "react-dom/client"
import {LoaderCircle} from "lucide-react"
import {Language,initialLanguage} from "./language"
import {Login} from "./Entry"
import {Setup} from "./Setup"
import {Console} from "./Console"
import {client,Session} from "./api"
import "./base.css"

function Application(){
  const [lang,change]=useState(initialLanguage)
  const [session,set]=useState<Session|null>()
  const setup=location.pathname.startsWith('/setup')
  const login=()=>client()<Session>('session').then(set,()=>set(null))
  useEffect(()=>{
    document.documentElement.lang=lang
    localStorage.setItem('duavia.language',lang)
  },[lang])
  useEffect(()=>{
    if(setup)return
    login()
    const expire=()=>set(null)
    window.addEventListener('expired',expire)
    return ()=>window.removeEventListener('expired',expire)
  },[setup])
  return <Language.Provider value={{lang,change}}>
    {setup?<Setup/>:session?<Console session={session} reload={login} logout={()=>set(null)}/>:
      session===null?<Login onLogin={login}/>:<LoaderCircle className="spin center"/>}
  </Language.Provider>
}
createRoot(document.getElementById('root')!).render(<Application/>)
