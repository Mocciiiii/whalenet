# CPU 轻量生图（POCKET-Zimage-CPU）

给无显卡、内存约 16 GB 以上的机器用的本地文生图后端，已接入鲸网工作台。

## 文件

| 文件 | 来源 | 大小 | 许可 |
|---|---|---|---|
| `bin/sd-cli.exe` 及 dll | leejet/stable-diffusion.cpp release `master-1154-3d0df00` | 约 68 MB | MIT |
| `models/z_image_turbo-Q4_0-pocket.gguf` | FINAL-Bench/POCKET-Zimage-CPU | 3.27 GiB | Apache-2.0 |
| `models/ae.safetensors` | Comfy-Org/z_image_turbo | 320 MiB | Apache-2.0（组件许可请自行核对） |
| 文本编码器 | 复用 `../local_vision_model/models/Qwen3-4B-Q4_K_M.gguf` | 2.3 GiB | Apache-2.0 |

下载时做了 SHA256 校验（sd-cli 与官方发布一致）。

## 实测

本机（24 GB 内存 / 16 逻辑核 / 无 NVIDIA 显卡）：

```bash
./bin/sd-cli.exe \
  --diffusion-model models/z_image_turbo-Q4_0-pocket.gguf \
  --vae models/ae.safetensors \
  --llm ../local_vision_model/models/Qwen3-4B-Q4_K_M.gguf \
  -p "a red apple on a wooden table, photorealistic" \
  --cfg-scale 1.0 --steps 3 --fa --vae-tiling \
  -t 8 -H 512 -W 512 --seed 42 -o test_cpu.png
```

512×512、3 步、8 线程：约 **2 分 27 秒**，输出质量正常。
注意 `-t` 用**物理核心数**（本机 8），用满 16 逻辑线程反而更慢。

## 限制

- 不能生成准确文字（会乱码），不适合带字海报
- 分辨率越高耗时越长；CPU 推荐 512×512
- 生成期间工作台会显示进度状态，不要以为卡死

## 在工作台里用

设置 → 生图后端 → 选「CPU 轻量生图（推荐本机）」；生图页默认 512×512 / 3 步。
调用链：`/api/generate` → `server.py:generate_image_sdcpp()` → `sd-cli.exe` → `generations/`。
