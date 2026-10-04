function taskSearchValues(task) {
  if (!task) return []
  return [
    task.xianyu_order_id,
    task.username || (task.uid ? `uid=${task.uid}` : ''),
  ]
}

function currentSearchValues(current) {
  if (!current) return []
  return [
    current.xianyu_order_id,
    current.account,
  ]
}

export function filterInstanceRowsByKeyword(rows, keyword) {
  const list = Array.isArray(rows) ? rows : []
  const query = String(keyword || '').trim().toLocaleLowerCase('zh-CN')
  if (!query) return list
  return list.filter(row => {
    const values = row?.task
      ? taskSearchValues(row.task)
      : currentSearchValues(row?.worker?.current)
    return values.some(value => String(value ?? '').toLocaleLowerCase('zh-CN').includes(query))
  })
}
