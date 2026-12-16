"use strict";

function researchChartData(run) {
  const charts = [];
  const progress = run.progress || {};
  const ticks = ["#514de3", "#c46a19", "#118477"];
  const series = (name, index) => ({name, color:ticks[index % ticks.length]});
  const auction = run.archived_auction_check || (run.research_rounds || []).flatMap(r => r.trading_queries || [])
    .find(q => q.request?.tool === "auction_segments" && !q.request.arguments?.day)?.result;
  if (auction?.rows) {
    const rows = Object.entries(auction.rows).filter(([,r]) => r.gap_pct > 0)
      .sort(([a],[b]) => a.localeCompare(b)).map(([x,r]) => ({x,y:[r.before_pct,r.after_pct]}));
    if (rows.length) charts.push({id:"auction",title:"高开日的两段收益",unit:"%",axis:"训练期交易日",bars:true,rows,
      note:(run.archived_auction_check ? "按归档重新核算" : "训练期行情") + " · 每组柱代表一个高开日 · " + rows.length + " 日 · 标的毛收益，未含费用及仓位",
      series:[series("开盘 → 约 09:35",0),series("约 09:35 → 收盘",1)]});
  }
  for (const [workspace, ledger] of Object.entries(progress.accounts || {})) {
    const phase = progress.account_phases?.[workspace];
    const test = phase === "valid" ? run.periods?.valid : run.periods?.test;
    const rows = Object.entries(ledger).filter(([date]) => !test || (test[0] <= date && date <= test[1]))
      .sort(([a],[b]) => a.localeCompare(b)).map(([x,y]) => ({x,y}));
    if (rows.length) charts.push({id:"account-"+workspace,title:"组合权益",unit:"元",axis:"账户交易日",rows,
      note:(phase === "valid" ? "开发验证期" : phase === "frozen" ? "冻结后评估期" : test ? "评估期" : "归档交易日") + "扣费后账户权益 · 工作区 " + workspace.slice(0,8),
      series:["原组合","模型策略","逢高开减仓"].slice(0,rows[0].y.length).map(series)});
  }
  for (const recorder of progress.recorders || []) {
    const groups = new Map();
    for (const [key, points] of Object.entries(recorder.training_series || {})) {
      const parts = key.split(/[._-]/);
      const phase = parts.findIndex(p => /^(train|valid|validation)$/i.test(p));
      if (phase < 0) continue;
      const split = parts.splice(phase,1)[0].toLowerCase();
      const metric = parts.join(".") || key;
      if (!groups.has(metric)) groups.set(metric, []);
      groups.get(metric).push({name:split === "train" ? "训练集" : "验证集", points:new Map(points)});
    }
    for (const [metric, curves] of groups) {
      const steps = [...new Set(curves.flatMap(c => [...c.points.keys()]))].sort((a,b) => a-b);
      if (!steps.length) continue;
      charts.push({id:recorder.id+"-"+metric,title:"训练与验证 · "+metric,unit:"",axis:"训练步",numericX:true,
        note:(recorder.params?.["model.class"] || "Qlib") + " · 训练记录 " + recorder.id.slice(0,8),
        rows:steps.map(x => ({x,y:curves.map(c => c.points.get(x) ?? null)})),
        series:curves.map((c,i) => series(c.name,i))});
    }
  }
  const metrics = new Map();
  for (const e of progress.events || []) if (e.kind === "metrics" && typeof e.value === "string") metrics.set(e.round,e.value);
  (run.experiments || []).forEach((e,i) => { if (e.metrics) metrics.set(i+1,e.metrics); });
  for (const [key,title,unit] of [["gain_pp","各轮相对原组合的收益差","个百分点"],["IC","各轮信息系数 IC",""]]) {
    const rows = [];
    for (const [n,value] of [...metrics].sort(([a],[b]) => a-b)) {
      const match = value.match(new RegExp("^\\s*"+key+"\\s+([-+.\\deE]+)\\s*$","m"));
      if (match && Number.isFinite(Number(match[1]))) rows.push({x:n,y:[Number(match[1])]});
    }
    if (rows.length) charts.push({id:key,title,unit,axis:"研究轮次",bars:true,rows,note:"每个点对应一轮已记录的回测结果",series:[series(key,0)]});
  }
  return charts;
}

