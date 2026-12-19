Deep3 V4.0 本地服务器测试包
Python 3，无需第三方依赖。先导出旧版 CSV，再导入新版。
在终端设置环境变量 DEEPSEEK_API_KEY（不要把密钥写入 HTML）。
macOS/Linux: export DEEPSEEK_API_KEY='你的密钥'
Windows PowerShell: $env:DEEPSEEK_API_KEY='你的密钥'
运行 python server.py，浏览器打开 http://127.0.0.1:8000/
云端统计审计仅发送汇总数量，手动触发。未实现云数据库、跨设备同步或远程部署。公开部署前必须增加身份认证、HTTPS、限流与费用控制。当前仅监听本机。
