// Node-only optional host. A single, explicitly opened local worker, no
// listener, model download, remote inference, or automatic restarts.
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {resolve} from 'node:path';

export function openMlx({python,weights,onMetrics}={}) {
  if(typeof python!=='string' || !python || typeof weights!=='string' || !weights ||
    (onMetrics!==undefined && typeof onMetrics!=='function')) throw new TypeError('Expected Python and weights paths');
  const script=fileURLToPath(new URL('./scene_mlx.py',import.meta.url));
  let active=null,closed=false,buffer='';
  const worker=spawn(python,['-I','-B','-u',script,resolve(weights)],{stdio:['pipe','pipe','inherit']});
  const done=new Promise(resolve=>worker.once('close',resolve));
  function stop(error=new Error('Local MLX worker unavailable')) {
    const job=active;
    active=null;
    closed=true;
    job?.clear();
    job?.reject(error);
    if(worker.exitCode===null && !worker.killed) worker.kill();
  }
  worker.once('error',()=>stop());
  worker.once('exit',()=>stop());
  worker.stdin.on('error',()=>stop());
  worker.stdout.setEncoding('utf8');
  worker.stdout.on('data',data=>{
    buffer+=data;
    if(!active || buffer.length>160000) return stop();
    if(!buffer.includes('\n')) return;
    try {
      const {text,inputTokens,outputTokens,peakGB,reason}=JSON.parse(buffer);
      if(typeof text!=='string') throw new TypeError();
      buffer='';
      onMetrics?.({inputTokens,outputTokens,peakGB,reason});
      active.clear();
      active.resolve(text);
      active=null;
    } catch {stop();}
  });
  return {
    async generate({messages,signal}) {
      signal?.throwIfAborted();
      if(closed || active) throw new Error('Local MLX worker closed or busy');
      const line=JSON.stringify(messages)+'\n';
      if(Buffer.byteLength(line)>160000) throw new RangeError('Oversized request');
      return new Promise((resolve,reject)=>{
        const abort=()=>stop(signal.reason);
        active={resolve,reject,clear:()=>signal?.removeEventListener('abort',abort)};
        signal?.addEventListener('abort',abort,{once:true});
        worker.stdin.write(line);
      });
    },
    async close() {
      if(active) stop();
      closed=true;
      worker.stdin.end();
      await done;
    }
  };
}
