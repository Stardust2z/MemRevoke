# 45 个独立旅行纠正任务的服务器验证

从含有 `memorepair.py` 的项目根目录运行。以下命令使用 Linux Bash、Python 3.10 及以上、llama.cpp 的 `llama-server`。本机实测的模型组合是 Qwen2.5-7B-Instruct Q4_K_M、BGE-small-en-v1.5 Q8_0 和 llama.cpp b11778。

## 输入范围

旧的 10 个任务使用 `--split dev`。新版 [validation 清单](../data/evaluation/travel_corrections_validation_v2.json)有 45 个不同的 MemoryArena 任务，每题注入一个根预订纠正事件，与开发集的任务 ID 无交集。源数据 SHA-256 写在清单中，入口会检查它。金标准包含基础预订、同行者的原句及其行号、旧地点、新地点以及独立对照。

固定的公开旅行源共有 270 题。旧 10 题以外，现有规则可执行 49 题的显式同行请求。其中 37、40、92、129 缺少同日另一个可区分地点作为对照，保留其余 45 题。每题取第一条符合条件的同行安排。纠正对象覆盖 20 个午餐、13 个早餐、11 个晚餐、1 个住宿。45 个事件都是一跳，验证范围限于有显式同行指令的行程片段。开发集另含 5 个两跳事件，使用各自分母报告。

## 通过 Git 更新

代码、实验设置和冻结数据从 MemRevoke 仓库更新。模型权重与运行结果被 Git 忽略，模型另行下载。

```bash
cd ~/MemRevoke
git pull --ff-only origin main
cd MEMOREPAIR
```

手动指定模型时，可把 GGUF 放在仓库外。BGE 的固定版本可用以下命令下载；脚本在加载前核验 SHA-256。已有相同文件时可以直接指定其路径。下文的三模型配置提供自动下载方式。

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

`booking-bindings/4` 保留同日指代、餐次插入语、完整地点的城市介词改写，以及完整地点中部分文字加引号的写法，并支持 `start her/his day with breakfast` 等表达。`final day` 和 `last day` 根据源题完整行程的结束日期解析，调用方通过 `itinerary_days` 提供这一上下文。已支持的表达仍逐条检查四个预订字段。

版本 3 还支持 `Several participants have scheduled activities at specific venues.` 这类有限句式的概括句。程序核对证据中的人数与地点数量：`several` 至少 3 人，`multiple` 或 `the` 至少 2 人，复数地点至少 2 个。未建立日期的开场概括句使用全部输入预订，已有日期时只检查当日预订。概括句不计为任何具体预订，正文仍须覆盖全部输入事实；附加地点、取消声明或其他未支持的内容不会被直接忽略。该规则校验器的范围是预订关系，新的自由英文表述仍可能误拒。

版本 4 增加 `a dinner`、`are all booked for breakfast`、`has a lunch reservation`、`has a dinner booking` 和 `will be staying at the ... for his accommodation needs` 的解析。住宿用途后缀只允许用于住宿预订。`he/she` 只在输入涉及一个人物、紧邻的上一条已验证预订明确了人物且日期相同时解析；多人物行程、无前文、跨日或概括句之后的代词仍拒绝，不按姓名猜性别，也不按哪个地点能匹配来猜人物。新句式仍检查完整地点、否定、遗漏和额外预订。

## 版本 4 的两模型小规模重跑

目前服务器的仓库嵌套在 `/root/MemRevoke/MemRevoke`，模型与运行库在外层。已有模型和运行库可直接复用，只运行 Qwen7B FP16 与 Qwen14B Q4，不下载或运行 Mistral。在原来的 `cvpr_env` 环境执行：

```bash
cd /root/MemRevoke/MemRevoke
git -c http.version=HTTP/1.1 pull --ff-only origin main
cd MEMOREPAIR
python -c "from experiments.booking_validation import VALIDATOR; print(VALIDATOR)"

RUNTIME_DIR=/root/MemRevoke/runtime/llama-b11778-cuda12
export LD_LIBRARY_PATH="$RUNTIME_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
python -u -m experiments.full_travel \
  --profiles qwen7b-fp16 qwen14b \
  --models-dir /root/MemRevoke/models \
  --server "$RUNTIME_DIR/llama-server" \
  --tasks 2 1 15 \
  --out runs/qwen-two-models-smoke-bindings4
```

确认打印 `booking-bindings/4` 后开始实验。新目录将旧版本结果保留供比较，代码指纹不同的运行不可在同一目录续跑。这轮只修改摘要校验器，保留问答提示词、评分、检索和模型参数；检查 `comparison.json` 的发布率、版本泄漏、问答准确率及正确证据对照，并查看逐题的 `summary_validation`。

版本 4 在本地通过 73 项单元及集成测试。服务器版本 3 误拒的三份完整摘要保存于[回归样例](../tests/fixtures/booking_bindings3_rejections.json)，现在都能通过，并验证了发布或拒绝后旧版本不可见。冻结的 360 份构造摘要仍为 90 份正确样例通过、270 份带错样例拒绝。这些是有限样例上的检查，不能保证任意自然语言摘要均判对。

