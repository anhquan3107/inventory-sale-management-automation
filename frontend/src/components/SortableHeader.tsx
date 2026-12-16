import { TableCell, TableSortLabel, type TableCellProps } from '@mui/material'
import type { TableSort } from '../utils/table-sort'

interface Props<Column extends string> extends TableCellProps {
  column: NoInfer<Column>
  sort?: TableSort<Column>
  onSort: (column: Column) => void
}

export default function SortableHeader<Column extends string>({
  children, column, sort, onSort, ...cellProps
}: Props<Column>) {
  const direction = sort?.sort_by === column ? sort.sort_direction : undefined
  return (
    <TableCell {...cellProps} scope='col' sortDirection={direction ?? false}>
      <TableSortLabel
        component='button'
        type='button'
        active={direction !== undefined}
        direction={direction ?? 'asc'}
        onClick={() => onSort(column)}
        sx={{
          textAlign: cellProps.align ?? 'left',
          '&:not(.Mui-active) .MuiTableSortLabel-icon': { opacity: 0.35 },
          '&.Mui-focusVisible': { outline: '2px solid currentColor', outlineOffset: 2 },
        }}
      >
        {children}
      </TableSortLabel>
    </TableCell>
  )
}
