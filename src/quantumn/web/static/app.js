"use strict";
(()=>{
const $=id=>document.getElementById(id);
function node(tag,text,cls) {
  const n=document.createElement(tag);
  if(text!=null)n.textContent=text;
  if(cls)n.className=cls;
  return n;
}
const paths={
  plus:"M5 12h14M12 5v14",menu:"M3 5h18M3 12h18M3 19h18",route:"M4 6h8l3 4h5M4 18h8l3-4h5M17 7l3 3-3 3M17 11l3 3-3 3",grid:"M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",pulse:"M2 13h5l3-9 4 16 3-7h5",comparison:"M4 18V8m7 10V4m7 14v-7",
  spark:'M11 2l2.5 7.5L21 12l-7.5 2.5L11 22l-2.5-7.5L1 12l7.5-2.5zM19 2v5M16.5 4.5h5',
  sliders:'M4 7h8m4 0h4M4 17h3m4 0h9M16 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M11 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  chart:'M3 3v18h18M6 15l5-6 4 3 6-8M16 4h5v5',
  history:'M3 5v5h5M3 10a9 9 0 1 1 1 7M12 7v5l4 2',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
  refresh:'M4 11a8 8 0 0 1 14-4l2 2m0-5v5h-5M20 13a8 8 0 0 1-14 4l-2-2m0 5v-5h5',
  rd:'M9 3h6M10 3v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M7 15h10',
  tools:'M3 5a9 3 0 0 0 18 0 9 3 0 0 0-18 0v14a9 3 0 0 0 18 0V5M3 12a9 3 0 0 0 18 0',
  trading:'M5 2h10l5 5v15H5zM14 2v6h6M9 12h7m-7 5h5',
  deepagents:'M4 5h6v5H4zM14 15h6v5h-6zM10 7h7v8M7 10v7h7',
  arrow:'M4 12h16m-6-6 6 6-6 6', chevron:'M9 6l6 6-6 6'
};
function icon(name,size=17){
  const i=node("i"); i.dataset.icon=name; i.setAttribute('aria-hidden','true');
  i.innerHTML='<svg width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[name]+'"/></svg>';
  return i;
}
document.querySelectorAll('i[data-icon]').forEach(i=>i.replaceWith(icon(i.dataset.icon,i.dataset.icon==="spark"?24:18)));
function button(text,action,cls){
  const b=node("button",text,cls); b.type="button";b.onclick=action;return b;
}
function link(text,url,cls){
  const a=node('a',text,cls);a.href=url;return a;
}
async function api(url,body){
  const response=await fetch(url,body===undefined?{cache:"no-store"}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  const data=await response.json();
  if(!response.ok)throw Error(Array.isArray(data.detail)?data.detail.map(d=>d.msg).join("，"):data.detail||"读取失败");
  return data;
}
const engines={tools:"数据查询",trading:"ETF 研究",deepagents:"深度调研",rd:"因子实验",comparison:"因子对比"};
const labels={running:"运行中",completed:"已完成",queued:"排队中",cancelled:"已停止",stopping:"停止中",paused:"已暂停",pausing:"暂停中",failed:"运行失败",unavailable:"渠道异常",interrupted:"已中断",inactive:"进程已退出",incomplete:"未完成",unfinished:"无结果",no_valid_candidate:"未通过",abstained:"已弃权",pass:"校验通过",mismatch:"存在差异",registered:"已登记",review_failed:"复核失败",success:"已取得",partial:"部分覆盖",outside_coverage:"超出覆盖",no_match:"未匹配",invalid_parameters:"参数无效",permission_denied:"无权限",rate_limited:"渠道限流"};
const active=s=>["running","queued","stopping","pausing"].includes(s);
function pill(s){
  const cls=active(s)?"active":["completed","success","pass"].includes(s)?"good":["failed","unavailable","review_failed","invalid_parameters"].includes(s)?"error":["paused","partial","interrupted"].includes(s)?"wait":"";
  return node("span",labels[s]||s,"pill "+cls);
}
let sourceChoice="auto";
let mode="auto",version=0,timer,currentPlan,posting=false,tools=[],selectedTicker="588170";
const dates=()=>({start:$("start").value,end:$("end").value});
function params(){
  const trial=mode==="experiment"||mode==="auto"&&currentPlan?.engine==="rd";
  return {question:$("question").value.trim(),symbol:$("symbol").value.trim(),mode,...dates(),
    ...(["analysis","auto"].includes(mode)?{report_mode:$("report-mode").value,debate_rounds:Number($("debate").value),risk_rounds:Number($("risk").value)}:{}),
    tools:["data","deep_research"].includes(mode)?Array.from($("choices").querySelectorAll(":checked"),e=>e.value):[],
    source:mode==="data"?sourceChoice:"auto",depth:Number($("depth").value),planner:trial?$("planner").value:"native",rounds:trial?Number($("rounds").value):1,use_history:trial&&$("memory").checked};
}
function note(text,error=false){$("note").textContent=text;$("note").classList.toggle("problem",error)}
function trialFields(yes){
  $("report-options").hidden=currentPlan?.engine!=="trading";
  for(const id of ["debate","risk"])$(id).parentElement.hidden=$("report-mode").value!=="deep";
  document.querySelectorAll(".trial").forEach(e=>e.hidden=!yes);
  document.querySelectorAll(".dates").forEach(e=>e.hidden=yes);
  $("rounds").disabled=!yes;
  $("dates-label").hidden=yes;
  const gap=!!currentPlan?.opening_gap;
  $("direction").disabled=gap;
  $("validation").disabled=gap||$("trainer").value==="official";
  $("horizon-field").hidden=gap||!currentPlan?.scope?.ticker;
}
function preview(){
  const v=++version; clearTimeout(timer);
  $("submit").disabled=true;
  if(mode==="auto"&&currentPlan?.question!==$("question").value.trim())currentPlan=null;
  const req=params();
  $("plan").hidden=!req.question;
  $("dates-label").textContent=req.start.slice(5)+" 至 "+req.end.slice(5);
  $("engine").textContent="执行路径";$("cost").textContent="";$("flow").replaceChildren();
  trialFields(mode==="experiment"||(mode==="auto"&&currentPlan?.engine==="rd"));
  if(!req.question){note("输入研究问题，系统会先展示执行路径。");return}
  note("正在生成执行计划…");
  timer=setTimeout(async()=>{
    try{
      const plan=await api("/api/research/plan",req);
      if(version!==v)return;
      currentPlan=plan;trialFields(plan.engine==="rd");
      if(plan.engine==="rd"&&JSON.stringify(params())!==JSON.stringify(req)){preview();return}
      $("engine").textContent=(plan.symbol||"")+" · "+({tools:"数据工具",trading:"TradingAgents",rd:"TradingAgents + RD",deepagents:"Deep Agents"})[plan.engine];
      const model=plan.engine!=="tools"&&plan.uses_model!==false;
      $("cost").textContent=plan.engine==="trading"&&req.report_mode==="review"?"可能调用模型":model?"将调用模型":"无需模型";
      $("cost").classList.toggle("paid",model);
      plan.steps.forEach((s,i)=>{if(i)$("flow").append(node("b","→"));$("flow").append(node("span",s))});
      note(plan.note+(req.source!=="auto"?" · 来源 "+req.source:""));
      $("submit").replaceChildren(document.createTextNode(({tools:"运行查询",trading:"生成报告",rd:"开始实验",deepagents:"开始调研"})[plan.engine]),icon("arrow"));
      $("submit").disabled=posting;
    }catch(err){if(v===version)note(err.message,true)}
  },240);
}
function selectMode(value){
  mode=value;currentPlan=null;
  $("mode").value=mode;
  $("tool-picker").hidden=!["data","deep_research"].includes(mode);
  $("depth-field").hidden=mode!=="data"&&mode!=="auto"&&mode!=="analysis";
  $("scope-hint").textContent=({auto:"根据研究问题选择处理方式。切换到查数据或深度调研可以指定数据集。",data:"不勾选时根据问题匹配数据集。下钻数量 0 表示仅查当前标的。",analysis:"已接入账户的 ETF 生成深度报告，其他标的按数据工具核对。",deep_research:"不勾选时允许规划器自行选用适用的数据集。勾选后只开放所选工具。",experiment:"使用 RD 的训练和验证窗口。训练设置按当前标的适用范围生效，竞价专项固定使用因子分支。"})[mode];
  preview();
}
$("mode").onchange=()=>{sourceChoice="auto";selectMode($("mode").value)};
$("composer").addEventListener("input",preview);
$("settings").addEventListener("input",preview);
$("advanced").onclick=()=>$("settings").showModal();
$("close-settings").onclick=()=>{if(Array.from($("settings").querySelectorAll("input")).filter(e=>e.offsetWidth).every(e=>e.reportValidity()))$("settings").close()};
$("choices").onchange=()=>{sourceChoice="auto";preview()};
$("reset-tools").onclick=()=>{sourceChoice="auto";$("choices").querySelectorAll("input").forEach(e=>e.checked=false);preview()};
function example(i){
  $("symbol").value="";
  $("question").value=["查询 "+selectedTicker+" 最近的日线行情和折溢价","调查 588170 的持仓、主要供应商和客户，区分匿名披露与列明名称。","研究 588170 高开后，哪些日子应保留机动仓？对照逢高开减仓，比较扣费收益。"][i];
  $("reset-tools").click();selectMode(["auto","deep_research","experiment"][i]);$("question").focus();
}
for(const b of document.querySelectorAll("[data-demo]"))b.onclick=()=>example(Number(b.dataset.demo));

let snapshot={},options={},modelMeta;
const watchNames={"588170":"科创半导体设备","588060":"科创 50","515050":"5G 通信"};
let toastTimer;
function notice(text){
  clearTimeout(toastTimer);$("toast").hidden=false;$("toast").textContent=text;
  toastTimer=setTimeout(()=>$("toast").hidden=true,5500);
}
function sparks(values,color,key){
  const low=Math.min(...values),range=Math.max(...values)-low||1;
  const line=values.map((v,i)=>(i?"L":"M")+(2+116*i/(values.length-1))+" "+(52-(v-low)/range*44)).join(" ");
  return '<svg viewBox="0 0 120 60" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="'+key+'" x2="0" y2="1"><stop stop-color="'+color+'" stop-opacity=".21"/><stop offset="1" stop-color="'+color+'" stop-opacity="0"/></linearGradient></defs><path fill="url(#'+key+')" d="'+line+' L118 60H2Z"/><path d="'+line+'" fill="none" stroke-width="2" stroke="'+color+'" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg>';
}
function quotes(){
  $("quotes").replaceChildren();
  const last=new Set();
  for(const code of Object.keys(snapshot).reverse()){
    const {rows,index}=snapshot[code],q=button("",()=>{selectedTicker=code;example(0)});
    q.append(node("strong",watchNames[code]||code),node("span",code,"caption"));
    if(rows.length){
      const current=rows.at(-1);
      last.add(current.date);
      const price=node("span",current.close.toFixed(3),"value");
      q.append(price);
      if(rows.length>1){
        const change=(current.close/rows.at(-2).close-1)*100;
        q.append(node("span",(change>=0?"+":"")+change.toFixed(2)+"%","delta "+(change>=0?"up":"down")));
        q.insertAdjacentHTML("beforeend",sparks(rows.map(r=>r.close),change>=0?"#e45368":"#13a482","q"+code));
      }
      q.title=current.date+" 收盘 · 指数 "+index+" · "+rows.length+" 个收盘日 · 点击发起研究";
    }else q.append(node("small","待同步"));
    $("quotes").append(q);
  }
  $("asof").textContent=last.size===1?[...last][0]+"  ·  本地收盘快照":"本地快照 · 各标的日期见详情";
  if(!$("quotes").children.length)$("quotes").textContent="暂无收盘快照，可在数据与工具中同步。";
}
let watching=0,watchTimer;
function sidebar(open){
  $("rail").classList.toggle("open",open);$("veil").hidden=!open;
}
$("menu").onclick=()=>sidebar(true);$("veil").onclick=()=>sidebar(false);
function view(name,title){
  sidebar(false);
  clearTimeout(watchTimer);watching++;
  for(const id of ["work","library","live"])$(id).setAttribute("aria-pressed",id===name);
  $("intro").hidden=name!=="work";
  $("activity").hidden=!["work","library","live"].includes(name);
  $("output").hidden=name!=="output";$("lab").hidden=name!=="lab";
  $("heading").textContent=title;
  $("list-label").textContent=name==="work"?"最近研究":name==="live"?"活动任务":"任务档案";
  window.scrollTo(0,0);
}
function goHome(name="work"){
  history.replaceState(null,"","/");
  view(name,{work:"研究工作台",library:"研究记录",live:"进行中"}[name]);
  filterType=name==="live"?"live":"all";page=0;$("filter").value="";renderList();
}
for(const id of ["work","library","live"])$(id).onclick=()=>goHome(id);
$("new").onclick=()=>{goHome();$("symbol").value="";$("question").value="";$("reset-tools").click();selectMode("auto");$("question").focus()};
function detail(parent,title){
  const d=node("details");d.append(node("summary",title));parent.append(d);return d;
}
let plotCount=0;
function rowsView(parent,packet){
  const rows=packet.rows||[];
  for(const msg of packet.warnings||[])parent.append(node("p",msg,"problem"));
  if(packet.note)parent.append(node("p",packet.note));
  if(packet.window){
    const params=new URLSearchParams({tool:packet.tool,symbol:packet.symbol,start:packet.window[0],end:packet.window[1]});
    parent.append(button("用当前参数继续研究",()=>{
      goHome();$("reset-tools").click();$("symbol").value=params.get("symbol");
      $("start").value=params.get("start");$("end").value=params.get("end");$("question").value="查询 "+packet.symbol+" "+titleOf(packet.tool);
      const box=Array.from($("choices").querySelectorAll("input")).find(e=>e.value===packet.tool);
      if(box)box.checked=true;
      selectMode("data");
    }));
  }
  if(rows.length){
    const scroll=node("div",null,"scroll"),table=node("table"),head=table.createTHead().insertRow();
    const keys=[...new Set(rows.flatMap(Object.keys))];
    const metric=({daily:"close",local:"close",us_daily:"close",qfq:"close",hfq:"close",nav:"unit_nav",premium:"premium_pct"})[packet.tool];
    if(metric&&rows.length>1&&rows.every(r=>r.date&&Number.isFinite(r[metric]))){
      const points=[...rows].sort((a,b)=>a.date.localeCompare(b.date));
      const values=points.map(r=>r[metric]),chart=node("div",null,"curve");
      const label=metric==="close"?"收盘价":metric==="unit_nav"?"单位净值":"折溢价率 (%)";
      const legend=node("p",label+" · "+points[0].date+" 至 "+points.at(-1).date+" · 最低 "+Math.min(...values)+" / 最高 "+Math.max(...values));
      chart.innerHTML=sparks(values,"#594de4","plot-"+(++plotCount));
      const cursor=node("strong");
      const focus=i=>cursor.textContent=points[i].date+"　"+label+" "+values[i];
      focus(points.length-1);
      chart.onpointermove=e=>{
        const box=chart.getBoundingClientRect();
        focus(Math.round(Math.min(1,Math.max(0,((e.clientX-box.left)/box.width*120-2)/116))*(points.length-1)));
      };
      parent.append(legend,chart,cursor);
    }
    const names={date:"日期",open:"开盘",high:"最高",low:"最低",close:"收盘",premium_pct:"折溢价率 (%)",provider:"渠道",unit_nav:"单位净值",source:"来源",symbol:"代码",document_id:"原文",time:"时刻",name:"名称",weight_pct:"权重 (%)",title:"标题",adjustment:"复权口径",nav_source:"净值来源",published:"发布时间",session:"观察日",detail:"内容",category:"分类"};
    for(const k of keys)head.append(node("th",names[k]||k));
    const body=table.createTBody(),more=button("",addRows),reader=node("div");let offset=0;
    function addRows(){
      for(const row of rows.slice(offset,offset+50)){
        const tr=body.insertRow();
        for(const k of keys){
          const td=tr.insertCell(),v=row[k];
          if(k==="document_id"&&v) td.append(button("阅读原文",()=>readDoc(v,1)));
          else if(typeof v==="string"&&/^https?:\/\//.test(v)){
            const a=link("来源 ↗",v);a.target="_blank";a.rel="noopener noreferrer";td.append(a);
          }else td.textContent=typeof v==="object"&&v?JSON.stringify(v):v??"—";
          td.title=td.textContent;
        }
      }
      offset+=50;more.hidden=offset>=rows.length;more.textContent="继续显示 · 剩余 "+(rows.length-offset)+" 行";
    }
    let reading=0;
    async function readDoc(id,n){
      const seq=++reading;reader.textContent="正在读取原文…";
      try{
        const doc=await api("/api/documents/"+id+"?page="+n);
        if(reading!==seq)return;
        reader.replaceChildren(node("h3",doc.title),node("pre",doc.text||"本页没有文字层"));
        if(n>1)reader.append(button("前一页",()=>readDoc(id,n-1)));
        reader.append(node("span","  第 "+n+" / "+doc.pages+" 页  "));
        if(doc.next_page)reader.append(button("后一页",()=>readDoc(id,doc.next_page)));
        reader.append(button("关闭原文",()=>reader.replaceChildren()));
      }catch(e){reader.textContent=e.message}
      reader.scrollIntoView({block:"nearest"});
    }
    addRows();scroll.append(table);parent.append(scroll,more,reader);
  }
  const raw=detail(parent,"完整回执与来源");
  raw.ontoggle=()=>{if(raw.open&&!raw.querySelector("pre"))raw.append(node("pre",JSON.stringify(packet,null,2)))};
}
const titleOf=id=>tools.find(t=>t.id===id)?.title||id;
function showPackets(container,packets){
  for(const [i,p] of packets.entries()){
    const d=detail(container,[titleOf(p.tool),p.symbol,labels[p.status]||p.status,p.count+" 条"].join("　·　"));
    d.ontoggle=()=>{if(d.open&&!d.dataset.loaded){rowsView(d,p);d.dataset.loaded="1"}};
    d.open=i===0;
  }
}
async function watch(engine,id,scroll=true){
  view("output",engines[engine]);
  const seq=++watching,box=$("output"),deep=engine==="deepagents";
  clearTimeout(watchTimer);
  history.replaceState(null,"","/?"+new URLSearchParams({task:engine,id}));
  box.hidden=false;
  const head=node("div",null,"line"),title=node("h2",engines[engine]),actions=node("div",null,"actions"),content=node("div");
  head.append(title,actions);box.replaceChildren(head,content);
  const close=button("收起",()=>goHome());
  actions.append(close);

  async function update(){
    if(seq!==watching)return;
    try{
      const task=deep?await api("/api/investigations/"+id):await api("/api/jobs/"+id).catch(e=>{
        if(engine==="tools")return api("/api/research/archive/"+id);
        throw e;
      });
      if(seq!==watching)return;
      const data=task.result||{},s=task.status;
      title.textContent=engines[engine]+" · "+(task.request?.symbol||task.plan?.symbol||task.ticker||"");
      actions.replaceChildren(pill(s));
      function control(label,url){
        const btn=button(label,async()=>{
          btn.disabled=true;
          try{await api(url,{});await update();loadHistory()}
          catch(err){btn.disabled=false;content.append(node("p",err.message,"problem"))}
        });
        actions.append(btn);
      }
      const base="/api/investigations/"+id;
      if(deep&&["paused","interrupted"].includes(s))control("继续调研",base+"/resume");
      if(deep&&["running","queued"].includes(s))control("暂停",base+"/pause");
      if(!deep&&["running","queued"].includes(s))control("中断任务","/api/jobs/"+id+"/stop");
      actions.append(close);
      const question=task.request?.question||task.plan?.question||"";
      content.replaceChildren(node("p",question));
      if(data.message)content.append(node("p",data.message));
      if(task.error)content.append(node("p",task.error,"problem"));
      if(active(s)){
        content.append(node("p",task.stage||task.progress?.action?.join(" · ")||(s==="pausing"?"等待当前步骤结束":"正在执行…")));
        clearTimeout(watchTimer);watchTimer=setTimeout(update,2300);
      }else loadHistory();
      if(deep){
        const todos=data.todos||task.progress?.todos||[];
        for(const t of todos)content.append(node("p",({completed:"✓ 已完成",in_progress:"● 进行中",pending:"○ 待执行"})[t.status]+"　"+t.content));
        if(data.report){const article=node("article",null,"report");article.append(renderReport(data.report));content.append(article)}
        const refs=data.receipts||task.progress?.receipts||[];
        if(refs.length)content.append(node("h3","调查回执 · "+refs.length));
        for(const ref of refs){
          const d=detail(content,ref+" · 查看数据");
          d.ontoggle=async()=>{
            if(!d.open||d.dataset.loaded)return;
            d.dataset.loaded="1";
            try{
              const p=await api(base+"/receipts/"+ref);
              d.firstChild.textContent=titleOf(p.tool)+" · "+p.symbol+" · "+p.count+" 条 · "+ref;
              rowsView(d,p);
            }catch(e){d.append(node("p",e.message))}
          };
        }
      }else if(engine==="tools"){
        for(const f of data.findings||[])content.append(node("p",f));
        if(data.evidence)showPackets(content,data.evidence);
      }else if(engine==="comparison"&&task.comparison_id){return openComparison(task.comparison_id)}else if(data.ids?.length){
        return openReport(data.ticker,data.ids[0]);
      }
    }catch(e){if(seq===watching)content.replaceChildren(node("p",e.message,"problem"),button("重试",update))}
  }
  await update();
}

async function openReport(ticker,id){
  view("output",ticker+" · 研究报告");
  const seq=watching,box=$("output"),base="/api/etf/reports/"+ticker+"/"+id+"/";
  history.replaceState(null,"","/?"+new URLSearchParams({report:id,ticker}));
  box.textContent="正在读取报告…";
  try{
    const response=await fetch(base+"preview");
    if(!response.ok)throw Error("报告暂时无法读取");
    const text=await response.text();
    if(seq!==watching)return;
    const nav=node("div",null,"line"),files=node("div",null,"actions");
    files.append(link("下载报告",base+"markdown"),link("完整记录",base+"json"));
    nav.append(button("← 研究记录",()=>goHome("library")),files);
    const article=node("article",null,"report");article.append(renderReport(text,base+"json"));
    box.replaceChildren(nav,article);
    const toc=detail(nav,"报告目录");
    for(const title of article.querySelectorAll("h4,h5")){
      toc.append(button(title.textContent,()=>{toc.open=false;title.scrollIntoView({block:"start"})}));
    }
    if(!toc.children[1])toc.remove();
  }catch(e){if(seq===watching)box.textContent=e.message}
}
async function openRun(path){
  view("lab","因子实验");
  const seq=watching,apiPath="/api/rd/runs/"+path;
  history.replaceState(null,"","/?run="+path);
  for(const id of ["summary","detail","round-progress","controls","downloads"])$(id).replaceChildren();
  $("research-progress").hidden=true;$("resume-form").hidden=true;
  $("research-progress").dataset.signature="";
  $("lab-state").textContent="读取实验…";
  let working=false;
  async function update(){
    if(seq!==watching||working)return;
    working=true;
    try{
      const run=await api(apiPath);
      if(seq!==watching)return;
      const live=!!(run.can_stop||run.can_resume||run.status==="queued"||run.status==="stopping");
      const status=run.status==="running"&&!live?"inactive":run.status;
      $("lab-state").replaceChildren(pill(status),node("strong",run.ticker||run.market||"研究详情"));
      $("controls").replaceChildren(button("← 研究记录",()=>goHome("library")));
      function control(label,action){
        const c=button(label,async()=>{
          c.disabled=true;
          try{await api(apiPath+"/"+action,{});await update();loadHistory()}
          catch(e){notice(e.message);c.disabled=false}
        });
        $("controls").append(c);
      }
      if(run.can_pause)control("暂停","pause");
      if(run.can_resume)control("继续运行","resume");
      if(run.can_stop)control("中断实验","stop");
      if(live){clearTimeout(watchTimer);watchTimer=setTimeout(update,3500)}
      render(run,live);
      showSync(run);
      if(live)$("resume-form").hidden=true;
    }catch(e){
      if(seq===watching)$("lab-state").replaceChildren(node("span",e.message,"problem"),button("重新读取",update));
    }finally{working=false}
  }
  await update();
}
$("resume-form").onsubmit=async e=>{
  e.preventDefault();const f=e.currentTarget;
  const payload=f.dataset.kind==="batch"?{research_from:f.dataset.source}:{resume_from:f.dataset.source,rounds:Number($("append-rounds").value)};
  $("resume-submit").disabled=true;
  try{const job=await api("/api/rd/jobs",{mode:"fin_quant",...payload});openRun(job.mode+"/"+job.run_id);loadHistory()}
  catch(err){notice(err.message)}
  finally{$("resume-submit").disabled=false}
};
function training(plan){
  const trainer=$("trainer").value;
  if(plan.opening_gap)return {direction:"factor",trainer:trainer==="official"?"ridge":trainer};
  const settings={direction:$("direction").value,trainer,validation:trainer==="official"?"holdout":$("validation").value};
  if(plan.scope.ticker)settings.horizon=Number($("horizon").value);
  return settings;
}
$("composer").onsubmit=async event=>{
  event.preventDefault();
  if(posting||$("submit").disabled||!currentPlan)return;
  const plan=currentPlan,req=params();
  posting=true;$("submit").disabled=true;note("正在提交…");
  try{
    if(plan.engine==="rd"){
      req.training=training(plan);
      req.analyst_workers=Number($("analyst-workers").value);
      req.factor_workers=Number($("factor-workers").value);
    }
    const job=await api("/api/research/jobs",req);
    if(plan.engine==="rd")openRun(job.mode+"/"+job.run_id);
    else watch(plan.engine,job.investigation||job.id);
    refreshPage();note(plan.note);
  }catch(e){note(e.message,true)}
  finally{posting=false;$("submit").disabled=false}
};
let historyRows=[],filterType="all",page=0,listing=0;
function refreshPage(){page=0;loadHistory()}
const pageSize=8;
function renderList(){
  const filter=$("filter").value.trim().toUpperCase();
  const searched=historyRows.filter(r=>(r.title+" "+r.symbol+" "+r.id).toUpperCase().includes(filter));
  $("types").replaceChildren();
  for(const [key,label] of Object.entries({all:"全部",live:"进行中",comparison:"因子对比",tools:"数据查询",deepagents:"深度调研",trading:"ETF 研究",rd:"因子实验"})){
    const b=button(label,()=>{filterType=key;page=0;renderList()});
    b.setAttribute("aria-pressed",key===filterType);$("types").append(b);
  }
  const selected=searched.filter(r=>filterType==="all"||r.engine===filterType||(filterType==="live"&&(active(r.status)||r.status==="paused")));
  page=Math.min(page,Math.max(0,Math.ceil(selected.length/pageSize)-1));
  const container=$("records"),header=node("div",null,"row head");
  for(const h of ["研究问题 / 报告","任务类型","状态","创建时间",""])header.append(node("span",h));
  container.replaceChildren(header);
  for(const r of selected.slice(page*pageSize,(page+1)*pageSize)){
    const row=button("",()=>openEntry(r),"row record");
    const kind=node("span",null,"kind "+r.engine);
    kind.append(icon(r.engine),document.createTextNode(engines[r.engine]));
    const name=r.symbol&&!r.title.includes(r.symbol.replace(/^(SH|SZ)/,""))?r.symbol+"  ·  "+r.title:r.title;
    row.title=name;
    row.append(node("strong",name),kind,pill(r.status),node("time",r.stamp),icon("chevron"));
    container.append(row);
  }
  if(!selected.length)container.append(node("p","当前筛选没有研究记录。"));
  $("total").textContent="共 "+selected.length+" 条  ·  "+(page+1)+" / "+Math.max(1,Math.ceil(selected.length/pageSize))+" 页";
  $("back").disabled=page===0;$("forward").disabled=(page+1)*pageSize>=selected.length;
}
$("filter").oninput=()=>{page=0;renderList()};
$("back").onclick=()=>{page--;renderList()};
$("forward").onclick=()=>{page++;renderList()};
$("refresh").onclick=refreshPage;
function stamp(iso){
  const d=new Date(iso);return isNaN(+d)?"—":new Date(+d+28800000).toISOString().slice(0,16).replace("T"," ");
}
async function loadHistory(){
  const seq=++listing,rows=[];
  const sources=await Promise.allSettled([api("/api/rd/runs"),api("/api/research/activity"),api("/api/comparisons"),
    ...Object.keys(snapshot).map(code=>api("/api/etf/reports?ticker="+code))]);
  if(seq!==listing)return;
  for(const r of sources[0].value||[]){
    const date=r.id.replace(/^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d).*$/,"$1-$2-$3T$4:$5:$6Z");
    rows.push({engine:"rd",id:r.id,title:r.question||({fin_quant:"量化因子研究",explore:"ETF 规则探索",replay:"离线公式回放"})[r.mode],symbol:r.ticker||r.market||"",
      status:r.status==="running"&&!r.can_stop?"inactive":r.status,stamp:stamp(date),path:r.mode+"/"+r.id});
  }
  for(const r of sources[1].value||[])rows.push({...r,stamp:stamp(r.created_at),title:r.plan?.question||"ETF 研究任务",symbol:r.plan?.symbol||r.ticker||""});
  for(const source of sources.slice(3))for(const r of source.value||[]){
    rows.push({engine:"trading",id:r.id,stamp:stamp(r.created_at),status:"completed",symbol:r.ticker,
      title:({daily:"收盘日报",evidence:"数据检查",deep:"深度归因",review:"到期复盘"})[r.mode]+" · "+r.as_of.slice(0,10),report:true});
  }
  for(const r of sources[2].value||[])rows.push({id:r.id,engine:"comparison",status:"completed",stamp:stamp(r.created_at),symbol:"",title:r.variants.length+" 个因子 · "+r.start+" 至 "+r.end});
  const rank=r=>active(r.status)?2:r.status==="paused"?1:0;
  historyRows=rows.sort((a,b)=>rank(b)-rank(a)||b.stamp.localeCompare(a.stamp));
  $("badge").textContent=historyRows.filter(r=>rank(r)).length;
  $("recent").replaceChildren();
  const seen=new Set();
  for(const r of historyRows){
    const key=r.engine+" "+r.symbol+" "+r.title.replace(/\s/g,"").slice(0,10);
    if(seen.has(key))continue;
    seen.add(key);
    if(seen.size>4)break;
    const choice=button("",()=>openEntry(r));choice.title=r.title;
    choice.append(icon(r.engine,15),node("span",r.title));$("recent").append(choice);
  }
  renderList();
  if(sources.some(s=>s.status==="rejected"))$("records").append(node("p","部分历史记录读取失败，请刷新重试。","problem"));
}

function openEntry(r){
  if(r.path)return openRun(r.path);
  if(r.report)return openReport(r.symbol,r.id);
  if(r.engine==="comparison")return openComparison(r.id);
  watch(r.engine,r.id);
}

function utility(title){
  sidebar(false);$("util-title").textContent=title;
  const body=$("util-body");body.replaceChildren();$("utility").showModal();return body;
}
$("dismiss").onclick=()=>$("utility").close();
function field(label,type,value,container){
  const input=node("input"),box=node("label",label);
  input.type=type;input.value=value;input.required=true;box.append(input);container.append(box);return input;
}
function select(items,container,label){
  const choice=node("select"),box=node("label",label);
  for(const [value,text] of items)choice.add(new Option(text,value));
  box.append(choice);container.append(box);return choice;
}
$("manage").onclick=()=>{
  const body=utility("数据与工具");
  body.append(node("p","选择数据集填入研究区，确认后再执行。支持指定来源和日期，不需要调用模型。"));
  const fields=node("div",null,"fields");body.append(fields);
  const data=select(tools.map(t=>[t.id,t.title]),fields,"数据集");
  const code=field("证券代码","text","",fields),source=select([],fields,"来源"),hint=node("p");
  const start=field("开始日期","date",$("start").value,fields),end=field("截止日期","date",$("end").value,fields);
  data.onchange=()=>{
    const d=tools.find(t=>t.id===data.value);code.value=d.example;hint.textContent=d.note;
    source.replaceChildren(new Option("自动","auto"),...d.sources.map(k=>new Option(k,k)));
  };
  if(tools.length){data.value="daily";data.onchange()}
  const send=button("填入研究区",()=>{
    if(![start,end,code].every(i=>i.reportValidity()))return;
    const d=tools.find(t=>t.id===data.value);
    $("utility").close();goHome();$("reset-tools").click();
    $("symbol").value=code.value.trim();$("question").value="查询 "+d.title;
    $("start").value=start.value;$("end").value=end.value;
    const box=Array.from($("choices").querySelectorAll("input")).find(c=>c.value===d.id);
    box.checked=true;sourceChoice=source.value;selectMode("data");
  },"primary");
  send.disabled=!tools.length;body.append(hint,send,node("h3","ETF 数据维护"));
  body.append(node("p","收盘快照 "+(options.market_day||"暂无")+" · 分钟数据 "+(options.minute_day||"暂无")+" · 待补交易日 "+(options.missing_dates?.length??"—")));
  for(const [mode,label] of [["sync","同步收盘行情"],["products","提取基金季报"]]){
    body.append(button(label,async e=>{
      const b=e.currentTarget;b.disabled=true;
      try{const job=await api("/api/etf/jobs",{mode,day:options.default_day||$("end").value});$("utility").close();watch("trading",job.id)}
      catch(err){notice(err.message);b.disabled=false}
    }));
  }
};
$("compare").onclick=()=>{
  const body=utility("因子对比");
  if(!modelMeta){body.textContent="本地研究配置不可用。";return}
  const form=node("form"),f=node("div",null,"fields"),variants=node("div");
  const m=modelMeta.defaults;
  body.append(node("p","同一股票池与交易假设，比较 2 至 8 个因子方案。可用日期 "+modelMeta.data_min+" 至 "+modelMeta.data_max+"。"),form);
  const start=field("起始日","date",m.start,f),end=field("结束日","date",m.end,f),split=field("检验起点","date",m.evaluation_start,f);
  form.append(f,node("h3","因子与回看窗口"),variants);
  function add(v){
    if(variants.children.length>=8)return;
    const row=node("div",null,"variant"),factor=node("select"),window=node("input");
    factor.setAttribute("aria-label","因子");window.setAttribute("aria-label","回看窗口");
    for(const x of modelMeta.factors)factor.add(new Option(x.label,x.name));
    window.type="number";window.required=true;window.min=2;window.max=252;
    factor.onchange=()=>window.value=modelMeta.factors[factor.selectedIndex].default_window;
    if(v){factor.value=v.factor;window.value=v.window}else factor.onchange();
    row.append(factor,window,button("移除",()=>row.remove()));variants.append(row);
  }
  m.variants.forEach(add);
  const submit=node("button","开始对比","primary");
  form.append(button("＋ 添加方案",()=>add()),submit);
  form.onsubmit=async e=>{
    e.preventDefault();submit.disabled=true;
    try{
      const job=await api("/api/jobs",{start:start.value,end:end.value,evaluation_start:split.value,
        variants:Array.from(variants.children,row=>({factor:row.children[0].value,window:Number(row.children[1].value)}))});
      $("utility").close();watch("comparison",job.id);
    }catch(err){body.append(node("p",err.message,"problem"));submit.disabled=false}
  };
};
async function openComparison(id){
  view("output","因子对比");const seq=watching,box=$("output");
  history.replaceState(null,"","/?comparison="+encodeURIComponent(id));box.textContent="读取对比结果…";
  try{
    const data=await api("/api/comparisons/"+encodeURIComponent(id));if(seq!==watching)return;
    const line=node("div",null,"line");
    box.replaceChildren(line);line.append(button("← 研究记录",()=>goHome("library")),button("新建对比",$("compare").onclick));
    const periods={all:"全区间",research:"研究段",evaluation:"检验段"};
    const pct=n=>Number.isFinite(n)?(n*100).toFixed(2)+"%":"—";
    const table=node("div");
    function metrics(p){
      table.replaceChildren();
      rowsView(table,{rows:data.table.filter(r=>r.period===p).map(r=>({"方案":r.variant,"净收益":pct(r.net_return),"相对基准":pct(r.excess_return),
        "最大回撤":pct(r.max_drawdown),"换手":r.turnover,"费用（元）":r.cost_amount,"警告":r.data_warnings}))});
    }
    const periodsSelect=select([...new Set(data.table.map(r=>r.period))].map(p=>[p,periods[p]||p]),line,"");
    periodsSelect.onchange=()=>metrics(periodsSelect.value);periodsSelect.onchange();box.append(table);
    const options=node("div",null,"fields"),detail=node("div");
    box.append(node("h3","账户走势与逐笔明细"),options,detail);
    const run=select(data.runs.map(r=>[r.id,r.summary.config.name]),options,"方案");
    const series=select([["equity","净值"],["drawdown","回撤"]],options,"曲线");
    const tableKind=select([["trades","模拟成交"],["holdings","每日持仓"],["scores","因子评分"],["targets","目标持仓"],["daily","逐日账户"],["data_health","数据异常"]],options,"明细");
    let selected=0;
    async function display(offset=0){
      const n=++selected,base="/api/runs/"+encodeURIComponent(run.value);
      const points=data.runs.find(x=>x.id===run.value).series;
      const values=points.map(p=>p[series.value]);
      detail.replaceChildren();
      if(values.length>1&&values.every(Number.isFinite)){
        const graph=node("div",null,"curve");
        graph.innerHTML=sparks(values,"#594de4","curve");
        detail.append(graph,node("small",points[0].date+" 至 "+points.at(-1).date+" · 最低 "+Math.min(...values).toFixed(4)+" · 最高 "+Math.max(...values).toFixed(4)));
      }
      try{
        const result=await api(base+"/tables/"+tableKind.value+"?limit=50&offset="+offset);
        if(n!==selected)return;
        rowsView(detail,{rows:result.rows});
        detail.append(link("下载 CSV",base+"/download/"+tableKind.value),node("small","　共 "+result.total+" 行　"));
        if(offset)detail.append(button("上一页",()=>display(offset-50)));
        if(offset+50<result.total)detail.append(button("下一页",()=>display(offset+50)));
      }catch(err){notice(err.message)}
    }
    options.onchange=()=>display();display();
  }catch(e){box.textContent=e.message}
}
async function init(){
  $("today").textContent=new Intl.DateTimeFormat("zh-CN",{year:"numeric",month:"long",day:"numeric",weekday:"long",timeZone:"Asia/Shanghai"}).format(new Date());
  const initial=await Promise.allSettled(["/api/research/market","/api/etf/options","/api/tools","/api/meta"].map(url=>api(url)));
  options=initial[1].value||{};modelMeta=initial[3].value;
  snapshot=initial[0].value?.series||Object.fromEntries((options.tickers||[]).map(t=>[t,{rows:[]}]));
  quotes();
  tools=initial[2].value?.tools||[];
  for(const t of tools){
    const label=node("label"),box=node("input");box.type="checkbox";box.value=t.id;
    label.append(box,document.createTextNode(t.title));label.title=t.note;$("choices").append(label);
  }
  const end=options.default_day||new Date(Date.now()-57600000).toISOString().slice(0,10);
  $("end").value=end;
  $("start").value=new Date(Date.parse(end)-28*86400000).toISOString().slice(0,10);
  selectMode("auto");loadHistory();
  const q=new URLSearchParams(location.search);
  if(["tools","deepagents","trading","comparison"].includes(q.get("task"))&&q.get("id"))watch(q.get("task"),q.get("id"));
  else if(q.has("report"))openReport(q.get("ticker"),q.get("report"));
  else if(q.has("run"))openRun(q.get("run"));
  else if(q.has("comparison"))openComparison(q.get("comparison"));
  setInterval(()=>{if(!document.hidden&&historyRows.some(r=>active(r.status)))loadHistory()},12000);
}
init().catch(e=>notice(e.message));
})();
