import { readFileSync, copyFileSync, writeFileSync, renameSync } from 'node:fs'
import { createHash } from 'node:crypto'
const dir = '../src/quantumn/web/static/'
const files = ['app.js', 'app.css']
const hash = createHash('sha256')
for (const name of files) {
  hash.update(readFileSync('dist/' + name))
  copyFileSync('dist/' + name, dir + name + '.new')
}
const version = hash.digest('hex').slice(0, 12)
const html = readFileSync('home.html', 'utf8').replaceAll('__VERSION__', version)
writeFileSync(dir + 'home.html.new', html)
for (const name of [...files, 'home.html']) renameSync(dir + name + '.new', dir + name)
