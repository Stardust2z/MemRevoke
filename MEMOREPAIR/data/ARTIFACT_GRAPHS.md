# 产物依赖图

从项目根目录运行。Python 模块 artifact_graph.py 提供单任务、单写入线程的内存记录器，scripts/artifacts.py 支持离线重放与测试集预处理。现有消息图仍使用 scripts/trace.py。

## 查看已生成的图

- [索引](processed/field_dependencies_v1/manifest.json)逐条列出 1,466 个上游任务的状态和图文件名。62 个任务有局部图，211 个旅行任务缺少规则可解析且有既有行程可引用的同行安排，其余 1,193 个任务尚需执行轨迹或相应领域适配器。
- [MemoryArena 旅行规划任务 15](processed/field_dependencies_v1/memoryarena-group_travel_planner-15.json) 中，Dexter 第四天的早餐来自基础计划，Olivia 的第四天早餐又读取了 Dexter 的 /value。对写入位置的引用带有原文件、记录行、问题索引和文本行。该例的回归测试纠正基础早餐，检查两人的早餐都更新，并核对 Zoey 的晚餐内容和版本。
- [StableToolBench 1073](processed/field_dependencies_v1/stabletoolbench-G1_instruction-1073.json) 保存了官方轨迹里的工具调用记录，以及预处理器从 observation 写入结果缓存时观察到的读取。最终回答只关联在对应 Finish 请求前缀中出现、可按工具名和返回内容唯一对齐的工具结果。这里仅保留工具结果这一部分上下文。
- [模型匹配样本](processed/citation_spans_qwen7b) 包含 1073 和 608 两份图。本机 Qwen2.5-7B-Instruct Q4_K_M 在每份图各提出一个通过引用位置校验的支持组。多段引文可以来自同一字段。较早的[自由引用尝试](processed/citation_checks_qwen7b)保存了因转义或字段路径错误而被拒的原始提议。
- [公开运行记录](upstream_traces/stabletoolbench/manifest.json)记录固定的官方仓库版本、文件路径、Git blob ID 与 SHA-256。使用其中三条 CoT 记录，与本地 G1_instruction 的子集、题目 ID 和题目文本匹配。588 的上游执行未产生有效最终答案。

## 程序读取如何留证

每个产物有逻辑名、递增版本和不可变引用。source 写入外部输入；导入已生成但缺乏来源记录的内容时传 unknown=True。compute 按输出字段执行小函数，函数通过 read 读取数据和控制条件，返回值成为该字段的内容。一次写入全部成功后才加入图。以下为一个最小例子。

~~~python
from artifact_graph import ArtifactGraph

g = ArtifactGraph()
a = g.source("eric", {"hotel": "H"}, "trip.json#/eric")
b = g.source("request", {"join": "Eric"}, "trip.json#/request")
hotels = {"Eric": a}

def resolve_hotel(read):
    person = read(b, "/join")
    return read(hotels[person], "/hotel")

d = g.compute("emma", {"hotel": resolve_hotel},
              operation="assign shared hotel", location="turn/2")
assert g.value(d, "/hotel") == "H"
doc = g.export()
assert ArtifactGraph.replay(doc).export() == doc
memory = g.to_memory()
~~~

这里记录两条 field_read。每条边包含精确源版本、源字段、读值的 SHA-256、目标版本和目标字段、操作名和位置。字段路径使用 JSON Pointer，空路径表示整项。read 只能观察实际经该接口发生的访问；算子需要把可变的外部材料作为输入显式接入。这里观察的是操作的输入，判断某个读取对最终值是否具有反事实必要性还需要单独实验。

## 文本来源如何记录

generate 将指定版本的指定字段组装为输入，调用生成函数并记录暴露范围。text 用于导入已有输出以及确知送入该次操作的字段。匹配器只能访问这一范围。命令行匹配器先给候选结论和来源原文分配片段编号，再让模型选择能共同支持某个结论的一组编号。工具从原文回取片段，核对目标字段、源字段、版本和原文引用。独立的替代依据另存一组。缺失或非法编号会记入 rejected_groups。引文和字段能定位只代表引用有效，是否足以支持结论还需要抽查。纯暴露、文本相似、候选工具标签、题目先后顺序都不会单独生成依赖边。

writes 保存完整写入记录（包括 context 和 groups）；edges 是从写入导出的索引。replay 会检查读值摘要、引用范围和导出边的一致性。此检查假定日志采集端可信。to_memory() 默认仅投影程序读取，include_text=True 时额外投影通过定位检查的文本边，供对比不同撤回范围。原始组结构仍在图文件中。历史版本按不可变 ID 导入为独立节点；运行修复时需显式选择事件根和修复契约。对于存在未知来源的产物，投影出的子图只能支持局部实验。

## 复跑

~~~powershell
& 'D:\Anaconda\python.exe' -B -m unittest discover -s tests
& 'D:\Anaconda\python.exe' -B -m scripts.artifacts preprocess --out data/processed/new_run
& 'D:\Anaconda\python.exe' -B -m scripts.artifacts replay data/processed/field_dependencies_v1/memoryarena-group_travel_planner-15.json
~~~

已有本地模型服务时，可用下面的命令为真实样本增加文本支持组。使用服务实际加载的模型名称。输出参数要求新路径。两种入口默认离线，只有显式设置模型端点才会发送待核验的输出及候选片段。

~~~powershell
& 'D:\Anaconda\python.exe' -B -m scripts.artifacts replay data/processed/field_dependencies_v1/stabletoolbench-G1_instruction-1073.json --endpoint http://127.0.0.1:8080/v1/chat/completions --model Qwen2.5-7B-Instruct-Q4_K_M --out local_citations.json
~~~

预处理器目前执行两类可以独立核查的操作。StableToolBench 适配器把观察记录物化为缓存，无法据此恢复原 API 内部的字段读取。MemoryArena 适配器逐轮解析部分明确的同行语句，把同一人、同一天、同一活动已有的值写入新安排；已有安排可来自基础计划或先前成功解析的同行请求。它不读取参考答案。覆盖统计里的 missing_peer_slot 和 unsupported_join 以包含指定 join 短语的文本行为单位，无法解析的其他自然语言安排并未参与这项计数。所有批量图及对应分母都保存在新生成的目录。它们描述此次预处理观察到的局部依赖，作者原图与原论文事件标签仍未知。
