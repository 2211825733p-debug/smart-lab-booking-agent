// Pages 没有向量库。每条演示回答只关联其依据的公开规章，未覆盖的问题不猜测。
export function demoPolicyAnswer(question) {
  const sources = new Set()
  const paragraphs = []
  function include(source, text) {
    sources.add(source)
    paragraphs.push(text)
  }

  if (
    /取消|撤销|撤回|退订/.test(question) &&
    /能|可以|允许|规则|条件|如何|怎么|吗|是否|不可|通过后|为什么|了解|咨询/.test(question)
  ) {
    include('预约规则', '只有**待审核**的预约可以由本人取消。审核通过后不能自行取消。')
  }
  if (/未审核|没审核|待审核/.test(question) && /超时|过期|结束|到期/.test(question)) {
    include('预约规则', '预约结束时间已过且仍待审核时，系统会在定时检查时自动取消预约并释放时段。')
  }
  if (/零食|饮料|奶茶|饮食|吃东西|吸烟|饼干/.test(question)) {
    include('安全规范', '实验室内禁止饮食和吸烟。化学实验室还禁止带入零食和饮料。')
  }
  if (/防护|护目镜|手套|穿戴|实验服/.test(question)) {
    include('安全规范', '进入实验室须穿实验服。进入化学实验室还需佩戴护目镜和防护手套。')
  }
  if (/损坏|故障|报修|坏了/.test(question)) {
    include('安全规范', '发现设备异常或损坏时，立即停止使用，联系实验室管理员报修，严禁自行拆修。')
  }
  if (
    /包场|整间实验室/.test(question) &&
    /设备|显微镜/.test(question) &&
    /能|可以|允许|规则|吗|是否/.test(question)
  ) {
    include(
      '设备使用',
      '包场期间，室内所有设备都被占用，其他人不能单独预约。已有设备预约的时段也不能包场。'
    )
  }
  if (/维修中|正在维修/.test(question) && /预约|可约|能约/.test(question)) {
    include('设备使用', '维修中的设备暂不可预约。设备须处于正常状态，并属于所选实验室。')
  }
  if (
    /周末|(?:周|星期)[一二三四五六日天]|工作日|平时/.test(question) &&
    /开放|开门|开不开|关门|几点|能进|能去|开吗|营业|开到|关闭/.test(question)
  ) {
    const hours = [
      ['化学', '化学实验室工作日 08:30–18:00，周末不开放。'],
      ['计算机', '计算机实验室工作日 08:00–21:00，周末 09:00–17:00。'],
      ['物理', '物理实验室每天 08:00–20:00。']
    ]
    const selected = hours.filter(([name]) => question.includes(name))
    const schedule = (selected.length ? selected : hours).map(([, text]) => text).join('')
    include('开放时间', schedule + '以上为常规时段，实际开放情况以系统为准。')
  }

  if (!paragraphs.length) {
    if (!/规章|规则|安全要求|违规|取消政策/.test(question)) return null
    return { sources: [], text: '演示版没有找到这条具体规定，请向实验室管理员核实。' }
  }
  return { sources: [...sources], text: paragraphs.join('\n\n') }
}
