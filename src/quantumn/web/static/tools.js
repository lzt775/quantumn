const $ = id => document.getElementById(id);
const form = document.querySelector('form');
const names = {archive:'本地事件档案',fed:'美联储',treasury:'美国财政部',sse:'上交所',qlib:'本地 Qlib', tencent:'腾讯财经', eastmoney:'东方财富', sina:'新浪财经', cninfo:'巨潮资讯'};
const statuses = {success:'查询成功',partial:'覆盖不完整',outside_coverage:'超出覆盖',no_match:'无匹配记录',
  unavailable:'渠道异常',permission_denied:'无权限',rate_limited:'渠道限流'};
Object.assign(names,{tushare:'Tushare 月度权重',csindex:'中证指数',weight_archive:'权重归档',ths:'同花顺',szse:'深交所',wscn:'华尔街见闻',paired:'收盘与净值配对'});
const fields = {index_code:'指数代码',weight_pct:'权重（%）',name:'成分名称',relation:'关系',reported_name:'来源名称',
  identity:'名称识别',amount_text:'销售或采购额（元）',ratio_pct:'占比（%）',symbol:'证券代码',date:'日期',time:'时间',open:'开盘',high:'最高',low:'最低',close:'收盘',
  premium_pct:'折溢价率（%）',nav_source:'净值来源',
  currency:'币种',reference_month:'统计月份',cpi_yoy_pct:'CPI 同比（%）',cpi_mom_pct:'CPI 环比（%）',
  ppi_yoy_pct:'PPI 同比（%）',ppi_index:'PPI 指数',manufacturing_pmi:'制造业 PMI',nonmanufacturing_pmi:'非制造业 PMI',
  volume:'成交量',amount:'成交额',unit_nav:'单位净值',source:'来源',provider:'渠道',since:'纳入日期',
  subscriptions:'申购（份）',redemptions:'赎回（份）',net_subscriptions:'净申购（份）',closing_shares:'期末总份额（份）',
  assets_cny:'净资产（元）',raw_10k:'来源原值（万份）',adjustment:'复权口径',obtained_at:'快照取得时间',
  us2y_pct:'美债 2 年（%）',us10y_pct:'美债 10 年（%）',spread_bp:'10 年减 2 年（基点）',
  published:'北京时间',session:'A 股观察日',category:'类别',detail:'内容',time_precision:'时间精度',yoy_source:'同比来源',
  basis_warning:'价格跳变',title:'标题',published_date:'公告日',url:'原文'};
