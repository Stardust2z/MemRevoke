# 45 个独立旅行纠正任务的服务器验证

从含有 `memorepair.py` 的项目根目录运行。以下命令使用 Linux Bash、Python 3.10 及以上、llama.cpp 的 `llama-server`。本机实测的模型组合是 Qwen2.5-7B-Instruct Q4_K_M、BGE-small-en-v1.5 Q8_0 和 llama.cpp b11778。

## 输入范围

旧的 10 个任务使用 `--split dev`。新版 [validation 清单](../data/evaluation/travel_corrections_validation_v2.json)有 45 个不同的 MemoryArena 任务，每题注入一个根预订纠正事件，与开发集的任务 ID 无交集。源数据 SHA-256 写在清单中，入口会检查它。金标准包含基础预订、同行者的原句及其行号、旧地点、新地点以及独立对照。

固定的公开旅行源共有 270 题。旧 10 题以外，现有规则可执行 49 题的显式同行请求。其中 37、40、92、129 缺少同日另一个可区分地点作为对照，保留其余 45 题。每题取第一条符合条件的同行安排。纠正对象覆盖 20 个午餐、13 个早餐、11 个晚餐、1 个住宿。45 个事件都是一跳，验证范围限于有显式同行指令的行程片段。开发集另含 5 个两跳事件，使用各自分母报告。

## 上传 Git

本次未创建 Git 提交。本机 `MEMOREPAIR` 目录目前没有 Git 元数据。将其内容放入你的仓库时，保留目录结构。可在项目根目录执行下面的选择性暂存命令，然后按自己的仓库流程提交。这些路径包括单元测试需要的工具轨迹，固定了 JSON 原始换行，也包含服务器用的依赖清单。

```bash
git add -- .gitattributes .gitignore README.md requirements.txt artifact_bench.py artifact_graph.py memorepair.py operators.py selection.py trace_graph.py experiments/*.py experiments/requirements-mem0.txt experiments/server_validation.md tests scripts data/evaluation data/examples data/upstream data/upstream_traces
git diff --cached --stat
```

服务器运行时把两个 GGUF 放在仓库外。BGE 的固定版本可用以下命令下载；脚本在加载前核验 SHA-256。已有相同文件时可以直接指定其路径。

```bash
mkdir -p "$HOME/models"
curl -fL --retry 3 -o "$HOME/models/bge-small-en-v1.5-q8_0.gguf" \
  https://huggingface.co/CompendiumLabs/bge-small-en-v1.5-gguf/resolve/d32f8c040ea3b516330eeb75b72bcc2d3a780ab7/bge-small-en-v1.5-q8_0.gguf
```

## 安装并验证数据

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r experiments/requirements-mem0.txt
python -m unittest discover -s tests -q
mkdir -p runs
python -m experiments.travel_corrections --split validation --out runs/structured-v2.json
python -m experiments.summary_validation
```

摘要检查对 45 道题各生成两份正确样例（逐人表述、合并同行者）和六份带错样例（交换地点、同行者仍去旧地点、遗漏同行者、日期错、活动错、额外的矛盾预订）。它们调用与实际发布相同的校验器。自然生成的摘要需要用下面的模型实验另行评估。

## 启动真实 Mem0 和 MemoRepair

聊天模型和 BGE 都在服务器本机执行。把变量替换为实际路径；若 GGUF 分片，指定第一片并把所有分片放在同一目录。`--model` 是新启动的 llama-server 所使用的模型别名。

```bash
LLAMA_SERVER=/path/to/llama-server
CHAT_GGUF=/path/to/chat-model.gguf
BGE_GGUF="$HOME/models/bge-small-en-v1.5-q8_0.gguf"
MODEL_NAME=local-chat

