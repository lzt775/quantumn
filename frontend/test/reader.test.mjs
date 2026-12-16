import {readFileSync} from 'node:fs'
import {test} from 'node:test'
import assert from 'node:assert/strict'
import vm from 'node:vm'

const ctx=vm.createContext({})
for(const file of ['rd-report.js','rd.js']){
  vm.runInContext(readFileSync(new URL('../../src/quantumn/web/static/'+file,import.meta.url),'utf8'),ctx)
}

test('mixed factor formula preserves escaped field and separates parameter notes',()=>{
  const parts=ctx.formulaParts(String.raw`$$\mathrm{amt\_ratio}(T)=\frac{\$amount(T)}{\sum_{j=0}^{19}\$amount(T-j)}$$ , window=20, min_periods=20; 其中$amount为昨日日成交额`)
  assert.equal(parts.map(p=>p.type).join(','),'math,param,param,note')
  assert.ok(parts[0].value.includes('\\$amount(T)'))
  assert.equal(parts[1].key,'window')
  assert.equal(parts[2].value,'20')
  assert.equal(parts[3].value,'其中$amount为昨日日成交额')
})

test('separate primary and auxiliary equations',()=>{
  const parts=ctx.formulaParts(String.raw`$$F=\frac{\$gap}{\sigma}$$ , $r=\frac{\$close(t)}{\$close(t-1)}-1$ , $\sigma=\sqrt{r^2}$ , window=20`)
  assert.equal(parts.map(p=>p.type).join(','),'math,math,math,param')
  assert.equal(ctx.formulaParts('\\frac{a}{b}')[0].value,'\\frac{a}{b}')
})

test('separate rule, evidence, controls, and falsification without dropping text',()=>{
  const parts=ctx.analysisGroups('假设：单只基金。规则：仅高开日。理由：核对 [E-a1:after_pct]。\n对照：三账户：①原样，②调整，③不动。另查分组表现。\n证伪条件：满足其一：(1) 下跌；(2) 无增益。')
  assert.equal(parts.map(p=>p.label).join('|'),'|规则|理由|对照|证伪条件')
  assert.ok(parts[2].value.includes('[E-a1:after_pct]'))
  const {items,tail}=ctx.analysisItems(parts[3].value)
  assert.equal(items.join('|'),'原样|调整|不动。')
  assert.equal(tail,'另查分组表现。')
  assert.equal(ctx.analysisItems(parts[4].value).items.length,2)
  assert.equal(ctx.analysisItems('收盘价 $close(T)，比率 2.5%。').items.length,0)
})
