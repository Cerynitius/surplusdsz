#!/usr/bin/env zsh
# surplusdsz 本地启动脚本
# 使用方法：./start.sh
# 在同一终端里，Ctrl-C 停止两个服务

set -e

REPO="$(cd "$(dirname "$0")" && pwd)"
export PATH="$HOME/.local/node/bin:$PATH"

echo "▶ surplusdsz 启动中..."
echo "  后端 → http://localhost:8000"
echo "  前端 → http://localhost:3000"
echo "  演示账号：admin@surplus.local / surplusdsz"
echo "  邀请码：WELCOME 或 WELCOME2"
echo ""

# 启动后端（后台）
cd "$REPO/backend"
.venv/bin/uvicorn app.main:app --port 8000 &
BACKEND_PID=$!

# 等后端就绪
echo "  等待后端..."
for i in $(seq 1 20); do
  if curl -sf http://localhost:8000/health > /dev/null 2>&1; then
    echo "  ✓ 后端就绪"
    break
  fi
  sleep 0.5
done

# 启动前端（前台，Ctrl-C 会同时停掉）
cd "$REPO/frontend"
trap "kill $BACKEND_PID 2>/dev/null; echo '已停止'" EXIT
npm run dev
