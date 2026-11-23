const $ = (selector) => document.querySelector(selector);
const state = {
  meta: null, history: [], comparison: null, variants: [],
  period: "all", chartMode: "equity", selectedRunId: null,
  tableKind: "scores", offset: 0, limit: 25, tableTotal: 0,
  hiddenLines: new Set(), chartModel: null, jobTimer: null,
};
const COLORS = ["#6ce3c7", "#f2c27a", "#a4b7ff", "#d99edc", "#72bce9", "#e9aa92", "#b6d789", "#d2b4ff"];
const FIELD_LABELS = {
  datetime: "日期", date: "日期", asof_date: "评分日", decision_date: "决策日",
  effective_date: "执行日", trade_date: "成交日", symbol: "代码", side: "方向",
  score: "评分", rank: "排名", target_weight: "目标权重", amount: "数量",
  requested_amount: "申请数量", filled_amount: "成交数量", simulated_price: "模拟价格",
  trade_value: "成交金额", market_value: "市值", weight: "持仓权重", cost: "费用比例",
  cost_amount: "费用金额", return: "日收益", net_return: "日净收益", bench: "基准日收益",
  net_equity_index: "净值指数", cash: "现金", turnover: "换手", total_cost: "累计费用",
  total_turnover: "累计换手", account: "账户总额", value: "持仓市值",
  severity: "级别", code: "异常类型", field: "字段", detail: "说明",
  open: "开盘价", high: "最高价", low: "最低价", close: "收盘价", volume: "成交量",
  valid_bar_count: "有效历史天数", volume_mean: "成交量均值", upper_shadow_ratio: "上影线比例",
  excess_volume: "异常放量程度", relative_volume: "相对成交量", daily_pressure: "当日压力", valid_candidate: "可参与选股",
  previous_close: "前日收盘价", daily_return: "当日涨跌幅", weighted_return: "量能加权涨跌幅",
  valid_price_volume_count: "有效价量历史日数", native_score: "原生评分",
};

async function api(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = payload?.detail;
    throw Object.assign(new Error(typeof detail === "string" ? detail : `请求失败（${response.status}）`), {status: response.status});
  }
  return payload;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}
function pct(value, digits = 2) { return `${(Number(value) * 100).toFixed(digits)}%`; }
function signedPct(value) { return `${value >= 0 ? "+" : ""}${pct(value)}`; }
function pp(value) { return `${value >= 0 ? "+" : ""}${(value * 100).toFixed(2)} pp`; }
function money(value) { return Number(value).toLocaleString("zh-CN", { maximumFractionDigits: 2, minimumFractionDigits: 2 }); }
function factorLabel(name) { return state.meta?.factors.find((item) => item.name === name)?.label || name; }
function setNotice(message) { const box = $("#notice"); box.textContent = message; box.hidden = !message; }
function humanDate(value) { return value ? String(value).slice(0, 10) : "—"; }

function renderVariants() {
  const list = $("#variants-list");
  list.innerHTML = "";
  state.variants.forEach((variant, index) => {
    const card = document.createElement("div");
    card.className = "variant-card";
    const options = state.meta.factors.map((factor) =>
      `<option value="${escapeHtml(factor.name)}" ${variant.factor === factor.name ? "selected" : ""}>${escapeHtml(factor.label)}</option>`
    ).join("");
    card.innerHTML = `<div class="variant-head"><strong><span class="variant-number">${index + 1}</span>方案 ${String(index + 1).padStart(2, "0")}</strong><button class="variant-remove" type="button" aria-label="删除方案 ${index + 1}" title="删除方案">×</button></div><div class="variant-inputs"><select aria-label="方案 ${index + 1} 因子">${options}</select><input type="number" min="2" max="252" step="1" value="${variant.window}" aria-label="方案 ${index + 1} 窗口交易日"></div><p class="variant-desc"></p>`;
    const select = card.querySelector("select");
    const windowInput = card.querySelector("input");
    const description = card.querySelector(".variant-desc");
    const showDescription = () => { description.textContent = state.meta.factors.find((item) => item.name === variant.factor)?.description || ""; };
    showDescription();
    select.addEventListener("change", () => {
      variant.factor = select.value;
      variant.window = state.meta.factors.find((item) => item.name === variant.factor).default_window;
      windowInput.value = variant.window;
      showDescription();
    });
    windowInput.addEventListener("input", () => { variant.window = Number(windowInput.value); });
    card.querySelector(".variant-remove").addEventListener("click", () => {
      state.variants.splice(index, 1);
      renderVariants();
    });
    list.append(card);
  });
  $("#variant-count").textContent = state.variants.length;
  $("#add-variant").disabled = state.variants.length >= 8;
}

