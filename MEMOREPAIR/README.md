# MemoRepair 独立复现

本项目复现 Zhao 等人的 Algorithm 1 和定理 1，提供可替换的修复算子及本地对照实验。2026-11-27 核对 arXiv 论文页、正文、GitHub 仓库名与论文标题检索，未找到可确认的作者代码仓库或逐事件实验包。[论文正文](https://arxiv.org/html/2605.07242v1)

## 运行

55 道带同行依赖的旅行纠正题，比较全量修复和选择性修复，见[修复策略对照与服务器命令](experiments/paired_repair.md)。包含已完成的本地 7B Q4 结果，以及服务器 Qwen7B FP16、Qwen14B Q4、Mistral24B Q4 的运行顺序。

覆盖全部 270 道旅行源题的三模型实验见[服务器全量运行说明](experiments/full_travel.md)。该入口按模型顺序运行、逐题保存并支持断点续跑。

服务器验证入口与 Git 传输清单见[扩大验证集和服务器命令](experiments/server_validation.md)。开发集有 10 个任务，新增验证集有 45 个独立任务。

在 MEMOREPAIR 根目录执行，建议 Python 3.10 或更新版本。本机已用 Anaconda Python 3.13.5、NetworkX 3.4.2 验证。下面的 PowerShell 命令使用本机已有解释器。

```powershell
& 'D:\Anaconda\python.exe' -B -m unittest discover -s tests -v
& 'D:\Anaconda\python.exe' -B -m experiments.run_baseline --per-file 2
```

其他环境用 `python -m pip install -r requirements.txt` 安装依赖。修复和测试只需要 NetworkX，重新下载数据时需要 requests。

## 文件

| 位置 | 内容 |
| --- | --- |
| memorepair.py | 版本、可见状态、影响图、撤回屏障、候选构造、拓扑执行、验证与批量发布 |
| selection.py | 固定 λ 的最大权前驱闭包、最小割和对照选择器 |
| operators.py | 确定性重算、重新生成、链式技能检查、参数修复的算子接口 |
| trace_graph.py | 记录单次任务交互，导入有序轨迹与请求快照，生成可供修复使用的版本图 |
| artifact_graph.py | 从带版本的产物写入构图，保存字段读取凭据、文本支持组、暴露上下文和未通过核验的模型提议 |
| artifact_bench.py | 将公开工具运行记录和旅行规划中的显式同行请求转换为产物写入 |
| tests/ | 单元测试、屏障可见性检查、与穷举解对拍、指标回归 |
| data/ | 上游来源说明、锁定版本的数据文件和校验清单 |
| experiments/ | 实验入口和完整输入的冒烟运行结果 |
| scripts/ | 重新获取公开数据的脚本 |

## 在交互中记录或从已有轨迹建图

这个入口是本项目添加的实验工具。每次会话使用独立的图；每条消息是一个有唯一 ID 的不可变节点。模型调用收到的消息连向其输出，工具调用通过 tool_call_id 连向工具结果。这些边表明输入被提供给操作，粒度为整条消息。模型是否依赖其中某个具体事实仍需另外验证。

在项目根目录运行下列 PowerShell 命令。第一条使用随附的天气工具轨迹，无需模型。第二条需要把地址、模型名改为实际服务配置；输入 /exit 结束。工具使用新文件保存输出。第三条离线重放刚才的会话，两次导出的图应相同。

```powershell
& 'D:\Anaconda\python.exe' -B -m scripts.trace import data/examples/tool_trace.jsonl
& 'D:\Anaconda\python.exe' -B -m scripts.trace chat --endpoint http://localhost:8080/v1/chat/completions --model your-model --trace session.jsonl --out live.json
& 'D:\Anaconda\python.exe' -B -m scripts.trace import session.jsonl --out replay.json
```

chat 是使用完整会话历史的文本客户端；有鉴权时可设置环境变量 MEMOREPAIR_CHAT_TOKEN。已有代理可直接调用 TraceGraph.record 记录用户或工具消息，用 TraceGraph.invoke(实际送入的消息ID列表, 调用函数) 包裹模型调用。调用函数接收按顺序组装好的消息并返回 assistant 消息。自定义代理负责实际工具执行。

离线支持三种输入。

- JSONL 每行一条消息，或 JSON 消息列表（也可包在 messages 字段中）。字段及 tool_call_id 的示例见 data/examples/tool_trace.jsonl。context_ids 是本次实际发送的有序输入 ID 列表。缺失表示未知，空列表表示明确知道无输入。
- 保存了逐次请求的 JSON 可使用 exchanges 列表。每个元素提供 request.messages、response.choices[0].message、output_id。请求消息需要携带会话内稳定的 id，后续请求可用先前的 output_id 引用结果。只支持单个被选中的响应，保持同一 ID 对应的内容一致。
- 普通聊天记录仍可导入。缺少模型输入快照或缺少匹配工具调用时，export() 中的 unresolved 会列出缺口。只有在采集器确实逐轮发送全部前文、未截断也未检索筛选时，才使用 import --full-history；这类边标记为 declared_full_history。

load_trace(path).to_memory() 将完整轨迹转换为可调用 repair 的内存库，把消息级上下文边作为保守影响边。原始基准问答对只提供题目与答案，须先执行并记录轨迹才能获得这些边。修复事件和 Recipe 由实验另外指定。

## 对照论文阅读

[真实 Qwen 摘要修复实验](experiments/travel_summary_report.md)在同一组旅行纠正事件上串联确定性重算、摘要重新生成、验证发布与自然语言问答，附配对结果与调用成本。

[第一批纠正事件与评测口径](data/evaluation/README.md)包含 10 次 MemoryArena 旅行纠正、独立核定的应撤下清单、后续结构化查询以及漏边和旧值回写两类故障。运行 `python -m experiments.travel_corrections` 查看六种场景的评分。

产物级依赖工具的运行方式、实验覆盖及实际样例见 [产物依赖图](data/ARTIFACT_GRAPHS.md)。它是本项目独立设计的预处理方法。

1. 第 2.1–2.2 节。Memory.add 记录生成时实际使用的父版本。调用 repair 时，从失效根沿影响边求可达集，一次性撤下旧版本。语义关联不参加传播。correct 接收外部提供的替换根，migrate 提供新接口，delete 删除根的可见版本。
2. 第 2.3 节。每个事件显式给出 Recipe。其 inputs 指定本轮算子要消费的材料，可来自保留节点、替换根或已验证的前驱新版本。新版本的父边根据本次实际供应的输入重新记录。缺少 recipe 的产物进入 remove，有 recipe 但材料缺失的候选进入不可执行集合。本文未提供可从任意原始轨迹唯一恢复这些契约的通用提取器。
3. 第 2.4 节。选择器去除环、不可执行节点和依赖它们的下游，以 value − λ × cost 为节点净收益。最小割网络中从候选指向所需前驱的边具有足够大的容量。收益使用有理数计算，测试将选择结果与 120 个固定随机小图的所有可行子集逐一比较。
4. Algorithm 1 后半部分。只有通过该算子验证的版本才能作为后续重建输入。算子异常或验证失败会阻断依赖它的分支，已执行的尝试仍计入成本。修复结束统一发布通过的版本。单进程内串行处理写事件，读者可在修复期间读保留分支。状态保存在内存中。

## 最小用例

```python
from memorepair import Memory
from operators import replay

store = Memory()
store.add("policy", "record", {"days": 30})
store.add("limit", "cache", 30, parents=["policy"])

recipe = replay(("policy",), lambda inputs, ctx: inputs["policy"]["days"],
                value=4, cost=1)
report = store.repair("correct", ["policy"], {"limit": recipe},
                      replacements={"policy": {"days": 7}}, tradeoff=1)
assert store.read("limit").content == 7
assert store.read("limit").parents == (store.read("policy").version,)
```

## 实验范围与替换位置

- `experiments/run_baseline.py` 从公开任务提取原始 API 名称或问题列表。它为每条任务构造同一小图，分别注入删除、纠正和迁移事件，比较 no_action、remove、all、greedy 和 mincut。影响边、修复契约、成本、价值、回归检查和后续读取均由本项目定义。批量结果适合检查选择与指标实现，两套输入得到相同比例是固定图模板的直接结果。
- 可用 `--tradeoff` 改变 λ，用 `--per-file 10000` 覆盖当前下载的所有任务。Leak 检查旧版本是否可见，Stale-use 在两条脚本化读取轨迹上统计读到旧版本的比例。这个简化观测无法发现新版本中语义残留的旧信息。Rep 以全部非 remove 契约为分母，Cost 是执行算子的模型化成本除以同组 Repair all 的执行成本，ΔTask 依照论文的缺失与旧版本惩罚计算。
- `regenerate` 接受应用提供的生成器、schema 和任务回归检查，链式技能可增加应用自己的沙箱。随附实验使用确定性文本生成器。贪心实现采用当前可执行候选的价值成本比与局部正收益规则，这是对论文简述的具体化。
- `parametric` 接受外部训练函数、忘却和保留分区以及评测函数，按两个阈值决定是否发布。论文中的 LUNE/ToolLLaMA-7B 训练、真实代理调用、分布式副本及表 1–4 的作者结果未在这里重现。复现原表还需要逐事件影响图、契约、价值成本及验证配置。后续比较新方法时应固定同一套事件、算子、验证器和成本。
