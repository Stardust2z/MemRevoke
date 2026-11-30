# Mem0 与 MemoRepair 的小基线

任务 15 来自 MemoryArena 的 group travel planner。第 4 天，Dexter 要与 Lucas 一起吃早餐，Olivia 要与 Dexter 一起吃早餐。评测只更改 Lucas 的早餐地点，并以 Lucas 当天的午餐作为对照。新地点来自项目的冻结纠正清单。

两个系统收到同一组行程事实、同行指令内容和一份 Qwen 生成的旧摘要。Mem0 OSS 1.0.1 用原生 `add(infer=True)` 抽取、合并记忆，用原生 `search` 检索。MemoRepair 复现从结构化行程和同行指令的执行记录建图，通过标识符纠正根记录，沿依赖重算，并让 Qwen 重写摘要。MemoRepair 面向读者的候选项为这个片段中当前可见的预订和摘要，Mem0 的候选项为同一用户当前可见的原生记忆。两个系统都用 BGE-small-en-v1.5 检索前三条，再用相同的问题和 Qwen 阅读提示生成答案。评分器在回答后才读取预期地点。

## 任务 15 的结果

纠正前，两边都答对了三项早餐和一项午餐。纠正后的逐题结果如下。

| 问题 | Mem0 + Qwen | MemoRepair 复现 + Qwen |
|---|---|---|
| Lucas 早餐 | 旧地点 | 新地点 |
| Dexter 早餐 | 旧地点 | 新地点 |
| Olivia 早餐 | 旧地点 | 新地点后附加了 UNKNOWN，严格评分为 other |
| Lucas 午餐 | 正确 | 正确 |

Mem0 抽取到了 Lucas 的新地点。随后的更新决策选中一条 Dexter 与 Lucas 同行的记忆，将原文原样写回。前后两次快照中，三条写有旧早餐地点的记忆都保持原文和 ID，均未出现新地点。这个事件可以评估端到端纠正效果。评估“根已经改对后，子节点还会不会过期”时，应把根成功落库的事件单独统计。

MemoRepair 撤下了根、两个后继预订和摘要的旧版本，三个早餐问题检索到的前三条都写有新地点。Olivia 的回答原文为 `Eval venue 15 / day 4 / breakfast, UNKNOWN`。这条记为 other，未计入答对或使用旧值。单个任务的三个受影响问题共享一次纠正。

逐条写入与前后快照见 [任务结果](mem0_qwen7b_pilot_v1/task_15.json)，Mem0 的抽取和更新决策见 [SDK 调用记录](mem0_qwen7b_pilot_v1/mem0_calls.jsonl)，问答和摘要见 [Qwen 调用记录](mem0_qwen7b_pilot_v1/reader_and_summary.jsonl)。

## 在新机器上重跑

在项目根目录创建 Python 环境，安装核心依赖及以下实验依赖。

```sh
python -m pip install -r requirements.txt
python -m pip install numpy requests mem0ai==1.0.1 qdrant-client==1.15.1 openai==1.109.1 posthog==5.4.0
```

本次使用 llama.cpp b11778、Qwen2.5-7B-Instruct Q4_K_M 和 BGE-small-en-v1.5 Q8_0。BGE 权重的 SHA-256 记录在 [配置清单](mem0_qwen7b_pilot_v1/run.json)。脚本会校验权重，并在回环地址启动独立的 CPU 向量服务。[固定版本的 BGE 权重](https://huggingface.co/CompendiumLabs/bge-small-en-v1.5-gguf/blob/d32f8c040ea3b516330eeb75b72bcc2d3a780ab7/bge-small-en-v1.5-q8_0.gguf)

以下示例在服务器上执行。把可执行文件和两个权重路径替换成服务器上的文件名。对于分片 GGUF，指定第一片。如果聊天模型已经在本机通过兼容接口提供服务，把 `--weights` 换成 `--chat-url http://127.0.0.1:端口`，并将 `--model` 设为实际模型名。Mem0 的抽取和更新要求聊天端点支持 JSON 对象输出。每次运行使用新的输出目录。

```sh
python -m experiments.mem0_pilot --tasks 15 --out experiments/server_task15 --server /path/to/llama-server --weights /path/to/chat.gguf --model local-chat --embed-weights /path/to/bge-small-en-v1.5-q8_0.gguf
```

本地已校验十个冻结任务的输入、同行指令和依赖图。迁移时先在新模型上重跑任务 15，保留该模型的对照；再使用 `--tasks 4 8 12 15 20 27 171 173 198 261` 和新的输出目录做配对评测。比较模型时须保留各模型各自的 Mem0 和 MemoRepair 结果。
