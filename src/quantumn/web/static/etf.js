"use strict";

const el = (id) => document.getElementById(id);
const names = {daily: "收盘日报", deep: "深度归因", evidence: "数据检查", review: "到期观点复盘",
  compare: "策略与观点对照", products: "更新 ETF 季报资料", sync: "同步三只 ETF 收盘数据"};
const help = {
  sync: "核对三只 ETF 收盘行情、指数、净值及 588170 开盘分时，按原策略补算缺失日期。补算单独标为历史重建。",
  daily: "生成收盘报告。观察起始日留空时，向前取 7 个自然日。",
  deep: "比较宏观、行业和持仓解释。起始日留空时向前取 28 个自然日。",
  evidence: "先查行情、净值、新闻和事件的覆盖情况。此任务无需模型。",
  review: "核验截至所选日期已到期的五日观点，更新对应报告。",
  compare: "查看三个模拟账户的计划与研究观点。历史重建按信号日回看，原始冻结记录可核验当时已取得的观点。",
  products: "从本地季报提取基金资产、期初期末份额和季度申赎，核对份额变动。"
};
const jobKey = "quantumn.etf.activeJob";
let ready = false;
let busy = false;
let historyVersion = 0;
let previewVersion = 0;

async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const error = new Error(typeof data.detail === "string" ? data.detail : "请求失败（" + response.status + "）");
    error.status = response.status;
    throw error;
  }
  return response;
}

function show(id, visible) {
  const section = el(id);
  section.hidden = !visible;
  section.querySelectorAll("input, select").forEach((input) => { input.disabled = !visible; });
}

function updateForm() {
  const mode = el("mode").value;
  const research = ["daily", "deep", "evidence"].includes(mode);
  show("ticker-field", research || mode === "review");
  show("day-field", research || mode === "review");
  show("start-field", research);
  show("plan-field", mode === "compare");
  show("rounds", mode === "deep");
  show("sources", research);
  const foreign = research && Boolean(el("sources").querySelector('input[value="finnhub"]:checked, input[value="alpha-vantage"]:checked'));
  show("overseas-field", foreign);
  el("overseas").required = foreign;
  show("review-field", mode === "review");
  el("mode-help").textContent = help[mode];
  el("start").max = el("day").value;
  el("submit").disabled = !ready || busy || (mode === "compare" && !el("plan").value);
}

function node(tag, text) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  return item;
}

// Build a small Markdown reader with text nodes. Reports contain external and model-generated text.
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
  el("preview").replaceChildren(fragment);
}

async function openPreview(path, links, recordUrl) {
  const version = ++previewVersion;
  el("preview").textContent = "正在打开…";
  el("downloads").replaceChildren();
  try {
    const text = await (await request(path)).text();
    if (version !== previewVersion) return;
    renderReport(text, recordUrl);
    for (const [label, url, filename] of links) {
      const link = node("a", label);
      link.href = url;
      link.download = filename || "";
      el("downloads").append(link);
    }
  } catch (error) {
    if (version === previewVersion) el("preview").textContent = error.message;
  }
}

function openRecord() {
  const id = el("history").value;
  if (!id) return;
  const base = "/api/etf/reports/" + el("history-ticker").value + "/" + id + "/";
  const recordUrl = base + "json";
  return openPreview(base + "preview", [["下载报告 .md", base + "markdown"], ["完整记录 .json", recordUrl]], recordUrl);
}

async function loadHistory(preferred) {
  const version = ++historyVersion;
  ++previewVersion;
  const history = el("history");
  const keep = preferred || history.value;
  history.replaceChildren();
  el("downloads").replaceChildren();
  el("preview").textContent = "正在读取历史记录…";
  try {
    const rows = await (await request("/api/etf/reports?ticker=" + el("history-ticker").value)).json();
    if (version !== historyVersion) return;
    for (const row of rows) {
      const title = row.as_of.slice(0, 10) + " · " + names[row.mode] + " · 生成于 " + row.created_at.slice(0, 19).replace("T", " ");
      history.add(new Option(title, row.id));
    }
    if (!rows.length) {
      history.add(new Option("暂无记录", ""));
      el("preview").textContent = "这只 ETF 尚无研究报告。运行数据检查或研究任务后可在这里查看。";
      return;
    }
    if (rows.some(row => row.id === keep)) history.value = keep;
    await openRecord();
  } catch (error) {
    if (version === historyVersion) el("preview").textContent = error.message;
  }
}

function status(message, failed = false) {
  el("job-status").textContent = message;
  el("job-status").classList.toggle("error", failed);
}

