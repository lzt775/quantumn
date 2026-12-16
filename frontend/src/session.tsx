import {createRoot,type Root} from 'react-dom/client'
import {useEffect,useState} from 'react'

type Run={status:string;can_pause?:boolean;can_resume?:boolean;can_stop?:boolean;ticker?:string;market?:string}
type Config={
  url:string; labels:Record<string,string>; api:(url:string,body?:object)=>Promise<Run>;
  refresh:()=>void; back:()=>void; display:(run:Run,live:boolean)=>void
}
type Control='pause'|'resume'|'stop'
type State={run?:Run;live?:boolean;pending?:Control;error?:string}
const message=(error:unknown)=>error instanceof Error?error.message:String(error)

export function watchRun(config:Config, notify:(state:State)=>void) {
  let closed=false, timer:number|undefined, epoch=0, current:State={}
  function update(state:State){
    current=state
    if(!closed)notify(state)
  }
  async function read(){
    if(closed||current.pending)return
    window.clearTimeout(timer)
    const token=++epoch
    try{
      const run=await config.api(config.url)
      if(closed||epoch!==token)return
      const live=!!(run.can_stop||run.can_resume||['queued','stopping'].includes(run.status))
      config.display(run,live)
      update({run,live})
      if(live)timer=window.setTimeout(read,3500)
    }catch(e){
      if(closed||epoch!==token)return
      update({...current,error:message(e)})
      timer=window.setTimeout(read,5000)
    }
  }
  async function act(action:Control){
    if(closed||current.pending)return
    window.clearTimeout(timer)
    ++epoch
    update({...current,pending:action,error:undefined})
    try{
      await config.api(config.url+'/'+action,{})
      if(closed)return
      update({...current,pending:undefined})
      await read()
      if(!closed)config.refresh()
    }catch(e){
      if(closed)return
      update({...current,pending:undefined,error:message(e)})
      timer=window.setTimeout(read,5000)
    }
  }
  void read()
  return {read,act,close(){closed=true;++epoch;window.clearTimeout(timer)}}
}

function Session({config}:{config:Config}){
  const [state,setState]=useState<State>({})
  const [session,setSession]=useState<ReturnType<typeof watchRun>>()
  useEffect(()=>{
    const watcher=watchRun(config,setState)
    setSession(watcher)
    return ()=>watcher.close()
  },[config])
  const {run,live,pending,error}=state
  const status=run?.status==='running'&&!live?'inactive':run?.status
  return <div className="line">
    <div id="lab-state" aria-live="polite">
      {status?<><span className={'pill '+status}>{config.labels[status]||status}</span> <strong>{run?.ticker||run?.market||'研究详情'}</strong></>:!error?'读取实验…':null}
      {error&&<span className="problem"> {error} · 5 秒后重试 <button onClick={()=>session?.read()}>重新读取</button></span>}
    </div>
    <div id="controls" className="actions">
      <button onClick={config.back}>← 研究记录</button>
      {run?.can_pause&&<button disabled={!!pending} onClick={()=>session?.act('pause')}>暂停</button>}
      {run?.can_resume&&<button disabled={!!pending} onClick={()=>session?.act('resume')}>继续运行</button>}
      {run?.can_stop&&<button disabled={!!pending} onClick={()=>session?.act('stop')}>中断实验</button>}
    </div>
  </div>
}

let controlRoot:Root|undefined
export function startSession(host:HTMLElement,config:Config){
  closeSession()
  controlRoot=createRoot(host)
  controlRoot.render(<Session config={config}/>)
}
export function closeSession(){
  controlRoot?.unmount()
  controlRoot=undefined
}
