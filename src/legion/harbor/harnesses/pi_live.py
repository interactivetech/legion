"""Pi stdout relay; the existing Harbor filter still receives its original input.

Only normalized live records enter the bounded spool. It lives outside sessions and
workdirs and is removed after the call. No network I/O runs in the inference pipeline.
"""

import json
import shlex
from pathlib import Path


def node_command(script):
    command = ('if [ -s "${NVM_DIR:-$HOME/.nvm}/nvm.sh" ]; then '
               '. "${NVM_DIR:-$HOME/.nvm}/nvm.sh" || exit; fi; '
               f'exec node -e {shlex.quote(script)}')
    return f'bash -c {shlex.quote(command)}'


RELAY = r'''
const fs = require('node:fs'), readline = require('node:readline');
const dir = DIRECTORY;
let seq = 0, bytes = 0, files = [], failed = false, offsets = new Map();
try { fs.mkdirSync(dir, {recursive:true, mode:0o700}); } catch { failed = true; }
function emit(kind, payload) {
  if (failed) return;
  try {
    const row = JSON.stringify({seq:++seq, kind, payload}) + '\n';
    const name = dir + '/' + String(seq).padStart(12,'0');
    fs.writeFileSync(name + '.tmp', row, {mode:0o600});
    fs.renameSync(name + '.tmp', name);
    files.push([name, Buffer.byteLength(row)]); bytes += Buffer.byteLength(row);
    while (bytes > 4*1024*1024 || files.length > 2048) {
      const [old, size] = files.shift(); fs.unlinkSync(old); bytes -= size;
    }
  } catch { failed = true; process.stderr.write('Legion live relay spool failed\n'); }
}
function text(kind, value, extra={}) {
  if (typeof value !== 'string') return;
  for (let i=0;i<value.length;i+=4096) emit(kind, {...extra, text:value.slice(i,i+4096)});
}
function event(e) {
  if (e.type === 'message_start') offsets.clear();
  if (e.type === 'message_update') {
    const d = e.assistantMessageEvent || {};
    const key = String(d.contentIndex ?? 0);
    const kind = d.type === 'thinking_delta' ? 'reasoning' :
                 d.type === 'text_delta' ? 'text' :
                 d.type === 'toolcall_delta' ? 'tool_call_delta' : null;
    if (kind && typeof d.delta === 'string') {
      text(kind,d.delta,{index:d.contentIndex});
      offsets.set(key,(offsets.get(key)||0)+d.delta.length);
    } else {
      const content = e.message?.content;
      (Array.isArray(content) ? content : []).forEach((b,i) => {
        if (b.type !== 'text' && b.type !== 'thinking') return;
        const value = b.text || b.thinking || '', old = offsets.get(String(i)) || 0;
        text(b.type === 'text' ? 'text' : 'reasoning', value.slice(old), {index:i});
        offsets.set(String(i), value.length);
      });
    }
    return;
  }
  if (e.type === 'message_end') {
    const m = e.message || {};
    if (m.role === 'assistant') {
      (Array.isArray(m.content) ? m.content : []).forEach((b,i) => {
        if (b.type === 'text' || b.type === 'thinking')
          text(b.type === 'text' ? 'text' : 'reasoning',
               (b.text || b.thinking || '').slice(offsets.get(String(i))||0));
      });
      if (m.errorMessage) text('error',m.errorMessage,{stopReason:m.stopReason});
    }
    offsets.clear();
  }
  if (e.type === 'tool_execution_start')
    text('tool_call',JSON.stringify(e.args ?? {}),{name:e.toolName,id:e.toolCallId});
  if (e.type === 'tool_execution_update' || e.type === 'tool_execution_end') {
    const key = 'tool:' + e.toolCallId;
    const result = e.partialResult ?? e.result ?? {};
    const value = typeof result === 'string' ? result :
      (result.content || []).filter(b=>b.type==='text').map(b=>b.text).join('\n');
    const old = offsets.get(key) || 0;
    text('tool_result',value.length >= old ? value.slice(old) : value,
         {id:e.toolCallId, name:e.toolName, error:e.isError,
          mode:value.length < old ? 'replace' : 'delta'});
    if (e.type === 'tool_execution_end') offsets.delete(key);
    else offsets.set(key,value.length);
  }
}
emit('notice',{text:'live relay attached'});
readline.createInterface({input:process.stdin, crlfDelay:Infinity}).on('line', line => {
  try { event(JSON.parse(line)); } catch { /* diagnostics still reach Harbor */ }
  process.stdout.write(line + '\n');
});
'''


def relay_command(directory):
    return node_command(RELAY.replace('DIRECTORY', json.dumps(str(directory))))


def read_spool(directory: Path, after: int):
    rows, size = [], 0
    try:
        paths = sorted(p for p in directory.iterdir() if p.name.isdigit())
    except FileNotFoundError:
        return {'records': [], 'gap': False}
    first = int(paths[0].name) if paths else after + 1
    for path in paths:
        if int(path.name) <= after:
            continue
        try:
            raw = path.read_bytes()
        except FileNotFoundError:  # rollover raced a read
            continue
        rows.append(json.loads(raw))
        size += len(raw)
        if size >= 128 * 1024:
            break
    return {'records': rows, 'gap': first > after + 1}


def remote_read_command(directory, after):
    # Immutable, bounded record files: fetch only unseen records, never a growing log.
    return node_command(r'''
const fs=require('node:fs'), dir=DIRECTORY, after=AFTER;
let names=[]; try { names=fs.readdirSync(dir).filter(n=>/^\d+$/.test(n)).sort(); } catch {}
const rows=[]; let size=0;
for (const n of names) {
  if (Number(n)<=after) continue;
  try { const raw=fs.readFileSync(dir+'/'+n,'utf8'); rows.push(JSON.parse(raw)); size+=raw.length; }
  catch (e) { if(e.code!=='ENOENT') throw e; }
  if(size>=128*1024) break;
}
console.log(JSON.stringify({records:rows,gap:names.length>0 && Number(names[0])>after+1}));
'''.replace('DIRECTORY', json.dumps(str(directory))).replace('AFTER', str(after)))
