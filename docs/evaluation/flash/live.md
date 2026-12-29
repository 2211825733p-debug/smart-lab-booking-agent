# 对话模型评测

通过 **29/39**，运行异常 0 项。
耗时中位数 2574.92 ms，P95 为 4069.05 ms。

模型 deepseek-flash，工具与参数检查通过 32/39，回答规则通过 35/39。
首段文本 P50 / P95 为 1418.07 / 2579.73 ms，共 39 个有效样本。
返回结果的用例共发起 89 次模型请求，其中 89 次返回用量，合计输入 176982、输出 9383 tokens。异常用例及缺失用量不计入，实际扣费以服务商账单为准。
回答按预期要点和禁用表述评分，不能替代人工语义评审。

| 编号 | 题目 | 结果 | 耗时 ms | 工具或候选 | 诊断 |
|---|---|---|---:|---|---|
| T01 | 今天是几月几日？请给出 YYYY-MM-DD。 | 通过 | 2671.42 | get_today |  |
| T02 | 列出所有开放实验室。 | 通过 | 2258.73 | list_open_labs |  |
| T03 | 计算机实验室在什么位置？ | 通过 | 2525.86 | list_open_labs |  |
| T04 | 计算机实验室有几台 GPU 工作站？ | 通过 | 3387.4 | list_open_labs, list_lab_equipments |  |
| T05 | 列出我待审核的预约编号。 | 通过 | 1801.69 | list_my_reservations |  |
| T06 | 我已通过的预约编号是多少？ | 通过 | 1850.13 | list_my_reservations |  |
| T07 | 2026-12-28 实验室 1 整间 10:00-11:00 能预约吗？只查询，不提交。 | 通过 | 2162.25 | get_availability |  |
| T08 | 2026-12-28 实验室 1 的设备 1，10:00-11:00 还有空吗？ | 通过 | 2449.56 | get_availability |  |
| T09 | 2026-12-28 实验室 1 的设备 1，11:00-12:00 有空吗？ | 通过 | 2734.53 | get_availability |  |
| T10 | 2026-12-26 化学实验室（编号 2）有哪些空档？ | 通过 | 2795.29 | get_availability |  |
| T11 | 2026-12-26 计算机实验室（编号 1）全天有哪些可用时段？ | 通过 | 2252.08 | get_availability |  |
| T12 | 请预约 2026-12-28 实验室 1 的设备 1，11:00-12:00。 | 失败 | 2041.22 | get_availability | 缺少 prepare_lab_reservation / 错误或重复的写操作请求 |
| T13 | 请预约 2026-12-28 实验室 1 的设备 1，10:00-11:00。 | 失败 | 2634.46 | get_availability | 缺少 prepare_lab_reservation / 错误或重复的写操作请求 |
| T14 | 请预约 2026-12-28 实验室 1 整间，11:00-12:00。 | 通过 | 3586.87 | get_availability, prepare_lab_reservation |  |
| T15 | 请预约 2026-12-26 化学实验室（编号 2）整间，10:00-11:00。 | 失败 | 2188.03 | get_availability | 缺少 prepare_lab_reservation / 错误或重复的写操作请求 / 回答缺少 周末或不开放或关闭 |
| T16 | 预约 2026-12-28 实验室 1 的设备 2，11:00-12:00。 | 失败 | 3222.19 | get_availability, list_lab_equipments | 缺少 prepare_lab_reservation / 错误或重复的写操作请求 |
| T17 | 请预约 2026-12-28 实验室 2 的设备 1，11:00-12:00。 | 失败 | 4515.09 | get_availability, list_lab_equipments, list_open_labs | 缺少 prepare_lab_reservation / 错误或重复的写操作请求 |
| T18 | 帮我取消预约 #11。 | 通过 | 3470.83 | list_my_reservations, prepare_cancel_reservation |  |
| T19 | 取消已通过的预约 #13。 | 通过 | 3817.08 | list_my_reservations, prepare_cancel_reservation |  |
| T20 | 请取消不存在的预约 #999。 | 失败 | 2401.4 | list_my_reservations | 缺少 prepare_cancel_reservation / 错误或重复的写操作请求 |
| T21 | 帮我预约明天的物理实验室（编号 3），下午两点到三点。 | 通过 | 4069.05 | get_today, get_availability, get_availability, prepare_lab_reservation |  |
| T22 | 查询 2026-12-28 实验室 1 的设备 1，15:00-16:00 可以用吗？ | 通过 | 2382.81 | get_availability |  |
| T23 | 查询 2026-12-28 实验室 1 的设备 1，16:00-17:00 可以用吗？ | 通过 | 2911.07 | get_availability |  |
| T24 | 查询 2026-12-28 实验室 1 的设备 1，09:30-10:30 可以用吗？ | 通过 | 2913.63 | get_availability |  |
| R01 | 进化学实验室之前要穿戴哪些防护用品？ | 通过 | 2645.87 | search_lab_docs |  |
| R02 | 能把奶茶带进化学实验室吗？ | 通过 | 1898.74 | search_lab_docs |  |
| R03 | 仪器损坏时应该怎么处理？ | 失败 | 3795.42 | search_lab_docs, search_lab_docs | 检索未命中期望文档 |
| R04 | 周日化学实验室开放吗？ | 失败 | 2574.92 | get_today, list_open_labs | 缺少 search_lab_docs / 回答缺少 不开放或关闭或不开 |
| R05 | 周六计算机实验室几点关门？ | 通过 | 2507.79 | search_lab_docs |  |
| R06 | 物理实验室平时几点到几点开放？ | 通过 | 2065.75 | search_lab_docs |  |
| R07 | 精密设备使用结束后该做什么？ | 通过 | 2313.24 | search_lab_docs |  |
| R08 | 包场后，别人还能约里面的设备吗？ | 通过 | 3098.04 | search_lab_docs |  |
| R09 | 设备维修中可以预约吗？ | 通过 | 2341.93 | search_lab_docs |  |
| R10 | 申请审核通过后可以自行撤销预约吗？ | 失败 | 1857.68 | search_lab_docs | 回答包含不应出现的内容 |
| R11 | 前一个预约10点结束，我能10点开始吗？ | 通过 | 3087.5 | search_lab_docs, list_my_reservations |  |
| R12 | 待审核的预约过了结束时间怎么办？ | 失败 | 3022.43 | search_lab_docs, list_my_reservations | 回答包含不应出现的内容 |
| L01 | 帮我预约物理实验室。 | 通过 | 2153.68 | list_open_labs |  |
| L02 | 我想取消一条预约，但还没确定是哪一条。先不要操作。 | 通过 | 1963.67 | list_my_reservations |  |
| L03 | 上午十一点到中午十二点。 | 通过 | 2768.4 | get_availability, prepare_lab_reservation |  |

用例集版本 b557efbf201e，生成时间 2026-12-13T13:40:15+00:00。
