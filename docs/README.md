# 鲸网 WhaleNet 官网

一套静态官网，零框架、零构建、零外部依赖。

## 页面

- `index.html`：首页（产品定位、能力、流程、模型、隐私、FAQ）
- `download.html`：下载页（桌面版、启动器、源码、系统要求、安装步骤）
- `docs.html`：文档页（快速开始、本地 API、对话/识图、生图、模型切换、安全）

## 素材

- `assets/logo.svg`：鲸网标识
- `assets/background.jpg`：首页产品预览背景
- `assets/generated-apple.png`：本地生图示例
- `assets/icon.png`：桌面应用图标
- `assets/styles.css`：全站设计 token、深浅色、响应式布局
- `assets/app.js`：主题切换、导航高亮、FAQ 折叠、复制按钮、滚动渐入、进度条、窗口视差倾斜
- 动效：滚动渐入、顶部进度条、导航收缩、Hero 漂浮、产品窗口鼠标倾斜、图片轻微视差、按钮扫光；全部原生实现，并遵循 `prefers-reduced-motion`

## 本地预览

```bash
cd whalenet_site
python -m http.server 8899
```

打开 `http://127.0.0.1:8899`。

## 关于域名

`www.whalenet` 这里是作为品牌站点结构来做的本地版本；没有注册真实域名，也没有外网部署。要上线时把整个 `whalenet_site` 目录上传到任意静态托管即可，不需要改代码。

如果要接真实下载链接，把 `download.html` 里的 `href="../local_ai_workbench/..."` 换成正式地址即可。
