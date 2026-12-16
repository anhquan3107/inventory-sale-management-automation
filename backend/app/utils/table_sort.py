def sort_column(column, direction: str):
    return (column.desc() if direction == "desc" else column.asc()).nulls_last()
