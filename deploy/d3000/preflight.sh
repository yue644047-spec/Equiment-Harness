#!/usr/bin/env bash
# ============================================================================
# 智盒 D3000 目标机预检（银河麒麟 ARM64 / 无容器）
# 用法：  bash deploy/d3000/preflight.sh
# 退出码：0 = 无 FAIL（可有 WARN）；1 = 存在 FAIL，先解决再继续
# 依据：  docs/08 §12（目标机规格）、docs/17 §2（图数据库：单二进制，无 JVM 前置）、deploy/d3000/README.md
# ============================================================================
set -u

PASS=0; FAIL=0; WARN=0
ok()   { echo "  [PASS] $*"; PASS=$((PASS + 1)); }
bad()  { echo "  [FAIL] $*"; FAIL=$((FAIL + 1)); }
warn() { echo "  [WARN] $*"; WARN=$((WARN + 1)); }

echo "=============================================================="
echo " 智盒 D3000 目标机预检 · $(date '+%Y-%m-%d %H:%M:%S')"
echo " 主机：$(hostname)   用户：$(id -un)"
echo "=============================================================="

# ---------------------------------------------------------------- 1. 架构
echo
echo "=== 1. CPU 架构（目标为 ARM64）==="
ARCH="$(uname -m)"
echo "  uname -m = $ARCH    内核 $(uname -r)"
case "$ARCH" in
  aarch64 | arm64) ok "架构为 ARM64，与 aarch64 离线包匹配" ;;
  x86_64)          warn "架构为 x86_64 —— 若这是构建机属正常；若这是目标机，请改用 x86_64 包" ;;
  *)               bad "架构为 $ARCH，既不是 ARM64 也不是 x86_64，离线包无法使用" ;;
esac

# ---------------------------------------------------------------- 2. glibc
echo
echo "=== 2. glibc（硬门槛 ≥ 2.28）==="
GLIBC="$(ldd --version 2>/dev/null | head -1 | grep -oE '[0-9]+\.[0-9]+$')"
if [ -n "$GLIBC" ]; then
  echo "  glibc = $GLIBC"
  GMAJ="${GLIBC%%.*}"; GMIN="${GLIBC##*.}"
  if [ "$GMAJ" -gt 2 ] || { [ "$GMAJ" -eq 2 ] && [ "$GMIN" -ge 28 ]; }; then
    ok "glibc ≥ 2.28（onnxruntime / bcrypt 的 wheel 可安装）"
  else
    bad "glibc $GLIBC < 2.28：onnxruntime 与 bcrypt 装不上（docs/08 §1），必须先换/升系统"
  fi
else
  warn "无法解析 glibc 版本，请手工执行： ldd --version"
fi

# ---------------------------------------------------------------- 3. 图库二进制
echo
echo "=== 3. 图数据库（自研 Rust 图库：单二进制，无 JVM 依赖）==="
GRAPH_BIN=""
for cand in "bin/graphctl" "graphctl" "$(dirname "$0")/../../bin/graphctl"; do
  if [ -x "$cand" ] && [ -f "$cand" ]; then GRAPH_BIN="$cand"; break; fi
done
if [ -n "$GRAPH_BIN" ]; then
  if "$GRAPH_BIN" --version >/dev/null 2>&1; then
    ok "graphctl 可执行：$( "$GRAPH_BIN" --version 2>&1 | head -1 )"
  else
    warn "找到 $GRAPH_BIN 但无法执行 —— 检查是否为 aarch64 产物（file $GRAPH_BIN）"
  fi
else
  warn "交付树内未找到 bin/graphctl —— 若已装到 /opt/equipment/bin 可忽略；图库缺失时图页回落 SQLite 只读图"
fi
# JDK 只是历史遗留：Neo4j 已退出交付物，装了不报错，没装也不再是 FAIL
if command -v java >/dev/null 2>&1; then
  info_java="$(java -version 2>&1 | head -1)"
  echo "  提示：检测到 java（${info_java}）——本产品已不依赖 JVM，无需为此调整"
fi

# ---------------------------------------------------------------- 4. 资源
echo
echo "=== 4. 内存与磁盘（报告规格：32GB 内存 / 2TB SSD）==="
if [ -r /proc/meminfo ]; then
  MEM_GB=$(( $(awk '/^MemTotal:/{print $2}' /proc/meminfo) / 1024 / 1024 ))
  echo "  MemTotal ≈ ${MEM_GB} GB"
  if [ "$MEM_GB" -ge 30 ]; then
    ok "内存 ${MEM_GB}GB，符合 32GB 规格"
  elif [ "$MEM_GB" -ge 14 ]; then
    warn "内存 ${MEM_GB}GB，低于报告 32GB —— vLLM + 嵌入/重排同机可能吃紧（图库已是单二进制，不再占 JVM 堆）"
  else
    bad "内存仅 ${MEM_GB}GB，不足以承载本产品全部组件"
  fi
