# RK3399Pro Smart Home AI

基于 RK3399Pro / NLE-AI800 的边缘 AI 智慧家居项目，包含 PyQt 触摸屏控制中心、离线语音、摄像头人脸识别、指纹门禁、环境传感器、设备控制以及手机 PWA 网关。

## 项目结构

- `app/`：应用入口和服务装配
- `services/`：语音、设备、传感器、热点和远程控制服务
- `ui/`：PyQt 页面
- `web/pwa/`：手机端 PWA
- `config/`：开发板和 Windows 演示配置
- `tools/`：热点启动、打包和诊断脚本
- `packaging/board/`：RK3399Pro 安装与启动脚本
- `drivers/`：硬件驱动适配

模型权重、运行日志、注册数据库、人脸样本、录音缓存和 `dist/` 构建结果不纳入 Git。安装或打包前，请按设备环境准备 ASR、TTS 和可选 LLM 模型。

## RK3399Pro 开发板

项目默认使用 Debian 10、Python 3 和 `wlan0` 无线网卡。安装打包内容后：

```bash
sudo ./packaging/board/install.sh
smarthome-ai
```

开发板配置会自动启动 `SmartHome` 热点：

- SSID：`SmartHome`
- 密码：`12345678`
- PWA：`http://10.42.0.1:8000`
- PWA 访问口令：`nle`

如果只需要手动打开热点：

```bash
sudo bash tools/start_smart_home_hotspot.sh
```

## 本地检查

```bash
python3 -m py_compile run.py app/*.py common/*.py config/*.py drivers/*.py services/*.py ui/*.py tools/*.py
```

真实硬件运行需要对应的摄像头、USB 音频、指纹模块、串口传感器、NetworkManager，以及开发板上的模型文件和 Python 系统依赖。

## Windows 演示

Windows 演示使用 `config/config.windows.yaml`，默认关闭真实硬件语音和热点功能。可使用 `packaging/windows/run_windows_demo.bat` 启动演示版本，或用 `tools/build_software_package.py` 生成发行包。

## 许可

本仓库用于计算机设计大赛项目的源码归档与部署复现。第三方模型、库和素材仍受其各自许可约束。
