# 270 道旅行源题的三模型纠正实验

从仓库的 `MEMOREPAIR` 目录执行。三个模型顺序使用同一对 V100：Qwen2.5-7B-Instruct FP16（不做低比特量化）、Qwen2.5-14B-Instruct Q4_K_M、Mistral-Small-3.2-24B-Instruct Q4_K_M。每个模型各跑原生 Mem0、MemoRepair 及纠正后的金标准阅读对照。两套系统共享 BGE 检索模型与问答提示，沿用 45 题实验的 Top-3、问答评分方法和根定位方式。三个模型均使用同一版本的预订关系校验器。

```bash
cd ~/MemRevoke/MEMOREPAIR
python -m pip install -r experiments/requirements-mem0.txt huggingface_hub
python -m experiments.full_travel --plan
python -m experiments.chat_models download
llama-server --list-devices
python -u -m experiments.full_travel --out runs/full270-three-models
```

需要支持 CUDA 和 V100 的 llama.cpp（sm_70）；编译和显存设置见[服务器配置说明](server_validation.md)。二进制不在 PATH 时，在运行命令后加 `--server /actual/path/to/llama-server`。模型目录可通过 `--models-dir` 指定，下载和实验使用同一目录。默认尝试 99 层 GPU 卸载；需要降低时可用 `--gpu-layers 32` 并使用新的输出目录。

服务器第一次配置可先执行 `python -m experiments.full_travel --tasks 2 1 15 --out runs/full270-three-models-smoke`。三题分别覆盖无同行、一跳、两跳。完整运行去掉 `--tasks` 并使用独立输出目录。长任务可在 tmux 会话里启动。

默认下载与运行顺序均为 `qwen7b-fp16 qwen14b mistral24b`。下载或全量运行命令可加 `--profiles qwen7b-fp16` 只处理一个模型，或指定多个模型。`qwen32b` 保留为可选配置。改变列表后使用新的输出目录，防止与旧实验混合。7B FP16 与 14B Q4 的差异包含规模和精度，不能视为纯参数量对照。

## 数据和分母

冻结清单从固定版本 MemoryArena 的 270 条旅行源记录各派生一个纠正事件。输入为相关行程片段，替换地点为注入的实验标签。源任务编号覆盖 1–270。此前验证的 45 个事件沿用原标注；开发集 10 题沿用其可执行同行链及 7B 问答协议使用的同日对照。其余 215 题使用原有预订、同日独立对照以及本次生成的依赖摘要。源题中更复杂的要求超出当前规则的覆盖范围。原始旅行规划任务的官方答题得分需另行测量。

| 同行链长度 | 事件 | 每个阶段每套系统的问题 |
| --- | ---: | --- |
| 0 | 215 | 主预订、无关对照 |
| 1 | 50 | 主预订、一名同行者、无关对照 |
| 2 | 5 | 主预订、两名同行者、无关对照 |

每模型共 600 个问题位置。两个系统各答纠正前后两次，另做一次纠正后的阅读对照，总共 3000 条回答。三个模型合计 9000 条；摘要与 Mem0 写入的模型调用另计。每模型 MemoRepair 版本级 Leak 的分母为 600 个旧版本（270 个根、60 个同行者版本、270 个旧摘要），Rep. 的分母为 330 个可重新发布的后代。问答用途和版本用途各自单独计数。全体 270 题含此前开发集和验证集，报告中分别列出 `dev`、`validation`、`additional`，以及同行链长度各组。

## 输出与恢复

同一输出目录重跑同一命令，会核对配置和模型设置，逐题检查已经落盘的完整答案，从缺失题继续。已完成的任务只计一次，每次续跑使用新的 Mem0 状态目录。模型异常和中断留下的部分文件可在各 `attempt-*` 目录中查看；若还有缺题，命令返回非零状态。Mem0 遇到已知的非字符串事实写入异常时，保留失败记录并从实际存储继续评测。

每个模型的 `metrics.json` 包含已完成题号的文件索引、缺题、按组分子分母和百分比。总表在 `runs/full270-three-models/comparison.json`。正式比较要求 `complete=true` 且三个模型各自 `completed=270`。每题保存原始写入、修复结果、版本快照、Top-3、回答和阅读对照。分母为零的子组显示 `null`。

- `memorepair/version_leak` 对照冻结根、同行者及摘要的旧版本与纠正后可见集合。
- `old_named_records_retained` 统计纠正前提到旧地点且在纠正后仍保留原 ID、原文的记录比例；Mem0 的完整版本级联分母不可观测。
- `contexts_with_old_name` 和 `answers_with_old_name` 分别检查检索上下文和回答中出现的旧地点名。`stale` 沿用问答评分器，只把受影响问题中匹配旧地点的回答判旧；`affected` 组排除无关对照。
- `memorepair/republication` 统计通过当前校验并重新发布的同行者记录与摘要。摘要发布前逐条核对人物、日期、活动和完整地点。无法验证的表述也会被拒绝，可在每题的 `summary_validation.errors` 查看原因。校验器计入断点续跑的版本指纹，升级后请从新的输出目录运行。
