"use strict";
const el = id => document.getElementById(id);
const states = {queued:"排队中", paused:"已暂停", stopping:"正在中断", cancelled:"已停止", completed:"已完成", registered:"已登记，待前瞻验证", abstained:"依据不足，本次弃权", running:"运行中", failed:"运行失败", pass:"校验通过", mismatch:"存在差异", incomplete:"未完成",
  unfinished:"尚无结论", no_valid_candidate:"候选均未通过计算", review_failed:"回测完成，独立复核失败"};
const modes = {joint:"联合探索", reports:"根据最新 Trading 报告登记因子", independent:"RD 独立探索", registered:"登记计划复算"};
const decisions = {adopt:"采纳", adapt:"修改", independent:"另提策略"};
const roleGroups = {
  "分析师":{etf_analyst_v2:"ETF 产品",market_analyst_v2:"行情", fundamentals_analyst_v2:"基本面",news_analyst_v2:"新闻", index:"指数与股票池",sector:"行业",financials:"财报",sentiment:"情绪"},
  "研究与交易":{bull:"多方",bear:"空方",research_manager_v2:"研究经理",trader_v2:"交易员"},
  "风险评议":{risky:"激进风险",safe_analyst_v2:"保守风险",neutral:"中性风险",risk_manager_v2:"风险经理"}
};
const roleNames = Object.assign({}, ...Object.values(roleGroups));
const toolNames = {auction_segments:"分段收益核验", auction_outcomes:"成交与收盘参考价", training_bars:"训练期行情",
  read_evidence:"读取证据原文",market_query:"公共数据",market_page:"回执翻页",market_original:"核对来源原文",
  lookup_news:"归档事件", lookup_filing:"持仓与财报", stock_disclosures:"证券公告", stock_news:"个股资讯",
  get_etf_fundamentals:"ETF 产品资料", lookup_market:"市场资料", get_research_feed:"行情来源",
  get_technical_indicators:"技术指标", get_stock_news_headlines_unified:"新闻标题", get_index_data:"指数行情",
  get_sector_daily_tool:"行业行情", get_market_breadth:"市场宽度"};

function teamRoles(run, round) {
  const team = round.trading_team || {};
  const saved = [...new Set([...Object.keys(team.reports || {}), ...Object.keys(team.role_deliveries || {})])];
  if (!team.expected_roles?.length && run.strategy_mode === "independent") return saved;
  const funds = run.research_context?.funds;
  const etf = Array.isArray(funds) ? funds.length > 0 : saved.includes("etf_analyst_v2") ||
    Boolean(run.ticker && !saved.includes("fundamentals_analyst_v2"));
  const expected = team.expected_roles?.length ? team.expected_roles : Object.keys(roleNames).filter(
    role => etf ? role !== "fundamentals_analyst_v2" : !["etf_analyst_v2","financials"].includes(role));
  return [...new Set([...expected, ...saved])];
}

function roleStatus(run, round, role) {
  const team = round.trading_team || {}, audit = team.research_audit || {};
  const report = team.reports?.[role] || "";
  const delivery = team.role_deliveries?.[role];
  if (/^研究经理依据不足，主动弃权/.test(report)) return "主动弃权";
  // Older runs marked a successful three-section delivery partial when the
  // last section proposed another question. Failed turns recorded a tool limit.
  if (delivery?.status === "partial" && delivery.sections?.length === 3 &&
      delivery.sections.some(s => s.kind !== "fact") && report.startsWith("部分完成\n") &&
      delivery.pending?.length && report.endsWith("\n待处理：" + delivery.pending.join("；")) &&
      audit.tool_limits && !audit.tool_limits[role] && !audit.fact_reviews?.[role]?.some(r => r.unresolved?.length) &&
      delivery.pending.every(q => !isRoleReviewIssue(q))) return "已交稿";
  if (delivery?.status === "facts_only" && delivery.sections?.some(s => s.kind === "observation")) return "已交观察";
  if (delivery?.status === "unavailable" && (delivery.pending?.some(isRoleReviewIssue) ||
      audit.fact_reviews?.[role]?.some(check => check.unresolved?.length))) return "复核未通过";
  const deliveryStatus = {complete:"已交稿", partial:"部分完成", facts_only:"仅有事实", unavailable:"未交稿", abstained:"主动弃权"};
  if (deliveryStatus[delivery?.status]) return deliveryStatus[delivery.status];
  const stage = run.last_recorded_stage || run.stage || "";
  const current = round === run.research_rounds?.at(-1) &&
    (team.active_roles?.includes(role) || team.active_role === role || stage === "TradingAgents-CN 研究图 · " + role);
  if (delivery?.status === "in_progress" && ["failed","cancelled","unfinished"].includes(run.status)) {
    if (delivery.sections?.length) return "部分完成";
    if (delivery.facts?.length) return "仅有事实";
  }
  if (current && run.status === "paused") return "已暂停";
  if (current && run.status === "running") return "进行中";
  if (current && ["failed","cancelled","stopping"].includes(run.status) && (!report || team.active_role)) return "在此中断";
  if (delivery?.status === "in_progress" && run.status === "running") return "进行中";
  if (/^(模型未交稿|模型未交付有效提案)/.test(report)) return "未交稿";
  if (audit.fact_reviews?.[role]?.some(check => check.unresolved?.length)) return "复核未通过";
  if (report.startsWith("该角色的解释仍待核实")) return "仅有核验记录";
  if (report && audit.source?.reports?.[role] && !audit.roles?.includes(role)) return "沿用原稿";
  if (report) return "已交稿";
  if (round.trading_queries?.some(entry => entry.role === role)) return "仅有查询记录";
  if (run.status === "failed" && round === run.research_rounds?.at(-1) && stage.startsWith("TradingAgents-CN 研究图 · ")) {
    const order = team.expected_roles || [], stopped = order.indexOf(stage.split(" · ").pop());
    if (stopped >= 0 && order.indexOf(role) > stopped) return "未运行";
  }
  return ["queued","running","paused"].includes(run.status) && !round.proposal ? "等待交稿" : "无交稿记录";
}

// Split only explicit headings and enumeration markers, preserving the model's assertions.
function analysisGroups(source){
  const text=source.replace(/\*\*([^*]+)\*\*/g,"$1").replace(/^(?:观察|意见|假设)[：:]\s*/,"");
  const headings=/(?:^|[\n。；]\s*)(结论|主要判断|信号全部在[^。\n：]{1,24}可得|信号|规则|目标变量|理由|对照|对照组|证伪条件|失效条件|依据|引用事实|证据|局限|关键局限|风险提示|证据不足|反证|观察信号|建议|下一步|实验固定对照)[：:]\s*/g;
  const groups=[];
  let cursor=0,label="";
  function push(end){
    const value=text.slice(cursor,end).trim();
    if(value)groups.push({label,value});
  }
  for(const match of text.matchAll(headings)){
    push(match.index+(/^[。；]/.test(match[0])?1:0));
    label=match[1];cursor=match.index+match[0].length;
  }
  push(text.length);
  return groups;
}

function analysisItems(text){
  const marker=/(?:^|(?<=[：:；;。\n，、])\s*)(?:[①②③④⑤⑥⑦⑧⑨⑩]|[（(][a-zA-Z0-9一二三四五六七八九十]{1,2}[）)]|其[一二三四五六七八九十][，、]|[-*]\s+)/g;
  const marks=[...text.matchAll(marker)];
  if(marks.length<2)return {items:[],tail:text};
  const intro=text.slice(0,marks[0].index).trim();
  const items=marks.map((m,i)=>text.slice(m.index+m[0].length,marks[i+1]?.index).trim().replace(/[，；、;]$/,""));
  const [last,...after]=items.pop().split(/(?<=。)\s*(?=\S)/);
  items.push(last);
  return {intro,items,tail:after.join("")};
}

function analysisBody(text){
  const box=node("div",undefined,"analysis-body");
  const {intro,items,tail}=analysisItems(text);
  if(items.length){
    if(intro)box.append(reportParagraph(intro));
    const list=node("ol");
    items.forEach(part=>{
      const li=node("li");li.append(reportText(part));list.append(li);
    });
    box.append(list);
  }
  for(const paragraph of tail.split(/\n+|(?<=。)\s*(?=\S)/)){
    if(paragraph.trim())box.append(reportParagraph(paragraph.trim()));
  }
  return box;
}

function roleReading(text,selection){
  const box=node("div",undefined,"role-reading");
  const groups=analysisGroups(text);
  const lead=groups.find(g=>["规则","结论","主要判断"].includes(g.label))||groups[0];
  if(!lead)return box;
  const main=node("section",undefined,"analysis-lead");
  if(lead.label)main.append(node("h5",lead.label));
  const parts=lead.value.split(/(?<=。)\s*(?=\S)/);
  if(!lead.label && parts.length>1){
    main.append(reportParagraph(parts.shift()));
    groups.splice(groups.indexOf(lead)+1,0,{label:"分析说明",value:parts.join("")});
  }else main.append(analysisBody(lead.value));
  box.append(main);
  const rest=groups.filter(g=>g!==lead);
  const reason=rest.find(g=>g.label==="理由");
  if(reason){
    const why=node("section",undefined,"analysis-reason");
    why.append(node("h5",reason.label),analysisBody(reason.value));box.append(why);
    rest.splice(rest.indexOf(reason),1);
  }
  if(!rest.length)return box;
  const panels=[];
  const nav=node("nav",undefined,"reading-switch");nav.setAttribute("aria-label","分析分段");
  const labels={对照:"对照方案",证伪条件:"证伪条件",目标变量:"预测目标"};
  for(const [i,g] of rest.entries()){
    const title=g.label.startsWith("信号全部在")?"信号":labels[g.label]||g.label||"范围";
    const panel=analysisBody(g.value);
    if(g.label.startsWith("信号全部在"))panel.prepend(node("h5",g.label));
    const button=node("button",title);button.type="button";button.onclick=()=>select(i);
    nav.append(button);panels.push(panel);
  }
  function select(index){
    if(selection)selection.dataset.reading=String(index);
    panels.forEach((p,i)=>{
      p.hidden=i!==index;
      nav.children[i].setAttribute("aria-pressed",String(i===index));
    });
  }
  if(panels.length>1)box.append(nav);
  else box.append(node("h5",nav.textContent));
  box.append(...panels);
  select(Math.min(Number(selection?.dataset.reading)||0,panels.length-1));
  return box;
}

const sectionKinds = {observation:"研究观察", hypothesis:"待检验假设", opinion:"角色判断", fact:"回执事实"};

