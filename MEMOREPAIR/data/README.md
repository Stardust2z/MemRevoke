# 测试数据来源

截至 2026-11-27，找到 MemoRepair 使用的两套上游任务来源。作者逐事件选择的任务 ID、影响图、删除或纠正根、迁移内容、验证标签及随机种子配置未找到可确认的公开下载。这里单独保存公开任务，方便构造并固定后续实验。[MemoRepair 第 3 节](https://arxiv.org/html/2605.07242v1)

| 本地位置 | 已获取内容 | 上游版本 |
| --- | --- | --- |
| upstream/stabletoolbench/ | solvable_queries/test_instruction 的六份 JSON，共 765 条可解测试请求 | aa4ed9f4737ad98bd706663f01d63623c3427812 |
| upstream/memoryarena/ | 五个任务域的 data.jsonl，共 701 条记录 | da1a37c8b19280e18627ca01cf368195a5e1d92e |
| upstream/manifest.json | 每个文件的路径、实际下载地址、记录数、Git blob ID、SHA-256 | 与以上版本绑定 |

StableToolBench 是论文执行 ToolBench 的环境。获取的六组测试请求分别有 153、163、158、124、106、61 条。完整 ToolBench 平台、虚拟 API 缓存和模型权重由上游分别提供。[StableToolBench 固定版本](https://github.com/THUNLP-MT/StableToolBench/tree/aa4ed9f4737ad98bd706663f01d63623c3427812/solvable_queries/test_instruction) · [ToolBench](https://github.com/OpenBMB/ToolBench)

MemoryArena 的购物、数学、物理、旅行、搜索五组分别有 150、40、20、270、221 条。原始 JSONL 保留上游字段。此次下载通过 Hugging Face 镜像获取固定版本并核验 Git blob ID。[MemoryArena 数据](https://huggingface.co/datasets/ZexueHe/memoryarena/tree/da1a37c8b19280e18627ca01cf368195a5e1d92e) · [基准主页](https://memoryarena.github.io/)

从项目根目录运行 `python scripts/fetch_data.py` 可从官方站点恢复数据。本机若直连 Hugging Face 超时，使用 `python scripts/fetch_data.py --hf-host hf-mirror.com`。脚本会核验已有文件、解析 JSON 并写出校验清单。两套数据遵循各自上游的使用条款。