fi
echo "  磁盘（/opt 与 /var）："
df -h /opt /var 2>/dev/null | sed 's/^/    /' || warn "df 不可用"
AVAIL_OPT="$(df -Pk /opt 2>/dev/null | awk 'NR==2{print $4}')"
if [ -n "${AVAIL_OPT:-}" ] && [ "$AVAIL_OPT" -lt 52428800 ]; then
  warn "/opt 可用空间不足 50GB，离线包与依赖树可能放不下"
fi

# ---------------------------------------------------------------- 5. 端口
echo
echo "=== 5. 端口占用（占用即冲突）==="
if command -v ss >/dev/null 2>&1;   then PORTLIST="$(ss -ltn 2>/dev/null)"
elif command -v netstat >/dev/null 2>&1; then PORTLIST="$(netstat -ltn 2>/dev/null)"
else PORTLIST=""; warn "ss / netstat 均不可用，跳过端口检查（Step 5/6 起服务时再确认）"; fi
if [ -n "$PORTLIST" ]; then
  check_port() {
    if echo "$PORTLIST" | grep -qE "[:.]$1[[:space:]]"; then
      warn "端口 $1 已被占用（$2）"
    else
      ok "端口 $1 空闲（$2）"
    fi
  }
  check_port 8095 "产品服务"
  check_port 8196 "本地重排服务"
  check_port 8000 "vLLM 对话模型"
  check_port 7710 "自研图数据库（Graph）"
  check_port 8194 "代码沙箱"
  check_port 5002 "插件守护进程"
  check_port 11434 "Ollama（若用其承载嵌入）"
fi

# ---------------------------------------------------------------- 6. 加速卡
echo
echo "=== 6. 加速卡 / 显存（报告：国产 GPGPU 32GB 显存）==="
GPU_FOUND=0
if command -v nvidia-smi >/dev/null 2>&1; then
  echo "  nvidia-smi: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null | head -1)"
  warn "检测到 NVIDIA 工具链 —— 智盒目标是国产 GPGPU，请确认实际加速卡与其驱动"
  GPU_FOUND=1
fi
for t in cnmon mx-smi ixsmi xpu-smi npu-smi brsmi; do
  if command -v "$t" >/dev/null 2>&1; then echo "  发现厂商工具：$t"; GPU_FOUND=1; fi
done
if [ -d /dev/dri ]; then
  echo "  /dev/dri: $(ls /dev/dri 2>/dev/null | tr '\n' ' ')"
  GPU_FOUND=1
fi
if [ "$GPU_FOUND" -eq 0 ]; then
  warn "未发现任何加速卡工具或设备节点 —— 需现场确认国产 GPGPU 驱动与推理栈（torch 版本依赖它）"
else
  ok "发现加速卡相关设备/工具（torch 需换成厂商适配版，见 deploy/requirements/README.md）"
fi

# ---------------------------------------------------------------- 7. Python
echo
echo "=== 7. Python（产品与四角色 venv 用）==="
PY_OK=0
for py in python3.12 python3.11 python3; do
  if command -v "$py" >/dev/null 2>&1; then
    echo "  $py -> $($py --version 2>&1)"
    case "$py" in python3.12) PY_OK=1 ;; esac
  fi
done
if [ "$PY_OK" -eq 1 ]; then
  ok "存在 python3.12（四个 venv 均基于 3.12.13 导出，版本一致最省事）"
else
  warn "未找到 python3.12；用其它 3.x 重建 venv 时，依赖清单里的版本可能需要微调"
fi

# ---------------------------------------------------------------- 8. 目录
echo
echo "=== 8. 目标目录（README §1 布局）==="
for d in /opt/equipment /opt/equipment/platform /opt/ragflow /opt/dify/api /opt/models /var/log/equipment; do
  if [ -d "$d" ]; then ok "已存在 $d"; else warn "缺失 $d（Step 1 需创建）"; fi
done

# ---------------------------------------------------------------- 汇总
echo
echo "=============================================================="
echo " 预检结束：PASS $PASS 项 / WARN $WARN 项 / FAIL $FAIL 项"
echo "=============================================================="
if [ "$FAIL" -gt 0 ]; then
  echo " 存在 FAIL：请先解决上面标注 [FAIL] 的项，再继续 README 的 Step 1。"
  exit 1
fi
echo " 无 FAIL：可按 deploy/d3000/README.md 的 Step 1 继续。"
echo " 提醒：WARN 项不代表可以忽略，尤其是 glibc、graphctl 架构与显存分配。"
exit 0