function roleNotes(container, heading, messages, tone) {
  if (!messages.length) return;
  const region = node("section", undefined, "role-notes " + tone);
  region.append(node("h4", heading));
  const list = node("ul", undefined, "delivery-pending");
  for (const message of messages) list.append(node("li", message));
  region.append(list);
  container.append(region);
}
function isRoleReviewIssue(text) {
  return /^(?:本节未通过核验|提案复核后仍与证据冲突|复核未通过|本节核验失败)/.test(text);
}

function linkRoleReceipts(element, queries, openQuery) {
  const ids = new Map(queries.map((q, i) => [q.evidence_id, i]));
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  const targets = [];
  while (walker.nextNode()) {
    const text = walker.currentNode;
    if (text.data.includes("E-") && !text.parentElement.closest("button,select,pre,kbd,.katex")) targets.push(text);
  }
  for (const text of targets) {
    const result = document.createDocumentFragment();
    let offset = 0;
    for (const match of text.data.matchAll(/\[(E-[a-zA-Z0-9]+(?::[a-zA-Z0-9_]+)?)\]|E-[a-zA-Z0-9]+(?::[a-zA-Z0-9_]+)?/g)) {
      const id = (match[1]||match[0]).split(":")[0], index = ids.get(id);
      if (index === undefined) continue;
      const b = node("button", String(index+1), "receipt-citation");
      b.type="button";
      b.title=match[0]+" · "+(toolNames[queries[index].request?.tool] || queries[index].request?.tool || "查看原文");
      b.setAttribute("aria-label","查看证据 "+b.title);
      b.onclick = () => openQuery(index);
      result.append(text.data.slice(offset, match.index), b);
      offset = match.index + match[0].length;
    }
    if (offset) { result.append(text.data.slice(offset)); text.replaceWith(result); }
  }
}

function showRoleDelivery(container, delivery, queries, openQuery, originalQuestion, selectedIndex) {
  const sections = delivery.sections || [];
  const pending = delivery.pending || [];
  const issues = pending.filter(isRoleReviewIssue);
  const questions = pending.filter(s => !isRoleReviewIssue(s));
  const handoffs = delivery.handoffs || [];
  if (issues.length) roleNotes(container, "未通过的核验", issues, "role-review");
  if (sections.length) {
    const bar = node("div", undefined, "role-section-bar"), content = node("div", undefined, "role-section-content");
    const label = node("h4", undefined, "delivery-heading");
    bar.append(label);
    const picker = node("select", undefined, "role-section-picker");
    if (sections.length > 1) {
      picker.setAttribute("aria-label", "选择角色小节");
      sections.forEach((s, i) => picker.add(new Option((i+1) + " / " + sections.length + " · " + (sectionKinds[s.kind] || "小节"), String(i))));
      bar.append(picker);
    }
    function show(i) {
      const s = sections[i];
      container.dataset.section = i;
      picker.value = String(i);
      label.textContent = sectionKinds[s.kind] || "已交付小节";
      content.replaceChildren();
      if (i > 0 && s.question && s.question !== originalQuestion && s.question !== sections[0].question) {
        content.append(node("p", s.question, "role-followup"));
      }
      const text = (s.text || "").replace(/^(?:观察|意见|假设)[：:]\s*/, "");
      if(container.dataset.readingKey!==container.dataset.key+":"+i){
        container.dataset.readingKey=container.dataset.key+":"+i;
        delete container.dataset.reading;
      }
      content.append(roleReading(text,container));
      linkRoleReceipts(content, queries, openQuery);
      const sources = node("div", undefined, "evidence-actions");
      const usedTools=new Map();
      for (const id of new Set((s.evidence_ids || []).map(id => id.split(":")[0]))) {
        const index = queries.findIndex(q => q.evidence_id === id);
        if (index < 0) continue;
        const tool = queries[index].request?.tool;
        const link = node("button", (toolNames[tool] || tool || id) + " ↗");
        link.type = "button"; link.title = id; link.onclick = () => openQuery(index);
        if(!usedTools.has(tool))usedTools.set(tool,[]);
        usedTools.get(tool).push({link,index});
      }
      for(const [tool,items] of usedTools){
        if(items.length===1)sources.append(items[0].link);
        else{
          const group=fold(sources,(toolNames[tool]||tool||"证据")+" · "+items.length);
          for(const {link,index} of items){
            link.textContent="证据 "+(index+1)+" ↗";group.append(link);
          }
        }
      }
      if(sources.childElementCount)content.append(sources);
    }
    picker.onchange = () => show(Number(picker.value));
    container.append(bar, content);
    show(Math.min(selectedIndex || 0, sections.length - 1));
  }
  roleNotes(container, delivery.status === "abstained" ? "弃权原因" : "角色留下的待查问题",
    questions, "role-pending");
  if (handoffs.length) {
    const region = node("section", undefined, "role-notes role-handoffs");
    region.append(node("h4", "下游待验证"));
    for (const item of handoffs) {
      const row = node("div", undefined, "role-handoff");
      row.append(node("strong", item.target || "下游"), reportParagraph(item.text));
      if (item.evidence_ids?.length) row.append(node("small", item.evidence_ids.join(" · ")));
      region.append(row);
    }
    container.append(region);
  }
  if (delivery.facts?.length) {
    const facts = fold(container, "工具回执摘录 · " + delivery.facts.length + " 条");
    facts.open = !sections.length;
    const list = node("ul", undefined, "delivery-facts");
    for (const fact of delivery.facts) {
      const item = node("li", fact.text);
      const baseId = fact.id?.split(":")[0];
      const index = baseId ? queries.findIndex(q => q.evidence_id === baseId) : -1;
      if (index !== -1) {
        const button = node("button", "查看回执", "receipt-link");
        button.type = "button";
        button.title = fact.id;
        button.onclick = () => openQuery(index);
        item.append(" ", button);
      }
      list.append(item);
    }
    facts.append(list);
  }
}

function node(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function metric(label, value, first) {
  const card = node("div", undefined, "metric-card" + (first ? " emphasis" : ""));
  card.append(node("span", label, "metric-label"), node("strong", value));
  el("summary").append(card);
}
function resultTable(detail, rows, phase, ticker) {
  if (!rows.length) return;
  const wrap = node("div", undefined, "table-scroll");
  const table = node("table", undefined, "data-table");
  const head = table.createTHead().insertRow();
  for (const label of ["方案", "组合扣费收益", "相对基线（百分点）", ticker ? ticker + " 触发天数" : "各 ETF 触发合计", "最大回撤", "费用含滑点（元）"]) head.append(node("th", label));
  const body = table.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    const baseline = row.id === "baseline";
    tr.insertCell().textContent = baseline ? "原组合" : row.id;
    if (row.error) { const cell = tr.insertCell(); cell.colSpan = 5; cell.textContent = row.error; continue; }
    const hits = ticker ? row.triggers?.[ticker] : row.triggers && Object.values(row.triggers).reduce((a,b) => a+b,0);
    const delta = (row.gain_pp > 0 ? "+" : "") + row.gain_pp.toFixed(3);
    for (const value of [row.net_pct.toFixed(3) + "%", baseline ? "—" : delta, baseline ? "—" : hits ?? "—", row.max_drawdown_pct.toFixed(2) + "%", row.cost_cny.toFixed(2)]) tr.insertCell().textContent = value;
  }
  wrap.append(table);
  detail.append(node("h3", phase + " · " + rows[0].from_day + " 至 " + rows[0].to_day), wrap);
}
function fold(parent, label, text) {
  const panel = node("details");
  panel.append(node("summary", label));
  if (text) panel.append(reportParagraph(text));
  parent.append(panel);
  return panel;
}
function recordLink(parent, label, url) {
  const link = node("a", label);
  link.href = url; link.target = "_blank"; link.rel = "noopener";
  parent.append(link);
}
const coverageFields = {unit_nav:"单位净值",premium_pct:"折溢价率",amount:"成交额","$amount":"成交额",
  prior_close:"前收盘价",open:"开盘价",entry:"成交参考价",close:"收盘价",gap_pct:"开盘缺口",
  before_pct:"开盘至约 09:35",after_pct:"约 09:35 至收盘"};

function showReceiptCoverage(parent, entry) {
  const info = entry.receipt_coverage || {};
  if (info.truncated && info.available_sessions) {
    parent.append(node("p", "仅返回最近 " + info.returned_sessions + " / " + info.available_sessions + " 个交易日。"));
  }
  const counts = [["aligned","个对齐交易日"],["high_opens","个高开日"],["matched","条匹配记录"],
    ["events_count","条事件"],["holdings_count","条持仓"]]
    .filter(([key]) => Number.isFinite(info[key])).map(([key,unit]) => info[key] + " " + unit);
  if (counts.length) parent.append(node("small", counts.join(" · "), "coverage-counts"));
  for (const [series, data] of Object.entries(info.series || {})) {
    const fields = Object.entries(data.values_by_field || {});
    const line = node("div", undefined, "coverage-line");
    line.append(node("strong", series === "rows" ? "逐日数据" : series), node("span", [...(data.window?.length ? [data.window.join(" 至 ")] : []),
      ...(Number.isFinite(data.rows_count) ? [data.rows_count + " 行"] : [])].join(" · ")));
    if (fields.length) line.append(node("small", fields.map(([key,n]) => (coverageFields[key] || key) + " " + n + " 条").join(" · ")));
    parent.append(line);
  }
  const gap = info.gap;
  if (typeof gap === "string" && gap.trim()) parent.append(node("p", gap, "coverage-gap"));
}

function showAuctionRows(item, rows) {
  const records = Object.entries(rows || {});
  if (!records.length) return;
  const details = fold(item, "逐日价格与分段收益 · " + records.length + " 行");
  details.className = "auction-rows";
  function populate() {
    if (!details.open || details.querySelector("table")) return;
    const filter = node("select");
    filter.setAttribute("aria-label", "筛选逐日明细");
    filter.add(new Option("全部交易日", "all"));
    filter.add(new Option("仅高开日", "high"));
    const count = node("small"), controls = node("div", undefined, "auction-row-controls");
    controls.append(filter, count);
    const wrap = node("div", undefined, "auction-row-table"), table = node("table");
    const head = table.createTHead().insertRow();
    for (const label of ["日期","缺口 %","开盘价","约 09:35 参考价","收盘价","开盘至约 09:35 %","约 09:35 至收盘 %"]) {
      const th = node("th", label); th.scope = "col"; head.append(th);
    }
    const body = table.createTBody();
    function display() {
      body.replaceChildren();
      for (const [day, r] of records) {
        if (filter.value === "high" && !(r.gap_pct > 0)) continue;
        const row = body.insertRow();
        row.append(node("th", day));
        for (const field of ["gap_pct","open","entry","close","before_pct","after_pct"]) {
          const value = r[field];
          row.insertCell().textContent = !Number.isFinite(value) ? "—" : field.endsWith("_pct") ? value.toFixed(4) : String(value);
        }
      }
      count.textContent = body.rows.length + " 行";
    }
    filter.onchange = display;
    wrap.append(table); details.append(controls, wrap); display();
  }
  details.ontoggle = populate;
}

