// Explicit desktop authoring only. No processes in mobile/WebGL builds.
// Both paths come from the local developer, never from a chapter or translation.
#if UNITY_EDITOR || UNITY_STANDALONE || !UNITY_5_3_OR_NEWER
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace WordBricksConnect {
    public sealed class DesktopTranslator : IDisposable {
        readonly string node, folder;
        readonly SemaphoreSlim gate=new SemaphoreSlim(1,1);
        readonly HashSet<string> failed=new HashSet<string>();
        readonly object lifecycle=new object();
        readonly UTF8Encoding utf8=new UTF8Encoding(false,true);
        Process worker;
        bool closed;
        public LocalTranslator Client { get; private set; }
        public string SettingsJson { get { return File.ReadAllText(Path.Combine(folder,"settings.json")); } }

        public DesktopTranslator(string nodeExecutable,string engineDirectory) {
            if (!Path.IsPathRooted(nodeExecutable) || !Path.IsPathRooted(engineDirectory) ||
                !File.Exists(nodeExecutable) || !File.Exists(Path.Combine(engineDirectory,"worker.mjs")))
                throw new ArgumentException("Expected absolute paths to Node and a prepared WordBricks engine");
            node=Path.GetFullPath(nodeExecutable);
            folder=Path.GetFullPath(engineDirectory);
            Client=new LocalTranslator {Model=Infer};
        }

        Process Open() {
            lock(lifecycle) {
                if (closed) throw new ObjectDisposedException("DesktopTranslator");
                if (worker!=null && !worker.HasExited) return worker;
                Stop();
                var info=new ProcessStartInfo(node,"./worker.mjs") {
                    WorkingDirectory=folder,UseShellExecute=false,CreateNoWindow=true,
                    RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true
                };
                info.EnvironmentVariables.Remove("NODE_OPTIONS");
                info.EnvironmentVariables.Remove("NODE_PATH");
                worker=Process.Start(info);
                worker.BeginErrorReadLine();
                return worker;
            }
        }

        async Task<string> Infer(string text,string from,string to,string context) {
            var pair=LocalTranslator.Pair(from,to);
            if (pair==null || pair.modelBytes==0 || text.Length>8192 || from.Length!=2 || to.Length!=2)
                return null;
            await gate.WaitAsync().ConfigureAwait(false);
            try {
                if (failed.Contains(from+to)) return null;
                var child=Open();
                string line=from+"\t"+to+"\t"+Convert.ToBase64String(utf8.GetBytes(text));
                var exchange=Exchange(child,line);
                using (var timer=new CancellationTokenSource()) {
                    if (await Task.WhenAny(exchange,Task.Delay(30000,timer.Token)).ConfigureAwait(false)!=exchange)
                        throw new TimeoutException();
                    timer.Cancel();
                }
                var answer=await exchange.ConfigureAwait(false);
                if (answer==null) throw new EndOfStreamException();
                return answer=="-" ? null : utf8.GetString(Convert.FromBase64String(answer));
            } catch (Exception) {
                // Do not respawn a broken runtime for each line in a chapter.
                failed.Add(from+to);
                lock(lifecycle) Stop();
                return null;
            } finally { gate.Release(); }
        }
        static async Task<string> Exchange(Process child,string line) {
            await child.StandardInput.WriteLineAsync(line).ConfigureAwait(false);
            await child.StandardInput.FlushAsync().ConfigureAwait(false);
            return await child.StandardOutput.ReadLineAsync().ConfigureAwait(false);
        }

        void Stop() {
            if (worker==null) return;
            try {
                if (!worker.HasExited) worker.Kill();
            } catch (InvalidOperationException) { /* Already exited. */ }
            finally { worker.Dispose(); worker=null; }
        }
        public void Dispose() {
            lock(lifecycle) { closed=true; Stop(); }
        }
    }
}
#endif
