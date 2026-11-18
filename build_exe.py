def sync_ctk_assets(dist_dir):
    import customtkinter
    ctk_src = os.path.join(os.path.dirname(customtkinter.__file__), "assets")
    if os.path.exists(ctk_src):
        targets = [
            os.path.join(dist_dir, "_internal", "customtkinter", "assets"),
            os.path.join(dist_dir, "customtkinter", "assets")
        ]
        for target in targets:
            try:
                os.makedirs(target, exist_ok=True)
                for root, dirs, files in os.walk(ctk_src):
                    rel = os.path.relpath(root, ctk_src)
                    dest_folder = os.path.join(target, rel)
                    os.makedirs(dest_folder, exist_ok=True)
                    for f in files:
                        shutil.copy2(os.path.join(root, f), os.path.join(dest_folder, f))
                print(f"[OK] 已同步 CustomTkinter 主题资产到: {target}")
            except Exception as e:
                print(f"[WARN] 同步主题资产出现异常: {e}")

import os
import sys
import subprocess
import zipfile
import shutil

def create_readme(dist_dir):
    readme_content = """============================================================
CPMovie Studio - 短剧出海下载与长片工坊 v2.2
============================================================

【运行说明】
1. 双击运行当前目录下的 "CPMovie.exe" 即可启动程序。
2. 首次启动会自动初始化本地 AI 抠图模型与多线程下载队列。
3. 如果被 Windows Defender 或杀毒软件提示，请点击“更多信息 -> 仍要运行”。

【核心功能模块】
1. 📚 红果短剧片库：直连红果官方片库与热播榜单，支持 24 大题材全网分类、官方高清竖版海报、智能剧名与链接秒级直达、批量选集入库。
2. 📥 任务下载管理：多线程并发下载、实时网速监控、集数进度仪表盘、断点续传与失败重试。
3. 🎬 长片视频拼接：无损秒级拼接超长电影、字幕保留、AI 消除背景音乐、16:9 毛玻璃影院画中画模式、时序微帧软光交织、YouTube/TikTok 出海深度防重与版权避风港预检。
4. 🛡️ 防重体检打分：多模态声学指纹 (AcoustID) 残留率与视觉时域感知汉明距离本地量化诊断，一键给出安全避风港指数。
5. ♪ 背景音乐处理：支持单集或整剧文件夹批量排队处理；AI 深度分离人声消除伴奏，或替换为无版权配乐（支持断点跳过、循环淡入淡出、响度标准化）。
6. 🎨 工业化封面工坊：一键生成 1280x720 工业级爆款封面，支持本地 AI 深度学习人物自动抠图与剧名自适应提示词。
7. 📝 视频文案资料包：专为 YouTube 出海打造的全套发布套件，含中英双语爆款标题、剧情简介、防下架版权声明与官方标签。
8. ⚙️ 引擎与系统设置：支持配置并发线程数、AI 密钥、分离模型检测、默认下载目录与导出目录。

【系统要求】
- 操作系统：Windows 10 / Windows 11 (64位)
- 运行环境：完全独立绿色免安装，无需安装 Python 或额外环境
============================================================
"""
    readme_path = os.path.join(dist_dir, "使用说明.txt")
    with open(readme_path, "w", encoding="utf-8") as f:
        f.write(readme_content)
    print(f"[OK] 已生成使用说明: {readme_path}")

def zip_dist(dist_dir, output_zip):
    print(f"\n=== 正在将发布目录打包为独立压缩分发包: {os.path.basename(output_zip)} ===")
    if os.path.exists(output_zip):
        try:
            os.remove(output_zip)
        except Exception:
            pass

    with zipfile.ZipFile(output_zip, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(dist_dir):
            for file in files:
                full_path = os.path.join(root, file)
                rel_path = os.path.relpath(full_path, os.path.dirname(dist_dir))
                zipf.write(full_path, rel_path)
    size_mb = os.path.getsize(output_zip) / (1024 * 1024)
    print(f"[SUCCESS] 压缩分发包生成完毕！大小: {size_mb:.2f} MB")

def build():
    print("=== 开始为 CPMovie 构建独立桌面可执行程序 (.exe) ===")
    base_dir = os.path.dirname(os.path.abspath(__file__))
    os.chdir(base_dir)

    # 如果有正在运行的旧进程，先安全终止以避免 WinError 5 文件锁定
    import time
    os.system("taskkill /f /t /im CPMovie.exe >nul 2>&1")
    os.system('powershell -Command "Get-Process CPMovie -ErrorAction SilentlyContinue | Stop-Process -Force" >nul 2>&1')
    time.sleep(1)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "CPMovie.spec",
        "--noconfirm",
        "--clean"
    ]
    print("执行命令:", " ".join(cmd))
    res = subprocess.run(cmd)
    if res.returncode == 0:
        cpmovie_dir = os.path.join(base_dir, "dist", "CPMovie")
        create_readme(cpmovie_dir)
        sync_ctk_assets(cpmovie_dir)
        zip_path_v20 = os.path.join(base_dir, "dist", "CPMovie_v2.0_Windows_x64.zip")
        zip_path_v21 = os.path.join(base_dir, "dist", "CPMovie_v2.1_Windows_x64.zip")
        zip_path_v22 = os.path.join(base_dir, "dist", "CPMovie_v2.2_Windows_x64.zip")
        zip_dist(cpmovie_dir, zip_path_v22)
        shutil.copyfile(zip_path_v22, zip_path_v21)
        shutil.copyfile(zip_path_v22, zip_path_v20)
        print("\n[SUCCESS] 全部打包流程圆满完成！")
        print(f"  * 绿色运行目录: dist/CPMovie/CPMovie.exe")
        print(f"  * 分发压缩包:   dist/CPMovie_v2.2_Windows_x64.zip")
        print(f"  * 分发压缩包:   dist/CPMovie_v2.0_Windows_x64.zip")
    else:
        print("\n[FAILED] 打包失败，请检查上方日志。")

if __name__ == "__main__":
    build()
