# 下一轮开发实验 · 分组查询中的验证与重算

研究对象是同一快照上的报告与连续追问。开发集使用两份新公开数据、四个真实分析模板与六档合成压力数据。没有动用正式留出题。这里不做模型训练，所有方法已知道指标定义、分组和允许的阈值范围。此目录是独立的离线脚本，不注册生产工具。

## 快速检查

在 data-agent 根目录用项目解释器，从根目录运行以下命令。Windows 请用短路径，使用新目录避免已有结果被覆盖。独立复现压缩包里包含 main、gold.json、src 和实际计时，若只需复算，无须下载数据。解压后将 $s 设为 src 目录，$w 设为解压根目录。

~~~powershell
$python=(Resolve-Path .\.venv\Scripts\python.exe).Path
$s=(Resolve-Path .\research\scale).Path
$w=Join-Path $env:TEMP ("scale-"+[guid]::NewGuid().ToString('N').Substring(0,6))
New-Item -ItemType Directory $w
$env:PYTHONUTF8='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH="$PWD;$w\lib;$s"
& $python -m pip install --no-deps --target "$w\lib" duckdb==2.0.1
& $python -B -m pytest -p no:cacheprovider "$s\test_scale.py"
& $python -B "$s\analyze.py" "$w\main" "$w\gold.json"
~~~

analyze 只需 Python 标准库与同目录 inputs.py。它核对协议、代码、执行日志、输出摘要、分母与所有键值，另写 summary.csv、analysis.json 和 decisions.csv。测试和生成器需要 DuckDB 与 NumPy，框架适配器还依赖当前 data-agent 项目。实测 Python 3.14.0、DuckDB 2.0.1、NumPy 2.5.4、pandas 3.1.0。脚本运行目录不需要 .env 或 API 凭证。

## 重建原始数据和实验

新建独立 $w，设置好上述变量。CSV 解压和数据生成均只做一次，作为分发格式处理。真实文件的 SHA-256 固定在 inputs.py 中。若来源更新导致摘要变化，改用原快照或建立新版本的实验，不要把不同数据合并。

~~~powershell
New-Item -ItemType Directory "$w\data"
curl.exe -fLsS "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2024-01.parquet" -o "$w\data\taxi.parquet"
curl.exe -fLsS "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv" -o "$w\data\zones.csv"
curl.exe -fLsS "https://files.pythonhosted.org/packages/a1/6a/ce6fe2de399a54e1fc4c4b60c61987854974b936bab6d0f6444bc76939db/nycflights13-0.0.3.tar.gz" -o "$w\data\flights.tgz"
& $python -B "$s\inputs.py" "$w\data"
& $python -B "$s\star_scale.py" "$w\data\star"
& $python -B "$s\independent.py" "$w\data" "$w\gold.json"
& $python -B "$s\bench.py" "$w\data" "$w\main" 0
& $python -B "$s\bench.py" "$w\data" "$w\main" 1
& $python -B "$s\bench.py" "$w\data" "$w\main" 2
& $python -B "$s\analyze.py" "$w\main" "$w\gold.json"
& $python -B "$s\framework.py" "$w\data" "$w\framework" "$w\gold.json"
& $python -B "$s\framework_stats.py" "$w\framework" "$w\gold.json"
~~~

0 锁定源码、输入和环境。1 和 2 必须分别新起进程。二进制压缩格式可随库版本变化，重建后须对照参考答案、组数和每张表的计数。框架补充试验独立于主门槛。评分脚本不参与计时，基准 runner 也不读取 gold.json。

## 任务契约

Q0 交付每个达到最小行数的组的总数，以及四个大于等于给定阈值的计数。Q1 至 Q7 分别询问各组指定尾部占比是否达到 50%、10%、50%、5%、20%、15%、60%。Q8 询问与 Q2 同一阈值的精确计数。所有切点向下取整，所有比较含等号，百分比以整数交叉相乘。输出必须覆盖所有合格组，空缺、额外组、类型和数值不匹配均不能算对。

|族|指标及分组|最小组数门槛（行）|Q0 切点|Q1 至 Q8 的实际切点|
|---|---|---:|---|---|
|T1|行程秒数，起终点行政区|1000|600、1200、1800、3600|2700、1500、900、2700、1400、3000、800、1500|
|T2|计价器车费向下取整到美元，起终点服务区|1000|10、20、30、60|45、25、15、45、23、50、13、25|
|F1 / F2|抵达 / 起飞延误分钟，航空公司、目的时区、座位档、出发地能见度档|500|0、15、30、60|45、22、7、45、20、50、5、22|
|S|配送延误分钟，地区、品类、渠道|1|0、15、30、60|45、22、7、45、20、50、5、22|

