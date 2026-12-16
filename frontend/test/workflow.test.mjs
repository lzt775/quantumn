import {test} from 'node:test'
import {readFileSync} from 'node:fs'
import assert from 'node:assert/strict'
import {JSDOM} from 'jsdom'
import {runInContext} from 'node:vm'

const read=name=>readFileSync(new URL('../../src/quantumn/web/static/'+name,import.meta.url),'utf8')
const order=['trading','rd_research','direct_exp_gen','coding','running','feedback','record']
const ids=['team','evidence','progress','coding','charts','review','memory']
const tick=()=>new Promise(resolve=>setTimeout(resolve,25))
function fixture(t){
  const dom=new JSDOM(read('home.html'),{runScripts:'outside-only',pretendToBeVisual:true,url:'http://127.0.0.1:8874/'})
  const w=dom.window
  w.scrollTo=()=>{}
  w.scrollBy=()=>{}
  w.HTMLElement.prototype.scrollIntoView=()=>{}
  w.ResizeObserver=class {observe(){}disconnect(){}}
  for(const name of ['workflow','katex.min','rd-report','rd-charts','rd']){
    const code=read(name+'.js')
    runInContext(code,dom.getInternalVMContext(),{filename:name+'.js'})
  }
  w.HTMLCanvasElement.prototype.getContext=()=>({measureText:text=>({width:String(text).length*8})})
  w.runApp=()=>runInContext(read('app.js'),dom.getInternalVMContext(),{filename:'app.js'})
  t.after(()=>{w.QuantumnFlow.closeSession();w.QuantumnFlow.disposeFlow();dom.window.close()})
  return w
}
function data(current='coding'){
  const stages=order.map((stage,i)=>({stage,state:i<order.indexOf(current)?'completed':current===stage?'running':'pending'}))
  return {id:'test',mode:'fin_quant',rounds:1,status:'running',can_stop:true,ticker:'588170',strategy_mode:'joint',
    question:'检验量价关系',experiments:[],timeline:{round:1,current,stages:stages.reverse()},
    progress:{events:[{stage:'direct_exp_gen',round:1,kind:'tasks',value:[{name:'test_factor',formula:'x=1'}]}]},
    research_rounds:[{round:1,trading_team:{expected_roles:['index'],reports:{index:'结论：参考 [E-abc]。'},
      role_deliveries:{index:{status:'complete',sections:[{kind:'observation',text:'观察：参考 [E-abc]。',evidence_ids:['E-abc']}],facts:[]}}},
      trading_queries:[{role:'index',evidence_id:'E-abc',request:{tool:'market_query',arguments:{}},result:{status:'success',rows:[{date:'2026-01-02',close:3}]}}],
      rd_search:{stop:'已完成'},rd_queries:[],proposal:{idea:'量价关系'}}]}
}
test('seven stages survive reordered server data, manual selection, follow, and changes of run',async t=>{
  const w=fixture(t),d=w.document
  const show=async run=>{w.renderProgress(run,run.status==='running');await tick()}
  const current=()=>d.querySelector('#research-progress').dataset.view
  const buttons=()=>[...d.querySelectorAll('.wf-track button')]
  await show(data())
  assert.equal(current(),'coding')
  assert.equal(buttons().length,7)
  assert.match(d.querySelector('.wf-task-list').textContent,/test_factor/)
  for(const [i,id] of ids.entries()){
    buttons()[i].click();await tick()
    assert.equal(current(),id)
    assert.equal(buttons()[i].getAttribute('aria-pressed'),'true')
    assert.equal(d.querySelectorAll('.rd-pane:not([hidden])').length,1)
    assert.equal(d.querySelector('#result-title').closest('section').hidden,id!=='memory')
  }
  buttons()[0].click();await tick()
  await show(data('running'))
  assert.equal(current(),'team')
  d.querySelector('.receipt-citation').click();await tick()
  assert.equal(current(),'evidence')
  d.querySelector('.return-to-role').click();await tick()
  assert.equal(current(),'team')
  d.querySelector('.wf-follow').click();await tick()
  assert.equal(current(),'charts')
  await show(data('feedback'))
  assert.equal(current(),'review')
  d.querySelector('.wf-top button').click();await tick()
  assert.equal(current(),'settings')
  await show({...data('running'),id:'second',can_stop:false,status:'cancelled'})
  assert.equal(current(),'charts')
  assert.match(d.querySelector('.wf-top').textContent,/已中断/)
  assert.equal(d.querySelector('.wf-follow'),null)
})
test('interrupted stage offers recovery without resubmitting automatically',async t=>{
  const w=fixture(t),run=data('running')
  run.timeline.resume_stage='1_coding'
  run.status='cancelled';run.can_stop=false
  w.renderProgress(run,false)
  await tick()
  assert.equal(w.document.querySelector('#resume-form').hidden,false)
  assert.equal(w.document.querySelector('#resume-submit').textContent,'从训练继续')
  assert.equal(w.document.querySelector('#resume-form').dataset.kind,'1_coding')
})

