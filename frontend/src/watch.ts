export type Run = {
  status: string
  can_pause?: boolean
  can_resume?: boolean
  can_stop?: boolean
  ticker?: string
  market?: string
}
export type Config = {
  url: string
  labels: Record<string, string>
  api: (url: string, body?: object) => Promise<Run>
  refresh: () => void
  back: () => void
  display: (run: Run, live: boolean) => void
}
type Control = 'pause' | 'resume' | 'stop'
export type State = { run?: Run; live?: boolean; pending?: Control; error?: string }
const message = (error: unknown) => (error instanceof Error ? error.message : String(error))

export function watchRun(config: Config, notify: (state: State) => void) {
  let closed = false,
    timer: number | undefined,
    epoch = 0,
    current: State = {}
  function update(state: State) {
    current = state
    if (!closed) notify(state)
  }
  async function read() {
    if (closed || current.pending) return
    window.clearTimeout(timer)
    const token = ++epoch
    try {
      const run = await config.api(config.url)
      if (closed || epoch !== token) return
      const live = !!(run.can_stop || run.can_resume || ['queued', 'stopping'].includes(run.status))
      config.display(run, live)
      update({ run, live })
      if (live) timer = window.setTimeout(read, 3500)
    } catch (e) {
      if (closed || epoch !== token) return
      update({ ...current, error: message(e) })
      timer = window.setTimeout(read, 5000)
    }
  }
  async function act(action: Control) {
    if (closed || current.pending) return
    window.clearTimeout(timer)
    ++epoch
    update({ ...current, pending: action, error: undefined })
    try {
      await config.api(config.url + '/' + action, {})
      if (closed) return
      update({ ...current, pending: undefined })
      await read()
      if (!closed) config.refresh()
    } catch (e) {
      if (closed) return
      update({ ...current, pending: undefined, error: message(e) })
      timer = window.setTimeout(read, 5000)
    }
  }
  void read()
  return {
    read,
    act,
    close() {
      closed = true
      ++epoch
      window.clearTimeout(timer)
    },
  }
}