function initializeForm(meta) {
  state.meta = meta;
  $("#data-version").textContent = `行情至 ${meta.data_max}`;
  for (const selector of ["#start-date", "#end-date", "#split-date"]) {
    $(selector).min = meta.data_min;
    $(selector).max = meta.data_max;
  }
  $("#start-date").value = meta.defaults.start;
  $("#end-date").value = meta.defaults.end;
  $("#split-date").value = meta.defaults.evaluation_start;
  state.variants = meta.defaults.variants.map((item) => ({ ...item }));
  renderVariants();
  const settings = meta.shared_settings;
  const chips = [
    `股票池 ${settings.universe.toUpperCase()}`, `基准 ${settings.benchmark}`,
    `前 ${settings.top_n} 只`, `股票仓位 ${(settings.invested_fraction * 100).toFixed(0)}%`,
    "月度调仓", "次日模拟开盘",
  ];
  $("#shared-settings").innerHTML = chips.map((item) => `<span class="setting-chip">${escapeHtml(item)}</span>`).join("");
}

async function submitExperiment(event) {
  event.preventDefault();
  setNotice("");
  const input = {
    start: $("#start-date").value, end: $("#end-date").value,
    evaluation_start: $("#split-date").value,
    variants: state.variants.map((item) => ({ factor: item.factor, window: Number(item.window) })),
  };
  if (input.variants.length < 2 || input.variants.length > 8) { setNotice("请选择 2–8 个比较方案。"); return; }
  if (!(input.start < input.evaluation_start && input.evaluation_start <= input.end)) {
    setNotice("日期需要满足：起始日 < 分界日 ≤ 结束日。"); return;
  }
  const names = input.variants.map((item) => `${item.factor}_${item.window}`);
  if (new Set(names).size !== names.length) { setNotice("有重复方案；请更改因子或窗口。"); return; }
  try {
    $("#run-button").disabled = true;
    const job = await api("/api/jobs", { method: "POST", body: JSON.stringify(input) });
    sessionStorage.setItem("quantumn.comparison.job", job.id);
    showJob(job);
    state.jobTimer && clearInterval(state.jobTimer);
    state.jobTimer = setInterval(() => pollJob(job.id), 1600);
    await pollJob(job.id);
  } catch (error) {
    $("#run-button").disabled = false;
    setNotice(error.message);
  }
}

function showJob(job) {
  updateJobControls(job);
  const panel = $("#job-panel");
  panel.hidden = false;
  $("#job-title").textContent = job.status === "cancelled" ? "实验已停止" : job.status === "stopping" ? "正在停止实验" : job.status === "queued" ? "实验排队中" : job.status === "failed" ? "实验失败" : "正在运行实验";
  $("#job-detail").textContent = job.status === "cancelled" ? "后续方案已取消。" : job.status === "stopping" ? "正在完成当前方案，随后停止。" : job.status === "queued" ? "等待本机研究任务…" :
    job.status === "failed" ? job.error :
    job.status === "completed" ? "运行完成，正在加载结果。" :
    `方案 ${job.current} / ${job.total}：${job.variant || "准备中"}`;
  $("#job-progress").style.width = `${job.status === "completed" ? 100 : Math.max(4, Math.min(95, ((job.current - 1) / job.total) * 100 + 12))}%`;
}

