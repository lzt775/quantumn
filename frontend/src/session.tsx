import { useEffect, useState } from 'react'
import { watchRun, type Config, type State } from './watch'
export type { Config } from './watch'
export function Session({ config }: { config: Config }) {
  const [state, setState] = useState<State>({})
  const [session, setSession] = useState<ReturnType<typeof watchRun>>()
  useEffect(() => {
    const watcher = watchRun(config, setState)
    setSession(watcher)
    return () => watcher.close()
  }, [config])
  const { run, live, pending, error } = state
  const status = run?.status === 'running' && !live ? 'inactive' : run?.status
  return (
    <div className="line">
      <div id="lab-state" aria-live="polite">
        {status ? (
          <>
            <span className={'pill ' + status}>{config.labels[status] || status}</span>{' '}
            <strong>{run?.ticker || run?.market || '研究详情'}</strong>
          </>
        ) : !error ? (
          '读取实验…'
        ) : null}
        {error && (
          <span className="problem">
            {' '}
            {error} · 5 秒后重试 <button onClick={() => session?.read()}>重新读取</button>
          </span>
        )}
      </div>
      <div id="controls" className="actions">
        <button onClick={config.back}>← 研究记录</button>
        {run?.can_pause && (
          <button disabled={!!pending} onClick={() => session?.act('pause')}>
            暂停
          </button>
        )}
        {run?.can_resume && (
          <button disabled={!!pending} onClick={() => session?.act('resume')}>
            继续运行
          </button>
        )}
        {run?.can_stop && (
          <button disabled={!!pending} onClick={() => session?.act('stop')}>
            中断实验
          </button>
        )}
      </div>
    </div>
  )
}
