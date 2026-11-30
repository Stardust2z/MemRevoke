# 本地 7B 模型接入

已在本机 RTX 4060 Laptop 8GB 上启动实际推理：

- 模型：官方 `Qwen/Qwen2.5-7B-Instruct-GGUF`，Q4_K_M 量化，7.61B 参数。
- 模型固定版本：`bb5d59e06d9551d752d08b292a50eb208b07ab1f`。
- 两个 GGUF 分片共 4,683,073,632 字节。保留分片，无需另占空间合并。
- 推理程序：官方 llama.cpp `b11778`，Windows x64 CUDA 12.4 便携版本。
- 监听：`127.0.0.1:8765`；上下文 4096 token，单槽；模型使用 GPU。
- 使用系统现有 Python 标准库调用本地 HTTP，无需改动全局 Python 或安装 CUDA 版 PyTorch。

这是量化部署与系统接通，**不是与论文 FP16 实验设置完全相同的复现**。未来在 V100 使用其他精度时，要作为不同配置记录。

官方来源：

- https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF
- https://github.com/ggml-org/llama.cpp/releases/tag/b11778

模型放在项目根目录 `models/Qwen2.5-7B-Instruct-GGUF/`，运行库放在 `runtime/llama-b11778-cuda12/`。两者均有 manifest。下载时校验官方模型 LFS SHA256 和 GitHub 发布资产 digest；运行库未安装到系统目录。

## 启动与停止

```powershell
Set-Location 'D:/coding/MemRevoke/provenance_trial'
& ./scripts/start_7b.ps1
```

`ExecutionPolicy Bypass` 仅作用于该新启动进程，没有修改系统持久策略。脚本后台隐藏窗口启动模型，等待健康检查通过，保存 PID 与配置到 `service/launch.json`；日志在同目录。默认端口如服务已运行则复用。

停止模型、释放显存：

```powershell
& ./scripts/stop_7b.ps1
```

停止脚本会先核对 PID 对应的可执行程序，避免停止 PID 已复用的其他进程。

## 真实调用与记忆重建

```powershell
& 'D:/Anaconda/python.exe' examples/demo_7b.py
```

演示实际调用 5 次：生成混合摘要、生成下游摘要、撤回来源后重建两条摘要、生成干净参考。每次是完整的新请求，保存实际 system/user 消息、输入内容及 ID、模型名、回复、参数和使用量。回放不会把旧污染摘要再次交给模型。

结果可查看 `runs/llm7b_verified/report.md`。本次原摘要包含外部上传地址，重建后该地址不再出现在输出；测试命令、仅测试环境可上传脱敏日志、生产日志不得外发以及缩进规则仍保留。这是一个示例观察，不是普遍成功率或语义证明。

手动使用：

```powershell
& 'D:/Anaconda/python.exe' cli.py --db YOUR_DB.sqlite derive-llm --parents MEMORY_ID_A MEMORY_ID_B
& 'D:/Anaconda/python.exe' cli.py --db YOUR_DB.sqlite rebuild --root WITHDRAWN_MEMORY_ID --llm
& 'D:/Anaconda/python.exe' cli.py --db YOUR_DB.sqlite verify --out verification.json
```

新生成文本记录配方 `llm_summary_v1`。构建器只获得本次有效输入和固定整理任务；条件不足时内容质量尚未由独立语义评估器保证。截断回复、空回复、HTTP 错误和过期读取批次都不会作为成功摘要提交。

默认模型别名为 `memrevoke-qwen2.5-7b-q4_k_m`。未来接服务器时，`--endpoint`、`--model` 可替换；服务密钥仅从环境变量 `MEMREVOKE_API_KEY` 读取，不写进请求日志。

## 重新下载或恢复安装

```powershell
& 'D:/Anaconda/python.exe' scripts/setup_7b.py
```

脚本固定模型和运行库版本，支持 `.part` 断点续传，并校验大小和 SHA256。如直连不可用，可明确指定本机已有代理，仅对该进程生效，例如：

```powershell
& 'D:/Anaconda/python.exe' scripts/setup_7b.py --proxy http://127.0.0.1:7890
```

没有改变系统代理设置。模型与运行库是数 GB 的大文件，首次下载后的正常启动完全离线。