async function pollJob(id) {
  try {
    const job = await api(`/api/jobs/${encodeURIComponent(id)}`);
    showJob(job);
    if (["completed","failed","cancelled"].includes(job.status)) {
      sessionStorage.removeItem("quantumn.comparison.job");
      clearInterval(state.jobTimer);
      state.jobTimer = null;
      $("#run-button").disabled = false;
      if (job.status === "completed") {
        await loadHistory();
        await openComparison(job.comparison_id);
        setTimeout(() => { $("#job-panel").hidden = true; }, 3500);
      } else if (job.status === "failed") {
        setNotice(`实验失败：${job.error}`);
      }
    }
  } catch (error) {
    if (error.status !== 404 && state.jobTimer) {
      setNotice("暂时无法读取进度，正在重试。");
      return;
    }
    sessionStorage.removeItem("quantumn.comparison.job");
    clearInterval(state.jobTimer);
    state.jobTimer = null;
    hideJobStop();
    $("#run-button").disabled = false;
    setNotice(error.message);
  }
}

async function loadHistory() {
  state.history = await api("/api/comparisons");
  const list = $("#history-list");
  list.innerHTML = "";
  if (!state.history.length) { list.innerHTML = '<p class="muted">还没有历史比较，先运行一组吧。</p>'; return; }
  for (const item of state.history.slice(0, 12)) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `history-item ${state.comparison?.id === item.id ? "active" : ""}`;
    button.innerHTML = `<strong>${escapeHtml(item.variants.join(" · "))}</strong><small>${escapeHtml(item.start)} → ${escapeHtml(item.end)} · ${item.variants.length} 个方案</small>`;
    button.addEventListener("click", () => openComparison(item.id));
    list.append(button);
  }
}

async function openComparison(identifier) {
  try {
    setNotice("");
    const data = await api(`/api/comparisons/${encodeURIComponent(identifier)}`);
    state.comparison = data;
    const selectedConfig = data.runs[0]?.summary.config;
    if (selectedConfig) {
      $("#start-date").value = selectedConfig.start;
      $("#end-date").value = selectedConfig.end;
      $("#split-date").value = selectedConfig.evaluation_start;
      const known = new Set(state.meta.factors.map((factor) => factor.name));
      if (data.runs.every((run) => known.has(run.summary.config.factor_name))) {
        state.variants = data.runs.map((run) => ({
          factor: run.summary.config.factor_name,
          window: run.summary.config.lookback_days,
        }));
        renderVariants();
      }
    }
    state.selectedRunId = data.runs[0]?.id || null;
    state.period = "all";
    state.chartMode = "equity";
    state.offset = 0;
    state.hiddenLines.clear();
    $("#workspace").hidden = false;
    $("#empty-state").hidden = true;
    renderComparison();
    loadHistory().catch(() => {});
  } catch (error) { setNotice(error.message); }
}

