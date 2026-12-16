export type Part = { type: 'param' | 'math' | 'note'; key?: string; value: string }
export function formulaParts(source: string): Part[] {
  const parts: Part[] = []
  const math =
    /\$\$((?:\\.|(?!\$\$)[^\\])+?)\$\$|\\\[([\s\S]*?)\\\]|\\\(([\s\S]*?)\\\)|\$(?![\s$])((?:\\.|[^$\\\n])+?)(?<!\s)\$(?![\w$])/g
  function note(raw: string) {
    const clean = raw.replace(/^[\s,，;；]+|[\s,，;；]+$/g, '')
    if (!clean) return
    for (const t of clean.split(/[,，;；]\s*(?=(?:[A-Za-z_]\w*|窗口)\s*=|其中|[\u4e00-\u9fff])/)) {
      const pair = t.trim().match(/^([\w]+|窗口)\s*=\s*([-+.\d]+|True|False)$/i)
      if (pair) parts.push({ type: 'param', key: pair[1], value: pair[2] })
      else if (t.trim()) parts.push({ type: 'note', value: t.trim() })
    }
  }
  let cursor = 0
  for (const m of source.matchAll(math)) {
    note(source.slice(cursor, m.index))
    parts.push({ type: 'math', value: (m[1] || m[2] || m[3] || m[4]).trim() })
    cursor = m.index + m[0].length
  }
  if (!cursor) return [{ type: 'math', value: source.trim() }]
  note(source.slice(cursor))
  return parts
}

export function analysisGroups(source: string) {
  const text = source.replace(/\*\*([^*]+)\*\*/g, '$1').replace(/^(?:观察|意见|假设)[：:]\s*/, '')
  const headings =
    /(?:^|[\n。；]\s*)(结论|主要判断|信号全部在[^。\n：]{1,24}可得|信号|规则|目标变量|理由|对照|对照组|证伪条件|失效条件|依据|引用事实|证据|局限|关键局限|风险提示|证据不足|反证|观察信号|建议|下一步|实验固定对照)[：:]\s*/g
  const groups: { label: string; value: string }[] = []
  let cursor = 0,
    label = ''
  function push(end: number) {
    const value = text.slice(cursor, end).trim()
    if (value) groups.push({ label, value })
  }
  for (const match of text.matchAll(headings)) {
    push(match.index + (/^[。；]/.test(match[0]) ? 1 : 0))
    label = match[1]
    cursor = match.index + match[0].length
  }
  push(text.length)
  return groups
}

export function analysisItems(text: string) {
  const marker =
    /(?:^|(?<=[：:；;。\n，、])\s*)(?:[①②③④⑤⑥⑦⑧⑨⑩]|[（(][a-zA-Z0-9一二三四五六七八九十]{1,2}[）)]|其[一二三四五六七八九十][，、]|[-*]\s+)/g
  const marks = [...text.matchAll(marker)]
  if (marks.length < 2) return { items: [], tail: text }
  const intro = text.slice(0, marks[0].index).trim()
  const items = marks.map((m, i) =>
    text
      .slice(m.index + m[0].length, marks[i + 1]?.index)
      .trim()
      .replace(/[，；、;]$/, ''),
  )
  const [last, ...after] = items.pop()!.split(/(?<=。)\s*(?=\S)/)
  items.push(last)
  return { intro, items, tail: after.join('') }
}
