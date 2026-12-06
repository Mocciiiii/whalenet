# 鲸网 WhaleNet · 本地 AI 工作台

一台电脑上的本地 AI 工作台：对话、识图、生图、部署面板，以及可接入 QQ 的智能机器人「黑鲸i」。

**所有推理都在本机完成，对话不上传云端。**

---

## 功能

- 💬 **对话**：Qwen3-1.7B / 4B 文本模型，Qwen3-VL 4B / 8B 视觉模型，DeepSeek-R1-7B 推理模型（思考链实时显示）
- 🎭 **12 种人设**：傲娇小鲸鱼、温柔伴侣、知心朋友、猫娘、霸总、学者、医生、诗人、姐姐、机器人、毒舌闺蜜 + 自定义
- 🖼️ **识图**：MiniCPM-V 4.6 / Qwen3-VL
- 🎨 **生图**：CPU 轻量生图 / ComfyUI
- 🤖 **QQ 机器人**：官方 WebSocket 接入，无需公网 IP，支持私聊/群聊、常用语快回、文字小游戏
- 📋 **部署面板**：GGUF 模型管理、离线 RAG 知识库
- 📱 **局域网访问**：同一 WiFi 下手机可访问

---

## 快速开始

### 方式一：下载安装包（推荐）

到 [Releases](../../releases) 下载 `WhaleNet-Setup-1.0.0.exe`，双击安装。

安装后首次使用：
1. 到安装目录运行「下载对话模型.bat」（约 1.8 GB）
2. 双击桌面「鲸网 WhaleNet」图标
3. 首次加载模型约十几秒，显示「思考中」是正常的

### 方式二：从源码运行

```bash
# 1. 克隆仓库
git clone https://github.com/你的用户名/whalenet.git
cd whalenet

# 2. 准备 Python 3.12 + 依赖
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt

# 3. 下载模型（放到 local_vision_model/models/）
# Qwen3-1.7B-Q8_0.gguf：https://hf-mirror.com/Qwen/Qwen3-1.7B-GGUF

# 4. 启动工作台
python local_ai_workbench/server.py
```

浏览器打开 `http://127.0.0.1:8765`。

---

## QQ 机器人（可选）

1. 到 [QQ 开放平台](https://bot.qq.com/) 注册个人开发者，创建机器人，拿到 AppID 和 AppSecret
2. 在机器人管理页把你的 QQ 号加入「内部体验号码」
3. 在鲸网左侧「QQ 机器人」页填入凭证，点启动
4. 手机 QQ 加机器人好友即可聊天

**不需要公网 IP**——机器人用官方 WebSocket 主动连接腾讯服务器。

⚠️ 不要把 AppSecret 提交到 Git。配置文件 `qq_bot.json` 已在 `.gitignore` 中排除，请参照 `qq_bot.example.json` 填写。

---

## 项目结构

```
local_ai_workbench/    工作台后端 + 前端 + QQ 机器人桥接
  server.py           主服务（HTTP + 各模型后端管理）
  qq_bot.py           QQ 机器人桥接（官方 botpy SDK）
  games.py            文字游戏状态机
  personas/           12 种人设完整档案（每种约 5000 字）
  build_personas.py   人设档案生成脚本
whalenet_local_panel/  部署面板
whalenet_site/         官网静态页面
本地多模态部署方案.md   设计与部署文档
```

---

## 配置说明

| 文件 | 用途 | 是否提交 |
|---|---|---|
| `qq_bot.json` | QQ 机器人凭证 | ❌ 含密钥，勿提交 |
| `persona.json` | 当前人设 | ❌ 个人偏好 |
| `network.json` | 局域网开关 | ❌ 个人偏好 |
| `paths.json` | 本机路径 | ❌ 含个人路径 |
| `*.example.json` | 配置模板 | ✅ 可提交 |

---

## 注意事项

- 模型文件（GGUF）体积数 GB，未包含在仓库中，需自行下载
- Python 运行时和推理引擎二进制未包含在仓库中，安装包 Release 里有
- 电脑关机或工作台退出时，QQ 机器人无法回复
- 局域网模式无鉴权，只在可信网络开启

---

## 许可证

见 LICENSE 文件（如未添加，默认保留所有权利）。
