export type SortDirection = 'asc' | 'desc'

export interface TableSort<Column extends string> {
  sort_by: Column
  sort_direction: SortDirection
}

export type SortValue = string | number | null | undefined

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' })

export function nextSort<Column extends string>(
  current: TableSort<Column> | undefined, column: Column,
): TableSort<Column> {
  return {
    sort_by: column,
    sort_direction: current?.sort_by === column && current.sort_direction === 'asc' ? 'desc' : 'asc',
  }
}

export function sortRows<Row, Column extends string>(
  rows: readonly Row[], values: Record<Column, (row: Row) => SortValue>, sort?: TableSort<Column>,
): readonly Row[] {
  if (!sort) return rows

  const valueOf = values[sort.sort_by]
  const direction = sort.sort_direction === 'asc' ? 1 : -1
  return rows.map((row) => ({ row, value: valueOf(row) })).sort((a, b) => {
    if (a.value == null) return b.value == null ? 0 : 1
    if (b.value == null) return -1
    const order = typeof a.value === 'number' && typeof b.value === 'number'
      ? a.value - b.value
      : collator.compare(String(a.value), String(b.value))
    return direction * order
  }).map(({ row }) => row)
}