function showStructuredRows(parent, result) {
  const data = result?.result ?? result;
  if (!data || typeof data !== "object") return;
  const sets = [];
  function collect(name, rows) {
    if (!Array.isArray(rows) || !rows.length || !rows.every(r => r && typeof r === "object" && !Array.isArray(r))) return;
    const fields = [...new Set(rows.flatMap(r => Object.keys(r).filter(k => r[k] != null &&
      ["string","number","boolean"].includes(typeof r[k]) && !["url","link","report_url","source_url"].includes(k))))];
    if (fields.length) sets.push({name, rows, fields});
  }
  if (Array.isArray(data)) collect("记录", data);
  else {
    for (const [key, rows] of Object.entries(data)) collect(key, rows);
    for (const [key, rows] of Object.entries(data.data || {})) collect(key, rows);
    if (Array.isArray(data.indexes)) {
      for (const index of data.indexes) {
        if (index?.symbol) collect(index.symbol, index.daily);
      }
    }
    if (data.rows && typeof data.rows === "object" && !Array.isArray(data.rows)) {
      collect("rows", Object.entries(data.rows).map(([date, values]) => ({date, ...values})));
    }
  }
  if (!sets.length) return;
  const labels = {daily:"日线",rows:"逐行记录",row_page:"已读取的行",holdings:"持仓",events:"事件",items:"条目",candidates:"候选",
    reports:"报告",indexes:"指数",code:"代码",symbol:"代码",name:"名称",date:"日期",report_date:"报告日",
    period_end:"报告期末",published_date:"公开日",weight_pct:"权重 %",title:"标题",source:"来源",category:"类别",
    obtained_at:"取得时间", ...coverageFields};
  const details = fold(parent, "查看数据表 · " + sets.map(s => (labels[s.name] || s.name) + " " + s.rows.length + " 行").join("、"));
  details.className = "structured-rows";
  if (Array.isArray(data.row_page) && Number.isInteger(data.total_rows)) {
    details.append(node("p", "本页返回 " + data.row_page.length + " 行，符合查询条件的记录共 " + data.total_rows + " 行。"));
  }
  details.ontoggle = () => {
    if (!details.open || details.querySelector("table")) return;
    const controls = node("div", undefined, "auction-row-controls");
    const select = node("select"), search = node("input"), count = node("small");
    select.setAttribute("aria-label","选择回执数据表");
    sets.forEach((s, i) => select.add(new Option(labels[s.name] || s.name, String(i))));
    if (sets.length > 1) controls.append(select);
    search.type = "search"; search.placeholder = "按日期、代码或关键词筛选"; search.setAttribute("aria-label",search.placeholder);
    controls.append(search, count);
    const wrap = node("div", undefined, "auction-row-table"), table = node("table");
    wrap.append(table); details.append(controls, wrap);
    function display() {
      const {fields, rows} = sets[Number(select.value)];
      const term = search.value.trim().toLowerCase();
      table.replaceChildren();
      const head = table.createTHead().insertRow();
      for (const f of fields) {
        const th = node("th", labels[f] || f); th.scope = "col"; head.append(th);
      }
      const body = table.createTBody();
      for (const r of rows) {
        if (term && !fields.some(f => String(r[f] ?? "").toLowerCase().includes(term))) continue;
        const row = body.insertRow();
        for (const f of fields) row.insertCell().textContent = r[f] ?? "—";
      }
      count.textContent = body.rows.length + " / " + rows.length + " 行";
    }
    search.oninput = select.onchange = display;
    display();
  };
}

function showQueryEvidence(parent, entry, key, expanded) {
  const request = entry.request || {};
  const result = entry.result;
  const args = request.arguments || request;
  const name = [entry.batch && "第 "+entry.batch+" 批", roleNames[entry.role] || entry.role, toolNames[request.tool] || request.tool,
    result?.dataset_title || args.dataset,
    args.event_day, args.symbol || (request.tool === "lookup_filing" ? args.query : null)].filter(Boolean).join(" · ");
  const issue=["failed","invalid_parameters","permission_denied","unavailable"].includes(result?.status);
  const item = fold(parent, (issue?"未成功 · ":"")+(name || "工具查询")+
    (args.evidence_id?" · "+args.evidence_id:"")+(args.day?" · "+args.day:""));
  if(issue)item.append(node("p",result.detail||result.gap||"查询未成功","problem"));
  item.id = "query-" + key;
  item.dataset.key = key;
  item.open = expanded.has(key);
  const coverage = {success:"已取得记录",partial:"部分覆盖",unavailable:"渠道不可用",permission_denied:"缺少权限",found:"已取得记录",no_match:"窗口内无匹配",outside_coverage:"来源未覆盖查询期",failed:"查询失败",invalid_parameters:"查询参数无效"}[result?.status];
  if (coverage) {
    const n = result.matched ?? result.count ?? result.result?.holdings?.length;
    item.append(node("small", coverage + (n != null ? " · " + n + " 条" : "")));
  }
  if (entry.followup?.reason) {
    const parent = entry.followup.parent || {};
    const args = parent.arguments || parent;
    const context = [toolNames[parent.tool] || parent.tool, args.event_day || args.day, args.symbol].filter(Boolean);
    item.append(node("p", context.join(" · ") + " → " + entry.followup.reason));
  }
  const summary = result?.summary;
  if(result?.receipt) {
    item.append(node("p", ["数据回执 "+result.receipt,result.access].filter(Boolean).join(" · ")));
    if(result.derived_from) {
      const origin = result.derived_from;
      item.append(node("p", "标的来自 "+origin.symbol+" · "+origin.date+" · "+origin.receipt));
    }
    if(result.warnings?.length)item.append(node("p",result.warnings.join("。")));
    if(result.kind==="market_original") {
      item.append(node("strong",result.title+" · 第 "+result.page+" / "+result.pages+" 页"));
      item.append(node("pre",result.text));
    }
  }
  showReceiptCoverage(item, entry);
  if (summary && request.tool === "auction_segments") {
    item.classList.add("segment-card");
    if (!request.arguments?.day) item.open = true;
    item.append(node("p", summary.window.join(" — ") + "　·　对齐 " + summary.aligned + "/" + summary.expected
      + " 个交易日　·　高开 " + summary.high_opens + " 天", "segment-scope"));
    const table = node("table", undefined, "segment-stats");
    const head = table.createTHead().insertRow();
    for (const name of ["区间","平均收益","中位数","下跌天数"]) head.append(node("th", name));
    const tbody = table.createTBody();
    for (const [field, label] of [["before_pct","开盘至成交参考价"], ["after_pct","成交参考价至收盘"]]) {
      const stats = summary[field];
      if (!stats) continue;
      const row = tbody.insertRow();
      row.append(node("th", label));
      for (const n of [stats.mean, stats.median]) row.append(node("td", (n > 0 ? "+" : "") + n.toFixed(2) + "%", n < 0 ? "negative" : "positive"));
      row.append(node("td", stats.down + " / " + summary.high_opens));
    }
    item.append(table);
    item.append(node("small", summary.basis));
    showAuctionRows(item, result.rows);
  } else if (Array.isArray(result?.rows)) {
    item.append(node("p", result.rows.length + " 行"));
  } else if (result?.rows) {
    const dates = Object.keys(result.rows).sort();
    item.append(node("p", dates.length ? dates.length + " 行 · " + dates[0] + " 至 " + dates.at(-1) : "返回 0 行"));
  } else if (!entry.receipt_coverage?.gap && (result?.gap || result?.result?.gap)) {
    item.append(node("p", result.gap || result.result.gap));
  }
  if (request.tool !== "auction_segments") showStructuredRows(item, result);
  const raw = fold(item, "查看查询参数与完整工具原文");
  raw.className = "query-original";
  raw.dataset.key = key + ":raw";
  raw.open = expanded.has(raw.dataset.key);
  raw.append(node("pre", JSON.stringify(request, null, 2)));
  if (typeof result?.result === "string") raw.append(node("pre", result.result));
  raw.append(node("pre", JSON.stringify(result, null, 2)));
  const links = new Map();
  function findLinks(value) {
    if (!value || typeof value !== "object") return;
    for (const [field, v] of Object.entries(value)) {
      if (typeof v === "string" && /^https?:\/\/[^\s]+$/i.test(v)) {
        links.set(v, value["新闻标题"] || value["公告标题"] || value.title || field);
      } else if (typeof v === "object") findLinks(v);
    }
  }
  findLinks(result);
  for (const [url, title] of links) {
    const link = node("p");
    recordLink(link, "打开来源 · " + title, url);
    raw.append(link);
  }
}
function accountSummary(parent, round, account, metrics, openingGap, validation) {
  parent.append(node("h3", "实验 " + round + (validation ? " · 开发验证期组合表现" : " · 组合表现")));
  const grid = node("dl", undefined, "rd-account-metrics");
  function item(label, value, suffix, digits) {
    if (!Number.isFinite(value)) return;
    const entry = node("div");
    entry.append(node("dt", label), node("dd", value.toFixed(digits) + suffix));
    grid.append(entry);
  }
  item("模型组合扣费收益", account.portfolio_net_pct, "%", 3);
  item("原组合扣费收益", account.baseline_net_pct, "%", 3);
  item("相对原组合", account.gain_pp, " 个百分点", 3);
  if (openingGap && metrics) {
    const values = new Map(metrics.split(/\r?\n/).map(line => line.trim().split(/\s+/)).filter(row => row.length === 2));
    item("逢高开减仓收益", Number(values.get("all_high_net_pct")), "%", 3);
    const difference = Number(values.get("gain_over_all_high_pp"));
    item("相对逢高开减仓", difference, " 个百分点", 3);
    if (Number.isFinite(difference)) {
      const comparison = difference === 0 ? "相同" : difference > 0 ? "更高" : "更低";
      parent.append(node("p", "本段回测中，与每逢高开尝试减仓相比，模型筛选后的组合扣费收益" + comparison + "。"));
    }
  }
  item(openingGap ? "模型实际减仓天数" : "模型触发天数", account.triggers, " 天", 0);
  if (openingGap && Number.isFinite(account.eligible_days)) {
    item("高开且有可卖额度", account.eligible_days, " 天", 0);
    item("模型减仓信号", account.signal_days, " 天", 0);
    item("有信号但无额外成交", account.blocked_days, " 天", 0);
  }
  item("费用含滑点", account.cost_cny, " 元", 2);
  parent.append(grid);
}
const stageNames = {direct_exp_gen:"提出假设", coding:"编写与校验", running:"训练与回测", feedback:"研究评审", record:"归档"};
const clockTime = value => new Date(value).toLocaleTimeString("zh-CN", {timeZone:"Asia/Shanghai", hour12:false});
const auctionFactors = {
  AU_GAP: ["开盘涨跌幅", "今天比昨收高开了多少？", "今日开盘价 ÷ 昨日收盘价 − 1", "例如昨天收在 1 元，今天开在 1.02 元，开盘涨幅就是 2%。用它检验高开的幅度能否区分随后上涨和回落。"],
  AU_GAPATR14: ["高开幅度与近期波动", "同样的高开，对这只基金算大吗？", "开盘涨跌幅 ÷ 近 14 个交易日平均真实波幅", "每天将当日高低价差、最高价与前收价的绝对差、最低价与前收价的绝对差取最大值，再对 14 天取平均。这里分母是价格波幅，结果按模型原式计算；历史不足或分母为零时没有有效值。"],
  AU_MOM5: ["近五日涨跌幅", "高开之前，过去五个交易日总体涨了还是跌了？", "昨日收盘价 ÷ 起点收盘价 − 1", "以昨天为终点，向前数五个交易日作为起点，比较两端的复权收盘价。用这项观察顺着原有走势高开和逆势高开是否有不同表现。"],
  AU_CLOSEPOS: ["昨收在全天的位置", "昨天收盘更靠近最高价，还是最低价？", "（昨收 − 昨日最低价）÷（昨日最高价 − 昨日最低价）", "结果通常在 0 到 1 之间，越接近 1，说明昨天收盘越靠近全天高点。如果最高价等于最低价，本轮取中间值 0.5。"],
  AU_VOLRATIO20: ["昨日成交量比", "昨天的成交量是平时的几倍？", "昨日成交量 ÷ 截至昨日的 20 个交易日平均成交量", "值为 2 表示昨天成交量是近 20 日均量的两倍。用它检验放量之后的高开是否更容易延续。历史不足或均量为零时没有有效值。"]
};

