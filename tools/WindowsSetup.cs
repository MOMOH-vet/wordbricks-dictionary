// First installation only. No download, shell command, elevation or user settings.
// Build with tools/windows_setup.ps1 and the released x64 package.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading.Tasks;
using System.Windows.Forms;

internal static class WindowsSetup
{
    static readonly string live = Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), "WordBricks", "SDK");
    static readonly string python = Path.Combine(live, "runtime", "pythonw.exe");
    const string launch = "-B -X utf8 launch.py";

    static void Extract(string temp)
    {
        var assembly = Assembly.GetExecutingAssembly();
        using (var stream = assembly.GetManifestResourceStream("Desktop.zip"))
        using (var hash = SHA256.Create())
        using (var expected = new StreamReader(assembly.GetManifestResourceStream("Desktop.sha256")))
        {
            if (BitConverter.ToString(hash.ComputeHash(stream)).Replace("-", "") != expected.ReadToEnd().Trim())
                throw new InvalidDataException("Damaged download");
            stream.Position = 0;
            using (var zip = new ZipArchive(stream, ZipArchiveMode.Read))
            {
                if (zip.Entries.Count == 0 || zip.Entries.Count > 4096) throw new InvalidDataException();
                string prefix = zip.Entries[0].FullName.Split('/')[0] + "/";
                long remaining = 128L * 1024 * 1024;
                foreach (var entry in zip.Entries)
                {
                    if (!entry.FullName.StartsWith(prefix, StringComparison.Ordinal) ||
                        (remaining -= entry.Length) < 0) throw new InvalidDataException();
                    var relative = entry.FullName.Substring(prefix.Length);
                    if (relative.IndexOfAny(new char[] { ':', '\\' }) >= 0) throw new InvalidDataException();
                    foreach (var part in relative.Split('/'))
                        if (part.Length == 0 || part.EndsWith(".") || part.EndsWith(" ")) throw new InvalidDataException();
                    var file = Path.GetFullPath(Path.Combine(temp, relative));
                    if (!file.StartsWith(temp + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException();
                    Directory.CreateDirectory(Path.GetDirectoryName(file));
                    using (var output = new FileStream(file, FileMode.CreateNew, FileAccess.Write))
                    using (var input = entry.Open()) input.CopyTo(output);
                }
            }
        }
    }

    static Process Run(string folder, string executable, string arguments)
    {
        var info = new ProcessStartInfo(Path.Combine(folder, "runtime", executable), arguments) {
            WorkingDirectory = folder, CreateNoWindow = true, UseShellExecute = false
        };
        foreach (var key in new[] {"TCL_LIBRARY", "TK_LIBRARY", "TCLLIBPATH"})
            info.EnvironmentVariables.Remove(key);
        return Process.Start(info);
    }

    static void Install()
    {
        var temp = Path.Combine(Path.GetTempPath(), "wb-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try
        {
            Extract(temp);
            using (var child = Run(temp, "python.exe", "-B -X utf8 install.py"))
            {
                child.WaitForExit();
                if (child.ExitCode != 0) throw new InvalidOperationException();
            }
        }
        finally
        {
            try { Directory.Delete(temp, true); } catch (IOException) {} catch (UnauthorizedAccessException) {}
        }
    }

    static void Shortcut()
    {
        var folder = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
        if (String.IsNullOrEmpty(folder)) throw new DirectoryNotFoundException();
        var path = Path.Combine(folder, "WordBricks SDK.lnk");
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
        dynamic link = shell.CreateShortcut(path);
        if (File.Exists(path))
        {
            if ((string)link.TargetPath != python || (string)link.Arguments != launch)
                throw new IOException("Unrelated shortcut");
            return;
        }
        link.TargetPath = python;
        link.Arguments = launch;
        link.WorkingDirectory = live;
        link.Description = "WordBricks SDK";
        link.Save();
    }

    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length != 0) return 2;
        Application.EnableVisualStyles();
        bool ru = System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ru";
        int result = 1;
        using (var form = new Form {
            Text = "WordBricks", Width = 380, Height = 116, StartPosition = FormStartPosition.CenterScreen,
            ControlBox = false, FormBorderStyle = FormBorderStyle.FixedDialog
        })
        {
            form.Controls.Add(new Label { Dock = DockStyle.Fill, TextAlign = System.Drawing.ContentAlignment.MiddleCenter,
                Text = ru ? "Устанавливаем WordBricks…" : "Installing WordBricks…" });
            form.Controls.Add(new ProgressBar { Dock = DockStyle.Bottom, Style = ProgressBarStyle.Marquee });
            form.Shown += async delegate {
                try
                {
                    await Task.Run((Action)Install);
                    try { Shortcut(); }
                    catch (Exception) {
                        MessageBox.Show(form, (ru ? "Для повторного запуска откройте " : "To reopen, use ") +
                            Path.Combine(live, "Windows.cmd"), "WordBricks");
                    }
                    using (Run(live, "pythonw.exe", launch)) { }
                    result = 0;
                }
                catch (Exception)
                {
                    MessageBox.Show(form, ru ?
                        "Не удалось установить или открыть WordBricks. Выйдите из приложения через значок в трее и повторите попытку. Сохраните старую папку." :
                        "Could not install or open WordBricks. Quit from the tray and try again. Keep your existing folder.",
                        "WordBricks", MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
                finally { form.Close(); }
            };
            Application.Run(form);
        }
        return result;
    }
}