服务器版本 3 的历史结果：7B FP16 产物发布 5/6、纠正后 MemoRepair 回答正确 9/9；14B Q4 产物发布 4/6、回答正确 8/9。两者旧版本泄漏均为 0/9，正确证据对照分别为 9/9、7/9。14B 的任务 15 根问题在正确检索和正确证据对照中均回答 UNKNOWN，这项错误不因校验器更新而改分。版本 4 在保存文本上通过不等于新的真实发布率；摘要上线会改变检索内容，因此应重跑而非将新发布率拼接到旧问答结果。三道题已经用于开发校验规则，属于开发回归，不作为独立泛化验证。

## 双 V100 上的三个模型

服务器拉取此版本后，在 `MemRevoke/MEMOREPAIR` 下用 Bash 运行。三个模型依次使用两张 GPU。先用 `nvidia-smi --query-gpu=index,name,memory.total,memory.free --format=csv` 确认调度给本次作业的两张卡有足够的空闲显存。若集群已设置 `CUDA_VISIBLE_DEVICES`，沿用分配结果。聊天上下文为 8192，GPU 按层分配，关闭 Flash Attention，BGE 在 CPU 上运行。Qwen2.5-7B-Instruct FP16 权重约 15.24 GB，Qwen2.5-14B-Instruct Q4_K_M 约 8.99 GB，Mistral-Small-3.2-24B-Instruct-2506 Q4_K_M 约 14.33 GB。还需要上下文缓存和计算显存，以冒烟运行的实际分配为准。每次只加载一个聊天模型，建议为权重和下载缓存预留至少 50 GB 磁盘。

V100 是 Volta（sm_70）。使用带 CUDA 后端并包含 sm_70 的 Linux `llama-server`。若自行编译，可使用 llama.cpp b11778、兼容驱动和 CUDA 12.x 工具链，CMake 选项为 `-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=70`。先运行 `llama-server --list-devices` 核对两张 CUDA 设备。服务器如果提示显存不足，可在对应命令追加 `--gpu-layers 32` 从该值开始测试部分 CPU 卸载，并固定最终使用的配置。

安装与下载（下载程序按提交版本取指定分片、Mistral 文本聊天模板和 BGE；开始模型实验时逐文件校验 SHA-256）：

```bash
python -m pip install -r experiments/requirements-mem0.txt
python -m pip install huggingface_hub
python -m experiments.chat_models download
```

默认下载 `qwen7b-fp16`、`qwen14b`、`mistral24b` 到仓库顶层 `models/` 下的同名子目录。7B 下载四片官方 FP16 GGUF，14B 下载三片官方 Q4_K_M GGUF。每个文件的 SHA-256 都是必检项；清单中可选的字节大小用于快速排错。如需在共享磁盘存储，在下载和实验两条命令都加 `--models-dir /实际路径/models`。使用已安装的 `llama-server` 时可以从 PATH 查找，或在命令中显式传 `--server /实际路径/llama-server`。旧 `qwen32b` 保留为可选项，需显式指定才会下载或运行。

三个模型各跑一次开发集任务 15，确认 `run.json` 和各自的检索、回答记录齐全。随后每个模型在原始 45 个独立任务上运行一次。每次重跑指定新的输出目录。

```bash
for model in qwen7b-fp16 qwen14b mistral24b; do
  python -m experiments.mem0_pilot --chat-profile "$model" --reader-control \
    --split dev --tasks 15 --out "runs/three-models/${model}-smoke" || break
done
```

```bash
for model in qwen7b-fp16 qwen14b mistral24b; do
  python -m experiments.mem0_pilot --chat-profile "$model" --reader-control \
    --split validation --out "runs/three-models/${model}-validation45" || break
done
```

每个模型处理两种记忆系统的相同任务，摘要、Mem0 抽取及更新、最终问答均调用该聊天模型。BGE、top-3、提示词、评分和数据划分沿用原设置。各自的 `run.json` 记录模型别名、权重仓库、revision、文件哈希、GPU 设置和逐角色评分，`server.log` 可核对实际 GPU 卸载。

`--reader-control` 在每次纠正之后给同一个问答模型一份按冻结标签编写的正确行程（包含当日受影响和无关的预订），再问与真实检索组相同的问题。它独立记录在 `after/reader_control/...`，其材料和回答均不进入两个系统的存储。每个模型在 45 题上产生 540 个系统回答和 135 个正确证据对照回答。若对照也答错，阅读或答案格式就可能影响该题；若对照答对而系统答错，再查该题的存储快照和真实检索。对照答对仍不能单独确定错误原因。

旧 7B Q4 在同一 45 题和相同 `--reader-control` 配置下的运行结果，才适合用于按配置比较。单任务冒烟结果单独报告。新 7B FP16 与 14B Q4 同时改变模型规模和精度，不能单独归因于参数量；Mistral 用于跨家族复核。该比较估计模型配置敏感性。

模型出处见 [Qwen7B 官方 GGUF](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/tree/bb5d59e06d9551d752d08b292a50eb208b07ab1f)、[Qwen14B 官方 GGUF](https://huggingface.co/Qwen/Qwen2.5-14B-Instruct-GGUF/tree/b466e1f8c07172155743e8e1307507d8a4f91fbd)、[Mistral 官方模型卡](https://huggingface.co/mistralai/Mistral-Small-3.2-24B-Instruct-2506) 与 [Mistral 的 GGUF 和配套模板](https://huggingface.co/bartowski/mistralai_Mistral-Small-3.2-24B-Instruct-2506-GGUF)。
