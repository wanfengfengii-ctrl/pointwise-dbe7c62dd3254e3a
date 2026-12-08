# 冲压测力原样库

从仓库根目录用 Python 3.9 或以上运行。写进程用 `Store(path)` 打开或创建库，复核进程用 `Review(path)` 打开已经建立的库。库目录同一时刻有一个写入者。写进程强停后可在同一目录重开，仍运行的复核进程可继续使用其读点。

- `Store.write({测点名: 原样字节, ...})` 整批确认并返回递增批号。键为非空字符串，值为小端有符号 16 位样点原字节，可为空。非法批拒绝，原结果不变。`Store.get(key)` 返回当前原样，缺键返回 `None`，空样返回 `b''`。
- `Store.snapshot(start=None, stop=None)` 和 `Review.snapshot(start=None, stop=None)` 返回可关闭、支持 `with` 的范围读点。边界左闭右开，省略的一侧不限。按键序逐条产出 `(key, raw)`。`peak_to_peak(raw)` 返回原计数峰峰值，空样返回 `None`。没有有效来源的条目抛 `Damaged`，其属性是 `key` 和 `version`，其他条目仍可读。
- `Store.flush()` 整理待整理写入。`Store.compact(start=None, stop=None)` 整理给定范围，返回新段号，空轮返回 `None`。`Store.repair(segment)` 在线替换指定段，正常完成返回替换段号。`Store.disk_bytes()` 统计载荷文件逻辑长度，含本进程仍持有的已删载荷文件。`Store` 的可选 `on_size` 接收载荷追加时的占用。
- 普通调用可省略观测参数。`write(..., hook=callback)` 的 `before-confirm` 事件用于暂停尚未确认的补测。`write(..., hook=callback, short_after=5)` 在实际落下五字节记录前缀后发 `short`，用于强停。`Review.snapshot(..., hook=callback)` 的 `opening` 事件用于停住正在办理的开点。旧换件夹具仍使用 `repair(..., hook=callback, short_after=5)` 和 `staged`、`short`、`published` 事件。

运行清单 `.pointwise-runtime.json` 的 `version` 为 1，`kind` 为 `cli`，`setup` 为参数数组列表，`verify` 和 `demo` 为根目录运行的参数数组。`python3 -B -m unittest discover -s tests` 跑原回归。`python3 -B incident.py` 复查原换件班次。`python3 -B review_shift.py` 启动独立采录和复核进程，现场观察补测暂停、开点与整理交错、短写强停、原目录重开与续采。`--case reader-before-confirm` 和 `--case reader-retirement` 可单看两段事故，`--case normal` 复查静止旧目录与续采。演练报告实际逐路摘要和峰峰值，空闲基线取复核进程已经就绪且尚未开点时的 RSS。班次峰值取同一进程的系统 RSS 高水位。业务偏差退出 1，夹具或系统执行异常退出 2。