let tools, result, page;
const size = 30;
function setup() {
  const t = tools.find(x=>x.id===$('tool').value);
  $('source').replaceChildren(new Option('自动选择','auto'), ...t.sources.map(s=>new Option(names[s],s)));
  const globalSeries = ['macro','treasury','cn_cpi','cn_ppi','cn_pmi'].includes(t.id);
  $('symbol').value = t.example;
  $('symbol').parentElement.hidden = globalSeries;
  $('from').hidden = ['members','industry'].includes(t.id);
  $('refresh-field').hidden = !t.cacheable;
  $('refresh').checked = false;
  $('hint').textContent = t.note+(t.id==='shares'?' 首次按日下载，长区间可能需要数分钟。':'');
}
let reading=0;
async function openDocument(row,page=1){
  const seq=++reading;
  const dialog=$('reader');
  if(!dialog.open)dialog.showModal();
  $('doc-title').textContent=row['新闻标题']||row['公告标题']||row.title;
  $('doc-meta').textContent=row.date;
  $('doc-text').textContent='正在读取来源原件…';
  $('doc-link').hidden=true;
  $('doc-prev').disabled=$('doc-next').disabled=true;
  try {
    const response=await fetch('/api/documents/'+row.document_id+'?page='+page);
    const doc=await response.json();
    if(seq!==reading)return;
    if(!response.ok)throw new Error(doc.detail);
    $('doc-meta').textContent=doc.date+' · 第 '+page+' / '+doc.pages+' 页 · 取得于 '+doc.obtained_at;
    $('doc-text').textContent=doc.text||'本页无可提取文字，请打开原件核对。';
    $('doc-text').scrollTop=0;
    $('doc-link').href=doc.url;
    $('doc-link').hidden=false;
    $('doc-prev').disabled=page<=1;
    $('doc-next').disabled=!doc.next_page;
    $('doc-prev').onclick=()=>openDocument(row,page-1);
    $('doc-next').onclick=()=>openDocument(row,doc.next_page);
  } catch(e){if(seq===reading)$('doc-text').textContent=e.message}
}
$('close-doc').onclick=()=>$('reader').close();
function audit(r){
  const q=r.data_quality,box=$('audit');
  box.replaceChildren();
  function metric(label,value){
    const card=box.appendChild(document.createElement('span'));
    card.textContent=label;
    card.appendChild(document.createElement('b')).textContent=value;
  }
  metric('有记录的日期',q.observed_dates+' 天');
  if(q.coverage_pct!=null)metric('交易日覆盖',q.coverage_pct+'%');
  if(q.document_refs!=null){
    metric('可请求原文',q.document_refs+' 条');
    metric('合并同标题或链接',q.corroborated_titles+' 条');
  }
  if(r.compared_dates!=null){
    metric('交叉核对',r.compared_dates+' 天');
    metric('仅一个来源',r.unchecked_dates.length+' 天');
    metric('价格差异',q.conflicts+' 组');
  }
  metric('异常渠道',q.failed_sources.map(k=>names[k]||k).join('、')||'无');
  if(r.missing_months?.length)$('alerts').appendChild(document.createElement('p')).textContent='缺少快照 '+r.missing_months.join('、');
  if(r.price_conflicts?.length){
    const detail=$('alerts').appendChild(document.createElement('details'));
    detail.appendChild(document.createElement('summary')).textContent='查看逐日价格差异';
    for(const c of r.price_conflicts)detail.appendChild(document.createElement('p')).textContent=
      c.date+' · '+c.sources.map(k=>names[k]).join(' / ')+' · '+Object.entries(c.differences).map(([k,v])=>fields[k]+' '+v.join(' / ')).join('，');
  }
  $('followups').replaceChildren();
  for(const hint of r.followups){
    const btn=$('followups').appendChild(document.createElement('button'));
    btn.textContent='继续查 '+hint.symbol+' · '+tools.find(t=>t.id===hint.tool).title+' ↗';
    btn.title=hint.reason;
    btn.onclick=()=>{
      $('tool').value=hint.tool;setup();$('symbol').value=hint.symbol;
      $('start').value=r.window[0];$('end').value=r.window[1];form.requestSubmit();
    };
  }
}
function table() {
  const target = document.querySelector('table');
  target.replaceChildren();
  const cols = [...new Set(result.rows.flatMap(Object.keys))];
  if(cols.includes('document_id'))cols.unshift(...cols.splice(cols.indexOf('document_id'),1));
  Object.assign(fields,{document_id:'原文',alternates:'其他来源','新闻内容':'检索摘要'});
  const head = target.createTHead().insertRow();
  for(const k of cols) head.appendChild(document.createElement('th')).textContent = fields[k] || k;
  const body = target.createTBody();
  for(const row of result.rows.slice(page*size,(page+1)*size)) {
    const tr = body.insertRow();
    for(const k of cols) {
      const td = tr.insertCell(), v = row[k];
      if(k==='document_id' && v){
        const button=td.appendChild(document.createElement('button'));
        button.textContent='阅读原文';button.onclick=()=>openDocument(row);
      } else if(k==='alternates' && v){
        for(const item of v)if(/^https?:\/\//.test(item.url)){
          const link=td.appendChild(document.createElement('a'));
          link.href=item.url;link.target='_blank';link.rel='noopener noreferrer';link.textContent=(names[item.provider]||'来源')+' ↗ ';
        }
      } else if(typeof v==='string' && /^https?:\/\//.test(v)) {
        const link = td.appendChild(document.createElement('a'));
        link.href=v; link.target='_blank'; link.rel='noopener noreferrer'; link.textContent='打开来源 ↗';
      } else if(k==='adjustment') td.textContent=({raw:'不复权',qfq:'前复权',hfq:'后复权'})[v];
      else if(['subscriptions','redemptions','net_subscriptions','closing_shares','assets_cny'].includes(k))
        td.textContent=v==null?'—':v.toLocaleString('zh-CN',{maximumFractionDigits:2});
      else td.textContent=k==='provider'?names[v]:v??'—';
      td.title = v??'';
    }
  }
  document.querySelector('.scroll').scrollTop=0;
  $('page').textContent=result.count ? (page*size+1)+' – '+Math.min(result.count,(page+1)*size)+' / '+result.count : '暂无记录';
  $('prev').disabled=!page;
  $('next').disabled=(page+1)*size>=result.count;
}
function chart() {
  const rows=result.rows, key=({cn_cpi:'cpi_yoy_pct',cn_ppi:'ppi_yoy_pct',cn_pmi:'manufacturing_pmi',
    treasury:'us10y_pct',shares:'closing_shares',flows:'closing_shares',nav:'unit_nav',premium:'premium_pct'})[result.tool]||'close';
  $('visual').hidden=rows.length<2 || !rows.every(r=>Number.isFinite(r[key]));
  if($('visual').hidden) return;
  const svg=document.querySelector('#visual svg');
  const data=rows.map(r=>key==='closing_shares'?r[key]/1e8:r[key]), low=Math.min(...data), high=Math.max(...data);
  const x=i=>i*722/(data.length-1)+65, y=v=>168-(v-low)/(high-low||1)*146;
  svg.replaceChildren();
  function draw(type,attrs) {
    const el=document.createElementNS('http://www.w3.org/2000/svg',type);
    for(const [k,v] of Object.entries(attrs)) el.setAttribute(k,v);
    svg.appendChild(el);
    return el;
  }
  for(const v of new Set([low,(low+high)/2,high])) {
    draw('line',{x1:65,y1:y(v),x2:790,y2:y(v),stroke:'#284053'});
    draw('text',{x:0,y:y(v)+4,fill:'#abc2cc','font-size':12}).textContent=Number(v.toPrecision(5));
  }
  draw('polyline',{points:data.map((v,i)=>x(i)+','+y(v)).join(' '),fill:'none',stroke:'#6ce3c7','stroke-width':2});
  const dot=draw('circle',{r:5,fill:'#ecfaff'});
  function focus(i){
    dot.setAttribute('cx',x(i));dot.setAttribute('cy',y(data[i]));
    $('point').textContent=[rows[i].date,rows[i].time,Number(data[i].toPrecision(7))].join(' ');
  }
  focus(rows.length-1);
  svg.onpointermove=e=>{
    const loc=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse());
    focus(Math.min(rows.length-1,Math.max(0,Math.round((loc.x-65)*(rows.length-1)/722))));
  };
  $('metric').textContent=key==='closing_shares'?'基金总份额（亿份）':fields[key]+'走势';
  $('range').replaceChildren(...[rows[0],rows.at(-1)].map(r=>Object.assign(document.createElement('span'),{textContent:r.date})));
}
function raw(show){
  $('grid').hidden=show;
  const pre=document.querySelector('pre');
  pre.hidden=!show;pre.textContent=show?JSON.stringify(result,null,2):'';
  $('raw').textContent=show?'返回表格':'查看 JSON';
}
$('raw').onclick=()=>raw(!$('grid').hidden);
$('prev').onclick=()=>{page--;table()};
$('next').onclick=()=>{page++;table()};
form.onsubmit=async e=>{
  e.preventDefault();
  const t=tools.find(v=>v.id===$('tool').value);
  const end=$('end').value;
  const params=new URLSearchParams({symbol:$('symbol').value,source:$('source').value,start:t.id==='members'?end:$('start').value,end});
  if($('from').hidden) params.set('start',end);
  if(t.cacheable && $('refresh').checked) params.set('refresh','true');
  $('title').textContent=t.title+($('symbol').parentElement.hidden?'':' · '+params.get('symbol'));
  $('results').hidden=true;
  $('status').textContent='查询中…';
  $('info').textContent=t.note;
  for(const el of form.elements)el.disabled=true;
  try{
    const res=await fetch('/api/tools/'+t.id+'?'+params,{cache:'no-store'});
    result=await res.json();
    if(!res.ok)throw new Error(result.detail);
    $('status').textContent=statuses[result.status]||result.status;
    $('info').textContent=result.count+' 条记录  ·  '+result.window.join(' 至 ')+'  ·  获取于 '+result.obtained_at+'\n'+result.note;
    $('alerts').textContent=result.warnings.join('\n');
    audit(result);
    if(result.quality) $('info').textContent += result.quality.map(q=>'\n'+q.date+' · '+q.count+' 只成分 · 权重合计 '+q.total_pct+'%').join('');
    if(result.identity_counts) $('info').textContent += '\n'+Object.entries(result.identity_counts).map(([k,n])=>k+' '+n+' 条').join(' · ');
    const mismatches = Object.entries(result.close_discrepancies||{});
    if(mismatches.length){
      const details=document.createElement('details');
      details.appendChild(document.createElement('summary')).textContent='逐日核对收盘 · '+mismatches.length+' 日';
      details.appendChild(document.createElement('p')).textContent=mismatches.sort().map(([day,c])=>
        day+'   末根 '+(c.last_bar??'缺失')+'   日线 '+(c.daily_close??'缺失')+'   差值 '+(c.difference??'—')).join('\n');
      $('alerts').appendChild(details);
    }
    $('attempts').textContent=result.attempts.map(a=>[a.series==='nav'?'净值':a.series==='daily'?'收盘':'',names[a.source],a.window.join(' 至 '),statuses[a.status],
      a.source_type,a.error??(a.returned_count??a.count)+' 条',a.returned_range?'渠道返回 '+a.returned_range.join(' 至 '):'',
      a.cache?({hit:'缓存命中',live:'实时获取',stale:'更新失败，使用旧快照'})[a.cache]+' '+a.obtained_at:''].join('  ')).join('\n');
    page=0;raw(false);table();chart();
    $('results').hidden=false;
  }catch(err){$('status').textContent='查询失败';$('info').textContent=err.message}
  finally{for(const el of form.elements)el.disabled=false}
};
async function init(){
  const res=await fetch('/api/tools');
  const payload=await res.json();
  tools=payload.tools;
  $('modules').textContent=payload.components.map(c=>c.name+' · '+(c.entry&&c.interpreter?c.environment:'入口或环境缺失')).join('\n');
  $('tool').replaceChildren(...tools.map(t=>new Option(t.title,t.id)));
  const iso=d=>new Date(d+8*3600000).toISOString().slice(0,10);
  $('start').value=iso(Date.now()-365*86400000);
  $('end').value=iso(Date.now()-86400000);
  $('tool').onchange=setup;
  setup();$('run').disabled=false;
}
init().catch(err=>$('info').textContent=err.message);
