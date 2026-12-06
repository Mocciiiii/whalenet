# 鲸网 · 本地 AI 部署面板

本地 GGUF 模型管理 + 离线 RAG 知识库 + 对话面板。全部推理在本机，服务只监听 `127.0.0.1`。

## 适用范围

本地学习研究、资料整理工具。**不适用于国家秘密信息系统**。涉密资料请使用经认定的涉密系统。

## 目录

```text
whalenet_local_panel/
├─ server.py          后端（stdlib HTTP + Chroma）
├─ static/            前端
├─ models/            放 GGUF 模型（也扫描 local_vision_model/models）
├─ documents/         放 .txt / .md 文档
├─ vectors/           Chroma 本地向量库
├─ logs/              本地日志（panel.log / llama-server.log）
├─ requirements.txt
└─ 启动面板.bat
```

## 安装与启动

1. 安装依赖（只需一次，装完可断网使用）：
   ```bash
   py -3.12 -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
   ```
2. 把 GGUF 模型放进 `models/`，或直接用已有的 `local_vision_model/models/`。
3. 双击 `启动面板.bat`，浏览器打开：`http://127.0.0.1:9100`

## 功能

- **模型管理**：列出本机 GGUF，选择后加载/卸载；支持上下文长度、温度、top_p、最大长度、线程数
- **两种运行模式（严格分开，互不混用）**：
  - **模式A · Base 基座续写**：加载官方原版 Base 预训练 GGUF（如 `Qwen2.5-1.5B-Base-Q4_K_M.gguf`，源自 `Qwen/Qwen2.5-1.5B` 静态量化、Apache-2.0，无改造）。走 llama.cpp `/completion`，**不使用对话对齐模板**，纯续写。用于私有本地文档研究、文本续写与补全。
  - **模式B · Instruct 对话**：加载 Instruct 对话模型，走 `/v1/chat/completions`，由 llama.cpp 套用模型**官方原生对话模板**，不改动模型自带的对齐逻辑。
- **知识库**：上传 `.txt/.md`，本地哈希嵌入写入 Chroma，文档与向量都在 `documents/` 和 `vectors/`
- **对话**：可开关 RAG 检索，右侧显示检索到的参考片段
- **日志**：只写 `logs/`，不上传

## RAG 模板

```text
【参考文档】
{rag_content}
【用户问题】
{user_question}
【回答】
```

模板严格按上面的纯续写格式构造：无参考文档时 `rag_content` 留空，不注入任何附加话术。

**两种模式对模板的处理不同：**

- **模式A（Base 续写）**：严格使用上面的模板作为续写 prompt，历史轮次也按同一结构拼接。停止序列只拦模板标记（防止自问自答），属于生成边界控制，不是内容过滤。
- **模式B（Instruct 对话）**：参考文档作为独立的 system 消息传入，user 消息只放用户原始问题，仍由模型官方对话模板处理。不把续写模板塞进用户消息——否则 Instruct 模型会把末尾的「【回答】」当续写引子，回显整段模板。

后端没有关键词过滤、内容审核、输出拦截、敏感词匹配或安全校验中间件——面板不替模型做任何内容判断。模式A 的输出由 Base 模型自身决定，模式B 的对齐由 Instruct 模型自身保留，本面板不修改权重、不移除对齐。

## 隐私与网络

- 面板端口 `9100`、推理端口 `8083`，全部绑定 `127.0.0.1`
- Chroma 匿名遥测已显式关闭（`anonymized_telemetry=False`）
- 无遥测、无统计、无崩溃上报、无自动更新、无联网检查
- 嵌入算法是本地哈希实现，不下载模型、不调用外部 API

## 说明

- 哈希嵌入是轻量离线方案，适合轻量检索；语义精度不如大型 embedding 模型，但完全离线、零下载
- 识图模型可在加载时填写 mmproj 路径；Qwen3-VL 命名会自动匹配同目录 mmproj
- Base 模式就是预训练模型的原生续写能力，不是任何意义上的“绕过审查开关”；加载什么权重由你决定，本面板不修改权重、不移除对齐
- 项目定位：内部**非涉密**资料的离线分析研究。若资料涉及国家秘密，请使用经认定的涉密系统，本工具不适用
