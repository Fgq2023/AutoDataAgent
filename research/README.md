# 离线验证与恢复先导实验

从 data-agent 源码根目录运行。使用项目虚拟环境，Python 3.14.0、pandas 3.1.0、SQLite 3.50.4 上实测。实验脚本不随 agent 安装包发布。现阶段仅供开发，未触碰正式测试集。pilot_protocol.json 是内部开发约定，包含题面、首次 SQL、数据库的摘要，并非对外注册。

## 快速复算

独立目录内放 source.db 即可运行 E1 与自然题回放。每次使用新目录，Windows 尽量选短路径。数据库由三份 UCI 原始压缩包生成，不需要模型或凭证。SQLite 文件头可能随版本变化。若摘要不符，先查版本和原始包摘要，避免直接替换实验锁。脚本在研究目录之外写入证据。

~~~powershell
$python = ".\.venv\Scripts\python.exe"
$base = Join-Path $env:TEMP ("ada-" + [guid]::NewGuid().ToString("N").Substring(0,6))
New-Item -ItemType Directory -Path $base
& $python -B -m pytest -p no:cacheprovider --basetemp "$base\tests"
# 若使用随复现包提供的 source.db，复制到 $base 并跳过下条 prepare
& $python -B -m research.prepare --bike bike.zip --air beijing.zip --retail retail.zip --dest "$base\source.db"
& $python -B -m research.controlled "$base\source.db" "$base\pilot"
& $python -B -m research.analyze "$base\pilot"
& $python -B -m research.replay_check "$base\pilot" "$base\replay"
& $python -B -m research.twins "$base\twins"
& $python -B -m research.natural_runner --db "$base\source.db" --tasks research/questions.json --plans research/first_sql.json --out "$base\e3"
& $python -B -m research.grade "$base\source.db" "$base\e3"
~~~

若只想重算决策，用证据包 pilot 中的 manifest.json、deliveries.json 和 trials.csv 运行 analyze。重算自然题用 source.db、e3/results.json、e3 下的 CSV 和 grade。移动运行目录后，原生状态库内的源路径不会自动改写。跨机器复现实验时从源库重新运行 controlled，再运行 replay_check。natural_runner 只接收审阅过的 SELECT，先复制无活动日志的独立库，临时源在每题后清理。其原生记录用于审计，不能从已清理的临时目录继续执行。当前没有为任意 SQL 或 Python 提供独立资源隔离或强制超时。

## 研究问题与测量

问题是给定已有轨迹、明确输出要求和可执行的正确补丁后，如何选择低成本且交付正确的动作。实验不提供通用未知错误概率，不从有限抽样推出正确性。可用范围为只读、记录版本、集合完整、可确定评分的表格和布尔决策。