function addRoundFactors(section, tasks, run, round, expanded) {
  if (!tasks.length) return;
  const labels={amt_ratio_20:"成交额比率",amt_decay_20:"成交额衰减",gap_z_20:"缺口标准化",
    gap_vol_z_20:"波动率调整缺口",gap_breakout_1:"前高突破幅度"};
  const view=node("section",undefined,"factor-reader");
  const head=node("header"),count=node("small");
  head.append(node("h4","候选因子"),count);
  const nav=node("nav",undefined,"factor-switch"),body=node("article");
  nav.setAttribute("aria-label","第 "+round+" 轮候选因子");
  const state=el("research-progress");
  const key="factor"+round;
  function choose(index){
    state.dataset[key]=String(index);
    for(const [i,button] of [...nav.children].entries())button.setAttribute("aria-pressed",String(i===index));
    count.textContent=(index+1)+" / "+tasks.length;
    const task=tasks[index];
    const wording=run.protocol_type==="opening_gap" && Object.hasOwn(auctionFactors,task.name)?auctionFactors[task.name]:null;
    const title=node("div",undefined,"factor-identity");
    const name=labels[task.name]||wording?.[0];
    title.append(node("h3",name||task.name));
    if(name)title.append(node("code",task.name));
    const description=(task.description||"").replace(/^\[[A-Za-z /_-]+\]\s*/,"");
    const sentences=description.split(/(?<=。)\s*/).filter(Boolean);
    body.replaceChildren(title);
    if(sentences.length)body.append(reportParagraph(sentences.shift()));
    if(task.formula)body.append(factorFormula(task.formula));
    else if(wording)body.append(node("p",wording[2],"rd-formula"));
    if(sentences.length){
      const list=node("ul",undefined,"factor-points");
      for(const text of sentences){
        const point=node("li");
        point.append(reportText(text));list.append(point);
      }
      body.append(list);
    }else if(wording)body.append(node("p",wording[3]));
    const raw=fold(body,"因子定义原文");
    raw.dataset.key=round+":definition:"+task.name;
    raw.open=expanded.has(raw.dataset.key);
    raw.append(node("pre",[task.formula,task.description].filter(Boolean).join("\n\n")));
  }
  tasks.forEach((task,i)=>{
    const label=labels[task.name]||task.name;
    const button=node("button",label);
    button.title=task.name;button.type="button";
    button.onclick=()=>choose(i);
    nav.append(button);
  });
  view.append(head,nav,body);section.append(view);
  choose(Math.min(Number(state.dataset[key])||0,tasks.length-1));
}

function renderMemory(body, run, expanded) {
  const journal=run.research_memory||[], history=run.history_evidence||[];
  const labels={pending:"待验证",plan_only:"仅参考设计",accepted:"RD 采纳",rejected:"RD 未采纳",no_result:"无有效评测"};
  function card(h,prior) {
    const status=h.outcome || (h.decision===true?"accepted":h.decision===false?"rejected":"pending");
    const item=node("article",undefined,"memory-entry");
    const top=node("div",undefined,"memory-heading");
    top.append(node("strong","第 "+h.round+" 轮"),node("span",labels[status] || status));
    item.append(top);
    if(prior) recordLink(item,h.run_id+" ↗","/?run=fin_quant/"+h.run_id);
    if(h.known_through)item.append(node("small","参考数据截至 "+h.known_through));
    if(h.hypothesis||h.plan)item.append(reportParagraph(h.hypothesis||h.plan));
    if(status==="plan_only")item.append(node("p","仅提供研究思路和已登记公式，未传入结果。"));
    if(h.reason)item.append(node("strong","评审理由"),reportParagraph(h.reason));
    if(h.next_hypothesis)item.append(node("strong","下一项检验建议"),reportParagraph(h.next_hypothesis));
    if(h.repeats?.length)item.append(node("p","相同公式曾出现于 "+h.repeats.map(t=>t.run_id+" 第 "+t.round+" 轮 · "+t.name).join("、")));
    if(h.followups?.length) {
      item.append(node("strong","角色提交的检验问题"));
      for(const t of h.followups)item.append(node("p",(roleNames[t.role]||t.role)+" · "+t.text));
    }
    if(h.tasks?.length||h.metrics){
      const detail=fold(item,"因子与评测明细");
      detail.dataset.key="memory-"+(h.run_id||"current")+"-"+h.round;
      detail.open=expanded.has(detail.dataset.key);
      for(const t of h.tasks||[]){
        detail.append(node("strong",t.name));
        if(t.formula)detail.append(factorFormula(t.formula));
      }
      if(h.metrics)detail.append(node("pre",h.metrics));
    }
    body.append(item);
  }
  body.append(node("h3","本次任务 · "+journal.length+" 轮记录"));
  if(!journal.length)body.append(node("p","暂无逐轮记忆。历史任务仍可在实验结果中查看原记录。"));
  for(const h of [...journal].reverse())card(h,false);
  body.append(node("h3","其他任务 · 引用 "+history.length+" 轮"));
  if(run.history_cutoff)body.append(node("p","本次研究的共同训练截止日为 "+run.history_cutoff+"。历史采纳不代表独立验证。"));
  if(!history.length)body.append(node("p",run.history_cutoff?"未找到符合时间、范围和实验类型的记录。":"本次没有引入其他任务的研究记忆。"));
  for(const h of history)card(h,true);
}

function duration(ms) {
  if(!Number.isFinite(ms)||ms<0)return "已完成";
  const seconds=Math.round(ms/1000);
  return (seconds>=60?Math.floor(seconds/60)+" 分 ":"")+seconds%60+" 秒";
}

function planningRows(events) {
  const map = new Map();
  for (const event of events) {
    const key = event.batch + "/" + event.attempt;
    const row = map.get(key) || {};
    if (event.status === "等待回复") row.start = event.at;
    row.last = event;
    map.set(key,row);
  }
  return [...map.values()];
}

