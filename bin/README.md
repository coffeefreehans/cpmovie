# FFmpeg Binaries

由于 GitHub 单文件限制不能超过 100MB，`ffmpeg.exe` 与 `ffprobe.exe` 已在 `.gitignore` 中排除。

### 说明
- **独立运行版（.exe）**：已将 ffmpeg 内置打包，无需额外下载。
- **源码运行模式**：
  - 可以将 Windows 64位的 `ffmpeg.exe` 和 `ffprobe.exe` 放入当前 `bin/` 目录下；
  - 或者直接安装 FFmpeg 并将其加入系统环境变量 `PATH`，程序会自动探测识别。