test('completed run keeps the comparison in training and the model decision in review',async t=>{
  const w=fixture(t),d=w.document,run=data('record')
  Object.assign(run,{status:'completed',can_stop:false})
  run.timeline.stages.forEach(s=>s.state='completed')
  run.progress.events.push({round:1,stage:'feedback',kind:'review',value:{decision:false,reason:'证据不足'}})
  run.progress.ledgers={sample:{kind:'auction',phase:'valid',initial:[100,100,100],days:[
    {date:'2026-01-05',equity:[97,95,96],orders:[0,0,-100],cost:[2,3,2],changed:true,gap:.01,label:-.01,score:.1},
    {date:'2026-01-06',equity:[100,101,104],orders:[0,0,0],cost:[1,2,1],changed:false,gap:-.02,label:.01,score:.1}
  ]}}
  const model=w.performanceData(run).books[0]
  assert.equal(model.changed,1)
  assert.equal(model.summary[1].cost,5)
  assert.equal(model.summary[1].draw.toFixed(3),'-5.000')
  assert.equal(model.summary[1].net.toFixed(3),'1.000')
  w.renderProgress(run,false)
  await tick()
  const buttons=d.querySelectorAll('.wf-track button')
  assert.equal(buttons[6].getAttribute('aria-pressed'),'true')
  buttons[4].click();await tick()
  assert.match(d.querySelector('.perf-kpi').textContent,/1.000%/)
  buttons[5].click();await tick()
  assert.match(d.querySelector('.rd-pane:not([hidden])').textContent,/证据不足/)
  assert.equal(d.querySelector('.perf-orders'),null)
})

test('an old poll cannot override pause or update a different run',async t=>{
  const w=fixture(t)
  const displayed=[]
  let resolveOld,resolveLatest,number=0
  const fake=async url=>{
    if(url.endsWith('/pause'))return {}
    number++
    if(number===1)return {status:'running',can_pause:true,can_stop:true}
    if(number===2)return new Promise(r=>{resolveOld=r})
    if(number===3)return {status:'paused',can_resume:true}
    return new Promise(r=>{resolveLatest=r})
  }
  const watcher=w.QuantumnFlow.watchRun({url:'test',api:fake,display:r=>displayed.push(r.status),refresh(){}},()=>{})
  await tick()
  const old=watcher.read()
  await watcher.act('pause')
  resolveOld({status:'running',can_stop:true})
  await old
  const last=watcher.read()
  watcher.close()
  resolveLatest({status:'completed'})
  await last
  assert.deepEqual(displayed,['running','paused'])
})

test('render failure does not mark a failed request as successful and retry recovers',async t=>{
  const w=fixture(t)
  let fail=true,state
  const watcher=w.QuantumnFlow.watchRun({
    url:'test',api:async()=>({status:'completed'}),display(){if(fail)throw Error('render failed')}
  },s=>{state=s})
  await tick()
  assert.match(state.error,/render failed/)
  fail=false
  await watcher.read()
  assert.equal(state.error,undefined)
  assert.equal(state.run.status,'completed')
  watcher.close()
})

test('full app opens a stopped experiment and switches to evidence without posting',async t=>{
  const w=fixture(t)
  const offline=!process.env.WORKFLOW_TEST_RUN
  const run=offline?{...data('running'),status:'cancelled',can_stop:false,files:[]}:
    await (await fetch('http://127.0.0.1:8874/api/rd/runs/fin_quant/'+process.env.WORKFLOW_TEST_RUN)).json()
  if(offline)run.timeline.resume_stage='1_coding'
  const posted=[]
  w.fetch=async(url,opts)=>{
    if(opts?.method==='POST')posted.push(url)
    return {ok:true,json:async()=>url.startsWith('/api/rd/runs/')?run:[]}
  }
  w.history.replaceState(null,'','/?run=fin_quant/'+run.id)
  w.runApp()
  const d=w.document
  for(let i=0;i<50&&!d.querySelector('.wf-track');i++)await tick()
  const header=d.querySelector('#lab-session')
  assert.ok(d.querySelector('.wf-track'),header.textContent)
  assert.match(header.textContent,/已停止/)
  assert.equal(d.querySelector('#resume-submit').textContent,'从训练继续')
  const buttons=d.querySelectorAll('.wf-track button')
  assert.equal(buttons.length,7)
  assert.equal(buttons[4].getAttribute('aria-pressed'),'true')
  buttons[1].click()
  await tick()
  assert.match(d.querySelector('.rd-pane:not([hidden])').textContent,/RD 补查/)
  d.querySelector('#controls button').click()
  await tick()
  assert.equal(d.querySelector('#lab').hidden,true)
  assert.deepEqual(posted,[])
})