1. prepare 把原表物化为四张索引表，记录原始包与库摘要。families 构造最小贡献表，每行 k 指向分组 g，x 和 y 是规定的两项贡献，z 和 c 是人工构造的替代列。x 正确是实验给定的修正方案。程序生成与业务口径发现不在计时内。D01–04 为合成，D05–08 用单车，D09–10 用零售，D11–12 用空气质量。四个来源簇中的请求彼此相关。
2. controlled 使用原生工具实际跑两次查询、一次 JOIN、一次聚合。clean 使用 x，up 在第一步改用 z，down 在最后一步投影 z，challenge 用 c。两个请求共享同一历史。错位配对仅保证请求结果一致，程序、列名及中间证据可以不同。JOIN 检验键多重性和匹配约束，无法判断金额或日期含义。独立评分按规范化贡献表用 Python 重算，因此对数据适配器的错误仍有共同盲区。
3. actions 仅读取一个私有 SQLite 内存副本、可见程序表达式及一个请求。keep 沿用末表，suffix 从 JOIN 表重算，local 从原始贡献与缓存维表重算，full 物化中间步骤，direct 利用预附分组键和索引直接分组。spot 核对首组，失败后直接求解。code 依据补丁差异和读列在保留、后缀与直接求解间选择。distance 加入离阈值相对距离至少 10% 的经验规则。各臂共用同一访问能力。无答案、错误标签或其他臂得分参数。独立函数采用接口隔离，只用于受信任的固定策略，未建立恶意程序的信息隔离边界。
4. analyze 检查完整分母、交付摘要、组集合和全部结果。每格每臂先执行一次，再随机交错五轮，所有热轮均正确才合格。首轮仍共享进程和系统缓存。用五轮耗时中位数，在最低值 105% 内作并列。主判定只在六个基础动作中比较两个目标的正确低成本集合是否相交。最强静态对照为按全部格正确筛选、总热耗时最低的一种固定策略。每族计算 1 − 全知成本和 / 对照成本和，再对 12 族取等权平均。各次计时噪声可能造成少量负值。事后全知选优是开发机会估计，不能作为可部署方法。三道门槛是 4 个切换族、2 个同列切换族和 10% 机会，另报 0 和 10% 并列敏感性。
5. replay.fork_run 对完成的表格轨迹建隔离分支。只接受 load_data、sql_query、join、aggregate、aggregate_pivot 的参数更改，保留任务、边与源。父库只读备份，登记导入版本和证据，重验未受影响的产物。子运行预算重新起算，不继承故障注入。replay_check 将 up 修回 x，按实际尝试记录核对仅 lookup 被复用。与同补丁四步全算、单条 SQL 交错比较。计时从创建执行器到返回运行摘要，包含分支导入及检查，独立终评、先前已完成的历史及一次性数据准备另计。父运行状态库必须不变。
6. twins 是见到 E1 结果后增加的反证。32 对合成源保持相同缓存和首组，另一个组的真值位于阈值两侧。delta 精确扫描差额，adaptive 先读 32 行，至少 2 行有差异则直接求解，否则走差额扫描。这个样本只估算工作量，两条路都全量读源。该策略依赖已知线性修正，未学习未知故障。
7. questions 与 schema 给出 24 个自编开发请求，先固定问题，三名无对话上下文的 Codex 子代理各作答 8 道，生成时不能读取数据、运行 SQL 或看参考答案。first_sql 是保存的首答。natural_runner 每题给一次原生 sql_query，无重试。reference 只用 Python 逐行计算，grade 按全部键和数值比较。缺组、多组、数值错误和工具失败分列。少于五个可评分数值错误时暂停比较自然修复率。生成阶段用量未知，回放成本不包含模型推理。重放 SQL 不能算作新的自然首答。

## 类型与运行注意事项

每步需要唯一输出名，可给 output_name 或 args.name，二者同给必须一致。旧的缺少类型指纹的轨迹保留查看用途。输入 CSV 空字段视为缺失，NA 保留字面含义，前导零整数按文本处理，其他歧义列可用 text_columns 声明。分类列只保证标签，未承诺完整分类字典或任意 pandas 扩展类型。SQLite 摘要通过在线备份覆盖已提交 WAL，多个源记录为一组版本，不保证分布式同一时刻。正式采样应使用 snapshots.freeze_sources 冻结只读副本。开始、读前读后与最终校验无法排除两次检查之间改动又还原的情形。中断的工具调用可能没有耗时结束事件，应报告缺失。

## 来源及转换

- H. Fanaee-T (2013), [Bike Sharing](https://doi.org/10.24432/C5W894). 全部小时及日期，选取分析列。
- D. Chen (2012), [Online Retail II](https://doi.org/10.24432/C5CG6D). 第一张表前 20,000 行，保留原顺序，日期降为日，单价四舍五入到便士，去掉描述。C 表示取消，不推断逐单退款关系。
- S. Chen (2017), [Beijing Multi-Site Air Quality](https://doi.org/10.24432/C5RK5G). 2014 年奥体中心和昌平，保留 PM2.5 与温度，按十分位整数存储，NA 为缺失。用于自编跨站点开发题。

以上均来自 UCI Machine Learning Repository，采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。所有任务、数值口径、注错、衍生表和评价由本项目定义，不是 UCI 官方成绩。
