export type Row = Record<string,any>
export type Client = <T=Row>(action:string,body?:Row)=>Promise<T>
export type Session = {user:string,roles:{scope_id:string,role:string}[],csrf:string}

export function client(signal?:AbortSignal,scope='',csrf=''):Client {
  return async <T>(action:string,body:Row={})=>{
    const route = action.startsWith('setup/') ? '/'+action : '/admin/service/'+action
    const response = await fetch(route,{method:'POST',signal,cache:'no-store',credentials:'same-origin',
      headers:{'Content-Type':'application/json','X-Scope':scope,'X-CSRF':csrf},body:JSON.stringify(body)})
    if(!response.ok){
      const error=await response.json().catch(()=>({}))
      if(response.status===401&&csrf) window.dispatchEvent(new Event('expired'))
      throw new Error(error.code||error.type?.split('/').pop()||String(response.status))
    }
    return response.status===204?{} as T:await response.json()
  }
}
