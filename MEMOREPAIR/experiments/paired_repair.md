# 旅行记忆修复的服务器实验

两张 V100 顺序跑 Qwen2.5-7B-Instruct FP16、Qwen2.5-14B-Instruct Q4_K_M 和 Mistral-Small-3.2-24B-Instruct Q4_K_M。每次只加载一个聊天模型，按层分配到两张卡，BGE 检索在 CPU 上运行。两个实验都使用同一份冻结旅行数据、Top-3 检索和 `booking-bindings/4` 校验器。模型下载和服务器任务由服务器操作者执行。

当前服务器先运行两个 Qwen，暂停 Mistral。校验器更新后先按[版本 4 两模型重跑命令](server_validation.md#版本-4-的两模型小规模重跑)验证 3 道任务，再扩大规模。全量入口显式指定 `--profiles qwen7b-fp16 qwen14b`；运行下方策略实验时，也将循环中的模型列表改为这两个配置。

| 配置名 | 模型及精度 | 权重磁盘大小（约） |
| --- | --- | ---: |
| `qwen7b-fp16` | Qwen2.5-7B-Instruct，FP16，未做低比特量化 | 15.24 GB |
| `qwen14b` | Qwen2.5-14B-Instruct，Q4_K_M | 8.99 GB |
| `mistral24b` | Mistral-Small-3.2-24B-Instruct-2506，Q4_K_M | 14.33 GB |

GGUF 是文件格式，7B 的四个 FP16 分片不是 Q4 权重。7B 与 14B 同时改变规模和精度，结果用于模型配置敏感性分析，不能单独归因为参数量。旧的 `qwen32b` 配置保留为可选项，不再默认下载或运行。

## 已完成的本地结果

以下是使用 `booking-bindings/2` 的历史结果，尚未用版本 4 重跑。本地 Qwen2.5-7B-Instruct Q4_K_M 完成 50 道一层同行题和 5 道两层同行题。两组各修复 60 条缓存，均正确。全修组生成 55 份新摘要，48 份通过校验，累计生成用时 80.14 秒，输出 2643 token。选择性修复组执行 0 次摘要重生成。初始摘要生成、模型加载、检索和问答耗时均不在这个生成时间内。

| 指标 | 全修 | 选择性修复 |
| --- | ---: | ---: |
| 全部问题答对 | 147/170 | 149/170 |
| 根预订答对 | 44/55 | 53/55 |
| 一层同行答对 | 45/55 | 39/55 |
| 两层同行答对 | 4/5 | 4/5 |
| 无关对照答对 | 54/55 | 53/55 |
| 旧版本可见 | 0/170 | 0/170 |
| 受影响问题回答含旧地点 | 0/115 | 0/115 |
| 发布产物数/固定候选数 | 108/115 | 60/115 |

同一道问题中，全修独有正确为 12 次，选择性修复独有正确为 14 次，两个策略都正确为 135 次，都未答对为 9 次。当前结果支持继续测量按问题类型变化的摘要收益。参数选择给每个缓存和摘要分别设置相同价值，选择结果固定舍弃全部摘要，尚不能说明算法会按任务差异选择最有用的摘要。

拒绝发布的任务为 4、6、8、12、180、230、248。8 和 12 的住宿表述与预订字段一致，校验器没有覆盖该句式。4 的预订字段一致，但摘要额外加入了入住先于早餐的时序，校验器拒绝该表达。6 改写了源数据地点中的异常字符，180、230、248 截短了实验地点标签。服务器结果必须结合这些原因解释发布率。

## 准备

通过 Git 拉取代码和冻结旅行数据。模型目录沿用服务器原来的 MemRevoke 仓库位置，已有指定版本的模型可直接复用。模型权重和运行结果不提交到 Git。

```bash
cd ~/MemRevoke
git pull --ff-only origin main
cd MEMOREPAIR
MODEL_DIR="$HOME/MemRevoke/models"
python --version
nvidia-smi --query-gpu=index,name,memory.total,memory.free --format=csv
llama-server --list-devices
python -m pip install -r experiments/requirements-mem0.txt huggingface_hub
python -m experiments.full_travel --plan
python -m experiments.chat_models download --models-dir "$MODEL_DIR"
```

可使用此前的 Python 3.12 环境。需要支持 V100（sm_70）的 Linux CUDA 版 llama-server，详见[服务器配置](server_validation.md)。三套聊天权重合计约 38.6 GB，另留 BGE、下载缓存、日志和运行空间，建议至少预留 50 GB。实际显存还包括上下文缓存和计算缓冲区，以冒烟运行日志为准。若已下载这三套固定版本的权重和 BGE，可跳过下载。下列命令在同一 Bash 会话运行。

## 实验一　55 道带同行依赖的题

比较全修和选择性修复。每道题生成一次初始摘要，两组共享同一初始状态，实际调用修复器。选择性修复固定 λ=1.75。每条同行缓存的（价值，成本）为（2，1），摘要为（3，2）。在这批图上，选择器会保留同行缓存并舍弃摘要。两组对相同的检索文本和问题复用一次模型回答。固定参数后观察三个模型配置的结果，保留拒绝发布和回答错误的样例。

先跑 5 道两层同行题。检查三个模型均输出 results.json，查阅逐题的 `selected`、`published`、`validation_errors`、检索内容和原始回答。若摘要没有通过，核对候选文本和对应的人物、日期、餐次、地点，区分生成错误和校验器误拒。

先用现有校验版本跑这轮模型敏感性对照。论文定稿时应修正并冻结校验规则，再对所有模型的已保存候选统一重评；如果新增摘要获准发布，还需要重新执行其检索和问答，避免把新发布率与旧问答拼接成一轮实验。

```bash
for m in qwen7b-fp16 qwen14b mistral24b; do
  python -u -m experiments.paired_repair --chat-profile "$m" --models-dir "$MODEL_DIR" \
    --depth 2 --out "runs/three-models/policy-$m-depth2" || break
done
```

再跑 50 道一层同行题，得到每个模型各 55 题的策略对照。每道题在每个模型、每个策略里只计一次。两个配对实验入口都要求使用新输出目录。

```bash
for m in qwen7b-fp16 qwen14b mistral24b; do
  python -u -m experiments.paired_repair --chat-profile "$m" --models-dir "$MODEL_DIR" \
    --depth 1 --out "runs/three-models/policy-$m-depth1" || break
done
```

按模型和同行层数分别报告同行地点答对数、回答旧地点数、旧版本仍可见数、成功发布的缓存与摘要数、纠正后摘要调用数、生成 token 数和修复耗时。将根预订和无关对照单列。若要估计不确定性，以旅行任务为配对单位。5 道双层题来自开发集，仅作个案分析。这个设计测量修摘要的收益，比较范围内的图无法区分更一般的选择算法优劣。

## 实验二　两个系统在 270 道源题上的纠正结果

在全部 270 道旅行原题各自派生的纠正事件上，对比 MemoRepair 和原生 Mem0。这个入口使用项目原有的默认 MemoRepair 选择参数 λ=1。它还给同一模型提供正确的行程证据，测量模型在证据正确时能否回答地点。若模型能答好证据对照，却在某个系统的记忆上答错，再检查存储、检索和回答日志。

```bash
python -u -m experiments.full_travel --models-dir "$MODEL_DIR" \
  --tasks 2 1 15 --out runs/full270-three-models-smoke
python -u -m experiments.full_travel --models-dir "$MODEL_DIR" \
  --out runs/full270-three-models
```

全量入口默认顺序跑三个模型，每模型 270 题、3000 条探针回答，合计 9000 条探针回答（摘要和 Mem0 写入调用另计）。中断时重复全量命令可续跑。最终检查 `runs/full270-three-models/comparison.json` 中 `complete=true` 且三个模型的 `completed` 均为 270。55 题包含在 270 题中，两个协议分别报告。另 215 题在当前抽取规则下没有显式同行链，单独汇报。MemoRepair 使用版本快照算 Leak，两种系统共同比较检索中出现旧地点、回答旧地点及纠正后的问答准确率。该任务测量预订纠正，不能作为官方完整旅行规划分数。

可用 `--profiles qwen7b-fp16` 单独下载或运行一个模型；下载入口和全量入口均支持 `--profiles`。改变模型列表、GPU 设置或代码后使用新的输出目录。55 题策略实验使用单数 `--chat-profile`，不支持断点续跑。