function renderResearchCharts(parent, run, previous) {
  const charts = researchChartData(run);
  if (!charts.length) {
    parent.append(node("p","尚未记录可绘制的分段收益、训练指标或回测结果。"));
    return false;
  }
  const choice = node("select",undefined,"chart-choice");
  choice.setAttribute("aria-label","选择研究图表与记录");
  for (const chart of charts) {
    const source = chart.id.startsWith("account-") || chart.numericX ? " · " + chart.note.split(" · ").at(-1) : "";
    choice.append(new Option(chart.title + source, chart.id));
  }
  if (charts.some(c => c.id === previous)) choice.value = previous;
  else if (!charts.some(c => c.id === "auction") && charts.some(c => c.numericX)) choice.value = charts.find(c => c.numericX).id;
  const article = node("article",undefined,"rd-plot");
  if (charts.length > 1) parent.append(choice);
  parent.append(article);
  function draw() {
    const c = charts[choice.selectedIndex];
    const {rows,series} = c;
    article.replaceChildren(node("h3", c.title),node("small", c.note));
    const legend = node("div",undefined,"plot-legend");
    for (const s of series) {
      const label = node("span",s.name);
      label.style.setProperty("--swatch",s.color);
      legend.append(label);
    }
    article.append(legend);
    const ns = "http://www.w3.org/2000/svg";
    function svgNode(name,attrs,text) {
      const n = document.createElementNS(ns,name);
      for (const [k,v] of Object.entries(attrs)) n.setAttribute(k,v);
      if (text !== undefined) n.textContent=text;
      return n;
    }
    const w = matchMedia("(max-width:700px)").matches ? 410 : 900;
    const h=238, left=72,right=w-22,top=14,bottom=h-32;
    const svg=svgNode("svg",{viewBox:"0 0 "+w+" "+h,role:"img",tabindex:0,"aria-label":c.title+"，左右方向键查看数据"});
    const ys=rows.flatMap(r=>r.y).filter(Number.isFinite);
    let lo=c.bars ? Math.min(0,...ys) : Math.min(...ys), hi=c.bars ? Math.max(0,...ys) : Math.max(...ys);
    const pad=(hi-lo || Math.abs(hi)*.05 || 1)*.07;
    hi+=pad;lo-=pad;
    const y = v => bottom-(v-lo)/(hi-lo)*(bottom-top);
    const slot=(right-left)/rows.length;
    const x = i => c.numericX && rows.length>1
      ? left+(right-left)*(rows[i].x-rows[0].x)/(rows.at(-1).x-rows[0].x)
      : left+(i+.5)*slot;
    const fmt = v => v==null ? "—" : v.toLocaleString("zh-CN",{maximumSignificantDigits:5});
    for(let i=0;i<5;i++) {
      const v=lo+(hi-lo)*i/4, py=y(v);
      svg.append(svgNode("line",{x1:left,x2:right,y1:py,y2:py,stroke:"#304551","stroke-dasharray":"3 5"}),
        svgNode("text",{x:left-7,y:py+4,"text-anchor":"end"},v.toLocaleString("zh-CN",{maximumSignificantDigits:3})));
    }
    if(lo<0 && hi>0) svg.append(svgNode("line",{x1:left,x2:right,y1:y(0),y2:y(0),stroke:"#8c9eaa"}));
    for(const i of new Set([0,Math.floor((rows.length-1)/2),rows.length-1]))
      svg.append(svgNode("text",{x:x(i),y:bottom+21,"text-anchor":i===0?"start":i===rows.length-1?"end":"middle"},String(rows[i].x)));
    series.forEach((s,j)=>{
      let path="", connected=false;
      const bw=Math.min(slot*.75/series.length,18);
      rows.forEach((r,i)=>{
        const v=r.y[j]; if(!Number.isFinite(v)){connected=false;return;}
        if(c.bars) {
          svg.append(svgNode("rect",{x:x(i)+(j-series.length/2)*bw,y:Math.min(y(v),y(0)),width:bw*.9,height:Math.max(1,Math.abs(y(v)-y(0))),fill:s.color,rx:1}));
        } else {
          path+=(connected?" L":" M")+x(i)+" "+y(v);connected=true;
          if(rows.length===1 || (!Number.isFinite(rows[i-1]?.y[j]) && !Number.isFinite(rows[i+1]?.y[j])))
            svg.append(svgNode("circle",{cx:x(i),cy:y(v),r:3,fill:s.color}));
        }
      });
      if(path) svg.append(svgNode("path",{d:path,stroke:s.color,"stroke-width":2,fill:"none","vector-effect":"non-scaling-stroke"}));
    });
    const cursor=svgNode("line",{y1:top,y2:bottom,stroke:"#b1c0cc","stroke-dasharray":"2 4"});
    svg.append(cursor);
    const readout=node("div",undefined,"plot-readout");
    let index=rows.length-1;
    function inspect(i) {
      index=Math.max(0,Math.min(rows.length-1,i));
      cursor.setAttribute("x1",x(index));cursor.setAttribute("x2",x(index));
      readout.replaceChildren(node("strong",c.axis+" "+rows[index].x));
      series.forEach((s,j)=>readout.append(node("span",s.name+"　"+fmt(rows[index].y[j])+c.unit)));
    }
    svg.onpointermove=e=>{
      const point=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse());
      let closest=0;for(let i=1;i<rows.length;i++) if(Math.abs(x(i)-point.x)<Math.abs(x(closest)-point.x)) closest=i;
      inspect(closest);
    };
    svg.onkeydown=e=>{
      if(e.key==="ArrowLeft" || e.key==="ArrowRight"){e.preventDefault();inspect(index+(e.key==="ArrowLeft"?-1:1));}
    };
    article.append(node("small",c.unit ? "纵轴 · "+c.unit : "纵轴 · "+c.title.split(" · ").at(-1)),svg,readout);
    inspect(index);
    const raw=fold(article,"查看图表数据 · "+rows.length+" 行");
    const table=node("table",undefined,"segment-stats");
    const header=table.createTHead().insertRow();
    for (const name of [c.axis,...series.map(s=>s.name)]) header.append(node("th",name));
    const body=table.createTBody();
    for (const r of rows) {
      const row=body.insertRow();row.append(node("th",String(r.x)));
      for (const v of r.y) row.append(node("td",v==null?"—":String(v)));
    }
    raw.append(table);
  }
  choice.onchange=draw;draw();
  if (!charts.some(c=>c.numericX)) parent.append(node("p","本次记录尚无分训练步的指标。", "hint"));
  return true;
}
