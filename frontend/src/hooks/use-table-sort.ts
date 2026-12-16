import { useState } from 'react'
import { nextSort, sortRows, type SortValue, type TableSort } from '../utils/table-sort'

export function useTableSort<Row, Column extends string>(
  rows: readonly Row[], values: Record<Column, (row: Row) => SortValue>,
  options?: { initialSort: TableSort<NoInfer<Column>>; onChange: () => void },
) {
  const [sort, setSort] = useState(options?.initialSort)
  return {
    rows: sortRows(rows, values, sort),
    headers: {
      sort,
      onSort: (column: Column) => {
        setSort((current) => nextSort(current, column))
        options?.onChange()
      },
    },
  }
}