async function finish(result) {
  status(names[result.mode] + "已完成。" + (result.message === "已生成" ? "" : "\n" + result.message));
  if (result.mode === "sync") {
    await loadOptions();
  } else if (result.mode === "compare") {
    ++historyVersion;
    el("history").selectedIndex = -1;
    const url = "/api/etf/comparison/" + result.day;
    await openPreview(url, [["下载对照表 .md", url, "策略观点对照_" + result.day + ".md"]]);
  } else if (result.ids.length) {
    const selectResult = async (id) => {
      el("history-ticker").value = result.ticker;
      await loadHistory(id);
    };
    if (result.ids.length > 1) {
      for (const id of result.ids) {
        const button = node("button", "查看 " + id.slice(0, 8));
        button.onclick = () => selectResult(id);
        el("job-results").append(button);
      }
    }
    await selectResult(result.ids[0]);
  }
}

async function watch(id) {
  busy = true;
  updateForm();
  while (true) {
    try {
      const job = await (await request("/api/jobs/" + id)).json();
      updateJobControls(job);
      if (job.status === "cancelled") { status("任务已停止。"); break; }
      if (job.status === "completed") { await finish(job.result); break; }
      if (job.status === "failed") { status(job.error || "运行失败", true); break; }
      status(job.status === "stopping" ? "正在停止研究进程…" : job.status === "queued" ? "任务已排队，等待工作进程。" : "任务运行中，可以继续查看历史报告。");
    } catch (error) {
      if (error.status === 404) { status("任务状态已过期，请刷新历史报告查看已保存的结果。", true); break; }
      status("暂时无法获取进度，正在重连…");
    }
    await new Promise(resolve => setTimeout(resolve, 1800));
  }
  hideJobStop(); sessionStorage.removeItem(jobKey);
  busy = false;
  updateForm();
}

el("research").onsubmit = async (event) => {
  event.preventDefault();
  if (busy || !ready) return;
  const mode = el("mode").value;
  const body = {mode, ticker: el("ticker").value, day: mode === "compare" ? el("plan").value : el("day").value};
  if (mode === "products" || mode === "sync") body.day = el("day").max;
  if (!el("start").disabled && el("start").value) body.start = el("start").value;
  body.feeds = [...el("sources").querySelectorAll("input:enabled:checked")].map(input => input.value);
  if (mode === "review" && el("review-feed").value === "online") body.feeds = ["tencent", "funddata"];
  if (!el("overseas").disabled) body.overseas = el("overseas").value.trim().toUpperCase().split(/[\s,，]+/).filter(Boolean);
  if (mode === "deep") {
    body.debate_rounds = Number(el("debate").value);
    body.risk_rounds = Number(el("risk").value);
  }
  busy = true;
  updateForm();
  el("job-results").replaceChildren();
  status("正在提交…");
  try {
    const job = await (await request("/api/etf/jobs", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})).json();
    sessionStorage.setItem(jobKey, job.id);
    await watch(job.id);
  } catch (error) {
    busy = false;
    updateForm();
    status(error.message, true);
  }
};

el("mode").onchange = el("day").oninput = el("sources").onchange = updateForm;
el("history").onchange = openRecord;
el("refresh").onclick = () => loadHistory();
el("history-ticker").onchange = () => loadHistory();
el("ticker").onchange = () => { el("history-ticker").value = el("ticker").value; loadHistory(); };

async function loadOptions() {
  const options = await (await request("/api/etf/options")).json();
  function coverage(values) {
    const dates = options.tickers.map(code => values[code] || "待同步");
    if (new Set(dates).size === 1) return dates[0];
    return options.tickers.map((code, i) => code + " " + dates[i]).join(" / ");
  }
  el("data-status").textContent = [
    "收盘行情 " + (options.market_day || "待同步"), "指数 " + coverage(options.index_days),
    "净值 " + coverage(options.nav_days), "588170 分时 " + (options.minute_day || "待同步"),
    "原始冻结至 " + (options.frozen_day || "暂无"), "重建 " + options.reconstructed_dates.length + " 日",
    options.missing_dates.length ? "待补 " + options.missing_dates.length + " 日" : "",
    ...options.warnings
  ].filter(Boolean).join(" · ");
  el("plan").replaceChildren();
  if (!el("ticker").options.length) {
    for (const ticker of options.tickers) {
      el("ticker").add(new Option(ticker + " · 跟踪指数 " + options.indices[ticker], ticker));
      el("history-ticker").add(new Option(ticker, ticker));
    }
  }
  for (const day of options.plan_dates.slice().reverse()) {
    const source = options.reconstructed_dates?.includes(day) ? "历史重建" : "原始冻结";
    el("plan").add(new Option(day + " · " + source, day));
  }
  if (!options.plan_dates.length) el("plan").add(new Option("暂无模拟计划", ""));
  el("day").max = options.latest;
  el("day").value = options.default_day;
}

async function init() {
  updateForm();
  await loadOptions();
  ready = true;
  updateForm();
  loadHistory();
  const id = sessionStorage.getItem(jobKey);
  if (id) await watch(id);
}

init().catch(error => status(error.message, true));