function renderProgress(run, live) {
  const batchResume = !!run.saved_query_batches && !run.can_stop && !run.can_resume && !run.checkpoint_round;
  el("resume-form").hidden = !(run.checkpoint_round || batchResume) || run.mode !== "fin_quant";
  el("resume-form").dataset.source = run.id;
  el("resume-form").dataset.kind = batchResume ? "batch" : "round";
  el("append-rounds").hidden = batchResume;
  el("resume-label").textContent = batchResume ? "已保存 " + run.saved_query_batches + " 批查数" : "从第 " + run.checkpoint_round + " 轮归档继续，追加轮数";
  el("resume-submit").textContent = batchResume ? "在新进程接着查" : "继续这次研究";
  const panel = el("research-progress"), root = el("round-progress");
  panel.hidden = run.mode !== "fin_quant";
  if (panel.hidden) return;
  const events = run.progress?.events || [], records = run.progress?.recorders || [];
  const signature = JSON.stringify([run.id, run.status, live, run.stage, run.error, run.source_versions, run.partner_proposal?.idea, run.research_rounds,
    run.workers, run.progress?.factors, run.training_effective, run.history_evidence, run.research_memory, events, records, run.progress?.accounts, run.archived_auction_check?.summary]);
  if (panel.dataset.signature === signature) return;
  const sameRun = panel.dataset.run === run.id;
  if(!sameRun)for(const key of Object.keys(panel.dataset))if(/^factor\d+$/.test(key))delete panel.dataset[key];
  const expanded = new Set(sameRun ? Array.from(root.querySelectorAll("details[open]"), d => d.dataset.key) : []);
  const previousRoles = new Map(sameRun ? Array.from(root.querySelectorAll(".role-view"), v => [v.dataset.round, v.dataset.role]) : []);
  const previousSections = new Map(sameRun ? Array.from(root.querySelectorAll(".role-document[data-section]"), v => [v.dataset.key, Number(v.dataset.section)]) : []);
  const readings = new Map(sameRun?Array.from(root.querySelectorAll("[data-reading-key]"),d=>[d.dataset.readingKey,d.dataset.reading]):[]);
  const previousChart = sameRun ? root.querySelector(".chart-choice")?.value : null;
  panel.dataset.run = run.id;

  const anchor = sameRun && Array.from(root.querySelectorAll("details[open][data-key]")).reverse()
    .find(d=>d.getBoundingClientRect().top<innerHeight && d.getBoundingClientRect().bottom>80 && d.getClientRects().length);
  const anchorTop = anchor && anchor.getBoundingClientRect().top;
  root.replaceChildren();
  const phase = run.last_recorded_stage || run.stage || states[run.status] || "";
  const stage = (run.last_recorded_stage ? "已停止 · 最后记录：" : "") + phase.replace(/[\w]+_v2\b|\b(?:bull|bear|neutral|sector|index|risky|sentiment|financials)\b/g, id => roleNames[id] || id);
  el("stage-now").textContent = stage;
  if (run.status === "failed") {
    const failure = node("aside", undefined, "rd-failure");
    failure.append(node("strong", "运行失败 · " + stage), node("p", run.error || "该阶段未记录详细错误。"));
    if (phase.startsWith("TradingAgents-CN 研究图") && !run.research_rounds?.at(-1)?.proposal && !run.experiments?.length) {
      failure.append(node("small", "本轮停在 Trading 提案阶段。RD 尚未进入因子实现、训练与回测。"));
    }
    root.append(failure);
  }
  const panes = {};
  for(const id of ["team","evidence","progress","coding","charts","review","memory","settings"]){
    panes[id]=node("div",undefined,"rd-pane");
    root.append(panes[id]);
  }
  renderResearchCharts(panes.charts,run,previousChart);
  if(!sameRun)panel.dataset.follow="true";
  function selectPane(id,follow=false){
    panel.dataset.follow=String(follow);
    panel.dataset.view=id;
    for(const key of Object.keys(panes))panes[key].hidden=key!==id;
    el("result-title").closest("section").hidden=id!=="memory";
    const roster=thisRound.trading_team;
    const roles=roster?.active_roles || (roster?.active_role?[roster.active_role]:[]);
    QuantumnFlow.renderFlow(el("workflow"),{
      id:run.id,round:roundNo,live,status:run.status,workers:run.workers,roles:roles.map(r=>roleNames[r]||r),
      stages,active,selected:id,follow,change:selectPane,
      factors:(trace.find(e=>e.kind==="tasks")?.value||[]).map(t=>t.name),
      entries:(run.progress?.factors||[]).filter(e=>e.round===roundNo)
    });
  }
  let body = panes.settings;
  if (run.resume_from) recordLink(body, "查看来源实验（继承 " + run.inherited_rounds + " 轮）", "/?run=fin_quant/" + run.resume_from);
  renderMemory(panes.memory, run, expanded);
  body.append(node("h3", "研究问题"), reportParagraph(run.question || "本轮未指定问题"));
  const training = run.training_effective || run.training_requested;
  if (training) {
    const label = (id, key) => Array.from(el(id).options).find(o => o.value === key)?.text || key;
    body.append(node("p", [label("direction", training.direction), label("trainer", training.trainer), label("validation", training.validation)].join(" · ")));
    if (["expanding","rolling"].includes(training.validation)) body.append(node("p", "每 " + training.refit_days + " 个交易日重训" +
      (training.validation === "rolling" ? "，使用最近 " + training.window_days + " 个可用交易日" : "")));
    if (run.training_reason) body.append(node("p", "RD 选择理由 · " + run.training_reason));
    if (training.model_brief) body.append(node("p", "模型设计要求 · " + training.model_brief));
    const overrides = Object.entries(training.tuning || {}).filter(([,v]) => v != null);
    if (overrides.length) body.append(node("p", "训练参数 · " + overrides.map(([k,v]) => k + " = " + v).join("，")));
  }
  const versions = Object.entries(run.source_versions || {}).filter(([,v]) => v);
  body.append(node("small", versions.length ? versions.map(([repo,v]) => repo + " " + v.commit.slice(0,8) + (v.local_changes ? "（含本地改动）" : "")).join(" · ")
    : "本次记录未提供代码版本"));
  if (run.partner_proposal?.idea) {
    body = panes.team;
    const d = fold(body, "Trading 研究经理的提案", run.partner_proposal.idea);
    d.dataset.key = "trading"; d.open = expanded.has("trading");
  }
  if (run.archived_auction_check) {
    body = panes.evidence;
    body.append(node("h4", "按归档重新核算 · 与当时的角色发言对照"));
    showQueryEvidence(body, {request:{tool:"auction_segments"}, result:run.archived_auction_check}, "archived-auction", expanded);
  }
  for (const round of run.research_rounds || []) {
    if (round.trading_team || run.strategy_mode === "joint") {
      const team = round.trading_team || {};
      const reports = team.reports || {};
      const queries = round.trading_queries || [];
      const roles = teamRoles(run, round);
      const view = node("section", undefined, "role-view");
      view.dataset.round = String(round.round);
      const menu = node("nav", undefined, "role-menu");
      menu.setAttribute("aria-label","第 " + round.round + " 轮角色");
      const mobileNav = node("label", "选择角色", "role-mobile-nav");
      const rolePicker = node("select");
      mobileNav.append(rolePicker);
      const d = node("article", undefined, "role-document");
      panes.team.append(node("h3", "第 " + round.round + " 轮 · 团队意见"), view);
      view.append(mobileNav, menu, d);
      function openQuery(index) {
        const query = document.getElementById("query-trading_queries" + round.round + ":" + index);
        if (!query) return;
        const returnFocus = document.activeElement, returnScroll = window.scrollY, sourceRole = view.dataset.role;
        selectPane("evidence");
        query.parentElement.open = true;
        query.open = true;
        query.querySelector(".return-to-role")?.remove();
        const back = node("button", "← 返回" + (roleNames[sourceRole] || "角色意见"), "return-to-role");
        back.type = "button";
        back.onclick = () => {
          selectPane("team");
          if (view.dataset.role !== sourceRole) selectRole(sourceRole);
          window.scrollTo(0, returnScroll);
          returnFocus?.focus({preventScroll:true});
        };
        query.querySelector("summary").after(back);
        const detail = query.querySelector(".auction-rows, .structured-rows, .query-original");
        if (detail) detail.open = true;
        query.scrollIntoView({block:"start"});
      }
      function selectRole(role) {
        if (d.dataset.section != null) previousSections.set(d.dataset.key, Number(d.dataset.section));
        delete d.dataset.section;
        view.dataset.role = role;
        rolePicker.value = role;
        for (const b of menu.querySelectorAll("button")) b.setAttribute("aria-pressed", String(b.dataset.role === role));
        d.dataset.key = round.round + ":trading:" + role;
        const report = reports[role] || "";
        const status = roleStatus(run, round, role);
        const delivery = team.role_deliveries?.[role];
        const title = node("header", undefined, "role-title");
        const state = node("span", status, "role-status");
        state.dataset.status = status;
        title.append(node("h3", roleNames[role] || role), state);
        d.replaceChildren(title);
        const assessment = delivery?.assessment;
        if (assessment) {
          const descriptions = {
            linked:"已关联 " + assessment.sources.length + " 份有数据的原始回执，仍需核对解释",
            coverage_only:"引用只反映查询缺口，不能据此确认市场事实",
            page_only:"只引用了分页记录，需核对原始回执",
            unlinked:"未关联原始回执，按角色意见阅读",
            facts_only:"仅有工具返回，尚无独立研判",
            unavailable:"未形成有效意见，请查看未完成原因",
            abstained:"研究经理主动弃权，未提交候选",
          };
          if (descriptions[assessment.state]) d.append(node("p", descriptions[assessment.state], "role-output-types"));
          if (assessment.repeated_with?.length) {
            const peers = assessment.repeated_with.map(r=>roleNames[r] || r).join("、");
            d.append(node("p", "有小节与"+peers+"正文相同，核对时请勿重复计入。", "role-output-types"));
          }
        }
        const sections = delivery?.sections || [];
        if (sections.length) {
          const totals = new Map();
          for (const s of sections) totals.set(s.kind, (totals.get(s.kind) || 0) + 1);
          const summary = [...totals].map(([kind, n]) => (sectionKinds[kind] || "已交小节") + " " + n + " 节");
          if (status === "已交稿" && delivery.pending?.length) summary.push("待查问题 " + delivery.pending.length + " 个");
          if(sections.length>1)title.title=summary.join(" · ");
        }
        const readingKey=d.dataset.key+":"+(previousSections.get(d.dataset.key)||0);
        if(readings.has(readingKey)){d.dataset.readingKey=readingKey;d.dataset.reading=readings.get(readingKey)}
        if (delivery) showRoleDelivery(d, delivery, queries, openQuery, run.question, previousSections.get(d.dataset.key));
        if (status === "未运行") d.append(node("p", "流程在上游角色停止，此角色尚未执行。"));
        if (report && !delivery?.sections?.length && (status === "主动弃权" || status === "已交稿" || !delivery?.facts?.length)) {
          d.append(roleReading(report));
        }
        const receiptRows = node("div", undefined, "role-receipts");
        const otherRows = node("div", undefined, "role-receipts");
        if (report) {
          const original = fold(d, delivery ? "查看归档交付文本" : "查看角色回答原文");
          original.dataset.key = d.dataset.key + ":raw";
          original.open = expanded.has(original.dataset.key);
          original.append(node("pre", report));
        }
        const sectionSources = new Set([...sections, ...(delivery?.handoffs || [])].flatMap(section => section.evidence_ids || [])
          .concat((delivery?.facts || []).map(f => f.id).filter(Boolean)).map(id => id.split(":")[0]));
        for (const [i, entry] of queries.entries()) {
          const audit = team.research_audit?.tools?.[entry.evidence_id];
          const listed = entry.role === role || audit?.roles?.includes(role) ||
            Boolean(entry.evidence_id && (sectionSources.has(entry.evidence_id) || report.includes(entry.evidence_id)));
          const args = entry.request.arguments || {};
          const context = [entry.result?.dataset_title || args.dataset,args.event_day || args.day || (entry.request.tool === "auction_segments" ? "全训练期" : ""),
            args.symbol || (entry.request.tool === "lookup_filing" ? args.query : "")].filter(Boolean).join(" · ");
          const row = node("div", undefined, "role-receipt");
          const link = node("button", (toolNames[entry.request.tool] || entry.request.tool) + (context ? " · " + context : "") + " ↗", "receipt-citation");
          link.title = JSON.stringify(entry.request.arguments || {}) + (entry.evidence_id ? " · " + entry.evidence_id : "");
          link.type = "button";
          link.addEventListener("click", () => openQuery(i));
          row.append(link, node("small", entry.role === role ? "本角色查询" : (roleNames[entry.role] || entry.role || "团队") + "查询"));
          showReceiptCoverage(row, entry);
          (listed ? receiptRows : otherRows).append(row);
        }
        if (receiptRows.childElementCount || delivery && otherRows.childElementCount) {
          const coverage = fold(d, "本角色查询及引用 · " + receiptRows.childElementCount + " 条");
          coverage.append(receiptRows);
          if (otherRows.childElementCount) {
            const others = fold(coverage, "同轮其他查询 · " + otherRows.childElementCount + " 条");
            others.append(otherRows);
          }
          d.append(coverage);
        }
        if (team.earlier_reports?.[role]) {
          const prior = fold(d, "查看复核前原文");
          prior.dataset.key = d.dataset.key + ":prior";
          prior.open = expanded.has(prior.dataset.key);
          prior.append(node("pre", team.earlier_reports[role]));
        }
        for (const check of (team.research_audit?.fact_reviews?.[role] || [])) {
          const review = fold(d, check.unresolved?.length ? "事实复核仍有冲突" : "已按工具记录修正");
          review.open = Boolean(check.unresolved?.length && !delivery?.sections?.length);
          for (const issue of new Set([...(check.issues || []), ...(check.unresolved || [])])) review.append(node("p", issue));
          if (check.draft) fold(review, "查看送审原稿", check.draft);
          if (typeof check.rejected_revision === "string") fold(review, "查看未通过的修订稿", check.rejected_revision);
        }
        for (const part of d.querySelectorAll(".role-notes,.delivery-facts,.role-reading")) {
          linkRoleReceipts(part, queries, openQuery);
        }
      }
      rolePicker.onchange = () => selectRole(rolePicker.value);
      const knownGroups = {...roleGroups, "其他":Object.fromEntries(roles.filter(r => !roleNames[r]).map(r => [r,r]))};
      for (const [group, names] of Object.entries(knownGroups)) {
        const members = Object.keys(names).filter(r => roles.includes(r));
        if (!members.length) continue;
        const options = node("optgroup"); options.label = group;
        rolePicker.append(options);
        menu.append(node("strong", group));
        for (const role of members) {
          const b = node("button", names[role]);
          const status = roleStatus(run, round, role);
          const state = node("small", status, "role-status");
          const spans = team.role_timing?.[role] || [];
          if(spans.length){
            const stopped=spans.every(s=>s.end);
            if(stopped||live){
              const total=spans.reduce((ms,s)=>ms+(s.end?Date.parse(s.end):Date.now())-Date.parse(s.start),0);
              state.textContent+=" · "+duration(total);
            }
          }
          state.dataset.status = status;
          b.append(state);
          options.append(new Option(names[role] + " · " + status, role));
          b.type = "button";
          b.dataset.role = role;
          b.onclick = () => selectRole(role);
          menu.append(b);
        }
      }
      const last = previousRoles.get(String(round.round));
      if (roles.length) selectRole(roles.includes(last) ? last : team.active_role || (reports.research_manager_v2 ? "research_manager_v2" : Object.keys(reports)[0]) || roles[0]);
      else d.append(node("p","等待首位角色交付意见。"));
    }
    body = panes.evidence;
    if (round.rd_search?.planner === "deepagents") {
      const search = round.rd_search;
      const actions = search.actions || [];
      body.append(node("h3", "第 " + round.round + " 轮 · 深度调查"));
      body.append(node("p", [["query","新查询"],["reuse","复用"],["delegate","定向补查"]]
        .map(([key,title])=>title+" "+actions.filter(a=>a.action===key).length).join("　")));
      const list = node("ul");
      for (const todo of search.todos || []) {
        const label = {completed:"已完成",in_progress:"进行中",pending:"待处理"}[todo.status] || todo.status;
        list.append(node("li", label+" · "+todo.content));
      }
      body.append(list);
      if (search.evidence_status === "uncited") body.append(node("p","未登记有效原始回执，仅作为待验证假设。"));
      if (search.report) body.append(node("p",search.report));
      for (const task of round.delegations || []) {
        const detail = fold(body,(roleNames[task.role] || task.role)+" · "+task.question);
        detail.append(node("p",task.report || task.error || "等待分析师交稿"));
      }
    }
    for (const [key, label] of [["trading_queries","Trading 查数"], ["rd_queries","RD 查数"]]) {
      if (!round[key]) continue;
      const d = fold(body, "第 " + round.round + " 轮 · " + label);
      if (key === "rd_queries" && round.rd_search?.stop) {
        const trail = round.rd_search.remaining;
        d.append(node("p", round.rd_search.stop + (trail ? "；待查：" + trail.reason : "")));
        if (round.rd_search.relied_on?.length) d.append(node("p", "引用证据 " + round.rd_search.relied_on.join("、")));
        if (round.rd_search.reason) d.append(node("p", round.rd_search.reason));
      }
      round[key].forEach((entry, i) => showQueryEvidence(d, entry, key + round.round + ":" + i, expanded));
      d.dataset.key = key + round.round;
      d.open = expanded.has(d.dataset.key);
    }
  }
  if (!panes.evidence.childElementCount) panes.evidence.append(node("p","本轮尚无归档的工具查询。"));
  if (!panes.team.childElementCount) panes.team.append(node("p","本轮尚无已保存的角色意见。"));
  body = panes.progress;
  const latest = run.research_rounds?.at(-1);
  const roundNo = Math.max(latest?.round || 1, events.at(-1)?.round || 1);
  const thisRound = latest?.round === roundNo ? latest : {};
  const statuses = teamRoles(run, thisRound).map(role => roleStatus(run, thisRound, role));
  const rolesDone = statuses.filter(s => ["已交稿","已交观察","部分完成","沿用原稿","主动弃权"].includes(s)).length;
  const missingRoles = statuses.filter(s => s === "未交稿").length;
  const partialRoles = statuses.filter(s => s === "部分完成").length;
  const factsOnly = statuses.filter(s => s === "仅有事实").length;
  const rejected = statuses.filter(s => s === "复核未通过").length;
  const notRun = statuses.filter(s => s === "未运行").length;
  const queries = (thisRound.trading_queries || []).length;
  const trace = events.filter(e => e.round === roundNo);
  const search = thisRound.rd_search;
  const calls = thisRound.rd_queries || [];
  const reads = calls.filter(e=>["read_evidence","market_page"].includes(e.request?.tool)).length;
  const problems = calls.filter(e=>["failed","invalid_parameters","permission_denied","unavailable"].includes(e.result?.status));
  const planned = planningRows(search?.events || []);
  const activeRole = thisRound.trading_team?.active_role;
  const reviewing = activeRole && thisRound.trading_team?.reports?.[activeRole];
  const stages=[];
  const paneOrder=["team","evidence","progress","coding","charts","review","memory"];
  function step(label, detail, started, done, start){
    stages.push({id:paneOrder[stages.length],label,detail,start,state:done?"done":started?"current":"pending"});
  }
  step("Trading 分析", (reviewing && !thisRound.proposal ? "复核 · "+(roleNames[activeRole]||activeRole)+" · " : "")+(statuses.length ? rolesDone+" / "+statuses.length+" 个角色有交付" : "本轮无 Trading 角色记录")+
    (partialRoles ? "（其中 "+partialRoles+" 个部分完成）" : "")+(factsOnly ? " · "+factsOnly+" 个仅有事实" : "")+
    (rejected ? " · "+rejected+" 个复核未通过" : "")+(notRun ? " · "+notRun+" 个未运行" : "")+
    (missingRoles ? " · "+missingRoles+" 个角色未交稿" : "")+" · "+queries+" 次查数",
    !!thisRound.trading_team || queries > 0, !!thisRound.proposal);
  const searchDone = !!search?.stop || trace.length>0;
  step("RD 补查", search || calls.length ? reads+" 次读证据 · "+(calls.length-reads)+" 次其他调用" : "核对已有证据与缺口",
    !!search || calls.length>0, searchDone);
  for (const [id,label] of Object.entries(stageNames)) {
    const entries = trace.filter(e=>e.stage===id);
    const done = entries.some(e=>e.kind==="timing");
    const timing=entries.find(e=>e.kind==="timing")?.value;
    const detail = timing ? duration(Date.parse(timing.end_time)-Date.parse(timing.start_time)) :
      ({direct_exp_gen:"RD 设计候选",coding:"生成并校验因子代码",running:"训练模型并验证账户",feedback:"与基线对照",record:"保存本轮结果"})[id];
    step(label,detail,entries.length>0,done,entries.find(e=>e.kind==="start")?.at);
  }
  const active=stages.findLast(s=>s.state==="current")?.id || stages.findLast(s=>s.state==="done")?.id || "team";
  el("stage-now").hidden=true;
  if(search || calls.length) {
    const card=node("section",null,"lookup-overview");
    const jump=node("button","定位 RD 查询明细 →");
    jump.type="button";
    jump.onclick=()=>{
      selectPane("evidence");
      const target=Array.from(panes.evidence.querySelectorAll("details")).find(d=>d.dataset.key==="rd_queries"+roundNo);
      if(target){target.open=true;target.scrollIntoView({block:"start"})}
    };
    card.append(node("strong","RD 补查 · "+(search?.stop || (searchDone?"已结束":live?"进行中":"已停止"))),jump);
    const counts=new Map();
    for(const e of calls){
      const key=e.request?.tool;
      const name=e.result?.dataset_title || toolNames[key] || (key==="get_sector_daily_tool"?"行业行情":key||"其他");
      counts.set(name,(counts.get(name)||0)+1);
    }
    card.append(node("p",[...counts].map(([k,n])=>k+" × "+n).join("　")||"规划下一批查询"));
    if(problems.length)card.append(node("p",problems.length+" 次调用未成功 · "+[...new Set(problems.map(e=>e.result.detail||e.result.gap||e.result.status))].join(" / "),"problem"));
    if(planned.length){
      const plan=fold(card,"规划请求 "+planned.length+" 次 · "+planned.filter(p=>p.last.status==="已回复").length+" 次已回复");
      plan.dataset.key="planning-"+roundNo;
      plan.open=expanded.has(plan.dataset.key);
      for(const {start,last} of planned){
        const waiting=last.status==="等待回复";
        const secs=Math.round((Date.parse(last.at)-Date.parse(start))/1000);
        plan.append(node("p",["第 "+last.batch+" 批 · 第 "+last.attempt+" 次",clockTime(start||last.at),
          waiting && (!live||searchDone)?"未记录回复":last.status,!waiting&&secs>=0?secs+" 秒":"",
          last.prompt_chars?"输入 "+last.prompt_chars+" 字符":"",last.reason].filter(Boolean).join("　")));
      }
    }
    panes.evidence.prepend(card);
  }
  if (run.periods) {
    const periods = node("div", undefined, "run-periods");
    for (const [key, name, purpose] of [["train","训练期","查证据、拟合模型"],["valid","验证期","检验候选表现"],["test","评估期","用后段行情评估冻结方案"]]) {
      if (!Array.isArray(run.periods[key])) continue;
      const cell = node("div");
      cell.append(node("small", name), node("strong", run.periods[key].join(" — ")), node("small", purpose));
      const coverage = run.period_coverage?.[key];
      if (coverage) cell.append(node("strong", coverage.sessions + " 个交易日 · " + coverage.high_opens + " 个高开日"));
      periods.append(cell);
    }
    panes.settings.prepend(periods);
  }
  const finished = events.filter(e => e.stage === "record" && e.kind === "timing").length;
  el("progress-count").textContent = "已归档 " + Math.max((run.inherited_rounds || 0)+finished, run.experiments?.length || 0) + " / " + (run.rounds || "—") + " 轮";
  if (!events.length && latest) body.append(node("p", "点「Trading 分析」查看各角色回答，点「RD 补查」核对查询参数和原始数据。"));
  for (const round of [...new Set(events.map(e => e.round))].sort((a,b) => b-a)) {
    const rows = events.filter(e => e.round === round), proposal = rows.find(e => e.kind === "proposal")?.value;
    const section = node("article", undefined, "research-round");
    const branch = {factor:"因子实验", model:"模型实验"}[proposal?.action] || "研究选题";
    section.append(node("h3", "第 " + round + " 轮 · " + branch));
    const note = roundNote(run, round);
    const review = rows.find(e => e.kind === "review")?.value;
    if (note && review) {
      const conclusion = node("section", undefined, "rd-verdict");
      conclusion.append(node("small", review.decision ? "评审决定 · 采纳" : "评审决定 · 未采纳"), node("h4", note.verdict), node("p", note.review));
      panes.review.append(conclusion);
    }
    const tasks = rows.find(e => e.kind === "tasks")?.value || [];
    addRoundFactors(section, tasks, run, round, expanded);
    function roundSource(label, text, target=section) {
      const d = fold(target, label, text);
      d.dataset.key = round + ":" + label;
      d.open = expanded.has(d.dataset.key);
      return d;
    }
    if (proposal?.text) showHypothesis(roundSource("这轮想验证什么"), note ? note.hypothesis + "\n\n" + note.rationale : proposal.text, tasks);
    const metrics = rows.find(e => e.kind === "metrics")?.value;
    if (metrics) showMeasures(roundSource("各项指标怎么看",null,panes.charts), metrics, run.protocol_type === "opening_gap");
    if (review && note) roundSource("评审建议下一轮怎么试", note.next,panes.review);
    else if (review) roundSource(review.decision ? "评审采纳 · 查看理由" : "评审未采纳 · 查看理由", review.reason,panes.review);
    body.append(section);
  }
  if(!panes.review.childElementCount)panes.review.append(node("p","尚未收到研究评审。完成训练与回测后，这里会显示采纳决定和理由。"));
  if(!panes.charts.childElementCount)panes.charts.append(node("p","尚无训练或回测数据。"));
  if(!trace.some(e=>e.kind==="tasks"||e.kind==="proposal"))panes.progress.prepend(node("p","RD 尚未生成本轮假设。"));
  const follow=panel.dataset.follow!=="false";
  selectPane(follow||!panes[panel.dataset.view]?active:panel.dataset.view,follow);
  body=panes.charts;
  if(anchor){
    const next=Array.from(root.querySelectorAll("details[open][data-key]")).find(d=>d.dataset.key===anchor.dataset.key);
    if(next)window.scrollBy(0,next.getBoundingClientRect().top-anchorTop);
  }
  if (records.length) body.append(node("h3", "Qlib 实验记录（北京时间）"));
  for (const r of records) {
    const p = r.params;
    const method = p["model.kwargs.method"] || p["model.class"], validation = p["model.kwargs.validation"], market = p["dataset.kwargs.handler.kwargs.instruments"];
    body.append(node("p", [clockTime(r.start) + " – " + (r.end ? clockTime(r.end) : "尚无结束记录"),
      Array.from(el("trainer").options).find(o => o.value === method)?.text || method,
      Array.from(el("validation").options).find(o => o.value === validation)?.text || validation,
      market === "all" ? (run.ticker || "全部标的") : market, p["model.kwargs.n_epochs"] && "训练上限 " + p["model.kwargs.n_epochs"] + " 轮"
    ].filter(Boolean).join(" · ")));
  }
  panel.dataset.signature=signature;
}
function render(run, live=false) {
  if(run.mode!=="fin_quant")el("result-title").closest("section").hidden=false;
  renderProgress(run, live && run.status === "running");
  const detail = el("detail"), links = el("downloads"), explore = run.mode === "explore";
  for (const panel of [detail, links, el("summary")]) panel.replaceChildren();
  el("result-title").textContent = run.mode === "fin_quant" ? "官方量化研究结果" : explore ? "研究结果" : "因子校验";
  const base = "/api/rd/runs/" + run.mode + "/" + run.id + "/files/";
  for (const [name, title] of [["report", "下载研究报告"], ["parity", "逐行对账 CSV"]]) {
    if (run.files.includes(name)) { const a = node("a", title); a.href = base + name; a.download = ""; links.append(a); }
  }
  metric("运行状态", run.status === "running" && !live ? "未连接" : states[run.status] || run.status, true);
  const archive = run.trading_evidence || run.research_context?.trading_evidence;
  if (archive && !explore) {
    const coverage = archive.reports.map(r => r.ticker + "（观察至 " + r.as_of.slice(0,10) + "）");
    detail.append(node("h3", "Trading 报告依据"), node("p", "资料截止 " + archive.cutoff + "。"
      + (coverage.length ? "已采用 " + coverage.join("、") + "。" : "截止时无可用报告。")
      + (archive.missing_etfs.length ? "缺报告的 ETF：" + archive.missing_etfs.join("、") + "。" : "")));
    for (const report of archive.reports) {
      recordLink(detail, report.ticker + " · 打开 Trading 原报告", "/api/etf/reports/" + report.ticker + "/" + report.id + "/preview");
    }
  }
  if (run.mode === "fin_quant") {
    metric("研究范围", run.ticker || run.market || "csi300");
    if (run.ticker) {
      el("result-title").textContent = run.ticker + " · 官方 RD 机动仓研究";
      const cfg = run.training_effective || run.training_requested || {};
      if (run.protocol_type === "opening_gap") {
        detail.append(node("p", "开盘后计算因子，预测约 09:35 成交至当日收盘的收益。高开且预测为负时，最多卖出组合资产的 2%，保留 10% 底仓。"));
      } else {
        detail.append(node("p", "预测从次日开盘起 " + (cfg.horizon ?? 1) + " 个交易日的收益。低于 " + (cfg.threshold_bp ?? 0) +
          " 基点时保留 " + (cfg.retain_pct ?? 50) + "% 机动仓。结果按整个组合扣费核算，后段指标会反馈给 RD。"));
      }
      if (run.periods) detail.append(node("p", "训练 " + run.periods.train.join(" 至 ") + "；验证 " + run.periods.valid.join(" 至 ") + "；评估 " + run.periods.test.join(" 至 ") + "。"));
    }
    metric("策略提案方式", modes[run.strategy_mode]);
    metric("已归档的 RD 轮次", String(run.experiments?.length || 0));
    if (run.stage && run.status !== "completed") detail.append(node("h3", "任务记录的阶段"), node("p", run.stage));
    if (run.question) detail.append(node("h3", "研究问题"), node("p", run.question));
    if (run.research_context?.observations?.benchmark) {
      const {train, observations: obs} = run.research_context;
      let text = train.join(" 至 ") + "，行情基准 " + obs.benchmark + "。";
      if (obs.valid_closes != null) text += "共 " + obs.valid_closes + " 个有效收盘价。";
      if (Number.isFinite(obs.close_to_close_return)) {
        text += obs.first_close_date + " 至 " + obs.last_close_date + " 的基准涨跌幅为 "
          + (100 * obs.close_to_close_return).toFixed(2) + "%。";
      }
      detail.append(node("h3", "Quantumn 提供的训练期行情"), node("p", text));
    }
    if (run.partner_proposal) detail.append(node("h3", "TradingAgents-CN 研究经理的提案"), reportParagraph(run.partner_proposal.idea));
    const context = node("details");
    context.append(node("summary", "研究问题、交易口径与原始提案"), ...Array.from(detail.children));
    if (run.error) detail.append(node("h3", "中断原因"), node("p", run.error));
    if (run.abstention_reason) detail.append(node("h3","弃权原因"), node("p",run.abstention_reason));
    const frozen = run.frozen_evaluation;
    if (frozen?.accounts) {
      const block = node("section", undefined, "research-round");
      block.append(node("h3", "冻结后评估 · 三账户对照"), node("p", frozen.period.join(" — ") +
        " · 第 " + frozen.round + " 轮候选 · " + (frozen.developer_accepted ? "开发评审通过" : "开发评审未采纳，仅作诊断")));
      const grid = node("dl", undefined, "rd-account-metrics");
      for (const [key, name] of [["baseline","原组合"],["all_high","逢高开减仓"],["model","模型筛选"]]) {
        const account = frozen.accounts[key];
        if (!account) continue;
        const cell = node("div");
        cell.append(node("dt",name+"扣费收益"),node("dd",account.net_pct.toFixed(3)+"%"),
          node("small","实际额外减仓 "+account.actual_overlay_days+" 日 · 费用含滑点 "+account.fees_and_slippage.toFixed(2)+" 元"));
        grid.append(cell);
      }
      block.append(grid, node("p",frozen.high_opens+" 个高开日 · 模型发出减仓信号 "+frozen.signal_days+
        " 日 · 相对逢高开减仓改变实际订单 "+frozen.changed_overlay_dates.length+" 日"),
        node("p","相对原组合 "+frozen.gain_vs_baseline_pp.toFixed(3)+" 个百分点；相对逢高开减仓 "+
          frozen.gain_vs_all_high_pp.toFixed(3)+" 个百分点。"));
      if (frozen.changed_overlay_dates.length) block.append(node("p",frozen.changed_overlay_dates.join("、")));
      if (Number.isFinite(frozen.eligible_days)) {
        block.append(node("p", "模型账户高开且有可卖额度 " + frozen.eligible_days + " 日，发出信号但无额外成交 " +
          frozen.blocked_signal_dates.length + " 日。"));
      }
      if (Number.isFinite(frozen.independently_verified_baseline_sessions)) {
        block.append(node("p", "基准对账共 " + frozen.sessions + " 日，原始账本 " + frozen.independently_verified_baseline_sessions +
          " 日，日频模拟器重建 " + (frozen.replayed_baseline_sessions ?? 0) + " 日，缺少对照 " +
          (frozen.missing_baseline_reference?.length ?? 0) + " 日。"));
      }
      detail.append(block);
    }
    if (!run.experiments?.length && !run.error) detail.append(node("p", "本次实验尚无已归档的回测结果。"));
    for (const [i, e] of (run.experiments || []).entries()) {
      const note = roundNote(run, i+1);
      detail.append(node("h3", "实验 " + (i+1) + " · " + (e.decision ? "采纳候选" : "未采纳候选")));
      if (e.account) accountSummary(detail, i+1, e.account, e.metrics, run.protocol_type === "opening_gap",
        run.review_period === "valid" || !!run.frozen_evaluation || Object.values(run.progress?.account_phases || {}).includes("valid"));
      if (e.reason) fold(detail, "评审意见", note ? note.review + "\n\n" + note.next : e.reason);
      if (e.hypothesis) {
        const tasks = run.progress?.events?.find(event => event.kind === "tasks" && event.round === i+1)?.value;
        showHypothesis(fold(detail, "实际检验的假设"), note ? note.hypothesis + "\n\n" + note.rationale : e.hypothesis, tasks);
      }
      if (e.metrics) showMeasures(fold(detail, "完整回测指标"), e.metrics, run.protocol_type === "opening_gap");
      else detail.append(node("p", "本轮未生成指标"));
      if (e.account && run.protocol_type !== "opening_gap") detail.append(node("strong", e.account.gain_pp > 0
        ? "历史组合扣费收益高于原账本，待前瞻检验" : "历史组合扣费收益未超过原账本"));
    }
    detail.append(context);
    return;
  }
  if (explore) {
    el("result-title").textContent = (run.ticker || "三只 ETF") + (run.strategy_mode === "reports" ? " · 报告驱动的前瞻提案" : " · 历史组合回测");
    metric("策略提案方式", modes[run.strategy_mode]);
    metric("已登记候选", String(run.candidates.length));
    if (run.strategy_mode === "reports") metric("公式登记日期", run.registered_at?.slice(0,10) || "尚无登记");
    else metric("开发期选择", run.decision.assessment ? (run.decision.selected || "弃权") : "待评审");
    if (run.strategy_mode === "reports" && run.registered_at) {
      detail.append(node("h3", "已登记，等待新行情"), node("p", "公式于 " + run.registered_at.slice(0,19).replace("T"," ") + " 登记。扣费收益需从登记后的交易开始检验。"));
    } else if (run.decision.assessment) {
      detail.append(node("h3", run.decision.selected ? "开发期选中 " + run.decision.selected : "RD 在开发期弃权"));
    }
    if (run.development.length) {
      detail.append(node("p", (run.ticker ? "候选只调整 " + run.ticker + " 的机动仓。" : "") + "表中收益按三只 ETF 和现金的整个组合计算。触发天数按信号统计，实际成交还受调仓门槛影响。"));
      resultTable(detail, run.development, "开发期", run.ticker);
      resultTable(detail, run.validation, "后段检验", run.ticker);
      if (run.validation.some(row => row.id !== "baseline" && row.triggers && Object.values(row.triggers).every(n => n === 0)))
        detail.append(node("p", "后段触发为 0 的候选沿用开发期末的现金和持仓，收益差可能来自原有持仓。"));
    }
    detail.append(node("h3", "研究问题"), node("p", run.question));
    if (archive) {
      detail.append(node("h3", "Trading 使用的报告"), node("p", "取用截止 " + archive.cutoff.slice(0,19).replace("T"," ") + "（北京时间）。"));
      for (const r of archive.reports) {
        const p = node("p", r.ticker + " · 行情观察至 " + r.as_of.slice(0,10) + " · 报告完成于 " + r.completed_at.slice(0,19).replace("T"," ") + "　");
        recordLink(p, "打开 Trading 原报告", "/api/etf/reports/" + r.ticker + "/" + r.id + "/preview");
        detail.append(p);
      }
      if (archive.missing_etfs.length) detail.append(node("p", "截止时缺归档报告的 ETF：" + archive.missing_etfs.join("、") + "。"));
    }
    if (run.abstention_reason) detail.append(node("h3", "本次弃权原因"), node("p", run.abstention_reason));
    for (const c of run.candidates) {
      const round = "/api/rd/runs/explore/" + run.id + "/rounds/" + c.id.slice(1) + "/";
      detail.append(node("h3", c.id + " · RD 登记的公式"), node("pre", c.expression), reportParagraph(c.hypothesis));
      if (c.trading_idea) {
        const trading = fold(detail, "Trading 研究经理的提案", c.trading_idea);
        if (run.ideas[c.id]) recordLink(trading, "查看 Trading 输入与原始回答", round + "trading");
      }
      const rd = fold(detail, "RD 的推理" + (c.idea_decision ? " · " + decisions[c.idea_decision] : ""), [c.idea_reason,c.rationale].filter(Boolean).join("\n\n"));
      if (c.has_rd_queries) recordLink(rd, "查看 RD 查数记录", round + "rd_queries");
      recordLink(rd, "查看 RD 登记记录", round + "plan");
      if (c.evidence_ids?.length) {
        const evidence = fold(detail, "证据引用与公式的关系", c.evidence_reason);
        for (const id of c.evidence_ids) {
          const item = archive?.items.find(row => row.id === id);
          if (item) evidence.append(node("p", item.ticker + " · " + item.kind + " · " + id), node("blockquote", item.text || item.title));
        }
      }
    }
    for (const [id, idea] of Object.entries(run.ideas || {}))
      if (!run.candidates.some(c => c.id === id)) detail.append(node("h3", id + " · TradingAgents-CN 已提出假设，候选尚未登记"), node("p", idea));
    if (run.decision.assessment) fold(detail, "RD 的开发期评审", run.decision.assessment);
    if (run.independent) fold(detail, "Trading 的回测后风险复核", run.independent.assessment);
    if (run.files.includes("chart")) {
      const chart = node("img"); chart.src = base + "chart"; chart.alt = "候选与基线的模拟净值及回撤曲线"; chart.loading = "lazy";
      detail.append(node("h3", "净值与回撤"), chart);
    }
  } else {
    const entries = Object.entries(run.rows);
    metric("行情样本", String(entries.filter(([k]) => k !== "fixture").reduce((a,[,v]) => a+v, 0)));
    metric("边界样本", String(run.rows.fixture || 0));
    metric("差异行", String(run.mismatches ?? "—"));
    if (run.expression) detail.append(node("h3", "本次公式"), node("pre", run.expression));
    if (entries.length) detail.append(node("p", entries.filter(([k]) => k !== "fixture").map(([k,v]) => k + " · " + v + " 行").join("　")));
  }
}
function showSync(run) {
  const last = [...(run.progress?.events||[]),...(run.progress?.factors||[])].sort((a,b)=>Date.parse(a.at)-Date.parse(b.at)).at(-1);
  el("progress-sync").textContent = "最近查询 " + clockTime(Date.now())
    + (last ? " · 最近阶段记录 " + clockTime(last.at) : "")
    + (run.status === "running" ? " · 自动更新中" : "");
}

