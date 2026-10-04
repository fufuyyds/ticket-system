/** 只滚动选项容器，避免 offsetTop 把搜索框高度算进滚动距离。 */
export function scrollOptionIntoView(options, selected, block = 'nearest') {
  if (!options || !selected) return
  const optionsRect = options.getBoundingClientRect()
  const selectedRect = selected.getBoundingClientRect()
  if (block === 'start' || selectedRect.top < optionsRect.top) {
    options.scrollTop += selectedRect.top - optionsRect.top
    return
  }
  if (selectedRect.bottom > optionsRect.bottom) {
    options.scrollTop += selectedRect.bottom - optionsRect.bottom
  }
}
