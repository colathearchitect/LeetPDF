// SPDX-FileCopyrightText: 2026 colathearchitect
// SPDX-License-Identifier: AGPL-3.0-or-later
// LeetPDF.exe, fisierul unic de descarcat: are in el tot programul. La prima pornire il aseaza in
// %LOCALAPPDATA%\Programs\LeetPDF si pune scurtaturi pe desktop si in Start; apoi doar il porneste.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

static class Single
{
    const string Stamp = "installed.txt";   // amprenta pachetului, versiunea, apoi scurtaturile create

    static string Quote(string a)
    {
        string tail = new string('\\', a.Length - a.TrimEnd('\\').Length);   // o cale terminata in \ ar anula ghilimelele
        return "\"" + a + tail + "\"";
    }

    static Stream Open(string name) { return Assembly.GetExecutingAssembly().GetManifestResourceStream(name); }

    static string Take(List<string> a, string key)
    {
        int i = a.IndexOf(key);
        if (i < 0 || i + 1 >= a.Count) return null;
        string v = a[i + 1];
        a.RemoveRange(i, 2);
        return v;
    }

    static string[] Installed(string dir)
    {
        string f = Path.Combine(dir, Stamp);
        return File.Exists(f) && File.Exists(Path.Combine(dir, "LeetPDF.exe")) ? File.ReadAllLines(f) : new string[0];
    }

    [STAThread]
    static int Main(string[] argv)
    {
        var args = argv.ToList();
        // --folder si --shortcuts: alt loc de instalare (folosite si de teste)
        string folder = Take(args, "--folder"), links = Take(args, "--shortcuts");
        string dir = folder != null ? Path.GetFullPath(folder)
            : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\LeetPDF");
        var places = links != null ? new[] { links } : folder != null ? new string[0] : new[] {
            Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), Environment.GetFolderPath(Environment.SpecialFolder.Programs) };
        Application.EnableVisualStyles();
        try
        {
            using (var one = new Mutex(false, "LeetPDF-unpack"))   // doua dublu-clicuri nu despacheteaza de doua ori
            {
                try { one.WaitOne(); } catch (AbandonedMutexException) { }
                try
                {
                    string id = new StreamReader(Open("id")).ReadToEnd().Trim();
                    Version mine = Assembly.GetExecutingAssembly().GetName().Version, there;
                    string[] old = Installed(dir);
                    bool newer = old.Length > 1 && Version.TryParse(old[1], out there) && there > mine;   // un fisier vechi nu strica versiunea noua
                    if (!newer && (old.Length == 0 || old[0] != id)) Unpack(dir, id, mine.ToString(), old, places);
                }
                finally { one.ReleaseMutex(); }
            }
            Process.Start(new ProcessStartInfo(Path.Combine(dir, "LeetPDF.exe"), string.Join(" ", args.Select(Quote))) { UseShellExecute = false });
            return 0;
        }
        catch (Exception e)
        {
            MessageBox.Show("LeetPDF could not start.\n\n" + e.Message, "LeetPDF", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    static void Unpack(string dir, string id, string version, string[] old, string[] places)
    {
        if (Directory.Exists(dir) && old.Length == 0 && Directory.EnumerateFileSystemEntries(dir).Any())
            throw new IOException("This folder already has other files in it:\n" + dir);
        const string Busy = "LeetPDF is open. Close it, then open this file again to update it.";
        if (Running(dir)) throw new IOException(Busy);
        string fresh = dir + ".new", gone = dir + ".old";
        foreach (string d in new[] { fresh, gone }) if (Directory.Exists(d)) Directory.Delete(d, true);
        Exception error = null;
        using (var w = new Wait())
        {
            var t = new Thread(() =>
            {
                try { Extract(fresh, w); } catch (Exception e) { error = e; }
                w.Finish();
            });
            w.Shown += (o, e) => t.Start();
            Application.Run(w);
            t.Join();
        }
        if (error != null) { try { Directory.Delete(fresh, true); } catch (IOException) { } throw error; }
        if (Directory.Exists(dir))
        {
            try { if (Running(dir)) throw new IOException(); Directory.Move(dir, gone); }
            catch (IOException) { Directory.Delete(fresh, true); throw new IOException(Busy); }
        }
        var lines = new List<string> { id, version };
        foreach (string p in places)
        {
            string link = Path.Combine(p, "LeetPDF.lnk");
            // la actualizare nu punem la loc o scurtatura stearsa de utilizator
            if (old.Length == 0 || File.Exists(link)) { try { Shortcut(link, fresh, dir); lines.Add(link); } catch (Exception) { } }
        }
        File.WriteAllLines(Path.Combine(fresh, Stamp), lines);
        Directory.Move(fresh, dir);
        try { if (Directory.Exists(gone)) Directory.Delete(gone, true); } catch (Exception) { }
    }

    // Windows lasa folderul sa fie mutat si cu programul pornit din el, deci intrebam noi
    static bool Running(string dir)
    {
        foreach (string name in new[] { "LeetPDF", "leetpdf-cli" })
            foreach (var p in Process.GetProcessesByName(name))
                try { if (p.MainModule.FileName.StartsWith(dir + "\\", StringComparison.OrdinalIgnoreCase)) return true; }
                catch (Exception) { }   // tocmai s-a inchis sau e al altui utilizator
        return false;
    }

    static void Extract(string to, Wait w)
    {
        using (var z = new ZipArchive(Open("app"), ZipArchiveMode.Read))
        {
            long total = z.Entries.Sum(e => e.Length), done = 0;
            var buf = new byte[1 << 20];
            foreach (var e in z.Entries)
            {
                string f = Path.Combine(to, e.FullName.Substring("LeetPDF/".Length).Replace('/', '\\'));
                Directory.CreateDirectory(Path.GetDirectoryName(f));
                using (var a = e.Open())
                using (var b = File.Create(f))
                    for (int n; (n = a.Read(buf, 0, buf.Length)) > 0; ) { b.Write(buf, 0, n); done += n; w.Step((int)(done * 1000 / total)); }
            }
        }
    }

    static void Shortcut(string link, string icon, string dir)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(link));
        Type t = Type.GetTypeFromProgID("WScript.Shell");
        object shell = Activator.CreateInstance(t);
        object s = t.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { link });
        Action<string, string> set = (k, v) => s.GetType().InvokeMember(k, BindingFlags.SetProperty, null, s, new object[] { v });
        set("TargetPath", Path.Combine(dir, "LeetPDF.exe"));
        set("WorkingDirectory", dir);
        set("Description", "Free, offline PDF viewer, editor and toolbox");
        s.GetType().InvokeMember("Save", BindingFlags.InvokeMethod, null, s, null);
    }
}

class Wait : Form
{
    readonly ProgressBar bar = new ProgressBar { Maximum = 1000, Style = ProgressBarStyle.Continuous };
    bool finished;

    public Wait()
    {
        Text = "LeetPDF";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(420, 118);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = MinimizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        Font = new Font("Segoe UI", 10);
        BackColor = Color.White;
        Controls.Add(new Label { Text = "Getting LeetPDF ready. This happens only once.", AutoSize = true, Location = new Point(24, 24) });
        bar.SetBounds(24, 62, 372, 18);
        Controls.Add(bar);
        FormClosing += (o, e) => { if (!finished && e.CloseReason == CloseReason.UserClosing) e.Cancel = true; };
    }

    public void Step(int v) { if (v != bar.Value) BeginInvoke((Action)(() => bar.Value = v)); }
    public void Finish() { BeginInvoke((Action)(() => { finished = true; Close(); })); }
}