function inline(parent, text) {
  const pattern = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|\*\*([^*]+)\*\*|\x60([^\x60]+)\x60/g;
  let offset = 0;
  for (const match of text.matchAll(pattern)) {
    parent.append(text.slice(offset, match.index));
    if (match[1]) {
      const link = node("a", match[1]);
      link.href = match[2];
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      parent.append(link);
    } else parent.append(node(match[3] ? "strong" : "code", match[3] || match[4]));
    offset = match.index + match[0].length;
  }
  parent.append(text.slice(offset));
}

function renderReport(text, recordUrl) {
  const fragment = document.createDocumentFragment();
  // The exported Markdown links to its JSON sibling. The dashboard serves it via an API.
  const markdown = recordUrl ? text.replaceAll("](完整记录.json)", "](" + new URL(recordUrl, location.origin).href + ")") : text;
  const lines = markdown.split(/\r?\n/);
  let i = 0;
  while (i < lines.length) {
    const line = lines[i++].trim();
    if (!line) continue;
    if (line.startsWith("\x60\x60\x60")) {
      const block = [];
      while (i < lines.length && !lines[i].trim().startsWith("\x60\x60\x60")) block.push(lines[i++]);
      i++;
      fragment.append(node("pre", block.join("\n")));
      continue;
    }
    if (line.startsWith("|") && i < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i])) {
      const wrap = node("div");
      wrap.className = "table-scroll";
      const table = node("table");
      const addRow = (row, tag) => {
        const tr = table.insertRow();
        for (const value of row.trim().replace(/^\||\|$/g, "").split("|")) {
          const cell = node(tag);
          inline(cell, value.trim());
          tr.append(cell);
        }
      };
      addRow(line, "th");
      i++;
      while (i < lines.length && lines[i].trim().startsWith("|")) addRow(lines[i++], "td");
      wrap.append(table);
      fragment.append(wrap);
      continue;
    }
    if (/^[-*] /.test(line)) {
      const list = node("ul");
      let entry = line;
      while (true) {
        const li = node("li");
        inline(li, entry.slice(2));
        list.append(li);
        if (i >= lines.length || !/^[-*] /.test(lines[i].trim())) break;
        entry = lines[i++].trim();
      }
      fragment.append(list);
      continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.*)/);
    const part = node(heading ? "h" + Math.min(6, heading[1].length + 2) : "p");
    inline(part, heading ? heading[2] : line);
    fragment.append(part);
  }
  return fragment;
}