common=(--server "$LLAMA_SERVER" --weights "$CHAT_GGUF" --model "$MODEL_NAME" --embed-weights "$BGE_GGUF")
python -m experiments.mem0_pilot --split dev --tasks 15 --out runs/server-smoke-15 "${common[@]}"
python -m experiments.mem0_pilot --split validation --out runs/server-validation-45 "${common[@]}"
```

如果服务器**已经启动**提供 OpenAI 风格接口的本地聊天模型，把上面的 `common=(...)` 替换为下一行，继续使用同样两条启动命令。指定服务端实际模型 ID，地址不带 `/v1`。当前客户端适配无需鉴权的本机服务，Mem0 的抽取步骤需要支持 JSON 对象输出。BGE 仍由本地 llama-server 在 CPU 上运行。

```bash
common=(--server "$LLAMA_SERVER" --chat-url http://127.0.0.1:8000 --model YOUR_SERVED_MODEL_ID --embed-weights "$BGE_GGUF")
```

每次使用新的输出目录。若只想运行部分任务，加 `--tasks 1 3 5`。完整的模型实验共 540 条探针回答，即 45 个事件 × 3 个问题（根、跟随者、无关对照）× 2 个阶段 × 2 个系统。模型另需生成摘要，并响应 Mem0 的事实抽取和更新请求。

完成后查看 `runs/server-validation-45/run.json`，其中包含 45 个任务 ID、两个输入哈希、模型配置以及按系统、阶段和问题角色统计的回答分级。每题的 `task_<id>.json` 保存前后快照、检索命中、答案及修复记录。`mem0_calls.jsonl` 和 `reader_and_summary.jsonl` 保存模型请求和响应。

摘要发布时，程序从修复后的父记录读取每条预订的人物、日期、活动和完整地点，逐条核对候选文本。缺失预订、无依据的预订以及无法解析的英文表述都会使候选摘要保持隔离。`summary_validation` 记录校验器版本、判定及原因。发布率会受到英文表述覆盖范围的影响。旧版本是否仍可见以及读者是否回答旧地点，分别由修复快照和实际问答测量。

`booking-bindings/2` 支持句首或句尾的同日指代、餐次插入语、完整地点的城市介词改写，以及完整地点中部分文字加引号的写法。`final day` 和 `last day` 根据源题完整行程的结束日期解析，调用方通过 `itinerary_days` 提供这一上下文。已支持的表达仍逐条检查四个预订字段。该规则校验器的范围是预订关系，新的自由英文表述仍可能需要补充解析支持。

## 双 V100 上的两个模型

服务器拉取此版本后，在 `MemRevoke/MEMOREPAIR` 下用 Bash 运行。两个实验顺序使用两张 GPU。先用 `nvidia-smi --query-gpu=index,name,memory.total,memory.free --format=csv` 确认调度给本次作业的两张卡有足够的空闲显存。若集群已设置 `CUDA_VISIBLE_DEVICES`，沿用分配结果。聊天上下文为 8192，GPU 按层分配，关闭 Flash Attention，BGE 在 CPU 上运行。Q4_K_M 权重约 19.85 GB（Qwen2.5-32B-Instruct）和 14.33 GB（Mistral-Small-3.2-24B-Instruct-2506）。还需要上下文缓存和计算显存。每次只运行一个聊天模型，建议为权重和下载缓存预留至少 45 GB 磁盘。

V100 是 Volta（sm_70）。使用带 CUDA 后端并包含 sm_70 的 Linux `llama-server`。若自行编译，可使用 llama.cpp b11778、兼容驱动和 CUDA 12.x 工具链，CMake 选项为 `-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=70`。先运行 `llama-server --list-devices` 核对两张 CUDA 设备。服务器如果提示显存不足，可在对应命令追加 `--gpu-layers 32` 从该值开始测试部分 CPU 卸载，并固定最终使用的配置。

安装与下载（下载程序按提交版本取指定分片、Mistral 文本聊天模板和 BGE；开始模型实验时逐文件校验 SHA-256）：

```bash
python -m pip install -r experiments/requirements-mem0.txt
python -m pip install huggingface_hub
python -m experiments.chat_models download
```

默认下载到仓库顶层的 `models/`。如需在共享磁盘存储，在下载和实验两条命令都加 `--models-dir /实际路径/models`。使用已安装的 `llama-server` 时可以从 PATH 查找，或在命令中显式传 `--server /实际路径/llama-server`。

先跑两次开发集任务 15，确认 `run.json` 和各自的检索、回答记录齐全。随后在原始 45 个独立任务上分别运行两次。每次重跑指定新的输出目录。

```bash
for model in qwen32b mistral24b; do
  python -m experiments.mem0_pilot --chat-profile "$model" --reader-control \
    --split dev --tasks 15 --out "runs/${model}-smoke" || break
done
```

```bash
for model in qwen32b mistral24b; do
  python -m experiments.mem0_pilot --chat-profile "$model" --reader-control \
    --split validation --out "runs/${model}-validation45" || break
done
```

每个模型处理两种记忆系统的相同任务，摘要、Mem0 抽取及更新、最终问答均调用该聊天模型。BGE、top-3、提示词、评分和数据划分沿用原设置。各自的 `run.json` 记录模型别名、量化仓库、revision、文件哈希、GPU 设置和逐角色评分，`server.log` 可核对实际 GPU 卸载。

`--reader-control` 在每次纠正之后给同一个问答模型一份按冻结标签编写的正确行程（包含当日受影响和无关的预订），再问与真实检索组相同的问题。它独立记录在 `after/reader_control/...`，其材料和回答均不进入两个系统的存储。每个模型在 45 题上产生 540 个系统回答和 135 个正确证据对照回答。若对照也答错，阅读或答案格式就可能影响该题；若对照答对而系统答错，再查该题的存储快照和真实检索。对照答对仍不能单独确定错误原因。

旧 7B 在同一 45 题和相同 `--reader-control` 配置下的运行结果，才适合用于按模型报告提升。7B 的单任务冒烟结果单独报告。Qwen 可用于同家族的规模比较，Mistral 用于跨家族复核。该比较可以估计模型敏感性。

模型出处见 [Qwen 官方 GGUF](https://huggingface.co/Qwen/Qwen2.5-32B-Instruct-GGUF)、[Mistral 官方模型卡](https://huggingface.co/mistralai/Mistral-Small-3.2-24B-Instruct-2506) 与 [Mistral 的 GGUF 和配套模板](https://huggingface.co/bartowski/mistralai_Mistral-Small-3.2-24B-Instruct-2506-GGUF)。
