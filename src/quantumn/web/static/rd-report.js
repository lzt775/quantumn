"use strict";

function typeset(tex, display, original) {
  const box = node("span", undefined, display ? "factor-equation" : "math-inline");
  const multiline = display && tex.includes("\\\\") && !tex.includes("\\begin{");
  try {
    katex.render(multiline ? "\\begin{gathered}" + tex + "\\end{gathered}" : tex, box,
      {output: "mathml", displayMode: display, trust: false, strict: "ignore"});
  } catch {
    box.textContent = original;
  }
  return box;
}

// A task can contain a primary equation, auxiliary definitions and parameter notes.
// Each expression has its own delimiters. Escaped dollars denote fields inside TeX.
function formulaParts(source) {
  const parts = [];
  const math = /\$\$((?:\\.|(?!\$\$)[^\\])+?)\$\$|\\\[([\s\S]*?)\\\]|\\\(([\s\S]*?)\\\)|\$(?![\s$])((?:\\.|[^$\\\n])+?)(?<!\s)\$(?![\w$])/g;
  function note(raw) {
    const clean = raw.replace(/^[\s,，;；]+|[\s,，;；]+$/g,"");
    if(!clean)return;
    for(const t of clean.split(/[,，;；]\s*(?=(?:[A-Za-z_]\w*|窗口)\s*=|其中|[\u4e00-\u9fff])/)){
      const pair=t.trim().match(/^([\w]+|窗口)\s*=\s*([-+.\d]+|True|False)$/i);
      if(pair)parts.push({type:"param",key:pair[1],value:pair[2]});
      else if(t.trim())parts.push({type:"note",value:t.trim()});
    }
  }
  let cursor=0;
  for(const m of source.matchAll(math)){
    note(source.slice(cursor,m.index));
    parts.push({type:"math",value:(m[1]||m[2]||m[3]||m[4]).trim()});
    cursor=m.index+m[0].length;
  }
  if(!cursor)return [{type:"math",value:source.trim()}];
  note(source.slice(cursor));
  return parts;
}

function factorFormula(source) {
  const group=node("div",undefined,"formula-stack");
  const params=node("div",undefined,"formula-params");
  const labels={window:"窗口",window_short:"短窗口",window_long:"长窗口",min_periods:"最少样本"};
  for(const part of formulaParts(source)){
    if(part.type==="math"){
      const tex=part.value.replace(/\\?\$([a-zA-Z][a-zA-Z0-9_]*)/g,(_,name)=>"\\mathrm{"+name.replaceAll("_","\\_")+"}");
      group.append(typeset(tex,true,part.value));
    }else if(part.type==="param"){
      const chip=node("span",labels[part.key]||part.key);
      chip.append(node("b",part.value));
      params.append(chip);
    }else{
      const note=reportParagraph(part.value);
      note.className="formula-note";
      group.append(note);
    }
  }
  if(params.children.length)group.append(params);
  return group;
}

// Expressions in older reports mix Qlib fields ($high) and prose with real TeX.
// Recognize simple price equations separately so a field prefix never opens a
// math span that consumes the prose up to the next field.
const priceAtom = String.raw`(?:\$(?:[a-zA-Z_]\w*)|[A-Za-z][A-Za-z_0-9]*|当日开盘价?|昨收价?|[-+]?\d+(?:\.\d+)?)(?:\((?:T(?:-\d+)?|\d+)\))?`;
const priceEquation = new RegExp("(?=[A-Za-z$])" + priceAtom + "\\s*(?:<=|>=|=|<|>)\\s*" + priceAtom +
  "(?:[ \\t]*[*/+-][ \\t]*" + priceAtom + ")*", "y");

function priceNotation(expression) {
  const identifiers = expression.replace(/\$?([A-Za-z][A-Za-z_0-9]*)|当日开盘价?|昨收价?/g, (word, id) =>
    id ? "\\mathrm{" + id.replaceAll("_", "\\_") + "}" : "\\text{" + word + "}");
  // Render quotients only when both operands are atomic, including a date index.
  const operand = "(?:\\\\(?:mathrm|text)\\{[^{}]+\\}|\\d+(?:\\.\\d+)?)(?:\\(\\\\mathrm\\{T\\}(?:-\\d+)?\\))?";
  return identifiers.replace(new RegExp("(" + operand + ")\\s*/\\s*(" + operand + ")", "g"), "\\frac{$1}{$2}")
    .replaceAll("<=", "\\le ").replaceAll(">=", "\\ge ").replaceAll("*", "\\cdot ");
}

