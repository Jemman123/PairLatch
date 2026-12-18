using System;
using System.IO;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using System.Threading;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
[assembly:AssemblyTitle("PairLatch")]
[assembly:AssemblyProduct("PairLatch")]
[assembly:AssemblyDescription("PairLatch")]
[assembly:AssemblyVersion("1.0.0.0")]
[assembly:AssemblyFileVersion("1.0.0.8")]
[assembly:AssemblyInformationalVersion("1.0.0-rc.4")]

public class Vote
{
    public int version = 1;
    public string action = "off", id = Guid.NewGuid().ToString("N"), target = "", prior = "";
    public long at = Now(), live = Now();
    public static long Now()
    {
        return DateTimeOffset.UtcNow.ToUnixTimeSeconds();
    }
    static bool Token(string s)
    {
        return s != null && Regex.IsMatch(s, @"\A[0-9a-f]{32}\z");
    }
    public bool Valid()
    {
        return version == 1 && Token(id) && at > 0 && at < 100000000000 && live > 0 && live < 100000000000 &&
               (action == "ask" || action == "yes" || action == "off") &&
               (action == "off" ? target == "" : Token(target)) && (action == "yes" ? Token(prior) : prior == "");
    }
    public bool Agrees(Vote v)
    {
        return action == "ask" && v.action == "yes" && v.prior == target && v.target == id && v.at - at >= -15 &&
               v.at - at < 300;
    }
    public bool Requests(Vote v, long now)
    {
        return action == "ask" && target == v.id && now - at >= -15 && now - at < 300;
    }
    public static string Mode(Vote a, Vote b, long now)
    {
        if (a == null || b == null || !a.Valid() || !b.Valid() || now - a.live >= 35 || now - b.live >= 35 ||
            now - a.live < -15 || now - b.live < -15)
            return "offline";
        if (a.Agrees(b) || b.Agrees(a))
            return "on";
        if (a.Requests(b, now))
            return "waiting";
        if (b.Requests(a, now))
            return "incoming";
        return "off";
    }
}

public class TransferSnapshot
{
    public int version, queued;
    public long updated;
    public string[] session;
    public TransferRow[] rows;
}

public class TransferRow
{
    public string direction, name, state, arrived;
    public long size, copied;

    public bool Valid()
    {
        return (direction == "To-Mac" || direction == "To-Windows") &&
               !String.IsNullOrEmpty(name) && Encoding.UTF8.GetByteCount(name) <= 255 &&
               (state == "queued" || state == "transferring" || state == "arrived") &&
               copied >= 0 && copied <= size;
    }

    public int Percent
    {
        get { return size == 0 ? 100 : (int)(100.0 * copied / size); }
    }

    public string Activity()
    {
        if (state == "transferring")
            return copied == size ? "Verifying…" : "Transferring · " + Math.Min(99, Percent) + "%";
        if (state == "arrived")
        {
            DateTimeOffset time;
            return DateTimeOffset.TryParse(arrived, out time)
                ? "Arrived · " + time.ToLocalTime().ToString("g") : "Arrived";
        }
        return "Queued";
    }
}

