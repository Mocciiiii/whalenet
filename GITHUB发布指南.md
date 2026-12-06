# 鲸网 WhaleNet · GitHub 发布指南

本地仓库已经准备好了：**115 个文件、20.5 MB、1 个初始提交**，敏感信息（QQ AppSecret、个人路径）已排除。

现在只差两步：在 GitHub 建仓库 → 本地 push。

---

## 第一步：在 GitHub 网页创建仓库

1. 打开 <https://github.com/new>，登录你的账号
2. 填写：
   - **Repository name**：`whalenet`（或你喜欢的名字）
   - **Description**：`本地 AI 工作台：对话、识图、生图、QQ 机器人，推理全在本机`
   - **选 Public**（公开）或 **Private**（私有）
   - ⚠️ **不要**勾选 "Add a README file"（本地已经有了）
   - ⚠️ **不要**勾选 "Add .gitignore"（本地已经有了）
   - ⚠️ **不要**勾选 "Initialize with a license"（先不加）
3. 点 **Create repository**

---

## 第二步：本地推送

建好后，GitHub 会显示一段命令。在项目目录执行（把 `你的用户名` 换成你的）：

```bash
cd "C:\Users\猫砂起司\WorkBuddy\2026-11-29-14-37-26"

git remote add origin https://github.com/你的用户名/whalenet.git
git branch -M main
git push -u origin main
```

首次 push 会弹出 GitHub 登录窗口（或要求 Personal Access Token），按提示登录即可。

推送成功后刷新 GitHub 页面，就能看到代码了。

---

## 第三步：上传安装包到 Release（307 MB 那个）

GitHub 仓库单文件上限 100 MB，安装包 307 MB 不能直接放进仓库，要作为 **Release 附件**上传（上限 2 GB）。

1. 在 GitHub 仓库页面，右侧点 **Releases** → **Create a new release**
2. 填写：
   - **Tag**：`v1.0.0`（点 "Create new tag"）
   - **Release title**：`鲸网 WhaleNet v1.0.0`
   - **Description**：写更新说明，比如"首个公开版本，含 QQ 机器人黑鲸i"
3. 页面下方 **Attach binaries** 区域，把安装包拖进去：
   - 文件位置：`whalenet_site\downloads\WhaleNet-Setup-1.0.0.exe`（307 MB）
4. 点 **Publish release**

发布后，安装包下载地址形如：
`https://github.com/你的用户名/whalenet/releases/download/v1.0.0/WhaleNet-Setup-1.0.0.exe`

---

## 安全检查（已完成）

推送前我已经确认：

- ✅ QQ AppSecret **未**进入任何提交
- ✅ 个人 Windows 路径/用户名 **未**进入提交
- ✅ Python 运行时（446 MB）、推理引擎（194 MB）、模型文件、安装包 **未**进仓库
- ✅ 日志文件、游戏状态、个人配置 **未**进仓库
- ✅ 提供了 `*.example.json` 配置模板供别人参考

**注意**：`qq_bot.json` 里是你真实的 AppID/Secret，本地保留着（机器人还能用），但被 `.gitignore` 排除，不会上传。如果以后要更新这个配置，Git 不会追踪它。

---

## 常见问题

**Q：push 时提示 "Authentication failed"？**
A：GitHub 从 2021 年起不让用密码，要用 Personal Access Token：
GitHub → Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate new token，勾选 `repo` 权限，生成后把 token 当密码用。

**Q：中文文件名乱码？**
A：不影响使用，GitHub 网页显示 UTF-8 正常。

**Q：以后改了代码怎么更新？**
A：
```bash
git add -A
git commit -m "说明这次改了什么"
git push
```

---

## 建议的仓库设置（可选）

建好仓库后可以加：
- **About** 描述和 topics：`ai`、`local-llm`、`qq-bot`、`offline`
- **README** 已有，GitHub 会自动显示在首页
- 如果希望别人提问题，在 Settings → Features 勾选 **Issues**