function reportText(source) {
  const result = document.createDocumentFragment();
  const start = /\\\(|\\\[|\$|[A-Za-z][A-Za-z_0-9]*/g;
  const dollarMath = /\$(?![\s$])((?:\\.|[^$\n\\])+?)(?<!\s)\$(?![A-Za-z_$])/y;
  let cursor = 0, match;
  while ((match = start.exec(source))) {
    const at = match.index;
    const delimiter = source.startsWith("$$", at) ? "$$" : match[0];
    let end, tex, display = false;
    if (["$$", "\\[", "\\("].includes(delimiter)) {
      const close = {"$$":"$$", "\\[":"\\]", "\\(":"\\)"}[delimiter];
      const until = source.indexOf(close, at + 2);
      if (until < 0) continue;
      end = until + 2;
      tex = source.slice(at + 2, until);
      display = delimiter !== "\\(";
    } else {
      dollarMath.lastIndex = priceEquation.lastIndex = at;
      const inline = delimiter === "$" && dollarMath.exec(source);
      const equation = !inline && priceEquation.exec(source);
      const field = !inline && !equation && delimiter === "$" && /^\$[A-Za-z_]\w*/.exec(source.slice(at));
      if (!inline && !equation && !field) continue;
      end = at + (inline || equation || field)[0].length;
      tex = inline ? inline[1] : priceNotation((equation || field)[0]);
    }
    result.append(source.slice(cursor, at), typeset(tex, display, source.slice(at, end)));
    cursor = start.lastIndex = end;
  }
  result.append(source.slice(cursor));
  return result;
}

function reportParagraph(text = "") {
  const p = node("p");
  p.append(reportText(text));
  return p;
}

function showHypothesis(parent, source, tasks = []) {
  const fields = {description:"定义", formulation:"计算公式", variables:"变量",
    hyperparameters:"参数", "机制":"待验证机制"};
  for (const paragraph of source.split(/\n\s*\n/)) {
    const header = paragraph.match(/^【([^】]+)】\s*/);
    if (header) parent.append(node("h4", header[1]));
    const body = paragraph.slice(header?.[0].length || 0);
    const parts = body.split(/\b(Name|Description|Formulation|Variables|Hyperparameters)\s*[:：]\s*|(机制)\s*[:：]\s*/ig);
    if (parts[0].trim()) parent.append(reportParagraph(parts[0].trim()));
    const nameIndex = parts.findIndex(part => part?.toLowerCase() === "name");
    const taskName = nameIndex >= 0 && parts[nameIndex+2]?.trim().replace(/[;；]$/, "");
    const task = tasks.find(item => item.name === taskName);
    for (let i = 1; i < parts.length; i += 3) {
      const key = (parts[i] || parts[i+1]).toLowerCase();
      const value = parts[i+2].trim().replace(/[;；]$/, "");
      if (key === "name" && header?.[1].includes(value)) continue;
      const field = node("div", undefined, "hypothesis-field");
      const content = node("div");
      if (key === "formulation" && task?.formula) {
        content.append(factorFormula(task.formula));
        content.title = value;
      } else {
        content.append(reportText(value));
      }
      field.append(node("strong", fields[key] || "名称"), content);
      parent.append(field);
    }
  }
}

// 人工译注按已归档的轮次保存，独立于研究输入和模型输出。
const archivedRoundNotes = {
  "20261125T125452Z_24f2724f": {
    1: {
      hypothesis: "高开后，价格会继续上涨，还是回落？这轮从五个角度找线索：今天高开多少、相对近期波动有多大、过去一周的走势、昨天收在哪里，以及昨天是否放量。只使用开盘竞价时已知的数据，预测约 9:35 至收盘的涨跌。",
      rationale: "单只基金的历史样本较短，第一轮先试参数少、容易解释的因子。前两项直接衡量高开的幅度，后三项描述高开时的市场背景。模型先用较早的数据训练，再用后续日期检验。",
      verdict: "加了五个因子，减仓时点没有改变",
      review: "在 44 个评估交易日里，模型和“逢高开就尝试减仓”的规则都实际减仓了 4 天，逐日订单和净值相同。相比加入因子前的模型，评分与后续收益的相关性还下降了约 61%。这组因子没有提供额外的择时帮助。",
      next: "评审建议下一轮只比较高开的日子，集中检验一两个更具体的问题。例如，高开幅度是否远高于这只基金过去 60 天的常态？同时放量时，表现是否不同？若仍无改善，再观察竞价开盘相对近期成交均价的位置，或分高波动、低波动时期检验。"
    }
  }
};

function roundNote(run, round) {
  return archivedRoundNotes[run.id]?.[round] ||
    (round <= run.inherited_rounds && archivedRoundNotes[run.resume_from]?.[round]);
}

// 百分比字段在账本中已乘以 100；Qlib 的 return/drawdown 字段以小数保存。
const reportMeasures = {
  IC: ["预测分数与收益的相关性", "", 4, "越接近 1，分数高时后续收益越倾向于更高；接近 0 表示线性关系较弱。"],
  ICIR: ["预测相关性的稳定程度", "", 3],
  "Rank IC": ["预测排名与收益排名的相关性", "", 4],
  "Rank ICIR": ["排名相关性的稳定程度", "", 3],
  portfolio_net_pct: ["模型组合扣费收益", "%", 3, "按整个组合计算，负数表示这段时间亏损。"],
  baseline_net_pct: ["原组合扣费收益", "%", 3, "沿用原来的仓位规则时，组合的区间收益。"],
  gain_pp: ["比原组合多赚多少", " 个百分点", 3, "模型组合收益减去原组合收益。"],
  all_high_net_pct: ["逢高开减仓的扣费收益", "%", 3, "每逢高开就尝试减仓，使用相同资金和费用规则。"],
  gain_over_all_high_pp: ["比逢高开减仓多赚多少", " 个百分点", 3, "数值为零表示两种做法的区间收益相同。"],
  max_drawdown_pct: ["模型组合最大回撤", "%", 3, "这段时间里，组合从高点跌到随后低点的最大跌幅。"],
  triggers: ["实际触发天数", " 天", 0],
  cost_cny: ["模拟费用及滑点", " 元", 2, "滑点是模拟成交价格相对参考价格的偏差成本。"]
};

function measureSpec(key, openingGap) {
  if (Object.hasOwn(reportMeasures, key)) return reportMeasures[key];
  const match = /^1day\.excess_return_(with|without)_cost\.(annualized_return|max_drawdown|information_ratio|mean|std)$/.exec(key);
  if (!match) return null;
  const name = {annualized_return:"年化超额收益", max_drawdown:"最大相对回撤", information_ratio:"超额收益信息比率", mean:"日均超额收益", std:"日超额收益标准差"}[match[2]];
  const ratio = match[2] === "information_ratio";
  const hint = openingGap && match[2] === "max_drawdown" ? "按模型净值与原组合净值的比值计算，负号表示从高点向下回落。"
    : openingGap && match[2] === "annualized_return" ? "把模型相对原组合的这段表现折算为一年。" : "";
  return [(match[1] === "with" ? "扣费后" : "扣费前") + name, ratio ? "" : "%", 3, hint, ratio ? 1 : 100];
}

function showMeasures(panel, text, openingGap) {
  const table = node("dl", undefined, "rd-measures");
  const other = [];
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim() || /^(metric\s*$|Name:|dtype:|Length:)/.test(line.trim())) continue;
    const row = /^\s*(.+?)\s+([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?|nan|[-+]?inf)\s*$/i.exec(line);
    const spec = row && measureSpec(row[1], openingGap);
    if (!spec) { other.push(line); continue; }
    const [label, unit, digits, hint, multiplier=1] = spec;
    const value = Number(row[2]) * multiplier;
    const entry = node("div"), term = node("dt", label);
    if (hint) term.append(node("small", hint));
    entry.append(term, node("dd", Number.isFinite(value) ? value.toLocaleString("zh-CN", {minimumFractionDigits:digits, maximumFractionDigits:digits}) + unit : "缺少有效数值"));
    table.append(entry);
  }
  if (table.children.length) panel.append(table);
  if (other.length) fold(panel, "其他技术指标 · 原始记录").append(node("pre", other.join("\n")));
}
