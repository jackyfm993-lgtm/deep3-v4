import os,json,urllib.request,urllib.error,base64,hmac,time,threading
from collections import deque
lock=threading.Lock()
calls=deque()
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
class Handler(BaseHTTPRequestHandler):
 def reply(self,status,data):
  b=json.dumps(data,ensure_ascii=False).encode(); self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def authorized(self):
  expected="Basic "+base64.b64encode(("deep3:"+os.environ["APP_PASSWORD"]).encode()).decode()
  if hmac.compare_digest(self.headers.get("Authorization", "").encode(),expected.encode()):return True
  self.send_response(401);self.send_header("WWW-Authenticate",'Basic realm="Deep3"');self.send_header("Content-Length","0");self.end_headers();return False
 def do_HEAD(self):
  self.send_response(200 if self.path=='/' else 404);self.send_header('Content-Length','0');self.end_headers()
 def do_GET(self):
  if not self.authorized():return
  if self.path!='/':return self.reply(404,{'error':'Not found'})
  b=Path(__file__).with_name('index.html').read_bytes();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def do_POST(self):
  if not self.authorized():return
  if self.path!='/api/audit':return self.reply(404,{'error':'Not found'})
  try:
   n=int(self.headers.get('Content-Length','0')); assert 0<n<4096
   d=json.loads(self.rfile.read(n));s=d['summary'];model=d['model'];assert model in ('deepseek-flash','deepseek-v4-pro');assert set(s)=={'total','banker','player','tie'};assert all(type(v)==int and 0<=v<=10000000 for v in s.values())
  except Exception:return self.reply(400,{'error':'无效数据'})
  key=os.environ.get('DEEPSEEK_API_KEY');
  if not key:return self.reply(503,{'error':'服务器尚未配置 API Key'})
  with lock:
   now=time.monotonic()
   while calls and now-calls[0]>86400:calls.popleft()
   if len(calls)>=5:return self.reply(429,{"error":"每24小时最多5次云端分析（重启后重置）"})
   calls.append(now)
  payload={'model':model,'messages':[{'role':'system','content':'用中文审计历史汇总数据的一致性、样本量和统计局限。不要预测下一局、提供下注建议或声称存在盈利优势。'},{'role':'user','content':json.dumps(s)}],'max_tokens':1200,'thinking':{'type':'disabled'}}
  try:
   req=urllib.request.Request('https://api.deepseek.com/chat/completions',data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'});r=json.load(urllib.request.urlopen(req,timeout=35));self.reply(200,{'report':r['choices'][0]['message']['content'],'usage':r.get('usage',{})})
  except urllib.error.HTTPError as e:self.reply(502,{'error':'DeepSeek HTTP '+str(e.code)+'；请检查账户或模型配置'})
  except Exception:self.reply(502,{'error':'DeepSeek 请求失败，请检查网络或响应格式'})
if __name__=='__main__':
 if not os.environ.get('APP_PASSWORD'):raise SystemExit('APP_PASSWORD required')
 ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','8000'))),Handler).serve_forever()
