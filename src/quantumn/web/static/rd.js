"use strict";
const el = id => document.getElementById(id);
const key = "quantumn.rd.job";
const states = {completed:"已完成", running:"运行中", failed:"运行失败", pass:"校验通过", mismatch:"存在差异", incomplete:"未完成",
  unfinished:"尚无结论", no_valid_candidate:"候选均未通过计算", review_failed:"回测完成，独立复核失败"};
let busy = false;
let selection = 0;
let listVersion = 0;
const modes = {joint:"联合探索", independent:"RD 独立探索", registered:"登记计划复算"};
const decisions = {adopt:"采纳", adapt:"修改", independent:"另提策略"};

function node(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw Object.assign(new Error(typeof body.detail === "string" ? body.detail : "请求失败（" + response.status + "）"), {status: response.status});
  }
  return response.json();
}
function configure() {
  const explore = el("mode").value === "explore";
  const official = el("mode").value === "fin_quant";
  el("official-fields").hidden = !official;
  el("proposal-field").hidden = !official && !explore;
  el("rounds-field").hidden = !official && !explore;
  el("explore-fields").hidden = !explore;
  el("mode-help").textContent = explore ? (el("strategy-mode").value === "joint"
    ? "每轮先由 TradingAgents-CN 提出假设，再由 RD 选择采纳、修改或另提策略。"
    : "每轮由 RD 自己提出假设、设计公式，并根据开发期回测决定是否继续。")
    : official ? (el("strategy-mode").value === "joint"
      ? "TradingAgents-CN 研究经理读取 Quantumn 训练期行情摘要，先提一次假设。RD 据此选择研究方向，编写代码并用 Qlib 回测、评审。"
      : "RD 自主提出因子或模型假设，使用 Quantumn 的行情运行 Qlib 实验并评审。")
    : "回放已验证的五日成交额加权收盘位置公式，逐行核对截至 2026-11-20 的行情和边界样本，全程离线。";
  el("submit").disabled = busy;
}
function status(text, error=false) {
  el("job-status").textContent = text;
  el("job-status").classList.toggle("error", error);
}
function metric(label, value, first) {
  const card = node("div", undefined, "metric-card" + (first ? " emphasis" : ""));
  card.append(node("span", label, "metric-label"), node("strong", value));
  el("summary").append(card);
}
function resultTable(detail, rows, phase) {
  if (!rows.length) return;
  const wrap = node("div", undefined, "table-scroll");
  const table = node("table", undefined, "data-table");
  const head = table.createTHead().insertRow();
  for (const label of ["方案", "净收益", "较基线（百分点）", "最大回撤幅度", "费用（元）"]) head.append(node("th", label));
  const body = table.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    tr.insertCell().textContent = row.id === "baseline" ? "基线" : row.id;
    if (row.error) { const cell = tr.insertCell(); cell.colSpan = 4; cell.textContent = row.error; continue; }
    for (const value of [row.net_pct.toFixed(2) + "%", row.gain_pp.toFixed(2), row.max_drawdown_pct.toFixed(2) + "%", row.cost_cny.toFixed(2)]) tr.insertCell().textContent = value;
  }
  wrap.append(table);
  detail.append(node("h3", phase + " · " + rows[0].from_day + " 至 " + rows[0].to_day), wrap);
}
function render(run) {
  const detail = el("detail"), links = el("downloads"), explore = run.mode === "explore";
  for (const panel of [detail, links, el("summary")]) panel.replaceChildren();
  el("result-title").textContent = run.mode === "fin_quant" ? "官方量化研究结果" : explore ? "研究结果" : "因子校验";
  const base = "/api/rd/runs/" + run.mode + "/" + run.id + "/files/";
  for (const [name, title] of [["report", "下载研究报告"], ["parity", "逐行对账 CSV"]]) {
    if (run.files.includes(name)) { const a = node("a", title); a.href = base + name; a.download = ""; links.append(a); }
  }
  metric("运行状态", states[run.status] || run.status, true);
  if (run.mode === "fin_quant") {
    metric("研究入口", "fin_quant");
    metric("策略提案方式", modes[run.strategy_mode]);
    metric("已记录实验", String(run.experiments?.length || 0));
    if (run.stage && run.status !== "completed") detail.append(node("h3", "执行阶段"), node("p", run.stage));
    if (run.question) detail.append(node("h3", "研究问题"), node("p", run.question));
    if (run.research_context) {
      const {train, observations: obs} = run.research_context;
      let text = train.join(" 至 ") + "，" + obs.benchmark + " 有 " + obs.valid_closes + " 个有效收盘价。";
      if (Number.isFinite(obs.close_to_close_return)) {
        text += obs.first_close_date + " 至 " + obs.last_close_date + " 的基准涨跌幅为 "
          + (100 * obs.close_to_close_return).toFixed(2) + "%。";
      }
      detail.append(node("h3", "Quantumn 提供的训练期行情"), node("p", text));
    }
    if (run.partner_proposal) detail.append(node("h3", "TradingAgents-CN 研究经理的提案"), node("p", run.partner_proposal.idea));
    if (run.error) detail.append(node("h3", "中断原因"), node("p", run.error));
    for (const [i, e] of (run.experiments || []).entries()) {
      detail.append(node("h3", "RD 实际检验的假设 · 实验 " + (i+1)), node("p", e.hypothesis), node("pre", e.metrics || "本轮未生成指标"),
        node("strong", e.decision ? "官方反馈 · 采纳" : "官方反馈 · 未采纳"), node("p", e.reason));
    }
    return;
  }
  if (explore) {
    metric("策略提案方式", modes[run.strategy_mode]);
    metric("已登记候选", String(run.candidates.length));
    metric("开发期选择", run.decision.assessment ? (run.decision.selected || "弃权") : "待评审");
    detail.append(node("h3", "研究问题"), node("p", run.question));
    for (const c of run.candidates) {
      detail.append(node("h3", c.id + " · " + c.hypothesis));
      if (c.trading_idea) detail.append(node("strong", "TradingAgents-CN 的假设"), node("p", c.trading_idea),
        node("strong", "RD 的决定 · " + decisions[c.idea_decision]), node("p", c.idea_reason));
      if (c.rationale) detail.append(node("p", c.rationale));
      detail.append(node("pre", c.expression));
    }
    for (const [id, idea] of Object.entries(run.ideas || {}))
      if (!run.candidates.some(c => c.id === id)) detail.append(node("h3", id + " · TradingAgents-CN 已提出假设，候选尚未登记"), node("p", idea));
    resultTable(detail, run.development, "开发期");
    resultTable(detail, run.validation, "后段检验");
    if (run.decision.assessment) detail.append(node("h3", "RD-Agent 评审"), node("p", run.decision.assessment));
    if (run.independent) detail.append(node("h3", "TradingAgents-CN 风险复核"), node("p", run.independent.assessment));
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
async function openSelected() {
  const version = ++selection, path = el("history").value;
  if (!path) return;
  try {
    const run = await request("/api/rd/runs/" + path);
    if (version === selection) render(run);
  } catch (err) { if (version === selection) status(err.message, true); }
}
async function historyList(prefer) {
  const version = ++listVersion;
  const rows = await request("/api/rd/runs");
  if (version !== listVersion) return;
  const select = el("history"), chosen = prefer || select.value;
  select.replaceChildren();
  for (const r of rows) {
    const utc = r.id.slice(0,8).replace(/(\d{4})(\d\d)(\d\d)/, "$1-$2-$3") + "T" + r.id.slice(9,15).replace(/(..)(..)(..)/,"$1:$2:$3") + "Z";
    const stamp = new Date(utc).toLocaleString("zh-CN", {timeZone:"Asia/Shanghai", hour12:false});
    const title = r.mode === "fin_quant" ? "官方量化研究 · " + modes[r.strategy_mode] : r.mode === "explore" ? modes[r.strategy_mode] : r.parity_mode === "replay" ? "回放" : "因子生成";
    select.add(new Option(stamp + " · " + title + " · " + (states[r.status] || r.status), r.mode + "/" + r.id));
  }
  if (Array.from(select.options).some(o => o.value === chosen)) select.value = chosen;
  if (rows.length) await openSelected();
  else el("detail").textContent = "暂无实验记录。可以直接运行第一轮研究。";
}
async function watch(job) {
  busy = true; configure();
  let ended = false;
  while (!ended) {
    try {
      const task = await request("/api/jobs/" + job.id);
      if (task.status === "completed" || task.status === "failed") {
        await historyList(job.mode + "/" + job.run_id);
        status(task.error || "运行结束，结果已载入。", task.status === "failed");
        ended = true;
      } else if (task.status === "queued") status("正在排队…");
      else if (job.mode === "fin_quant") {
        const run = await request("/api/rd/runs/fin_quant/" + job.run_id).catch(() => null);
        status((run?.stage || "启动官方研究循环") + "…");
      }
      else if (job.mode === "replay") status("正在逐行核对行情与边界样本…");
      else {
        const run = await request("/api/rd/runs/explore/" + job.run_id).catch(() => null);
        let stage = run?.strategy_mode === "joint" ? "正在准备开发期数据和 TradingAgents-CN 策略假设…" : "正在准备策略实验…";
        if (run?.strategy_mode === "independent" || Object.keys(run?.ideas || {}).length) stage = "RD-Agent 正在提出候选公式…";
        if (run?.candidates.length) stage = "已登记 " + run.candidates.length + " 个候选，正在回测和评审…";
        if (run?.decision.assessment) stage = "开发期已有评审，正在继续实验…";
        if (run?.validation.length && run.trading_review) stage = "后段指标已生成，正在进行独立风险复核…";
        status(stage);
      }
    } catch (err) {
      if (err.status === 404) { status("任务状态已过期，可在实验记录中查看已保存结果。"); ended = true; }
      else status("连接暂时中断，正在重试…");
    }
    if (!ended) await new Promise(resolve => setTimeout(resolve, 1700));
  }
  sessionStorage.removeItem(key); busy = false; configure();
}
el("rd-form").onsubmit = async event => {
  event.preventDefault(); if (busy) return;
  busy = true; configure(); status("正在提交…");
  try {
    const job = await request("/api/rd/jobs", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({
      mode:el("mode").value, strategy_mode:el("strategy-mode").value,
      question:el(el("mode").value === "fin_quant" ? "official-question" : "question").value.trim(),
      rounds:Number(el("rounds").value), trading_review:el("trading").checked})});
    sessionStorage.setItem(key, JSON.stringify(job));
    await watch(job);
  } catch (err) { busy = false; configure(); status(err.message, true); }
};
el("mode").onchange = configure;
el("strategy-mode").onchange = configure;
el("history").onchange = openSelected;
el("refresh").onclick = () => historyList().catch(err => status(err.message,true));
configure();
historyList().catch(err => status(err.message,true));
const active = sessionStorage.getItem(key);
if (active) watch(JSON.parse(active));
