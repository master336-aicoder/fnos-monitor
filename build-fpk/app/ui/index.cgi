#!/bin/bash
# fnOS 同源反向代理：把 /cgi/ThirdParty/fnos-monitor/index.cgi/ 后面的路径
# 原样转发到本机 Flask 服务（http://127.0.0.1:<port>），使应用在 IP 与 HTTPS
# 域名下都与飞牛 Web 同源，彻底避开混合内容导致的 iframe 空白页。
# 参考：https://club.fnnas.com/forum.php?mod=viewthread&tid=59220
exec 2>/dev/null

cgi_name="index.cgi"

# CGI 中拿不到 TRIM_* 环境变量，故从持久化文件读取端口，读不到则回退到 manifest 的 8686。
PORT_FILE="/var/apps/fnos-monitor/target/ui/port.conf"
target_port="8686"
if [ -r "$PORT_FILE" ]; then
  . "$PORT_FILE" 2>/dev/null
  case "${fnos_monitor_port:-}" in
    ''|*[!0-9]*) target_port="8686" ;;
    *) target_port="$fnos_monitor_port" ;;
  esac
fi
target_url="http://127.0.0.1:${target_port}"

if [[ "$REQUEST_URI" == *"$cgi_name"* ]]; then
  after_proxy="${REQUEST_URI#*$cgi_name}"
  if [[ "$after_proxy" == *"?"* ]]; then
    target_path=$(echo "$after_proxy" | cut -d'?' -f1)
    target_query=$(echo "$after_proxy" | cut -d'?' -f2-)
  else
    target_path="$after_proxy"
    target_query=""
  fi
else
  target_path=""
  target_query="$QUERY_STRING"
fi

if [ -z "$target_path" ]; then
  target_path="/"
fi

target_url="$target_url$target_path"
if [ -n "$target_query" ]; then
  target_url="$target_url?$target_query"
fi

curl_args=(-s -S --include -X "$REQUEST_METHOD")
if [ -n "${HTTP_COOKIE:-}" ]; then
  curl_args+=(-H "Cookie: $HTTP_COOKIE")
fi
if [ -n "${CONTENT_TYPE:-}" ]; then
  curl_args+=(-H "Content-Type: $CONTENT_TYPE")
fi
curl_args+=("$target_url")

# 注意：编辑服务器用的是 PUT，删除用的是 DELETE。必须把带请求体的方法
# （POST/PUT/PATCH）的 stdin 一起转发，否则 Flask 收到空 body，编辑不会生效。
case "$REQUEST_METHOD" in
  POST|PUT|PATCH)
    exec cat | curl "${curl_args[@]}" --data-binary @- | sed -e '/^HTTP\/1.1 100/,/^\r\?$/d'
    ;;
  *)
    exec curl "${curl_args[@]}" | sed -e '/^HTTP\/1.1 100/,/^\r\?$/d'
    ;;
esac
