// Stream the original M5 exports. Only the selected series need to fit in memory.
async function scan(file: File, required: string[],
  visit: (cells: string[], columns: Record<string, number>, line: number) => void) {
  const reader = file.stream().pipeThrough(new TextDecoderStream('utf-8', { fatal: true })).getReader()
  let tail = ''
  let line = 0
  let width = 0
  const columns: Record<string, number> = Object.create(null)
  try {
    while (true) {
      const { value, done } = await reader.read()
      const lines = (tail + (value ?? '')).split(/\r?\n/)
      tail = done ? '' : lines.pop()!
      if (tail.length > 1024 * 1024) throw new Error(`Oversized row in ${file.name}`)
      for (const record of lines) {
        line++
        if (!record && done) continue
        if (record.includes('"')) throw new Error(`Use the original unquoted M5 export for ${file.name}.`)
        const cells = record.split(',')
        if (line === 1) {
          width = cells.length
          cells.forEach((name, index) => { columns[name] = index })
          if (Object.keys(columns).length !== width || required.some(name => !(name in columns)))
            throw new Error(`Check ${file.name} headers. Expected unique columns including ${required.join(', ')}.`)
        } else {
          if (width !== cells.length) throw new Error(`Wrong column count in ${file.name} at line ${line}.`)
          visit(cells, columns, line)
        }
      }
      if (done) break
    }
    if (!width) throw new Error(`Empty file ${file.name}`)
  } finally {
    await reader.cancel()
  }
}


export async function m5Selection(sales: File, calendar: File, prices: File, store: string, selection: string) {
  if (!/^[A-Z]{2}_[1-9]\d*$/.test(store)) throw new Error('Enter an M5 store such as CA_1.')
  const items: Record<string, string> = Object.create(null)
  for (const entry of selection.trim().split(/\r?\n/)) {
    const [item, sku, ...extra] = entry.split('=').map(part => part.trim())
    if (!/^[\w-]{1,100}$/.test(item) || sku === '' || extra.length || item in items)
      throw new Error('Use distinct item IDs, one item_id or item_id=SKU per line.')
    items[item] = sku ?? ''
  }
  const count = Object.keys(items).length
  if (count > 100) throw new Error('Select up to 100 items.')

  // Keep raw M5 columns, including zero days. The backend runs the same parser as the seed.
  let size = 0
  async function subset(file: File, required: string[], filterStore: boolean) {
    const records: string[] = []
    await scan(file, required, (cells, columns) => {
      if (filterStore && (cells[columns.store_id] !== store || !(cells[columns.item_id] in items))) return
      if (!records.length) {
        const names = Object.keys(columns).sort((a, b) => columns[a] - columns[b])
        if (names.filter(key => /^d_\d+$/.test(key)).length * count > 50000)
          throw new Error('Select fewer items to stay within 50,000 item-days.')
        records.push(names.join(','))
      }
      const record = cells.join(',')
      size += record.length + 1
      if (size > 10 * 1024 * 1024) throw new Error('Selected rows exceed 10 MiB. Select fewer items.')
      records.push(record)
    })
    if (!records.length) throw new Error(`No matching records in ${file.name}.`)
    return records.join('\n')
  }
  const selected = await subset(sales, ['store_id', 'item_id', 'cat_id', 'dept_id', 'state_id', 'd_1'], true)
  const dates = await subset(calendar, ['d', 'date', 'wm_yr_wk'], false)
  const weekly = await subset(prices, ['store_id', 'item_id', 'wm_yr_wk', 'sell_price'], true)
  return { store, items, sales: selected, calendar: dates, prices: weekly }
}