class PanelApp : Form
{
    static string Dir = AppDomain.CurrentDomain.BaseDirectory,
                  Root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                                      "PairLatch Exchange");
    static string ControlDir = Path.Combine(Root, ".pairlatch"), Mine = Path.Combine(ControlDir, "windows.json"),
                  Peer = Path.Combine(ControlDir, "mac.json");
    static JavaScriptSerializer Codec = new JavaScriptSerializer() { MaxJsonLength = 1024, RecursionLimit = 4 };
    static Color Bg = Color.FromArgb(17, 24, 36), Card = Color.FromArgb(27, 40, 56),
                 Quiet = Color.FromArgb(173, 192, 212), Mint = Color.FromArgb(105, 227, 194);
    string mode = "", pair = "", prompted = "";
    bool intent, background;
    Label state, heading, description, foot;
    Button primary, decline, sw;
    Label transferSummary;
    ProgressBar transferBar;
    ListView transferList;
    string lastTransferDisplay;
    static readonly JavaScriptSerializer TransferCodec =
        new JavaScriptSerializer() { MaxJsonLength = 65536, RecursionLimit = 8 };
    NotifyIcon tray;
    Process worker;
    long next = 0;
    EventWaitHandle signal;
    System.Windows.Forms.Timer clock = new System.Windows.Forms.Timer();

    public PanelApp(bool hidden, EventWaitHandle wake)
    {
        signal = wake;
        background = hidden;
        foreach (string path in new[] { Root, ControlDir, Path.Combine(Root, "To-Mac"),
                                        Path.Combine(Root, "To-Windows") })
        {
            Directory.CreateDirectory(path);
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new IOException();
        }
        Text = "PairLatch";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        BackColor = Bg;
        ForeColor = Color.White;
        AutoScaleMode = AutoScaleMode.None;
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(502, 708);
        MakeLabel("PairLatch", 64, 14, 184, 38, 21, true);
        state = MakeLabel("", 254, 16, 222, 38, 13, true);
        state.TextAlign = ContentAlignment.MiddleRight;
        MakeLabel("THIS DEVICE", 46, 74, 154, 26, 11, true).ForeColor = Quiet;
        MakeLabel("PC", 46, 99, 125, 42, 22, true);
        var other = MakeLabel("PEER", 344, 74, 110, 26, 11, true);
        other.TextAlign = ContentAlignment.MiddleRight;
        other.ForeColor = Quiet;
        var mac = MakeLabel("Mac", 344, 99, 110, 42, 22, true);
        mac.TextAlign = ContentAlignment.MiddleRight;
        heading = MakeLabel("", 24, 178, 368, 44, 23, true);
        description = MakeLabel("", 25, 227, 451, 58, 15, false);
        description.ForeColor = Quiet;
        sw = MakeButton("", 395, 182, 82, 36, Card, Toggle);
        sw.AccessibleName = "Sync switch";
        sw.Paint += PaintSwitch;
        primary = MakeButton("", 26, 303, 450, 45, Mint, Toggle);
        decline = MakeButton("Decline", 26, 303, 150, 45, Card, TurnOff);
        foot = MakeLabel("", 26, 353, 455, 37, 12, false);
        foot.ForeColor = Quiet;
        MakeButton("Open outbox", 26, 400, 218, 41, Card, delegate { OpenFolder("To-Mac"); });
        MakeButton("Open inbox", 258, 400, 218, 41, Card, delegate { OpenFolder("To-Windows"); });
        MakeLabel("File transfers", 26, 454, 140, 24, 16, true);
        transferSummary = MakeLabel("", 168, 454, 308, 24, 12, false);
        transferSummary.TextAlign = ContentAlignment.MiddleRight;
        transferSummary.ForeColor = Quiet;
        transferBar = new ProgressBar()
        {
            Bounds = new Rectangle(26, 483, 450, 9), Visible = false,
            AccessibleName = "File transfer progress", Maximum = 100
        };
        Controls.Add(transferBar);
        transferList = new ListView()
        {
            Bounds = new Rectangle(26, 479, 450, 155), View = View.Details,
            BackColor = Card, ForeColor = Color.White, BorderStyle = BorderStyle.None,
            FullRowSelect = true, HeaderStyle = ColumnHeaderStyle.Nonclickable,
            AccessibleName = "File transfer queue and arrivals", ShowItemToolTips = true
        };
        transferList.Columns.Add("File", 155);
        transferList.Columns.Add("Direction", 62);
        transferList.Columns.Add("Status", 210);
        Controls.Add(transferList);
        MakeButton("Setup and diagnostics", 26, 648, 450, 39, Card, ShowSetup);
        tray = new NotifyIcon() { Icon = Icon, Text = "PairLatch", Visible = true };
        tray.MouseClick += delegate(object sender, MouseEventArgs e)
        {
            if (e.Button == MouseButtons.Left)
                Reveal();
        };
        var menu = new ContextMenuStrip();
        menu.Items.Add("Open PairLatch", null, delegate { Reveal(); });
        menu.Items.Add("Turn off sync", null, delegate { TurnOff(); });
        menu.Items.Add("Setup and diagnostics", null, delegate { ShowSetup(); });
        menu.Items.Add("Quit PairLatch", null, delegate { ExitPanel(); });
        tray.ContextMenuStrip = menu;
        FormClosing += delegate(object sender, FormClosingEventArgs e)
        {
            if (e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = true;
                Hide();
            }
            else
                StopWorker();
        };
        clock.Interval = 650;
        clock.Tick += delegate
        {
            UpdateState();
        };
        clock.Start();
        Shown += delegate
        {
            if (background)
                Hide();
            UpdateState();
        };
    }
    Label MakeLabel(string text, int x, int y, int width, int height, int size, bool bold)
    {
        var l = new Label() { Text = text, BackColor = Color.Transparent, TextAlign = ContentAlignment.MiddleLeft,
                              Font = new Font("Segoe UI", size, bold ? FontStyle.Bold : FontStyle.Regular,
                                              GraphicsUnit.Pixel),
                              Bounds = new Rectangle(x, y, width, height) };
        Controls.Add(l);
        return l;
    }
    Button MakeButton(string text, int x, int y, int width, int height, Color color, Action click)
    {
        var b = new Button() { Text = text,
                               BackColor = color,
                               ForeColor = color == Card ? Color.White : Bg,
                               FlatStyle = FlatStyle.Flat,
                               Cursor = Cursors.Hand,
                               Font = new Font("Segoe UI", 14, FontStyle.Bold, GraphicsUnit.Pixel),
                               Bounds = new Rectangle(x, y, width, height) };
        b.FlatAppearance.BorderSize = 0;
        b.Click += delegate
        {
            click();
        };
        Controls.Add(b);
        return b;
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.DrawIcon(Icon, new Rectangle(22, 15, 37, 37));
        using (var fill = new SolidBrush(Card)) g.FillRectangle(fill, 26, 66, 450, 90);
        using (var p = new Pen(mode == "on" ? Mint : Quiet, 2))
        {
            g.DrawLine(p, 145, 110, 228, 110);
            g.DrawLine(p, 274, 110, 357, 110);
            g.DrawEllipse(p, 234, 93, 34, 34);
            if (mode == "on")
            {
                g.DrawLines(p, new Point[] { new Point(242, 110), new Point(249, 116), new Point(260, 104) });
            }
            else
            {
                g.DrawLine(p, 247, 104, 247, 116);
                g.DrawLine(p, 255, 104, 255, 116);
            }
        }
    }
    void PaintSwitch(object sender, PaintEventArgs e)
    {
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        bool selected = mode == "on" || mode == "waiting" || (mode == "offline" && intent);
        using (var brush = new SolidBrush(selected ? (mode == "on" ? Mint : Color.Gold) : Color.FromArgb(70, 85, 103)))
        {
            g.Clear(Bg);
            g.FillRectangle(brush, 26, 3, 30, 30);
            g.FillEllipse(brush, 11, 3, 30, 30);
            g.FillEllipse(brush, 41, 3, 30, 30);
            g.FillEllipse(Brushes.White, selected ? 44 : 14, 6, 24, 24);
        }
    }
    public static Vote Read(string file)
    {
        try
        {
            var meta = new FileInfo(file);
            if (!meta.Exists || meta.Length > 1024 || (meta.Attributes & FileAttributes.ReparsePoint) != 0)
                return null;
            string s = File.ReadAllText(file);
            var data = Codec.Deserialize<System.Collections.Generic.Dictionary<string, object>>(s);
            if (data.Count != 7)
                return null;
            foreach (string k in new string[] { "id", "action", "target", "prior", "version", "at", "live" })
                if (!data.ContainsKey(k))
                    return null;
            Vote v = Codec.Deserialize<Vote>(s);
            return v.Valid() ? v : null;
        }
        catch
        {
            return null;
        }
    }
    static void Write(Vote v)
    {
        string tmp = Path.Combine(ControlDir, Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            File.WriteAllText(tmp, Codec.Serialize(v), new UTF8Encoding(false));
            if (File.Exists(Mine))
                File.Replace(tmp, Mine, null);
            else
                File.Move(tmp, Mine);
        }
        finally
        {
            if (File.Exists(tmp))
                File.Delete(tmp);
        }
    }
    void OpenFolder(string name)
    {
        Process.Start("explorer.exe", "\"" + Path.Combine(Root, name) + "\"");
    }
    void ShowSetup()
    {
        using (var setup = new Setup(Dir, TurnOff))
        {
            setup.ShowDialog(this);
            if (setup.InstallerPath == null)
                return;
            try
            {
                var launch = new ProcessStartInfo
                {
                    FileName = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe"),
                    Arguments = "-NoProfile -NonInteractive -Command \"Wait-Process -Id $env:PAIRLATCH_UPDATER_WAIT_PID "
                        + "-ErrorAction SilentlyContinue; try { Start-Process -FilePath $env:PAIRLATCH_UPDATER_INSTALLER -Wait } "
                        + "finally { if (Test-Path -LiteralPath $env:PAIRLATCH_UPDATER_APP) { "
                        + "Start-Process -FilePath $env:PAIRLATCH_UPDATER_APP } }\"",
                    UseShellExecute = false,
                    CreateNoWindow = true
                };
                launch.EnvironmentVariables["PAIRLATCH_UPDATER_WAIT_PID"] = Process.GetCurrentProcess().Id.ToString();
                launch.EnvironmentVariables["PAIRLATCH_UPDATER_INSTALLER"] = setup.InstallerPath;
                launch.EnvironmentVariables["PAIRLATCH_UPDATER_APP"] = Application.ExecutablePath;
                Process.Start(launch).Dispose();
                TurnOff();
                ExitPanel();
            }
            catch (Exception)
            {
                MessageBox.Show(this, "Could not open the updater. The verified installer is at " + setup.InstallerPath,
                    "PairLatch update");
            }
        }
    }
    void Reveal()
    {
        Show();
        WindowState = FormWindowState.Normal;
        Activate();
        BringToFront();
    }
    void ExitPanel()
    {
        clock.Stop();
        tray.Dispose();
        StopWorker();
        Application.Exit();
    }
    void StopWorker()
    {
        if (worker != null && !worker.HasExited)
            worker.Kill();
    }
    internal static string RuntimePython(string directory)
    {
        string bundled = Path.Combine(directory, @"runtime\python.exe");
        return File.Exists(bundled) ? bundled : Path.Combine(directory, @".venv\Scripts\python.exe");
    }
    void TurnOff()
    {
        try
        {
            Write(new Vote());
            UpdateState();
        }
        catch
        {
            foot.Text = "Could not turn off. Check folder access.";
        }
    }
    void Toggle()
    {
        if (mode == "on" || mode == "waiting" || mode == "offline")
        {
            TurnOff();
            return;
        }
        var a = Read(Mine);
        var b = Read(Peer);
        if (a == null || b == null || pair != a.id + b.id || Vote.Mode(a, b, Vote.Now()) != mode)
        {
            UpdateState();
            return;
        }
        if (mode != "off" && mode != "incoming")
            return;
        try
        {
            Write(new Vote() { action = mode == "incoming" ? "yes" : "ask", target = b.id,
                               prior = mode == "incoming" ? a.id : "" });
            UpdateState();
        }
        catch
        {
            foot.Text = "Could not change state. Check folder access.";
        }
    }
    void RefreshTransfers(string current, Vote mine, Vote peer, bool unpaired)
    {
        string raw = "";
        TransferSnapshot snapshot = null;
        try
        {
            var file = new FileInfo(Path.Combine(ControlDir, "transfer-progress.json"));
            if (!unpaired && file.Exists && file.Length <= 65536 &&
                (file.Attributes & FileAttributes.ReparsePoint) == 0)
            {
                raw = File.ReadAllText(file.FullName);
                snapshot = TransferCodec.Deserialize<TransferSnapshot>(raw);
                if (snapshot == null || snapshot.version != 1 || snapshot.queued < 0 ||
                    snapshot.rows == null || snapshot.rows.Length > 71)
                    snapshot = null;
            }
        }
        catch (IOException) { snapshot = null; }
        catch (UnauthorizedAccessException) { snapshot = null; }
        catch (ArgumentException) { snapshot = null; }
        catch (InvalidOperationException) { snapshot = null; }
        long now = Vote.Now();
        bool live = current == "on" && snapshot != null && mine != null && peer != null &&
                    snapshot.updated >= now - 35 && snapshot.updated <= now + 15 &&
                    snapshot.session != null && snapshot.session.Length == 2 &&
                    snapshot.session[0] == mine.id && snapshot.session[1] == peer.id;
        string display = current + "|" + live + "|" + (snapshot == null ? "" : raw);
        if (display == lastTransferDisplay)
            return;
        lastTransferDisplay = display;
        transferSummary.Text = live ? snapshot.queued + " queued"
            : (current == "on" ? "Checking for file transfers…" : "Turn on sync to check the queue.");
        var active = (TransferRow)null;
        int first = transferList.TopItem == null ? 0 : transferList.TopItem.Index;
        transferList.BeginUpdate();
        transferList.Items.Clear();
        if (snapshot != null)
        {
            foreach (TransferRow row in snapshot.rows)
            {
                if (row == null || !row.Valid() || (!live && row.state != "arrived"))
                    continue;
                var item = new ListViewItem(row.name) { ToolTipText = row.name };
                item.SubItems.Add(row.direction == "To-Mac" ? "To Mac" : "From Mac");
                item.SubItems.Add(row.Activity());
                transferList.Items.Add(item);
                if (row.state == "transferring")
                    active = row;
            }
        }
        if (first > 0 && first < transferList.Items.Count)
            transferList.TopItem = transferList.Items[first];
        transferList.EndUpdate();
        transferBar.Visible = active != null;
        transferList.SetBounds(26, active != null ? 497 : 479, 450, active != null ? 137 : 155);
        if (active != null)
        {
            transferBar.Value = active.Percent;
            transferBar.AccessibleDescription = active.name + " · " + active.Activity();
        }
    }

    void UpdateState()
    {
        try
        {
            if (signal.WaitOne(0))
                Reveal();
            long t = Vote.Now();
            Vote a = Read(Mine), b = Read(Peer);
            if (a == null)
            {
                a = new Vote();
                Write(a);
            }
            if (t - a.live >= 8 || t < a.live)
            {
                a.live = t;
                Write(a);
            }
            if ((worker == null || worker.HasExited) && t >= next)
            {
                next = t + 10;
                string py = RuntimePython(Dir);
                worker = Process.Start(new ProcessStartInfo(py, "-B -I \"" + Path.Combine(Dir, "transport.py") + "\"") {
                    UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Dir
                });
            }
            bool unpaired = File.Exists(Path.Combine(ControlDir, "unpaired"));
            string current = unpaired ? "offline" : Vote.Mode(a, b, t);
            string key = a.id + (b == null || unpaired ? "" : b.id);
            if (current == "waiting" || current == "incoming")
            {
                long left = Math.Max(0, 300 - t + (current == "waiting" ? a.at : b.at));
                foot.Text = "Request expires in " + left / 60 + ":" + (left % 60).ToString("00");
            }
            RefreshTransfers(current, a, b, unpaired);
            if (mode == current && pair == key)
                return;
            mode = current;
            pair = key;
            intent = a.action != "off";
            bool online = mode != "offline";
            state.Text = online ? "Mac connected" : "Mac offline";
            state.ForeColor = online ? Mint : Quiet;
            bool incoming = mode == "incoming";
            decline.Visible = incoming;
            primary.Left = incoming ? 190 : 26;
            primary.Width = incoming ? 286 : 450;
            primary.Enabled = sw.Enabled = online || intent;
            primary.BackColor = mode == "on" ? Color.LightSalmon : mode == "waiting" ? Color.Gold : Mint;
            if (!incoming && mode != "waiting")
                foot.Text = "Private SFTP   /   Close to keep PairLatch in the system tray";
            switch (mode)
            {
            case "on":
                heading.Text = "Sync is on";
                primary.Text = "Turn off sync";
                description.Text =
                    "New files and notes move both ways. Either device can stop sync. Existing files stay in place.";
                break;
            case "incoming":
                heading.Text = "Mac requested sync";
                primary.Text = "Accept and sync";
                description.Text = "Accept to share queued and future files and notes in both directions until " +
                                   "either device turns off sync.";
                if (prompted != key)
                {
                    prompted = key;
                    Reveal();
                    tray.ShowBalloonTip(6000, "PairLatch", "The Mac requested sync.", ToolTipIcon.Info);
                }
                break;
            case "waiting":
                heading.Text = "Waiting for the Mac";
                primary.Text = "Cancel request";
                description.Text = "Accept on the Mac to start sharing. You can cancel the request here.";
                break;
            case "off":
                heading.Text = "Transfers are off";
                primary.Text = "Request sync";
                description.Text = "Switch on to ask the Mac to sync. Nothing moves until someone accepts on the Mac.";
                break;
            default:
                heading.Text = "Checking the connection";
                primary.Text = intent ? "Turn off locally" : "Waiting for Mac";
                description.Text = intent
                                       ? "Transfers are paused. Turn off to revoke approval before reconnecting."
                                       : "Transfers are off. Both devices must be awake and reachable to request sync.";
                break;
            }
            tray.Text = "PairLatch - " + heading.Text;
            sw.AccessibleDescription = primary.Text;
            Invalidate(true);
        }
        catch (Exception ex)
        {
            foot.Text = "Check exchange folder or helper. " + ex.GetType().Name;
        }
    }
    [STAThread]
    static int Main(string[] args)
    {
        if (Array.IndexOf(args, "--self-test") >= 0)
        {
            var b = new Vote();
            var a = new Vote() { action = "ask", target = b.id };
            var yes = new Vote() { action = "yes", target = a.id, prior = b.id };
            var t = Vote.Now();
            var progress = TransferCodec.Deserialize<TransferRow>(
                "{\"direction\":\"To-Mac\",\"name\":\"fixture.txt\",\"state\":\"transferring\",\"size\":200,\"copied\":100}");
            if (!progress.Valid() || progress.Percent != 50 || !progress.Activity().EndsWith("50%"))
                return 1;
            progress.copied = 200;
            if (!progress.Activity().StartsWith("Verifying"))
                return 1;
            return Vote.Mode(b, a, t) == "incoming" && Vote.Mode(a, b, t) == "waiting" &&
                           Vote.Mode(yes, a, t) == "on" && Vote.Mode(a, yes, t) == "on" &&
                           Vote.Mode(new Vote(), yes, t) == "off" && Vote.Mode(a, new Vote(), t) == "off"
                       ? 0
                       : 1;
        }
        bool first;
        using (var installed = new Mutex(false, @"Local\PairLatchInstalled"))
        using (var signal =
                   new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\PairLatchPreviewMain", out first))
        {
            if (!first)
            {
                signal.Set();
                return 0;
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try
            {
                Application.Run(new PanelApp(Array.IndexOf(args, "--background") >= 0, signal));
            }
            catch (IOException)
            {
                MessageBox.Show("Check the PairLatch Exchange folders. Links are unsupported.", "PairLatch");
                return 1;
            }
            catch (UnauthorizedAccessException)
            {
                MessageBox.Show("PairLatch needs writable folders in your home directory.", "PairLatch");
                return 1;
            }
        }
        return 0;
    }
}
