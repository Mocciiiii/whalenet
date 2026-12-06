# 鲸网桌面版（Electron）

已经打包成 Windows 独立程序，不需要浏览器地址栏，有独立窗口、任务栏图标和自己的菜单。

## 直接运行

双击上一级的 **`打开鲸网.bat`**，或直接运行：

```text
desktop\dist\鲸网-win32-x64\鲸网.exe
```

想放到桌面：已经生成好 **桌面上的「鲸网」快捷方式**（带鲸鱼图标），直接双击即可。
也可以用 `python make_shortcut.py` 重新生成。

## 它做了什么

1. 启动时检测 `127.0.0.1:8765` 工作台服务、`127.0.0.1:9100` 部署面板服务
2. 没有就自动用 Python 3.12 分别拉起 `local_ai_workbench\server.py` 和 `whalenet_local_panel\server.py`
3. 打开独立应用窗口加载本地工作台
4. 左侧导航的「部署面板」直接内嵌 9100 面板，不用另开程序
5. 关闭窗口时结束自己拉起的两个服务
6. 单实例：重复打开只会聚焦已有窗口

后端脚本位置写在 `desktop\paths.json`（绝对路径）。如果整个工作区文件夹被移动，改这个文件里的三个路径即可。部署面板是可选模块：Python 或 chromadb 缺失时主工作台照常使用，只是面板页显示离线。

全部请求仍然只走本机，不会调用外网 API。部署面板内的 Base/Instruct 双模式、离线 RAG 与本地日志规则不变。

## 目录说明

- `main.js`：Electron 主进程（窗口、服务拉起、单实例、外链拦截）
- `icon.ico` / `icon.png`：应用图标
- `node_modules`：依赖（Electron 45.5.0）
- `dist\鲸网-win32-x64\`：打包产物，`鲸网.exe` 是入口
- `make_icon.py`：图标生成脚本

## 重新打包

```bash
cd desktop
npm run package
```

产物会覆盖到 `dist\鲸网-win32-x64`。

## 注意

- 若从某些开发工具终端直接运行 exe，环境里可能带 `ELECTRON_RUN_AS_NODE=1`，会导致 Electron 按 Node 模式启动而失败。`打开鲸网.bat` 里已经清掉这个变量；从资源管理器双击不受影响。
- 模型、服务、历史都还是本地目录里的文件，桌面版只是外壳。