function renderComparison() {
  const data = state.comparison;
  const first = data.runs[0]?.summary.config;
  $("#result-title").textContent = "因子比较 · " + (first?.start?.slice(0, 4) || "历史");
  $("#result-subtitle").textContent = `${first?.start} 至 ${first?.end}  ·  ${data.runs.length} 个方案  ·  ${first?.universe.toUpperCase()}  ·  数据版本 ${first?.data_release}`;
  const allRows = data.table.filter((row) => row.period === "all");
  const best = [...allRows].sort((a, b) => b.net_return - a.net_return)[0];
  const safest = [...allRows].sort((a, b) => b.max_drawdown - a.max_drawdown)[0];
  const metrics = [
    { label: "本次最高净收益", value: pct(best.net_return), note: best.variant, emphasis: true },
    { label: "同期基准收益", value: pct(best.benchmark_return), note: first?.benchmark },
    { label: "最小最大回撤", value: pct(safest.max_drawdown), note: safest.variant },
    { label: "比较方案 / 交易日", value: `${data.runs.length} / ${best.trading_days}`, note: `${humanDate(first?.start)} → ${humanDate(first?.end)}` },
  ];
  $("#key-metrics").innerHTML = metrics.map((item) => `<div class="metric-card ${item.emphasis ? "emphasis" : ""}"><span class="metric-label">${escapeHtml(item.label)}</span><strong>${escapeHtml(item.value)}</strong><small>${escapeHtml(item.note)}</small></div>`).join("");
  const lowestCost = [...allRows].sort((a, b) => a.cost_amount - b.cost_amount)[0];
  $("#insight-content").innerHTML = [
    `<div class="insight-block"><small>收益观察</small><strong>${escapeHtml(best.variant)} · ${pct(best.net_return)}</strong><p>相对基准 ${pp(best.excess_return)}。这是本次历史区间的模拟结果。</p></div>`,
    `<div class="insight-block"><small>交易代价</small><strong>${escapeHtml(lowestCost.variant)} · ¥${money(lowestCost.cost_amount)}</strong><p>在相同费用设置下，本方案累计模拟费用最低。</p></div>`,
    `<div class="insight-block insight-warning"><small>检验边界</small><strong>看过结果后，区间就不再陌生</strong><p>多次试因子会增加挑中偶然好结果的机会。先固定方案，再用未参与选择的年份核对。</p></div>`,
  ].join("");
  document.querySelectorAll(".period-button").forEach((button) => button.classList.toggle("active", button.dataset.period === state.period));
  document.querySelectorAll(".chart-mode").forEach((button) => button.classList.toggle("active", button.dataset.mode === state.chartMode));
  renderMetricTable();
  renderChart();
  const select = $("#run-select");
  select.innerHTML = data.runs.map((item) => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.summary.config.name)}</option>`).join("");
  select.value = state.selectedRunId;
  renderRunMiniStats();
  loadPreview();
}

function renderMetricTable() {
  const rows = state.comparison.table.filter((row) => row.period === state.period);
  const best = Math.max(...rows.map((row) => row.net_return));
  $("#comparison-body").innerHTML = rows.map((row, index) => `<tr><td><span class="variant-color" style="background:${COLORS[index % COLORS.length]}"></span>${escapeHtml(row.variant)}${row.net_return === best ? ' <span style="color:#83dac4;font-size:9px">TOP</span>' : ""}</td><td class="${row.net_return >= 0 ? "cell-positive" : "cell-negative"}">${signedPct(row.net_return)}</td><td class="${row.excess_return >= 0 ? "cell-positive" : "cell-negative"}">${pp(row.excess_return)}</td><td class="cell-negative">${pct(row.max_drawdown)}</td><td>${Number(row.turnover).toFixed(2)}</td><td>¥${money(row.cost_amount)}</td><td>${row.data_warnings}</td></tr>`).join("");
}

function chartLines() {
  const runs = state.comparison?.runs || [];
  const dates = runs[0]?.series.map((point) => point.date) || [];
  const lines = runs.map((run, index) => ({
    key: run.id, label: run.summary.config.name, color: COLORS[index % COLORS.length],
    values: run.series.map((point) => state.chartMode === "equity" ? point.equity : point.drawdown),
  }));
  if (state.chartMode === "equity" && runs.length) {
    lines.push({ key: "benchmark", label: `基准 ${runs[0].summary.config.benchmark}`,
      color: "#76909c", dashed: true, values: runs[0].series.map((point) => point.benchmark) });
  }
  return { dates, lines };
}

function renderChart() {
  const svg = $("#performance-chart");
  const { dates, lines } = chartLines();
  state.chartModel = { dates, lines };
  const legend = $("#chart-legend");
  legend.innerHTML = "";
  for (const line of lines) {
    const button = document.createElement("button");
    button.className = "legend-item";
    button.type = "button";
    button.style.cssText = "border:0;background:none;padding:0;cursor:pointer;opacity:" + (state.hiddenLines.has(line.key) ? ".43" : "1");
    button.innerHTML = `<span class="legend-swatch" style="background:${line.color}"></span>${escapeHtml(line.label)}`;
    button.addEventListener("click", () => { state.hiddenLines.has(line.key) ? state.hiddenLines.delete(line.key) : state.hiddenLines.add(line.key); renderChart(); });
    legend.append(button);
  }
  if (!dates.length) { svg.innerHTML = ""; return; }
  const visible = lines.filter((line) => !state.hiddenLines.has(line.key));
  const allValues = visible.flatMap((line) => line.values).filter(Number.isFinite);
  allValues.push(state.chartMode === "equity" ? 1 : 0);
  let min = Math.min(...allValues), max = Math.max(...allValues);
  if (min === max) { min -= .01; max += .01; }
  const pad = (max - min) * .09; min -= pad; max += pad;
  const left = 62, right = 18, top = 18, bottom = 48, width = 960 - left - right, height = 330 - top - bottom;
  const x = (index) => left + (index / Math.max(1, dates.length - 1)) * width;
  const y = (value) => top + ((max - value) / (max - min)) * height;
  const axisLabel = (value) => state.chartMode === "equity" ? `${((value - 1) * 100).toFixed(0)}%` : `${(value * 100).toFixed(0)}%`;
  let markup = "";
  for (let tick = 0; tick <= 4; tick++) {
    const value = min + (max - min) * tick / 4;
    const yy = y(value);
    markup += `<line x1="${left}" y1="${yy}" x2="${left + width}" y2="${yy}" stroke="#28404b" stroke-width="1" stroke-dasharray="3 5"/><text x="${left - 10}" y="${yy + 4}" text-anchor="end" fill="#728d99" font-size="11">${axisLabel(value)}</text>`;
  }
  for (let tick = 0; tick <= 4; tick++) {
    const index = Math.round((dates.length - 1) * tick / 4);
    markup += `<text x="${x(index)}" y="${330 - 12}" text-anchor="middle" fill="#728d99" font-size="11">${escapeHtml(dates[index].slice(5))}</text>`;
  }
  if (state.chartMode === "equity" && min < 1 && max > 1) {
    markup += `<line x1="${left}" y1="${y(1)}" x2="${left + width}" y2="${y(1)}" stroke="#537066" stroke-width="1"/>`;
  }
  for (const line of visible) {
    const path = line.values.map((value, index) => `${index ? "L" : "M"}${x(index).toFixed(2)} ${y(value).toFixed(2)}`).join(" ");
    markup += `<path d="${path}" fill="none" stroke="${line.color}" stroke-width="${line.dashed ? 2 : 2.6}" stroke-linecap="round" stroke-linejoin="round" ${line.dashed ? 'stroke-dasharray="6 6"' : ""}/>`;
  }
  markup += `<line id="hover-line" x1="0" y1="${top}" x2="0" y2="${top + height}" stroke="#8caaa6" stroke-dasharray="4 4" visibility="hidden"/><rect id="chart-hit" x="${left}" y="${top}" width="${width}" height="${height}" fill="transparent"/>`;
  svg.innerHTML = markup;
  const hit = svg.querySelector("#chart-hit");
  hit.addEventListener("mousemove", (event) => {
    const rect = svg.getBoundingClientRect();
    const svgX = (event.clientX - rect.left) * 960 / rect.width;
    const index = Math.max(0, Math.min(dates.length - 1, Math.round((svgX - left) / width * (dates.length - 1))));
    const line = svg.querySelector("#hover-line");
    line.setAttribute("x1", x(index)); line.setAttribute("x2", x(index)); line.setAttribute("visibility", "visible");
    const tooltip = $("#chart-tooltip");
    tooltip.innerHTML = `<strong>${escapeHtml(dates[index])}</strong>` + visible.map((item) => `<div><span style="color:${item.color}">●</span> ${escapeHtml(item.label)}: ${state.chartMode === "equity" ? pct(item.values[index] - 1) : pct(item.values[index])}</div>`).join("");
    tooltip.hidden = false;
    tooltip.style.left = `${Math.min(rect.width - 205, Math.max(12, event.clientX - rect.left + 12))}px`;
    tooltip.style.top = `${Math.max(8, event.clientY - rect.top - 30)}px`;
  });
  hit.addEventListener("mouseleave", () => { $("#chart-tooltip").hidden = true; svg.querySelector("#hover-line")?.setAttribute("visibility", "hidden"); });
}

function selectedRun() { return state.comparison?.runs.find((run) => run.id === state.selectedRunId); }
function renderRunMiniStats() {
  const run = selectedRun(); if (!run) return;
  const summary = run.summary;
  const diagnosticsTab = $("#factor-values-tab");
  diagnosticsTab.hidden = !run.tables?.includes("factor_values");
  if (diagnosticsTab.hidden && state.tableKind === "factor_values") {
    state.tableKind = "scores";
    state.offset = 0;
    document.querySelectorAll("#table-tabs button").forEach((button) => {
      button.classList.toggle("active", button.dataset.kind === state.tableKind);
    });
  }
  $("#run-mini-stats").innerHTML = [
    `目标调仓 <strong>${summary.decision_count}</strong> 次`,
    `模拟成交 <strong>${summary.filled_trade_count}</strong> 笔`,
    `数据警告 <strong>${summary.data_health.warning_count}</strong> 条`,
    `最后交易日 <strong>${escapeHtml(summary.metadata.last_trade_date)}</strong>`,
  ].map((item) => `<span>${item}</span>`).join("");
}

function formatCell(key, value) {
  if (value === null || value === undefined || value === "") return "—";
  if (key === "side") return value === "buy" ? "买入" : value === "sell" ? "卖出" : escapeHtml(value);
  if (key === "valid_candidate") return value ? "是" : "否";
  if (typeof value === "number") {
    if (["return", "net_return", "bench", "cost", "weight", "target_weight"].includes(key)) return pct(value, 3);
    if (key === "score") return Number(value).toFixed(5);
    if (["upper_shadow_ratio", "excess_volume", "relative_volume", "daily_pressure", "daily_return", "weighted_return", "native_score"].includes(key)) return Number(value).toFixed(6);
    if (Number.isInteger(value)) return value.toLocaleString("zh-CN");
    return Number(value).toLocaleString("zh-CN", { maximumFractionDigits: 3 });
  }
  return escapeHtml(value);
}

async function loadPreview() {
  const run = selectedRun(); if (!run) return;
  const kind = state.tableKind;
  const day = $("#preview-date").value;
  const query = new URLSearchParams({ limit: state.limit, offset: state.offset });
  if (day) query.set("day", day);
  $("#download-table").href = `/api/runs/${encodeURIComponent(run.id)}/download/${encodeURIComponent(kind)}`;
  try {
    const data = await api(`/api/runs/${encodeURIComponent(run.id)}/tables/${encodeURIComponent(kind)}?${query}`);
    state.tableTotal = data.total;
    $("#preview-head").innerHTML = `<tr>${data.columns.map((column) => `<th title="${escapeHtml(column)}">${escapeHtml(FIELD_LABELS[column] || column)}</th>`).join("")}</tr>`;
    $("#preview-body").innerHTML = data.rows.length ? data.rows.map((row) => `<tr>${data.columns.map((column) => `<td title="${escapeHtml(row[column] ?? "")}">${formatCell(column, row[column])}</td>`).join("")}</tr>`).join("") : `<tr><td colspan="${data.columns.length}" style="text-align:center;padding:35px;color:#8ea6b2">这个条件下没有记录</td></tr>`;
    $("#preview-count").textContent = `共 ${data.total.toLocaleString("zh-CN")} 条 · 当前 ${data.total ? data.offset + 1 : 0}–${Math.min(data.offset + data.limit, data.total)}`;
    $("#prev-page").disabled = state.offset === 0;
    $("#next-page").disabled = state.offset + state.limit >= data.total;
  } catch (error) { setNotice(error.message); }
}

function attachEvents() {
  const diagnosticsTab = document.createElement("button");
  diagnosticsTab.id = "factor-values-tab";
  diagnosticsTab.type = "button";
  diagnosticsTab.dataset.kind = "factor_values";
  diagnosticsTab.textContent = "计算过程";
  diagnosticsTab.hidden = true;
  $("#table-tabs").insertBefore(diagnosticsTab, $("#table-tabs").children[1]);
  $("#experiment-form").addEventListener("submit", submitExperiment);
  $("#add-variant").addEventListener("click", () => {
    if (state.variants.length >= 8) return;
    const candidates = state.meta.factors.flatMap((factor) => [...new Set([factor.default_window, 10, 20, 30, 60, 120])].map((window) => ({ factor: factor.name, window })));
    const used = new Set(state.variants.map((item) => `${item.factor}_${item.window}`));
    state.variants.push(candidates.find((item) => !used.has(`${item.factor}_${item.window}`)) || { factor: state.meta.factors[0].name, window: 10 });
    renderVariants();
  });
  $("#refresh-history").addEventListener("click", () => loadHistory().catch((error) => setNotice(error.message)));
  $("#refresh-result").addEventListener("click", () => state.comparison && openComparison(state.comparison.id));
  document.querySelectorAll(".period-button").forEach((button) => button.addEventListener("click", () => {
    state.period = button.dataset.period;
    document.querySelectorAll(".period-button").forEach((item) => item.classList.toggle("active", item === button));
    renderMetricTable();
  }));
  document.querySelectorAll(".chart-mode").forEach((button) => button.addEventListener("click", () => {
    state.chartMode = button.dataset.mode;
    document.querySelectorAll(".chart-mode").forEach((item) => item.classList.toggle("active", item === button));
    state.hiddenLines.clear(); renderChart();
  }));
  $("#run-select").addEventListener("change", (event) => {
    state.selectedRunId = event.target.value; state.offset = 0;
    renderRunMiniStats(); loadPreview();
  });
  document.querySelectorAll("#table-tabs button").forEach((button) => button.addEventListener("click", () => {
    state.tableKind = button.dataset.kind; state.offset = 0;
    document.querySelectorAll("#table-tabs button").forEach((item) => item.classList.toggle("active", item === button));
    loadPreview();
  }));
  $("#preview-date").addEventListener("change", () => { state.offset = 0; loadPreview(); });
  $("#clear-preview-date").addEventListener("click", () => { $("#preview-date").value = ""; state.offset = 0; loadPreview(); });
  $("#prev-page").addEventListener("click", () => { state.offset = Math.max(0, state.offset - state.limit); loadPreview(); });
  $("#next-page").addEventListener("click", () => { if (state.offset + state.limit < state.tableTotal) { state.offset += state.limit; loadPreview(); } });
}

async function initialize() {
  try {
    const meta = await api("/api/meta");
    initializeForm(meta);
    attachEvents();
    const activeJob = sessionStorage.getItem("quantumn.comparison.job");
    if (activeJob) {
      $("#run-button").disabled = true;
      state.jobTimer = setInterval(() => pollJob(activeJob), 1600);
      await pollJob(activeJob);
    }
    await loadHistory();
    if (state.history.length) await openComparison(state.history[0].id);
  } catch (error) { setNotice(`页面初始化失败：${error.message}`); }
}

initialize();