T 来自 [NYC TLC 黄车行程与区划表](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page)，使用 2024-01 文件全部记录，未额外按时间过滤。按两个位置键对区划表连接两次。T1 排除负时长或空值，T2 排除负车费或空值，N/A 为字面类别。F 来自 [nycflights13](https://nycflights13.tidyverse.org/) 的 [Python 数据包 0.0.3](https://pypi.org/project/nycflights13/)，只读取包内数据。航班内连接 airlines、airports、planes、weather。天气按 origin 和 time_hour 精确匹配。缺维度、选定字段缺失、相应延误缺失均排除，负延误保留。座位以 100 为界，能见度以 10 为界。该结果适用于连接后支持集。原始天气、机场、机型并未要求全覆盖。

S 系列为固定随机种子生成的星型表。事实表 1、4、8 个分片，每片 100 万行，同一批次的嵌套前缀。维表分别有 50 万、5 万、1 万个整数主键。P 与 G 只改变客户维表的表现形式。P 为 Parquet，G 为包含额外模拟文本列的 gzip CSV。对齐键与分组后完全相同。未模拟网络或人为等待。它检验列式读取与压缩文本解析的成本差异，不用于估计广义真实场景。

## 动作与验证原理

对同组、同一固定分母，已知较低和较高阈值处的精确尾部计数，夹在中间的计数必在两个已知值之间。若下界已达到目标则为真，若上界严格低于目标则为假。精确问题要求上下界相等，或有缓存的准确值。只有所有组均能判定时才免读源，剩一个未知组即全组精算。改 JOIN、换口径、源变更、未验证的历史均不在保证内。这是一个限定统计量的条件性证据，不是未知错误率估计。

- raw 直接对原始源执行合并 SQL，同时缓存每个已回答切点的精确全组计数。slice 从 Q0 开始物化必要的联表列，在其上重算。cube 在首次扫描建立分组内精确频数表，允许区间外尾端合并，此范围内所有阈值都不损失信息。late 在 slice 基础上延迟物化频数表。
- prove_scan 与 prove_cube 均先尝试证明，不能证明时分别执行一次精确计数、建立频数表。adaptive 在这两种回退间选择。首次追问未决组占比按行数不超过 25%，或首次回退时理论频数格数超过合格行数的四分之一，先精确计数。其余情况转频数表。这是冻结的成本启发式，没有概率假设。合格组给出的容量指标不是物理内存界。所有组都可能进入中间聚合。
- batch1 和 batch8 预知相应整批问题，在同一条 SQL 计算所需统计量，仅作额外对照。在线方法不收到后续阈值。
- framework.py 将上述策略接入九步原生 Orchestrator，追加两个诊断臂。proof_slice 为静态验证配缓存，av_slice 为同一缓存配自适应回退。导入索引、建立快照或维护缓存没有免费待遇。每轮始末核对物理源摘要，每步核对源状态和上一步产物。只支持单会话的受信工具，不支持跨进程恢复。子工具不接触评分答案。此项后加，不替代主实验。

## 计量和失效条件

两轮各五个随机交错块，每个会话打开新的 DuckDB，固定四线程、DuckDB 2GB 内存配置。主时间是每个前缀从 Q0 开始直至完整序列化交付的墙钟时间，包括打开会话、源状态核对、解码、JOIN、物化和回退。Q1 使用八问流程的首个前缀，不把 Q8 的关闭时间加给 Q1。首尾哈希在主计时外，已预热操作系统文件缓存，未模拟冷磁盘与远端费用。附带 Q8 含关闭的敏感性。各臂均按自己的缓存付费，物理文件长度不等同于实际磁盘读取量。

每个族每种方法取五块累计耗时中位数，再以四个真实任务族等权计算 1−自适应耗时/对照耗时。按同一轮同一追问次数下总中位耗时最低且全部交付正确的固定方法选对照。另报纯直接求解、各族分别选最快、总时间、按块差异和已知整批。Q1 和 Q8 均须两轮达到 10%，不得降低完整正确率或增加错放。四族来自两个来源，重复计时和切片不是独立样本，不声称统计显著性。
